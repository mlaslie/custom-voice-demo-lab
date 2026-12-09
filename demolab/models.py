"""Project document: sources, grounded research, AGY browser onboarding & frames, and narration script.

One script drives everything. A segment is a title card (`card`), a slide (`slide`), or a live website
walkthrough step (`step`) executed and captured inside Google Antigravity's built-in browser.
"""
from __future__ import annotations

import time
import uuid
from typing import Literal

from pydantic import BaseModel, Field, model_validator

from .pronunciation import PronunciationEntry


def new_id(prefix: str = "") -> str:
    return prefix + uuid.uuid4().hex[:10]


Scenario = Literal["slides", "website", "terminal", "hybrid"]
WebCaptureMode = Literal["", "live_video", "screenshots"]
LiveEntryKind = Literal["type", "select", "click", "hover", "scroll"]
SourceKind = Literal["url", "repo", "pptx", "pdf", "gslides", "text", "session"]
Resolution = Literal["1080p", "4k"]
ProjectResolution = Literal["", "1080p", "4k"]
RESOLUTION_DIMS: dict[Resolution, tuple[int, int]] = {
    "1080p": (1920, 1080),
    "4k": (3840, 2160),
}


def normalize_web_capture_mode(value: str | None) -> WebCaptureMode:
    """Normalize live website capture mode strings to '', 'live_video', or 'screenshots'."""
    raw = (value or "").strip().lower().replace("-", "_").replace(" ", "_")
    if not raw:
        return ""
    if raw in ("live_video", "live", "interactive", "live_entry", "live_data_entry", "data_entry", "video", "typing"):
        return "live_video"
    if raw in ("screenshots", "screenshot", "annotated_screenshots", "stills", "static"):
        return "screenshots"
    raise ValueError(
        f"Unsupported web_capture_mode {value!r}; expected 'live_video' (live data entry / interactive) "
        "or 'screenshots' (annotated screenshots)."
    )


def normalize_resolution(value: str | None, default: Resolution = "1080p") -> Resolution:
    """Normalize resolution strings such as '1080p'/'4k' (or '3840x2160') to '1080p' | '4k'."""
    raw = (value or "").strip().lower()
    if not raw:
        return default
    if raw in ("1080p", "fhd", "1920x1080"):
        return "1080p"
    if raw in ("4k", "2160p", "uhd", "3840x2160"):
        return "4k"
    raise ValueError(f"Unsupported resolution {value!r}; expected '1080p' or '4k'.")


class Source(BaseModel):
    id: str = Field(default_factory=lambda: new_id("src_"))
    kind: SourceKind
    label: str = ""
    ref: str = ""              # url / path / presentation id
    text: str = ""             # extracted digest (slide text + speaker notes) used for script writing
    slide_count: int = 0       # slides rendered into the project's slides/ folder
    slide_offset: int = 0      # index of this source's first slide in the project's slide list
    files: list[str] = []      # session: attached files and folders that were read
    images: list[str] = []     # session: attached screenshots
    added_at: float = Field(default_factory=time.time)


class ResearchItem(BaseModel):
    """A verified technical source gathered during the research phase to ground the narration in reality."""
    id: str = Field(default_factory=lambda: new_id("res_"))
    title: str
    source_type: Literal["docs", "blog", "video", "slide", "webpage", "code", "context"] = "docs"
    url_or_path: str = ""
    summary: str = ""
    verified_claims: list[str] = []
    added_at: float = Field(default_factory=time.time)


WebAuthStatus = Literal[
    "unchecked",
    "authenticated",
    "confirm_account",
    "login_required",
    "switching_account",
    "not_needed",
]


class WebAuth(BaseModel):
    """Authentication & onboarding status inside the host's built-in browser."""
    status: WebAuthStatus = "unchecked"
    checked_url: str = ""
    account_hint: str = ""     # non-secret display label (e.g. "user@example.com · demo-prod"), never credentials
    detected_account: str = ""
    detected_org_or_project: str = ""
    target_account: str = ""
    auth_wall_kind: str = ""   # "" | "idp_blocked" | "login_url" | "dom_login_form" | "http_auth"
    login_url: str = ""
    preview_shot: str = ""     # filename under projects/<pid>/checks/, served at GET /api/projects/{pid}/checks/{preview_shot}
    user_confirmed: bool = False
    verified_at: float = 0
    notes: str = ""
    updated_at: float = 0


class HighlightBox(BaseModel):
    """Normalized (0..1) or pixel (0..1920, 0..1080) bounding box for spotlighting or zooming a UI region."""
    x: float
    y: float
    w: float
    h: float
    label: str = ""

    def normalized(self, width: int = 1920, height: int = 1080) -> tuple[float, float, float, float]:
        if max(abs(self.x), abs(self.y), abs(self.w), abs(self.h)) > 1.5:
            nx, ny, nw, nh = self.x / width, self.y / height, self.w / width, self.h / height
        else:
            nx, ny, nw, nh = self.x, self.y, self.w, self.h
        nx = max(0.0, min(0.98, nx))
        ny = max(0.0, min(0.98, ny))
        nw = max(0.02, min(1.0 - nx, nw))
        nh = max(0.02, min(1.0 - ny, nh))
        return nx, ny, nw, nh


class LiveEntry(BaseModel):
    """Live data-entry / interactive UI overlay rendered in `live_video` mode (cursor motion, click ripple, typing, selection)."""
    kind: LiveEntryKind = "click"
    text: str = ""                             # text progressively typed into a field (kind="type")
    option: str = ""                           # option label highlighted/selected (kind="select" | "click")
    target_box: HighlightBox | None = None     # target input/dropdown/button; falls back to StepFrame.highlight
    cursor_from: list[float] | None = None     # optional normalized [x, y] cursor origin (0..1)


class StepFrame(BaseModel):
    """A 1080p/4K frame (or live video clip) captured from the host's built-in browser for a live website step."""
    id: str = Field(default_factory=lambda: new_id("frm_"))
    file: str                                                  # poster/still PNG filename under projects/<pid>/frames/
    clip: str = ""                                             # optional .mp4/.webm clip filename under projects/<pid>/frames/
    phase: Literal["before", "during", "ff", "result"] = "during"
    caption: str = ""
    weight: float = 1.0                                        # relative timing share within phase (e.g. 0.3 vs 0.7)
    highlight: HighlightBox | None = None
    zoom_to: HighlightBox | None = None
    live_entry: LiveEntry | None = None                        # live typing / option selection / click animation metadata
    ff_what: str = ""                                          # optional fast-forward banner label
    ff_elapsed: float = 0                                      # simulated/actual wait seconds shown on banner


ActionOp = Literal[
    "goto", "click", "fill", "press", "hover", "scroll",
    "wait", "wait_for", "highlight", "unhighlight", "verify",
]


class Action(BaseModel):
    """An interaction step executed in Antigravity's built-in browser."""
    op: ActionOp
    selector: str = ""         # UI element description or selector (e.g. 'role=button[name="Create"]' or 'APIs & Services')
    target: str = ""           # alias synced with selector for natural AGY browser prompts
    value: str = ""            # url (goto), text (fill), key (press), text to wait for (wait_for/verify)
    seconds: float = 0         # wait: duration; wait_for: timeout (default 30)
    ff: bool = False           # fast-forward this wait in the final video, with a banner
    what: str = ""             # banner text for a fast-forwarded wait
    label: str = ""            # human description shown in the Studio

    @model_validator(mode="after")
    def _sync_target_selector(self) -> "Action":
        if self.target and not self.selector:
            self.selector = self.target
        elif self.selector and not self.target:
            self.target = self.selector
        return self


class TerminalHighlight(BaseModel):
    """Spotlight callout targeting specific 1-based output line numbers or a matching pattern in a terminal segment."""
    lines: list[int] = []           # 1-based output line numbers (e.g. [3, 4])
    pattern: str = ""               # optional substring or regex pattern matching output lines
    label: str = ""                 # callout pill label shown beside the highlighted lines


class TerminalBlock(BaseModel):
    """Live CLI / code walkthrough block rendered with live typing, syntax highlighting, and output callouts."""
    command: str = ""               # CLI command typed live (e.g. "gcloud run services list --region us-central1")
    output: str = ""                # captured stdout/stderr or code block content
    prompt: str = "$"               # shell prompt prefix shown before command
    cwd: str = ""                   # optional working directory shown in title bar (and used by live runner)
    window_title: str = ""          # optional custom terminal window title
    lang: str = "bash"              # "bash" | "json" | "yaml" | "python" | "diff" | "plain"
    exit_code: int = 0              # exit status badge in terminal chrome (0 = green check, non-zero = red)
    type_command: bool = True       # animate live character-by-character typing during narration
    highlights: list[TerminalHighlight] = []


class SegmentTranslation(BaseModel):
    """Localized text overrides for a single segment when dubbing a project into another language."""
    segment_id: str
    title: str = ""
    kicker: str = ""
    sub: str = ""
    bullets: list[str] = []
    narration: str = ""
    after_narration: str = ""
    ff_what: dict[str, str] = {}            # frame_id -> localized fast-forward banner label
    highlight_labels: dict[str, str] = {}   # frame_id (or "term:<idx>") -> localized highlight callout label


class LocalizedScript(BaseModel):
    """A complete localized dubbing track for a target language."""
    language: str                           # BCP-47 code e.g. "es", "fr", "ja", "de"
    language_name: str = ""                 # display name e.g. "Spanish", "Japanese"
    segments: dict[str, SegmentTranslation] = {}
    thank_you_title: str = ""
    thank_you_sub: str = ""
    updated_at: float = Field(default_factory=time.time)


class Segment(BaseModel):
    id: str = Field(default_factory=lambda: new_id("seg_"))
    type: Literal["card", "slide", "step", "terminal"]
    title: str = ""
    kicker: str = ""
    sub: str = ""
    bullets: list[str] = []
    slide: int | None = None   # slide segments: index into the project's slides
    narration: str = ""        # spoken first (steps: before/during frames play; terminal: command typing + output)
    actions: list[Action] = []
    actions_at: Literal["during", "after"] = "during"
    after_narration: str = ""  # steps/terminal: spoken while highlighting results/output
    frames: list[StepFrame] = []   # captured in-AGY browser frames for step segments
    terminal: TerminalBlock | None = None  # terminal segments: command, output, syntax lang, output line highlights
    citations: list[str] = []      # titles/URLs/IDs of ResearchItems or slides backing this segment
    notes: str = ""                # reviewer notes, not spoken
    approved: bool = False


class Check(BaseModel):
    segment_id: str
    index: int
    ok: bool
    error: str = ""
    shot: str = ""             # frame/screenshot file name under frames/ or checks/


class Render(BaseModel):
    file: str
    created_at: float
    seconds: float
    segments: int
    resolution: Resolution = "1080p"
    width: int = 1920
    height: int = 1080
    language: str = "en"
    language_name: str = "English"
    brand_id: str = ""
    brand_name: str = ""
    drive_file_id: str = ""
    drive_url: str = ""
    drive_folder: str = ""
    drive_uploaded_at: float = 0
    qa_status: Literal["pending", "passed", "failed"] = "pending"
    qa_summary: str = ""
    qa_issues: list[str] = []
    qa_contact_sheets: list[str] = []
    qa_timeline_file: str = ""
    qa_reviewed_at: float = 0
    subtitles_vtt: str = ""
    subtitles_srt: str = ""
    chapters_file: str = ""
    thumbnail_file: str = ""
    chapters: list[dict] = []


class Project(BaseModel):
    id: str = Field(default_factory=lambda: new_id("prj_"))
    name: str
    scenario: Scenario = "slides"
    language: str = "en"       # source script BCP-47 language code (default "en")
    web_capture_mode: WebCaptureMode = ""  # "" (unset) | "live_video" (live data entry) | "screenshots" (annotated)
    base_url: str = ""
    goal: str = ""             # what the demo should show, in the author's words
    brief: str = ""            # session + user context the script is built around
    audience: str = ""         # who will watch; empty = the default audience in settings
    instructions: str = ""     # tone, length, things to stress or skip
    resolution: ProjectResolution = ""  # "" = use Settings.default_resolution
    brand_id: str = ""         # "" = use Settings.default_brand_id; "none" = disable brand override; "brd_..." = specific brand
    profile_id: str = ""       # voice profile for this project; empty = the active profile
    voice_id: str = ""         # overrides the profile's voice when set
    voice_style: str = ""      # overrides the profile's style when set
    speed: float = 0           # overrides the profile's narration speed when set (0 = the profile's)
    sources: list[Source] = []
    research_summary: str = ""
    research: list[ResearchItem] = []
    web_auth: WebAuth = Field(default_factory=WebAuth)
    segments: list[Segment] = []
    slides: list[str] = []     # file names under slides/
    localizations: dict[str, LocalizedScript] = {}  # target language code -> localized script for dubbing
    pronunciations: list[PronunciationEntry] = []   # optional project-specific pronunciation overrides
    script_approved: bool = False
    has_login: bool = False    # True when web_auth.status in ("authenticated", "not_needed")
    archived: bool = False
    archived_at: float = 0
    checks: list[Check] = []
    renders: list[Render] = []
    created_at: float = Field(default_factory=time.time)
    updated_at: float = Field(default_factory=time.time)

    def segment(self, sid: str) -> Segment:
        for s in self.segments:
            if s.id == sid:
                return s
        raise KeyError(sid)
