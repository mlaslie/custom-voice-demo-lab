"""Gemini TTS & Voices API client across Google AI Studio and Google Cloud Agent Platform.

Supports:
  - Google AI Studio (`provider="aistudio"`, `/v1beta` via API key)
  - Google Cloud Agent Platform (`provider="agent_platform"`, `vertexai=True` `/v1beta1` via Application
    Default Credentials, keychain-stored Service Account JSON, or Express/Cloud API key)
  - `gemini-3.8-flash-tts`, `gemini-3.8-flash-lite-tts`, `gemini-3.1-flash-tts-preview`, and catalog TTS models
  - Voice Replication (`type="replicated"`): stateful project-stored (`voice_...`) and stateless (`voicekey_...`)
  - Voice Design & Remix (`type="prompted"`): natural-language custom personas and base-voice remixing
  - Automatic `global` endpoint routing on Agent Platform for Voices API CRUD and custom/stateless voice IDs

Secrets (API keys, Service Account JSONs, stateless `voicekey_` tokens) are never logged or echoed.
"""
from __future__ import annotations

import base64
from datetime import datetime
import hashlib
import io
import json
import pathlib
import subprocess
import threading
import time
import uuid
import warnings
import wave

from google import genai
from google.genai import types
import httpx

from . import config

SR = 24000
CONSENT_TEXT = "I am the owner of this voice and I consent to Google using this voice to create a synthetic voice model."
RECOMMENDED_TTS_MODELS: tuple[str, ...] = (
    "gemini-3.8-flash-tts",
    "gemini-3.8-flash-lite-tts",
    "gemini-3.1-flash-tts-preview",
    "gemini-2.5-flash-preview-tts",
    "gemini-2.5-pro-preview-tts",
)

# Optional transport override hook used by automated unit tests to verify wire requests offline.
_TEST_HTTPX_CLIENT: httpx.Client | None = None


class GeminiError(RuntimeError):
    pass


def coerce_auth(auth: config.AuthTarget | str | None = None) -> config.AuthTarget:
    """Accept an `AuthTarget`, legacy raw AI Studio key string, or `None` (active profile)."""
    if isinstance(auth, config.AuthTarget):
        return auth
    if isinstance(auth, str) and auth:
        return config.AuthTarget(provider="aistudio", auth_mode="api_key", api_key=auth)
    v = config.resolve()
    if v.auth is not None:
        return v.auth
    return config.AuthTarget(provider="aistudio", auth_mode="api_key", api_key=v.key)


def _is_custom_or_stateless_voice(voice: str) -> bool:
    v = (voice or "").strip()
    return v.startswith(("voice_", "voicekey_", "voices/"))


def _build_client(
    auth: config.AuthTarget,
    *,
    location_override: str | None = None,
    timeout: float = 180.0,
) -> genai.Client:
    hc = _TEST_HTTPX_CLIENT
    timeout_ms = max(1000, int(timeout * 1000))

    if auth.provider == "aistudio":
        if not auth.api_key:
            raise GeminiError("Missing AI Studio API key. Add one on the Auth tab.")
        http_opts = types.HttpOptions(
            api_version="v1beta",
            timeout=timeout_ms,
            **({"httpx_client": hc} if hc is not None else {}),
        )
        return genai.Client(api_key=auth.api_key, http_options=http_opts)

    eff_loc = (location_override or auth.location or "global").strip() or "global"
    http_opts = types.HttpOptions(
        api_version="v1beta1",
        timeout=timeout_ms,
        **({"httpx_client": hc} if hc is not None else {}),
    )

    if auth.auth_mode == "express_key":
        if not auth.api_key:
            raise GeminiError("Missing Agent Platform API key. Add one on the Auth tab.")
        if auth.project_id:
            return genai.Client(
                vertexai=True,
                project=auth.project_id,
                location=eff_loc,
                api_key=auth.api_key,
                http_options=http_opts,
            )
        return genai.Client(vertexai=True, api_key=auth.api_key, http_options=http_opts)

    if auth.auth_mode == "service_account":
        info = config.parse_service_account_json(auth.service_account_json)
        from google.oauth2 import service_account

        creds = service_account.Credentials.from_service_account_info(
            info,
            scopes=["https://www.googleapis.com/auth/cloud-platform"],
        )
        if auth.quota_project_id:
            creds = creds.with_quota_project(auth.quota_project_id)
        proj = auth.project_id or str(info.get("project_id") or "").strip()
        if not proj:
            raise GeminiError("Google Cloud project ID is required for Service Account authentication.")
        return genai.Client(
            vertexai=True,
            project=proj,
            location=eff_loc,
            credentials=creds,
            http_options=http_opts,
        )

    # auth_mode == "adc"
    try:
        import google.auth
        with warnings.catch_warnings():
            warnings.simplefilter("ignore")
            creds, detected_proj = google.auth.default(scopes=["https://www.googleapis.com/auth/cloud-platform"])
    except Exception as e:
        raise GeminiError(
            f"Application Default Credentials not found ({e}). "
            "Run `gcloud auth application-default login` or configure a Service Account on the Auth tab."
        ) from e

    proj = auth.project_id or (detected_proj or "").strip()
    if not proj:
        raise GeminiError("Google Cloud project ID is required for Agent Platform ADC.")

    sa_email = getattr(creds, "service_account_email", "") or ""
    qp = auth.quota_project_id or getattr(creds, "quota_project_id", "") or (proj if not sa_email else "")
    if qp and hasattr(creds, "with_quota_project") and getattr(creds, "quota_project_id", None) != qp:
        creds = creds.with_quota_project(qp)

    return genai.Client(
        vertexai=True,
        project=proj,
        location=eff_loc,
        credentials=creds,
        http_options=http_opts,
    )


def _format_error(exc: Exception, auth: config.AuthTarget, *, model: str = "", location: str = "") -> GeminiError:
    if isinstance(exc, GeminiError):
        return exc
    raw = str(exc).strip()[:650] or exc.__class__.__name__
    status = getattr(exc, "code", None) or getattr(exc, "status_code", None)
    low = raw.lower()

    if status in (401, 403) or "permission_denied" in low or "unauthenticated" in low or "api_key_invalid" in low:
        if auth.provider == "aistudio":
            return GeminiError("Gemini rejected this AI Studio API key. Check that it is complete and active.")
        return GeminiError(
            f"Agent Platform rejected credentials for {auth.project_label()} ({raw[:320]}). "
            "Verify the `aiplatform.googleapis.com` API is enabled and the account has `roles/aiplatform.user`."
        )
    if (status == 404 or "not_found" in low or "404" in low) and "voice" in low:
        return GeminiError(
            f"Gemini voice not found ({raw[:320]}). Does {auth.project_label()} own this custom voice?"
        )
    if (status == 404 or "not_found" in low) and auth.provider == "agent_platform" and location and location != "global":
        return GeminiError(
            f"Model {model or 'requested'} was not found in location {location!r} ({raw[:280]}). "
            "Try setting location to 'global' (or 'us' / 'eu') on the Auth tab."
        )
    return GeminiError(f"Gemini API error: {raw}")


# ---- TTS ----------------------------------------------------------------------------------------

def tts_cache_key(
    text: str,
    voice: str,
    style: str,
    model: str,
    scope: str = "",
) -> str:
    payload = [text, voice, style, model] + ([scope] if scope else [])
    return hashlib.sha1(json.dumps(payload).encode()).hexdigest()[:16]


def synth(
    text: str,
    out: pathlib.Path,
    voice: str,
    style: str,
    model: str,
    key: config.AuthTarget | str | None = None,
) -> float:
    """Write a 24 kHz mono 16-bit WAV of `text` in `voice`; returns its duration in seconds."""
    out.parent.mkdir(parents=True, exist_ok=True)
    if config.fake_gemini():
        from . import subtitles
        secs = max(1.0, subtitles.effective_word_count(text) / 2.6)   # ~156 wpm of silence (CJK-aware)
        _write_pcm(out, b"\0\0" * int(secs * SR))
        return secs
    clean_voice = (voice or "").strip()
    if not clean_voice:
        raise GeminiError("No voice chosen. Pick one in Voice Lab.")

    target = coerce_auth(key)
    # On Agent Platform, user-owned custom (`voice_...`) and stateless (`voicekey_...`) voices
    # are resolved strictly on the `global` endpoint.
    loc_override = (
        "global"
        if target.provider == "agent_platform" and _is_custom_or_stateless_voice(clean_voice)
        else None
    )
    eff_loc = loc_override or target.location or "global"
    clean_model = model.removeprefix("publishers/google/models/").removeprefix("models/")

    try:
        client = _build_client(target, location_override=loc_override, timeout=180.0)
        part = types.Part(
            text=text,
            speech_metadata=types.SpeechMetadata(style=style) if style else None,
        )
        resp = client.models.generate_content(
            model=clean_model,
            contents=[types.Content(role="user", parts=[part])],
            config=types.GenerateContentConfig(
                response_modalities=["AUDIO"],
                speech_config=types.SpeechConfig(
                    voice_config=types.VoiceConfig(voice=clean_voice),
                ),
            ),
        )
    except Exception as e:
        raise _format_error(e, target, model=clean_model, location=eff_loc) from e

    audio_bytes: bytes | None = None
    for cand in getattr(resp, "candidates", None) or []:
        content = getattr(cand, "content", None)
        for p in getattr(content, "parts", None) or []:
            inline = getattr(p, "inline_data", None)
            raw_data = getattr(inline, "data", None) if inline is not None else None
            if raw_data:
                audio_bytes = base64.b64decode(raw_data) if isinstance(raw_data, str) else bytes(raw_data)
                break
        if audio_bytes:
            break

    if not audio_bytes:
        raise GeminiError("No audio returned in Gemini TTS response.")
    if audio_bytes[:4] == b"RIFF":
        out.write_bytes(_to_24k_mono(audio_bytes))
    else:
        _write_pcm(out, audio_bytes)
    return wav_seconds(out)


def _write_pcm(out: pathlib.Path, pcm: bytes) -> None:
    with wave.open(str(out), "wb") as w:
        w.setnchannels(1), w.setsampwidth(2), w.setframerate(SR), w.writeframes(pcm)


def _to_24k_mono(riff: bytes) -> bytes:
    with wave.open(io.BytesIO(riff)) as w:
        if (w.getframerate(), w.getnchannels(), w.getsampwidth()) == (SR, 1, 2):
            return riff
    return _ensure_wav_24k_mono(riff)


def wav_seconds(p: pathlib.Path) -> float:
    with wave.open(str(p)) as w:
        return w.getnframes() / w.getframerate()


# ---- models -------------------------------------------------------------------------------------

def list_models(key: config.AuthTarget | str | None = None) -> list[dict]:
    if config.fake_gemini():
        return [
            {"name": m, "display": m, "methods": ["generateContent"]}
            for m in (*RECOMMENDED_TTS_MODELS[:3], "gemini-flash-latest")
        ]

    target = coerce_auth(key)
    out: list[dict] = []
    seen: set[str] = set()

    for rec in RECOMMENDED_TTS_MODELS:
        seen.add(rec)
        out.append({"name": rec, "display": rec, "methods": ["generateContent"]})

    try:
        client = _build_client(target, timeout=30.0)
        for m in client.models.list():
            raw_name = getattr(m, "name", "") or ""
            short = raw_name.removeprefix("publishers/google/models/").removeprefix("models/").strip()
            if not short or short in seen:
                continue
            actions = list(getattr(m, "supported_actions", None) or [])
            if not actions and short.startswith("gemini"):
                actions = ["generateContent"]
            seen.add(short)
            out.append({
                "name": short,
                "display": getattr(m, "display_name", "") or short,
                "methods": actions,
            })
    except Exception:
        # On Agent Platform, some service accounts have `aiplatform.endpoints.predict` without
        # `aiplatform.publisherModels.list`; keep recommended TTS models usable instead of failing.
        if target.provider == "aistudio":
            raise
    return out


# ---- voices -------------------------------------------------------------------------------------

_voices: dict[str, tuple[float, list[dict]]] = {}
_voices_lock = threading.Lock()
VOICE_TTL = 600

FAKE_VOICES = [
    {"id": "voice_test0001", "display_name": "Test custom voice", "type": "replicated"},
    {"id": "kore", "display_name": "Kore", "type": "prebuilt"},
    {"id": "puck", "display_name": "Puck", "type": "prebuilt"},
    {"id": "en-us-podcaster-1", "display_name": "Podcaster 1", "type": "prebuilt"},
    {"id": "en-gb-storyteller-2", "display_name": "Storyteller 2", "type": "prebuilt"},
]


def _fake_state_file() -> pathlib.Path:
    return config.HOME / "fake_voices.json"


def _load_fake_state() -> dict:
    f = _fake_state_file()
    if f.is_file():
        try:
            d = json.loads(f.read_text())
            if isinstance(d, dict):
                return {"added": list(d.get("added", [])), "deleted": list(d.get("deleted", []))}
        except Exception:
            pass
    return {"added": [], "deleted": []}


def _save_fake_state(state: dict) -> None:
    config.HOME.mkdir(parents=True, exist_ok=True)
    _fake_state_file().write_text(json.dumps(state, indent=2))


def invalidate_voices_cache(key: config.AuthTarget | str | None = None) -> None:
    with _voices_lock:
        if key is None:
            _voices.clear()
        else:
            scope = coerce_auth(key).cache_scope()
            _voices.pop(scope, None)


def _ensure_wav_24k_mono(raw: bytes) -> bytes:
    """Return 24 kHz 16-bit mono PCM RIFF WAV bytes, converting via ffmpeg when needed."""
    if not raw:
        raise ValueError("Audio clip is empty.")
    if raw[:4] == b"RIFF":
        try:
            with wave.open(io.BytesIO(raw)) as w:
                if (w.getframerate(), w.getnchannels(), w.getsampwidth()) == (SR, 1, 2):
                    return raw
        except Exception:
            pass
    proc = subprocess.run(
        [
            "ffmpeg",
            "-hide_banner",
            "-loglevel",
            "error",
            "-i",
            "pipe:0",
            "-ar",
            str(SR),
            "-ac",
            "1",
            "-sample_fmt",
            "s16",
            "-f",
            "wav",
            "pipe:1",
        ],
        input=raw,
        capture_output=True,
        timeout=60,
    )
    if proc.returncode != 0 or proc.stdout[:4] != b"RIFF":
        raise ValueError("Could not decode audio into 24 kHz mono WAV.")
    return proc.stdout


def _voice_field(v: object, name: str, default: str = "") -> str:
    val = v.get(name) if isinstance(v, dict) else getattr(v, name, None)
    return str(val).strip() if val is not None else default


def _normalize_voice_entry(v: object) -> dict | None:
    vid = _voice_field(v, "id").removeprefix("voices/")
    if not vid:
        return None
    vtype_raw = _voice_field(v, "type", "prebuilt").lower()
    if "prompt" in vtype_raw:
        vtype = "prompted"
    elif "replicat" in vtype_raw:
        vtype = "replicated"
    elif "prebuilt" in vtype_raw:
        vtype = "prebuilt"
    else:
        vtype = "prebuilt" if not vid.startswith("voice_") else "replicated"
    kind = "standard" if vtype == "prebuilt" else "custom"
    disp = _voice_field(v, "display_name") or _voice_field(v, "displayName") or vid
    lang = _voice_field(v, "language_code") or _voice_field(v, "languageCode")
    if lang and "-" in lang:
        locale = lang.lower()
    elif vid.count("-") >= 2:
        locale = "-".join(vid.split("-")[:2]).lower()
    else:
        locale = ""
    return {
        "id": vid,
        "name": disp,
        "kind": kind,
        "voice_type": vtype,
        "locale": locale,
    }


def list_voices(key: config.AuthTarget | str) -> list[dict]:
    """Every voice the credential can use: its project's custom (`replicated`/`prompted`) voices and
    standard (`prebuilt`) voices. Also proves the credential works. Cached for ten minutes."""
    target = coerce_auth(key)
    if config.fake_gemini():
        if target.provider == "agent_platform" and target.auth_mode == "adc":
            adc = config.inspect_adc()
            if not adc["available"]:
                raise GeminiError(adc["error"] or "Application Default Credentials not available.")
        st = _load_fake_state()
        deleted = set(st["deleted"])
        raw_items: list[object] = [v for v in (FAKE_VOICES + st["added"]) if v["id"] not in deleted]
    else:
        scope = target.cache_scope()
        with _voices_lock:
            hit = _voices.get(scope)
        if hit and time.time() - hit[0] < VOICE_TTL:
            return hit[1]

        loc_override = "global" if target.provider == "agent_platform" else None
        raw_items = []
        token: str | None = None
        try:
            client = _build_client(target, location_override=loc_override, timeout=45.0)
            for _ in range(20):
                kw: dict = {"page_size": 1000}
                if token:
                    kw["page_token"] = token
                resp = client.voices.list(**kw)
                batch = getattr(resp, "voices", None) or []
                raw_items.extend(batch)
                token = getattr(resp, "next_page_token", None) or None
                if not token:
                    break
        except Exception as e:
            raise _format_error(e, target, location="global") from e

    out = [norm for item in raw_items if (norm := _normalize_voice_entry(item)) is not None]
    if not config.fake_gemini():
        with _voices_lock:
            _voices[target.cache_scope()] = (time.time(), out)
    return out


def _parse_expire_timestamp(val: object, default_days: float = 0.0) -> float:
    if isinstance(val, datetime):
        return val.timestamp()
    if isinstance(val, (int, float)) and val > 0:
        return float(val)
    if isinstance(val, str) and val.strip():
        try:
            return datetime.fromisoformat(val.strip().replace("Z", "+00:00")).timestamp()
        except ValueError:
            pass
    return (time.time() + default_days * 86400.0) if default_days > 0 else 0.0


def create_custom_voice(
    key: config.AuthTarget | str,
    display_name: str,
    source_audio: bytes,
    consent_audio: bytes,
    model: str = "gemini-3.8-flash-tts",
    *,
    store: bool = True,
) -> dict:
    """Create a custom replicated voice (`store=True` -> `voice_...`, `store=False` -> `voicekey_...`)."""
    clean_name = display_name.strip()
    if not clean_name:
        raise ValueError("Custom voice name is required.")
    src_wav = _ensure_wav_24k_mono(source_audio)
    consent_wav = _ensure_wav_24k_mono(consent_audio)
    target = coerce_auth(key)
    clean_model = model.removeprefix("publishers/google/models/").removeprefix("models/")

    if config.fake_gemini():
        if not store:
            vkey = f"voicekey_{uuid.uuid4().hex}"
            return {
                "id": "",
                "name": clean_name,
                "kind": "custom",
                "voice_type": "stateless",
                "stateless": True,
                "voice_key": vkey,
                "expires_at": round(time.time() + 7 * 86400.0, 2),
                "locale": "",
            }
        st = _load_fake_state()
        vid = f"voice_{uuid.uuid4().hex[:8]}"
        st["added"].append({"id": vid, "display_name": clean_name, "type": "replicated"})
        _save_fake_state(st)
        return {
            "id": vid,
            "name": clean_name,
            "kind": "custom",
            "voice_type": "replicated",
            "stateless": False,
            "voice_key": "",
            "expires_at": 0.0,
            "locale": "",
        }

    loc_override = "global" if target.provider == "agent_platform" else None
    voice_payload: dict = {
        "type": "replicated",
        "replicated": {
            "source_audio": {"mime_type": "audio/wav", "data": base64.b64encode(src_wav).decode("ascii")},
            "consent_audio": {"mime_type": "audio/wav", "data": base64.b64encode(consent_wav).decode("ascii")},
        },
    }
    if store:
        # Voices API forbids `voice.model` when `store=True` ("Model should not be set when store is true.")
        voice_payload["display_name"] = clean_name
    elif clean_model:
        eff_voice_model = (
            "gemini-3.8-flash-tts"
            if ("lite" in clean_model or clean_model.startswith("gemini-3.1"))
            else clean_model
        )
        voice_payload["model"] = eff_voice_model

    try:
        client = _build_client(target, location_override=loc_override, timeout=180.0)
        resp = client.voices.create(store=store, voice=voice_payload)
    except Exception as e:
        raise _format_error(e, target, model=clean_model, location="global") from e

    if not store:
        vkey = str(getattr(resp, "key", None) or "").strip()
        if not vkey:
            raise GeminiError("Gemini did not return a stateless `voicekey_` token.")
        exp_ts = _parse_expire_timestamp(getattr(resp, "expire_time", None), default_days=7.0)
        return {
            "id": "",
            "name": clean_name,
            "kind": "custom",
            "voice_type": "stateless",
            "stateless": True,
            "voice_key": vkey,
            "expires_at": exp_ts,
            "locale": "",
        }

    raw_id = str(getattr(resp, "id", None) or "").strip()
    vid = raw_id.removeprefix("voices/")
    if not vid:
        raise GeminiError("Gemini did not return a custom `voice_` ID.")
    out_name = str(getattr(resp, "display_name", None) or clean_name).strip()
    exp_ts = _parse_expire_timestamp(getattr(resp, "expire_time", None), default_days=0.0)
    invalidate_voices_cache(target)
    return {
        "id": vid,
        "name": out_name,
        "kind": "custom",
        "voice_type": "replicated",
        "stateless": False,
        "voice_key": "",
        "expires_at": exp_ts,
        "locale": "",
    }


def design_custom_voice(
    key: config.AuthTarget | str,
    display_name: str,
    prompt: str,
    *,
    base_voice: str = "",
    model: str = "gemini-3.8-flash-tts",
) -> dict:
    """Create a stateful custom voice via Voice Design or Voice Remix (`type="prompted"`, `store=True`)."""
    clean_name = display_name.strip()
    clean_prompt = prompt.strip()
    clean_base = base_voice.strip()
    if not clean_name:
        raise ValueError("Custom voice name is required.")
    if len(clean_prompt) < 8:
        raise ValueError("Describe the desired voice persona, timbre, accent, or remix changes (at least 8 characters).")

    target = coerce_auth(key)
    clean_model = model.removeprefix("publishers/google/models/").removeprefix("models/")

    if config.fake_gemini():
        st = _load_fake_state()
        vid = f"voice_{uuid.uuid4().hex[:8]}"
        st["added"].append({"id": vid, "display_name": clean_name, "type": "prompted"})
        _save_fake_state(st)
        return {
            "id": vid,
            "name": clean_name,
            "kind": "custom",
            "voice_type": "prompted",
            "stateless": False,
            "expires_at": 0.0,
            "locale": "",
        }

    loc_override = "global" if target.provider == "agent_platform" else None
    prompted_cfg: dict = {"input": clean_prompt}
    if clean_base:
        prompted_cfg["base_voice"] = clean_base

    # Voices API forbids `voice.model` when `store=True` ("Model should not be set when store is true.")
    voice_payload = {
        "type": "prompted",
        "display_name": clean_name,
        "prompted": prompted_cfg,
    }
    try:
        client = _build_client(target, location_override=loc_override, timeout=180.0)
        resp = client.voices.create(store=True, voice=voice_payload)
    except Exception as e:
        raise _format_error(e, target, model=clean_model, location="global") from e

    raw_id = str(getattr(resp, "id", None) or "").strip()
    vid = raw_id.removeprefix("voices/")
    if not vid:
        raise GeminiError("Gemini Voice Design did not return a `voice_` ID.")
    out_name = str(getattr(resp, "display_name", None) or clean_name).strip()
    exp_ts = _parse_expire_timestamp(getattr(resp, "expire_time", None), default_days=0.0)
    invalidate_voices_cache(target)
    return {
        "id": vid,
        "name": out_name,
        "kind": "custom",
        "voice_type": "prompted",
        "stateless": False,
        "expires_at": exp_ts,
        "locale": "",
    }


def delete_custom_voice(key: config.AuthTarget | str, voice_id: str) -> None:
    """Delete a stored custom voice (`voice_...`) from AI Studio or Agent Platform."""
    vid = voice_id.strip().removeprefix("voices/")
    if not vid or vid.startswith("stateless:"):
        return
    target = coerce_auth(key)
    if config.fake_gemini():
        st = _load_fake_state()
        st["added"] = [v for v in st["added"] if v.get("id") != vid]
        if vid not in st["deleted"]:
            st["deleted"].append(vid)
        _save_fake_state(st)
        return

    loc_override = "global" if target.provider == "agent_platform" else None
    try:
        client = _build_client(target, location_override=loc_override, timeout=30.0)
        client.voices.delete(id=vid)
    except Exception as e:
        status = getattr(e, "code", None) or getattr(e, "status_code", None)
        if status != 404 and "404" not in str(e):
            raise _format_error(e, target, location="global") from e
    invalidate_voices_cache(target)


def translate_script_payload(
    payload: dict,
    target_language_name: str,
    target_language_code: str,
    key: config.AuthTarget | str | None = None,
    model: str = "gemini-2.5-flash",
) -> dict:
    """Translate a structured demo script JSON payload into `target_language_name` for spoken Gemini TTS dubbing."""
    if config.fake_gemini():
        tag = target_language_code.upper()

        def _fake(val):
            if isinstance(val, str):
                return f"[{tag}] {val}" if val.strip() else ""
            if isinstance(val, list):
                return [_fake(x) for x in val]
            if isinstance(val, dict):
                return {k: (v if k == "segment_id" else _fake(v)) for k, v in val.items()}
            return val

        return _fake(payload)

    target = coerce_auth(key)
    prompt = (
        f"You are a professional technical video localization specialist translating a product demo script into "
        f"{target_language_name} ({target_language_code}) for spoken narration by Gemini TTS.\n"
        "Rules:\n"
        "1. Preserve the EXACT JSON structure, keys, and `segment_id` values.\n"
        "2. Translate all non-empty human-facing strings (`title`, `kicker`, `sub`, `bullets`, `narration`, "
        "`after_narration`, `ff_what` values, `highlight_labels` values, `thank_you_title`, `thank_you_sub`) into "
        f"natural, idiomatic {target_language_name} written for the ear.\n"
        "3. Keep proper product/brand/API names (e.g. Google Cloud, Agent Platform, Gemini, Cloud Run, Kubernetes, "
        "BigQuery, FHIR) accurate; do NOT insert markdown, bullet symbols, backticks, or raw URLs into narration.\n"
        "4. Return ONLY valid JSON matching the input schema.\n\n"
        f"Input JSON:\n{json.dumps(payload, ensure_ascii=False)}"
    )
    loc_override = "global" if target.provider == "agent_platform" else None
    try:
        client = _build_client(target, location_override=loc_override, timeout=120.0)
        resp = client.models.generate_content(
            model=model,
            contents=prompt,
            config=types.GenerateContentConfig(response_mime_type="application/json"),
        )
        raw_txt = (getattr(resp, "text", None) or "").strip()
        if not raw_txt:
            raise GeminiError("Gemini translation returned an empty response.")
        if raw_txt.startswith("```"):
            raw_txt = re.sub(r"^```(?:json)?\s*|\s*```$", "", raw_txt, flags=re.I)
        parsed = json.loads(raw_txt)
        if not isinstance(parsed, dict):
            raise GeminiError("Gemini translation did not return a JSON object.")
        return parsed
    except GeminiError:
        raise
    except Exception as e:
        raise _format_error(e, target, model=model, location=loc_override or target.location or "global") from e
