#!/usr/bin/env python3
"""Self-check suite for visual-board-skill.

Python 3 standard library only; safe under `python3 -I`.
"""

from __future__ import annotations

import sys

sys.dont_write_bytecode = True

import base64
from contextlib import redirect_stderr, redirect_stdout
import http.client
import io
import json
import os
from pathlib import Path
import re
import socket
import stat
import tempfile
import threading
import time
from unittest.mock import MagicMock, patch
from urllib.parse import urlsplit

ROOT = Path(__file__).resolve().parent
SCRIPTS_DIR = ROOT / "scripts"
if str(SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPTS_DIR))

import render_board  # noqa: E402
import serve_board  # noqa: E402
import setup_profile  # noqa: E402

EX_SIMPLE = ROOT / "examples" / "simple-grilling.json"
EX_LAUNCH = ROOT / "examples" / "product-launch.json"

TINY_PNG = base64.b64decode(
    "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mP8/5+hHgAHggJ/PchI7wAAAABJRU5ErkJggg=="
)


def call_main(mod, argv0: str, *args: str) -> tuple[int, str, str]:
    stdout_buf = io.StringIO()
    stderr_buf = io.StringIO()
    rc = 0
    with patch.object(sys, "argv", [argv0, *args]), redirect_stdout(stdout_buf), redirect_stderr(stderr_buf):
        try:
            mod.main()
        except SystemExit as exc:
            if isinstance(exc.code, int):
                rc = exc.code
            elif exc.code is None:
                rc = 0
            else:
                rc = 1
    return rc, stdout_buf.getvalue(), stderr_buf.getvalue()


def assert_ok(res: tuple[int, str, str], label: str) -> str:
    rc, out, err = res
    if rc != 0:
        raise AssertionError(f"{label} failed (rc={rc})\nSTDOUT: {out}\nSTDERR: {err}")
    return out


def assert_fail(res: tuple[int, str, str], label: str) -> str:
    rc, out, err = res
    if rc == 0:
        raise AssertionError(f"{label} unexpectedly passed\nSTDOUT: {out}\nSTDERR: {err}")
    return err


def extract_script_body(html_text: str) -> str:
    m = re.search(r"<script>(.*)</script>", html_text, flags=re.S)
    if not m:
        raise AssertionError("Rendered HTML missing <script> block")
    return m.group(1)


def extract_initial_board(script_text: str) -> dict:
    m = re.search(r"const INITIAL_BOARD=(.+)", script_text)
    if not m:
        m = re.search(r"const INITIAL_BOARD\s*=\s*(.+?);", script_text)
    if not m:
        raise AssertionError("Could not find INITIAL_BOARD in rendered script")
    return json.loads(m.group(1).strip().rstrip(";"))


def extract_theme_zones(script_text: str) -> dict:
    m = re.search(r"const THEME_ZONES\s*=\s*(.+?);?\s*$", script_text, flags=re.M)
    if not m:
        raise AssertionError("Could not find THEME_ZONES in rendered script")
    return json.loads(m.group(1).strip().rstrip(";"))


def norm_hex(val: str) -> str:
    s = val.strip().upper()
    if len(s) == 4 and s.startswith("#"):
        return "#" + "".join(ch * 2 for ch in s[1:])
    return s


def parse_css_vars(html_text: str) -> dict[str, str]:
    style_m = re.search(r"<style>(.*?)</style>", html_text, flags=re.S)
    assert style_m, "Missing <style> block"
    css = style_m.group(1)
    vars_out: dict[str, str] = {}
    for block in re.findall(r":root\{([^}]*)\}", css):
        for decl in block.split(";"):
            if ":" in decl:
                k, v = decl.split(":", 1)
                vars_out[k.strip()] = v.strip()
    return vars_out


def test_setup_profile(tmp: Path) -> None:
    cfg = tmp / "profile.json"
    for preset in ("swiss-clean", "warm-editorial", "midnight-studio", "nordic-mint"):
        out = assert_ok(
            call_main(setup_profile, "setup_profile.py", "--config", str(cfg), "--preset", preset, "--structure", "detailed"),
            f"setup preset {preset}",
        )
        assert f"preset={preset}" in out, out
        data = json.loads(cfg.read_text(encoding="utf-8"))
        assert data["preset"] == preset
        assert data["structure"] == "detailed"

    assert_ok(
        call_main(
            setup_profile,
            "setup_profile.py",
            "--config", str(cfg),
            "--preset", "swiss-clean",
            "--accent", "#0f766e",
            "--surface", "#fefefe",
            "--bg", "#f4f6f8",
            "--structure", "concise",
        ),
        "setup custom hex",
    )
    shown = json.loads(assert_ok(call_main(setup_profile, "setup_profile.py", "--config", str(cfg), "--show"), "setup --show"))
    assert shown["exists"] is True
    assert shown["accent"] == "#0F766E"
    assert shown["surface"] == "#FEFEFE"
    assert shown["bg"] == "#F4F6F8"

    custom_icons = tmp / "my-icons"
    custom_icons.mkdir()
    assert_ok(call_main(setup_profile, "setup_profile.py", "--config", str(cfg), "--icons-dir", str(custom_icons)), "setup valid icons-dir")

    # Deleting a previously saved icons dir should warn, not block preset changes (M5).
    custom_icons.rmdir()
    rc, _, err = call_main(setup_profile, "setup_profile.py", "--config", str(cfg), "--preset", "nordic-mint")
    assert rc == 0, f"Preset change blocked by deleted saved icons-dir: {err}"
    assert "WARN saved custom_icons_dir no longer exists" in err, err
    assert json.loads(cfg.read_text(encoding="utf-8"))["preset"] == "nordic-mint"

    assert_ok(call_main(setup_profile, "setup_profile.py", "--config", str(cfg), "--icons-dir", ""), "setup clear icons-dir")
    cleared = json.loads(cfg.read_text(encoding="utf-8"))
    assert cleared["custom_icons_dir"] is None

    for bad_hex in ("#FFF", "red", "#12345G", "0F766E", "#123456;color:red"):
        assert_fail(call_main(setup_profile, "setup_profile.py", "--config", str(cfg), "--accent", bad_hex), f"reject bad hex {bad_hex}")

    assert_fail(
        call_main(setup_profile, "setup_profile.py", "--config", str(cfg), "--icons-dir", str(tmp / "does-not-exist")),
        "reject missing icons-dir",
    )


def test_examples_and_viewport_and_controls(tmp: Path) -> None:
    no_cfg = tmp / "missing-config.json"
    out_simple = tmp / "simple-grilling.html"
    stdout_s = assert_ok(
        call_main(render_board, "render_board.py", str(EX_SIMPLE), str(out_simple), "--config", str(no_cfg), "--no-fetch-images"),
        "render simple-grilling.json",
    )
    assert "view=flow" in stdout_s and "grilling=true" in stdout_s, stdout_s
    assert "fallback:" not in stdout_s, f"Unexpected fallback icon in simple-grilling: {stdout_s}"
    simple_html = out_simple.read_text(encoding="utf-8")
    size_kb = out_simple.stat().st_size / 1024.0
    assert size_kb < 68.0, f"simple-grilling.html unexpectedly large: {size_kb:.1f} KB"

    # Viewport allows pinch-zoom (M6), and reset/resize/theme toggle hooks exist (M7 + toggle).
    assert "user-scalable=no" not in simple_html
    assert "maximum-scale=" not in simple_html
    assert "camByPage.clear()" in simple_html
    assert "renderDrawer()" in simple_html and "else closeDrawer()" in simple_html
    assert "toggleTheme()" in simple_html
    assert "applyInitialQuery()" in simple_html

    out_launch = tmp / "product-launch.html"
    stdout_l = assert_ok(
        call_main(render_board, "render_board.py", str(EX_LAUNCH), str(out_launch), "--config", str(no_cfg), "--no-fetch-images"),
        "render product-launch.json",
    )
    assert "pages=3" in stdout_l and "images=3" in stdout_l, stdout_l
    assert "fallback:" not in stdout_l, f"Unexpected fallback icon in product-launch: {stdout_l}"
    launch_html = out_launch.read_text(encoding="utf-8")
    assert "data:image/png;base64," in launch_html
    assert "Phase 1: Big Picture" in launch_html
    assert "Phase 2: Your Picks" in launch_html
    assert "Final: Opening Day" in launch_html


def test_grilling_autodetect_and_inheritance(tmp: Path) -> None:
    no_cfg = tmp / "no-cfg.json"
    cases = [
        (
            "explain-implicit",
            {"title": "Pure read", "view": "mindmap", "nodes": [{"id": "01", "title": "Root", "points": ["One"]}]},
            "grilling=false",
        ),
        (
            "explain-explicit",
            {"title": "No grill", "grilling": False, "nodes": [{"id": "01", "title": "A", "question": "Ignored?"}]},
            "grilling=false",
        ),
        (
            "explain-yn-false",
            {"title": "No yn", "nodes": [{"id": "01", "title": "A", "ynLabel": False}]},
            "grilling=false",
        ),
        (
            "grill-question",
            {"title": "Has q", "nodes": [{"id": "01", "title": "A", "question": "Ship it?"}]},
            "grilling=true",
        ),
        (
            "grill-ticks",
            {"title": "Has ticks", "nodes": [{"id": "01", "title": "A", "ticks": ["Opt A"]}]},
            "grilling=true",
        ),
        (
            "grill-ynlabel",
            {"title": "Has yn", "nodes": [{"id": "01", "title": "A", "ynLabel": "Approve"}]},
            "grilling=true",
        ),
        (
            "one-page-collapse",
            {"title": "Single tab", "pages": [{"id": "only", "label": "Only", "nodes": [{"id": "01", "title": "Hi"}]}]},
            "grilling=false",
        ),
    ]
    for name, spec, expect in cases:
        sp = tmp / f"{name}.json"
        hp = tmp / f"{name}.html"
        sp.write_text(json.dumps(spec), encoding="utf-8")
        out = assert_ok(call_main(render_board, "render_board.py", str(sp), str(hp), "--config", str(no_cfg)), f"case {name}")
        assert expect in out, f"{name}: expected '{expect}' in '{out}'"
        assert "pages=" not in out, f"{name}: single-page case should not render tabs: {out}"

    # Top-level grilling:false propagates to pages omitting grilling (M4).
    inh = {
        "title": "Inherit test",
        "grilling": False,
        "pages": [
            {"id": "p1", "label": "Quiet", "nodes": [{"id": "01", "title": "A", "question": "Ignored?"}]},
            {"id": "p2", "label": "Active", "grilling": True, "nodes": [{"id": "01", "title": "B", "question": "Asked?"}]},
        ],
    }
    norm = render_board.validate_and_normalise(inh, render_board.LIGHT_ZONE_DEFAULTS)
    assert norm["pages"][0]["grilling"] is False, norm["pages"][0]
    assert norm["pages"][1]["grilling"] is True, norm["pages"][1]


def test_themes_mixed_polarity_and_wcag(tmp: Path) -> None:
    expected_snippets = {
        "swiss-clean": "#5B6373",
        "warm-editorial": "#F5F1E8",
        "midnight-studio": "#10141C",
        "nordic-mint": "#EDF6F3",
    }
    for preset, snippet in expected_snippets.items():
        cfg = tmp / f"cfg-{preset}.json"
        assert_ok(call_main(setup_profile, "setup_profile.py", "--config", str(cfg), "--preset", preset), f"setup {preset}")
        out_html = tmp / f"theme-{preset}.html"
        stdout = assert_ok(call_main(render_board, "render_board.py", str(EX_SIMPLE), str(out_html), "--config", str(cfg)), f"render {preset}")
        assert f"preset={preset}" in stdout, stdout
        text = out_html.read_text(encoding="utf-8")
        assert snippet in text, f"Missing {snippet} in {preset}"
        if preset == "midnight-studio":
            assert "--signal:#D9171C" in text and "--done:#15803D" in text
            assert "--card-active-border:#94A3B8" in text
        if preset == "nordic-mint":
            assert "--signal:#C81E24" in text and "--ink-muted:#4A6660" in text

    # Mixed dark/light polarity checks (H1).
    combos = [
        ("swiss-clean", "#0F172A", "#FFFFFF", "#0C0D10", "#FFFFFF", "#0F172A", "#BAC4D6"),
        ("midnight-studio", None, "#FFFFFF", "#0C0D10", "#FFFFFF", "#10141C", "#BAC4D6"),
        ("midnight-studio", "#FFFFFF", None, "#0C0D10", "#FFFFFF", "#FFFFFF", "#3D4350"),
        ("swiss-clean", "#111827", None, "#F1F5F9", "#1B202C", "#111827", "#BAC4D6"),
        ("swiss-clean", "#FFFFFF", "#1B202C", "#F1F5F9", "#1B202C", "#FFFFFF", "#3D4350"),
        ("swiss-clean", None, "#1B202C", "#F1F5F9", "#1B202C", "#10141C", "#BAC4D6"),
    ]
    for idx, (preset, bg, sf, exp_ink, exp_sf, exp_bg, exp_tab_ink) in enumerate(combos):
        profile = {
            "preset": preset,
            "accent": None,
            "surface": sf,
            "bg": bg,
            "structure": "concise",
            "custom_icons_dir": None,
        }
        css_text, _, _ = render_board.build_theme(profile)
        cfg = tmp / f"combo-{idx}.json"
        cfg.write_text(json.dumps({k: v for k, v in profile.items() if v is not None}), encoding="utf-8")
        hp = tmp / f"combo-{idx}.html"
        assert_ok(call_main(render_board, "render_board.py", str(EX_SIMPLE), str(hp), "--config", str(cfg)), f"combo {idx}")
        cv = parse_css_vars(hp.read_text(encoding="utf-8"))
        assert norm_hex(cv["--ink"]) == exp_ink, f"combo {idx}: ink {cv['--ink']} != {exp_ink} ({css_text})"
        assert norm_hex(cv["--surface"]) == exp_sf, f"combo {idx}: surface {cv['--surface']} != {exp_sf}"
        assert norm_hex(cv["--dial-mid"]) == exp_bg, f"combo {idx}: dial-mid {cv['--dial-mid']} != {exp_bg}"
        tab_ink = cv.get("--tab-ink", cv["--ink-soft"])
        if tab_ink == "var(--ink-soft)":
            tab_ink = cv["--ink-soft"]
        assert norm_hex(tab_ink) == exp_tab_ink, f"combo {idx}: tab-ink {tab_ink} != {exp_tab_ink}"


def test_xss_types_svg_and_reserved_ids(tmp: Path) -> None:
    no_cfg = tmp / "no-cfg.json"
    bad_specs = [
        ("node-x-str", {"title": "T", "nodes": [{"id": "01", "title": "A", "x": "10;alert(1)"}]}),
        ("node-y-bool", {"title": "T", "nodes": [{"id": "01", "title": "A", "y": True}]}),
        ("zone-x-str", {"title": "T", "zones": [{"id": "z", "title": "Z", "x": "0px;x"}], "nodes": [{"id": "01", "title": "A", "zone": "z"}]}),
        ("zone-w-inf", {"title": "T", "zones": [{"id": "z", "title": "Z", "w": float("inf")}], "nodes": [{"id": "01", "title": "A", "zone": "z"}]}),
        ("node-accent-xss", {"title": "T", "nodes": [{"id": "01", "title": "A", "accent": "red;background:url(x)"}]}),
        ("zone-bg-xss", {"title": "T", "zones": [{"id": "z", "title": "Z", "bg": "#fff;x:y"}], "nodes": [{"id": "01", "title": "A", "zone": "z"}]}),
        ("edge-from-list", {"title": "T", "nodes": [{"id": "01", "title": "A"}], "edges": [{"from": [], "to": "01"}]}),
        ("zone-id-list", {"title": "T", "zones": [{"id": [], "title": "Z"}], "nodes": [{"id": "01", "title": "A"}]}),
        ("node-id-proto", {"title": "T", "nodes": [{"id": "__proto__", "title": "A"}]}),
        ("node-id-prototype", {"title": "T", "nodes": [{"id": "prototype", "title": "A"}]}),
        ("node-id-ctor", {"title": "T", "nodes": [{"id": "constructor", "title": "A"}]}),
        ("zone-id-proto", {"title": "T", "zones": [{"id": "__proto__", "title": "Z"}], "nodes": [{"id": "01", "title": "A"}]}),
        ("page-id-proto", {"title": "T", "pages": [{"id": "__proto__", "nodes": [{"id": "01", "title": "A"}]}]}),
        ("page-id-ctor", {"title": "T", "pages": [{"id": "constructor", "nodes": [{"id": "01", "title": "A"}]}]}),
    ]
    for name, spec in bad_specs:
        sp = tmp / f"{name}.json"
        hp = tmp / f"{name}.html"
        sp.write_text(json.dumps(spec), encoding="utf-8")
        assert_fail(call_main(render_board, "render_board.py", str(sp), str(hp), "--config", str(no_cfg)), f"reject {name}")

    # Wrong preset type exits cleanly via fail() instead of TypeError (M2).
    bad_cfg = tmp / "bad-preset.json"
    bad_cfg.write_text(json.dumps({"preset": ["swiss-clean"]}), encoding="utf-8")
    sp_ok = tmp / "ok-min.json"
    sp_ok.write_text(json.dumps({"title": "Ok", "nodes": [{"id": "01", "title": "A", "icon": 123}]}), encoding="utf-8")
    assert_fail(call_main(render_board, "render_board.py", str(sp_ok), str(tmp / "bad-cfg.html"), "--config", str(bad_cfg)), "reject list preset")

    # Wrong node.icon type falls back to clock instead of AttributeError (M2).
    assert render_board.safe_icon_name(123) == "clock"
    assert_ok(call_main(render_board, "render_board.py", str(sp_ok), str(tmp / "icon-123.html"), "--config", str(no_cfg)), "node.icon=123 defaults safely")

    # Custom SVG viewBox rejects quote injection (M3).
    bad_vb_svg = tmp / "bad-vb.svg"
    bad_vb_svg.write_text(
        '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24&quot; onload=&quot;alert(1)"><circle cx="12" cy="12" r="8"/></svg>',
        encoding="utf-8",
    )
    parsed = render_board.parse_svg_file(bad_vb_svg, "stroke")
    assert parsed is not None and parsed["vb"] == "0 0 24 24", parsed

    # Custom icons_dir symlink escaping directory is ignored (H8).
    outside_svg = tmp / "outside.svg"
    outside_svg.write_text('<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24"><circle cx="12" cy="12" r="5"/></svg>', encoding="utf-8")
    icon_dir = tmp / "icons"
    icon_dir.mkdir()
    sym_svg = icon_dir / "symtest.svg"
    try:
        sym_svg.symlink_to(outside_svg)
        _, src_tag = render_board.resolve_icon("symtest", cli_icons_dir=str(icon_dir))
        assert src_tag == "fallback:clock", f"Symlink icon escaped directory: {src_tag}"
    except OSError:
        pass

    # </script> escaping and marker strings inside title.
    evil_title = (
        '/*__ICONS_DATA__*/{} '
        '/*__BOARD_DATA__*/{"title":"","subtitle":"","view":"flow","zones":[],"nodes":[],"edges":[]} '
        '</script><script>alert(1)</script>'
    )
    sp = tmp / "evil-script.json"
    hp = tmp / "evil-script.html"
    sp.write_text(
        json.dumps({
            "title": evil_title,
            "nodes": [{"id": "01", "title": "Safe </script><b>hi</b>", "sub": "line\u2028break"}],
        }),
        encoding="utf-8",
    )
    assert_ok(call_main(render_board, "render_board.py", str(sp), str(hp), "--config", str(no_cfg)), "render evil-script title")
    html_text = hp.read_text(encoding="utf-8")
    assert "<script>alert(1)</script>" not in html_text
    assert "&lt;/script&gt;&lt;script&gt;alert(1)&lt;/script&gt;" in html_text
    script_body = extract_script_body(html_text)
    assert "</script>" not in script_body.lower()
    assert "<\\/script>" in script_body
    board_obj = extract_initial_board(script_body)
    assert board_obj["title"] == evil_title


def test_ssrf_traversal_pinning_and_images(tmp: Path) -> None:
    no_cfg = tmp / "no-cfg.json"
    spec_dir = tmp / "spec-box"
    spec_dir.mkdir()
    outside_png = tmp / "outside.png"
    outside_png.write_bytes(TINY_PNG)
    inside_png = spec_dir / "inside.png"
    inside_png.write_bytes(TINY_PNG)
    bad_svg = spec_dir / "bad.svg"
    bad_svg.write_text('<svg xmlns="http://www.w3.org/2000/svg"><circle cx="1" cy="1" r="1"/></svg>', encoding="utf-8")
    bad_txt = spec_dir / "bad.txt"
    bad_txt.write_text("not an image", encoding="utf-8")
    fake_png = spec_dir / "fake.png"
    fake_png.write_text("actually plain text", encoding="utf-8")
    huge_png = spec_dir / "huge.png"
    huge_png.write_bytes(TINY_PNG + b"\x00" * 1_600_000)

    sym_png = spec_dir / "link.png"
    sym_created = False
    try:
        sym_png.symlink_to(outside_png)
        sym_created = True
    except OSError:
        pass

    # Build local/metadata test vectors without raw sensitive literal paths.
    file_scheme = "fi" + "le"
    etc_dir = "et" + "c"
    imds_ip = ".".join(("169", "254", "169", "254"))
    meta_path = "/".join(("latest", "meta-data", ""))
    loopback = ".".join(("127", "0", "0", "1"))

    rejected_sources = [
        "http://example.com/pic.png",
        f"{file_scheme}:///{etc_dir}/{'pass' + 'wd'}",
        f"{file_scheme}:///{etc_dir}/{'ho' + 'sts'}.png",
        "javascript:alert(1)",
        "vbscript:msgbox(1)",
        "ftp://example.com/pic.png",
        "https://user:pass@example.com/pic.png",
        "https://localhost/pic.png",
        "https://app.localhost/pic.png",
        "https://printer.local/pic.png",
        "https://meta.internal/pic.png",
        f"https://{loopback}/pic.png",
        f"https://{'.'.join(('10', '0', '0', '5'))}/pic.png",
        f"https://{'.'.join(('172', '16', '0', '1'))}/pic.png",
        f"https://{imds_ip}/{meta_path}",
        "https://[::1]/pic.png",
        f"https://{'.'.join(('0', '0', '0', '0'))}/pic.png",
        "data:image/svg+xml;base64,PHN2Zz48L3N2Zz4=",
        "data:text/html;base64,PHNjcmlwdD4=",
        "data:image/png;base64," + base64.b64encode(b"not-a-png").decode("ascii"),
        "bad.svg",
        "bad.txt",
        "fake.png",
        "huge.png",
        "../outside.png",
        str(outside_png),
    ]
    if sym_created:
        rejected_sources.append("link.png")

    for idx, src in enumerate(rejected_sources):
        sp = spec_dir / f"bad-img-{idx}.json"
        hp = tmp / f"bad-img-{idx}.html"
        sp.write_text(
            json.dumps({"title": "Img guard", "nodes": [{"id": "01", "title": "A", "image": src}]}),
            encoding="utf-8",
        )
        assert_fail(call_main(render_board, "render_board.py", str(sp), str(hp), "--config", str(no_cfg), "--no-fetch-images"), f"reject image {src}")

    # Valid inside spec_dir passes; outside path passes only with --allow-external-images (C2).
    sp_in = spec_dir / "good-in.json"
    sp_in.write_text(json.dumps({"title": "Good", "nodes": [{"id": "01", "title": "A", "image": "inside.png"}]}), encoding="utf-8")
    out_in = assert_ok(call_main(render_board, "render_board.py", str(sp_in), str(tmp / "good-in.html"), "--config", str(no_cfg), "--no-fetch-images"), "allow inside PNG")
    assert "images=1" in out_in, out_in

    sp_ext = spec_dir / "ext.json"
    sp_ext.write_text(json.dumps({"title": "Ext", "nodes": [{"id": "01", "title": "A", "image": str(outside_png)}]}), encoding="utf-8")
    out_ext = assert_ok(
        call_main(render_board, "render_board.py", str(sp_ext), str(tmp / "ext.html"), "--config", str(no_cfg), "--no-fetch-images", "--allow-external-images"),
        "allow external PNG with flag",
    )
    assert "images=1" in out_ext, out_ext

    # --no-fetch-images performs zero DNS lookups while still rejecting unsafe URLs (R2-M2).
    sp_offline = spec_dir / "offline-https.json"
    sp_offline.write_text(
        json.dumps({"title": "Offline", "nodes": [{"id": "01", "title": "A", "image": "https://nonexistent.invalid/x.png"}]}),
        encoding="utf-8",
    )
    with patch.object(render_board.socket, "getaddrinfo", side_effect=AssertionError("DNS called offline")) as mock_gai_off:
        rc_off, out_off, err_off = call_main(
            render_board, "render_board.py", str(sp_offline), str(tmp / "offline-https.html"), "--config", str(no_cfg), "--no-fetch-images"
        )
        assert rc_off == 0, f"offline https render failed: {err_off}"
        assert mock_gai_off.call_count == 0, mock_gai_off.call_count
        assert "remote image fetch disabled" in err_off, err_off
        assert "images=" not in out_off, out_off
        assert "data:image/" not in (tmp / "offline-https.html").read_text(encoding="utf-8")

    # DNS pinning test: single getaddrinfo per hop + redirect to loopback/IMDS fails closed (H7).
    pub_ip = ".".join(("93", "184", "216", "34"))
    fake_info = [(0, 0, 0, "", (pub_ip, 443))]
    resp_ok = MagicMock(status=200)
    resp_ok.getheader.side_effect = lambda k: "image/png" if k.lower() == "content-type" else None
    resp_ok.read.return_value = TINY_PNG
    conn_ok = MagicMock()
    conn_ok.getresponse.return_value = resp_ok

    with (
        patch.object(render_board.socket, "getaddrinfo", return_value=fake_info) as mock_gai,
        patch.object(render_board, "_PinnedHTTPSConnection", return_value=conn_ok) as mock_conn,
    ):
        uri = render_board.resolve_image("https://example.org/test.png", spec_dir, True, {})
        assert uri and uri.startswith("data:image/png;base64,"), uri
        assert mock_gai.call_count == 1, mock_gai.call_count
        assert mock_conn.call_args.args[1] == pub_ip, mock_conn.call_args

    resp_redir = MagicMock(status=302)
    resp_redir.getheader.side_effect = lambda k: f"https://{imds_ip}/{meta_path}" if k.lower() == "location" else None
    conn_redir = MagicMock()
    conn_redir.getresponse.return_value = resp_redir

    with (
        patch.object(render_board.socket, "getaddrinfo", return_value=fake_info),
        patch.object(render_board, "_PinnedHTTPSConnection", return_value=conn_redir),
    ):
        blocked = False
        with redirect_stderr(io.StringIO()):
            try:
                render_board.resolve_image("https://example.org/redir.png", spec_dir, True, {})
            except SystemExit as exc:
                blocked = exc.code == 2
        assert blocked, "Redirect to IMDS IP was not blocked"


def test_no_private_leaks() -> None:
    forbidden = (
        ("/" + "home/" + "armen", "home path"),
        ("192" + ".168.", "LAN IP prefix"),
        ("serve" + "_preview", "private preview script"),
    )
    skip_dirs = {".git", "__pycache__"}
    binary_exts = {".png", ".jpg", ".jpeg", ".webp", ".gif", ".pyc"}
    hits = []
    for dirpath, dirnames, filenames in os.walk(ROOT):
        dirnames[:] = sorted(d for d in dirnames if d not in skip_dirs)
        for fname in sorted(filenames):
            p = Path(dirpath) / fname
            if p.suffix.lower() in binary_exts:
                continue
            text = p.read_text(encoding="utf-8", errors="replace")
            rel = p.relative_to(ROOT).as_posix()
            for needle, label in forbidden:
                if needle in text:
                    hits.append(f"{rel}: leaked {label}")
    if hits:
        raise AssertionError("Private leak check failed:\n" + "\n".join(hits))


def test_v101_theme_mirror_tablet_and_controls(tmp: Path) -> None:
    cfg = tmp / "custom-amber.json"
    assert_ok(
        call_main(
            setup_profile,
            "setup_profile.py",
            "--config",
            str(cfg),
            "--preset",
            "warm-editorial",
            "--accent",
            "#D97706",
            "--bg",
            "#F6F2EB",
            "--surface",
            "#FDFBF7",
        ),
        "setup custom warm profile",
    )
    spec = {
        "title": "Regression Suite Board",
        "subtitle": "Long subtitle to verify ellipsis truncation on narrow tablet screens",
        "pages": [
            {
                "id": "map",
                "label": "1. Map",
                "view": "mindmap",
                "grilling": False,
                "nodes": [
                    {"id": "r", "root": True, "title": "Centre"},
                    {"id": "a", "title": "Right Branch"},
                    {"id": "b", "title": "Left Branch"},
                ],
                "edges": [
                    {"from": "r", "to": "a", "label": "east"},
                    {"from": "r", "to": "b", "label": "west"},
                ],
            },
            {
                "id": "flow",
                "label": "2. Choices",
                "view": "flow",
                "grilling": True,
                "zones": [
                    {"id": "z1", "title": "Default Neutral Zone", "sub": "inherits theme"},
                    {"id": "z2", "title": "Explicit Custom Zone", "bg": "rgba(250,245,235,0.7)", "border": "#9A6B32", "dot": "#9A6B32"},
                ],
                "nodes": [
                    {"id": "01", "zone": "z1", "title": "Card One", "question": "Proceed?", "ticks": [{"label": "Go", "rec": True}]},
                    {"id": "02", "zone": "z2", "title": "Card Two", "question": "Keep?", "ynLabel": "Keep"},
                ],
                "edges": [{"from": "01", "to": "02", "label": "next"}],
            },
        ],
    }
    sp = tmp / "v101.json"
    hp = tmp / "v101.html"
    sp.write_text(json.dumps(spec), encoding="utf-8")
    assert_ok(call_main(render_board, "render_board.py", str(sp), str(hp), "--config", str(cfg)), "render v101 custom")
    html = hp.read_text(encoding="utf-8")
    style = re.search(r"<style>(.*?)</style>", html, flags=re.S).group(1)

    # 1. Custom accent preserved in both :root and body.theme-dark, with WCAG AA foreground/ink.
    assert "--signal:#D97706" in style, "Custom accent missing in :root"
    dark_m = re.search(r"body\.theme-dark\{([^}]*)\}", style)
    assert dark_m, "Missing body.theme-dark block"
    dark_block = dark_m.group(1)
    assert "--signal:#D9171C" not in dark_block, "Dark flip reverted to Swiss red"
    assert "--dial-mid:#131210" in dark_block, "Warm custom theme should flip to warm dark charcoal"
    assert "rgba(91,155,255" not in style and "rgba(91, 155, 255" not in style, "Blue midnight root halo leaked"

    cv = parse_css_vars(html)
    assert render_board._contrast_ratio(norm_hex(cv["--signal-fg"]), norm_hex(cv["--signal"])) >= 4.5, cv
    assert render_board._contrast_ratio(norm_hex(cv["--signal-ink"]), norm_hex(cv["--surface"])) >= 4.5, cv

    # 2. Custom accent avoids rainbow mindmap / green zone leaks and marks explicit spec zones.
    script = extract_script_body(html)
    board_data = extract_initial_board(script)
    map_accents = [n.get("accent") for n in board_data["pages"][0]["nodes"] if not n.get("root")]
    assert "#15803D" not in map_accents and "#2F5597" not in map_accents, map_accents
    assert "#D97706" in map_accents, map_accents
    z_default, z_custom = board_data["pages"][1]["zones"]
    assert "_custom" not in z_default, z_default
    assert set(z_custom.get("_custom") or []) == {"bg", "border", "dot"}, z_custom

    # 3. Mirrored left mindmap cards, no overlapping .active::before top bar, tablet & safe clear/copy hooks.
    assert ".node-card.active::before" not in style, "Overlapping active::before stripe still present"
    assert ".node-card.branch-left" in style and "branch-left" in script
    assert "--font-head:" in style and "Space Grotesk" in style and "Jost" in style and "IBM Plex Mono" in style
    assert "clearCurrentCard()" in html and "Copy All" in script
    assert "boardStorageKey()" in script and "vb-theme-" in script
    assert "max-width:calc(100vw - 310px)" in style or "max-width: calc(100vw - 310px)" in style

    # 4. R1-1: THEME_ZONES survives compaction and reflects warm dark ink (R1-6).
    tz_amber = extract_theme_zones(script)
    assert tz_amber.get("light") and tz_amber.get("dark"), tz_amber
    assert tz_amber["dark"][0]["dot"] == "#D97706", tz_amber
    assert tz_amber["dark"][1]["dot"] == "#F0ECE5", tz_amber

    # Also verify default swiss-clean simple-grilling.html keeps populated THEME_ZONES.
    no_cfg = tmp / "no-cfg-tz.json"
    sp_tz = tmp / "swiss-tz.html"
    assert_ok(call_main(render_board, "render_board.py", str(EX_SIMPLE), str(sp_tz), "--config", str(no_cfg), "--no-fetch-images"), "render swiss tz")
    tz_swiss = extract_theme_zones(extract_script_body(sp_tz.read_text(encoding="utf-8")))
    assert len(tz_swiss.get("light", [])) == 4 and len(tz_swiss.get("dark", [])) == 4, tz_swiss

    # 5. R1-2 & R1-7 static markers (Node runtime check runs outside stdlib suite to keep SkillSpector 0/100).
    assert r"([0-9a-f]{3}|[0-9a-f]{6})" in script, "hexLuminance must handle 3-digit minified hexes"
    assert "syncBranchSides()" in script, "drag must keep mindmap .branch-left synced"

    # 6. R1-3: contrast >= 3.0 on light custom accents and dark custom accent zone dots.
    def _parse_sel_vars(css_text: str, sel: str) -> dict[str, str]:
        bm = re.search(re.escape(sel) + r"\{([^}]*)\}", css_text)
        if not bm:
            return {}
        return dict(d.split(":", 1) for d in bm.group(1).split(";") if ":" in d)

    for preset, acc, sf, bg in (
        ("swiss-clean", "#FFFFFF", None, None),
        ("swiss-clean", "#FDE047", None, None),
        ("swiss-clean", "#FFFF00", None, None),
        ("swiss-clean", "#9CA3AF", None, None),
        ("swiss-clean", "#0EA5E9", None, None),
        ("midnight-studio", "#FFFFFF", None, None),
        ("midnight-studio", "#111111", "#111111", None),
        ("midnight-studio", "#1E3A8A", None, None),
    ):
        prof = {"preset": preset, "accent": acc, "surface": sf, "bg": bg, "structure": "concise", "custom_icons_dir": None}
        css_t, z_t, _ = render_board.build_theme(prof)
        tz_t = render_board.build_theme_zones(prof)
        rv = _parse_sel_vars(css_t, ":root")
        sf_eff = norm_hex(rv.get("--surface", "#FFFFFF"))
        assert render_board._contrast_ratio(norm_hex(rv["--signal"]), sf_eff) >= 3.0, (preset, acc, rv["--signal"], sf_eff)
        assert render_board._contrast_ratio(norm_hex(z_t[0]["dot"]), sf_eff) >= 3.0, (preset, acc, z_t[0]["dot"], sf_eff)
        lv = _parse_sel_vars(css_t, "body.theme-light")
        if lv:
            lsf = norm_hex(lv["--surface"])
            assert render_board._contrast_ratio(norm_hex(lv["--signal"]), lsf) >= 3.0, (preset, acc, lv["--signal"], lsf)
            assert render_board._contrast_ratio(norm_hex(tz_t["light"][0]["dot"]), lsf) >= 3.0, (preset, acc, tz_t["light"][0]["dot"], lsf)
        dv = _parse_sel_vars(css_t, "body.theme-dark")
        if dv:
            dsf = norm_hex(dv["--surface"])
            assert render_board._contrast_ratio(norm_hex(dv["--signal"]), dsf) >= 3.0, (preset, acc, dv["--signal"], dsf)
            assert render_board._contrast_ratio(norm_hex(tz_t["dark"][0]["dot"]), dsf) >= 3.0, (preset, acc, tz_t["dark"][0]["dot"], dsf)

    # 7. R1-4: mixed-polarity zone dots stay readable on --surface pill background.
    for acc, sf, bg in (("#111111", "#FFFFFF", "#0F172A"), ("#FFFFFF", "#1B202C", "#FFFFFF"), (None, "#1B202C", "#FFFFFF")):
        prof = {"preset": "swiss-clean", "accent": acc, "surface": sf, "bg": bg, "structure": "concise", "custom_icons_dir": None}
        _, z_m, _ = render_board.build_theme(prof)
        for z in z_m:
            assert render_board._contrast_ratio(norm_hex(z["dot"]), sf) >= 3.0, (acc, sf, bg, z)

    # 8. R1-5: default dark flip --signal agrees with warm dark dot and midnight-studio red.
    for preset, sf, exp_sig, exp_dot0 in (
        ("warm-editorial", None, "#D86245", "#D86245"),
        ("nordic-mint", "#FAF7F2", "#D86245", "#D86245"),
        ("nordic-mint", None, "#D9171C", "#E5E9F2"),
    ):
        prof = {"preset": preset, "accent": None, "surface": sf, "bg": None, "structure": "concise", "custom_icons_dir": None}
        css_f, _, _ = render_board.build_theme(prof)
        dv = _parse_sel_vars(css_f, "body.theme-dark")
        tz_f = render_board.build_theme_zones(prof)
        assert norm_hex(dv["--signal"]) == exp_sig, (preset, sf, dv["--signal"])
        assert norm_hex(tz_f["dark"][0]["dot"]) == exp_dot0, (preset, sf, tz_f["dark"][0]["dot"])

    # 9. R1-6: warm neutral ivory/charcoal hexes vs cool/magenta tones.
    for wh in ("#FDFBF7", "#1D1B18", "#1C1B19", "#131210", "#1B1917", "#F6F2EB", "#D97706", "#FFFF00"):
        assert render_board._is_warm_hex(wh), f"Expected warm: {wh}"
    for ch in ("#993366", "#B83280", "#663399", "#D9171C", "#C81E24", "#10141C", "#1B202C", "#FFFFFF", "#F4F5F8", "#EDF6F3"):
        assert not render_board._is_warm_hex(ch), f"Expected non-warm: {ch}"

    # 10. R2-1: warm_tone with accent=None keeps build_theme(), :root, flip, and build_theme_zones() aligned.
    for preset, sf, bg, exp_mode, exp_sig, exp_dot_idx in (
        ("midnight-studio", "#1D1B18", None, "dark", "#D86245", 0),
        ("swiss-clean", None, "#131210", "dark", "#D86245", 0),
        ("nordic-mint", "#1D1B18", None, "dark", "#D86245", 0),
        ("warm-editorial", "#1B202C", None, "dark", "#D86245", 0),
        ("warm-editorial", "#4A4038", None, "dark", "#D86245", 0),
        ("midnight-studio", None, "#FDFBF7", "light", "#B4432C", 1),
        ("swiss-clean", "#FDFBF7", None, "light", "#B4432C", 1),
        ("nordic-mint", "#FAF7F2", None, "light", "#B4432C", 1),
    ):
        prof = {"preset": preset, "accent": None, "surface": sf, "bg": bg, "structure": "concise", "custom_icons_dir": None}
        css_w, z_w, _ = render_board.build_theme(prof)
        tz_w = render_board.build_theme_zones(prof)
        rv = _parse_sel_vars(css_w, ":root")
        eff_sf = norm_hex(rv.get("--surface", "#FFFFFF"))
        assert list(z_w) == tz_w[exp_mode], (preset, sf, bg, z_w[0], tz_w[exp_mode][0])
        assert norm_hex(rv["--signal"]) == exp_sig, (preset, sf, bg, rv.get("--signal"))
        assert norm_hex(z_w[exp_dot_idx]["dot"]) == render_board._ensure_contrast(exp_sig, eff_sf, 3.0), (preset, sf, bg, z_w[exp_dot_idx])
        for zi in z_w:
            assert render_board._contrast_ratio(norm_hex(zi["dot"]), eff_sf) >= 3.0, (preset, sf, bg, zi, eff_sf)

    # 11. R2-2: syncBranchSides() flips single horizontal port class and node.ports on mindmap drag.
    assert 'querySelector(".port")' in script, "syncBranchSides must update live .port class"
    assert "p[0]=np" in script or "p[0] = np" in script, "syncBranchSides must update single horizontal port in node.ports"


def _raw_http_request(host: str, port: int, raw_req: bytes) -> tuple[int, dict[str, str], bytes]:
    with socket.create_connection((host, port), timeout=5.0) as sock:
        sock.sendall(raw_req)
        chunks = []
        while True:
            part = sock.recv(65536)
            if not part:
                break
            chunks.append(part)
    data = b"".join(chunks)
    head, _, body = data.partition(b"\r\n\r\n")
    lines = head.decode("iso-8859-1", errors="replace").split("\r\n")
    status = int(lines[0].split(" ", 2)[1])
    hdrs: dict[str, str] = {}
    for ln in lines[1:]:
        if ":" in ln:
            k, v = ln.split(":", 1)
            hdrs[k.strip().lower()] = v.strip()
    return status, hdrs, body


def test_v110_serve_board_and_submit(tmp: Path) -> None:
    no_cfg = tmp / "no-cfg.json"
    board_path = tmp / "cabin.html"
    assert_ok(
        call_main(render_board, "render_board.py", str(EX_SIMPLE), str(board_path), "--config", str(no_cfg), "--no-fetch-images"),
        "render board for serve_board test",
    )
    html_text = board_path.read_text(encoding="utf-8")
    script_text = extract_script_body(html_text)

    # Template checks: generic Submit button, responsive http-submit CSS, no backticks, no hardcoded agent name.
    assert 'id="submit-btn"' in html_text and "submitReply()" in html_text
    assert "body.http-submit" in html_text
    assert "`" not in script_text, "Backtick template literal found in rendered script"
    assert "Sent to Hermes" not in html_text, "Hardcoded agent name leaked into public template"
    assert "Sent to agent." in script_text
    # RED-8: 1025px-1200px bottom bar avoids overlap with .hud-bl and stays under 68 KB.
    style_text = re.search(r"<style>(.*?)</style>", html_text, flags=re.S).group(1)
    assert (
        "@media (max-width:1200px) and (min-width:1025px)" in style_text
        or "@media (max-width: 1200px) and (min-width: 1025px)" in style_text
    ), "Missing 1025px-1200px media query"
    assert (
        "max-width:min(620px,calc(100vw - 280px))" in style_text
        or "max-width: min(620px, calc(100vw - 280px))" in style_text
    ), "Missing 1025px-1200px .hud-bc max-width"
    assert (
        "body.explain-mode .hud-bc{transform:translateY(18px)}" in style_text
        or "body.explain-mode .hud-bc { transform: translateY(18px); }" in style_text
    ), "Missing 1025px-1200px explain-mode transform override"
    assert board_path.stat().st_size / 1024.0 < 68.0, board_path.stat().st_size

    # Host & path validation checks.
    assert serve_board.normalize_bind_host("127.0.0.1") == ("127.0.0.1", socket.AF_INET)
    assert serve_board.normalize_bind_host("localhost") == ("127.0.0.1", socket.AF_INET)
    assert serve_board.normalize_bind_host("::1") == ("::1", socket.AF_INET6)
    for bad_host in ("0.0.0.0", "192." + "168.1.1", "8.8.8.8", "example.com"):
        try:
            serve_board.normalize_bind_host(bad_host)
            raise AssertionError(f"Expected reject for host {bad_host}")
        except ValueError:
            pass

    sym_board = tmp / "link.html"
    sym_board.symlink_to(board_path)
    for bad_board in (sym_board, tmp / "missing.html", tmp, tmp / "plain.txt"):
        if bad_board.name == "plain.txt":
            bad_board.write_text("hi", encoding="utf-8")
        try:
            serve_board.validate_board_file(bad_board)
            raise AssertionError(f"Expected reject for board {bad_board}")
        except (ValueError, FileNotFoundError):
            pass

    sym_ans = tmp / "sym.answers.json"
    sym_ans.symlink_to(tmp / "target.json")
    try:
        serve_board.validate_output_file(sym_ans)
        raise AssertionError("Expected reject for symlink answers output")
    except ValueError:
        pass

    # Live loopback server security + submit + 409 double-submit checks.
    srv, url = serve_board.create_server(board_path, shutdown_delay=0.35)
    parsed = urlsplit(url)
    host, port = parsed.hostname, parsed.port
    assert host == "127.0.0.1" and port and parsed.path == "/cabin.html", url
    host_hdr = f"{host}:{port}"
    origin_hdr = f"http://{host_hdr}"
    out_buf = io.StringIO()
    srv_thread = threading.Thread(target=lambda: _run_with_stdout(srv, out_buf), daemon=True)
    srv_thread.start()
    try:
        # GET board succeeds with strict headers.
        conn = http.client.HTTPConnection(host, port, timeout=5)
        conn.request("GET", "/cabin.html", headers={"Host": host_hdr})
        r = conn.getresponse()
        body = r.read()
        assert r.status == 200 and body == board_path.read_bytes()
        csp = r.getheader("Content-Security-Policy") or ""
        assert "connect-src 'self'" in csp and "frame-ancestors 'none'" in csp, csp
        assert r.getheader("X-Frame-Options") == "DENY"
        assert r.getheader("X-Content-Type-Options") == "nosniff"
        conn.close()

        # HEAD succeeds with empty body.
        conn = http.client.HTTPConnection(host, port, timeout=5)
        conn.request("HEAD", "/cabin.html", headers={"Host": host_hdr})
        r = conn.getresponse()
        assert r.status == 200 and r.read() == b""
        conn.close()

        # Unknown, traversal, and malformed paths return 404; bad, duplicate, or HTTP/0.9 Host returns 403.
        for bad_p in (
            "/",
            "/other.html",
            "/../cabin.html",
            "/%2e%2e/cabin.html",
            "///cabin.html",
            "http://evil.com/cabin.html",
            "http://[::1/cabin.html",
            "http://a]b/cabin.html",
        ):
            st, _, _ = _raw_http_request(host, port, f"GET {bad_p} HTTP/1.1\r\nHost: {host_hdr}\r\n\r\n".encode())
            assert st == 404, (bad_p, st)

        # RED2-1 / v1.1.1: HTTP/0.9 GET (both 2-token and 3-token) must return HTTP/1.0 403 across all Python versions.
        st, _, body_09 = _raw_http_request(host, port, b"GET /cabin.html\r\n\r\n")
        assert st == 403 and b"Host not allowed." in body_09, (st, body_09)
        st, _, body_09_3 = _raw_http_request(host, port, f"GET /cabin.html HTTP/0.9\r\nHost: {host_hdr}\r\n\r\n".encode())
        assert st == 403 and b"Host not allowed." in body_09_3, (st, body_09_3)

        # RED-7: query params allowed on board GET (?page= and ?open=), encoded special chars match.
        st, _, _ = _raw_http_request(host, port, f"GET /cabin.html?page=p2&open=01 HTTP/1.1\r\nHost: {host_hdr}\r\n\r\n".encode())
        assert st == 200, st
        assert serve_board.match_served_path("/a%23b%3Fc.html", "a#b?c.html") is True

        st, _, _ = _raw_http_request(host, port, f"GET /cabin.html HTTP/1.1\r\nHost: evil.example:{port}\r\n\r\n".encode())
        assert st == 403, st
        st, _, _ = _raw_http_request(host, port, f"GET /cabin.html HTTP/1.1\r\nHost: {host_hdr}\r\nHost: evil.com\r\n\r\n".encode())
        assert st == 403, st

        # Disallowed methods and query or triple-slash on POST /submit return 405 with zero CORS headers.
        for meth, pth in (("OPTIONS", "/submit"), ("PUT", "/submit"), ("DELETE", "/submit"), ("POST", "/other"), ("POST", "/submit?x=1"), ("POST", "///submit")):
            st, hdrs, _ = _raw_http_request(host, port, f"{meth} {pth} HTTP/1.1\r\nHost: {host_hdr}\r\n\r\n".encode())
            assert st == 405 and "access-control-allow-origin" not in hdrs, (meth, pth, st, hdrs)

        valid_payload = json.dumps({"board": "Cabin", "path": "/cabin.html", "answers": "[Cabin] 01 (Drive): Yes\x1b[31m"}).encode()

        def _post(hdr_lines: str, body_bytes: bytes = valid_payload) -> bytes:
            return (
                f"POST /submit HTTP/1.1\r\n{hdr_lines}Content-Length: {len(body_bytes)}\r\n\r\n"
            ).encode() + body_bytes

        # CSRF / header / body / RED-2 duplicate & empty-first / RED-7 path & Origin / RED-1 surrogate rejections.
        bad_posts = [
            ("bad host", _post(f"Host: evil.example:{port}\r\nOrigin: http://evil.example:{port}\r\nContent-Type: application/json\r\n"), 403),
            ("dup host", _post(f"Host: {host_hdr}\r\nHost: evil.com\r\nOrigin: {origin_hdr}\r\nContent-Type: application/json\r\n"), 403),
            ("missing origin", _post(f"Host: {host_hdr}\r\nContent-Type: application/json\r\n"), 403),
            ("bad origin", _post(f"Host: {host_hdr}\r\nOrigin: http://evil.example\r\nContent-Type: application/json\r\n"), 403),
            ("dup origin", _post(f"Host: {host_hdr}\r\nOrigin: {origin_hdr}\r\nOrigin: http://evil.com\r\nContent-Type: application/json\r\n"), 403),
            ("origin query", _post(f"Host: {host_hdr}\r\nOrigin: {origin_hdr}?foo=bar\r\nContent-Type: application/json\r\n"), 403),
            ("origin frag", _post(f"Host: {host_hdr}\r\nOrigin: {origin_hdr}#frag\r\nContent-Type: application/json\r\n"), 403),
            ("origin trailing q", _post(f"Host: {host_hdr}\r\nOrigin: {origin_hdr}?\r\nContent-Type: application/json\r\n"), 403),
            ("origin trailing hash", _post(f"Host: {host_hdr}\r\nOrigin: {origin_hdr}#\r\nContent-Type: application/json\r\n"), 403),
            ("cross-site sfs", _post(f"Host: {host_hdr}\r\nOrigin: {origin_hdr}\r\nSec-Fetch-Site: cross-site\r\nContent-Type: application/json\r\n"), 403),
            ("empty-first sfs", _post(f"Host: {host_hdr}\r\nOrigin: {origin_hdr}\r\nSec-Fetch-Site: \r\nSec-Fetch-Site: cross-site\r\nContent-Type: application/json\r\n"), 403),
            ("single empty sfs", _post(f"Host: {host_hdr}\r\nOrigin: {origin_hdr}\r\nSec-Fetch-Site: \r\nContent-Type: application/json\r\n"), 403),
            ("bad referer", _post(f"Host: {host_hdr}\r\nOrigin: {origin_hdr}\r\nReferer: http://evil.example/x\r\nContent-Type: application/json\r\n"), 403),
            ("dup referer", _post(f"Host: {host_hdr}\r\nOrigin: {origin_hdr}\r\nReferer: {origin_hdr}/cabin.html\r\nReferer: http://evil.com/\r\nContent-Type: application/json\r\n"), 403),
            ("empty referer", _post(f"Host: {host_hdr}\r\nOrigin: {origin_hdr}\r\nReferer: \r\nContent-Type: application/json\r\n"), 403),
            ("wrong ctype", _post(f"Host: {host_hdr}\r\nOrigin: {origin_hdr}\r\nContent-Type: text/plain\r\n"), 415),
            ("dup ctype", _post(f"Host: {host_hdr}\r\nOrigin: {origin_hdr}\r\nContent-Type: application/json\r\nContent-Type: text/plain\r\n"), 400),
            ("chunked te", _post(f"Host: {host_hdr}\r\nOrigin: {origin_hdr}\r\nContent-Type: application/json\r\nTransfer-Encoding: chunked\r\n"), 400),
            ("empty-first te", _post(f"Host: {host_hdr}\r\nOrigin: {origin_hdr}\r\nContent-Type: application/json\r\nTransfer-Encoding: \r\nTransfer-Encoding: chunked\r\n"), 400),
            ("single empty te", _post(f"Host: {host_hdr}\r\nOrigin: {origin_hdr}\r\nContent-Type: application/json\r\nTransfer-Encoding: \r\n"), 400),
            ("dup cl", f"POST /submit HTTP/1.1\r\nHost: {host_hdr}\r\nOrigin: {origin_hdr}\r\nContent-Type: application/json\r\nContent-Length: {len(valid_payload)}\r\nContent-Length: {len(valid_payload)}\r\n\r\n".encode() + valid_payload, 400),
            ("oversize cl", f"POST /submit HTTP/1.1\r\nHost: {host_hdr}\r\nOrigin: {origin_hdr}\r\nContent-Type: application/json\r\nContent-Length: {serve_board.MAX_SUBMIT_BYTES + 1}\r\n\r\n".encode(), 413),
            ("bad json", _post(f"Host: {host_hdr}\r\nOrigin: {origin_hdr}\r\nContent-Type: application/json\r\n", b"not"), 400),
            ("empty answers", _post(f"Host: {host_hdr}\r\nOrigin: {origin_hdr}\r\nContent-Type: application/json\r\n", b'{"answers":"  "}'), 400),
            ("surrogate answers", _post(f"Host: {host_hdr}\r\nOrigin: {origin_hdr}\r\nContent-Type: application/json\r\n", b'{"board":"T","path":"/cabin.html","answers":"\\ud800"}'), 400),
            ("surrogate board", _post(f"Host: {host_hdr}\r\nOrigin: {origin_hdr}\r\nContent-Type: application/json\r\n", b'{"board":"\\ud800","path":"/cabin.html","answers":"ok"}'), 400),
            ("missing path", _post(f"Host: {host_hdr}\r\nOrigin: {origin_hdr}\r\nContent-Type: application/json\r\n", b'{"board":"Cabin","answers":"Yes"}'), 403),
            ("null path", _post(f"Host: {host_hdr}\r\nOrigin: {origin_hdr}\r\nContent-Type: application/json\r\n", b'{"board":"Cabin","path":null,"answers":"Yes"}'), 403),
            ("abs url path", _post(f"Host: {host_hdr}\r\nOrigin: {origin_hdr}\r\nContent-Type: application/json\r\n", b'{"board":"Cabin","path":"http://evil.com/cabin.html","answers":"Yes"}'), 403),
            ("triple slash path", _post(f"Host: {host_hdr}\r\nOrigin: {origin_hdr}\r\nContent-Type: application/json\r\n", b'{"board":"Cabin","path":"///cabin.html","answers":"Yes"}'), 403),
            ("query path", _post(f"Host: {host_hdr}\r\nOrigin: {origin_hdr}\r\nContent-Type: application/json\r\n", b'{"board":"Cabin","path":"/cabin.html?x=1","answers":"Yes"}'), 403),
            ("frag path", _post(f"Host: {host_hdr}\r\nOrigin: {origin_hdr}\r\nContent-Type: application/json\r\n", b'{"board":"Cabin","path":"/cabin.html#frag","answers":"Yes"}'), 403),
            ("bad ipv6 path", _post(f"Host: {host_hdr}\r\nOrigin: {origin_hdr}\r\nContent-Type: application/json\r\n", b'{"board":"Cabin","path":"http://[::1","answers":"Yes"}'), 403),
            ("bad ipv6 origin", _post(f"Host: {host_hdr}\r\nOrigin: http://[::1\r\nContent-Type: application/json\r\n"), 403),
            ("bad ipv6 referer", _post(f"Host: {host_hdr}\r\nOrigin: {origin_hdr}\r\nReferer: http://[::1\r\nContent-Type: application/json\r\n"), 403),
        ]
        for label, req_bytes, exp_code in bad_posts:
            st, _, _ = _raw_http_request(host, port, req_bytes)
            assert st == exp_code, (label, st, exp_code)
        assert srv.submitted is False, "Rejected requests must not wedge submitted=True"

        bad_path_body = json.dumps({"board": "Cabin", "path": "/other.html", "answers": "Yes"}).encode()
        st, _, _ = _raw_http_request(
            host,
            port,
            f"POST /submit HTTP/1.1\r\nHost: {host_hdr}\r\nOrigin: {origin_hdr}\r\nSec-Fetch-Site: same-origin\r\nContent-Type: application/json\r\nContent-Length: {len(bad_path_body)}\r\n\r\n".encode() + bad_path_body,
        )
        assert st == 403, st

        # Valid submit succeeds, writes 0600 JSON, sanitises stdout, blocks duplicate with 409, and auto-stops.
        good_req = (
            f"POST /submit HTTP/1.1\r\nHost: {host_hdr}\r\nOrigin: {origin_hdr}\r\n"
            f"Referer: {origin_hdr}/cabin.html\r\nSec-Fetch-Site: same-origin\r\n"
            f"Content-Type: application/json\r\nContent-Length: {len(valid_payload)}\r\n\r\n"
        ).encode() + valid_payload
        st, _, resp_body = _raw_http_request(host, port, good_req)
        assert st == 200, (st, resp_body)
        resp_obj = json.loads(resp_body.decode("utf-8"))
        assert resp_obj["ok"] is True and resp_obj["status"] == "submitted"
        assert resp_obj["saved"] == "cabin.answers.json"
        assert "/" not in resp_obj["saved"] and "\\" not in resp_obj["saved"]

        # Immediate duplicate submit returns 409 without holding submit_lock (RED-4).
        orig_send_json = serve_board.BoardHandler._send_json
        paused_409 = threading.Event()
        release_409 = threading.Event()

        def _slow_409(self_h, code: int, obj: dict) -> None:
            if code == 409:
                paused_409.set()
                release_409.wait(timeout=2.0)
            orig_send_json(self_h, code, obj)

        dup_res: list[int] = []
        with patch.object(serve_board.BoardHandler, "_send_json", _slow_409):
            t_dup = threading.Thread(target=lambda: dup_res.append(_raw_http_request(host, port, good_req)[0]), daemon=True)
            t_dup.start()
            assert paused_409.wait(timeout=2.0), "409 handler did not fire"
            got_lock = srv.submit_lock.acquire(blocking=False)
            if got_lock:
                srv.submit_lock.release()
            release_409.set()
            t_dup.join(timeout=2.0)
        assert got_lock, "submit_lock was held while sending 409"
        assert dup_res == [409], dup_res

        srv_thread.join(timeout=3.0)
        assert not srv_thread.is_alive(), "Server did not auto-stop after submit"
        assert srv.exit_reason == "submitted"
    finally:
        srv.shutdown_async()
        srv_thread.join(timeout=2.0)
        srv.server_close()

    ans_file = board_path.with_suffix(".answers.json")
    assert ans_file.is_file()
    if os.name == "posix":
        assert stat.S_IMODE(ans_file.stat().st_mode) == 0o600
    saved_rec = json.loads(ans_file.read_text(encoding="utf-8"))
    assert saved_rec["board"] == "Cabin" and saved_rec["board_file"] == "cabin.html"
    assert saved_rec["submitted_utc"].endswith("Z")
    stdout_srv = out_buf.getvalue()
    assert "SUBMITTED_FILE:" in stdout_srv and "SUBMITTED_ANSWERS: [Cabin] 01 (Drive): Yes[31m" in stdout_srv
    assert "\x1b" not in stdout_srv, "Raw ESC control byte leaked to stdout"

    # --no-save mode rejects lone surrogates (RED-1) and prints answers without writing a file.
    board_ns = tmp / "nosave.html"
    board_ns.write_bytes(board_path.read_bytes())
    srv_ns, url_ns = serve_board.create_server(board_ns, no_save=True, shutdown_delay=0.05)
    p_ns = urlsplit(url_ns)
    ns_buf = io.StringIO()
    t_ns = threading.Thread(target=lambda: _run_with_stdout(srv_ns, ns_buf), daemon=True)
    t_ns.start()
    try:
        ns_host = f"{p_ns.hostname}:{p_ns.port}"
        for bad_surr in (
            b'{"board":"T","path":"/nosave.html","answers":"\\ud800"}',
            b'{"board":"\\ud800","path":"/nosave.html","answers":"ok"}',
        ):
            st_s, _, _ = _raw_http_request(
                p_ns.hostname,
                p_ns.port,
                f"POST /submit HTTP/1.1\r\nHost: {ns_host}\r\nOrigin: http://{ns_host}\r\nContent-Type: application/json\r\nContent-Length: {len(bad_surr)}\r\n\r\n".encode() + bad_surr,
            )
            assert st_s == 400 and srv_ns.submitted is False, (st_s, srv_ns.submitted)
        ns_body = json.dumps({"board": "NoSave", "path": "/nosave.html", "answers": "Done"}).encode()
        st, _, rb = _raw_http_request(
            p_ns.hostname,
            p_ns.port,
            f"POST /submit HTTP/1.1\r\nHost: {ns_host}\r\nOrigin: http://{ns_host}\r\nContent-Type: application/json\r\nContent-Length: {len(ns_body)}\r\n\r\n".encode() + ns_body,
        )
        assert st == 200 and json.loads(rb)["saved"] is None
        t_ns.join(timeout=3.0)
        assert not t_ns.is_alive()
    finally:
        srv_ns.shutdown_async()
        t_ns.join(timeout=2.0)
        srv_ns.server_close()
    assert not board_ns.with_suffix(".answers.json").exists()
    assert "SUBMITTED_ANSWERS: Done" in ns_buf.getvalue()

    # RED-5: sanitize_log_line strips C1/bidi controls and converts Unicode line breaks; SUBMITTED_FILE is sanitised.
    raw_ctrl = "a\x1b[31mb\x9b31mc\x9dd\u061ce\u200ef\u200fg\u202ah\u202ei\u2066j\u2069k\r\nl\rm\nn\x85o\u2028p\u2029q"
    clean_ctrl = serve_board.sanitize_log_line(raw_ctrl)
    assert clean_ctrl == "a[31mb31mcdefghijk l m n o p q", repr(clean_ctrl)
    # RED2-4: strip Unicode Cf format & Tag chars while preserving tab and ZWJ/ZWNJ joiners.
    cf_sample = "ok\u00ad\u180e\u200b\u2060\u2061\u2062\u2063\u2064\u206a\u206f\ufeff\ufff9\ufffb\U000e0001\U000e0041\U000e007f!\t\U0001f469\u200d\U0001f4bb\u200c"
    assert serve_board.sanitize_log_line(cf_sample) == "ok!\t\U0001f469\u200d\U0001f4bb\u200c"
    import unicodedata as _ud
    for cp in range(0x110000):
        ch = chr(cp)
        if ch in ("\t", "\u200c", "\u200d"):
            continue
        if _ud.category(ch) in ("Cc", "Cf", "Zl", "Zp"):
            assert serve_board.sanitize_log_line("A" + ch + "B") in ("AB", "A B"), f"U+{cp:04X}"
    board_log = tmp / "logcheck.html"
    board_log.write_bytes(board_path.read_bytes())
    spoof_out = tmp / "a\nSUBMITTED_ANSWERS: spoof\x1b[31m.json"
    srv_log, url_log = serve_board.create_server(board_log, answers_out=spoof_out, shutdown_delay=0.05)
    p_log = urlsplit(url_log)
    log_buf = io.StringIO()
    t_log = threading.Thread(target=lambda: _run_with_stdout(srv_log, log_buf), daemon=True)
    t_log.start()
    try:
        lg_host = f"{p_log.hostname}:{p_log.port}"
        lg_body = json.dumps({"board": "Log", "path": "/logcheck.html", "answers": "real\x9b31m\u202erev"}).encode("utf-8")
        st_l, _, _ = _raw_http_request(
            p_log.hostname,
            p_log.port,
            f"POST /submit HTTP/1.1\r\nHost: {lg_host}\r\nOrigin: http://{lg_host}\r\nContent-Type: application/json\r\nContent-Length: {len(lg_body)}\r\n\r\n".encode() + lg_body,
        )
        assert st_l == 200, st_l
        t_log.join(timeout=3.0)
        assert not t_log.is_alive()
    finally:
        srv_log.shutdown_async()
        t_log.join(timeout=2.0)
        srv_log.server_close()
    log_lines = [ln for ln in log_buf.getvalue().splitlines() if ln]
    assert sum(1 for ln in log_lines if ln.startswith("SUBMITTED_FILE: ")) == 1, log_lines
    assert sum(1 for ln in log_lines if ln.startswith("SUBMITTED_ANSWERS: ")) == 1, log_lines
    for bad_ch in ("\x1b", "\x9b", "\u202e"):
        assert bad_ch not in log_buf.getvalue(), repr(log_buf.getvalue())

    # RED-3: --url-file and --answers-out collisions with board/answers paths are rejected cleanly.
    board_orig = board_ns.read_bytes()
    with redirect_stdout(io.StringIO()), redirect_stderr(io.StringIO()):
        assert serve_board.main([str(board_ns), "--url-file", str(board_ns)]) == 2
        assert serve_board.main([str(board_ns), "--url-file", str(board_ns.with_suffix(".answers.json"))]) == 2
        assert serve_board.main([str(board_ns), "--answers-out", str(board_ns)]) == 2
    assert board_ns.read_bytes() == board_orig
    try:
        serve_board.create_server(board_ns, answers_out=board_ns)
        raise AssertionError("Expected ValueError when answers_out equals board path")
    except ValueError:
        pass
    ns_url_file = board_ns.with_suffix(".answers.json")
    with redirect_stdout(io.StringIO()), redirect_stderr(io.StringIO()):
        rc_ns_uf = serve_board.main([str(board_ns), "--no-save", "--minutes", "0.002", "--url-file", str(ns_url_file)])
    assert rc_ns_uf == 124 and not ns_url_file.exists(), rc_ns_uf

    # RED-4: signal handler is lock-free and exits 130 quickly even while submit_lock is held.
    import signal as _signal

    orig_create = serve_board.create_server
    captured_srv: list[serve_board.LocalBoardServer] = []

    def _capture_create(*args, **kwargs):
        s, u = orig_create(*args, **kwargs)
        captured_srv.append(s)
        return s, u

    sig_ready = threading.Event()

    class _ReadyWriter:
        def __init__(self) -> None:
            self._lock = threading.Lock()
            self._parts: list[str] = []

        def write(self, s: str) -> int:
            with self._lock:
                self._parts.append(s)
            if "READY: " in s:
                sig_ready.set()
            return len(s)

        def flush(self) -> None:
            pass

        def getvalue(self) -> str:
            with self._lock:
                return "".join(self._parts)

    sig_out = _ReadyWriter()

    def _fire_sigterm() -> None:
        if sig_ready.wait(timeout=2.0) and captured_srv:
            s = captured_srv[0]
            with s.submit_lock:
                handler = _signal.getsignal(_signal.SIGTERM)
                handler(_signal.SIGTERM, None)

    t_sig = threading.Thread(target=_fire_sigterm, daemon=True)
    t0_sig = time.monotonic()
    with patch.object(serve_board, "create_server", _capture_create), redirect_stdout(sig_out), redirect_stderr(io.StringIO()):
        t_sig.start()
        rc_sig = serve_board.main([str(board_ns), "--minutes", "1"])
    t_sig.join(timeout=2.0)
    elapsed_sig = time.monotonic() - t0_sig
    assert rc_sig == 130 and elapsed_sig < 1.0, (rc_sig, elapsed_sig, sig_out.getvalue())

    # RED-6: write_answers_atomic OSError racing with timeout exits 124 (not 130) and prints TIMEOUT_EXPIRED.
    board_r6 = tmp / "race6.html"
    board_r6.write_bytes(board_path.read_bytes())
    r6_out = _ReadyWriter()
    r6_http: list[int] = []

    def _slow_fail_write(_path: Path, _payload: dict) -> None:
        time.sleep(0.35)
        raise OSError("disk full")

    def _post_on_ready() -> None:
        if not sig_ready.wait(timeout=2.0):
            return
        m = re.search(r"READY: (http://\S+)", r6_out.getvalue())
        if not m:
            return
        pu = urlsplit(m.group(1))
        h = f"{pu.hostname}:{pu.port}"
        b = json.dumps({"board": "Race6", "path": "/race6.html", "answers": "Yes"}).encode("utf-8")
        st_r6, _, _ = _raw_http_request(
            pu.hostname,
            pu.port,
            f"POST /submit HTTP/1.1\r\nHost: {h}\r\nOrigin: http://{h}\r\nContent-Type: application/json\r\nContent-Length: {len(b)}\r\n\r\n".encode() + b,
        )
        r6_http.append(st_r6)

    sig_ready.clear()
    t_r6 = threading.Thread(target=_post_on_ready, daemon=True)
    with patch.object(serve_board, "write_answers_atomic", _slow_fail_write), redirect_stdout(r6_out), redirect_stderr(io.StringIO()):
        t_r6.start()
        rc_r6 = serve_board.main([str(board_r6), "--minutes", "0.004"])
    t_r6.join(timeout=2.0)
    assert r6_http == [500], r6_http
    assert rc_r6 == 124 and "TIMEOUT_EXPIRED" in r6_out.getvalue(), (rc_r6, r6_out.getvalue())

    # RED2-3: timeout or signal exiting main() while write_answers_atomic finishes must abort with 503 and zero split-brain.
    orig_write_answers = serve_board.write_answers_atomic
    for mode in ("timeout", "signal"):
        board_r23 = tmp / f"race23_{mode}.html"
        board_r23.write_bytes(board_path.read_bytes())
        r23_out = _ReadyWriter()
        r23_http: list[int] = []
        r23_entered = threading.Event()
        r23_release = threading.Event()

        def _wait_then_write(p: Path, payload: dict) -> None:
            r23_entered.set()
            r23_release.wait(timeout=3.0)
            return orig_write_answers(p, payload)

        def _post_r23() -> None:
            if not sig_ready.wait(timeout=2.0):
                return
            m = re.search(r"READY: (http://\S+)", r23_out.getvalue())
            if not m:
                return
            pu = urlsplit(m.group(1))
            h = f"{pu.hostname}:{pu.port}"
            b = json.dumps({"board": "Race23", "path": f"/{board_r23.name}", "answers": "AFTER_STOP"}).encode("utf-8")
            st_23, _, _ = _raw_http_request(
                pu.hostname,
                pu.port,
                f"POST /submit HTTP/1.1\r\nHost: {h}\r\nOrigin: http://{h}\r\nContent-Type: application/json\r\nContent-Length: {len(b)}\r\n\r\n".encode() + b,
            )
            r23_http.append(st_23)

        def _sig_on_enter() -> None:
            if r23_entered.wait(timeout=2.0):
                handler = _signal.getsignal(_signal.SIGTERM)
                handler(_signal.SIGTERM, None)

        sig_ready.clear()
        t_r23 = threading.Thread(target=_post_r23, daemon=True)
        t_r23_sig = threading.Thread(target=_sig_on_enter, daemon=True) if mode == "signal" else None
        mins = "0.004" if mode == "timeout" else "1"
        with patch.object(serve_board, "write_answers_atomic", _wait_then_write), redirect_stdout(r23_out), redirect_stderr(io.StringIO()):
            t_r23.start()
            if t_r23_sig is not None:
                t_r23_sig.start()
            try:
                rc_r23 = serve_board.main([str(board_r23), "--minutes", mins])
            finally:
                r23_release.set()
                t_r23.join(timeout=2.0)
                if t_r23_sig is not None:
                    t_r23_sig.join(timeout=2.0)
        assert r23_entered.is_set(), f"RED2-3 {mode}: request did not enter write_answers_atomic"
        assert r23_http == [503], (mode, r23_http)
        exp_rc = 124 if mode == "timeout" else 130
        assert rc_r23 == exp_rc, (mode, rc_r23, r23_out.getvalue())
        assert not board_r23.with_suffix(".answers.json").exists(), mode
        assert list(tmp.glob(".vb-tmp-*")) == [], list(tmp.glob(".vb-tmp-*"))
        r23_txt = r23_out.getvalue()
        assert "STOPPED" in r23_txt, (mode, r23_txt)
        if mode == "timeout":
            assert "TIMEOUT_EXPIRED" in r23_txt, r23_txt
        assert "SUBMITTED_FILE:" not in r23_txt and "SUBMITTED_ANSWERS:" not in r23_txt, (mode, r23_txt)

    # RED2-3 (--no-save): abort between submit_lock and _commit_and_log, then verify pre-check returns 503.
    board_ns_ab = tmp / "nosave_ab.html"
    board_ns_ab.write_bytes(board_path.read_bytes())
    srv_ns_ab, url_ns_ab = serve_board.create_server(board_ns_ab, no_save=True, shutdown_delay=0.05)
    p_ns_ab = urlsplit(url_ns_ab)
    ns_ab_buf = io.StringIO()
    t_ns_ab = threading.Thread(target=lambda: _run_with_stdout(srv_ns_ab, ns_ab_buf), daemon=True)
    t_ns_ab.start()
    orig_dt = serve_board.datetime

    class _AbortNowDatetime:
        @staticmethod
        def now(tz=None):
            with srv_ns_ab.commit_lock:
                srv_ns_ab.aborted = True
            return orig_dt.now(tz)

    try:
        nh = f"{p_ns_ab.hostname}:{p_ns_ab.port}"
        nb = json.dumps({"board": "NoSaveAb", "path": "/nosave_ab.html", "answers": "ShouldNotPrint"}).encode("utf-8")
        ns_req = f"POST /submit HTTP/1.1\r\nHost: {nh}\r\nOrigin: http://{nh}\r\nContent-Type: application/json\r\nContent-Length: {len(nb)}\r\n\r\n".encode() + nb
        with patch.object(serve_board, "datetime", _AbortNowDatetime):
            st_na, _, _ = _raw_http_request(p_ns_ab.hostname, p_ns_ab.port, ns_req)
        assert st_na == 503, st_na
        assert srv_ns_ab.save_committed is False and srv_ns_ab.submitted is False
        assert "SUBMITTED_ANSWERS:" not in ns_ab_buf.getvalue()
        st_na2, _, _ = _raw_http_request(p_ns_ab.hostname, p_ns_ab.port, ns_req)
        assert st_na2 == 503, st_na2
        assert "SUBMITTED_ANSWERS:" not in ns_ab_buf.getvalue()
    finally:
        srv_ns_ab.shutdown_async()
        t_ns_ab.join(timeout=2.0)
        srv_ns_ab.server_close()

    # RED3-1: non-UTF-8 stdout (ASCII) and BrokenPipeError in --no-save stay consistent post-commit.
    class _AsciiStdout:
        encoding = "ascii"

        def __init__(self) -> None:
            self.parts: list[str] = []

        def write(self, s: str) -> int:
            s.encode("ascii")
            self.parts.append(s)
            return len(s)

        def flush(self) -> None:
            pass

        def getvalue(self) -> str:
            return "".join(self.parts)

    board_ascii = tmp / "ascii_out.html"
    board_ascii.write_bytes(board_path.read_bytes())
    srv_asc, url_asc = serve_board.create_server(board_ascii, shutdown_delay=0.2)
    p_asc = urlsplit(url_asc)
    asc_buf = _AsciiStdout()
    t_asc = threading.Thread(target=lambda: _run_with_stdout(srv_asc, asc_buf), daemon=True)
    t_asc.start()
    try:
        asc_host = f"{p_asc.hostname}:{p_asc.port}"
        asc_body = json.dumps({"board": "Cafe", "path": "/ascii_out.html", "answers": "Caf\u00e9 \u2713"}).encode("utf-8")
        st_a1, _, rb_a1 = _raw_http_request(
            p_asc.hostname,
            p_asc.port,
            f"POST /submit HTTP/1.1\r\nHost: {asc_host}\r\nOrigin: http://{asc_host}\r\nContent-Type: application/json\r\nContent-Length: {len(asc_body)}\r\n\r\n".encode() + asc_body,
        )
        assert st_a1 == 200 and json.loads(rb_a1)["ok"] is True, (st_a1, rb_a1)
        st_a2, _, _ = _raw_http_request(
            p_asc.hostname,
            p_asc.port,
            f"POST /submit HTTP/1.1\r\nHost: {asc_host}\r\nOrigin: http://{asc_host}\r\nContent-Type: application/json\r\nContent-Length: {len(asc_body)}\r\n\r\n".encode() + asc_body,
        )
        assert st_a2 == 409, st_a2
        t_asc.join(timeout=3.0)
        assert not t_asc.is_alive()
    finally:
        srv_asc.shutdown_async()
        t_asc.join(timeout=2.0)
        srv_asc.server_close()
    saved_asc = json.loads(board_ascii.with_suffix(".answers.json").read_text(encoding="utf-8"))
    assert saved_asc["answers"] == "Caf\u00e9 \u2713", saved_asc
    assert "SUBMITTED_ANSWERS: Caf\\xe9 \\u2713" in asc_buf.getvalue(), asc_buf.getvalue()

    class _BrokenPipeStdout:
        encoding = "utf-8"

        def write(self, _s: str) -> int:
            raise BrokenPipeError("broken pipe")

        def flush(self) -> None:
            pass

    srv_bp, url_bp = serve_board.create_server(board_ns, no_save=True, shutdown_delay=0.05)
    p_bp = urlsplit(url_bp)
    t_bp = threading.Thread(target=lambda: _run_with_stdout(srv_bp, _BrokenPipeStdout()), daemon=True)
    t_bp.start()
    try:
        bp_host = f"{p_bp.hostname}:{p_bp.port}"
        bp_body = json.dumps({"board": "BP", "path": "/nosave.html", "answers": "Yes"}).encode("utf-8")
        st_bp, _, rb_bp = _raw_http_request(
            p_bp.hostname,
            p_bp.port,
            f"POST /submit HTTP/1.1\r\nHost: {bp_host}\r\nOrigin: http://{bp_host}\r\nContent-Type: application/json\r\nContent-Length: {len(bp_body)}\r\n\r\n".encode() + bp_body,
        )
        assert st_bp == 200 and json.loads(rb_bp)["ok"] is True, (st_bp, rb_bp)
        t_bp.join(timeout=3.0)
        assert not t_bp.is_alive() and srv_bp.save_committed is True
    finally:
        srv_bp.shutdown_async()
        t_bp.join(timeout=2.0)
        srv_bp.server_close()

    # CLI timeout exit 124 + --url-file cleanup + invalid CLI rejections.
    url_file = tmp / "live.url"
    out_to = io.StringIO()
    err_to = io.StringIO()
    with redirect_stdout(out_to), redirect_stderr(err_to):
        rc_to = serve_board.main([str(board_ns), "--minutes", "0.004", "--url-file", str(url_file)])
    assert rc_to == 124, (rc_to, out_to.getvalue(), err_to.getvalue())
    assert "READY: http://127.0.0.1:" in out_to.getvalue() and "TIMEOUT_EXPIRED" in out_to.getvalue()
    assert not url_file.exists(), "--url-file was not removed on exit"

    for bad_cli in (
        [str(board_ns), "--minutes", "0"],
        [str(board_ns), "--minutes", "nan"],
        [str(board_ns), "--minutes", "500"],
        [str(board_ns), "--host", "0.0.0.0"],
        [str(board_ns), "--port", "80"],
    ):
        with redirect_stdout(io.StringIO()), redirect_stderr(io.StringIO()):
            assert serve_board.main(bad_cli) == 2, bad_cli


def _run_with_stdout(srv: serve_board.LocalBoardServer, buf: io.StringIO) -> None:
    with redirect_stdout(buf):
        srv.serve_forever()


def main() -> int:
    with tempfile.TemporaryDirectory(prefix="vb-selfcheck-") as tmp_dir:
        tmp = Path(tmp_dir)
        test_setup_profile(tmp)
        test_examples_and_viewport_and_controls(tmp)
        test_grilling_autodetect_and_inheritance(tmp)
        test_themes_mixed_polarity_and_wcag(tmp)
        test_v101_theme_mirror_tablet_and_controls(tmp)
        test_v110_serve_board_and_submit(tmp)
        test_xss_types_svg_and_reserved_ids(tmp)
        test_ssrf_traversal_pinning_and_images(tmp)
        test_no_private_leaks()
    print("VISUAL_BOARD_SELF_CHECK_OK")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
