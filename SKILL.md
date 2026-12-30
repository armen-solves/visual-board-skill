---
name: visual-board
description: Build a lean offline interactive HTML board (flow diagram or mind map, optional grilling, optional phase tabs, and embedded card images) from a tiny JSON spec. Use ONLY for complex multi-step decisions or when the user did not understand an idea. Never use for simple one-step chats.
version: 1.1.0
license: MIT
allowed-tools: Read Write Bash WebFetch
metadata:
  tags: [diagram, mindmap, grilling, interactive, html, canvas, offline]
---

# Visual board

Build one self-contained offline HTML board from a small JSON file. Works in Claude Code, Hermes Agent, Antigravity, Codex, Cursor, and OpenCode.

## First-run personal setup

Before building the user's first board, check if `config.json` exists next to this `SKILL.md`. If `config.json` already exists, run `python3 -I scripts/setup_profile.py --show` before building a board so you match the saved `structure` (`concise` or `detailed`). If it is missing, ask these 3 short friendly questions in one message:

1. Which design style do you want: `swiss-clean` (crisp white and obsidian), `warm-editorial` (cream paper and terracotta), `midnight-studio` (dark slate with red and green highlights), `nordic-mint` (soft mint with red and green highlights), or your own `#HEX` accent and surface colours?
2. How should card text read: `concise` (short plain lines) or `detailed` (richer explanations)?
3. Should boards use the bundled 99 Lucide icons out of the box, or a local folder path with your own `.svg` icons?

Save their answers once so every future board matches their style automatically:

```bash
python3 -I scripts/setup_profile.py --preset swiss-clean --structure concise
```

Add `--accent #HEX`, `--surface #HEX`, `--bg #HEX`, or `--icons-dir /path/to/svgs` only when the user picks custom values. Run `--show` to inspect the saved profile.

## When to use

- Pick `view: "flow"` for steps, zones, or multi-step decisions.
- Pick `view: "mindmap"` when the user says they did not understand an idea or wants the big picture.
- Set `"grilling": false` for calm reading, or `"grilling": true` for Yes/No and tick choices. If omitted, grilling turns on only when a node has `question`, `ticks`, or a non-false `ynLabel`.
- Add `"pages": [...]` (2 or more tabs) for big multi-phase topics. Single-page boards hide the tab bar.
- Add `"image"` on any node for inline PNG, JPEG, WebP, or GIF visuals (`imageFit`: `"contain"` or `"cover"`). Use local files or public-domain `https://` visuals only.
- Stay in plain chat text for simple one-step questions.

## Minimal JSON spec

Write about 20 lines of JSON. Leave out `x` and `y` so the renderer lays out cards automatically.

```json
{
  "title": "Coffee cart launch",
  "subtitle": "3 quick choices",
  "view": "flow",
  "zones": [{ "id": "main", "title": "Core choices", "sub": "pick once" }],
  "nodes": [
    {
      "id": "01",
      "zone": "main",
      "icon": "sparkles",
      "tag": "Style",
      "title": "Cup branding",
      "sub": "Choose cup finish",
      "question": "Use kraft paper cups with a stamped logo?",
      "ynLabel": "Use kraft cups",
      "ticks": [{ "label": "Single-colour stamp", "rec": true, "why": "Low cost and fast to reorder." }]
    }
  ],
  "edges": []
}
```

Full schema, `config.json` presets, `mindmap` fields, and all 99 bundled Lucide icon names live in `references/schema.md`. Read it only when you need optional fields.

## Render and open

Run from the skill folder (or pass full paths):

```bash
python3 -I scripts/render_board.py path/to/spec.json path/to/board.html
```

Useful flags:

- `--config path/to/config.json`: override the saved profile for one render.
- `--icons-dir path/to/svgs`: load custom `.svg` icons for one render.
- `--no-fetch-images`: skip remote `https://` image downloads for strictly offline builds.

Open the generated `.html` file in any browser for offline use (`Copy Reply`), or serve it locally for one-click `Submit`:

```bash
python3 -I scripts/serve_board.py path/to/board.html --minutes 30
```

When opened over `http://127.0.0.1:<port>/<board>.html`, a **Submit** button appears beside **Copy Reply**. Clicking **Submit** sends `POST /submit` to `serve_board.py`, saves `<board>.answers.json` (`0600`), prints `SUBMITTED_ANSWERS: ...` to stdout, and stops the server with exit code `0` so local CLI agents wake up with the answers automatically. Offline `file://` boards keep **Copy Reply** only, and **Copy Reply** stays available as a fallback over `http://`.

`serve_board.py` binds loopback only (`127.0.0.1` or `::1`), picks a free port by default (`--port 0`), and auto-stops after `--minutes` (exit code `0` on submit, `124` on timeout, `130` on signal). Pass `--answers-out PATH`, `--no-save`, or `--url-file PATH` when needed.

## Rules

- Keep every card title, question, and option in plain, direct language matching the saved `structure` (`concise` or `detailed`).
- Do not edit `templates/board.html`, `templates/board.css`, or `templates/board.js` or add extra buttons or mode tabs when building a board.
- Check the printed file size (target under 68 KB without embedded photos) and ask before deleting temporary JSON specs.
