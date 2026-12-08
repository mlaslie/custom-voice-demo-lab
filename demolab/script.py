"""Script authoring guide (`GUIDE`) and validator (`validate`).

The narration script is authored by Google Antigravity or Claude Desktop App after researching the topic against
authoritative technical docs, recent blogs/announcements, videos, slide decks, and live website state.
"""
from __future__ import annotations

import re

from pydantic import ValidationError

from .models import Project, Segment

WORDS_PER_SECOND = 2.2     # measured on the approved narrator style, pauses included

GUIDE = """\
# Writing a Grounded Voice Demo Lab Script (Google Antigravity & Claude Desktop)

You write the narration and visual choreography for an automated 1080p/4K demo/overview video voiced by Gemini TTS.

## 1. Ground Every Claim in Reality First (`save_research`)
Before calling `write_script`, verify technical capabilities, product names, architecture details, CLI/API
syntax, release dates, and metrics against authoritative sources:
- Official technical documentation & API references
- Recent launch announcements, Google Cloud / engineering blogs, and release notes
- Walkthrough videos, session context, slide text & speaker notes, and live UI state
Save your verified findings with `save_research(project_id, summary, items)` and attach short source labels
in each segment's `"citations": ["Official Docs: ...", "Slide 3"]` list. Never invent features, benchmarks,
UI buttons, or URLs that were not verified.

## 2. Supported Scenarios
- `slides` (Scenario 1 & 2): In-AGY created slides or user-provided slides (Google Slides URL/ID, `.pptx`, `.pdf`)
  paired with AGY session context and user directions.
- `website` (Scenario 3): Live website walkthrough (e.g. `https://console.cloud.google.com`, SaaS console, or
  `localhost` app) orchestrated 100% inside Antigravity's built-in `browser` subagent. Supports **two live capture modes** (`web_capture_mode` — always ask the user to choose when unset):
  - **`live_video` (Live Data Entry / Interactive)**: Shows live typing (`live_entry.kind="type"`), option selection (`live_entry.kind="select"`), cursor glide + click ripple (`live_entry.kind="click"`), rapid multi-frame `during` bursts, and/or real `.mp4`/`.webm` clips (`clip_path`) — with spotlight `highlight` callouts composited cleanly on every narrated input, option, or output.
  - **`screenshots` (Annotated Screenshots)**: Crisp key-state 16:9 screenshots (`before`, optional silent `ff`, `result`) with Google-styled spotlight `highlight` boxes and smooth transitions/zooms.
  Run the 3-layer preflight & active-identity probe (`record_web_auth`) and confirm/switch gate before writing the script or capturing frames:
  - `confirm_account`: active session detected (or `target_account` mismatched) — ask the user to confirm
    (`confirm_web_auth`) or switch accounts (`prepare_web_auth_switch`) before capturing frames.
  - `login_required`: auth wall detected (`idp_blocked`, `login_url`, `dom_login_form`, `http_auth`) — pause on
    the login page for user sign-in inside the Browser pane.
  - `switching_account`: running tiered logout/switch (`idp_account_chooser` vs `origin_storage_wipe`) before
    re-verifying the new session.
  - `authenticated` / `not_needed`: session verified and ready for live `step` frame capture & rendering.
- `terminal` (Scenario 4): Live CLI / developer code walkthrough (`gcloud`, `agents-cli`, `pytest`, `curl`, JSON/YAML/Python) rendered in a dark 1080p/4K terminal window with real character-by-character command typing, syntax-highlighted output, and spotlight callout boxes on key output lines.
- `hybrid`: Combines title cards, slide segments, live website `step` segments, and `terminal` segments in one cohesive video.

## 3. Segment Format (`write_script`)
Pass `write_script` a JSON list of segments in playing order. Each segment is one of:

- `card` — Full-screen Google Cloud styled title/section/recap card (rendered crisp at 1080p):
  ```json
  {
    "type": "card",
    "kicker": "SMALL CAPS LABEL",
    "title": "Main Title",
    "sub": "Optional subtitle",
    "bullets": ["Optional key point 1", "Optional key point 2"],
    "narration": "Spoken while this card is on screen.",
    "citations": ["Launch Blog"]
  }
  ```

- `slide` — Displays slide `N` (0-based project-wide index from `start_demo` / `get_project`) while narrating:
  ```json
  {
    "type": "slide",
    "slide": 0,
    "title": "Architecture Overview",
    "narration": "Explain what the slide and speaker notes mean — never read bullet text verbatim.",
    "citations": ["Slide 1"]
  }
  ```

- `step` — Live website walkthrough step executed & captured in Antigravity's built-in `browser` subagent:
  ```json
  {
    "type": "step",
    "title": "Enable Cloud Healthcare API",
    "narration": "Spoken while showing the `before` / `during` frames: what we are doing and why.",
    "actions": [
      {"op": "goto", "value": "https://console.cloud.google.com/apis/library/healthcare.googleapis.com"},
      {"op": "click", "target": "Enable button"},
      {"op": "wait_for", "value": "API enabled", "seconds": 45, "ff": true, "what": "Enabling Healthcare API"}
    ],
    "after_narration": "Spoken while showing the `result` frame(s): how the screen confirms success.",
    "citations": ["Cloud Healthcare API Docs"],
    "notes": "Reviewer note (not spoken)"
  }
  ```

- `terminal` — Live CLI / code walkthrough rendered with character-by-character typing, syntax highlighting, and output spotlight callouts:
  ```json
  {
    "type": "terminal",
    "title": "Deploy Cloud Run Service",
    "narration": "We run gcloud run deploy to build and ship our containerized API.",
    "terminal": {
      "command": "gcloud run deploy billing-api --region us-central1 --source .",
      "output": "Building using Buildpacks...\nService [billing-api] revision [billing-api-00001] has been deployed.\nService URL: https://billing-api-xyz.a.run.app",
      "lang": "bash",
      "cwd": "~/billing-api",
      "exit_code": 0,
      "type_command": true,
      "highlights": [
        {"pattern": "Service URL:", "label": "Live HTTPS Endpoint"}
      ]
    },
    "after_narration": "Notice the highlighted Service URL confirming our live HTTPS endpoint is ready.",
    "citations": ["Cloud Run Deploy Docs"]
  }
  ```

### Actions for In-AGY Browser Steps
Each action guides Antigravity's `browser` subagent (and shows in Voice Demo Studio for review):
- `{"op": "goto", "value": "/path or full URL"}`
- `{"op": "click", "target": "Button or nav item label"}` (alias `"selector"` also accepted)
- `{"op": "fill", "target": "Input field", "value": "text typed visibly"}`
- `{"op": "press", "value": "Enter"}` | `{"op": "hover", "target": "..."}` | `{"op": "scroll", "target": "..."}`
- `{"op": "wait", "seconds": 2}`
- `{"op": "wait_for", "value": "text/state to wait for", "seconds": 60, "ff": true, "what": "Deploying service"}`
- `{"op": "highlight", "target": "Result panel"}` | `{"op": "verify", "value": "Expected text on page"}`

When executing a `step` in the host's built-in browser (only after `web_auth.status` is `authenticated` or
`not_needed`), capture clean 16:9 screenshots (`before`, `during`, `ff`, `result`) and attach them via
`record_step_frames(project_id, segment_id, frames=[...])` (passing either file `path` or `image_b64` / `data_url`)
with optional `weight` (relative timing share when multiple frames share a phase), `highlight`
(`{"x": 0.12, "y": 0.25, "w": 0.45, "h": 0.18, "label": "Active endpoint"}`), `zoom_to`, or `phase="ff"` +
`ff_what` / `ff_elapsed` for a silent fast-forward bridge played AFTER setup narration and BEFORE result reveal.

### Visual-Audio Synchronization, Mandatory Highlights & Fast-Forward Rules
- **Highlight Every Narrated Option, Input & Output (Both Modes)**: Whenever the narrator talks about a specific UI control, dropdown option, form field, or rendered output, attach a tight, accurately positioned `highlight` box (`{"x": ..., "y": ..., "w": ..., "h": ..., "label": "<Exact UI label>"}`) on that frame so the viewer's eye locks straight onto it. Post-render QA verifies highlight coverage and checks that visual labels align with spoken narration!
- **Live Data Entry (`web_capture_mode="live_video"`)**: For typing, selecting options, or clicking controls in `live_video` mode, include either (a) `live_entry` (`{"kind": "type"|"select"|"click", "text": "...", "option": "...", "target_box": {...}}`), (b) a real `.mp4`/`.webm` `clip_path`, or (c) a rapid multi-frame `during` burst captured mid-interaction in the built-in browser — always paired with a clear `highlight` callout.
- **1 Beat = 1 Step (or Proportional `weight`)**: Prefer 1 clean action screen + 1 result screen per `step` segment so
  what the narrator describes is 100% visible on screen the entire time. If a `step` shows 2–3 screens during `narration`,
  set `"weight"` on each frame proportional to the word count describing that screen (e.g. `0.2` for a quick menu open
  vs `0.8` for walking through form fields) — never let equal slicing drift ahead of or behind the narrator!
- **Fast-Forwards Are Silent Bridges (`phase="ff"`)**: Attach an in-progress/loading screenshot (never the finished
  result screenshot!) with `"phase": "ff"`, `"ff_what": "..."`, and `"ff_elapsed": 25`. The composer plays it as a crisp
  silent fast-forward bridge *between* `narration` (submitting the action) and `after_narration` (revealing the result),
  never dimming the screen on top of spoken narration.
- **Source-Agnostic Enterprise Phrasing**: When explaining platform-wide capabilities (such as honoring source permissions
  and roles across connected enterprise systems), refer generically to *all connected sources* (e.g. Google Workspace,
  Microsoft 365, and enterprise connectors) rather than implying a guarantee only applies to one vendor's drive.

## 4. House Style (Project `instructions` Override Defaults)
- Open with an intro `card`: introduce what will be shown and why it matters.
- Use a section `card` before major transitions (e.g. moving from slides into the live console demo).
- For slide decks: cover slides in logical order, synthesizing slide visuals + speaker notes + grounded research
  rather than reading slide bullets word-for-word.
- For live web `step`s: state clearly what the step will accomplish (`narration`), show the interaction, then
  point out the concrete outcome on screen (`after_narration`).
- End with a narrated recap `card` whose `bullets` summarize 3–4 key takeaways, followed by a closing
  `"Thank you"` `card` (e.g. `{"type": "card", "kicker": "<Project Title>", "title": "Thank you",
  "sub": "Thanks for watching.", "narration": "Thank you for watching."}`). If omitted, the renderer
  automatically appends a clean Google-styled Thank You closing slide at the end of every video.

## 5. Writing for the Ear (Gemini TTS)
- Short, conversational sentences. **Zero markdown, bullet symbols, backticks, emoji, or raw URLs** in
  `narration` or `after_narration`.
- Write numbers, versions, and symbols the way a human speaker says them ("version two point five",
  "ninety-nine point nine percent", "Google Cloud Console").
- Expand acronyms on first mention ("Fast Healthcare Interoperability Resources, or F H I R").
- Pace: ~130 words per minute (~2.2 words/sec). A crisp 3-minute overview is ~390 words; 5 minutes is ~650 words.
- Keep each segment focused on one clear idea; split long explanations across segments.
"""

_URL = re.compile(r"https?://|www\.", re.I)
_MD = re.compile(r"(\*\*|__|^#+\s|^\s*[-*]\s|`|\[[^\]]+\]\()", re.M)


def seconds(segments: list[Segment], speed: float = 1.0) -> float:
    words = sum(len(f"{s.narration} {s.after_narration}".split()) for s in segments)
    return words / WORDS_PER_SECOND / speed


def validate(raw: list[dict], p: Project) -> tuple[list[Segment], list[str], list[str]]:
    """Parse and check a script. Returns (segments, errors, warnings); save only when errors is empty."""
    segs, errors, warnings = [], [], []
    if not raw:
        errors.append("The script is empty.")
    for i, item in enumerate(raw):
        where = f"segment {i + 1}"
        try:
            s = Segment.model_validate({k: v for k, v in item.items() if k != "approved"})
        except ValidationError as e:
            errors.append(f"{where}: " + "; ".join(f"{'.'.join(map(str, x['loc']))}: {x['msg']}" for x in e.errors()))
            continue
        where += f" ({s.type}{': ' + s.title if s.title else ''})"
        if s.type == "slide":
            if s.slide is None or not 0 <= s.slide < len(p.slides):
                errors.append(
                    f"{where}: slide must be 0 to {len(p.slides) - 1}"
                    if p.slides
                    else f"{where}: the project has no slides; attach the deck with start_demo"
                )
        else:
            s.slide = None
        if s.type == "step":
            if not p.base_url:
                errors.append(f"{where}: web steps need the project's base_url (the app to record)")
            if not s.actions and not s.frames:
                warnings.append(f"{where}: no actions yet; add them, or the step only shows the current page")
            for a in s.actions:
                if a.op in ("click", "fill", "hover", "highlight") and not a.selector:
                    errors.append(f"{where}: a {a.op} action needs a selector or target")
        elif s.type == "terminal":
            s.actions = []
            if s.terminal is None or (not s.terminal.command.strip() and not s.terminal.output.strip()):
                errors.append(f"{where}: terminal segments need `terminal.command` and/or `terminal.output`")
        else:
            s.actions = []
        if not s.narration.strip() and s.type != "step":
            warnings.append(f"{where}: no narration, so it shows only for a moment")
        for field in ("narration", "after_narration"):
            text = getattr(s, field)
            if _URL.search(text):
                warnings.append(f"{where}: {field} contains a URL, which the voice would read out")
            if _MD.search(text):
                warnings.append(f"{where}: {field} contains markdown, which the voice would read out")
        segs.append(s)
    if segs and segs[0].type != "card":
        warnings.append("The house style opens with an intro card.")
    if segs and segs[-1].type != "card":
        warnings.append("The house style ends with a narrated recap card.")
    return segs, errors, warnings
