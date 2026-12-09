# Voice Demo Lab `v0.10.0` Backlog

Tracked backlog for end-to-end bug fixes, Studio UI parity enhancements, automated captioning, faster rendering, and local verification builds.

---

## Wave 1 — Core Backend, Concurrency, Daemon Lifecycle & Validation Bug Fixes

- [x] **BUG-01** *(High)*: Fix reversed render index (`0` = latest render, not `len - 1`) in `mcp_server.record_render_drive_upload`, `qa.record_qa_result`, and `web/src/pages/Projects.tsx`.
- [x] **BUG-02** *(High)*: Fix `compose.py` `StepSequence` ordering when `after_narration` is empty so `phase="result"` frames always render in Phase 2 (after `action` and `fast_forward`), and cache `prepare_step_base` per `(frame.file, highlight)` to avoid duplicate JPEG renders.
- [x] **BUG-03** *(High)*: Enforce validation & Web Auth gate on `mcp_server.update_segment`, add slide/`base_url` validation & `KeyError` -> `404` on `api.patch_segment`, and validate slide indices upfront in `pipeline.render` & `agy_browser.check_readiness` so narrated slides are never silently dropped.
- [x] **BUG-04** *(High)*: Eliminate version-skew & orphaned `demolab serve` daemons: single-source `__version__ = "0.10.0"` in `demolab/__init__.py`, check `/api/health` version in `client.running()` and `sidecars/studio/main.mjs` (`probeHealth`), serialize `client.ensure_server()` with `fcntl.flock` on `~/.demolab/server.lock`, track `~/.demolab/server.pid` (`0600`) to terminate superseded daemons cleanly, and hash `$ROOT` + `demolab/__init__.py` in `scripts/launch.sh` `.demolab-sync-stamp`.
- [x] **BUG-05** *(Medium)*: Escape single quotes (`'` -> `'\''`) in `compose.py` `ffconcat` `concat.txt` entries so `output_dir` paths containing apostrophes never break `ffmpeg`.
- [x] **BUG-06** *(Medium)*: Fix read-modify-write concurrency in `config.py` using `threading.RLock()` across `load`, `save`, `mutate`, `update`, and `_file_secrets` / `_write_file_secrets`, plus atomic `.tmp` + `replace` writes in `config.py` and `gdrive_store.py`.
- [x] **BUG-08** *(Medium)*: Add explicit bounds validation (`0 <= i < len(...)`, else `KeyError` -> HTTP `404`) on `slides/{n}` and all `renders/{i}/*` endpoints in `api.py`.
- [x] **BUG-10** *(Low)*: Pass `keys_by_id` to `_profile(...)` in `mcp_server.use_voice_profile` so Agent Platform profiles accurately report `"provider": "agent_platform"`.
- [x] **BUG-13** *(Low)*: Clean up `/tmp/demolab-pptx-*` temp directories in `sources.py`, add plugin binary discovery + `ensure_server()` fallback + `shared` flag preservation in `scripts/sync_gdrive_folders.py`, and update stale details in `README.md`.

---

## Wave 2 — High-Impact Backend Enhancements

- [x] **ENH-03 (Backend)**: Automatic Closed Captions / Subtitles (`demolab/subtitles.py`): generate synchronized `<stem>.vtt` and `<stem>.srt` sidecar files from `timeline["audio_spans"]` on every render, embed a toggleable soft `mov_text` English subtitle track into the MP4, store `subtitles_vtt` / `subtitles_srt` on `models.Render`, and serve `GET /api/projects/{pid}/renders/{i}/subtitles?fmt=vtt|srt`.
- [x] **ENH-04 (Backend)**: Parallel bounded TTS synthesis (`ThreadPoolExecutor(max_workers=3)` in `pipeline.render` with deduplicated text synthesis & thread-safe progress updates) + broadcast loudness normalization (`-af loudnorm=I=-16:TP=-1.5:LRA=11` in `compose.py` whenever the mixed PCM buffer has non-zero audio samples).
- [x] **ENH-05 (Backend)**: One-click Slide Deck Reload (`sources.reload_decks`, `POST /api/projects/{pid}/decks/reload`, and `reload_project_decks` MCP tool) + customizable `thank_you_subtitle` setting in `config.Settings` (default `"Thanks for watching."`) wired into `pipeline.render` -> `thank_you_card`.
- [x] **ENH-01 (Backend)**: Expose `qa_*` and subtitle metadata in `GET /api/projects` `renders_detail`, and add `GET /api/projects/{pid}/renders/{i}/qa/sheets/{sheet_idx}` (verifying path resides inside `store.pdir(pid).resolve()`).
- [x] **ENH-02 (Backend)**: Add `PATCH /api/projects/{pid}/segments/{sid}/frames/{fid}` (updating `phase`, `weight`, `caption`, `ff_what`, `ff_elapsed`, `highlight`) and `DELETE /api/projects/{pid}/segments/{sid}/frames/{fid}` in `agy_browser.py` & `api.py`.

---

## Wave 3 — Studio Frontend Bug Fixes & UI Enhancements

- [x] **BUG-07** *(Medium)*: In `web/src/App.tsx`, honor `window.__DEMOLAB_EMBED__?.initialRoute` on mount and wait for `settings !== null` on `/setup` before redirecting so unconfigured users land on `/auth` instead of `/voice-lab`.
- [x] **BUG-09** *(Medium)*: Sync TypeScript interfaces in `web/src/api.ts` (`StepFrame` with `"ff"` & `weight`, `Render` & `RenderDetail` with `qa_*` and `subtitles_*`, `Settings.thank_you_subtitle`, plus new API helpers & URL builders).
- [x] **BUG-11** *(Low)*: Replace sandboxed `window.confirm(...)` in `web/src/pages/project/ScriptTab.tsx` with `<ConfirmDialog>`.
- [x] **BUG-12** *(Low)*: Fix `1:60` timestamp rounding in `ScriptTab.tsx` and `RenderTab.tsx`, and fix `RenderTab.tsx` web-auth checklist wording & hard-blocker behavior (`soft: false` whenever `needsWeb` is true).
- [x] **ENH-01 (UI)**: Display QA status badges on `Projects.tsx` and `RenderTab.tsx`, plus a collapsible **Post-Render QA & Contact Sheets** viewer on `RenderCard` with issue list, **Re-run QA** / **Mark QA Passed** buttons, and a contact-sheet `<dialog>` lightbox.
- [x] **ENH-02 (UI)**: In `RehearseTab.tsx`, properly badge `"ff"` frames (`amber`) and `weight`, and add an interactive **Edit Frame** modal allowing users to edit `phase`, `weight`, `caption`, `ff_what`, `ff_elapsed`, adjust `highlight` spotlight coordinates on the 16:9 preview, or delete a frame.
- [x] **ENH-03 (UI)**: Attach `<track kind="captions" ... />` (with `crossOrigin="anonymous"` on `<video>`) in `RenderTab.tsx` and `Projects.tsx`, plus `.VTT` / `.SRT` download links on `RenderCard`.
- [x] **ENH-05 (UI)**: Add **Reload Slides** button on `ScriptTab.tsx` when slide decks are attached, and **Closing Thank-You subtitle** field on `Settings.tsx`.

---

## Completed — `v0.11.0` Dual Live Website Modes & Enhanced Visual QA

- [x] **ENH-06**: Dual Live Website Demo Modes (`live_video` with real frame-by-frame `clip_frames` browser typing/dropdown capture & `screenshots` annotated mode), mandatory highlight callouts across both modes, interactive mode selection, and automatic post-render visual QA gate with two-point live contact sheets.

---

## Wave 4 — `v0.12.0` Reliability, Multi-Language Dubbing & Terminal Walkthroughs *(Completed)*

- [x] **ENH-07** *(High)*: **Automatic TTS Runaway Guard & Auto-Retry** — Add a duration-vs-word-count (and CJK-aware) anomaly guard inside `pipeline.narrate()` and `pipeline.preview()` that automatically detects runaway/truncated Gemini TTS audio clips (including stale anomalous cache hits), unlinks the defective WAV, and retries synthesis up to 3 times before failing cleanly so renders never stall or produce 7-minute silent glitches.
- [x] **ENH-08** *(High)*: **Multi-Language Dubbing & Localized Captions** — Translate an approved project script into target languages (Spanish, French, German, Japanese, Portuguese, Italian, Chinese, Korean, etc.) via Gemini or agent-supplied translations, re-voice using the user's same custom replicated Gemini 3.8 Flash TTS voice (preserving speaker identity), render localized MP4s with ISO 639-2 tagged soft `mov_text` subtitles, generate localized `.vtt`/`.srt` tracks (with CJK-safe wrapping), and run localized post-render QA.
- [x] **ENH-09** *(High)*: **Terminal / Code Walkthrough Mode (`scenario="terminal"` + `segment.type="terminal"`)** — Support standalone developer CLI demos and hybrid slide/web/terminal demos with real command execution & output capture (`run_terminal_step`), live character-by-character command typing, syntax-highlighted commands & output (`bash`, `json`, `yaml`, `python`, `diff`), and spotlight callouts on key output lines (by line number or regex/substring pattern) verified by post-render visual QA.

---

## Wave 5 — `v0.13.0` Brand Templates & Watermarks *(Completed)*

- [x] **ENH-10** *(Completed)*: **Custom Brand Themes & Watermarks (Native PowerPoint `.pptx`/`.potx`/`.thmx` & Google Slides)** — Native Microsoft Office importer (`pptx_render.extract_pptx_brand_assets` + `brands.import_from_pptx`, 100% offline with zero Google or Office dependency) and native Google Slides importer (`brands.import_from_gslides` reading Google Slides JSON AST via `gslides` with zero Office dependency), extracting palette, fonts, embedded corner logos, and placeholder-free 16:9 cover/content/closing backdrops, plus Studio Settings & per-project selectors for logo watermarks, card layouts, colors, and lower-third speaker badges.

---

## Wave 6 — `v0.14.0` Pronunciation Glossary & Distribution Pack *(Completed)*

- [x] **ENH-11** *(Completed)*: **Pronunciation Glossary & Acronym Dictionary** — Workspace-level, per-brand, and per-project pronunciation map (`demolab/pronunciation.py`, e.g. `kubectl` → `"kube control"`, `gRPC` → `"gee R P C"`, `ADK` → `"A D K"`) applied automatically at Gemini TTS synthesis time (whole-word, case-aware, non-cascading) while preserving exact technical spelling on slides, terminal output, and `.vtt`/`.srt` captions, with interactive Voice Lab UI management, built-in tech presets, and live spoken preview testing.
- [x] **ENH-12** *(Completed)*: **Auto-Chapters, Description & Thumbnail Pack** — Embedded clickable MP4 chapter markers (`ffmetadata` + `-map_chapters`) per rendered segment, copy-ready timestamped `<stem>.chapters.txt` description summaries for YouTube/Drive/Slack, and crisp 16:9 branded `<stem>.thumb.png` thumbnails generated on every export with clickable video-seeking chapters, copy, and download controls in Studio's Render tab.
