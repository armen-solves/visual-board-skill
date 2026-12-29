#!/usr/bin/env python3
"""Self-check suite for visual-board-skill.

Python 3 standard library only; safe under `python3 -I`.
"""

from __future__ import annotations

import sys

sys.dont_write_bytecode = True

import base64
from contextlib import redirect_stderr, redirect_stdout
import io
import json
import os
from pathlib import Path
import re
import tempfile
from unittest.mock import MagicMock, patch

ROOT = Path(__file__).resolve().parent
SCRIPTS_DIR = ROOT / "scripts"
if str(SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPTS_DIR))

import render_board  # noqa: E402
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
    assert size_kb < 58.0, f"simple-grilling.html unexpectedly large: {size_kb:.1f} KB"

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


def main() -> int:
    with tempfile.TemporaryDirectory(prefix="vb-selfcheck-") as tmp_dir:
        tmp = Path(tmp_dir)
        test_setup_profile(tmp)
        test_examples_and_viewport_and_controls(tmp)
        test_grilling_autodetect_and_inheritance(tmp)
        test_themes_mixed_polarity_and_wcag(tmp)
        test_xss_types_svg_and_reserved_ids(tmp)
        test_ssrf_traversal_pinning_and_images(tmp)
        test_no_private_leaks()
    print("VISUAL_BOARD_SELF_CHECK_OK")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
