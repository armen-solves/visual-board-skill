# Visual board schema reference

This reference matches `scripts/setup_profile.py`, `scripts/render_board.py`, and `scripts/serve_board.py`. It lists every supported field, preset, icon rule, and safety check.

## Profile configuration (`config.json`)

Create or inspect the local user profile with `scripts/setup_profile.py`. The file stays local and is ignored by `.gitignore`.

```bash
python3 -I scripts/setup_profile.py --preset swiss-clean --structure concise
python3 -I scripts/setup_profile.py --show
```

| Field | Type | Default | Allowed values |
| --- | --- | --- | --- |
| `preset` | string | `"swiss-clean"` | `"swiss-clean"`, `"warm-editorial"`, `"midnight-studio"`, `"nordic-mint"` |
| `accent` | string or null | `null` | 6-digit hex colour such as `"#0F766E"` |
| `surface` | string or null | `null` | 6-digit hex colour for cards, drawer, and HUD |
| `bg` | string or null | `null` | 6-digit hex colour for canvas background |
| `structure` | string | `"concise"` | `"concise"` or `"detailed"` |
| `custom_icons_dir` | string or null | `null` | Existing local folder holding custom `.svg` icons |

Theme presets:

- `swiss-clean`: Crisp white cards, cool light dial canvas, obsidian controls, and signal red highlights.
- `warm-editorial`: Cream paper canvas, warm ivory cards, dark espresso ink, and terracotta highlights.
- `midnight-studio`: Dark slate canvas, deep charcoal cards, light slate text, green Yes and red No highlights.
- `nordic-mint`: Soft mint canvas, clean white cards, deep pine ink, and crisp red highlights.

When `bg` or `surface` has low relative luminance (under `0.22`), the renderer switches the matching canvas or card polarity independently so text stays readable on mixed light/dark themes too. Setting a custom `accent` also derives contrast-checked `--signal-fg` / `--signal-ink` values, neutral zone defaults, an accent-led mind map branch palette, and matching dark/light flip colours while keeping explicit `spec.json` zone colours intact.

`setup_profile.py` flags:

- `--config PATH`: override the default `config.json` path next to `SKILL.md`.
- `--preset NAME`: choose one of the four presets above.
- `--accent #RRGGBB`: override the signal highlight colour.
- `--surface #RRGGBB`: override the card and drawer surface colour.
- `--bg #RRGGBB`: override the canvas background colour.
- `--structure MODE`: set `"concise"` or `"detailed"`.
- `--icons-dir PATH`: point at a local folder of `.svg` icons, or pass `""` to clear it.
- `--show`: print the resolved profile as JSON and exit without writing.

## Renderer CLI (`scripts/render_board.py`)

```bash
python3 -I scripts/render_board.py spec.json board.html
```

| Flag | Default | Purpose |
| --- | --- | --- |
| `--config PATH` | `config.json` next to `SKILL.md` | Load a different profile JSON for one render. |
| `--template PATH` | `templates/board.html` | Use an alternate HTML template. |
| `--icons-dir PATH` | none | Extra local `.svg` icon folder checked before `config.json` and bundled Lucide icons. |
| `--fetch-images` | enabled | Download and inline safe public `https://` card images. |
| `--no-fetch-images` | off | Skip remote `https://` fetches for strictly offline builds. |
| `--allow-external-images` | off | Allow local `node.image` paths outside the spec file's directory. |

## Localhost Submit server (`scripts/serve_board.py`)

```bash
python3 -I scripts/serve_board.py path/to/board.html --minutes 30
```

| Flag | Default | Purpose |
| --- | --- | --- |
| `--host IP` | `127.0.0.1` | Loopback address only (`127.0.0.1`, `::1`, or `localhost`). Non-loopback binds are rejected. |
| `--port N` | `0` | Port to bind (`0` lets the OS pick a free port, or pass `1024`-`65535`). |
| `--minutes M` | `30` | Auto-stop timeout (`0 < M <= 240`). Exits with code `124` on timeout and `130` on signal (`SIGTERM`/`SIGINT`). |
| `--answers-out PATH` | `<board>.answers.json` | Output path for the saved JSON record (written atomically with mode `0600` on POSIX). |
| `--no-save` | off | Print submitted answers to stdout without writing an answers JSON file. |
| `--url-file PATH` | none | Write the live `http://127.0.0.1:<port>/<board>.html` URL while running and unlink on exit. |

`POST /submit` contract (the **Submit** button is hidden on `file://` and shown only when `location.protocol === "http:"`):

- Accepts loopback clients only, validates a single `Host` against the exact bound host and port, requires a single same-origin `Origin` (no query or fragment), requires a single `Sec-Fetch-Site: same-origin` and single matching `Referer` when present, blocks `OPTIONS` CORS preflights, rejects any `Transfer-Encoding` header and duplicate `Content-Type` or `Content-Length`, and requires `Content-Type: application/json` (`256 KB` max body, `200,000`-char max `answers`).
- Accepts `{ "board": "<title>", "path": "<location.pathname>", "answers": "<reply text>" }` where required `path` must match the served board file (no scheme, query, or fragment).
- Saves `{ "board", "board_file", "submitted_utc", "answers" }` atomically (`0600`, symlinks refused), prints `SUBMITTED_FILE:` and `SUBMITTED_ANSWERS:` (control characters stripped) to stdout, replies `200 OK` JSON (`{ "ok": true, "status": "submitted", "saved", "message" }`), and exits `0`. Duplicate submissions return `409 Conflict`.
- Keeps **Copy Reply** available on offline `file://` boards and as a fallback if sending fails or times out.

## Top-level board JSON

| Field | Required | Type | Notes |
| --- | --- | --- | --- |
| `title` | yes | string | Board title (`name` is accepted as an alias). |
| `subtitle` | no | string | Short text under the title (`tag` is accepted as an alias). |
| `view` | no | `"flow"` or `"mindmap"` | Default layout for the board or child pages. Defaults to `"flow"`. |
| `grilling` | no | boolean | Set `true` for interactive choices, `false` for calm reading. If omitted, it auto-enables when any node has `question`, `ticks`, or a non-false `ynLabel`. |
| `pages` | no | array | Optional Chrome-style phase tabs. One page collapses to a single-page board with no tab bar. Two or more pages show the tab bar. |
| `zones` | no | array | Grouped boxes for `flow` layouts. Required only when grouping cards. |
| `nodes` | yes* | array | Non-empty list of cards (*required on top level unless `pages` is used). |
| `edges` | no | array | Directed connections between node IDs. |

## Phase tabs (`pages`)

Each entry inside `pages` is a section object with its own layout, grilling mode, zones, nodes, and edges:

| Field | Required | Type | Notes |
| --- | --- | --- | --- |
| `id` | no | string | Unique tab ID. Defaults to `"p1"`, `"p2"`, and so on. |
| `label` | no | string | Tab button text. Defaults to `title`, then `id`. |
| `subtitle` | no | string | Overrides the header subtitle when this tab is active (`tag` alias accepted). |
| `view` | no | `"flow"` or `"mindmap"` | Inherits top-level `view` if omitted. |
| `grilling` | no | boolean | Inherits top-level `grilling`, then per-page auto-detection when omitted. |
| `zones` | no | array | Section zone boxes. |
| `nodes` | yes | array | Non-empty list of cards for this tab. |
| `edges` | no | array | Connections inside this tab. |

## Zones (`zones`)

Zones visually group cards in `flow` boards. Leave out `x`, `y`, `w`, and `h` to compute boxes automatically from member cards.

| Field | Required | Type | Notes |
| --- | --- | --- | --- |
| `id` | no | string | Referenced by `node.zone`. |
| `title` | yes | string | Uppercase pill label shown on the box corner. |
| `sub` | no | string | Short plain note next to the title. |
| `x`, `y`, `w`, `h` | no | finite number | Manual position and size in pixels. Non-numbers, booleans, `NaN`, and `Infinity` fail validation. |
| `bg`, `border`, `dot` | no | CSS colour | Valid hex (`#RGB`, `#RRGGBB`, `#RRGGBBAA`), `rgb()`, `rgba()`, or simple named colour. |

## Nodes (`nodes`)

Leave out `x` and `y` for automatic layout. The renderer also fills `w`, `h`, and `ports` automatically.

| Field | Required | Type | Notes |
| --- | --- | --- | --- |
| `id` | yes | string | Unique non-empty card ID (for example `"01"`). |
| `title` | yes | string | Main card heading. |
| `zone` | no | string | Matching `zone.id` for grouped `flow` layouts. |
| `icon` | no | string | Bundled Lucide icon name, alias, or custom SVG filename. Defaults to `"clock"`. |
| `tag` | no | string | Short uppercase category label beside the card ID. |
| `sub` | no | string | One short summary line shown on the card face. |
| `context` | no | string | Background paragraph shown inside the side drawer. |
| `points` | no | array of strings | Bullet points inside the side drawer. |
| `root` | no | boolean | Marks the centre card in a `mindmap` view. |
| `accent` | no | CSS colour | Left accent bar and branch wire colour (validated CSS colour). |
| `image` | no | string | Local image path relative to the spec, base64 image `data:` URI, or safe public `https://` URL. |
| `imageFit` | no | `"contain"` or `"cover"` | Image framing inside card and drawer. Defaults to `"contain"`. |
| `imageAlt` | no | string | Accessible alt text for the image. Defaults to `title`. |
| `question` | no | string or `false` | Decision prompt shown in grilling mode. |
| `ynLabel` | no | string or `false` | Heading above Yes/No buttons. Set `false` to hide the row. |
| `yesText` | no | string | Custom positive button label (defaults to `"Yes"`, or `"Got it"` on explain mind map nodes). |
| `noText` | no | string | Custom negative button label (defaults to `"No"`, or `"Still unclear"` on explain mind map nodes). |
| `ticks` | no | array | List of strings or objects: `{ "label": "...", "rec": true, "why": "..." }`. |
| `singleSelect` | no | boolean | Set `true` for radio-style single choice ticks. Defaults to multi-select. |
| `note` | no | boolean | Set `false` to hide the custom text input in the drawer. |
| `notePlaceholder` | no | string | Placeholder text inside the custom note input. |
| `ports` | no | array | Manual edge dot positions from `["l", "r", "t", "b"]`. |
| `x`, `y`, `w`, `h` | no | finite number | Optional manual coordinates and dimensions in pixels. |

## Edges (`edges`)

| Field | Required | Type | Notes |
| --- | --- | --- | --- |
| `from` | yes | string | Existing node `id` in the same section. |
| `to` | yes | string | Existing node `id` in the same section. |
| `label` | no | string | Short text pill placed on the connecting curve. |

## Image handling and security checks

All embedded images are verified and inlined as base64 data URIs so the final HTML works offline:

- Allowed formats: `.png`, `.jpg`, `.jpeg`, `.webp`, and `.gif`, verified by magic bytes.
- Size limit: 1.5 MB (`1,572,864` bytes) per image.
- `data:` URIs allow base64 PNG, JPEG, WebP, or GIF only; SVG and HTML data URIs are blocked.
- URLs allow `https://` only (`http://`, `file://`, `ftp://`, `javascript:`, and `vbscript:` fail).
- URLs with embedded credentials, missing hosts, `localhost`, `.local`, `.localhost`, `.internal`, or non-public IP addresses (private, loopback, link-local, multicast, reserved, unspecified) are rejected both before request and on redirects.
- Custom `.svg` icons allow geometric elements only (`path`, `circle`, `rect`, `line`, `polyline`, `polygon`, `ellipse`) with safe coordinate attributes and reject `<!DOCTYPE` or `<!ENTITY`.
- Numeric coordinates and CSS colours are strictly validated, `</` inside embedded JSON is escaped to `<\/`, and template markers are filled before `<title>` escaping.

## Icon aliases and bundled Lucide icons

Common short aliases map automatically:

`phone` -> `smartphone`, `git` -> `git-branch`, `help` -> `help-circle`, `warning` -> `alert-triangle`, `gear` -> `settings`, `doc` -> `file-text`, `chart` -> `bar-chart-3`, `check-box` -> `square-check`, `folder-closed` -> `folder`.

Bundled Lucide icons (`assets/icons/lucide/`, 99 SVG files, ISC Licence):

`activity`, `alert-triangle`, `archive`, `bar-chart-3`, `bell`, `bookmark`, `book-open`, `bot`, `box`, `brain`, `bug`, `calendar`, `camera`, `check`, `check-square`, `clipboard-check`, `clock`, `cloud`, `code`, `command`, `compass`, `copy`, `cpu`, `database`, `dollar-sign`, `download`, `external-link`, `eye`, `eye-off`, `file-text`, `filter`, `flag`, `flame`, `folder`, `folder-open`, `git-branch`, `globe`, `graduation-cap`, `hammer`, `hard-drive`, `headphones`, `heart`, `help-circle`, `home`, `image`, `info`, `kanban`, `key`, `laptop`, `layers`, `layout-grid`, `lightbulb`, `link`, `list`, `lock`, `mail`, `map`, `message-square`, `mic`, `monitor`, `network`, `package`, `palette`, `pause`, `pen-tool`, `phone`, `play`, `puzzle`, `refresh-cw`, `rocket`, `route`, `router`, `search`, `server`, `settings`, `share-2`, `shield`, `sliders-horizontal`, `smartphone`, `sparkles`, `square-check`, `star`, `tablet`, `tag`, `target`, `terminal`, `thumbs-down`, `thumbs-up`, `timer`, `trash-2`, `trending-up`, `upload`, `user`, `users`, `video`, `wifi`, `workflow`, `wrench`, `zap`.
