# Voice Demo Lab

Automate research-grounded, **1080p (`1920×1080`) and 4K (`3840×2160`)** narrated demo and overview videos from **slides**, **live websites**, **CLI/terminal walkthroughs**, or **hybrid workflows** — orchestrated end-to-end as a self-contained embedded plugin inside **Google Antigravity** and **Claude Desktop App**, voiced in **your custom `gemini-3.8-flash-tts` voice** (replicated or prompt-designed) or any standard Gemini catalog voice across **Google AI Studio** and **Google Cloud Agent Platform**.

> **Self-Contained Embedded Architecture (`v0.14.0`)**: Voice Demo Lab runs strictly inside your desktop AI environment — **Google Antigravity** (native Sidecar auxiliary pane + built-in `browser` subagent) and **Claude Desktop App** (SEP-1865 MCP App `ui://` view + built-in Chromium side-panel browser) — with zero standalone CLI windows, zero external Playwright windows, and zero external system browser tabs.

---

## Supported Demo Scenarios

1. **Slides Created in Session + Context + Instructions**
   Build a Google Slides deck (or PDF/PPTX) during your Antigravity or Claude Desktop session, then ask the agent to turn it into a narrated video. `.pptx` and `.pdf` decks render natively in pure Python with zero LibreOffice or Keynote dependency at either **`1080p` (`1920×1080`)** or **`4K` (`3840×2160`)**, combining your slides, speaker notes, session context, and verified technical research into a cohesive script.
2. **User-Provided Slides + Context + Directions**
   Point the agent at an existing Google Slides URL/ID, `.pdf`, or `.pptx` deck along with your audience, tone, target runtime, and focus areas — rendered natively in pure Python with zero external office suite required at **`1080p`** or **`4K`**, with one-click **Reload Slides** whenever your deck changes.
3. **Live Website Walkthroughs (Dual Capture Modes in the Built-In Browser)**
   Give the agent any live web app or cloud console URL (for example `https://console.cloud.google.com` or `http://localhost:3000`). Using Antigravity's built-in `browser` subagent or Claude Desktop's built-in side-panel browser, it runs an **interactive login onboarding check** first, then captures in whichever mode you choose:
   - **`live_video` (Live Data Entry / Interactive)**: Real frame-by-frame live browser capture (`clip_frames`) showing genuine keystroke-by-keystroke typing, dropdown selection, and live UI updates assembled into smooth 16:9 video clips.
   - **`screenshots` (Annotated Screenshots)**: Crisp key-state `1080p` / HiDPI `4K`-ready `before`, silent `ff` (fast-forward), and `result` screenshots with smooth zooms and transitions.
   - Both modes attach tight, labeled **spotlight callouts** whenever the narrator references a specific UI option, input field, or output.
4. **Terminal / Code Walkthrough Mode (`scenario="terminal"`)**
   Run real local CLI commands (`gcloud`, `agents-cli`, `pytest`, `git`, `curl`, etc.) with live character-by-character typing, syntax-highlighted commands & output (`bash`, `json`, `yaml`, `python`, `diff`), exit-status badges, and spotlight callouts on key output lines (by line number or regex/substring pattern).
5. **Hybrid (Slides + Live Website + Terminal)**
   Blend branded title cards, architecture slides, live browser walkthroughs, and terminal steps into a single **1080p or 4K MP4**.

---

## Key Capabilities (`v0.10.0`–`v0.14.0`)

- **Custom Presentation Templates & Watermarks (Native PowerPoint & Google Slides)**:
  - **Microsoft PowerPoint (`.pptx`, `.potx`, `.thmx`) — 100% Local & Offline**: Extracts `theme1.xml` color palettes, heading/body fonts, embedded corner logos, and clean placeholder-free 16:9 `intro`, `content`, and `closing` backdrops directly in pure Python — zero Google account, PowerPoint, or LibreOffice required.
  - **Google Slides (URL or Presentation ID) — 100% Native**: Reads Google Slides' native JSON AST via `gslides` to extract color schemes, slide backgrounds, decorative accent shapes, fonts, logos, and clean zero-text backdrops — zero Microsoft Office required.
  - Manage all templates in the top-level **Templates** tab (upload/import, set global default or per-project override, customize colors, card layouts, corner logo watermarks, and lower-third speaker badges, or delete templates). Example starter templates are included under [`examples/templates/`](examples/templates/).
- **Multi-Language Dubbing & Localized Captions**:
  - Translate any approved script into **12 supported languages** (`en`, `es`, `fr`, `de`, `ja`, `pt`, `it`, `zh` Mandarin, `ko`, `hi`, `nl`, `pl`) and re-voice with your **same replicated custom Gemini 3.8 Flash TTS voice** (preserving speaker identity across languages).
  - Automatic CJK font selection & line wrapping for Mandarin, Japanese, and Korean cards, spotlight callouts, and QA sheets, plus ISO 639-2 tagged soft `mov_text` subtitles (`eng`, `zho`, `spa`, `jpn`, etc.) and localized `.vtt`/`.srt` sidecars.
- **Pronunciation Glossary & Acronym Dictionary**:
  - Save workspace-wide, per-template, or per-project pronunciation rules (e.g., `kubectl` → `"kube control"`, `gRPC` → `"gee R P C"`, `ADK` → `"A D K"`, `PostgreSQL` → `"post-gres Q L"`) inside **Voice Lab**, complete with one-click tech presets and a live **Speak Test** preview.
  - Rewrites apply **exclusively at Gemini TTS synthesis time** (whole-word, case-aware, non-cascading) while preserving exact technical spelling on slides, terminal output, and captions.
- **Auto-Chapters, Description & Branded Thumbnail Pack**:
  - Embeds clickable **MP4 chapter markers** (`ffmetadata`) per segment into every rendered video.
  - Generates a copy-ready timestamped **`<stem>.chapters.txt`** description summary (YouTube, Google Drive, Slack) and a crisp **1280×720 branded 16:9 `<stem>.thumb.png`** with your active template artwork, logo watermark, and duration pill.
- **Automatic TTS Runaway Guard, Parallel Synthesis & Broadcast Loudness**:
  - Parallel bounded Gemini TTS synthesis with CJK-aware duration-vs-word-count anomaly detection that automatically purges corrupted/runaway WAV clips and retries up to 3× so renders never stall.
  - Automatic broadcast loudness leveling and peak limiting during MP4 composition.
- **Mandatory Post-Render Visual QA Gate**:
  - Every rendered MP4 automatically undergoes `ffprobe` stream validation, audio-to-visual timeline mapping, highlight-coverage verification, fast-forward overlap checks, and numbered **QA Contact Sheet** PNG extraction (`read_file` visual verification + Studio lightbox viewer) before sign-off.

---

## Voice Demo Studio (Embedded 5-Tab Panel Walkthrough)

Voice Demo Studio opens directly inside your desktop app right beside your chat — via Google Antigravity's native Sidecar (`[Voice Demo Studio](sidecar://custom-voice-demo-lab/studio/)`) or Claude Desktop App's MCP App view (`ui://voice-demo-lab/studio.html`) — organized across 5 top-level tabs: **Projects**, **Voice Lab**, **Templates**, **Auth**, and **Settings**.

### 1. Reality-Grounded Script Editor & Voice Preview
Before drafting narration, `demo-researcher` verifies slide claims, product capabilities, recent launch blogs, release notes, and documentation — attaching verified citations right above and beside your script segments. Edit any line inline, adjust pacing (`0.70×`–`1.40×` with pitch preserved), reload updated slide decks in one click, preview individual segments in your voice, and approve when ready.

![Voice Demo Studio — Grounded Research and Script Tab](docs/screenshots/studio-script-tab.png)

### 2. 100% In-Browser Onboarding, Dual Capture Modes & Frame Editor
Website and hybrid demos run exclusively inside your host's built-in browser with a complete preflight identity and session workflow before any step frames are recorded:
- **First-Time Sign-In Detection**: A 3-layer preflight probe checks blocked IdP auth origins (`accounts.google.com`, `login.microsoftonline.com`, Okta, Auth0, GitHub), login/SSO URL redirects, and DOM password/SSO forms, pausing cleanly on the login page inside the Browser pane whenever sign-in is required.
- **Active-Account Confirm/Switch Gate & Preflight Snapshot**: Extracts the visible account and project/org label, saves a 16:9 preflight snapshot right inside Studio, and prompts you to confirm or switch via `AccountChooser` / origin storage reset before recording frames.
- **Interactive Frame Editor**: Inspect `before`, `during`, `ff`, and `result` frames, edit highlight spotlight coordinates, captions, and timing weights, or delete frames directly in Studio.

![Voice Demo Studio — In-AGY Browser Onboarding and Step Frames](docs/screenshots/studio-browser-tab.png)

### 3. 1080p & 4K Rendering, Captions, Chapters, Thumbnail & QA Viewer
Choose **`1080p · Full HD (1920×1080)`** or **`4K · Ultra HD (3840×2160)`**, pick your **Narration & Captions Language** (original or dubbed), and select a **Brand Template** right on the **Render** tab:
- 4K renders natively re-rasterize vector `.pptx` and `.pdf` slides at `3840×2160`, supersample title/recap cards, preserve HiDPI browser captures, and proportionally scale spotlight callouts and banners.
- Every render card includes `<track>` closed captions, `.VTT`/`.SRT` downloads, clickable video-seeking **Chapters**, one-click **Copy Chapters**, **16:9 Branded Thumbnail** download, native **Download MP4 (Save As)**, and a collapsible **Post-Render QA & Contact Sheets** lightbox viewer.

![Voice Demo Studio — Render Tab and 1080p Video Player](docs/screenshots/studio-render-tab.png)

### 4. Graphical Google Drive Export (`gdrive` Integration)
Export rendered MP4s straight to Google Drive through Antigravity's official **Google Drive (`gdrive`)** plugin:
- If `gdrive` is not yet installed, disabled, or signed out in Antigravity, **Push to Google Drive** stays greyed out with an adjacent **Install Google Drive** / **Sign in to Google Drive** button right next to it to initiate setup in one click.
- Once connected, clicking **Push to Google Drive** opens a graphical folder browser with `My Drive › …` breadcrumbs, nested subfolder drill-down, search filtering, and inline **+ New Folder** creation, then adds an **Open in Google Drive** link directly on the render card.

![Voice Demo Studio — Graphical Google Drive Folder Picker](docs/screenshots/studio-drive-folder-picker.png)

### 5. Self-Contained Pure-Python PPTX & Vector Slide Engine
Voice Demo Lab includes a built-in `.pptx` renderer ([`demolab/pptx_render.py`](demolab/pptx_render.py) powered by `python-pptx`, `lxml`, `resvg-py`, Pillow, and `pypdfium2`) that converts PowerPoint decks directly into crisp `1920×1080` (`1080p`) or `3840×2160` (`4K`) PNGs and PDFs without LibreOffice or Keynote:
- Parses DrawingML themes, slide masters/layouts, linear gradients, rounded & vector geometry, `a:tblGrid`-accurate tables, grouped shapes, charts, SmartArt text/diagram fallbacks, and embedded images.
- Powers both slide-deck rendering and offline `.pptx` / `.potx` / `.thmx` brand template extraction.
- Teams that explicitly prefer external conversion via LibreOffice or macOS Keynote can opt in with `DEMOLAB_PPTX_BACKEND=external`.

---

## Requirements

- macOS or Linux with [uv](https://docs.astral.sh/uv/) and `ffmpeg`:
  ```bash
  brew install uv ffmpeg
  ```
- **Either** of the following Gemini providers (or both side-by-side):
  - **Google Cloud Agent Platform**: Authenticate with **Application Default Credentials** (`gcloud auth application-default login` or Workload Identity), an OS-keychain-stored **Service Account JSON** key, or an **Agent Platform API key** (`aiplatform.googleapis.com` enabled with `roles/aiplatform.user`). Supports `gemini-3.8-flash-tts`, `gemini-3.8-flash-lite-tts`, custom voice replication (`voice_…` & stateless `voicekey_…`), and Voice Design/Remix (`global` Voices API routing handled automatically).
  - **Google AI Studio**: A Gemini API key from [aistudio.google.com/apikey](https://aistudio.google.com/apikey) (to use a stored custom voice, create the key in the same AI Studio project that owns the voice).
- Optional:
  - **Google Slides / Google Drive plugins** in Antigravity (`gslides` for native Google Slides deck & template import; `gdrive` for graphical Drive uploads).
  - PowerPoint (`.pptx`, `.potx`, `.thmx`) and `.pdf` files work 100% locally in pure Python with zero Google account, LibreOffice, or Microsoft Office required.

---

## Install

### Rapid Install in Google Antigravity (Recommended — Zero Manual Setup)

Voice Demo Lab ships with a prebuilt Studio UI bundle and pure-Python wheels (no Node.js, LibreOffice, Microsoft Office, or Playwright required). Paste this single prompt into any **Google Antigravity** chat and let Antigravity install prerequisites and the plugin for you:

```text
Install the Voice Demo Lab plugin from https://github.com/mlaslie/custom-voice-demo-lab.
Check that `uv` and `ffmpeg` are installed (install any missing tool via Homebrew on macOS or the system package manager on Linux), then run `agy plugin install https://github.com/mlaslie/custom-voice-demo-lab` and verify the install.
```

Once Antigravity finishes:
1. Start a **new Antigravity conversation** so the plugin's MCP server, Sidecar pane, skill, and rules load.
2. On first launch, `scripts/launch.sh` automatically provisions Python 3.12 and an isolated virtualenv (`~/.demolab/venv`) from `uv.lock`.
3. Open **Voice Demo Studio → Auth** to sign in with Google AI Studio or Google Cloud Agent Platform (credentials stay exclusively in your OS keychain).

### Manual CLI Install (Google Antigravity)

```bash
brew install uv ffmpeg   # if not already installed
agy plugin install https://github.com/mlaslie/custom-voice-demo-lab
```

Start a new Antigravity conversation after installing. To upgrade later:

```bash
agy plugin uninstall custom-voice-demo-lab
agy plugin install https://github.com/mlaslie/custom-voice-demo-lab
```

### Claude Desktop App

In **Claude Desktop** (**Code** or **Cowork** tab — Claude CLI is out of scope because Voice Demo Studio and live browser capture run inside embedded desktop panels):

```text
/plugin marketplace add mlaslie/custom-voice-demo-lab
/plugin install custom-voice-demo-lab@voice-demo-lab
```

---

## First-Time Setup

On first use, Antigravity surfaces the **Voice Demo Studio** pill in chat with a 5-tab layout (**Projects**, **Voice Lab**, **Templates**, **Auth**, and **Settings**):

1. **Connect your provider** on the **Auth** tab:
   - **Google Cloud Agent Platform**: Connect via **Application Default Credentials (ADC)** (with automatic local `gcloud` project discovery and `x-goog-user-project` quota header binding), upload/paste a **Service Account JSON** key, or add an **Agent Platform API Key** (Express Mode). You can also run headless via `GOOGLE_GENAI_USE_VERTEXAI=1` and `GOOGLE_CLOUD_PROJECT=<id>`.
   - **Google AI Studio**: Add one or more Gemini API keys saved directly to your OS keychain (`keyring`).
2. **Create, design, or pair a voice & configure pronunciation** on the **Voice Lab** tab:
   - **Replicate Voice (`gemini-3.8-flash-tts`)**: Record right inside Studio using the local OS microphone selector, the live circular HAL 9000 voice meter, a 20s+ calibration sample, and the spoken consent statement — choosing either persistent project storage (`voice_…`) or a 7-day zero-server-retention **stateless key** (`voicekey_…` encrypted in your OS keychain).
   - **Design / Remix Voice (`gemini-3.8-flash-tts`)**: Generate a brand-new custom voice from a natural-language persona prompt, or remix an existing prebuilt/custom `base_voice`.
   - **Pair Existing Voice**: Browse your project's custom voices and over 2,100 standard Gemini catalog voices across 39+ locales.
   - **Pronunciation Glossary & Acronym Dictionary**: Add custom technical terms, load tech presets, and test spoken pronunciation live in your active voice.
3. **Import or customize brand templates** on the **Templates** tab:
   - Drag-and-drop a Microsoft PowerPoint template (`.pptx`, `.potx`, `.thmx`) or paste a Google Slides URL/ID.
   - Preview Intro / Content / Closing cards live, set your default template, configure corner logo watermarks & lower-third speaker badges, or delete templates.
4. **Configure global defaults** on the **Settings** tab — set your output folder, resolution (`1080p` or `4K`), default template, target audience, closing Thank-You subtitle, and TTS model (`gemini-3.8-flash-tts`, `gemini-3.8-flash-lite-tts`, `gemini-3.1-flash-tts-preview`).

---

## Example Prompts

- *"Create a 2-minute narrated demo video from the architecture slides we just created in this session, branded with our Aurora Cloud PowerPoint template."*
- *"Import `https://docs.google.com/presentation/d/...` as a brand template and render both an English and a Mandarin Chinese 1080p walkthrough in my custom voice."*
- *"Create a live interactive walkthrough video (`live_video` mode) of `https://console.cloud.google.com` demonstrating Prompt Optimizer with spotlight callouts on each input and output."*
- *"Build a terminal walkthrough demo running `git log` and `pytest`, with live command typing and spotlight callouts on the passing test summary."*
- *"Add `kubectl` → `kube control` and `gRPC` → `gee R P C` to my pronunciation glossary, then render a 4K demo with clickable MP4 chapters and a branded thumbnail."*

---

## Privacy & Security

- **Locked-Down Ephemeral Loopback IPC**: The local FastAPI backend binds to an ephemeral `127.0.0.1` port (`~/.demolab/port`, `0600`) with no standalone web UI routes, requiring a `0600` per-session cryptographic token (`~/.demolab/ipc.token` via `X-Demolab-Token`) plus fail-closed `ANTIGRAVITY_SIDECAR_UI_TOKEN` verification on every Sidecar `GET` and `POST` request.
- **Keychain-Only Secrets**: AI Studio API keys, Agent Platform Express API keys, Service Account JSON keys, and stateless `voicekey_` voice tokens are stored exclusively in your OS keychain (`demolab` service); tools and UI responses expose only non-secret labels, project IDs, and key hints.
- **In-Browser Authentication**: Live website sessions stay inside your own built-in Browser pane (Antigravity Browser or Claude Desktop Browser) — credentials and cookies are never read or stored by Voice Demo Lab.

---

## Development

See [docs/development.md](docs/development.md) for the plugin directory layout, sidecar architecture, and running the automated `pytest` suite (72 tests covering slide/PPTX rendering, dual web capture modes, TTS runaway guard, multi-language dubbing, terminal walkthroughs, native PowerPoint/Google Slides brand templates, pronunciation glossary, and MP4 chapters/thumbnails). See [docs/BACKLOG.md](docs/BACKLOG.md) for the full release history across Waves 1–6.

Voice Demo Lab is an independent project. It is not made or endorsed by Google or Anthropic.
