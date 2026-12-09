"""Local IPC HTTP API for Voice Demo Studio (Antigravity Sidecar & Claude Desktop MCP App only)."""
from __future__ import annotations

import base64
import hmac
import os
import pathlib
import shutil
import subprocess
import sys
import time
from typing import Literal

from fastapi import Body, FastAPI, File, Form, HTTPException, Request, UploadFile
from fastapi.responses import FileResponse, JSONResponse, Response
from pydantic import BaseModel

from . import (
    __version__,
    agy_browser,
    audio_input,
    brands,
    cards,
    compose,
    config,
    distribution,
    gdrive_store,
    gemini,
    jobs,
    localize,
    pipeline,
    pronunciation,
    qa,
    script,
    sources,
    store,
    terminal,
)
from .models import (
    Project,
    ProjectResolution,
    ResearchItem,
    Resolution,
    Scenario,
    Segment,
    WebAuth,
    WebAuthStatus,
    normalize_web_capture_mode,
)

ALLOWED_HOSTS = {"localhost", "127.0.0.1", "[::1]"}
_RECENT_DOWNLOADS: dict[tuple[str, int], pathlib.Path] = {}
_UI_STATE: dict[str, object] = {"route": "/", "updated_at": 0.0}

CORS_HEADERS = {
    "Access-Control-Allow-Origin": "*",
    "Access-Control-Allow-Methods": "GET, HEAD, POST, PUT, PATCH, DELETE, OPTIONS",
    "Access-Control-Allow-Headers": "Content-Type, X-Demolab-Token, X-Sidecar-Token, Range",
    "Access-Control-Expose-Headers": "X-Seconds, X-Words-Per-Minute, Content-Range, Accept-Ranges",
    "Access-Control-Allow-Private-Network": "true",
}

app = FastAPI(title="Voice Demo Lab", version=__version__)


@app.middleware("http")
async def local_only(request: Request, call_next):
    host = (request.headers.get("host") or "").rsplit(":", 1)[0]
    if host not in ALLOWED_HOSTS:
        return JSONResponse({"detail": "forbidden host"}, status_code=403)

    if request.method == "OPTIONS":
        return Response(status_code=204, headers=CORS_HEADERS)

    provided_ipc = (
        request.headers.get("x-demolab-token")
        or request.query_params.get("ipc_token")
        or ""
    )
    expected_ipc = config.ipc_token()
    valid_ipc = bool(provided_ipc) and hmac.compare_digest(provided_ipc, expected_ipc)

    if os.environ.get("DEMOLAB_REQUIRE_IPC_TOKEN") == "1" and not valid_ipc:
        return JSONResponse({"detail": "unauthorized"}, status_code=401)

    if not valid_ipc:
        origin = request.headers.get("origin")
        if (
            request.method not in ("GET", "HEAD", "OPTIONS")
            and origin
            and origin.split("://", 1)[-1].rsplit(":", 1)[0] not in ALLOWED_HOSTS
        ):
            return JSONResponse({"detail": "forbidden origin"}, status_code=403)

    response = await call_next(request)
    if valid_ipc:
        for k, v in CORS_HEADERS.items():
            response.headers.setdefault(k, v)
    return response


@app.exception_handler(KeyError)
async def not_found(_, e: KeyError):
    return JSONResponse({"detail": f"not found: {e}"}, status_code=404)


@app.exception_handler(FileNotFoundError)
async def file_missing(_, e: FileNotFoundError):
    return JSONResponse({"detail": str(e)}, status_code=400)


@app.exception_handler(ValueError)
async def bad_request(_, e: ValueError):
    return JSONResponse({"detail": str(e)}, status_code=400)


@app.exception_handler(config.SetupNeeded)
async def setup_needed(_, e: config.SetupNeeded):
    return JSONResponse({"detail": str(e), "setup_route": "/setup"}, status_code=428)


@app.exception_handler(StopIteration)
async def missing(_, e: StopIteration):
    return JSONResponse({"detail": "not found"}, status_code=404)


@app.exception_handler(gemini.GeminiError)
async def gemini_error(_, e: gemini.GeminiError):
    return JSONResponse({"detail": str(e)}, status_code=502)


# ---- settings & embedded UI route focus ---------------------------------------------------------

@app.get("/api/health")
def health():
    return {"ok": True, "app": "demolab", "version": app.version}


class UiStateIn(BaseModel):
    route: str = "/"


@app.get("/api/ui-state")
def get_ui_state():
    return dict(_UI_STATE)


@app.post("/api/ui-state")
def set_ui_state(b: UiStateIn):
    r = (b.route or "/").strip()
    if not r.startswith("/"):
        r = "/" + r
    _UI_STATE["route"] = r
    _UI_STATE["updated_at"] = time.time()
    return dict(_UI_STATE)


@app.get("/api/gcp/adc-status")
def gcp_adc_status():
    return config.inspect_adc()


@app.get("/api/settings")
def get_settings():
    return config.public_settings()


class SettingsIn(BaseModel):
    tts_model: str | None = None
    output_dir: str | None = None
    default_resolution: Resolution | None = None
    audience: str | None = None
    thank_you_subtitle: str | None = None
    default_brand_id: str | None = None


@app.put("/api/settings")
def put_settings(b: SettingsIn):
    config.update(**b.model_dump(exclude_none=True))
    return config.public_settings()


@app.post("/api/settings/choose-output-dir")
def choose_output_dir():
    cur = pathlib.Path(config.load().output_dir).expanduser()
    chosen = gdrive_store.choose_directory(cur)
    return {"canceled": chosen is None, "path": str(chosen) if chosen else ""}


# ---- Credentials (AI Studio & Google Cloud Agent Platform), voices and voice profiles -----------
# Secrets arrive only here from the local Studio UI and go straight to the OS keychain. Nothing returns them.

class KeyIn(BaseModel):
    name: str = ""
    provider: str = "aistudio"          # "aistudio" | "agent_platform"
    auth_mode: config.AuthMode = "api_key"
    key: str = ""
    project_id: str = ""
    location: str = "global"
    quota_project_id: str = ""
    service_account_json: str = ""


@app.post("/api/keys")
@app.post("/api/credentials")
def add_key(k: KeyIn):
    prov = config.normalize_provider(k.provider)
    loc = (k.location or "global").strip() or "global"
    qp = k.quota_project_id.strip()

    if prov == "aistudio":
        value = k.key.strip()
        if len(value) < 20 or any(c.isspace() for c in value):
            raise ValueError("That does not look like a Gemini API key.")
        probe = config.AuthTarget(provider="aistudio", auth_mode="api_key", api_key=value)
        sa_raw = ""
    else:
        mode: config.AuthMode = "express_key" if k.auth_mode == "api_key" else k.auth_mode
        if mode == "express_key":
            value = k.key.strip()
            if len(value) < 16 or any(c.isspace() for c in value):
                raise ValueError("That does not look like an Agent Platform API key.")
            probe = config.AuthTarget(
                provider="agent_platform",
                auth_mode="express_key",
                api_key=value,
                project_id=k.project_id.strip(),
                location=loc,
                quota_project_id=qp,
            )
            sa_raw = ""
        elif mode == "service_account":
            value = ""
            sa_raw = k.service_account_json.strip()
            info = config.parse_service_account_json(sa_raw)
            proj = k.project_id.strip() or str(info.get("project_id") or "").strip()
            if not proj:
                raise ValueError("Google Cloud project ID is required for Service Account authentication.")
            probe = config.AuthTarget(
                provider="agent_platform",
                auth_mode="service_account",
                project_id=proj,
                location=loc,
                quota_project_id=qp,
                service_account_json=sa_raw,
            )
        elif mode == "adc":
            value = ""
            sa_raw = ""
            proj = k.project_id.strip() or str(config.inspect_adc().get("default_project") or "").strip()
            if not proj:
                raise ValueError("Google Cloud project ID is required for Application Default Credentials.")
            probe = config.AuthTarget(
                provider="agent_platform",
                auth_mode="adc",
                project_id=proj,
                location=loc,
                quota_project_id=qp,
            )
        else:
            raise ValueError(f"Unsupported auth_mode {mode!r}.")

    voices = gemini.list_voices(probe)      # proves the credential works before it is saved
    saved = config.add_key(
        k.name,
        value,
        provider=prov,
        auth_mode=probe.auth_mode,
        project_id=probe.project_id,
        location=probe.location,
        quota_project_id=probe.quota_project_id,
        service_account_json=sa_raw,
    )
    return {
        "key": saved,
        "custom_voices": sum(v["kind"] == "custom" for v in voices),
        "standard_voices": sum(v["kind"] == "standard" for v in voices),
        "settings": config.public_settings(),
    }


@app.delete("/api/keys/{kid}")
def delete_key(kid: str):
    config.delete_key(kid)
    return config.public_settings()


@app.post("/api/keys/{kid}/verify")
def verify_key(kid: str):
    config.load().key(kid)
    auth = config.auth_for_key(kid)
    gemini.invalidate_voices_cache(auth)
    voices = gemini.list_voices(auth)
    return {
        "ok": True,
        "custom_voices": sum(v["kind"] == "custom" for v in voices),
        "standard_voices": sum(v["kind"] == "standard" for v in voices),
    }


@app.get("/api/keys/{kid}/voices")
def key_voices(kid: str, locale: str = "", q: str = "", limit: int = 400):
    """Custom voices in full, standard voices filtered by locale ("" = multilingual) and search."""
    config.load().key(kid)
    voices = gemini.list_voices(config.auth_for_key(kid))
    locales: dict[str, int] = {}
    for v in voices:
        if v["kind"] == "standard" and v["locale"]:
            locales[v["locale"]] = locales.get(v["locale"], 0) + 1
    ql = q.lower().strip()
    std = [
        v for v in voices
        if v["kind"] == "standard"
        and (v["locale"] == locale or locale == "*")
        and (not ql or ql in v["name"].lower() or ql in v["id"].lower())
    ]
    return {
        "custom": [v for v in voices if v["kind"] == "custom"],
        "standard": std[:limit],
        "standard_total": len(std),
        "multilingual": sum(v["kind"] == "standard" and not v["locale"] for v in voices),
        "locales": sorted(({"code": c, "count": n} for c, n in locales.items()), key=lambda x: x["code"]),
    }


class ProfileIn(BaseModel):
    name: str
    description: str = ""
    speed: float = 1.0
    key_id: str
    voice: str
    voice_name: str = ""
    kind: str = "custom"
    voice_type: str = ""
    style: str = config.DEFAULT_STYLE
    activate: bool = True


@app.post("/api/profiles")
def add_profile(b: ProfileIn):
    added: list[str] = []

    def add(s: config.Settings):
        s.key(b.key_id)
        payload = b.model_dump(exclude={"activate"})
        if not payload.get("voice_type"):
            payload["voice_type"] = "prebuilt" if b.kind == "standard" else "replicated"
        v = config.VoiceProfile(**payload)
        s.profiles.append(v)
        if b.activate or not s.active_profile:
            s.active_profile = v.id
        added.append(v.id)

    config.mutate(add)
    pipeline.verify_profile(added[0])
    return config.public_settings()


class ProfilePatch(BaseModel):
    name: str | None = None
    description: str | None = None
    speed: float | None = None
    key_id: str | None = None
    voice: str | None = None
    voice_name: str | None = None
    kind: str | None = None
    voice_type: str | None = None
    style: str | None = None


@app.patch("/api/profiles/{vid}")
def patch_profile(vid: str, b: ProfilePatch):
    retest: list[str] = []

    def patch(s: config.Settings):
        v = s.profile(vid)
        changes = b.model_dump(exclude_none=True)
        if "key_id" in changes:
            s.key(changes["key_id"])
        if "speed" in changes:
            changes["speed"] = config.clamp_speed(changes["speed"])
        if {"key_id", "voice"} & changes.keys():
            changes.update(verified_at=0, verify_error="", stateless=False)
            retest.append(vid)
        s.profiles[s.profiles.index(v)] = v.model_copy(update=changes)

    config.mutate(patch)
    for x in retest:
        pipeline.verify_profile(x)
    return config.public_settings()


@app.post("/api/profiles/{vid}/verify")
def verify_profile(vid: str):
    v = pipeline.verify_profile(vid)
    return {"ok": not v.verify_error, "error": v.verify_error, "settings": config.public_settings()}


def _decode_audio_b64(raw: str) -> bytes:
    cleaned = raw.strip()
    if "," in cleaned and cleaned.lower().startswith("data:"):
        cleaned = cleaned.split(",", 1)[1]
    try:
        return base64.b64decode(cleaned, validate=True)
    except Exception as e:
        raise ValueError(f"Invalid base64 audio payload: {e}") from e


class CustomVoiceCreateIn(BaseModel):
    key_id: str
    name: str
    description: str = ""
    style: str = config.DEFAULT_STYLE
    speed: float = 1.0
    activate: bool = True
    store: bool = True
    source_audio_b64: str
    consent_audio_b64: str


@app.post("/api/custom-voices")
def create_custom_voice(b: CustomVoiceCreateIn):
    s = config.load()
    s.key(b.key_id)
    auth = config.auth_for_key(b.key_id)
    src_bytes = _decode_audio_b64(b.source_audio_b64)
    consent_bytes = _decode_audio_b64(b.consent_audio_b64)
    created = gemini.create_custom_voice(
        auth,
        display_name=b.name,
        source_audio=src_bytes,
        consent_audio=consent_bytes,
        model=s.tts_model,
        store=b.store,
    )
    added: list[str] = []
    is_stateless = bool(created.get("stateless"))
    raw_voice_key = str(created.get("voice_key") or "")

    def add(cfg: config.Settings):
        cfg.key(b.key_id)
        prof_id = config._id("vp_")
        voice_ref = f"stateless:{prof_id}" if is_stateless else created["id"]
        v = config.VoiceProfile(
            id=prof_id,
            name=b.name.strip() or created["name"],
            description=b.description.strip(),
            speed=b.speed,
            key_id=b.key_id,
            voice=voice_ref,
            voice_name=created["name"],
            kind="custom",
            voice_type="stateless" if is_stateless else "replicated",
            stateless=is_stateless,
            expires_at=float(created.get("expires_at") or 0.0),
            style=b.style or config.DEFAULT_STYLE,
        )
        cfg.profiles.append(v)
        if b.activate or not cfg.active_profile:
            cfg.active_profile = v.id
        added.append(v.id)

    config.mutate(add)
    if is_stateless and raw_voice_key:
        config.set_secret(config.voice_secret(added[0]), raw_voice_key)
    pipeline.verify_profile(added[0])
    public_voice = {k: v for k, v in created.items() if k != "voice_key"}
    if is_stateless:
        public_voice["id"] = f"stateless:{added[0]}"
    return {"voice": public_voice, "settings": config.public_settings()}


class CustomVoiceDesignIn(BaseModel):
    key_id: str
    name: str
    prompt: str
    base_voice: str = ""
    description: str = ""
    style: str = config.DEFAULT_STYLE
    speed: float = 1.0
    activate: bool = True


@app.post("/api/custom-voices/design")
def design_custom_voice(b: CustomVoiceDesignIn):
    s = config.load()
    s.key(b.key_id)
    auth = config.auth_for_key(b.key_id)
    created = gemini.design_custom_voice(
        auth,
        display_name=b.name,
        prompt=b.prompt,
        base_voice=b.base_voice,
        model=s.tts_model,
    )
    added: list[str] = []

    def add(cfg: config.Settings):
        cfg.key(b.key_id)
        v = config.VoiceProfile(
            name=b.name.strip() or created["name"],
            description=b.description.strip(),
            speed=b.speed,
            key_id=b.key_id,
            voice=created["id"],
            voice_name=created["name"],
            kind="custom",
            voice_type="prompted",
            stateless=False,
            expires_at=float(created.get("expires_at") or 0.0),
            style=b.style or config.DEFAULT_STYLE,
        )
        cfg.profiles.append(v)
        if b.activate or not cfg.active_profile:
            cfg.active_profile = v.id
        added.append(v.id)

    config.mutate(add)
    pipeline.verify_profile(added[0])
    return {"voice": created, "settings": config.public_settings()}


@app.delete("/api/profiles/{vid}")
def delete_profile(vid: str, delete_remote: bool = False):
    removed: list[config.VoiceProfile] = []
    remaining_same_voice: list[bool] = []

    def drop(s: config.Settings):
        target = s.profile(vid)
        removed.append(target)
        s.profiles = [v for v in s.profiles if v.id != vid]
        if s.active_profile == vid:
            s.active_profile = s.profiles[0].id if s.profiles else ""
        remaining_same_voice.append(
            any(v.key_id == target.key_id and v.voice == target.voice for v in s.profiles)
        )

    config.mutate(drop)
    if removed and removed[0].stateless:
        config.delete_secret(config.voice_secret(removed[0].id))
    elif delete_remote and removed and removed[0].kind == "custom" and not any(remaining_same_voice):
        gemini.delete_custom_voice(config.auth_for_key(removed[0].key_id), removed[0].voice)
    return config.public_settings()


@app.post("/api/profiles/{vid}/activate")
def activate_profile(vid: str):
    config.mutate(lambda s: (s.profile(vid), setattr(s, "active_profile", vid)))
    return config.public_settings()


@app.get("/api/models")
def models():
    return [] if config.setup_needed() else gemini.list_models()


class PreviewIn(BaseModel):
    text: str
    project_id: str | None = None
    profile_id: str = ""
    key_id: str = ""
    voice: str = ""
    style: str | None = None
    speed: float | None = None
    brand_id: str = ""


@app.post("/api/voice/preview")
def voice_preview(v: PreviewIn):
    text = v.text.strip()[:2000]
    if not text:
        raise ValueError("Nothing to say.")
    wav = pipeline.preview(text, v.project_id, v.profile_id, v.key_id, v.voice, v.style, v.speed, brand_id=v.brand_id)
    secs = gemini.wav_seconds(wav)
    return FileResponse(
        wav,
        media_type="audio/wav",
        headers={
            "X-Seconds": f"{secs:.2f}",
            "X-Words-Per-Minute": f"{len(text.split()) / secs * 60:.0f}",
            "Access-Control-Expose-Headers": "X-Seconds, X-Words-Per-Minute",
        },
    )


class AudioCaptureIn(BaseModel):
    device_id: str = ""
    record: bool = True


@app.get("/api/audio/devices")
def audio_devices():
    return audio_input.list_input_devices()


@app.post("/api/audio/capture/start")
def start_audio_capture(b: AudioCaptureIn):
    return audio_input.start_capture(b.device_id, record=b.record)


@app.get("/api/audio/capture/status")
def audio_capture_status():
    return audio_input.get_telemetry()


@app.post("/api/audio/capture/stop")
def stop_audio_capture():
    return audio_input.stop_capture()


# ---- projects -----------------------------------------------------------------------------------

class ProjectIn(BaseModel):
    name: str
    scenario: Scenario | None = None
    language: str = "en"
    web_capture_mode: str = ""
    base_url: str = ""
    goal: str = ""
    brief: str = ""
    audience: str = ""
    instructions: str = ""
    resolution: ProjectResolution = ""
    brand_id: str = ""
    profile_id: str = ""
    target_account: str = ""


def _render_size(file_path: str) -> int:
    try:
        p = pathlib.Path(file_path)
        return p.stat().st_size if p.is_file() else 0
    except OSError:
        return 0


ProjectFilterStatus = Literal["all", "active", "archived"]
ProjectBulkAction = Literal["archive", "unarchive", "delete"]


@app.get("/api/projects")
def list_projects(status: ProjectFilterStatus = "all"):
    items = store.list_projects()
    if status == "active":
        items = [p for p in items if not p.archived]
    elif status == "archived":
        items = [p for p in items if p.archived]
    return [
        p.model_dump(
            include={
                "id",
                "name",
                "scenario",
                "language",
                "web_capture_mode",
                "base_url",
                "goal",
                "resolution",
                "profile_id",
                "archived",
                "archived_at",
                "updated_at",
                "script_approved",
            }
        )
        | {
            "segments": len(p.segments),
            "renders": len(p.renders),
            "localizations": sorted(p.localizations.keys()),
            "renders_detail": [
                {
                    "index": idx,
                    "file": r.file,
                    "created_at": r.created_at,
                    "seconds": r.seconds,
                    "segments": r.segments,
                    "resolution": r.resolution,
                    "width": r.width,
                    "height": r.height,
                    "language": r.language,
                    "language_name": r.language_name,
                    "drive_file_id": r.drive_file_id,
                    "drive_url": r.drive_url,
                    "drive_folder": r.drive_folder,
                    "drive_uploaded_at": r.drive_uploaded_at,
                    "qa_status": r.qa_status,
                    "qa_summary": r.qa_summary,
                    "qa_issues": r.qa_issues,
                    "qa_contact_sheets": r.qa_contact_sheets,
                    "subtitles_vtt": r.subtitles_vtt,
                    "subtitles_srt": r.subtitles_srt,
                    "size_bytes": _render_size(r.file),
                }
                for idx, r in enumerate(p.renders)
            ],
            "sources": len(p.sources),
            "research_count": len(p.research),
            "web_auth_status": p.web_auth.status,
            "web_auth_account": p.web_auth.detected_account or p.web_auth.account_hint,
        }
        for p in items
    ]


class BulkProjectsIn(BaseModel):
    project_ids: list[str]
    action: ProjectBulkAction


@app.post("/api/projects/bulk")
def bulk_projects(b: BulkProjectsIn):
    seen: set[str] = set()
    cleaned_ids: list[str] = []
    for raw_id in b.project_ids:
        pid = raw_id.strip()
        if not pid or pid in seen:
            continue
        store.pdir(pid)  # validates prj_ prefix and rejects path traversal
        seen.add(pid)
        cleaned_ids.append(pid)
    if not cleaned_ids:
        raise ValueError("Select at least one project.")

    affected: list[str] = []
    if b.action == "delete":
        for pid in cleaned_ids:
            try:
                store.get(pid)
            except KeyError:
                continue
            store.delete(pid)
            affected.append(pid)
        return {"action": "delete", "affected": affected, "count": len(affected)}

    target_archived = b.action == "archive"
    now = time.time()
    for pid in cleaned_ids:
        try:
            store.mutate(
                pid,
                lambda p, arch=target_archived, ts=now: (
                    setattr(p, "archived", arch),
                    setattr(p, "archived_at", ts if arch else 0),
                ),
            )
            affected.append(pid)
        except KeyError:
            continue
    return {"action": b.action, "affected": affected, "count": len(affected)}


@app.post("/api/projects")
def create_project(b: ProjectIn):
    data = b.model_dump(exclude_none=True)
    target_acct = str(data.pop("target_account", "") or "").strip()
    data["language"] = localize.normalize_language(data.get("language") or "en").code
    data["web_capture_mode"] = normalize_web_capture_mode(data.get("web_capture_mode"))
    if "scenario" not in data:
        data["scenario"] = "website" if b.base_url.strip() else "slides"
    if target_acct:
        data["web_auth"] = WebAuth(target_account=target_acct)
    return store.create(**data)


@app.get("/api/projects/{pid}")
def get_project(pid: str) -> Project:
    return store.get(pid)


class ProjectPatch(BaseModel):
    name: str | None = None
    scenario: Scenario | None = None
    language: str | None = None
    web_capture_mode: str | None = None
    base_url: str | None = None
    goal: str | None = None
    brief: str | None = None
    audience: str | None = None
    instructions: str | None = None
    research_summary: str | None = None
    resolution: ProjectResolution | None = None
    brand_id: str | None = None
    profile_id: str | None = None
    speed: float | None = None
    voice_id: str | None = None
    voice_style: str | None = None
    pronunciations: list[pronunciation.PronunciationEntry] | None = None
    archived: bool | None = None


@app.patch("/api/projects/{pid}")
def patch_project(pid: str, b: ProjectPatch):
    changes = b.model_dump(exclude_none=True)
    if "language" in changes:
        changes["language"] = localize.normalize_language(changes["language"]).code
    if "web_capture_mode" in changes:
        changes["web_capture_mode"] = normalize_web_capture_mode(changes["web_capture_mode"])
    if changes.get("speed"):              # 0 = use the voice profile's speed
        changes["speed"] = config.clamp_speed(changes["speed"])
    if "archived" in changes:
        changes["archived_at"] = time.time() if changes["archived"] else 0
    return store.mutate(pid, lambda p: [setattr(p, k, v) for k, v in changes.items()])


@app.delete("/api/projects/{pid}")
def delete_project(pid: str):
    store.get(pid)
    store.delete(pid)
    return {"deleted": pid}


# ---- decks (Google Slides, PDF, PowerPoint) -----------------------------------------------------

class DeckIn(BaseModel):
    ref: str                 # Google Slides URL / `gslides:<ID>`, `.pdf`, or `.pptx`
    label: str = ""
    gslides_json: str = ""   # optional `.gslides.json` AST sidecar with speaker notes


@app.post("/api/projects/{pid}/decks")
def add_deck(pid: str, b: DeckIn):
    p = store.get(pid)
    src = sources.add_deck(p, b.ref, b.label, gslides_json=b.gslides_json)
    p.sources.append(src)
    if p.base_url.strip() and p.scenario == "website":
        p.scenario = "hybrid"
    return store.save(p)


@app.post("/api/projects/{pid}/decks/reload")
def reload_decks(pid: str):
    p = store.get(pid)
    sources.reload_decks(p)
    return store.save(p)


@app.get("/api/projects/{pid}/slides/{n}")
def slide_image(pid: str, n: int):
    p = store.get(pid)
    if n < 0 or n >= len(p.slides):
        raise KeyError(f"slide {n}")
    f = store.pdir(pid) / "slides" / p.slides[n]
    if not f.is_file():
        raise KeyError(f"slide {n}")
    return FileResponse(f, media_type="image/png")


# ---- grounded research --------------------------------------------------------------------------

class ResearchIn(BaseModel):
    summary: str = ""
    items: list[dict] = []
    append: bool = False


@app.post("/api/projects/{pid}/research")
def save_research(pid: str, b: ResearchIn):
    parsed = [ResearchItem.model_validate(x) for x in b.items]

    def apply(p: Project):
        if b.summary.strip() or not b.append:
            p.research_summary = b.summary.strip()
        if b.append:
            p.research.extend(parsed)
        else:
            p.research = parsed

    return store.mutate(pid, apply)


# ---- script -------------------------------------------------------------------------------------

@app.put("/api/projects/{pid}/segments")
def put_segments(pid: str, segs: list[dict] = Body(...)):
    """Replace the script. Checked first: errors reject it. Preserves captured frames on matching steps."""
    p = store.get(pid)
    parsed, errors, warnings = script.validate(segs, p)
    if errors:
        raise HTTPException(400, {"errors": errors, "warnings": warnings})

    old_by_id = {s.id: s for s in p.segments if s.type == "step" and s.frames}
    old_steps_by_title = {s.title.strip().lower(): s for s in p.segments if s.type == "step" and s.frames and s.title.strip()}
    for raw_item, seg in zip(segs, parsed):
        if seg.type == "step" and "frames" not in raw_item and not seg.frames:
            match = old_by_id.get(seg.id) or old_steps_by_title.get(seg.title.strip().lower())
            if match:
                seg.frames = match.frames

    def apply(q: Project):
        q.segments, q.script_approved = parsed, False

    q = store.mutate(pid, apply)
    return {"project": q, "warnings": warnings, "seconds": script.seconds(parsed, pipeline.speed_for(q))}


@app.patch("/api/projects/{pid}/segments/{sid}")
def patch_segment(pid: str, sid: str, changes: dict = Body(...)):
    def apply(p: Project):
        try:
            i = [s.id for s in p.segments].index(sid)
        except ValueError as exc:
            raise KeyError(sid) from exc
        cur = p.segments[i].model_dump()
        cur.update({k: v for k, v in changes.items() if k != "id"})
        updated = Segment.model_validate(cur)
        if updated.type == "slide":
            if updated.slide is None or not 0 <= updated.slide < len(p.slides):
                raise ValueError(
                    f"Slide index must be 0 to {len(p.slides) - 1}"
                    if p.slides
                    else "This project has no slides yet."
                )
        else:
            updated.slide = None
        if "type" in changes and updated.type == "step" and not p.base_url.strip():
            raise ValueError("Web steps need the project's base_url (the app to record).")
        if updated.type != "step":
            updated.actions = []
        p.segments[i] = updated
        if set(changes) - {"approved"}:
            p.segments[i].approved = bool(changes.get("approved", False))
            p.script_approved = False
        elif not p.segments[i].approved:
            p.script_approved = False

    return store.mutate(pid, apply)


class ApproveIn(BaseModel):
    approved: bool = True


@app.post("/api/projects/{pid}/approve")
def approve(pid: str, b: ApproveIn):
    def apply(p: Project):
        if b.approved and not p.segments:
            raise ValueError("Nothing to approve yet.")
        p.script_approved = b.approved
        for s in p.segments:
            s.approved = b.approved

    return store.mutate(pid, apply)


# ---- In-AGY Browser login onboarding, captured frames & readiness -------------------------------

class WebAuthIn(BaseModel):
    status: WebAuthStatus
    checked_url: str = ""
    account_hint: str = ""
    detected_account: str = ""
    detected_org_or_project: str = ""
    target_account: str | None = None
    auth_wall_kind: str = ""
    login_url: str = ""
    screenshot_path: str = ""
    screenshot_b64: str = ""
    clear_step_frames: bool = False
    confirm_override: bool = False
    require_account_confirmation: bool = False
    notes: str = ""


class ConfirmWebAuthIn(BaseModel):
    target_account: str = ""


class SwitchWebAuthIn(BaseModel):
    target_account: str = ""
    clear_step_frames: bool = True
    notes: str = ""


@app.post("/api/projects/{pid}/web-auth")
def set_web_auth(pid: str, b: WebAuthIn):
    return agy_browser.record_web_auth(
        pid,
        status=b.status,
        checked_url=b.checked_url,
        account_hint=b.account_hint,
        detected_account=b.detected_account,
        detected_org_or_project=b.detected_org_or_project,
        target_account=b.target_account,
        auth_wall_kind=b.auth_wall_kind,
        login_url=b.login_url,
        screenshot_path=b.screenshot_path,
        screenshot_b64=b.screenshot_b64,
        clear_step_frames=b.clear_step_frames,
        confirm_override=b.confirm_override,
        require_account_confirmation=b.require_account_confirmation,
        notes=b.notes,
    )


@app.post("/api/projects/{pid}/web-auth/confirm")
def confirm_web_auth(pid: str, b: ConfirmWebAuthIn = Body(default=ConfirmWebAuthIn())):
    return agy_browser.confirm_web_auth(pid, target_account=b.target_account)


@app.post("/api/projects/{pid}/web-auth/switch")
def switch_web_auth(pid: str, b: SwitchWebAuthIn = Body(default=SwitchWebAuthIn())):
    project, switch_plan = agy_browser.switch_web_auth(
        pid,
        target_account=b.target_account,
        clear_step_frames=b.clear_step_frames,
        notes=b.notes,
    )
    return {"project": project, "switch_plan": switch_plan}


@app.get("/api/projects/{pid}/web-auth/plan")
def web_auth_plan(pid: str):
    p = store.get(pid)
    return {
        "switch_plan": agy_browser.build_auth_switch_plan(p.base_url, p.web_auth.target_account),
        "probe_heuristics": agy_browser.PROBE_HEURISTICS,
    }


@app.delete("/api/projects/{pid}/login")
def reset_web_auth(pid: str, clear_target: bool = False):
    return agy_browser.reset_web_auth(pid, clear_target=clear_target)


class StepFramesIn(BaseModel):
    frames: list[dict]
    append: bool = False


@app.post("/api/projects/{pid}/segments/{sid}/frames")
def add_step_frames(pid: str, sid: str, b: StepFramesIn):
    return agy_browser.record_step_frames(pid, sid, b.frames, append=b.append)


@app.patch("/api/projects/{pid}/segments/{sid}/frames/{fid}")
def patch_step_frame(pid: str, sid: str, fid: str, changes: dict = Body(...)):
    return agy_browser.update_step_frame(pid, sid, fid, changes)


@app.delete("/api/projects/{pid}/segments/{sid}/frames/{fid}")
def remove_step_frame(pid: str, sid: str, fid: str):
    return agy_browser.delete_step_frame(pid, sid, fid)


@app.get("/api/projects/{pid}/frames/{name}")
def step_frame_image(pid: str, name: str):
    safe = pathlib.Path(name).name
    f = store.pdir(pid) / "frames" / safe
    if not f.exists():
        raise KeyError(safe)
    ext = f.suffix.lower()
    media = (
        "video/mp4" if ext == ".mp4"
        else "video/webm" if ext == ".webm"
        else "image/png" if ext == ".png"
        else "image/jpeg"
    )
    return FileResponse(f, media_type=media)


@app.get("/api/projects/{pid}/checks/{name}")
def check_shot(pid: str, name: str):
    safe = pathlib.Path(name).name
    for folder in ("frames", "checks"):
        f = store.pdir(pid) / folder / safe
        if f.exists():
            media = "image/png" if f.suffix.lower() == ".png" else "image/jpeg"
            return FileResponse(f, media_type=media)
    raise KeyError(safe)


@app.get("/api/projects/{pid}/readiness")
def project_readiness(pid: str):
    return agy_browser.check_readiness(store.get(pid))


# ---- multi-language localization & terminal runner ----------------------------------------------

@app.get("/api/languages")
def list_supported_languages():
    return localize.list_languages()


class TranslateIn(BaseModel):
    language: str


@app.post("/api/projects/{pid}/localizations/translate")
def translate_project_endpoint(pid: str, b: TranslateIn):
    return localize.translate_project(pid, b.language)


class LocalizationPutIn(BaseModel):
    segments: list[dict] | dict[str, dict]
    thank_you_title: str = ""
    thank_you_sub: str = ""


@app.put("/api/projects/{pid}/localizations/{lang}")
def save_localization_endpoint(pid: str, lang: str, b: LocalizationPutIn):
    return localize.save_localization(
        pid,
        lang,
        b.segments,
        thank_you_title=b.thank_you_title,
        thank_you_sub=b.thank_you_sub,
    )


@app.delete("/api/projects/{pid}/localizations/{lang}")
def delete_localization_endpoint(pid: str, lang: str):
    return localize.delete_localization(pid, lang)


class TerminalRunIn(BaseModel):
    command: str = ""
    cwd: str = ""
    timeout: float = 30.0


@app.post("/api/projects/{pid}/segments/{sid}/terminal/run")
def run_terminal_segment_endpoint(pid: str, sid: str, b: TerminalRunIn = Body(default=TerminalRunIn())):
    return terminal.run_terminal_command(pid, sid, command=b.command, cwd=b.cwd, timeout=b.timeout)


# ---- render -------------------------------------------------------------------------------------

class RenderIn(BaseModel):
    force: bool = False
    resolution: ProjectResolution = ""
    language: str = ""
    auto_translate: bool = False


@app.post("/api/projects/{pid}/render")
def render(pid: str, b: RenderIn = Body(default=RenderIn())):
    store.get(pid)
    return jobs.start(
        pid,
        "render",
        pipeline.render,
        pid,
        b.force,
        False,
        b.resolution,
        b.language,
        b.auto_translate,
    ).public()


@app.get("/api/projects/{pid}/jobs")
def project_jobs(pid: str):
    return [j.public() for j in jobs.for_project(pid)]


@app.get("/api/jobs/{jid}")
def job(jid: str):
    return jobs.get(jid).public()


def _get_render(p: Project, i: int):
    if i < 0 or i >= len(p.renders):
        raise KeyError(f"render {i}")
    return p.renders[i]


@app.get("/api/projects/{pid}/renders/{i}/video")
def render_video(pid: str, i: int, download: bool = False):
    f = pathlib.Path(_get_render(store.get(pid), i).file)
    if not f.exists():
        raise KeyError(str(f))
    if download:
        return FileResponse(f, media_type="video/mp4", filename=f.name)
    return FileResponse(f, media_type="video/mp4")


@app.get("/api/projects/{pid}/renders/{i}/subtitles")
def render_subtitles(pid: str, i: int, fmt: Literal["vtt", "srt"] = "vtt", download: bool = False):
    r = _get_render(store.get(pid), i)
    raw_path = r.subtitles_srt if fmt == "srt" else r.subtitles_vtt
    if not raw_path:
        cand = pathlib.Path(r.file).with_suffix(f".{fmt}")
        raw_path = str(cand) if cand.is_file() else ""
    f = pathlib.Path(raw_path) if raw_path else pathlib.Path()
    if not raw_path or not f.is_file():
        raise KeyError(f"subtitles.{fmt}")
    media = "application/x-subrip; charset=utf-8" if fmt == "srt" else "text/vtt; charset=utf-8"
    if download:
        return FileResponse(f, media_type=media, filename=f.name)
    return FileResponse(f, media_type=media)


@app.get("/api/projects/{pid}/renders/{i}/qa/sheets/{sheet_idx}")
def render_qa_sheet(pid: str, i: int, sheet_idx: int):
    r = _get_render(store.get(pid), i)
    if sheet_idx < 0 or sheet_idx >= len(r.qa_contact_sheets):
        raise KeyError(f"qa_sheet {sheet_idx}")
    proj_dir = store.pdir(pid).resolve()
    sheet_path = pathlib.Path(r.qa_contact_sheets[sheet_idx]).resolve()
    if proj_dir not in sheet_path.parents or not sheet_path.is_file():
        raise KeyError(f"qa_sheet {sheet_idx}")
    return FileResponse(sheet_path, media_type="image/png")


class DownloadIn(BaseModel):
    dest_dir: str = ""
    dest_file: str = ""
    choose_location: bool = True


@app.post("/api/projects/{pid}/renders/{i}/download")
def download_render_local(pid: str, i: int, b: DownloadIn = Body(default=DownloadIn())):
    src = pathlib.Path(_get_render(store.get(pid), i).file)
    if not src.exists():
        raise KeyError(str(src))

    if b.dest_file.strip():
        dest = pathlib.Path(b.dest_file.strip()).expanduser()
        if dest.suffix.lower() != ".mp4":
            dest = dest.with_suffix(".mp4")
        dest.parent.mkdir(parents=True, exist_ok=True)
    elif b.dest_dir.strip():
        downloads_dir = pathlib.Path(b.dest_dir).expanduser()
        downloads_dir.mkdir(parents=True, exist_ok=True)
        dest = downloads_dir / src.name
        if dest.exists() and dest.resolve() != src.resolve() and dest.stat().st_size != src.stat().st_size:
            n = 2
            while (downloads_dir / f"{src.stem}-{n}{src.suffix}").exists():
                n += 1
            dest = downloads_dir / f"{src.stem}-{n}{src.suffix}"
    elif b.choose_location:
        chosen = gdrive_store.choose_save_path(src.name)
        if chosen is None:
            return {"canceled": True, "saved_to": "", "filename": ""}
        dest = chosen
        dest.parent.mkdir(parents=True, exist_ok=True)
    else:
        downloads_dir = pathlib.Path.home() / "Downloads"
        downloads_dir.mkdir(parents=True, exist_ok=True)
        dest = downloads_dir / src.name

    if dest.resolve() != src.resolve():
        shutil.copy2(src, dest)
    _RECENT_DOWNLOADS[(pid, i)] = dest
    return {"canceled": False, "saved_to": str(dest), "filename": dest.name}


class RenderPatch(BaseModel):
    drive_file_id: str | None = None
    drive_url: str | None = None
    drive_folder: str | None = None
    qa_status: Literal["pending", "passed", "failed"] | None = None
    qa_summary: str | None = None
    qa_issues: list[str] | None = None


@app.patch("/api/projects/{pid}/renders/{i}")
def patch_render(pid: str, i: int, b: RenderPatch):
    def apply(p: Project):
        if i < 0 or i >= len(p.renders):
            raise KeyError(f"render {i}")
        r = p.renders[i]
        changes = b.model_dump(exclude_none=True)
        for k, v in changes.items():
            setattr(r, k, v)
        if changes.get("drive_url") or changes.get("drive_file_id"):
            r.drive_uploaded_at = time.time()
        if changes.get("qa_status") or changes.get("qa_summary"):
            r.qa_reviewed_at = time.time()

    return store.mutate(pid, apply)


class RenderQARecordIn(BaseModel):
    status: Literal["passed", "failed", "pending"]
    summary: str = ""
    issues: list[str] | None = None


@app.post("/api/projects/{pid}/renders/{i}/qa/inspect")
def inspect_render_qa_endpoint(pid: str, i: int):
    return qa.inspect_render(pid, render_index=i, extract_frames=True)


@app.post("/api/projects/{pid}/renders/{i}/qa/record")
def record_render_qa_endpoint(pid: str, i: int, b: RenderQARecordIn):
    return qa.record_qa_result(pid, status=b.status, summary=b.summary, issues=b.issues, render_index=i)


@app.post("/api/projects/{pid}/renders/{i}/reveal")
def reveal(pid: str, i: int, downloaded: bool = False):
    render_file = pathlib.Path(_get_render(store.get(pid), i).file)
    recent_dl = _RECENT_DOWNLOADS.get((pid, i))
    dl_candidate = recent_dl if (recent_dl and recent_dl.exists()) else (pathlib.Path.home() / "Downloads" / render_file.name)
    f = str(dl_candidate if downloaded and dl_candidate.exists() else render_file)
    if sys.platform == "darwin":
        subprocess.Popen(["open", "-R", f])
    return {"file": f}


# ---- Google Drive plugin status & graphical folder tree -----------------------------------------

@app.get("/api/gdrive/status")
def gdrive_status(ls_installed: bool | None = None, ls_disabled: bool | None = None):
    return gdrive_store.get_status(ls_installed=ls_installed, ls_disabled=ls_disabled)


class GDriveStateIn(BaseModel):
    connected: bool
    account_email: str = ""
    folders: list[dict] | None = None
    root_id: str = ""
    merge_folders: bool = False
    parent_override: str = ""


@app.post("/api/gdrive/state")
def set_gdrive_state(b: GDriveStateIn):
    gdrive_store.save_state(
        connected=b.connected,
        account_email=b.account_email,
        folders=b.folders,
        root_id=b.root_id,
        merge_folders=b.merge_folders,
        parent_override=b.parent_override,
    )
    return gdrive_store.get_status()


# ---- Custom Brand Themes & Watermarks (.pptx / .potx / .thmx & Google Slides) -------------------

class BrandCreateIn(BaseModel):
    name: str
    bg_color: str = "#FFFFFF"
    intro_bg_color: str = ""
    closing_bg_color: str = ""
    text_color: str = "#202124"
    intro_text_color: str = ""
    closing_text_color: str = ""
    sub_color: str = "#5F6368"
    kicker_color: str = "#1A73E8"
    footer_color: str = "#E8F0FE"
    accent_colors: list[str] | None = None
    heading_font: str = ""
    body_font: str = ""
    card_layout: brands.CardLayout = "classic"
    show_top_bar: bool = True
    show_dots: bool = True
    watermark_enabled: bool = True
    watermark_position: brands.WatermarkPosition = "bottom-right"
    watermark_opacity: float = 0.85
    watermark_scale: float = 0.11
    watermark_on_cards: bool = True
    watermark_on_slides: bool = False
    watermark_on_live: bool = True
    lower_third_enabled: bool = False
    speaker_name: str = ""
    speaker_title: str = ""
    lower_third_mode: brands.LowerThirdMode = "intro_only"
    set_as_default: bool = False


class BrandPatchIn(BaseModel):
    name: str | None = None
    bg_color: str | None = None
    intro_bg_color: str | None = None
    closing_bg_color: str | None = None
    text_color: str | None = None
    intro_text_color: str | None = None
    closing_text_color: str | None = None
    sub_color: str | None = None
    kicker_color: str | None = None
    footer_color: str | None = None
    accent_colors: list[str] | None = None
    heading_font: str | None = None
    body_font: str | None = None
    card_layout: brands.CardLayout | None = None
    show_top_bar: bool | None = None
    show_dots: bool | None = None
    watermark_enabled: bool | None = None
    watermark_position: brands.WatermarkPosition | None = None
    watermark_opacity: float | None = None
    watermark_scale: float | None = None
    watermark_on_cards: bool | None = None
    watermark_on_slides: bool | None = None
    watermark_on_live: bool | None = None
    lower_third_enabled: bool | None = None
    speaker_name: str | None = None
    speaker_title: str | None = None
    lower_third_mode: brands.LowerThirdMode | None = None


class BrandImportPptxIn(BaseModel):
    path: str
    name: str = ""
    speaker_name: str = ""
    speaker_title: str = ""
    set_as_default: bool = False


class BrandImportGslidesIn(BaseModel):
    url_or_id: str
    name: str = ""
    ast_json: dict | None = None
    speaker_name: str = ""
    speaker_title: str = ""
    set_as_default: bool = False


@app.get("/api/brands")
def api_list_brands():
    st = config.load()
    return {
        "default_brand_id": st.default_brand_id,
        "brands": [b.model_dump() for b in brands.list_brands()],
    }


@app.get("/api/brands/{bid}")
def api_get_brand(bid: str):
    return brands.get_brand(bid)


@app.post("/api/brands")
def api_create_brand(b: BrandCreateIn):
    data = b.model_dump(exclude_none=True)
    set_def = bool(data.pop("set_as_default", False))
    created = brands.create_brand(**data)
    if set_def:
        config.update(default_brand_id=created.id)
    return created


@app.patch("/api/brands/{bid}")
def api_update_brand(bid: str, b: BrandPatchIn):
    return brands.update_brand(bid, b.model_dump(exclude_none=True))


@app.delete("/api/brands/{bid}")
def api_delete_brand(bid: str):
    brands.delete_brand(bid)
    return {"ok": True}


@app.post("/api/brands/import/pptx")
def api_import_brand_pptx_path(b: BrandImportPptxIn):
    return brands.import_from_pptx(
        b.path,
        name=b.name,
        speaker_name=b.speaker_name,
        speaker_title=b.speaker_title,
        set_as_default=b.set_as_default,
    )


@app.post("/api/brands/import/pptx-upload")
async def api_import_brand_pptx_upload(
    file: UploadFile = File(...),
    name: str = Form(""),
    speaker_name: str = Form(""),
    speaker_title: str = Form(""),
    set_as_default: bool = Form(False),
):
    import tempfile

    fname = pathlib.Path(file.filename or "template.pptx").name
    ext = pathlib.Path(fname).suffix.lower()
    if ext not in (".pptx", ".potx", ".thmx"):
        raise ValueError("Upload a .pptx, .potx, or .thmx PowerPoint template file.")
    raw = await file.read()
    with tempfile.TemporaryDirectory(prefix="demolab-brand-upload-") as td:
        tmp = pathlib.Path(td) / fname
        tmp.write_bytes(raw)
        return brands.import_from_pptx(
            tmp,
            name=name or pathlib.Path(fname).stem,
            speaker_name=speaker_name,
            speaker_title=speaker_title,
            set_as_default=set_as_default,
        )


@app.post("/api/brands/import/gslides")
def api_import_brand_gslides(b: BrandImportGslidesIn):
    return brands.import_from_gslides(
        b.url_or_id,
        name=b.name,
        ast_json=b.ast_json,
        speaker_name=b.speaker_name,
        speaker_title=b.speaker_title,
        set_as_default=b.set_as_default,
    )


@app.post("/api/brands/{bid}/logo")
async def api_upload_brand_logo(bid: str, file: UploadFile = File(...)):
    raw = await file.read()
    if not raw:
        raise ValueError("Empty logo file.")
    return brands.save_brand_logo(bid, raw, filename=file.filename or "logo.png")


@app.get("/api/brands/{bid}/assets/{asset}")
def api_brand_asset(bid: str, asset: str):
    theme = brands.get_brand(bid)
    p = theme.asset_path(asset)
    if p is None:
        raise HTTPException(404, "Brand asset not found")
    return FileResponse(p)


@app.get("/api/brands/{bid}/preview")
def api_brand_preview(bid: str, role: Literal["intro", "content", "closing"] = "intro"):
    import io

    theme = brands.get_brand(bid)
    sample = {
        "intro": {
            "kicker": theme.name.upper(),
            "title": "Product Walkthrough Demo",
            "sub": "Branded title card with extracted template layout & typography",
            "bullets": [],
        },
        "content": {
            "kicker": "KEY HIGHLIGHTS",
            "title": "Executive Overview",
            "sub": "",
            "bullets": [
                "Extracted brand color palette & font hierarchy",
                "Corner logo watermark & lower-third speaker badge",
            ],
        },
        "closing": {
            "kicker": theme.name.upper(),
            "title": "Thank you",
            "sub": "Thanks for watching.",
            "bullets": [],
        },
    }[role]
    im = cards.render_card_image(sample, width=960, height=540, brand=theme, role=role)
    im = compose.apply_brand_overlay(im, theme, is_card=True, is_slide=False, is_intro=(role == "intro"))
    buf = io.BytesIO()
    im.save(buf, format="PNG")
    return Response(content=buf.getvalue(), media_type="image/png")


# ---- Pronunciation Glossary & Acronym Dictionary (ENH-11) ---------------------------------------

class PronunciationsPutIn(BaseModel):
    entries: list[pronunciation.PronunciationEntry]


class PronunciationTestIn(BaseModel):
    text: str
    brand_id: str = ""
    project_id: str = ""
    entries: list[pronunciation.PronunciationEntry] | None = None


@app.get("/api/pronunciations")
def api_get_pronunciations():
    st = config.load()
    return {
        "entries": [e.model_dump() for e in st.pronunciations],
        "presets": pronunciation.TECH_PRESETS,
    }


@app.put("/api/pronunciations")
def api_put_pronunciations(b: PronunciationsPutIn):
    clean = [e for e in b.entries if e.term and e.spoken]
    config.update(pronunciations=clean)
    return {
        "entries": [e.model_dump() for e in config.load().pronunciations],
        "presets": pronunciation.TECH_PRESETS,
    }


@app.post("/api/pronunciations/test")
def api_test_pronunciations(b: PronunciationTestIn):
    st = config.load()
    base_entries = b.entries if b.entries is not None else st.pronunciations
    proj = store.get(b.project_id) if b.project_id.strip() else None
    eff_brand = b.brand_id.strip()
    if not eff_brand and proj is not None:
        br = brands.resolve_for_project(proj, st)
        eff_brand = br.id if br else ""
    elif not eff_brand:
        eff_brand = st.default_brand_id or ""
    resolved = pronunciation.resolve_entries(
        base_entries,
        brand_id=eff_brand,
        project_entries=proj.pronunciations if proj is not None else None,
    )
    spoken, matches = pronunciation.apply_pronunciations(b.text, resolved)
    return {"original": b.text, "spoken": spoken, "matches": matches}


# ---- Distribution Pack: Chapters, Description & Thumbnail (ENH-12) ------------------------------

@app.get("/api/projects/{pid}/renders/{i}/chapters")
def api_render_chapters(pid: str, i: int, download: bool = False):
    p = store.get(pid)
    r = _get_render(p, i)
    text = ""
    ch_path = pathlib.Path(r.chapters_file) if r.chapters_file else None
    if ch_path is not None and ch_path.is_file():
        text = ch_path.read_text(encoding="utf-8")
    else:
        text = distribution.format_description(
            project_name=p.name,
            goal=p.goal,
            chapters=r.chapters,
            language_name=r.language_name or "English",
            brand_name=r.brand_name or "",
        )
    if download:
        fname = ch_path.name if ch_path is not None else f"{pid}-chapters.txt"
        return Response(
            content=text,
            media_type="text/plain; charset=utf-8",
            headers={"Content-Disposition": f'attachment; filename="{fname}"'},
        )
    return {
        "chapters": r.chapters,
        "text": text,
        "file": r.chapters_file,
    }


@app.get("/api/projects/{pid}/renders/{i}/thumbnail")
def api_render_thumbnail(pid: str, i: int, download: bool = False):
    r = _get_render(store.get(pid), i)
    thumb = pathlib.Path(r.thumbnail_file) if r.thumbnail_file else None
    if thumb is None or not thumb.is_file():
        raise HTTPException(404, "Thumbnail not available for this render")
    headers = {"Content-Disposition": f'attachment; filename="{thumb.name}"'} if download else None
    return FileResponse(thumb, media_type="image/png", headers=headers)
