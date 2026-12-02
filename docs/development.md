# Developing Voice Demo Lab

## Plugin Layout

| Path | Purpose |
|---|---|
| `plugin.json`, `.antigravity-plugin/plugin.json`, `mcp_config.json` | Google Antigravity plugin manifests & MCP server config |
| `sidecars/studio/` | Antigravity Auxiliary Pane UI Sidecar (`sidecar.json` + `main.mjs` with fail-closed `ANTIGRAVITY_SIDECAR_UI_TOKEN` auth on all requests and `X-Demolab-Token` loopback proxy) |
| `agents/demo-researcher.md` | Specialist research subagent for grounding scripts in official docs, blogs, release notes, and videos |
| `skills/voice-demo/SKILL.md` | End-to-end orchestration workflow for slide, website, and hybrid demos, built-in browser onboarding, and Google Drive export |
| `rules/AGENTS.md` | Always-on plugin safety & routing rules |
| `.claude-plugin/`, `.mcp.json` | Claude Desktop App plugin manifests (paired with SEP-1865 MCP App `ui://voice-demo-lab/studio.html` in `mcp_server.py`) |
| `scripts/launch.sh` | Internal plugin runtime launcher (`mcp`, `ensure`, `serve`; manages `~/.demolab/venv` and ephemeral `0600` IPC port/token) |
| `scripts/sync_gdrive_folders.py` | Syncs multi-level Google Drive folder hierarchy (`parent_id`) via Antigravity's `gdrive` CLI into Studio's graphical folder picker |
| `demolab/` | Python backend: FastAPI (`api.py`), MCP server + `ui://` MCP App resource (`mcp_server.py`), data models (`models.py`), dual-provider AI Studio + Google Cloud Agent Platform settings, keychain & IPC token (`config.py`), native Save-As dialog & Google Drive folder cache (`gdrive_store.py`), self-contained `.pptx` -> SVG / PDF / 1080p & 4K PNG renderer (`pptx_render.py`), `google-genai` Gemini 3.8 Flash TTS & Voices client (`gemini.py`), Google Slides/PDF/PPTX ingestion (`sources.py`), built-in browser onboarding & file/base64 frame manager (`agy_browser.py`), pure-Pillow supersampled cards (`cards.py`), script guide & validator (`script.py`), 1080p/4K compositor (`compose.py`), and render pipeline (`pipeline.py`) |
| `web/` -> `demolab/static/` | React + TypeScript + Tailwind + `@modelcontextprotocol/ext-apps` Studio UI (`cd web && npm install && npm run build`) |
| `tests/` | Automated `pytest` suite (`uv run pytest`) |

## Local Development & Testing

```bash
uv sync
uv run pytest -v
cd web && npm install && npm run build
```

- Set `DEMOLAB_FAKE_GEMINI=1` for offline tests/development (synthesizes silent WAVs and mock voice lists without network calls).
- `tests/conftest.py` disables OS keychain access automatically during `pytest` so your real `~/.demolab` keys and profiles are never touched.
