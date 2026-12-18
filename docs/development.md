# Development and agent integration

[Back to the README](../README.md)

The local server manages settings, workspaces, history, downloads and job scheduling. The browser handles interaction and display, while provider adapters build requests and read responses. The MCP server exposes the generation engine to agents.

## Code layout

| Files | Role |
|---|---|
| `server.py` | Local HTTP server, saved work and generation scheduling |
| `index.html`, `ui_core.js` | Page markup and interaction; pure state and rendering functions in `ui_core.js` |
| `providers/` | Model catalogs, pricing, provider settings, request payloads and response handling |
| `ref_tags.py` | Translation of `@image N` tags into model-specific wording |
| `prompt_remix.py`, `prompt_nlp.py` | Splice search and grammar-based remix styles |
| `mcp_server.py` | MCP interface to the generation engine |
| `dev_notes.py` | Page annotations recorded in a locally created `TODO.md` with code references |
| `start.sh`, `stop.sh` | Shell launchers; `PORT=9000 ./start.sh` overrides the saved port |
| `start.ps1`, `stop.ps1`, `tools/windows_launcher.ps1` | Native Windows launchers and server ownership checks |
| `qrcodegen.py` | Project Nayuki’s MIT-licensed QR code generator for device pairing |
| `VERSION`, `CHANGELOG.md` | Displayed version and release history |

A provider module declares its catalog with `KEY_NAME`, `DISPLAY_NAME` and `MODELS`; `BASE` and `API_HOSTS` add its row under **API keys**. Saved API connections hold a name, base URL and encrypted key. Generation through a connection requires a provider adapter.

Results are downloaded from the URLs that a provider's `poll` returns. A provider that delivers results another way, such as image data in the reply, defines `fetch_output(http, base, url, key, timeout=…)` to return `(status, bytes)` for each of them. When a result is gone before it was saved, `poll` or `fetch_output` raises `ProviderError(..., resubmit=True)`, and **Retry** then submits a new request instead of waiting on the lost one.

## Checks and tools

Prepare an isolated source copy before running checks, so tests cannot write to your saved work:

```sh
python3 tools/prepare_checks.py prepare /tmp/mondocraft-checks
cd /tmp/mondocraft-checks
.venv/bin/python -m unittest discover -s tests
node --test tests/test_ui_core.js
node tools/ui_check.js
```

Choose a new destination outside the source folder. The helper copies tracked source, links the existing
virtual environment and backs up private files outside the source folder. It copies the local neutral Test
catalog when present; a fresh clone gets a small neutral catalog generated in code. Config, API keys,
history and other workspaces are not copied. Announcements start empty. No check needs a paid generation;
use mocks for provider submissions and read-only calls for catalogs, schemas, pricing and accounts.

Afterward, run `python3 tools/prepare_checks.py verify /tmp/mondocraft-checks` from the source folder to
check that its private files retain their original modification times and sizes. Keep changes focused,
preserve provider output bytes and run the checks for the code you changed. Never use personal catalogs
or paid model submissions as test fixtures.

- `python3 tools/run_tests.py` runs Python and page-logic tests, skipping tests whose covered code has not changed since their last pass. `--all` runs everything; `-v` lists tests.
- `.venv/bin/python -m unittest discover -s tests` runs the Python suite directly. Grammar-based remix checks use spaCy’s `en_core_web_sm` model when installed.
- `node --test tests/test_ui_core.js` runs the page-logic tests.
- `node tools/ui_check.js` runs the headless Chromium browser suite. `--only-3d` runs its small 3D check alone; `--3d-extended` includes detailed editor checks.
- `powershell -NoProfile -ExecutionPolicy Bypass -File tools\test_windows_launcher.ps1` runs the mocked Windows PowerShell 5.1 launcher checks. `python -m unittest discover -s tests -p test_windows_launcher.py` checks interpreter selection and script contracts.
- `python3 tools/backup.py [OUTPUT.zip]` archives every tracked file in the last commit. It excludes ignored data and uncommitted changes; it is a local backup, not a publication filter.

The native Windows launcher checks cover starting from a path with spaces, configured and explicit ports, repeated starts, stopping and both log files. The mock harness checks script behavior without launching a server.

## Developer mode

Turn on **Options → Developer mode** to annotate the page and collect debugging details:

- **Ctrl+Shift+Alt+click** opens a note box for the element under the pointer. Enter adds a Dev note to `TODO.md`, created locally when needed, with the element, page state and relevant code lines; Escape closes the box.
- Page JavaScript errors appear in `mondocraft.log` as `[page error]` lines.
- **⎘ Copy debug info** copies the version, browser, model, mode, settings and recent page errors. Notes and debug information exclude prompt text.

## MCP server

The MCP tools list models, estimate costs, generate, reopen past settings and manage saved prompts. Register the server with Claude Code using:

```sh
claude mcp add mondocraft -- /full/path/to/mondocraft/.venv/bin/python /full/path/to/mondocraft/mcp_server.py
```

Available tools are `mondocraft_status`, `mondocraft_list_models`, `mondocraft_estimate_cost`, `mondocraft_generate`, `mondocraft_list_recent`, `mondocraft_get_batch`, `mondocraft_get_draft`, `mondocraft_remix`, `mondocraft_list_prompts` and `mondocraft_save_prompt`.

The generation and remix tools require `max_cost_usd` and refuse submission when the list-price estimate exceeds it. Submissions are not retried automatically. References accept HTTPS URLs or paths to images generated by the app.

The MCP process uses the saved provider's key (e.g. `WAVESPEED_API_KEY`). Outputs go to the configured download folder and history; a running browser server loads MCP results on its next restart.
