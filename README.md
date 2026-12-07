# Voice Demo Lab

Automate research-grounded, **1080p (`1920×1080`) and 4K (`3840×2160`)** narrated demo and overview videos from **slides** or **live websites** — orchestrated end-to-end as a self-contained embedded plugin inside **Google Antigravity** and **Claude Desktop App**, voiced in **your custom `gemini-3.8-flash-tts` voice** (replicated or prompt-designed) or any standard Gemini catalog voice across **Google AI Studio** and **Google Cloud Agent Platform**.

> **Self-Contained Embedded Architecture (`v0.9.0`)**: Voice Demo Lab runs strictly inside your desktop AI environment — **Google Antigravity** (native Sidecar auxiliary pane + built-in `browser` subagent) and **Claude Desktop App** (SEP-1865 MCP App `ui://` view + built-in Chromium side-panel browser) — with zero standalone CLI commands, zero external Playwright windows, and zero external system browser tabs.

---

## Supported Demo Scenarios

1. **Slides Created in Session + Context + Instructions**
   Build a Google Slides deck (or PDF/PPTX) during your Antigravity or Claude Desktop session, then ask the agent to turn it into a narrated video. `.pptx` and `.pdf` decks render natively in pure Python with zero LibreOffice or Keynote dependency at either **`1080p` (`1920×1080`)** or **`4K` (`3840×2160`)**, combining your slides, speaker notes, session context, and verified technical research into a cohesive script.
2. **User-Provided Slides + Context + Directions**
   Point the agent at an existing Google Slides URL/ID, `.pdf`, or `.pptx` deck along with your audience, tone, target runtime, and focus areas — rendered natively in pure Python with zero external office suite required at **`1080p`** or **`4K`**.
3. **Live Website Walkthroughs in the Built-In Browser**
   Give the agent any live web app or cloud console URL (for example `https://console.cloud.google.com` or `http://localhost:3000`). Using Antigravity's built-in `browser` subagent or Claude Desktop's built-in side-panel browser, it runs an **interactive login onboarding check** first (pausing so you can sign in inside the Browser pane if needed), explores the live UI, captures crisp **1080p and HiDPI 4K-ready** `before` / `during` / `result` frames with spotlight callouts and smooth zooms, and renders the narrated video.
4. **Hybrid (Slides + Live Website)**
   Blend supersampled title cards, architecture slides, and live browser walkthrough steps into a single **1080p or 4K MP4**.

---

## Voice Demo Studio (Embedded Panel Walkthrough)

Voice Demo Studio opens directly inside your desktop app right beside your chat — via Google Antigravity's native Sidecar (`[Voice Demo Studio](sidecar://custom-voice-demo-lab/studio/)`) or Claude Desktop App's MCP App view (`ui://voice-demo-lab/studio.html`).

### 1. Reality-Grounded Script Editor & Voice Preview
Before drafting narration, `demo-researcher` verifies slide claims, product capabilities, recent launch blogs, release notes, and documentation — attaching verified citations right above and beside your script segments. Edit any line inline, adjust pacing (`0.70×`–`1.40×` with pitch preserved), preview individual segments in your voice, and approve when ready.

![Voice Demo Studio — Grounded Research and Script Tab](docs/screenshots/studio-script-tab.png)

### 2. 100% In-Antigravity Browser Onboarding & Frame Capture
Website and hybrid demos run exclusively inside Antigravity's built-in browser with a complete preflight identity and session workflow before any step frames are recorded:
- **First-Time Sign-In Detection**: A 3-layer preflight probe checks blocked IdP auth origins (`accounts.google.com`, `login.microsoftonline.com`, Okta, Auth0, GitHub), login/SSO URL redirects, and DOM password/SSO forms, pausing cleanly on the login page inside the Antigravity Browser pane whenever sign-in is required.
- **Active-Account Confirm/Switch Gate & Preflight Snapshot**: When an active session is detected, Antigravity extracts the visible account and project/org label, saves a clean 16:9 preflight snapshot right inside Studio, and prompts you (either via chat or Studio's **Confirm & Use Account** / **Expected account** gate) to verify or switch before recording frames.
- **Tiered Logout & AccountChooser Switching**: Choosing **Switch Account** automatically picks the right logout strategy—routing IdP/SSO consoles through Google `AccountChooser` (or Entra logout) inside the Browser pane, or wiping origin storage and cookies on `localhost`/first-party apps (with optional cleanup of stale step frames)—while Studio previews captured `before`, `during`, and `result` **1080p and HiDPI 4K-ready** frames, action choreography, spotlight highlights, and fast-forward wait banners.

![Voice Demo Studio — In-AGY Browser Onboarding and Step Frames](docs/screenshots/studio-browser-tab.png)

### 3. 1080p & 4K MP4 Rendering + Local Save-As Download
Choose **`1080p · Full HD (1920×1080)`** or **`4K · Ultra HD (3840×2160)`** globally in **Settings → Output**, per project, or right on the **Render** tab:
- 4K renders natively re-rasterize vector `.pptx` and `.pdf` slides at `3840×2160`, supersample title/recap cards (`5760×3240` downsampled to `3840×2160`), preserve HiDPI browser captures, proportionally scale spotlight callouts and fast-forward banners, and display resolution badges (`1080p · 1920×1080` / `4K · 3840×2160`) on render cards.
- Gemini TTS audio clips are cached by text and voice, so generating both a `1080p` and a `4K` MP4 from the same script takes seconds.
- Clicking **Download MP4** opens a native OS **Save As** file picker so you can choose the exact destination folder and filename on your machine.

![Voice Demo Studio — Render Tab and 1080p Video Player](docs/screenshots/studio-render-tab.png)

### 4. Graphical Google Drive Export (`gdrive` Integration)
Export rendered MP4s straight to Google Drive through Antigravity's official **Google Drive (`gdrive`)** plugin:
- If `gdrive` is not yet installed, disabled, or signed out in Antigravity, **Push to Google Drive** stays greyed out with an adjacent **Install Google Drive** / **Sign in to Google Drive** button right next to it to initiate setup in one click.
- Once connected, clicking **Push to Google Drive** opens a graphical folder browser with `My Drive › …` breadcrumbs, nested subfolder drill-down, search filtering, and inline **+ New Folder** creation, then adds an **Open in Google Drive** link directly on the render card.

![Voice Demo Studio — Graphical Google Drive Folder Picker](docs/screenshots/studio-drive-folder-picker.png)

### 5. Self-Contained Pure-Python PPTX & Vector Slide Engine
Voice Demo Lab includes a built-in `.pptx` renderer ([`demolab/pptx_render.py`](demolab/pptx_render.py) powered by `python-pptx`, `resvg-py`, Pillow, and `pypdfium2`) that converts PowerPoint decks directly into crisp `1920×1080` (`1080p`) or `3840×2160` (`4K`) PNGs and PDFs without LibreOffice or Keynote:
- Parses DrawingML themes, slide masters/layouts, linear gradients, rounded & vector geometry, `a:tblGrid`-accurate tables, grouped shapes, charts, SmartArt text/diagram fallbacks, and embedded images.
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
  - **Google Slides / Google Drive plugins** in Antigravity (`gslides` for native Google Slides export; `gdrive` for graphical Drive uploads).
  - PowerPoint (`.pptx`), `.pdf`, and exported Google Slides decks all render natively at `1920×1080` (`1080p`) or `3840×2160` (`4K`) in pure Python (`demolab/pptx_render.py` + `resvg-py` + `pypdfium2`) with no LibreOffice or Keynote required.

---

## Install

### Google Antigravity (Recommended)

```bash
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

## First-Time Voice Setup

On first use, Antigravity surfaces the **Voice Demo Studio** pill in chat with a 4-tab layout (**Projects**, **Voice Lab**, **Auth**, and **Settings**):

1. **Connect your provider** on the **Auth** tab:
   - **Google Cloud Agent Platform**: Connect via **Application Default Credentials (ADC)** (with automatic local `gcloud` project discovery and `x-goog-user-project` quota header binding), upload/paste a **Service Account JSON** key, or add an **Agent Platform API Key** (Express Mode). You can also run headless via `GOOGLE_GENAI_USE_VERTEXAI=1` and `GOOGLE_CLOUD_PROJECT=<id>`.
   - **Google AI Studio**: Add one or more Gemini API keys saved directly to your OS keychain (`keyring`).
2. **Create, design, or pair a voice** on the **Voice Lab** tab:
   - **Replicate Voice (`gemini-3.8-flash-tts`)**: Record right inside Studio using the local OS microphone selector, the live circular HAL 9000 voice meter, a 20s+ calibration sample, and the spoken consent statement — choosing either persistent project storage (`voice_…`) or a 7-day zero-server-retention **stateless key** (`voicekey_…` encrypted in your OS keychain).
   - **Design / Remix Voice (`gemini-3.8-flash-tts`)**: Generate a brand-new custom voice from a natural-language persona prompt, or remix an existing prebuilt/custom `base_voice`.
   - **Pair Existing Voice**: Browse your project's custom voices and over 2,100 standard Gemini catalog voices across 39+ locales.
   - **Default Voice & Delivery (collapsible section on Voice Lab)**: Set your default narrator voice, delivery style, pace, and usage guidance right under **Voice Lab**.
3. **Configure defaults** on the **Settings** tab — set your output folder, resolution (`1080p` or `4K`), target audience, closing Thank-You subtitle, and TTS model (`gemini-3.8-flash-tts`, `gemini-3.8-flash-lite-tts`, `gemini-3.1-flash-tts-preview`).

---

## Example Prompts

- *"Create a 2-minute narrated demo video from the architecture slides we just created in this session."*
- *"Turn `https://docs.google.com/presentation/d/...` into an executive overview video grounded in the latest product documentation."*
- *"Create a short walkthrough demo video for `https://console.cloud.google.com` showing how to inspect deployed enterprise AI applications using the Antigravity browser."*
- *"Combine our intro slides with a live walkthrough of `http://localhost:3000` in my custom narrator voice, paced 5% faster."*
- *"Render both a 1080p and a 4K executive overview video from ./overview.pptx comparing model performance, speed, and cost per task."*

---

## Privacy & Security

- **Locked-Down Ephemeral Loopback IPC**: The local FastAPI backend binds to an ephemeral `127.0.0.1` port (`~/.demolab/port`, `0600`) with no standalone web UI routes, requiring a `0600` per-session cryptographic token (`~/.demolab/ipc.token` via `X-Demolab-Token`) plus fail-closed `ANTIGRAVITY_SIDECAR_UI_TOKEN` verification on every Sidecar `GET` and `POST` request.
- **Keychain-Only Secrets**: AI Studio API keys, Agent Platform Express API keys, Service Account JSON keys, and stateless `voicekey_` voice tokens are stored exclusively in your OS keychain (`demolab` service); tools and UI responses expose only non-secret labels, project IDs, and key hints.
- **In-Browser Authentication**: Live website sessions stay inside your own built-in Browser pane (Antigravity Browser or Claude Desktop Browser) — credentials and cookies are never read or stored by Voice Demo Lab.

---

## Development

See [docs/development.md](docs/development.md) for the plugin directory layout, sidecar architecture, and running the automated `pytest` suite.

Voice Demo Lab is an independent project. It is not made or endorsed by Google or Anthropic.
