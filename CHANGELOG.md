# Changelog

All notable changes to `visual-board-skill` are listed in this file.

## [1.1.1] - 2026-12-30

### Fixed
- Explicitly reject `HTTP/0.9` requests (`self.request_version == "HTTP/0.9"`) inside `BoardHandler._check_loopback_and_host()` in `scripts/serve_board.py` alongside the `hasattr(self.headers, "get_all")` check, returning a proper `HTTP/1.0 403` status line and headers across Python 3.10 through 3.14 (fixes `test_visual_board.py` failure on Python 3.12 and 3.13 where `HTTP/0.9` initialises an empty `HTTPMessage` instead of a plain `dict`).
- Added regression coverage in `test_visual_board.py` for explicit 3-token `HTTP/0.9` requests alongside 2-token `HTTP/0.9` requests.

## [1.1.0] - 2026-12-30

### Added
- Generic zero-dependency localhost preview server (`scripts/serve_board.py`) that binds strictly to loopback (`127.0.0.1` or `::1`), picks a free port by default (`--port 0`), writes `<board>.answers.json` atomically (`0600`), prints `SUBMITTED_ANSWERS:` to stdout, and exits automatically (`0` on submit, `124` on timeout, `130` on signal).
- Optional `--answers-out`, `--no-save`, and `--url-file` flags on `scripts/serve_board.py`.
- One-click **Submit** button beside **Copy Reply** in `templates/board.html`, `templates/board.css`, and `templates/board.js`, hidden on offline `file://` files and shown only over `http://`.
- Full in-process test coverage in `test_visual_board.py` for `serve_board.py` security guards (loopback bind, exact `Host` check, `Origin`/`Referer`/`Sec-Fetch-Site` checks, CORS `OPTIONS` block, `Transfer-Encoding` and duplicate `Content-Length` rejection, `256 KB` cap, path pinning, symlink refusal, `0600` atomic save, `409` duplicate submit guard, `--no-save`, `--url-file`, and timeout exit).

### Fixed
- Replaced hardcoded agent-specific submit wording with generic status handling (`d.message` fallback to `"Sent to agent. You can close this page."` or `"Saved. You can close this page."`), avoiding duplicate `"Use Copy Reply."` hints on server errors.
- Added compact responsive bottom-bar spacing (`body.http-submit`) and `min-width: 0` on `.reply-summary` so `Clear`, `Copy Reply`, and `Submit` fit cleanly without overlapping on phone (`390x844`, `412x915`) and tablet (`768x1024`) viewports.
- Demoted `Copy Reply` to a clean secondary style when `Submit` is active over `http://` so only one primary CTA highlights at a time while keeping `Copy Reply` working as an instant fallback.
- Added a 10-second `AbortController` timeout on `POST /submit` so stalled connections fall back cleanly to `Retry` instead of sticking on `Sending...`.
- Locked the post-submit confirmation message in `.reply-summary` so clicking another card after submitting does not erase `"Sent to agent. You can close this page."`.

## [1.0.1] - 2026-12-30

### Added
- Local Swiss font stack (`Space Grotesk`, `Jost`/`IBM Plex Sans`, `IBM Plex Mono` with native fallbacks, zero bundled font files).
- Safer multi-tab controls: `Copy All (N)`, `Clear card`, `Clear tab`, and 2-click `Clear all`.

### Fixed
- Fixed 10 theme, dark/light flip, and WCAG-AA contrast bugs including custom accent preservation, contrast-checked foregrounds, explicit zone preservation, and per-board `localStorage` theme keys.
- Mirrored left-side mind map cards (`.branch-left`) with live port flip during card drags.
- Removed the overlapping `.active::before` card corner stripe and fixed tablet (`768x1024`) HUD and zone-pill overlaps.

## [1.0.0] - 2026-12-29

### Added
- Initial public release of `visual-board-skill`: single-file offline HTML boards (`flow` and `mindmap`), optional grilling, Chrome-style phase tabs, embedded base64 images, 4 WCAG-AA theme presets, live light/dark toggle, 99 bundled ISC Lucide icons, `setup_profile.py`, `render_board.py`, and stdlib `test_visual_board.py`.
