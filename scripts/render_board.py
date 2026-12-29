#!/usr/bin/env python3
"""Render a tiny visual-board JSON spec into one self-contained offline HTML file.

Python 3 standard library only; safe under `python3 -I`.
"""

import argparse
import base64
from collections import deque
import html as html_lib
import http.client
import ipaddress
import json
import math
from pathlib import Path
import re
import socket
import ssl
import sys
import urllib.error
import urllib.parse
import xml.etree.ElementTree as ET

SKILL_DIR = Path(__file__).resolve().parent.parent
DEFAULT_TEMPLATE = SKILL_DIR / "templates" / "board.html"
DEFAULT_CONFIG = SKILL_DIR / "config.json"
BUNDLED_LUCIDE_DIR = SKILL_DIR / "assets" / "icons" / "lucide"

ALLOWED_TAGS = {"path", "circle", "rect", "line", "polyline", "polygon", "ellipse"}
ALLOWED_ATTRS = {
    "d", "cx", "cy", "r", "rx", "ry", "x", "y", "x1", "y1", "x2", "y2",
    "width", "height", "points",
}
ICON_ALIASES = {
    "phone": "smartphone",
    "git": "git-branch",
    "help": "help-circle",
    "warning": "alert-triangle",
    "gear": "settings",
    "doc": "file-text",
    "chart": "bar-chart-3",
    "check-box": "square-check",
    "folder-closed": "folder",
}

FALLBACK_ICONS = {
    "clock": '<circle cx="12" cy="12" r="10"/><path d="M12 6v6l4 2"/>',
    "layers": '<path d="m12.83 2.18a2 2 0 0 0-1.66 0L2.6 6.08a1 1 0 0 0 0 1.83l8.58 3.91a2 2 0 0 0 1.66 0l8.58-3.9a1 1 0 0 0 0-1.83Z"/><path d="m22 12.65-9.17 4.16a2 2 0 0 1-1.66 0L2 12.65"/><path d="m22 17.65-9.17 4.16a2 2 0 0 1-1.66 0L2 17.65"/>',
    "check": '<rect width="18" height="18" x="3" y="3" rx="3"/><path d="m9 12 2 2 4-4"/>',
    "smartphone": '<rect width="14" height="20" x="5" y="2" rx="2"/><path d="M12 18h.01"/>',
    "sparkles": '<path d="M11.017 2.814a1 1 0 0 1 1.966 0l1.051 5.558a2 2 0 0 0 1.594 1.594l5.558 1.051a1 1 0 0 1 0 1.966l-5.558 1.051a2 2 0 0 0-1.594 1.594l-1.051 5.558a1 1 0 0 1-1.966 0l-1.051-5.558a2 2 0 0 0-1.594-1.594l-5.558-1.051a1 1 0 0 1 0-1.966l5.558-1.051a2 2 0 0 0 1.594-1.594Z"/>',
    "git-branch": '<path d="M15 6a9 9 0 0 0-9 9V3"/><circle cx="18" cy="6" r="3"/><circle cx="6" cy="18" r="3"/>',
    "globe": '<circle cx="12" cy="12" r="10"/><path d="M2 12h20"/><path d="M12 2a15.3 15.3 0 0 1 4 10 15.3 15.3 0 0 1-4 10 15.3 15.3 0 0 1-4-10 15.3 15.3 0 0 1 4-10Z"/>',
    "shield": '<path d="M12 22s8-4 8-10V5l-8-3-8 3v7c0 6 8 10 8 10Z"/>',
    "info": '<circle cx="12" cy="12" r="10"/><path d="M12 16v-4"/><path d="M12 8h.01"/>',
    "zap": '<path d="M4 14 14 3l-2 7h8L10 21l2-7Z"/>',
    "lightbulb": '<path d="M15 14c.2-1 .7-1.7 1.5-2.5 1-.9 1.5-2.2 1.5-3.5A6 6 0 0 0 6 8c0 1 .2 2.2 1.5 3.5.7.7 1.3 1.5 1.5 2.5"/><path d="M9 18h6"/><path d="M10 22h4"/>',
    "server": '<rect width="20" height="8" x="2" y="2" rx="2"/><rect width="20" height="8" x="2" y="14" rx="2"/><path d="M6 6h.01"/><path d="M6 18h.01"/>',
    "folder": '<path d="M20 20a2 2 0 0 0 2-2V8a2 2 0 0 0-2-2h-7.9a2 2 0 0 1-1.69-.9L9.6 3.9A2 2 0 0 0 7.93 3H4a2 2 0 0 0-2 2v13a2 2 0 0 0 2 2Z"/>',
    "file-text": '<path d="M15 2H6a2 2 0 0 0-2 2v16a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2V7Z"/><path d="M14 2v4a2 2 0 0 0 2 2h4"/><path d="M10 9H8"/><path d="M16 13H8"/><path d="M16 17H8"/>',
    "terminal": '<path d="m4 17 6-6-6-6"/><path d="M12 19h8"/>',
    "target": '<circle cx="12" cy="12" r="10"/><circle cx="12" cy="12" r="6"/><circle cx="12" cy="12" r="2"/>',
}

MAX_IMAGE_BYTES = 1_572_864
ALLOWED_IMAGE_EXTS = {
    ".png": "image/png",
    ".jpg": "image/jpeg",
    ".jpeg": "image/jpeg",
    ".webp": "image/webp",
    ".gif": "image/gif",
}
ALLOWED_IMAGE_MIMES = set(ALLOWED_IMAGE_EXTS.values()) | {"image/jpg"}
BLOCKED_HOST_SUFFIXES = (".local", ".localhost", ".internal")
DATA_IMG_RE = re.compile(r"^data:(image/(?:png|jpeg|jpg|webp|gif));base64,([A-Za-z0-9+/=\s]+)$", re.I)
HEX_RE = re.compile(r"^#[0-9A-Fa-f]{6}$")
VIEWBOX_RE = re.compile(r"^[0-9eE.+,\-\s]+$")
RESERVED_IDS = {"__proto__", "prototype", "constructor"}
CANVAS_VAR_KEYS = {
    "--dial-hi",
    "--dial-mid",
    "--dial-edge",
    "--grid-dot",
    "--surface-tabbar",
    "--border-tab",
    "--tab-ink",
}
CSS_COLOR_RE = re.compile(
    r"^(?:#[0-9A-Fa-f]{3}|#[0-9A-Fa-f]{6}|#[0-9A-Fa-f]{8}"
    r"|rgba?\(\s*\d{1,3}\s*,\s*\d{1,3}\s*,\s*\d{1,3}(?:\s*,\s*(?:0|1|0?\.\d+))?\s*\)"
    r"|[A-Za-z]{3,20})$"
)

LIGHT_ACCENTS = ["#0C0D10", "#2F5597", "#15803D", "#8A5A1A", "#6B4C8A", "#B45309"]
DARK_ACCENTS = ["#E5E9F2", "#5B9BFF", "#34D399", "#FBBF24", "#B794F4", "#FB923C"]

LIGHT_ZONE_DEFAULTS = (
    {"bg": "rgba(255, 255, 255, 0.56)", "border": "#CCD3E0", "dot": "#0C0D10"},
    {"bg": "rgba(240, 244, 251, 0.58)", "border": "#C4CFE3", "dot": "#D9171C"},
    {"bg": "rgba(239, 248, 243, 0.56)", "border": "#BDDAC8", "dot": "#15803D"},
    {"bg": "rgba(248, 245, 238, 0.56)", "border": "#D9CEBA", "dot": "#8A5A1A"},
)
DARK_ZONE_DEFAULTS = (
    {"bg": "rgba(28, 33, 45, 0.58)", "border": "#343D52", "dot": "#E5E9F2"},
    {"bg": "rgba(25, 36, 56, 0.58)", "border": "#324A72", "dot": "#E05258"},
    {"bg": "rgba(22, 42, 37, 0.58)", "border": "#2A5A4B", "dot": "#34D399"},
    {"bg": "rgba(44, 36, 26, 0.58)", "border": "#604C32", "dot": "#FBBF24"},
)

THEME_PRESETS = {
    "swiss-clean": {
        "dark": False,
        "vars": {},
        "zones": LIGHT_ZONE_DEFAULTS,
        "accents": LIGHT_ACCENTS,
    },
    "warm-editorial": {
        "dark": False,
        "vars": {
            "--dial-hi": "#FCFBF7",
            "--dial-mid": "#F5F1E8",
            "--dial-edge": "#E8E0D1",
            "--grid-dot": "#CFC5B2",
            "--surface": "#FFFEFA",
            "--surface-2": "#FAF6EE",
            "--surface-alt": "#F2ECE0",
            "--surface-hud": "rgba(252, 251, 247, 0.92)",
            "--surface-drawer": "rgba(255, 254, 250, 0.98)",
            "--surface-tabbar": "rgba(235, 228, 214, 0.96)",
            "--surface-hover": "#EDE5D6",
            "--icon-col-top": "#F7F2E8",
            "--icon-col-bot": "#EFE7D9",
            "--img-frame-hi": "#FFFEFA",
            "--img-frame-lo": "#F3ECE0",
            "--zone-pill-bg": "rgba(255, 254, 250, 0.92)",
            "--border-hud": "#D6CCB9",
            "--border-card-hi": "#FFFEFA",
            "--border-tab": "#CFC4B0",
            "--border-divider": "#E5DCCB",
            "--border-input": "#D4C9B6",
            "--pvd-top": "#352C26",
            "--pvd-bot": "#1F1A17",
            "--steel": "#A89C8B",
            "--steel-soft": "#DCD3C4",
            "--wire": "#9A8E7D",
            "--wire-label-border": "#CFC4B2",
            "--wire-label-ink": "#4E433B",
            "--ink": "#1F1A17",
            "--ink-soft": "#4A4038",
            "--ink-muted": "#75695E",
            "--signal": "#B4432C",
            "--signal-ring": "rgba(180, 67, 44, 0.28)",
            "--done": "#1E6B45",
            "--done-soft": "#E9F5EE",
            "--done-border": "#9BCDB2",
            "--done-dial": "#B7DEC8",
            "--warn-soft": "#FBECE8",
            "--warn-border": "#E3B0A3",
            "--warn-dial": "#ECC1B5",
            "--note-bg": "#F2ECE0",
            "--note-border": "#C9BCAA",
            "--note-pill-bg": "#EFE8DB",
            "--note-pill-border": "#D4C8B4",
            "--checked-bg": "#F7F2E9",
            "--track-bg": "#E5DDD0",
            "--active-ring": "rgba(31, 26, 23, 0.09)",
        },
        "zones": (
            {"bg": "rgba(255, 254, 250, 0.60)", "border": "#D6CBB8", "dot": "#1F1A17"},
            {"bg": "rgba(249, 241, 236, 0.60)", "border": "#DFC2B8", "dot": "#B4432C"},
            {"bg": "rgba(238, 246, 241, 0.60)", "border": "#BCD4C5", "dot": "#1E6B45"},
            {"bg": "rgba(246, 240, 226, 0.60)", "border": "#D9CAAE", "dot": "#8A5A1A"},
        ),
        "accents": ["#1F1A17", "#B4432C", "#1E6B45", "#8A5A1A", "#6B4C8A", "#9A3412"],
    },
    "midnight-studio": {
        "dark": True,
        "vars": {
            "--dial-hi": "#161B26",
            "--dial-mid": "#10141C",
            "--dial-edge": "#0A0D13",
            "--grid-dot": "#262E3E",
            "--surface": "#1B202C",
            "--surface-2": "#161A24",
            "--surface-alt": "#222938",
            "--surface-hud": "rgba(22, 27, 38, 0.90)",
            "--surface-drawer": "rgba(24, 29, 40, 0.97)",
            "--surface-tabbar": "rgba(13, 17, 24, 0.96)",
            "--surface-hover": "#283042",
            "--icon-col-top": "#212736",
            "--icon-col-bot": "#1A1F2B",
            "--img-frame-hi": "#242B3B",
            "--img-frame-lo": "#181C27",
            "--zone-pill-bg": "rgba(24, 29, 40, 0.92)",
            "--zone-inset": "rgba(255, 255, 255, 0.04)",
            "--border-hud": "#2E374B",
            "--border-card-hi": "rgba(255, 255, 255, 0.06)",
            "--border-tab": "#2F394D",
            "--border-divider": "#2B3447",
            "--border-input": "#384359",
            "--pvd-top": "#333D52",
            "--pvd-bot": "#1E2534",
            "--card-active-border": "#94A3B8",
            "--btn-ink": "#F8FAFC",
            "--steel": "#5E6B82",
            "--steel-soft": "#2E374A",
            "--wire": "#66748E",
            "--wire-label-border": "#3A455C",
            "--wire-label-ink": "#C8D0E0",
            "--ink": "#F1F5F9",
            "--ink-soft": "#BAC4D6",
            "--tab-ink": "#BAC4D6",
            "--ink-muted": "#8B96AC",
            "--signal": "#D9171C",
            "--signal-ink": "#FF8A8E",
            "--signal-ring": "rgba(217, 23, 28, 0.34)",
            "--done": "#15803D",
            "--done-ink": "#4ADE80",
            "--done-soft": "rgba(21, 128, 61, 0.20)",
            "--done-border": "#2E7D5E",
            "--done-dial": "#2E7D5E",
            "--warn-soft": "rgba(217, 23, 28, 0.20)",
            "--warn-border": "#B53B42",
            "--warn-dial": "#B53B42",
            "--note-bg": "#232A3A",
            "--note-border": "#3E4A63",
            "--note-pill-bg": "#262E40",
            "--note-pill-border": "#3A455C",
            "--checked-bg": "#252D3F",
            "--active-ring": "rgba(148, 163, 184, 0.22)",
            "--root-icon-bg": "rgba(255, 255, 255, 0.12)",
            "--root-icon-border": "rgba(255, 255, 255, 0.24)",
            "--root-icon-ink": "#F8FAFC",
            "--track-bg": "#262F42",
            "--shadow-sm": "0 4px 14px rgba(0, 0, 0, 0.32), 0 1px 2px rgba(0, 0, 0, 0.24)",
            "--shadow-md": "0 14px 34px rgba(0, 0, 0, 0.42), 0 2px 6px rgba(0, 0, 0, 0.28)",
            "--shadow-lg": "0 24px 60px rgba(0, 0, 0, 0.56), 0 4px 14px rgba(0, 0, 0, 0.34)",
        },
        "zones": DARK_ZONE_DEFAULTS,
        "accents": DARK_ACCENTS,
    },
    "nordic-mint": {
        "dark": False,
        "vars": {
            "--dial-hi": "#F8FCFB",
            "--dial-mid": "#EDF6F3",
            "--dial-edge": "#DCECE7",
            "--grid-dot": "#BDD5CD",
            "--surface": "#FFFFFF",
            "--surface-2": "#F6FBFA",
            "--surface-alt": "#EAF4F1",
            "--surface-hud": "rgba(248, 252, 251, 0.92)",
            "--surface-drawer": "rgba(255, 255, 255, 0.98)",
            "--surface-tabbar": "rgba(220, 236, 231, 0.96)",
            "--surface-hover": "#E2EFEC",
            "--icon-col-top": "#F1F8F6",
            "--icon-col-bot": "#E6F2EE",
            "--img-frame-hi": "#FFFFFF",
            "--img-frame-lo": "#EDF6F3",
            "--zone-pill-bg": "rgba(252, 255, 254, 0.92)",
            "--border-hud": "#C4DCD5",
            "--border-tab": "#BDD6CE",
            "--border-divider": "#DBEAE5",
            "--border-input": "#C2DBD3",
            "--pvd-top": "#1A3833",
            "--pvd-bot": "#102320",
            "--steel": "#8FAEA6",
            "--steel-soft": "#CCE0DA",
            "--wire": "#7FA098",
            "--wire-label-border": "#BDD4CD",
            "--wire-label-ink": "#2E524B",
            "--ink": "#102320",
            "--ink-soft": "#34524C",
            "--ink-muted": "#4A6660",
            "--signal": "#C81E24",
            "--signal-ring": "rgba(200, 30, 36, 0.28)",
            "--done": "#15803D",
            "--done-soft": "#E6F7ED",
            "--done-border": "#96D6B0",
            "--done-dial": "#B5E3C8",
            "--warn-soft": "#FDECEC",
            "--warn-border": "#E7A4A6",
            "--warn-dial": "#F0B6B8",
            "--note-bg": "#E9F3F0",
            "--note-border": "#AFCBC3",
            "--note-pill-bg": "#E7F2EF",
            "--note-pill-border": "#C1D9D2",
            "--checked-bg": "#EFF7F5",
            "--track-bg": "#DCEBE6",
            "--active-ring": "rgba(15, 118, 110, 0.14)",
        },
        "zones": (
            {"bg": "rgba(255, 255, 255, 0.60)", "border": "#C3DBD3", "dot": "#102320"},
            {"bg": "rgba(232, 245, 243, 0.60)", "border": "#A8D2CB", "dot": "#C81E24"},
            {"bg": "rgba(234, 247, 239, 0.60)", "border": "#B2DAC2", "dot": "#15803D"},
            {"bg": "rgba(241, 246, 236, 0.60)", "border": "#C8D7BA", "dot": "#4D7C0F"},
        ),
        "accents": ["#102320", "#0F766E", "#15803D", "#0369A1", "#6D28D9", "#B45309"],
    },
}


def fail(msg):
    print(f"Error: {msg}", file=sys.stderr)
    sys.exit(2)


def _hex_to_rgb(h):
    h = h.lstrip("#")
    if len(h) == 3:
        h = "".join(c * 2 for c in h)
    return int(h[0:2], 16), int(h[2:4], 16), int(h[4:6], 16)


def _rgb_to_hex(r, g, b):
    return f"#{max(0, min(255, int(round(r)))):02X}{max(0, min(255, int(round(g)))):02X}{max(0, min(255, int(round(b)))):02X}"


def _shift_hex(h, delta):
    r, g, b = _hex_to_rgb(h)
    return _rgb_to_hex(r + delta, g + delta, b + delta)


def _luminance(h):
    def chan(c):
        v = c / 255.0
        return v / 12.92 if v <= 0.03928 else ((v + 0.055) / 1.055) ** 2.4

    r, g, b = _hex_to_rgb(h)
    return 0.2126 * chan(r) + 0.7152 * chan(g) + 0.0722 * chan(b)


def _contrast_ratio(h1, h2):
    l1, l2 = _luminance(h1), _luminance(h2)
    hi, lo = (l1, l2) if l1 >= l2 else (l2, l1)
    return (hi + 0.05) / (lo + 0.05)


def _mix_hex(a, b, t):
    r1, g1, b1 = _hex_to_rgb(a)
    r2, g2, b2 = _hex_to_rgb(b)
    return _rgb_to_hex(r1 + (r2 - r1) * t, g1 + (g2 - g1) * t, b1 + (b2 - b1) * t)


def _pick_fg(bg_hex):
    return "#111111" if _contrast_ratio("#111111", bg_hex) >= _contrast_ratio("#FFFFFF", bg_hex) else "#FFFFFF"


def _ensure_contrast(fg_hex, bg_hex, min_ratio=4.5):
    if _contrast_ratio(fg_hex, bg_hex) >= min_ratio:
        return fg_hex
    target = "#FFFFFF" if _luminance(bg_hex) < 0.22 else "#111111"
    for step in range(1, 21):
        cand = _mix_hex(fg_hex, target, step / 20.0)
        if _contrast_ratio(cand, bg_hex) >= min_ratio:
            return cand
    return target


def _is_warm_hex(h):
    if not h:
        return False
    r, g, b = _hex_to_rgb(h)
    return r >= g >= b and (r - b) >= 3


def _derive_accent_vars(acc, sf_hex, is_dark):
    sig = _ensure_contrast(acc, sf_hex, 3.0)
    r, g, b = _hex_to_rgb(sig)
    return {
        "--signal": sig,
        "--signal-fg": _pick_fg(sig),
        "--signal-ink": _ensure_contrast(sig, sf_hex, 4.5),
        "--signal-ring": f"rgba({r},{g},{b},{0.34 if is_dark else 0.30})",
        "--warn-soft": f"rgba({r},{g},{b},{0.20 if is_dark else 0.12})",
        "--warn-border": _mix_hex(sig, sf_hex, 0.26 if is_dark else 0.44),
        "--warn-dial": _mix_hex(sig, sf_hex, 0.20 if is_dark else 0.32),
        "--checked-bg": f"rgba({r},{g},{b},{0.16 if is_dark else 0.08})",
    }


def _neutral_zones_for(sf_hex, bg_hex, is_dark, acc=None):
    ink = "#F0ECE5" if (is_dark and _is_warm_hex(sf_hex or bg_hex)) else ("#E5E9F2" if is_dark else "#141312")
    base_hex = sf_hex or bg_hex or ("#1C1B19" if is_dark else "#FFFFFF")
    r, g, b = _hex_to_rgb(base_hex)
    border = _mix_hex(base_hex, "#FFFFFF" if is_dark else "#141312", 0.16 if is_dark else 0.14)
    dot0 = _ensure_contrast(acc, base_hex, 3.0) if acc else ink
    return (
        {"bg": f"rgba({r},{g},{b},{0.54 if is_dark else 0.56})", "border": border, "dot": dot0},
        {"bg": f"rgba({r},{g},{b},{0.48 if is_dark else 0.48})", "border": border, "dot": ink},
    )


def _accent_palette_for(acc, is_dark):
    if is_dark:
        return [acc, "#C8C2B8", "#9E978C", "#DDD7CC"]
    return [acc, "#5E5A53", "#857F75", "#3A3732"]


WARM_DARK_VARS = {
    "--dial-hi": "#1B1917",
    "--dial-mid": "#131210",
    "--dial-edge": "#0C0B0A",
    "--grid-dot": "#2E2B26",
    "--surface": "#1D1B18",
    "--surface-2": "#171613",
    "--surface-alt": "#26231F",
    "--surface-hud": "rgba(25, 23, 20, 0.94)",
    "--surface-drawer": "rgba(29, 27, 24, 0.98)",
    "--surface-tabbar": "rgba(18, 17, 15, 0.96)",
    "--surface-hover": "#2B2823",
    "--icon-col-top": "#23201C",
    "--icon-col-bot": "#1A1815",
    "--img-frame-hi": "#25221E",
    "--img-frame-lo": "#171613",
    "--zone-pill-bg": "rgba(29, 27, 24, 0.94)",
    "--zone-inset": "rgba(255, 255, 255, 0.04)",
    "--border-hud": "#35312B",
    "--border-card-hi": "rgba(255, 255, 255, 0.05)",
    "--border-tab": "#35312B",
    "--border-divider": "#302C27",
    "--border-input": "#403B34",
    "--pvd-top": "#38342E",
    "--pvd-bot": "#24211D",
    "--card-active-border": "#EAE4DA",
    "--btn-ink": "#FAF7F2",
    "--steel": "#787166",
    "--steel-soft": "#34302A",
    "--wire": "#7D766B",
    "--wire-label-border": "#3E3932",
    "--wire-label-ink": "#E2DBD0",
    "--ink": "#F2EDE4",
    "--ink-soft": "#C6BEB2",
    "--tab-ink": "#C6BEB2",
    "--ink-muted": "#968E82",
    "--signal": "#D86245",
    "--signal-fg": "#111111",
    "--signal-ink": "#F08C72",
    "--signal-ring": "rgba(216, 98, 69, 0.34)",
    "--done": "#228653",
    "--done-fg": "#FFFFFF",
    "--done-ink": "#5ED695",
    "--done-soft": "rgba(34, 134, 83, 0.20)",
    "--done-border": "#2E7D5E",
    "--done-dial": "#2E7D5E",
    "--warn-soft": "rgba(216, 98, 69, 0.20)",
    "--warn-border": "#B85138",
    "--warn-dial": "#B85138",
    "--note-bg": "#272420",
    "--note-border": "#48423A",
    "--note-pill-bg": "#2A2622",
    "--note-pill-border": "#3F3A33",
    "--checked-bg": "#2B211C",
    "--active-ring": "rgba(234, 228, 218, 0.18)",
    "--root-icon-bg": "rgba(255, 255, 255, 0.12)",
    "--root-icon-border": "rgba(255, 255, 255, 0.24)",
    "--root-icon-ink": "#FAF7F2",
    "--track-bg": "#2E2B26",
    "--shadow-sm": "0 4px 14px rgba(0, 0, 0, 0.34), 0 1px 2px rgba(0, 0, 0, 0.24)",
    "--shadow-md": "0 14px 34px rgba(0, 0, 0, 0.44), 0 2px 6px rgba(0, 0, 0, 0.28)",
    "--shadow-lg": "0 24px 60px rgba(0, 0, 0, 0.58), 0 4px 14px rgba(0, 0, 0, 0.34)",
}

SWISS_LIGHT_VARS = {
    "--dial-hi": "#FDFDFE",
    "--dial-mid": "#F4F5F8",
    "--dial-edge": "#E6E9F0",
    "--grid-dot": "#CCD2DD",
    "--surface": "#FFFFFF",
    "--surface-2": "#F9FAFC",
    "--surface-alt": "#F3F5F9",
    "--surface-hud": "rgba(253, 253, 254, 0.90)",
    "--surface-drawer": "rgba(255, 255, 255, 0.97)",
    "--surface-tabbar": "rgba(233, 237, 243, 0.96)",
    "--surface-hover": "#ECEFF5",
    "--icon-col-top": "#F6F7FA",
    "--icon-col-bot": "#EEF0F5",
    "--img-frame-hi": "#FFFFFF",
    "--img-frame-lo": "#F1F4F9",
    "--zone-pill-bg": "rgba(253, 253, 254, 0.92)",
    "--zone-inset": "rgba(255, 255, 255, 0.85)",
    "--border-hud": "#D6DCE6",
    "--border-card-hi": "#FFFFFF",
    "--border-tab": "#CFD6E2",
    "--border-divider": "#E5E9F0",
    "--border-input": "#D6DCE6",
    "--pvd-top": "#1D2028",
    "--pvd-bot": "#0C0D10",
    "--card-active-border": "#0C0D10",
    "--btn-ink": "#FFFFFF",
    "--steel": "#A8B1BF",
    "--steel-soft": "#DCE1EA",
    "--wire": "#8C95A6",
    "--wire-label-border": "#CDD4E0",
    "--wire-label-ink": "#4B5362",
    "--ink": "#0C0D10",
    "--ink-soft": "#3D4350",
    "--tab-ink": "#3D4350",
    "--ink-muted": "#5B6373",
    "--signal": "#D9171C",
    "--signal-fg": "#FFFFFF",
    "--signal-ink": "#D9171C",
    "--signal-ring": "rgba(217, 23, 28, 0.28)",
    "--done": "#15803D",
    "--done-fg": "#FFFFFF",
    "--done-ink": "#15803D",
    "--done-soft": "#EAF8EF",
    "--done-border": "#9DD8B3",
    "--done-dial": "#BCE6CB",
    "--warn-soft": "#FFF1F1",
    "--warn-border": "#E7A4A6",
    "--warn-dial": "#F0B6B8",
    "--note-bg": "#F1F4F9",
    "--note-border": "#B5C0D1",
    "--note-pill-bg": "#EEF2F7",
    "--note-pill-border": "#D3DAE6",
    "--checked-bg": "#F6F8FB",
    "--active-ring": "rgba(12, 13, 16, 0.08)",
    "--root-icon-bg": "rgba(255, 255, 255, 0.12)",
    "--root-icon-border": "rgba(255, 255, 255, 0.22)",
    "--root-icon-ink": "#FFFFFF",
    "--track-bg": "#E5E9F0",
    "--shadow-sm": "0 3px 10px rgba(12, 13, 16, 0.06), 0 1px 2px rgba(12, 13, 16, 0.04)",
    "--shadow-md": "0 12px 30px rgba(12, 13, 16, 0.09), 0 2px 6px rgba(12, 13, 16, 0.05)",
    "--shadow-lg": "0 22px 54px rgba(12, 13, 16, 0.16), 0 4px 12px rgba(12, 13, 16, 0.06)",
}


def load_profile(config_path):
    profile = {
        "preset": "swiss-clean",
        "accent": None,
        "surface": None,
        "bg": None,
        "structure": "concise",
        "custom_icons_dir": None,
    }
    if not config_path or not config_path.is_file():
        return profile
    try:
        raw = json.loads(config_path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        fail(f"Invalid config JSON in {config_path}: {exc}")
    if not isinstance(raw, dict):
        fail(f"Config root in {config_path} must be a JSON object.")

    preset = raw.get("preset")
    if preset is not None:
        if not isinstance(preset, str) or preset not in THEME_PRESETS:
            fail(f"Unknown theme preset '{preset}'. Choose from: {', '.join(THEME_PRESETS)}.")
        profile["preset"] = preset

    structure = raw.get("structure")
    if structure is not None:
        if not isinstance(structure, str) or structure not in ("concise", "detailed"):
            fail("Config 'structure' must be 'concise' or 'detailed'.")
        profile["structure"] = structure

    for field in ("accent", "surface", "bg"):
        val = raw.get(field)
        if val is not None:
            if not isinstance(val, str) or not HEX_RE.fullmatch(val.strip()):
                fail(f"Config '{field}' must be a 6-digit hex colour (#RRGGBB).")
            profile[field] = val.strip().upper()

    cdir = raw.get("custom_icons_dir")
    if cdir is not None and cdir != "":
        if not isinstance(cdir, str) or any(ord(c) < 32 for c in cdir):
            fail("Config 'custom_icons_dir' must be a valid directory path.")
        profile["custom_icons_dir"] = cdir
    return profile


def build_theme(profile):
    base = THEME_PRESETS[profile["preset"]]
    base_dark = base["dark"]
    if profile["surface"] and profile["bg"]:
        is_dark_surface = _luminance(profile["surface"]) < 0.22
        is_dark_bg = _luminance(profile["bg"]) < 0.22
    elif profile["surface"]:
        is_dark_surface = _luminance(profile["surface"]) < 0.22
        is_dark_bg = True if is_dark_surface else base_dark
    elif profile["bg"]:
        is_dark_bg = _luminance(profile["bg"]) < 0.22
        is_dark_surface = is_dark_bg
    else:
        is_dark_bg = base_dark
        is_dark_surface = base_dark

    warm_tone = (
        profile["preset"] == "warm-editorial"
        or _is_warm_hex(profile["bg"])
        or _is_warm_hex(profile["surface"])
    )
    dark_vars = dict(WARM_DARK_VARS if warm_tone else THEME_PRESETS["midnight-studio"]["vars"])
    light_fallback = (
        dict(THEME_PRESETS["warm-editorial"]["vars"])
        if (warm_tone and (base_dark or not profile["accent"]))
        else (dict(base["vars"]) if not base_dark else {})
    )
    surface_src = dark_vars if is_dark_surface else light_fallback
    canvas_src = dark_vars if is_dark_bg else light_fallback

    vars_map = {k: v for k, v in surface_src.items() if k not in CANVAS_VAR_KEYS}
    for k in CANVAS_VAR_KEYS:
        if k in canvas_src:
            vars_map[k] = canvas_src[k]
    if is_dark_bg != is_dark_surface:
        vars_map["--tab-ink"] = "#BAC4D6" if is_dark_bg else "#3D4350"
        if not is_dark_bg:
            for k, v in (
                ("--dial-hi", "#FDFDFE"),
                ("--dial-mid", "#F4F5F8"),
                ("--dial-edge", "#E6E9F0"),
                ("--grid-dot", "#CCD2DD"),
                ("--surface-tabbar", "rgba(233, 237, 243, 0.96)"),
                ("--border-tab", "#CFD6E2"),
            ):
                vars_map.setdefault(k, v)

    if profile["bg"]:
        bg = profile["bg"]
        vars_map["--dial-mid"] = bg
        vars_map["--dial-hi"] = _shift_hex(bg, 10 if not is_dark_bg else 8)
        vars_map["--dial-edge"] = _shift_hex(bg, -14 if not is_dark_bg else -6)
        vars_map["--grid-dot"] = _shift_hex(bg, -34 if not is_dark_bg else 24)
        tab_base = _shift_hex(bg, -10 if not is_dark_bg else -3)
        r, g, b = _hex_to_rgb(tab_base)
        vars_map["--surface-tabbar"] = f"rgba({r},{g},{b},0.96)"
        vars_map["--border-tab"] = _shift_hex(bg, -26 if not is_dark_bg else 28)
        if is_dark_bg != is_dark_surface or not warm_tone:
            vars_map["--tab-ink"] = "#BAC4D6" if is_dark_bg else "#3D4350"
        else:
            vars_map["--tab-ink"] = "#C6BEB2" if is_dark_bg else "#4A4038"
    if profile["surface"]:
        sf = profile["surface"]
        r, g, b = _hex_to_rgb(sf)
        vars_map["--surface"] = sf
        vars_map["--surface-2"] = _shift_hex(sf, -5 if not is_dark_surface else -6)
        vars_map["--surface-alt"] = _shift_hex(sf, -11 if not is_dark_surface else 8)
        vars_map["--surface-hover"] = _shift_hex(sf, -18 if not is_dark_surface else 14)
        vars_map["--surface-hud"] = f"rgba({r},{g},{b},0.92)"
        vars_map["--surface-drawer"] = f"rgba({r},{g},{b},0.97)"
        vars_map["--icon-col-top"] = _shift_hex(sf, -8 if not is_dark_surface else 6)
        vars_map["--icon-col-bot"] = _shift_hex(sf, -15 if not is_dark_surface else -1)
        vars_map["--img-frame-hi"] = sf if not is_dark_surface else _shift_hex(sf, 9)
        vars_map["--img-frame-lo"] = _shift_hex(sf, -14 if not is_dark_surface else -4)
        vars_map["--zone-pill-bg"] = f"rgba({r},{g},{b},0.92)"
        if warm_tone:
            edge_target = "#FFFFFF" if is_dark_surface else "#141312"
            vars_map["--border-hud"] = _mix_hex(sf, edge_target, 0.16 if not is_dark_surface else 0.15)
            vars_map["--border-divider"] = _mix_hex(sf, edge_target, 0.12 if not is_dark_surface else 0.12)
            vars_map["--border-input"] = _mix_hex(sf, edge_target, 0.18 if not is_dark_surface else 0.18)
            vars_map["--steel-soft"] = _mix_hex(sf, edge_target, 0.14 if not is_dark_surface else 0.14)
            vars_map["--steel"] = _mix_hex(sf, edge_target, 0.42 if not is_dark_surface else 0.36)
            vars_map["--wire"] = _mix_hex(sf, edge_target, 0.40 if not is_dark_surface else 0.38)
            vars_map["--wire-label-border"] = _mix_hex(sf, edge_target, 0.18 if not is_dark_surface else 0.18)
            vars_map["--note-bg"] = _shift_hex(sf, -11 if not is_dark_surface else 9)
            vars_map["--note-border"] = _mix_hex(sf, edge_target, 0.24 if not is_dark_surface else 0.22)
            vars_map["--note-pill-bg"] = _shift_hex(sf, -12 if not is_dark_surface else 11)
            vars_map["--note-pill-border"] = _mix_hex(sf, edge_target, 0.18 if not is_dark_surface else 0.18)
            vars_map["--track-bg"] = _shift_hex(sf, -18 if not is_dark_surface else 14)
            vars_map["--checked-bg"] = _shift_hex(sf, -7 if not is_dark_surface else 10)
            vars_map["--border-card-hi"] = "rgba(255,255,255,0.05)" if is_dark_surface else _shift_hex(sf, 6)

    eff_sf = profile["surface"] or vars_map.get("--surface") or ("#1B202C" if is_dark_surface else "#FFFFFF")
    if profile["accent"]:
        vars_map.update(_derive_accent_vars(profile["accent"], eff_sf, is_dark_surface))

    css_parts = []
    if vars_map:
        decls = ";".join(f"{k}:{v}" for k, v in vars_map.items())
        css_parts.append(f":root{{{decls}}}")

    if is_dark_surface:
        flip_vars = dict(THEME_PRESETS["warm-editorial"]["vars"] if warm_tone else SWISS_LIGHT_VARS)
        if warm_tone:
            for k, v in SWISS_LIGHT_VARS.items():
                flip_vars.setdefault(k, v)
        if profile["accent"]:
            flip_vars.update(_derive_accent_vars(profile["accent"], flip_vars["--surface"], False))
        flip_decls = ";".join(f"{k}:{v}" for k, v in flip_vars.items())
        css_parts.append(f"body.theme-light{{{flip_decls}}}")
    else:
        flip_vars = dict(dark_vars)
        if profile["accent"]:
            flip_vars.update(_derive_accent_vars(profile["accent"], flip_vars["--surface"], True))
        flip_decls = ";".join(f"{k}:{v}" for k, v in flip_vars.items())
        css_parts.append(f"body.theme-dark{{{flip_decls}}}")
    css_text = "".join(css_parts)

    if profile["accent"]:
        zones = _neutral_zones_for(eff_sf, profile["bg"], is_dark_surface, profile["accent"])
        accents = _accent_palette_for(profile["accent"], is_dark_surface)
    elif warm_tone:
        if is_dark_surface:
            zones = _neutral_zones_for(eff_sf, profile["bg"], True, "#D86245")
            accents = _accent_palette_for("#D86245", True)
        else:
            zones = THEME_PRESETS["warm-editorial"]["zones"]
            accents = THEME_PRESETS["warm-editorial"]["accents"]
    elif is_dark_surface:
        zones = base["zones"] if base_dark else DARK_ZONE_DEFAULTS
        accents = base["accents"] if base_dark else DARK_ACCENTS
    else:
        zones = base["zones"] if not base_dark else LIGHT_ZONE_DEFAULTS
        accents = base["accents"] if not base_dark else LIGHT_ACCENTS
    return css_text, zones, accents


def build_theme_zones(profile):
    base = THEME_PRESETS[profile["preset"]]
    warm_tone = (
        profile["preset"] == "warm-editorial"
        or _is_warm_hex(profile["bg"])
        or _is_warm_hex(profile["surface"])
    )
    if profile["accent"]:
        light_sf = profile["surface"] if (profile["surface"] and _luminance(profile["surface"]) >= 0.22) else ("#FAF7F2" if warm_tone else "#FFFFFF")
        light_bg = profile["bg"] if (profile["bg"] and _luminance(profile["bg"]) >= 0.22) else ("#F0ECE5" if warm_tone else "#F4F5F8")
        dark_sf = profile["surface"] if (profile["surface"] and _luminance(profile["surface"]) < 0.22) else ("#1D1B18" if warm_tone else "#1B202C")
        dark_bg = profile["bg"] if (profile["bg"] and _luminance(profile["bg"]) < 0.22) else ("#131210" if warm_tone else "#10141C")
        return {
            "light": list(_neutral_zones_for(light_sf, light_bg, False, profile["accent"])),
            "dark": list(_neutral_zones_for(dark_sf, dark_bg, True, profile["accent"])),
        }
    if warm_tone:
        dark_sf = profile["surface"] if (profile["surface"] and _luminance(profile["surface"]) < 0.22) else "#1D1B18"
        dark_bg = profile["bg"] if (profile["bg"] and _luminance(profile["bg"]) < 0.22) else "#131210"
        return {
            "light": list(THEME_PRESETS["warm-editorial"]["zones"]),
            "dark": list(_neutral_zones_for(dark_sf, dark_bg, True, "#D86245")),
        }
    return {
        "light": list(base["zones"] if not base["dark"] else LIGHT_ZONE_DEFAULTS),
        "dark": list(base["zones"] if base["dark"] else DARK_ZONE_DEFAULTS),
    }


def local_tag(tag):
    return tag.split("}", 1)[-1] if "}" in tag else tag


def safe_icon_name(raw):
    if not isinstance(raw, str):
        return "clock"
    name = (raw or "clock").strip().lower()
    if not re.fullmatch(r"[a-z0-9_-]+", name):
        return "clock"
    return name


def parse_svg_file(svg_path, mode):
    text = svg_path.read_text(encoding="utf-8")
    low = text.lower()
    if "<!doctype" in low or "<!entity" in low:
        return None
    root = ET.fromstring(text)
    default_vb = "0 0 24 24" if mode == "stroke" else "0 -960 960 960"
    raw_vb = root.attrib.get("viewBox")
    vb = raw_vb.strip() if isinstance(raw_vb, str) and VIEWBOX_RE.fullmatch(raw_vb.strip()) else default_vb
    parts = []
    for elem in root.iter():
        tag = local_tag(elem.tag)
        if tag not in ALLOWED_TAGS:
            continue
        attrs = []
        for k, v in elem.attrib.items():
            if k in ALLOWED_ATTRS:
                safe_v = v.replace('"', "&quot;").replace("<", "").replace(">", "")
                attrs.append(f'{k}="{safe_v}"')
        if attrs:
            parts.append(f"<{tag} {' '.join(attrs)}/>")
    if not parts:
        return None
    return {"vb": vb, "mode": mode, "body": "".join(parts)}


def resolve_icon(raw_name, cli_icons_dir=None, config_icons_dir=None):
    name = safe_icon_name(raw_name)
    candidates = [name]
    if name in ICON_ALIASES:
        candidates.append(ICON_ALIASES[name])

    search_dirs = []
    if cli_icons_dir:
        search_dirs.append(("stroke", Path(cli_icons_dir).expanduser()))
    if config_icons_dir:
        search_dirs.append(("stroke", Path(config_icons_dir).expanduser()))
    search_dirs.append(("stroke", BUNDLED_LUCIDE_DIR))

    for mode, directory in search_dirs:
        if not directory.is_dir():
            continue
        dir_root = directory.resolve()
        for cand in candidates:
            for fname in (f"{cand}.svg", f"outlined__{cand}.svg"):
                p = directory / fname
                try:
                    resolved = p.resolve()
                except OSError:
                    continue
                if not resolved.is_relative_to(dir_root) or not resolved.is_file():
                    continue
                try:
                    parsed = parse_svg_file(resolved, mode)
                except (ET.ParseError, OSError):
                    parsed = None
                if parsed:
                    src_tag = "custom" if dir_root != BUNDLED_LUCIDE_DIR.resolve() else "lucide"
                    return parsed, f"{src_tag}:{cand}"

    for cand in candidates:
        if cand in FALLBACK_ICONS:
            return {"vb": "0 0 24 24", "mode": "stroke", "body": FALLBACK_ICONS[cand]}, f"fallback:{cand}"

    return {"vb": "0 0 24 24", "mode": "stroke", "body": FALLBACK_ICONS["clock"]}, "fallback:clock"


def sniff_image_mime(data):
    if data.startswith(b"\x89PNG\r\n\x1a\n"):
        return "image/png"
    if data.startswith(b"\xff\xd8\xff"):
        return "image/jpeg"
    if data[:6] in (b"GIF87a", b"GIF89a"):
        return "image/gif"
    if len(data) >= 12 and data[:4] == b"RIFF" and data[8:12] == b"WEBP":
        return "image/webp"
    return None


def _is_public_ip(ip_obj):
    return (
        ip_obj.is_global
        and not ip_obj.is_private
        and not ip_obj.is_loopback
        and not ip_obj.is_link_local
        and not ip_obj.is_multicast
        and not ip_obj.is_reserved
        and not ip_obj.is_unspecified
    )


def assert_safe_public_https_url(url, resolve_dns=True):
    parsed = urllib.parse.urlparse(url)
    if parsed.scheme.lower() != "https":
        raise ValueError(f"Blocked non-HTTPS image URL scheme: {parsed.scheme or 'missing'}")
    if parsed.username or parsed.password:
        raise ValueError("Blocked image URL with embedded credentials")
    host = (parsed.hostname or "").strip().lower().rstrip(".")
    if not host:
        raise ValueError("Blocked image URL with missing host")
    if host == "localhost" or any(host.endswith(s) for s in BLOCKED_HOST_SUFFIXES):
        raise ValueError(f"Blocked local/internal host: {host}")
    try:
        ip_lit = ipaddress.ip_address(host)
    except ValueError:
        ip_lit = None
    if ip_lit is not None:
        if not _is_public_ip(ip_lit):
            raise ValueError(f"Blocked non-public IP address: {host}")
        return parsed, str(ip_lit)
    if not resolve_dns:
        return parsed, None
    try:
        infos = socket.getaddrinfo(host, parsed.port or 443, type=socket.SOCK_STREAM)
    except OSError as exc:
        raise urllib.error.URLError(f"DNS lookup failed for {host}: {exc}") from exc
    if not infos:
        raise urllib.error.URLError(f"No DNS records for {host}")
    for info in infos:
        addr = info[4][0]
        ip_obj = ipaddress.ip_address(addr)
        if not _is_public_ip(ip_obj):
            raise ValueError(f"Blocked host {host} resolving to non-public IP {addr}")
    return parsed, infos[0][4][0]


class _PinnedHTTPSConnection(http.client.HTTPSConnection):
    def __init__(self, host, pinned_ip, port=443, timeout=8, context=None):
        super().__init__(host=host, port=port, timeout=timeout, context=context)
        self._pinned_ip = pinned_ip

    def connect(self):
        sock = socket.create_connection((self._pinned_ip, self.port), self.timeout, self.source_address)
        if self._tunnel_host:
            self.sock = sock
            self._tunnel()
        self.sock = self._context.wrap_socket(sock, server_hostname=self.host)


def resolve_image(raw_src, spec_dir, allow_fetch, cache, allow_external_images=False):
    if not isinstance(raw_src, str) or not raw_src.strip():
        fail("Node 'image' must be a non-empty string.")
    src = raw_src.strip()
    if any(ord(c) < 32 for c in src):
        fail("Node 'image' contains invalid control characters.")
    if src in cache:
        return cache[src]

    result = None
    low = src.lower()
    if low.startswith("data:"):
        m = DATA_IMG_RE.match(src)
        if not m:
            fail("Blocked unsupported data URI for node 'image' (PNG/JPEG/WebP/GIF base64 only).")
        try:
            data = base64.b64decode(re.sub(r"\s+", "", m.group(2)), validate=True)
        except ValueError:
            fail("Invalid base64 data URI in node 'image'.")
        if len(data) > MAX_IMAGE_BYTES:
            fail("Embedded data URI image exceeds 1.5 MB limit.")
        mime = sniff_image_mime(data)
        if not mime:
            fail("Data URI bytes are not a valid PNG, JPEG, WebP, or GIF image.")
        result = f"data:{mime};base64,{base64.b64encode(data).decode('ascii')}"
    elif "://" in src or low.startswith(("javascript:", "vbscript:", "file:")):
        if not low.startswith("https://"):
            fail(f"Blocked unsafe image URL scheme: {src.split(':', 1)[0]}")
        try:
            parsed, pinned_ip = assert_safe_public_https_url(src, resolve_dns=allow_fetch)
        except ValueError as exc:
            fail(str(exc))
        except urllib.error.URLError as exc:
            print(f"WARN skipping image {src}: {exc}", file=sys.stderr)
            cache[src] = None
            return None
        if not allow_fetch:
            print(f"WARN remote image fetch disabled, skipping {src}", file=sys.stderr)
            cache[src] = None
            return None
        cur_url = src
        ssl_ctx = ssl.create_default_context()
        data = None
        for hop in range(5):
            host = (parsed.hostname or "").strip().lower().rstrip(".")
            port = parsed.port or 443
            host_hdr = f"[{host}]" if ":" in host else host
            if port != 443:
                host_hdr = f"{host_hdr}:{port}"
            req_path = parsed.path or "/"
            if parsed.query:
                req_path = f"{req_path}?{parsed.query}"
            conn = _PinnedHTTPSConnection(host, pinned_ip, port=port, timeout=8, context=ssl_ctx)
            try:
                conn.putrequest("GET", req_path, skip_host=True)
                conn.putheader("Host", host_hdr)
                conn.putheader("Accept", "image/png,image/jpeg,image/webp,image/gif,*/*;q=0.1")
                conn.putheader("User-Agent", "visual-board/1.0")
                conn.putheader("Connection", "close")
                conn.endheaders()
                resp = conn.getresponse()
                if resp.status in (301, 302, 303, 307, 308):
                    loc = resp.getheader("Location")
                    if not loc:
                        print(f"WARN skipping image {src}: redirect missing Location", file=sys.stderr)
                        cache[src] = None
                        return None
                    if hop == 4:
                        print(f"WARN skipping image {src}: too many redirects", file=sys.stderr)
                        cache[src] = None
                        return None
                    cur_url = urllib.parse.urljoin(cur_url, loc)
                    parsed, pinned_ip = assert_safe_public_https_url(cur_url)
                    continue
                if resp.status != 200:
                    print(f"WARN skipping image {src}: HTTP {resp.status}", file=sys.stderr)
                    cache[src] = None
                    return None
                ctype = (resp.getheader("Content-Type") or "").split(";", 1)[0].strip().lower()
                if ctype not in ALLOWED_IMAGE_MIMES:
                    print(f"WARN skipping image {src}: disallowed content-type '{ctype}'", file=sys.stderr)
                    cache[src] = None
                    return None
                data = resp.read(MAX_IMAGE_BYTES + 1)
                break
            except ValueError as exc:
                fail(str(exc))
            except (urllib.error.URLError, http.client.HTTPException, OSError, TimeoutError) as exc:
                print(f"WARN skipping image {src}: {exc}", file=sys.stderr)
                cache[src] = None
                return None
            finally:
                conn.close()
        if data is None:
            cache[src] = None
            return None
        if len(data) > MAX_IMAGE_BYTES:
            print(f"WARN skipping image {src}: exceeds 1.5 MB limit", file=sys.stderr)
            cache[src] = None
            return None
        mime = sniff_image_mime(data)
        if not mime:
            print(f"WARN skipping image {src}: invalid image bytes", file=sys.stderr)
            cache[src] = None
            return None
        result = f"data:{mime};base64,{base64.b64encode(data).decode('ascii')}"
    else:
        p = Path(src).expanduser()
        resolved = (p if p.is_absolute() else (spec_dir / p)).resolve()
        root_dir = spec_dir.resolve()
        if not allow_external_images and not resolved.is_relative_to(root_dir):
            fail(f"Blocked image path outside spec directory: {src}")
        ext = resolved.suffix.lower()
        if ext not in ALLOWED_IMAGE_EXTS:
            fail(f"Blocked non-image file extension for node 'image': {src}")
        if not resolved.is_file():
            fail(f"Image file not found: {src}")
        if resolved.stat().st_size > MAX_IMAGE_BYTES:
            fail(f"Image file exceeds 1.5 MB limit: {src}")
        data = resolved.read_bytes()
        mime = sniff_image_mime(data)
        if not mime:
            fail(f"File contents are not a valid PNG, JPEG, WebP, or GIF image: {src}")
        result = f"data:{mime};base64,{base64.b64encode(data).decode('ascii')}"

    cache[src] = result
    return result


def node_asks_question(node):
    q = node.get("question")
    if q is not None and q is not False and (not isinstance(q, str) or bool(q.strip())):
        return True
    ticks = node.get("ticks")
    if isinstance(ticks, list) and len(ticks) > 0:
        return True
    yn = node.get("ynLabel")
    if yn is not None and yn is not False and (not isinstance(yn, str) or bool(yn.strip())):
        return True
    return False


def _check_finite_num(val, label):
    if isinstance(val, bool) or not isinstance(val, (int, float)) or not math.isfinite(val):
        fail(f"{label} must be a finite number.")
    return val


def _check_css_color(val, label):
    if not isinstance(val, str) or not CSS_COLOR_RE.fullmatch(val.strip()):
        fail(f"{label} must be a valid CSS colour value.")
    return val.strip()


def validate_section(raw, default_title, default_view, zone_defaults, ctx_label="", default_grilling=None):
    prefix = f"{ctx_label}: " if ctx_label else ""
    raw_view = raw.get("view", default_view)
    if not isinstance(raw_view, str):
        fail(f"{prefix}'view' must be 'flow' or 'mindmap'.")
    view = raw_view.strip().lower()
    if view not in ("flow", "mindmap"):
        fail(f"{prefix}'view' must be 'flow' or 'mindmap'.")

    nodes = raw.get("nodes")
    if not isinstance(nodes, list) or not nodes:
        fail(f"{prefix}must include a non-empty 'nodes' array.")

    seen = set()
    clean_nodes = []
    for idx, nraw in enumerate(nodes):
        if not isinstance(nraw, dict):
            fail(f"{prefix}node at index {idx} must be an object.")
        nid = nraw.get("id")
        ntitle = nraw.get("title")
        if not isinstance(nid, str) or not nid.strip():
            fail(f"{prefix}node at index {idx} must have a non-empty string 'id'.")
        if nid.strip() in RESERVED_IDS:
            fail(f"{prefix}reserved node id '{nid}' is not allowed.")
        if nid in seen:
            fail(f"{prefix}duplicate node id '{nid}'.")
        seen.add(nid)
        if not isinstance(ntitle, str) or not ntitle.strip():
            fail(f"{prefix}node '{nid}' must have a non-empty string 'title'.")
        node = dict(nraw)
        if "zone" in node and node["zone"] is not None and not isinstance(node["zone"], str):
            fail(f"{prefix}node '{nid}' field 'zone' must be a string.")
        for coord in ("x", "y", "w", "h"):
            if coord in node and node[coord] is not None:
                node[coord] = _check_finite_num(node[coord], f"{prefix}node '{nid}' field '{coord}'")
        if "accent" in node and node["accent"] is not None:
            node["accent"] = _check_css_color(node["accent"], f"{prefix}node '{nid}' field 'accent'")
        if "imageFit" in node and node["imageFit"] is not None:
            if not isinstance(node["imageFit"], str):
                fail(f"{prefix}node '{nid}' field 'imageFit' must be 'contain' or 'cover'.")
            fit = node["imageFit"].strip().lower()
            if fit not in ("contain", "cover"):
                fail(f"{prefix}node '{nid}' field 'imageFit' must be 'contain' or 'cover'.")
            node["imageFit"] = fit
        if "ticks" in node and node["ticks"] is not None:
            if not isinstance(node["ticks"], list):
                fail(f"{prefix}node '{nid}' field 'ticks' must be a list.")
            norm_ticks = []
            for t in node["ticks"]:
                if isinstance(t, str):
                    norm_ticks.append({"label": t})
                elif isinstance(t, dict) and isinstance(t.get("label"), str):
                    norm_ticks.append(t)
                else:
                    fail(f"{prefix}node '{nid}' has an invalid tick item.")
            node["ticks"] = norm_ticks
        clean_nodes.append(node)

    edges = raw.get("edges") or []
    if not isinstance(edges, list):
        fail(f"{prefix}'edges' must be a list.")
    clean_edges = []
    for idx, e in enumerate(edges):
        if not isinstance(e, dict):
            fail(f"{prefix}edge at index {idx} must be an object.")
        src, dst = e.get("from"), e.get("to")
        if not isinstance(src, str) or not isinstance(dst, str):
            fail(f"{prefix}edge {idx} 'from' and 'to' must be strings.")
        if src not in seen or dst not in seen:
            fail(f"{prefix}edge {idx} references unknown node '{src}' -> '{dst}'.")
        clean_edges.append(dict(e))

    zones = raw.get("zones") or []
    if not isinstance(zones, list):
        fail(f"{prefix}'zones' must be a list.")
    clean_zones = []
    for idx, z in enumerate(zones):
        if not isinstance(z, dict) or not isinstance(z.get("title"), str):
            fail(f"{prefix}zone at index {idx} must be an object with a string 'title'.")
        zid = z.get("id")
        if zid is not None:
            if not isinstance(zid, str):
                fail(f"{prefix}zone {idx} field 'id' must be a string.")
            if zid.strip() in RESERVED_IDS:
                fail(f"{prefix}reserved zone id '{zid}' is not allowed.")
        zd = dict(zone_defaults[idx % len(zone_defaults)])
        zd.update(z)
        for coord in ("x", "y", "w", "h"):
            if coord in zd and zd[coord] is not None:
                zd[coord] = _check_finite_num(zd[coord], f"{prefix}zone {idx} field '{coord}'")
        custom_fields = []
        for cfield in ("bg", "border", "dot"):
            if cfield in z and z[cfield] is not None:
                custom_fields.append(cfield)
            if cfield in zd and zd[cfield] is not None:
                zd[cfield] = _check_css_color(zd[cfield], f"{prefix}zone {idx} field '{cfield}'")
        if custom_fields:
            zd["_custom"] = custom_fields
        clean_zones.append(zd)

    raw_grilling = raw.get("grilling")
    if raw_grilling is None:
        if isinstance(default_grilling, bool):
            grilling = default_grilling
        else:
            grilling = any(node_asks_question(n) for n in clean_nodes)
    elif isinstance(raw_grilling, bool):
        grilling = raw_grilling
    else:
        fail(f"{prefix}'grilling' must be a boolean (true or false).")

    out = {
        "view": view,
        "grilling": grilling,
        "zones": clean_zones,
        "nodes": clean_nodes,
        "edges": clean_edges,
    }
    sub = raw.get("subtitle")
    if sub is None:
        sub = raw.get("tag")
    if sub is not None:
        if not isinstance(sub, str):
            fail(f"{prefix}'subtitle' must be a string.")
        if sub.strip():
            out["subtitle"] = sub.strip()
    if default_title:
        out["title"] = default_title
    return out


def validate_and_normalise(spec, zone_defaults):
    if not isinstance(spec, dict):
        fail("Spec root must be a JSON object.")
    title = spec.get("title") or spec.get("name")
    if not isinstance(title, str) or not title.strip():
        fail("Spec must include a non-empty 'title' (or 'name').")
    title = title.strip()
    subtitle = spec.get("subtitle")
    if subtitle is None:
        subtitle = spec.get("tag")
    if subtitle is not None and not isinstance(subtitle, str):
        fail("Spec 'subtitle' must be a string.")
    raw_view = spec.get("view", "flow")
    if not isinstance(raw_view, str):
        fail("Spec 'view' must be 'flow' or 'mindmap'.")
    default_view = raw_view.strip().lower()
    if default_view not in ("flow", "mindmap"):
        fail("Spec 'view' must be 'flow' or 'mindmap'.")
    top_grilling = spec.get("grilling")
    if top_grilling is not None and not isinstance(top_grilling, bool):
        fail("Spec 'grilling' must be a boolean (true or false).")

    if "pages" in spec and spec["pages"] is not None:
        raw_pages = spec["pages"]
        if not isinstance(raw_pages, list) or not raw_pages:
            fail("Spec 'pages' must be a non-empty array.")
        seen_pids = set()
        clean_pages = []
        for idx, rp in enumerate(raw_pages):
            if not isinstance(rp, dict):
                fail(f"Page at index {idx} must be an object.")
            raw_pid = rp.get("id")
            if raw_pid is None:
                pid = f"p{idx + 1}"
            elif not isinstance(raw_pid, str) or not raw_pid.strip():
                fail(f"Page at index {idx} must have a non-empty string 'id'.")
            else:
                pid = raw_pid.strip()
            if pid in RESERVED_IDS:
                fail(f"Reserved page id '{pid}' is not allowed.")
            if pid in seen_pids:
                fail(f"Duplicate page id '{pid}'.")
            seen_pids.add(pid)
            raw_label = rp.get("label") if rp.get("label") is not None else rp.get("title")
            if raw_label is None:
                label = pid
            elif not isinstance(raw_label, str):
                fail(f"Page '{pid}' field 'label' must be a string.")
            else:
                label = raw_label.strip() or pid
            sec = validate_section(
                rp,
                None,
                default_view,
                zone_defaults,
                ctx_label=f"page '{pid}'",
                default_grilling=top_grilling,
            )
            sec["id"] = pid
            sec["label"] = label
            clean_pages.append(sec)
        if len(clean_pages) == 1:
            only = clean_pages[0]
            only["title"] = title
            if subtitle is not None and subtitle.strip() and "subtitle" not in only:
                only["subtitle"] = subtitle.strip()
            only.pop("id", None)
            only.pop("label", None)
            return only
        return {
            "title": title,
            **({"subtitle": subtitle.strip()} if subtitle is not None and subtitle.strip() else {}),
            "view": clean_pages[0]["view"],
            "grilling": any(p["grilling"] for p in clean_pages),
            "pages": clean_pages,
            "zones": [],
            "nodes": [],
            "edges": [],
        }

    return validate_section(spec, title, default_view, zone_defaults, default_grilling=top_grilling)


def layout_flow(board):
    nodes = board["nodes"]
    zones = board["zones"]
    edges = board["edges"]

    has_zone_refs = bool(zones) and any(n.get("zone") for n in nodes)
    if has_zone_refs:
        zone_order = [z.get("id") for z in zones if z.get("id")]
        buckets = {zid: [] for zid in zone_order}
        unzoned = []
        for n in nodes:
            zid = n.get("zone")
            if zid in buckets:
                buckets[zid].append(n)
            else:
                unzoned.append(n)
        cur_x = 66
        max_rows = 3
        for zid in zone_order:
            group = buckets[zid]
            if not group:
                continue
            cols = (len(group) + max_rows - 1) // max_rows
            for col in range(cols):
                col_y = 104
                for n in group[col * max_rows:(col + 1) * max_rows]:
                    n["x"] = cur_x + col * 392
                    n["y"] = col_y
                    col_y += n["h"] + 58
            cur_x += cols * 392 + 124
        unzoned_cols = (len(unzoned) + max_rows - 1) // max_rows
        for col in range(unzoned_cols):
            col_y = 104
            for n in unzoned[col * max_rows:(col + 1) * max_rows]:
                n["x"] = cur_x + col * 392
                n["y"] = col_y
                col_y += n["h"] + 58
        return

    children = {n["id"]: [] for n in nodes}
    indeg = {n["id"]: 0 for n in nodes}
    for e in edges:
        children[e["from"]].append(e["to"])
        indeg[e["to"]] += 1

    depth = {n["id"]: 0 for n in nodes}
    queue = deque([nid for nid, d in indeg.items() if d == 0])
    while queue:
        u = queue.popleft()
        for v in children[u]:
            if depth[u] + 1 > depth[v]:
                depth[v] = depth[u] + 1
            indeg[v] -= 1
            if indeg[v] == 0:
                queue.append(v)

    layers = {}
    for n in nodes:
        d = depth[n["id"]]
        layers.setdefault(d, []).append(n)

    col_step = 404
    total_h = max(sum(n["h"] + 58 for n in grp) for grp in layers.values())
    for col_idx, d in enumerate(sorted(layers.keys())):
        grp = layers[d]
        grp_h = sum(n["h"] + 58 for n in grp)
        cur_y = 80 + (total_h - grp_h) // 2
        for n in grp:
            n["x"] = 60 + col_idx * col_step
            n["y"] = cur_y
            cur_y += n["h"] + 58


def layout_mindmap(board, palette):
    nodes = board["nodes"]
    edges = board["edges"]
    by_id = {n["id"]: n for n in nodes}

    root = next((n for n in nodes if n.get("root")), None)
    if root is None:
        targets = {e["to"] for e in edges}
        root = next((n for n in nodes if n["id"] not in targets), nodes[0])
    root["root"] = True

    adj = {n["id"]: [] for n in nodes}
    for e in edges:
        adj[e["from"]].append(e["to"])

    tree_children = {n["id"]: [] for n in nodes}
    seen = {root["id"]}
    q = deque([root["id"]])
    while q:
        u = q.popleft()
        for v in adj[u]:
            if v not in seen:
                seen.add(v)
                tree_children[u].append(v)
                q.append(v)
    for n in nodes:
        if n["id"] not in seen:
            tree_children[root["id"]].append(n["id"])
            seen.add(n["id"])

    def weight(nid):
        ch = tree_children[nid]
        return 1 if not ch else sum(weight(c) for c in ch)

    def subtree_h(nid):
        ch = tree_children[nid]
        own = by_id[nid]["h"] + 46
        if not ch:
            return own
        return max(own, sum(subtree_h(c) for c in ch))

    top = tree_children[root["id"]]
    right_kids, left_kids = [], []
    rw = lw = 0
    for idx, cid in enumerate(top):
        accent = by_id[cid].get("accent") or palette[idx % len(palette)]
        stack = [cid]
        while stack:
            cur = stack.pop()
            if not by_id[cur].get("accent"):
                by_id[cur]["accent"] = accent
            stack.extend(tree_children[cur])
        w = weight(cid)
        if rw <= lw:
            right_kids.append(cid)
            rw += w
        else:
            left_kids.append(cid)
            lw += w

    level_gap = 408
    root["x"] = 0
    root["y"] = 0

    def place_side(kids, direction):
        if not kids:
            return
        total = sum(subtree_h(c) for c in kids)
        cursor_y = (root["h"] - total) / 2.0

        def place(nid, depth, top_y, span_h):
            node = by_id[nid]
            node["y"] = round(top_y + (span_h - node["h"]) / 2.0)
            if direction > 0:
                node["x"] = round(root["w"] + depth * level_gap - (level_gap - 108))
            else:
                node["x"] = round(-depth * level_gap + (level_gap - 108) - node["w"])
            ch = tree_children[nid]
            if not ch:
                return
            cy = top_y
            for c in ch:
                ch_h = subtree_h(c)
                place(c, depth + 1, cy, ch_h)
                cy += ch_h

        for c in kids:
            span = subtree_h(c)
            place(c, 1, cursor_y, span)
            cursor_y += span

    place_side(right_kids, 1)
    place_side(left_kids, -1)

    min_x = min(n["x"] for n in nodes)
    min_y = min(n["y"] for n in nodes)
    for n in nodes:
        n["x"] = int(n["x"] - min_x + 60)
        n["y"] = int(n["y"] - min_y + 60)


def compute_zone_boxes(board):
    nodes = board["nodes"]
    for z in board["zones"]:
        if all(k in z for k in ("x", "y", "w", "h")):
            continue
        zid = z.get("id")
        members = [n for n in nodes if zid and n.get("zone") == zid]
        if not members:
            z.setdefault("x", 30)
            z.setdefault("y", 40)
            z.setdefault("w", 374)
            z.setdefault("h", 200)
            continue
        min_x = min(n["x"] for n in members)
        min_y = min(n["y"] for n in members)
        max_x = max(n["x"] + n["w"] for n in members)
        max_y = max(n["y"] + n["h"] for n in members)
        z["x"] = min_x - 36
        z["y"] = min_y - 66
        z["w"] = (max_x - min_x) + 72
        z["h"] = (max_y - min_y) + 104


def compute_ports(board):
    by_id = {n["id"]: n for n in board["nodes"]}
    ports_map = {n["id"]: set() for n in board["nodes"]}
    for e in board["edges"]:
        a, b = by_id[e["from"]], by_id[e["to"]]
        acx, acy = a["x"] + a["w"] / 2, a["y"] + a["h"] / 2
        bcx, bcy = b["x"] + b["w"] / 2, b["y"] + b["h"] / 2
        dx, dy = bcx - acx, bcy - acy
        if board["view"] == "mindmap" or abs(dx) * a["h"] > abs(dy) * a["w"]:
            if dx >= 0:
                ports_map[a["id"]].add("r")
                ports_map[b["id"]].add("l")
            else:
                ports_map[a["id"]].add("l")
                ports_map[b["id"]].add("r")
        else:
            if dy >= 0:
                ports_map[a["id"]].add("b")
                ports_map[b["id"]].add("t")
            else:
                ports_map[a["id"]].add("t")
                ports_map[b["id"]].add("b")

    for n in board["nodes"]:
        if not n.get("ports"):
            n["ports"] = sorted(ports_map[n["id"]])


def safe_json_for_script(obj):
    raw = json.dumps(obj, ensure_ascii=False, separators=(",", ":"))
    return raw.replace("</", "<\\/").replace("\u2028", "\\u2028").replace("\u2029", "\\u2029")


def compact_css_block(css):
    css = re.sub(r"/\*.*?\*/", "", css, flags=re.S)
    css = re.sub(r"\s+", " ", css)
    css = re.sub(r"\s*([{};,>])\s*", r"\1", css)
    css = re.sub(r":\s+", ":", css)
    css = re.sub(r"rgba\(\s*(\d+),\s*(\d+),\s*(\d+),\s*0?\.(\d+)\s*\)", r"rgba(\1,\2,\3,.\4)", css)
    css = re.sub(r"#([0-9a-fA-F])\1([0-9a-fA-F])\2([0-9a-fA-F])\3\b", lambda m: f"#{m.group(1)}{m.group(2)}{m.group(3)}".lower(), css)
    css = re.sub(r":0px\b", ":0", css)
    css = re.sub(r" 0px\b", " 0", css)
    css = re.sub(r"\b0\.(\d+)(px|em|rem|s)\b", r".\1\2", css)
    return css.replace(";}", "}").strip()


def _compact_js_segment(seg):
    res = []
    i = 0
    n = len(seg)
    prev_sig = ""
    in_str = None
    tpl_stack = []
    regex_prev = set("=([{,;:!?&|+-*~^%\n")

    def need_space(a, b):
        if not a or not b:
            return False
        if (a.isalnum() or a in "_$") and (b.isalnum() or b in "_$"):
            return True
        if a == b and a in "+-":
            return True
        return a == "/" and b == "/"

    while i < n:
        ch = seg[i]
        nxt = seg[i + 1] if i + 1 < n else ""
        if in_str:
            res.append(ch)
            if ch == "\\" and i + 1 < n:
                res.append(seg[i + 1])
                i += 2
                continue
            if ch == "`" and in_str == "`":
                in_str = None
            elif in_str == "`" and ch == "$" and nxt == "{":
                res.append("{")
                tpl_stack.append(0)
                in_str = None
                prev_sig = "{"
                i += 2
                continue
            elif ch == in_str:
                in_str = None
            i += 1
            continue
        if ch == "/" and nxt == "/":
            i += 2
            while i < n and seg[i] != "\n":
                i += 1
            continue
        if ch == "/" and nxt == "*":
            i += 2
            while i + 1 < n and not (seg[i] == "*" and seg[i + 1] == "/"):
                i += 1
            i += 2
            continue
        if ch in ("'", '"', "`"):
            in_str = ch
            res.append(ch)
            prev_sig = ch
            i += 1
            continue
        if ch == "/" and (
            not prev_sig
            or prev_sig in regex_prev
            or bool(re.search(r"(?:^|[^A-Za-z0-9_$])return$", "".join(res[-7:])))
        ):
            res.append(ch)
            i += 1
            in_cc = False
            while i < n:
                c = seg[i]
                res.append(c)
                if c == "\\" and i + 1 < n:
                    i += 1
                    res.append(seg[i])
                elif c == "[":
                    in_cc = True
                elif c == "]":
                    in_cc = False
                elif c == "/" and not in_cc:
                    break
                i += 1
            i += 1
            prev_sig = "/"
            continue
        if ch in " \t\r\n":
            had_nl = False
            while i < n and seg[i] in " \t\r\n":
                if seg[i] == "\n":
                    had_nl = True
                i += 1
            nx = seg[i] if i < n else ""
            if had_nl and prev_sig and nx and prev_sig not in ";{,([:?!&|=+-*/<>" and nx not in "})],.;:?!&|=+-*/<>":
                res.append("\n")
                prev_sig = "\n"
            elif need_space(prev_sig, nx):
                res.append(" ")
            continue
        if ch == "}" and tpl_stack:
            if tpl_stack[-1] == 0:
                tpl_stack.pop()
                res.append("}")
                in_str = "`"
                i += 1
                continue
            tpl_stack[-1] -= 1
        elif ch == "{" and tpl_stack:
            tpl_stack[-1] += 1
        res.append(ch)
        prev_sig = ch
        i += 1
    return "".join(res)


def compact_js_block(js):
    buf = []
    chunks = []
    for line in js.splitlines():
        if "/*__THEME_ZONES__*/" in line or "/*__ICONS_DATA__*/" in line or "/*__BOARD_DATA__*/" in line:
            if buf:
                chunks.append(_compact_js_segment("\n".join(buf)))
                buf = []
            chunks.append(line.strip())
        else:
            buf.append(line)
    if buf:
        chunks.append(_compact_js_segment("\n".join(buf)))
    return "\n".join(chunks)


def compact_html(page_html):
    page_html = re.sub(
        r"<style>(.*?)</style>",
        lambda m: f"<style>{compact_css_block(m.group(1))}</style>",
        page_html,
        count=1,
        flags=re.S,
    )
    page_html = re.sub(
        r"<script>(.*?)</script>",
        lambda m: f"<script>{compact_js_block(m.group(1))}</script>",
        page_html,
        count=1,
        flags=re.S,
    )
    parts = re.split(r"(<script>.*?</script>|<style>.*?</style>)", page_html, flags=re.S)
    for idx in range(len(parts)):
        if not parts[idx].startswith(("<script>", "<style>")):
            parts[idx] = re.sub(r">\s+<", "><", parts[idx]).strip()
    return "".join(parts)


def process_section(
    sec,
    spec_dir,
    allow_fetch,
    img_cache,
    icons,
    sources,
    cli_icons_dir,
    config_icons_dir,
    palette,
    allow_external_images=False,
):
    img_count = 0
    for n in sec["nodes"]:
        if n.get("image") is not None:
            resolved = resolve_image(
                n["image"],
                spec_dir,
                allow_fetch,
                img_cache,
                allow_external_images=allow_external_images,
            )
            if resolved:
                n["image"] = resolved
                n.setdefault("imageFit", "contain")
                img_count += 1
            else:
                n.pop("image", None)
        has_img = bool(n.get("image"))
        default_w = 310 if n.get("root") else 302
        default_h = (276 if n.get("root") else 266) if has_img else (110 if n.get("root") else 98)
        n["w"] = int(n.get("w") or default_w)
        n["h"] = int(n.get("h") or default_h)

        icon_name = safe_icon_name(n.get("icon") or "clock")
        n["icon"] = icon_name
        if icon_name not in icons:
            rec, src = resolve_icon(icon_name, cli_icons_dir, config_icons_dir)
            icons[icon_name] = rec
            sources.append(src)

    needs_layout = any("x" not in n or "y" not in n for n in sec["nodes"])
    if needs_layout:
        if sec["view"] == "mindmap":
            layout_mindmap(sec, palette)
        else:
            layout_flow(sec)

    compute_zone_boxes(sec)
    compute_ports(sec)
    return img_count


def main():
    parser = argparse.ArgumentParser(description="Render visual-board JSON to offline HTML.")
    parser.add_argument("spec", help="Path to input JSON spec file")
    parser.add_argument("output", help="Path to output HTML file")
    parser.add_argument("--config", default=str(DEFAULT_CONFIG), help="Optional profile config.json path")
    parser.add_argument("--template", default=str(DEFAULT_TEMPLATE), help="Optional HTML template path")
    parser.add_argument("--icons-dir", default=None, help="Optional extra folder of .svg icons")
    parser.add_argument("--fetch-images", action="store_true", default=True, help="Inline safe HTTPS images (default on)")
    parser.add_argument("--no-fetch-images", dest="fetch_images", action="store_false", help="Skip remote HTTPS image fetches")
    parser.add_argument(
        "--allow-external-images",
        action="store_true",
        default=False,
        help="Allow local image paths outside the spec directory",
    )
    args = parser.parse_args()

    spec_path = Path(args.spec).expanduser()
    out_path = Path(args.output).expanduser()
    tpl_path = Path(args.template).expanduser()
    cfg_path = Path(args.config).expanduser() if args.config else None

    if not spec_path.is_file():
        fail(f"Spec file not found: {spec_path}")
    if not tpl_path.is_file():
        fail(f"Template file not found: {tpl_path}")

    profile = load_profile(cfg_path)
    theme_css, zone_defaults, accent_palette = build_theme(profile)
    theme_zones = build_theme_zones(profile)

    try:
        spec = json.loads(spec_path.read_text(encoding="utf-8"))
    except json.JSONDecodeError as exc:
        fail(f"Invalid JSON in {spec_path}: {exc}")

    board = validate_and_normalise(spec, zone_defaults)
    icons = {}
    sources = []
    img_cache = {}
    spec_dir = spec_path.resolve().parent
    total_nodes = 0
    total_edges = 0
    total_images = 0

    sections = board["pages"] if "pages" in board else [board]
    for sec in sections:
        total_images += process_section(
            sec,
            spec_dir,
            args.fetch_images,
            img_cache,
            icons,
            sources,
            args.icons_dir,
            profile["custom_icons_dir"],
            accent_palette,
            allow_external_images=args.allow_external_images,
        )
        total_nodes += len(sec["nodes"])
        total_edges += len(sec["edges"])

    if "clock" not in icons:
        icons["clock"], _ = resolve_icon("clock", args.icons_dir, profile["custom_icons_dir"])

    tpl = tpl_path.read_text(encoding="utf-8")
    board_css_marker = "/*__BOARD_CSS__*/"
    board_js_marker = "/*__BOARD_JS__*/"
    if board_css_marker in tpl:
        css_path = tpl_path.parent / "board.css"
        if not css_path.is_file():
            fail(f"Template stylesheet not found: {css_path}")
        tpl = tpl.replace(board_css_marker, css_path.read_text(encoding="utf-8"), 1)
    if board_js_marker in tpl:
        js_path = tpl_path.parent / "board.js"
        if not js_path.is_file():
            fail(f"Template script not found: {js_path}")
        tpl = tpl.replace(board_js_marker, js_path.read_text(encoding="utf-8"), 1)

    theme_marker = "/*__THEME_CSS__*/"
    zones_marker = "/*__THEME_ZONES__*/{}"
    icons_marker = "/*__ICONS_DATA__*/{}"
    board_marker = '/*__BOARD_DATA__*/{"title":"","subtitle":"","view":"flow","zones":[],"nodes":[],"edges":[]}'
    if icons_marker not in tpl or board_marker not in tpl:
        fail("Template markers missing in board.html.")

    # Inject theme CSS before compact_html strips CSS comments.
    if theme_marker in tpl:
        tpl = tpl.replace(theme_marker, theme_css, 1)

    html = compact_html(tpl)
    # Replace data markers before injecting <title> so title text cannot collide with markers.
    if zones_marker in html:
        html = html.replace(zones_marker, safe_json_for_script(theme_zones), 1)
    html = html.replace(icons_marker, safe_json_for_script(icons), 1)
    html = html.replace(board_marker, safe_json_for_script(board), 1)
    html = html.replace("<title></title>", f"<title>{html_lib.escape(board['title'])}</title>", 1)

    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text(html, encoding="utf-8")
    size_kb = out_path.stat().st_size / 1024.0
    img_part = f" images={total_images}" if total_images else ""
    if "pages" in board:
        print(
            f"OK {out_path} preset={profile['preset']} pages={len(board['pages'])} nodes={total_nodes} "
            f"edges={total_edges}{img_part} size={size_kb:.1f}KB "
            f"icons={','.join(sorted(set(sources)))}"
        )
    else:
        print(
            f"OK {out_path} preset={profile['preset']} view={board['view']} grilling={str(board['grilling']).lower()} "
            f"nodes={total_nodes} edges={total_edges}{img_part} size={size_kb:.1f}KB "
            f"icons={','.join(sorted(set(sources)))}"
        )


if __name__ == "__main__":
    main()
