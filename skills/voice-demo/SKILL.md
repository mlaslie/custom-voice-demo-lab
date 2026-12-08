---
name: voice-demo
description: >-
  Automate grounded, narrated 1080p and 4K demo and overview videos as a self-contained embedded plugin in Google
  Antigravity and Claude Desktop App using the user's custom or standard Gemini 3.8 Flash TTS voice via Google AI
  Studio or Google Cloud Agent Platform. Supports: (1) slides created in session + context + user instructions,
  (2) user-provided slides (Google Slides, PDF, PPTX) + context + directions, and (3) live website walkthroughs
  (e.g. console.cloud.google.com) executed 100% inside the host's built-in browser with interactive login onboarding,
  plus hybrid slide + live-website videos.
---

# Voice Demo Lab (Google Antigravity & Claude Desktop Plugin)

Voice Demo Lab automates high-quality **1080p (`1920×1080`)** and **4K (`3840×2160`)** narrated demo and overview videos completely inside **Google Antigravity** and **Claude Desktop App**, backed by either **Google AI Studio** or **Google Cloud Agent Platform** (`gemini-3.8-flash-tts`).

- **Self-contained embedded-only**: No standalone user CLI, no external Playwright browser windows, and no external system browser tabs for Studio (ephemeral loopback IPC protected by `0600` per-session cryptographic tokens).
- **Embedded Studio Panel**:
  - **Google Antigravity**: Call `open_studio(...)` and surface `[Voice Demo Studio](sidecar://custom-voice-demo-lab/studio/)` on its own line in chat so the user can open Studio in Antigravity's auxiliary side pane with one click.
  - **Claude Desktop App**: Calling `open_studio(...)` renders Voice Demo Studio directly inside Claude Desktop via SEP-1865 MCP Apps (`ui://voice-demo-lab/studio.html`).
- **Gemini TTS speaks; you research & write**: Gemini TTS (`gemini-3.8-flash-tts`, `gemini-3.8-flash-lite-tts`, `gemini-3.1-flash-tts-preview`) is used strictly for voice synthesis and custom voice design/replication. You ground the script in authoritative technical docs, recent blogs/announcements, videos, slides, and live UI state.

---

## Supported Scenarios

| Scenario | Inputs | Visual Pipeline |
|---|---|---|
| **1. Session-Created Slides** (`scenario="slides"`) | Slides created in this session (`gslides`, PDF, or PPTX) + session context + user instructions | 2× supersampled Google Cloud title cards + 1080p/4K slides |
| **2. User-Provided Slides** (`scenario="slides"`) | User's Google Slides URL/ID, `.pdf`, or `.pptx` + user context & directions | 2× supersampled title cards + 1080p/4K slides + speaker notes |
| **3. Live Website Walkthrough** (`scenario="website"`) | Website URL (e.g. `https://console.cloud.google.com` or `localhost`) + live mode (`live_video` or `screenshots`) + user context & instructions | Title cards + 1080p/4K live steps captured in the host's built-in browser with mandatory highlight callouts on narrated options/outputs |
| **4. Terminal / Code Walkthrough** (`scenario="terminal"`) | CLI commands (`gcloud`, `agents-cli`, `pytest`, `curl`), real captured output (`run_terminal_step`), & output highlight rules | Title cards + 1080p/4K dark terminal chrome with live character-by-character typing, syntax highlighting, and spotlight callouts on key output lines |
| **5. Hybrid** (`scenario="hybrid"`) | Any combination of slides, live website URL, and terminal walkthrough steps | Title cards + slides + live browser steps + terminal steps in one timeline |

### Live Website Demo Modes (`web_capture_mode`) — Always Ask the User When Unset
Whenever the user requests a **live website** or **hybrid** demo and has not explicitly specified a capture style, **ALWAYS ask the user** via `ask_question` (or concise prompt) which live demo mode they want before authoring/capturing:
1. **Live Data Entry (`web_capture_mode="live_video"`)**: Shows interactive live typing, option selection, cursor movement + click ripples, rapid multi-frame browser bursts, and/or `.mp4`/`.webm` screen clips — while spotlight-highlighting every option, field, or output the narrator describes.
2. **Annotated Screenshots (`web_capture_mode="screenshots"`)**: Uses crisp key-state 16:9 screenshots (`before`, optional silent `ff`, `result`) with spotlight `highlight` boxes and smooth transitions/zooms around every narrated option or output.

Persist the user's selection in `start_demo(..., web_capture_mode=...)` or `update_project(project_id, web_capture_mode=...)`. **Both modes require a tight, accurately labeled `highlight` box on every narrated UI option, input field, or output!**

---

## End-to-End Orchestration Workflow

### Step 1: Check Provider & Voice Setup (`get_settings`)
1. Call `get_settings()`.
2. If `setup_needed` is `true`:
   - **If the user wants Google Cloud Agent Platform with local Application Default Credentials (`ADC`)**:
     - Call `get_agent_platform_adc_status()` to check ADC availability and discovered Google Cloud project IDs.
     - If ADC is available and a project ID is known (or confirmed with the user), call `connect_agent_platform_adc(project_id=..., location="global")`. You can then pair a voice or call `design_voice(...)` to create a custom `gemini-3.8-flash-tts` voice persona!
   - **Otherwise (AI Studio API key, Service Account JSON, Express API key, or interactive voice recording)**:
     - Call `open_studio(page="setup")`.
     - In Google Antigravity, also output `[Voice Demo Studio](sidecar://custom-voice-demo-lab/studio/)` on its own line in chat. Ask the user to connect **Google AI Studio** or **Google Cloud Agent Platform** on the **Auth** tab and choose, design, or record a voice in **Voice Lab**.
     - **STOP and wait** for the user to confirm setup is complete.
   - **Security invariant**: NEVER ask for, accept, repeat, or store a `GEMINI_API_KEY`, Agent Platform API key, Service Account JSON key, or `voicekey_` token in chat or tool calls—even if pasted by the user.
3. If the user asks to design or remix a custom voice from a description ("design a warm keynote voice", "remix Puck to sound calmer"), call `design_voice(name=..., prompt=..., base_voice=...)`.
4. If the user asks for a specific saved voice ("use my formal voice", "switch to Kore"), check `list_voice_profiles()` and pass `voice_profile` to `start_demo` or call `use_voice_profile`.

---

### Step 2: Prepare Slide Decks (Scenarios 1, 2 & Hybrid)
- **Google Slides URL or Presentation ID** (`https://docs.google.com/presentation/d/<ID>/...`):
  - Preferred in Antigravity (uses your active `gslides` OAuth session so both crisp 1080p slide visuals AND speaker notes are captured):
    ```bash
    gslides readonly export <ID> <workspace_or_scratch>/deck.pdf --format pdf
    gslides readonly info <ID> --json > <workspace_or_scratch>/deck.gslides.json
    ```
  - Pass `decks=["/abs/path/deck.pdf"]` to `start_demo` (`sources.py` automatically ingests the sibling `.gslides.json` speaker notes!). You can also pass a Google Slides URL directly in `decks` when `gslides` CLI is authenticated globally.
- **Local `.pdf` or `.pptx`**: Pass absolute paths directly in `decks=[...]`.

---

### Step 3: Start the Demo Project (`start_demo`)
Call `start_demo`:
- `title`: Crisp title for the demo video.
- `goal`: 1–2 sentences stating what the viewer should walk away understanding.
- `brief`: Rich synthesis of what this AGY session built, analyzed, or discussed, plus user context.
- `scenario`: `"slides"`, `"website"`, or `"hybrid"`.
- `web_capture_mode`: For `"website"` or `"hybrid"` demos, pass `"live_video"` (live data entry / typing / option selection) or `"screenshots"` (annotated key-state screenshots). If omitted, `start_demo` returns `web_capture_mode_required: true` — ask the user which mode they want and save it with `update_project(project_id, web_capture_mode=...)`.
- `base_url`: Target website URL for `"website"` or `"hybrid"` demos (e.g. `"https://console.cloud.google.com"`).
- `target_account`: Optional expected account email, workspace, or cloud project (e.g. `"alice@example.com"` or `"demo-prod"`) so the preflight probe automatically flags an account mismatch.
- `decks`: List of exported `.pdf` / `.pptx` paths or Google Slides URLs.
- `audience` & `instructions`: User directions on tone, duration, target persona, and focus areas.

---

### Step 4: Pre-Demo Browser Launch, Login / Account Confirmation & Quick Check (Mandatory Prior to Any Web UI or Hybrid Demo)
Whenever `base_url` is set (`scenario` is `"website"` or `"hybrid"`), you **MUST** launch the browser and confirm the user's logged-in account **PRIOR to** writing the demo script (`write_script`) or capturing demo frames (`record_step_frames` — both tools enforce a hard gate until `web_auth.status` is `"authenticated"` or `"not_needed"`):

#### Layer 1: Launch Built-In Browser & Inspect Login / Active Account
1. **Launch the host's built-in browser** (in Google Antigravity: `invoke_subagent(TypeName="browser", Model="flash", ...)`; in Claude Desktop App: Claude Desktop's built-in side-panel browser tools):
   - Navigate to `base_url` and check all three logged-out signals (**never** enter credentials, and **never** inspect or extract passwords, cookies, or auth tokens):
     - **(a) Host-level auth block (`idp_blocked`)**: `NAVIGATION_NEEDS_PERMISSION` or `BROWSER_HOST_FACTS` blocked origins such as `accounts.google.com`, `login.microsoftonline.com`, Okta, Auth0, or GitHub login.
     - **(b) URL / HTTP status redirects (`login_url` / `http_auth`)**: redirects to `/login`, `/signin`, `/sso`, `/auth`, or `/oauth`, or `401`/`403` responses.
     - **(c) DOM / Accessibility HUD signals (`dom_login_form`)**: visible `<input type="password">`, `"Sign in"` / `"Continue with SSO"` CTAs, or missing authenticated app chrome.
   - **If signed in (Active-Identity Extraction)**:
     - Extract `detected_account` (visible email/handle from the top-bar account button or profile menu) and `detected_org_or_project` (visible GCP project, `project=` query param, org, or workspace label).
     - Capture a clean 16:9 preflight screenshot on `base_url` (`screenshot_path` or `screenshot_b64`).
   - **If public website requiring no login**:
     - Capture a clean 16:9 preflight screenshot (`screenshot_path` or `screenshot_b64`) and call `record_web_auth(project_id, status="not_needed", checked_url=base_url, ...)`.

#### Layer 2: User Login or Active-Account Confirmation + Quick Check
- **Case A — User is NOT logged in (`login_required`)**:
  1. Call `record_web_auth(project_id, status="login_required", checked_url=base_url, auth_wall_kind=<"idp_blocked" | "login_url" | "dom_login_form" | "http_auth">, login_url=<redirected login URL if any>, screenshot_path=..., notes="Waiting for user login in Browser pane")`.
  2. Leave the Browser pane open on the login screen, ask the user in plain text to log in directly inside the **Browser pane** and reply once logged in, and **STOP calling tools and wait**.
  3. **Quick Post-Login Check**: When the user replies that they logged in, resume the built-in browser (`send_message(Recipient=browser_conv_id, ...)` in Antigravity), verify the page is past the login wall, extract `detected_account` / `detected_org_or_project` + a fresh 16:9 screenshot, call `record_web_auth(project_id, status="authenticated", checked_url=base_url, detected_account=..., detected_org_or_project=..., ...)`, and **move right on to the demo** (Step 5 -> Step 8)!
- **Case B — An account IS ALREADY logged in (`confirm_account`)**:
  1. Call `record_web_auth(project_id, status="confirm_account", checked_url=base_url, detected_account=..., detected_org_or_project=..., ...)` (note: even if `status="authenticated"` is passed on the first probe, `record_web_auth` automatically holds `status="confirm_account"` so a pre-existing browser session is never assumed without asking the user!).
  2. Ask the user (`ask_question` or concise prompt) whether the currently logged-in account (`<detected_account>`) is the right one for this Web UI demo:
     - **`Yes — use <detected_account>`** -> call `confirm_web_auth(project_id)`, run a quick check of the landing UI if needed, and **move right on to the demo**!
     - **`Switch account / Log out first`** -> proceed to **Layer 3** below.
     - **`Public view (no login needed)`** -> call `record_web_auth(project_id, status="not_needed", checked_url=base_url)`.

#### Layer 3: Tiered Logout / Account-Switching Flow
When the user chooses to switch accounts (either from `ask_question` or from Studio):
1. Call `prepare_web_auth_switch(project_id, target_account=..., clear_step_frames=True)` (pass `clear_step_frames=True` unless the user asks to keep prior step frames). This sets `status="switching_account"`, clears stale frames if requested, and returns `switch_plan` (`strategy="idp_account_chooser"` vs `"origin_storage_wipe"`).
2. Execute the strategy returned in `switch_plan`:
   - **Google / Entra / IdP SSO (`switch_plan["strategy"] == "idp_account_chooser"`)**: Remember Antigravity's `browser` subagent is blocked from acting inside `accounts.google.com` and similar IdP auth hosts. Instruct the existing `browser` subagent to navigate the tab to `switch_plan["action_url"]` (e.g. `https://accounts.google.com/AccountChooser?continue=...`) or open the in-app avatar popover on `base_url`, then hand off to the user in plain text to choose or sign into the target account inside the **Antigravity Browser pane**, and stop/wait.
   - **`localhost` / First-Party Apps (`switch_plan["strategy"] == "origin_storage_wipe"`)**: Run `switch_plan["clear_storage_script"]` on `base_url`'s origin plus clear origin cookies, reload `base_url` to confirm the login screen appears, call `record_web_auth(project_id, status="login_required", checked_url=base_url, auth_wall_kind=..., login_url=..., screenshot_path=...)`, and pause in plain text for the user to log in with the new credentials in the Browser pane.
3. Once the user confirms they signed into the new account, resume the **same** `browser` subagent via `send_message(Recipient=browser_conv_id, ...)`, re-run Layer 1 (identity extraction + fresh 16:9 `screenshot_path`), and confirm via `confirm_web_auth(project_id)` (or `record_web_auth(status="authenticated", ..., confirm_override=True)` if overriding a previous hint).

---

### Step 5: Research Reality (`demo-researcher` + `save_research`)
Every script must be rooted in verified technical reality—never guesswork:
1. Launch the bundled **`demo-researcher`** subagent (`invoke_subagent(TypeName="custom-voice-demo-lab:demo-researcher", ...)` or `search_web` + `read_file` directly for quick checks) with:
   - Slide digest & speaker notes from `start_demo`
   - Target website observations from Step 4
   - Session context & user instructions
2. Verify official documentation, API/CLI names, architecture details, recent Google Cloud / product blog announcements, release notes, and video references.
3. Persist the grounded research dossier into the project via **`save_research(project_id, summary, items)`**.

---

### Step 6: Author the Grounded Script (`script_guide` -> `write_script`)
1. Call `script_guide()` and follow its structure and TTS ear-writing rules:
   - Open with an intro `card`, use `slide` segments for deck visuals (synthesizing meaning + speaker notes + research rather than reading slide text verbatim), use `step` segments for live website interactions (`narration` + `actions` + `after_narration`), close with a narrated recap `card`, and always finish with a closing `"Thank you"` `card` (the renderer also automatically appends a Google-styled Thank You closing slide whenever a script does not end with one).
   - Populate `"citations"` on each segment referencing the `save_research` titles or slide numbers backing that segment.
   - Write natural spoken English: no markdown, no raw URLs, spell out numbers/versions naturally, expand acronyms on first use.
2. Call `write_script(project_id, segments)`. Fix any validation `errors` and address `warnings`.
3. Present a concise outline of the script (segment titles, estimated duration, key grounded sources) and place the Studio sidecar pill on its own line:

   [Voice Demo Studio](sidecar://custom-voice-demo-lab/studio/)

4. Ask the user to review, preview the voice, and click **Approve** (or **Approve & Render in AGY**) in Voice Demo Studio—or approve in chat.
   - Only call `approve_script(project_id, True)` yourself if the user explicitly approves in chat.

---

### Step 7: Capture Live Website Frames in the Built-In Browser (`record_step_frames` — Layer 4)
For projects with `step` segments (only once `web_auth.status` is `"authenticated"` or `"not_needed"` and `web_capture_mode` is set to `"live_video"` or `"screenshots"`):
1. Execute the step choreography in the authenticated built-in browser (Antigravity's `browser` subagent via `send_message` / `invoke_subagent(TypeName="browser", Model="flash", ...)`, or Claude Desktop's built-in side-panel browser):
   - **Mandatory Highlight Rule (BOTH modes)**: Every frame shown while the narrator talks about a specific UI option, input field, button, or output MUST include a tight, accurately positioned `highlight` box (`{"x": ..., "y": ..., "w": ..., "h": ..., "label": "<Exact UI label>"}`). Visually verify each screenshot via `read_file` to place coordinates accurately!
   - **Mode A — `web_capture_mode="live_video"` (Live Data Entry / Interactive — REAL Live Capture, NOT Simulated!)**:
     - **ALWAYS capture genuine live browser interactions** inside the built-in browser by calling `await page.screenshot()` inside your browser script during real keystroke-by-keystroke typing (`for (const ch of text) { await page.keyboard.type(ch); paths.push(await page.screenshot()); }`), real dropdown/option selection (`selectOption(...)` / menu click), and real hover/click transitions (note: Antigravity's browser sandbox caps `page.screenshot()` at 16 shots per script call and writes PNGs to `browser_sandbox/screenshots/`, so chain 2 script calls if typing >14 characters).
     - Pass the ordered list of real captured PNG paths directly via **`clip_frames: [path1, path2, ...]`** (with `clip_fps`: e.g. `8`–`10` for live typing so characters literally type inside the actual input box and live autocomplete updates in real time, or `1.5`–`2.5` for real dropdown option changes) — OR pass a pre-recorded `.mp4`/`.webm` via `clip_path`. `record_step_frames` automatically encodes `clip_frames` into a crisp 16:9 `.mp4` clip and composites your `highlight` box cleanly on every frame!
     - Never fake live typing with a static screenshot + simulated `LIVE INPUT` text bar when you can capture real keystrokes directly from the live browser!
   - **Mode B — `web_capture_mode="screenshots"` (Annotated Screenshots)**:
     - Capture clean 16:9 key-state screenshots (`"before"` / `"during"` for action setup, `"ff"` for silent fast-forward loading bridges, `"result"` for completed outputs) with spotlight `highlight` boxes and optional smooth `zoom_to` on every narrated option or result.
   - **Synchronization rule**: Prefer **1 visual beat per `step` segment** so what the narrator describes is 100% visible on screen the entire time. If a `step` includes 2–3 frames in the same phase, set `"weight"` on each frame proportional to the spoken word count describing that screen so transitions never lag behind or jump ahead of the narrator.
2. Attach each step's screenshots/clips via **`record_step_frames(project_id, segment_id, frames=[...])`** (providing `clip_frames`, `clip_path`, `path`, or `image_b64` / `data_url`):
   ```json
   [
     {
       "clip_frames": [
         "/abs/path/to/shot_01_focus.png",
         "/abs/path/to/shot_02_type_G.png",
         "/abs/path/to/shot_03_type_Go.png",
         "/abs/path/to/shot_04_type_Google.png"
       ],
       "clip_fps": 9,
       "phase": "during",
       "caption": "Type query live into search box",
       "highlight": {"x": 0.338, "y": 0.580, "w": 0.274, "h": 0.054, "label": "Search Input"}
     },
     {
       "path": "/abs/path/to/step1_running.png",
       "phase": "ff",
       "caption": "Optimizing prompt",
       "ff_what": "Running Prompt Optimizer",
       "ff_elapsed": 25
     },
     {
       "path": "/abs/path/to/step1_result.png",
       "phase": "result",
       "caption": "Optimized prompt and evaluation scores",
       "highlight": {"x": 0.50, "y": 0.24, "w": 0.44, "h": 0.42, "label": "Optimized Output"},
       "zoom_to": {"x": 0.46, "y": 0.20, "w": 0.50, "h": 0.50}
     }
   ]
   ```

---

### Step 8: Readiness Check, Render & Mandatory Post-Render Visual QA (`check_demo_readiness` -> `render` -> `inspect_render_qa` -> `record_render_qa`)
1. Call `get_project(project_id)` first to pick up any line edits or pacing tweaks the user made in Voice Demo Studio.
2. Call `check_demo_readiness(project_id)` and resolve all `blockers` AND any missing-highlight, live-entry, multi-frame sync, or fast-forward `warnings`.
3. Call `render(project_id, resolution="1080p" | "4k", wait=True)` (or `wait=False` + `get_job` for longer videos). Every render automatically runs post-render QA and generates numbered MP4 **QA Contact Sheets** (`qa.contact_sheets`) — including two-point (`mid` + `SETTLED`) tiles for live-entry spans, `HL:` / `NO HIGHLIGHT` badges, and `Verify on screen:` checklists.
4. **MANDATORY POST-RENDER VISUAL QA GATE (Always runs — NEVER return a video link to the user before passing!)**:
   - Call `inspect_render_qa(project_id, render_index=0)` (or inspect `result["qa"]` from `render` / `get_job`) and visually read **EVERY PNG in `contact_sheets`** via `read_file`.
   - Verify across every single span:
     1. **Visual-to-Narration Content Match**: What the narrator describes in `spoken_during` is 100% visible, unscrolled, legible, and closely matches the actual UI screen/option/output shown on that frame (`Verify on screen:` checklist passes with zero drift).
     2. **Highlight Accuracy (Both Modes)**: Every narrated live UI option, input field, or output has an accurate, tight `highlight` callout (`highlight_coverage.percent == 100%`, zero `NO HIGHLIGHT` pills, box frames the exact control/output mentioned).
     3. **Live Data-Entry Clarity (`live_video` mode)**: Interactive typing, option selection, cursor motion, or clip playback is clearly visible and settles cleanly onto the final highlighted state.
     4. **Fast-Forward & Grounded Accuracy**: `FAST_FORWARD` banners appear **only** on silent in-progress bridges between setup narration and result reveal — never over spoken narration or already-finished result screens — and cross-platform capabilities are stated generically across all connected sources.
   - **If ANY defect, missing highlight, or content mismatch is found**: Fix the frames, highlight coordinates, `live_entry` overlays, frame `weight`s, or script, re-render (`render(project_id, force=True)`), and visually inspect the new QA contact sheets before replying to the user!
   - **Once visually verified clean**: Call `record_render_qa(project_id, status="passed", summary=...)`, then share the rendered `.mp4` clickable `file://` link and remind the user they can watch or download it in the **Render** tab of `[Voice Demo Studio](sidecar://custom-voice-demo-lab/studio/)`.
5. **Multi-Language Dubbing & Localized Captions**: Once a project is approved, call `localize_project(project_id, language="es" | "fr" | "de" | "ja" | ...)` (with optional custom `translations` or automatic Gemini translation) and `render(project_id, language="es")` (or `auto_translate=True`) to re-voice in the user's same custom Gemini 3.8 Flash TTS voice with ISO 639-2 tagged soft MP4 subtitles and localized `.vtt`/`.srt` files.
6. **Terminal / Code Walkthroughs**: For CLI demos (`scenario="terminal"` or `type="terminal"` in `hybrid`), author `terminal` segments with `command`, `output`, `lang` (`bash`, `json`, `yaml`, `python`, `diff`), and `highlights` (`[{"pattern": "Service URL:", "label": "Live Endpoint"}]` or `lines`), optionally capturing real live stdout/exit code via `run_terminal_step(project_id, segment_id)`.
7. **Automatic TTS Runaway Guard**: `pipeline.narrate()` automatically validates raw TTS clip duration against effective word/CJK counts, purges anomalous cached WAVs, and retries up to 3 times if Gemini TTS produces a runaway silence or truncated clip.

---

### Step 9: Google Drive Setup, Folder Picker Sync & MP4 Upload (`gdrive` + `sync_gdrive_state` + `record_render_drive_upload`)
**Voice Demo Studio** keeps **Push to Google Drive** greyed out whenever `gdrive` is not installed, disabled, or not signed in, showing an adjacent action button (**Install Google Drive** / **Enable Google Drive** / **Sign in to Google Drive**), and opens a **graphical Google Drive Folder Picker** once connected:

1. **Handling Install / Enable / Sign-In or Folder Refresh requests**:
   - Check `list_plugin_accounts` (and installed plugins if needed):
     - **Not installed**: Call `search_marketplace(queries=["google drive", "gdrive"])` and emit `<plugin-card catalog-id="antigravity-plugins-official/plugin/gdrive"></plugin-card>` on its own line so the user can install and sign in with one click, then stop and wait.
     - **Disabled**: Give the user `[gdrive](customization://gdrive)` so they can toggle it on in Customizations.
     - **Installed, not signed in (`not connected`)**: Run `gdrive --help` (which outputs the sign-in prompt) and emit `<plugin-card catalog-id="gdrive"></plugin-card>` on its own line so the user can sign in to Google Drive, then stop and wait.
     - **Installed and signed in**: Read the `gdrive` skill, sync the multi-level folder tree via `python3 ~/.gemini/config/plugins/custom-voice-demo-lab/scripts/sync_gdrive_folders.py --email "<email>" --depth 3` (which queries `gdrive readonly search --parent-id <id> --type folder --json` and calls `POST /api/gdrive/state`), or call `sync_gdrive_state(connected=True, account_email="<email>", folders=...)`. This immediately unlocks **Push to Google Drive** in Studio and populates its graphical folder browser with nested subfolders!
2. **Uploading to the Selected Folder (`Push to Google Drive` -> `Upload MP4 Here`)**:
   - If the user requested a `new_subfolder` inside the selected parent folder, create it first via `gdrive mutate mkdir "<new_subfolder>" --parent <folder_id> --json` (omit `--parent` if `folder_id == "root"`).
   - Upload `renders[i].file` via `gdrive mutate upload "<mp4_path>" --parent <target_folder_id> --json` (omit `--parent` when uploading directly to My Drive `root`).
   - Fetch the shareable URL via `gdrive readonly url <fileId>` (or `https://drive.google.com/file/d/<fileId>/view`).
   - Persist the Drive link back onto the project render via `record_render_drive_upload(project_id, drive_url=..., drive_file_id=..., drive_folder=..., render_index=i)` so **Voice Demo Studio** immediately displays **Open in Google Drive** on that render card.
