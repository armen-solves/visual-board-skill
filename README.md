# visual-board-skill

![Zero Dependencies](https://img.shields.io/badge/dependencies-zero%20(Python%20stdlib)-15803D)
![Offline HTML](https://img.shields.io/badge/output-offline%20HTML-0C0D10)
![Cross-Agent Skill](https://img.shields.io/badge/works%20with-Claude%20%7C%20Hermes%20%7C%20Codex%20%7C%20Cursor-2F5597)
![MIT Licence](https://img.shields.io/badge/licence-MIT-4B5362)

Turn a small JSON file into one lean offline HTML board. Click cards, read big ideas without scrolling through walls of text, and either copy one neat reply or click `Submit` to send answers straight back to your local agent.

## Why I built this

AI agents love sending five-paragraph walls of questions. When you need to make four linked choices, plain chat gets tiring fast. You lose track of what you answered, which choice affects another, and what the whole plan looks like.

I built `visual-board-skill` so an agent can hand you one clean clickable canvas instead. Simple chats stay in chat. When a decision gets tangled or an idea feels fuzzy, the agent writes about 20 lines of JSON, runs one Python script, and opens a single HTML file that works offline in any browser.

## Screenshots

| Desktop grilling flow | Multi-phase tabs and mind map | Mobile view |
| --- | --- | --- |
| ![Desktop grilling flow](screenshots/desktop-grilling.png) | ![Multi-phase tabs and mind map](screenshots/desktop-phases.png) | <img src="screenshots/mobile-grilling.png" alt="Mobile grilling flow" width="260" /> |

Left: `examples/simple-grilling.json` in `swiss-clean` mode with the side drawer open (`~67 KB` rendered HTML, including the live light/dark flip and localhost `Submit` support). Centre: `examples/product-launch.json` showing three Chrome-style phase tabs, a calm explain mind map, and an embedded PNG card illustration. Right: the same 4-card board at phone width (`412x915`) with card `01` zoomed cleanly above the open bottom-sheet drawer.

## Quickstart (60 seconds)

Requires Python 3 only. No `pip install`, no Node server, and no internet connection needed after cloning.

### Copy-paste prompt for your agent

Paste this into Claude Code, Hermes Agent, Antigravity, Codex, Cursor, or OpenCode:

```text
Install the visual-board skill from this repository into my agent skills folder. Read SKILL.md, ask me the 3 first-run style questions, and run python3 -I scripts/setup_profile.py with my choices. Then render examples/simple-grilling.json to an HTML file so I can open it.
```

### Manual install and test

```bash
git clone https://github.com/armen-solves/visual-board-skill.git
cd visual-board-skill
python3 -I scripts/setup_profile.py --preset swiss-clean --structure concise
python3 -I scripts/render_board.py examples/simple-grilling.json out/cabin.html
```

Open `out/cabin.html` directly in any browser for offline `Copy Reply`, or serve it on localhost for one-click `Submit`:

```bash
python3 -I scripts/serve_board.py out/cabin.html --minutes 30
```

When opened over `http://127.0.0.1:<port>/cabin.html`, a **Submit** button appears beside **Copy Reply**. Clicking **Submit** saves `out/cabin.answers.json` (`0600`), prints `SUBMITTED_ANSWERS: ...` to stdout, and stops the server automatically so local agents wake up with your choices.

### First-run personal setup

When `config.json` is missing next to `SKILL.md`, the agent asks three short questions once and saves your answers locally (`config.json` is git-ignored):

1. Design style: `swiss-clean` (crisp white and obsidian), `warm-editorial` (cream paper and terracotta), `midnight-studio` (dark slate with red and green highlights), `nordic-mint` (soft mint with red and green highlights), or your own `#RRGGBB` accent, surface, and background hex colours.
2. Text density: `concise` (short plain lines) or `detailed` (richer explanations).
3. Icons: the 99 bundled Lucide icons out of the box, or a local folder path holding your own `.svg` icons.

Run `python3 -I scripts/setup_profile.py --show` at any time to check your saved profile. Full options live in [references/schema.md](references/schema.md).

## What it does

- **Grilling flow.** Cards sit in clean left-to-right zones. Each card opens a side drawer with optional Yes/No buttons, recommended ticks, single or multi-select choices, a custom note box, and a `Clear card` link when answered. On multi-tab boards, `Copy All` copies every answered question across all tabs together in one neat summary line; `Clear tab` clears only the open tab, and `Clear all` uses a 2-click confirmation so you never lose progress by accident.
- **Mind map.** Set `view: "mindmap"` when an idea feels confusing. A centre root card branches left and right with mirrored card edges facing the wires so you can read calmly.
- **Optional grilling.** Set `"grilling": false` for quiet reading with zero progress pills or nagging badges. Leave it out and the renderer turns grilling on only when a card has `question`, `ticks`, or a non-false `ynLabel`.
- **Chrome-style phase tabs.** Add `"pages": [...]` with two or more sections to split a large project across tabs, each with its own view, grilling mode, and answer badge count. Single-page boards hide the tab bar.
- **Card images.** Add `"image"` to any card to embed PNG, JPEG, WebP, or GIF visuals (`contain` or `cover` framing) straight into the HTML as base64 data URIs so the file stays portable offline.
- **Live light/dark flip.** Click the moon or sun icon in the bottom-left zoom bar to switch any board between its native palette and WCAG-AA dark or light mode in real time. Custom brand accents, contrast-checked foregrounds, and explicit zone colours stay intact on flip, and theme choice is saved per board in browser `localStorage`.
- **Phone, tablet, and desktop layouts.** Touch pinch-to-zoom, pan, drag-to-arrange cards, keyboard arrows, Escape to close, `?open=<id>` / `?page=<id>` deep links, and a mobile bottom sheet drawer all work out of the box.
- **One-click localhost Submit.** Run `scripts/serve_board.py` to serve a single board strictly on `127.0.0.1` (`::1` supported too) with an OS-picked free port and auto-stop timer. Over `http://`, **Submit** becomes the primary button beside a secondary **Copy Reply**, posts answers to `POST /submit`, writes `<board>.answers.json` (`0600`), prints `SUBMITTED_ANSWERS:` to stdout, and shuts down cleanly so local CLI agents resume without copy-paste. Offline `file://` files keep **Copy Reply** only.
- **Zero template edits.** Agents only write small JSON specs. `templates/board.html`, `templates/board.css`, and `templates/board.js` stay untouched, and un-imaged boards stay under 68 KB.

## Security and self-check

Run the built-in Python stdlib self-check (works under `python3 -I`):

```bash
python3 -I test_visual_board.py
```

It runs in-process (zero subprocess calls) and tests `setup_profile.py` presets, deleted saved icon directories, and hex validation, both example JSON files, single-page explain versus grilling auto-detection and top-level `grilling` inheritance, all four theme presets plus mixed light/dark custom polarities, numeric and CSS colour XSS rejections, reserved ID and wrong-type rejections, custom SVG `viewBox` and symlink fences, `</script>` and marker-in-title escaping, SSRF/path-traversal/non-image rejections, DNS IP pinning on redirects, localhost `serve_board.py` loopback/Host/Origin/CSRF/size/409/symlink/timeout guards, and a repo-wide private leak scan. It prints `VISUAL_BOARD_SELF_CHECK_OK` and exits `0`. Run `node --check` separately against the rendered `<script>` body when `node` is installed.

Built-in renderer guards:

- Local `node.image` paths must resolve inside the spec file's directory (blocking `../` traversal, absolute paths, and escaping symlinks) unless `--allow-external-images` is passed explicitly.
- Images allow PNG, JPEG, WebP, and GIF only, checked by magic bytes and capped at 1.5 MB.
- SVG and HTML data URIs are blocked.
- Remote image fetching allows public `https://` URLs only, pins the validated IP per hop to prevent DNS rebinding TOCTOU, and rejects credentials, `localhost`, `.local`, `.internal`, private or loopback IPs, and link-local addresses before download and on redirects. Pass `--no-fetch-images` for strictly offline renders.
- Custom `.svg` icons stay fenced inside the configured icon directory (blocking escaping symlinks), keep safe geometric tags and attributes only with validated `viewBox` values, and reject `<!DOCTYPE` and `<!ENTITY`.
- Coordinates (`x`, `y`, `w`, `h`) must be finite numbers, CSS colours pass an allowlist pattern, reserved IDs (`__proto__`, `prototype`, `constructor`) are blocked, viewer state uses `Map`, and embedded JSON escapes `</` as `<\/`.
- `scripts/serve_board.py` binds loopback only (`127.0.0.1` or `::1`), serves only the single target `.html` file with strict CSP (`frame-ancestors 'none'`) and `X-Frame-Options: DENY`, enforces exact `Host`, `Origin`, `Sec-Fetch-Site`, `Content-Type: application/json`, single `Content-Length`, and `256 KB` body caps on `POST /submit`, refuses symlinks, writes `<board>.answers.json` atomically (`0600`), and exits after one submission or timeout.

### Static scan status

I ran NVIDIA `SkillSpector v2.12.0` (`skillspector scan --no-llm`) against a staged copy of `v1.1.0` on 2026-12-30 after adding `scripts/serve_board.py` (zero `subprocess` imports, loopback-only bind) and `CHANGELOG.md`. It reported **`0/100` (`LOW`)** with **0 security issues detected** and **`100.0%` coverage** (`117/117` inspectable files fully inspected, `0` partially inspected, `0` uninspected, and `0` `static_parse_limit` exceptions).

## Credits and open-source attributions

Thank you to the projects and ideas that shaped this skill. Full details live in [NOTICE](NOTICE).

- **Lucide Icons** (`lucide-static v1.80.0`, ISC Licence, with Feather-derived icons under MIT Licence). 99 icons bundled in `assets/icons/lucide/` with original licence text in [assets/icons/lucide/LICENSE](assets/icons/lucide/LICENSE).
- **Google Material Symbols** (Apache 2.0, `https://fonts.google.com/icons`). Supported via optional local `--icons-dir`; not bundled.
- **Optional local system typefaces** (referenced by CSS stack only, never bundled or fetched): Space Grotesk (Florian Karsten, SIL OFL 1.1), Jost (Owen Earl / indestructible type*, SIL OFL 1.1), IBM Plex Sans & Mono (IBM, SIL OFL 1.1), Inter (Rasmus Andersson, SIL OFL 1.1), and JetBrains Mono (JetBrains, SIL OFL 1.1), with native system sans-serif and monospace fallbacks.
- **Design inspirations** (no third-party source code copied): [tldraw](https://www.tldraw.com) for the calm infinite canvas, [n8n](https://n8n.io) for node cards and curved edge wiring, [JSON Canvas](https://jsoncanvas.org) for compact node/edge JSON, Swiss International Typographic Style for grid clarity, and *Atomic Habits* by James Clear (Four Laws of Behavior Change) for obvious defaults and low friction.

## FAQ

**Does the generated HTML need internet access?**
No. Icons, styles, scripts, and embedded images live inside the single `.html` file.

**Can I change the colours after setup?**
Yes. Re-run `python3 -I scripts/setup_profile.py --preset midnight-studio` or pass `--accent`, `--surface`, and `--bg` with 6-digit hex codes. You can also pass `--config` to `render_board.py` for a single board.

**Why did a remote image not appear?**
The renderer skips URLs that fail DNS, return a non-image MIME type, exceed 1.5 MB, or run with `--no-fetch-images`. Check stderr warnings for the reason.

**Does this store my answers on a server?**
No remote server is involved. Offline `file://` boards keep answers only in browser memory until you click `Copy Reply`. When you opt into `scripts/serve_board.py`, answers stay strictly on your own machine (`127.0.0.1`), save to a local `0600` JSON file (unless `--no-save` is set), and print to stdout before the server exits.

See [CHANGELOG.md](CHANGELOG.md) for full release notes across versions.

## Licence and credit

Created by **Armen B** ([@armen-solves](https://github.com/armen-solves)). Contact: `armen.solves@gmail.com`.

Released under the [MIT Licence](LICENSE). Bundled Lucide icons stay under their ISC and Feather MIT terms in [assets/icons/lucide/LICENSE](assets/icons/lucide/LICENSE).
