#!/usr/bin/env python3
"""Create or inspect the local visual-board user profile (config.json).

Python 3 standard library only; safe under `python3 -I`.
"""

import argparse
import json
from pathlib import Path
import re
import sys

SKILL_DIR = Path(__file__).resolve().parent.parent
DEFAULT_CONFIG = SKILL_DIR / "config.json"
HEX_RE = re.compile(r"^#[0-9A-Fa-f]{6}$")
PRESET_NAMES = ("swiss-clean", "warm-editorial", "midnight-studio", "nordic-mint")
STRUCTURE_NAMES = ("concise", "detailed")


def fail(msg):
    print(f"Error: {msg}", file=sys.stderr)
    sys.exit(2)


def validate_hex(value, label):
    if not isinstance(value, str) or not HEX_RE.fullmatch(value.strip()):
        fail(f"{label} must be a 6-digit hex colour such as #0F766E.")
    return value.strip().upper()


def validate_icons_dir(raw_path):
    if raw_path == "":
        return ""
    if not isinstance(raw_path, str) or any(ord(c) < 32 for c in raw_path):
        fail("--icons-dir must be a valid directory path.")
    p = Path(raw_path).expanduser().resolve()
    if not p.is_dir():
        fail(f"--icons-dir does not exist or is not a directory: {raw_path}")
    return str(p)


def load_existing(cfg_path):
    if not cfg_path.is_file():
        return None
    try:
        data = json.loads(cfg_path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        fail(f"Could not read existing config {cfg_path}: {exc}")
    if not isinstance(data, dict):
        fail(f"Existing config {cfg_path} must be a JSON object.")
    return data


def default_profile():
    return {
        "preset": "swiss-clean",
        "accent": None,
        "surface": None,
        "bg": None,
        "structure": "concise",
        "custom_icons_dir": None,
    }


def main():
    parser = argparse.ArgumentParser(description="Save or show visual-board preferences in config.json.")
    parser.add_argument("--config", default=str(DEFAULT_CONFIG), help="Optional path to config.json")
    parser.add_argument("--preset", choices=PRESET_NAMES, help="Visual theme preset")
    parser.add_argument("--accent", help="Custom accent hex colour (#RRGGBB)")
    parser.add_argument("--surface", help="Custom card/drawer surface hex colour (#RRGGBB)")
    parser.add_argument("--bg", help="Custom canvas background hex colour (#RRGGBB)")
    parser.add_argument("--structure", choices=STRUCTURE_NAMES, help="Card text density (concise or detailed)")
    parser.add_argument("--icons-dir", help="Local folder containing custom .svg icons (pass empty string to clear)")
    parser.add_argument("--show", action="store_true", help="Print the current config and exit")
    args = parser.parse_args()

    cfg_path = Path(args.config).expanduser()
    existing = load_existing(cfg_path)

    if args.show:
        out = default_profile()
        if existing:
            out.update({k: v for k, v in existing.items() if k in out})
        out["exists"] = existing is not None
        out["path"] = str(cfg_path)
        print(json.dumps(out, indent=2))
        return

    changed = any(
        val is not None
        for val in (args.preset, args.accent, args.surface, args.bg, args.structure, args.icons_dir)
    )
    if not changed:
        parser.print_help(sys.stderr)
        fail("Pass at least one option (such as --preset) or use --show.")

    cfg = default_profile()
    if existing:
        cfg.update({k: v for k, v in existing.items() if k in cfg})

    if args.preset is not None:
        cfg["preset"] = args.preset
    if args.accent is not None:
        cfg["accent"] = validate_hex(args.accent, "--accent")
    if args.surface is not None:
        cfg["surface"] = validate_hex(args.surface, "--surface")
    if args.bg is not None:
        cfg["bg"] = validate_hex(args.bg, "--bg")
    if args.structure is not None:
        cfg["structure"] = args.structure
    if args.icons_dir is not None:
        resolved = validate_icons_dir(args.icons_dir)
        cfg["custom_icons_dir"] = resolved or None

    # Validate any preserved fields so config.json stays clean.
    if cfg["preset"] not in PRESET_NAMES:
        cfg["preset"] = "swiss-clean"
    if cfg["structure"] not in STRUCTURE_NAMES:
        cfg["structure"] = "concise"
    for field in ("accent", "surface", "bg"):
        if cfg[field] is not None:
            cfg[field] = validate_hex(cfg[field], field)
    if cfg["custom_icons_dir"] is not None:
        if not isinstance(cfg["custom_icons_dir"], str) or not Path(cfg["custom_icons_dir"]).expanduser().is_dir():
            print(f"WARN saved custom_icons_dir no longer exists: {cfg['custom_icons_dir']}", file=sys.stderr)

    cfg_path.parent.mkdir(parents=True, exist_ok=True)
    cfg_path.write_text(json.dumps(cfg, indent=2) + "\n", encoding="utf-8")
    print(f"OK {cfg_path} preset={cfg['preset']} structure={cfg['structure']}")


if __name__ == "__main__":
    main()
