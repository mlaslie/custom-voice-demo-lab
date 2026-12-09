"""Settings (voice profiles, models, folders) and secrets (API keys, Service Accounts, stateless voice keys).

Settings live in ~/.demolab/settings.json (override the folder with $DEMOLAB_HOME). A credential (`ApiKey`)
represents either a Google AI Studio API key (`provider="aistudio"`) or a Google Cloud Agent Platform
connection (`provider="agent_platform"`, supporting `adc`, `service_account`, and `express_key`).

A voice profile pairs a saved credential with a voice (custom `replicated`, custom `prompted`, stateless
`voicekey_`, or `standard` prebuilt) and a delivery style; one profile is active, and a project may pick
another. Secrets go exclusively to the OS keychain via `keyring`, entered only in the local Studio UI;
$GEMINI_API_KEY and $GOOGLE_GENAI_USE_VERTEXAI/$GOOGLE_CLOUD_PROJECT provide optional environment overrides.
Secrets are never returned by HTTP or MCP tools.
"""
from __future__ import annotations

import configparser
from dataclasses import dataclass
import hashlib
import json
import os
import pathlib
import secrets
import threading
import time
import uuid
import warnings
from typing import Literal, NamedTuple

from pydantic import BaseModel, Field, field_validator, model_validator

from .pronunciation import PronunciationEntry

DEFAULT_HOME = pathlib.Path.home() / ".demolab"
HOME = pathlib.Path(os.environ.get("DEMOLAB_HOME", DEFAULT_HOME))
SETTINGS = HOME / "settings.json"
KEYRING_SERVICE = "demolab"
PORT = int(os.environ.get("DEMOLAB_PORT", "0"))

_lock = threading.RLock()


def ipc_token_file() -> pathlib.Path:
    return HOME / "ipc.token"


def ipc_token() -> str:
    """Return or initialize the 0600 local IPC secret shared only with Antigravity Sidecar & MCP App."""
    env_tok = os.environ.get("DEMOLAB_IPC_TOKEN", "").strip()
    if env_tok:
        return env_tok
    with _lock:
        f = ipc_token_file()
        if f.is_file():
            try:
                tok = f.read_text().strip()
                if len(tok) >= 24:
                    return tok
            except OSError:
                pass
        HOME.mkdir(parents=True, exist_ok=True)
        tok = secrets.token_urlsafe(32)
        tmp = HOME / "ipc.token.tmp"
        tmp.write_text(tok)
        tmp.chmod(0o600)
        tmp.replace(f)
        f.chmod(0o600)
        return tok


DEFAULT_STYLE = "clear, warm, confident product-demo narrator; unhurried pace"
SPEED_MIN, SPEED_MAX = 0.7, 1.4   # narration speed range (1.0 = the voice's natural pace)

AuthProvider = Literal["aistudio", "agent_platform"]
AuthMode = Literal["api_key", "adc", "service_account", "express_key"]
VoiceTypeKind = Literal["prebuilt", "replicated", "prompted", "stateless"]


def normalize_provider(raw: str | None) -> AuthProvider:
    v = (raw or "").strip().lower().replace("-", "_")
    if v in ("agent_platform", "gcp", "google_cloud", "vertex", "vertexai", "vertex_ai"):
        return "agent_platform"
    if v in ("", "aistudio", "ai_studio", "gemini", "mldev"):
        return "aistudio"
    raise ValueError(f"Unsupported provider {raw!r}; expected 'aistudio' or 'agent_platform'.")


def clamp_speed(x: float) -> float:
    return round(min(SPEED_MAX, max(SPEED_MIN, x)), 2)


def _id(prefix: str) -> str:
    return prefix + uuid.uuid4().hex[:8]


class ApiKey(BaseModel):
    """A saved authentication connection: AI Studio API key or Google Cloud Agent Platform credential."""
    id: str = Field(default_factory=lambda: _id("key_"))
    name: str
    provider: AuthProvider = "aistudio"
    auth_mode: AuthMode = "api_key"
    project_id: str = ""
    location: str = "global"
    quota_project_id: str = ""
    service_account_email: str = ""
    hint: str = ""             # non-secret display hint (last 4 chars, ADC project, or SA email)
    created_at: float = Field(default_factory=time.time)

    @field_validator("provider", mode="before")
    @classmethod
    def _norm_provider(cls, v) -> AuthProvider:
        return normalize_provider(v)

    @model_validator(mode="after")
    def _normalize_fields(self) -> "ApiKey":
        self.project_id = self.project_id.strip()
        self.location = (self.location or "global").strip() or "global"
        self.quota_project_id = self.quota_project_id.strip()
        self.service_account_email = self.service_account_email.strip()
        if self.provider == "aistudio":
            self.auth_mode = "api_key"
        elif self.auth_mode == "api_key":
            self.auth_mode = "express_key"
        return self


class VoiceProfile(BaseModel):
    id: str = Field(default_factory=lambda: _id("vp_"))
    name: str                  # the label shown everywhere
    description: str = ""      # when to use it ("formal, for customer-facing launches"); agents read this
    key_id: str
    voice: str                 # voice_..., stateless:vp_..., or a standard voice id (kore, en-us-...)
    voice_name: str = ""       # its display name
    kind: Literal["custom", "standard"] = "custom"
    voice_type: VoiceTypeKind = "replicated"
    stateless: bool = False
    expires_at: float = 0.0    # optional expiration unix timestamp (e.g. 7-day stateless voicekey_)
    style: str = DEFAULT_STYLE
    speed: float = 1.0         # narration speed, applied by time-stretching the audio (pitch unchanged)
    verified_at: float = 0     # when a test phrase was last spoken successfully with this credential and voice
    verify_error: str = ""     # why the last test failed ("" when it passed or never ran)

    @field_validator("speed")
    @classmethod
    def _speed(cls, x: float) -> float:
        return clamp_speed(x)

    @model_validator(mode="after")
    def _sync_voice_type(self) -> "VoiceProfile":
        if self.stateless or self.voice.startswith("stateless:"):
            self.stateless = True
            self.kind = "custom"
            self.voice_type = "stateless"
        elif self.kind == "standard":
            self.voice_type = "prebuilt"
        elif self.voice_type not in ("replicated", "prompted"):
            self.voice_type = "replicated"
        return self


class Settings(BaseModel):
    keys: list[ApiKey] = []
    profiles: list[VoiceProfile] = []
    active_profile: str = ""
    tts_model: str = "gemini-3.8-flash-tts"
    # Renders can be large; point this at an external drive if you have one.
    output_dir: str = str(HOME / "renders")
    default_resolution: Literal["1080p", "4k"] = "1080p"
    audience: str = "slightly or not at all familiar with the product; full but high-level explanations"
    thank_you_subtitle: str = "Thanks for watching."
    default_brand_id: str = ""
    pronunciations: list[PronunciationEntry] = []
    # Before voice profiles: one voice id and the "gemini_api_key" secret. Migrated on load.
    voice_id: str = Field(default="", exclude=True)
    voice_style: str = Field(default="", exclude=True)

    def key(self, kid: str) -> ApiKey:
        return next(k for k in self.keys if k.id == kid)

    def profile(self, pid: str) -> VoiceProfile:
        return next(v for v in self.profiles if v.id == pid)


def load() -> Settings:
    with _lock:
        raw = SETTINGS.read_text() if SETTINGS.exists() else ""
        s = Settings.model_validate_json(raw) if raw else Settings()
        if '"voice_id"' in raw and _migrate(s):     # only files written before voice profiles
            SETTINGS.write_text(s.model_dump_json(indent=2))
        return s


def _migrate(s: Settings) -> bool:
    """Turn the old single voice id + key into a saved key and an active profile."""
    old_key = None if s.keys else _raw_get("gemini_api_key")
    if not old_key and not s.voice_id:
        return False
    if old_key:
        k = ApiKey(name="My Gemini key", hint=old_key[-4:])
        _raw_set(key_secret(k.id), old_key)
        if HOME == DEFAULT_HOME:     # a test or scratch folder must never take the real key away
            _raw_delete("gemini_api_key")
        s.keys.append(k)
    if s.voice_id and s.keys and not s.profiles:
        v = VoiceProfile(name="My voice", key_id=s.keys[0].id, voice=s.voice_id,
                         kind="custom" if s.voice_id.startswith("voice_") else "standard",
                         style=s.voice_style or DEFAULT_STYLE)
        s.profiles.append(v)
        s.active_profile = v.id
    s.voice_id = s.voice_style = ""
    return True


def save(s: Settings) -> Settings:
    with _lock:
        HOME.mkdir(parents=True, exist_ok=True)
        tmp = SETTINGS.with_suffix(".json.tmp")
        tmp.write_text(s.model_dump_json(indent=2))
        tmp.replace(SETTINGS)
    return s


def update(**changes) -> Settings:
    with _lock:
        s = load().model_copy(update={k: v for k, v in changes.items() if v is not None})
        return save(s)


# ---- secrets ------------------------------------------------------------------------------------

def _kr():
    import keyring
    return keyring


def _raw_get(name: str) -> str | None:
    try:
        return _kr().get_password(KEYRING_SERVICE, name)
    except Exception:
        return _file_secrets().get(name)


def _raw_set(name: str, value: str) -> None:
    try:
        _kr().set_password(KEYRING_SERVICE, name, value)
    except Exception:   # no keychain backend (e.g. headless Linux): fall back to a 0600 file
        d = _file_secrets()
        d[name] = value
        _write_file_secrets(d)


def _raw_delete(name: str) -> None:
    try:
        _kr().delete_password(KEYRING_SERVICE, name)
    except Exception:
        pass
    d = _file_secrets()
    if d.pop(name, None) is not None:
        _write_file_secrets(d)


get_secret, set_secret, delete_secret = _raw_get, _raw_set, _raw_delete


def has_secret(name: str) -> bool:
    return bool(get_secret(name))


def key_secret(kid: str) -> str:
    return f"gemini_key:{kid}"


def sa_secret(kid: str) -> str:
    return f"gcp_sa_json:{kid}"


def voice_secret(pid: str) -> str:
    return f"voice_key:{pid}"


# ---- credentials, Agent Platform ADC, and voice profiles ----------------------------------------

class SetupNeeded(RuntimeError):
    """No usable voice profile yet: the user must configure auth and pick a voice in Voice Demo Studio."""


@dataclass(frozen=True)
class AuthTarget:
    """Resolved authentication context passed to `gemini.py` (never serialized back to clients)."""
    provider: AuthProvider = "aistudio"
    auth_mode: AuthMode = "api_key"
    api_key: str = ""
    project_id: str = ""
    location: str = "global"
    quota_project_id: str = ""
    service_account_json: str = ""
    key_id: str = ""

    def cache_scope(self) -> str:
        raw = json.dumps([
            self.provider,
            self.auth_mode,
            self.project_id,
            self.location,
            self.quota_project_id,
            hashlib.sha256(self.api_key.encode()).hexdigest()[:16] if self.api_key else "",
            hashlib.sha256(self.service_account_json.encode()).hexdigest()[:16] if self.service_account_json else "",
        ])
        return hashlib.sha256(raw.encode()).hexdigest()[:20]

    def project_label(self) -> str:
        if self.provider == "agent_platform":
            return f"Agent Platform project {self.project_id}" if self.project_id else "Agent Platform"
        return "AI Studio project"


class Voice(NamedTuple):
    key: str
    voice: str
    style: str
    profile: VoiceProfile | None
    auth: AuthTarget | None = None


def env_key() -> str | None:
    return os.environ.get("GEMINI_API_KEY") or None


def env_use_agent_platform() -> bool:
    return os.environ.get("GOOGLE_GENAI_USE_VERTEXAI", "").strip().lower() in ("1", "true", "yes")


def env_gcp_project() -> str:
    return (os.environ.get("GOOGLE_CLOUD_PROJECT") or "").strip()


def env_gcp_location() -> str:
    return (
        os.environ.get("GOOGLE_CLOUD_LOCATION")
        or os.environ.get("GOOGLE_CLOUD_REGION")
        or "global"
    ).strip() or "global"


def env_agent_platform_target() -> AuthTarget | None:
    if env_use_agent_platform() and env_gcp_project():
        return AuthTarget(
            provider="agent_platform",
            auth_mode="adc",
            project_id=env_gcp_project(),
            location=env_gcp_location(),
            key_id="env_adc",
        )
    return None


def parse_service_account_json(raw_json: str) -> dict:
    """Validate a Google Cloud Service Account JSON payload without logging secret fields."""
    try:
        info = json.loads(raw_json.strip())
    except Exception as e:
        raise ValueError("Service Account credential must be valid JSON.") from e
    if not isinstance(info, dict) or info.get("type") != "service_account":
        raise ValueError("JSON is not a Google Cloud service_account key (`type` must be 'service_account').")
    if not info.get("client_email") or not info.get("private_key"):
        raise ValueError("Service Account JSON is missing `client_email` or `private_key`.")
    return info


def _discover_gcloud_metadata() -> tuple[list[str], str, str, str]:
    """Read non-secret project IDs and account hints from ~/.config/gcloud/configurations (never tokens)."""
    gcloud_dir = pathlib.Path(os.environ.get("CLOUDSDK_CONFIG", pathlib.Path.home() / ".config" / "gcloud"))
    if not gcloud_dir.is_dir():
        return [], "", "", ""
    active_name = "default"
    active_file = gcloud_dir / "active_config"
    if active_file.is_file():
        try:
            active_name = active_file.read_text().strip() or "default"
        except OSError:
            pass

    projects: list[str] = []
    active_project = ""
    active_account = ""
    cfg_dir = gcloud_dir / "configurations"
    if cfg_dir.is_dir():
        for f in sorted(cfg_dir.glob("config_*")):
            cfg_label = f.name.removeprefix("config_")
            cp = configparser.ConfigParser()
            try:
                cp.read(f)
                proj = cp.get("core", "project", fallback="").strip()
                acct = cp.get("core", "account", fallback="").strip()
            except Exception:
                continue
            if proj and proj not in projects:
                projects.append(proj)
            if cfg_label == active_name:
                active_project = proj
                active_account = acct
    return projects, active_project, active_account, active_name


def inspect_adc() -> dict:
    """Inspect local Application Default Credentials readiness and non-secret GCP project metadata."""
    if fake_gemini():
        if os.environ.get("DEMOLAB_FAKE_NO_ADC") == "1":
            return {
                "available": False,
                "credential_type": "",
                "default_project": env_gcp_project(),
                "quota_project": "",
                "account_hint": "",
                "gcloud_projects": [],
                "active_gcloud_config": "",
                "error": "No Application Default Credentials found. Run `gcloud auth application-default login`.",
            }
        default_proj = env_gcp_project() or "demo-agent-platform"
        return {
            "available": True,
            "credential_type": "user",
            "default_project": default_proj,
            "quota_project": default_proj,
            "account_hint": "developer@example.com",
            "gcloud_projects": [default_proj, "demo-staging"],
            "active_gcloud_config": "default",
            "error": "",
        }

    gcloud_projects, active_proj, active_acct, active_cfg = _discover_gcloud_metadata()
    try:
        import google.auth
        with warnings.catch_warnings():
            warnings.simplefilter("ignore")
            creds, detected_proj = google.auth.default(scopes=["https://www.googleapis.com/auth/cloud-platform"])
        sa_email = getattr(creds, "service_account_email", "") or ""
        if sa_email and sa_email != "default":
            cred_type = "service_account"
        elif creds.__class__.__name__ == "Credentials":
            cred_type = "user"
        else:
            cred_type = creds.__class__.__name__.lower()
        proj = env_gcp_project() or (detected_proj or "").strip() or active_proj or (gcloud_projects[0] if gcloud_projects else "")
        if proj and proj not in gcloud_projects:
            gcloud_projects = [proj, *gcloud_projects]
        return {
            "available": True,
            "credential_type": cred_type,
            "default_project": proj,
            "quota_project": getattr(creds, "quota_project_id", "") or "",
            "account_hint": sa_email or active_acct,
            "gcloud_projects": gcloud_projects,
            "active_gcloud_config": active_cfg,
            "error": "",
        }
    except Exception as e:
        return {
            "available": False,
            "credential_type": "",
            "default_project": env_gcp_project() or active_proj or (gcloud_projects[0] if gcloud_projects else ""),
            "quota_project": "",
            "account_hint": active_acct,
            "gcloud_projects": gcloud_projects,
            "active_gcloud_config": active_cfg,
            "error": str(e)[:300],
        }


def add_key(
    name: str,
    value: str = "",
    *,
    provider: AuthProvider = "aistudio",
    auth_mode: AuthMode = "api_key",
    project_id: str = "",
    location: str = "global",
    quota_project_id: str = "",
    service_account_json: str = "",
) -> ApiKey:
    """Save an AI Studio key or Agent Platform credential (secrets stored exclusively in OS keychain)."""
    prov = normalize_provider(provider)
    clean_proj = project_id.strip()
    clean_loc = (location or "global").strip() or "global"
    clean_qp = quota_project_id.strip()

    if prov == "aistudio":
        k = ApiKey(
            name=name.strip() or "AI Studio Key",
            provider="aistudio",
            auth_mode="api_key",
            hint=value[-4:],
        )
        _raw_set(key_secret(k.id), value)
    elif auth_mode == "express_key":
        k = ApiKey(
            name=name.strip() or (f"Agent Platform ({clean_proj})" if clean_proj else "Agent Platform Key"),
            provider="agent_platform",
            auth_mode="express_key",
            project_id=clean_proj,
            location=clean_loc,
            quota_project_id=clean_qp,
            hint=value[-4:],
        )
        _raw_set(key_secret(k.id), value)
    elif auth_mode == "service_account":
        info = parse_service_account_json(service_account_json)
        resolved_proj = clean_proj or str(info.get("project_id") or "").strip()
        if not resolved_proj:
            raise ValueError("Google Cloud project ID is required for Service Account authentication.")
        sa_email = str(info["client_email"]).strip()
        k = ApiKey(
            name=name.strip() or f"Agent Platform ({resolved_proj})",
            provider="agent_platform",
            auth_mode="service_account",
            project_id=resolved_proj,
            location=clean_loc,
            quota_project_id=clean_qp,
            service_account_email=sa_email,
            hint=f"{resolved_proj} · {clean_loc}",
        )
        _raw_set(sa_secret(k.id), service_account_json.strip())
    elif auth_mode == "adc":
        if not clean_proj:
            raise ValueError("Google Cloud project ID is required for Application Default Credentials.")
        k = ApiKey(
            name=name.strip() or f"Agent Platform ({clean_proj})",
            provider="agent_platform",
            auth_mode="adc",
            project_id=clean_proj,
            location=clean_loc,
            quota_project_id=clean_qp,
            hint=f"ADC · {clean_proj} ({clean_loc})",
        )
    else:
        raise ValueError(f"Unsupported Agent Platform auth_mode {auth_mode!r}.")

    def add(s: Settings):
        s.keys.append(k)
    mutate(add)
    return k


def delete_key(kid: str) -> None:
    def drop(s: Settings):
        used = [v.name for v in s.profiles if v.key_id == kid]
        if used:
            raise ValueError(f"This credential is used by: {', '.join(used)}. Delete or change those profiles first.")
        s.keys = [k for k in s.keys if k.id != kid]
    mutate(drop)
    _raw_delete(key_secret(kid))
    _raw_delete(sa_secret(kid))


def key_value(kid: str) -> str:
    s = load()
    k = next((x for x in s.keys if x.id == kid), None)
    if k and k.provider == "agent_platform":
        if k.auth_mode == "express_key":
            v = _raw_get(key_secret(kid))
            if not v:
                raise SetupNeeded("The saved Agent Platform API key is missing from the keychain. Add it again in Auth.")
            return v
        return ""
    v = env_key() or _raw_get(key_secret(kid))
    if not v:
        raise SetupNeeded("The saved API key is missing from the keychain. Add it again in Settings.")
    return v


def auth_for_key(kid: str) -> AuthTarget:
    """Resolve an `ApiKey.id` into a full `AuthTarget` (fetching secrets from the OS keychain)."""
    k = load().key(kid)
    loc = (k.location or "global").strip() or "global"
    if k.provider == "aistudio":
        val = env_key() or _raw_get(key_secret(kid))
        if not val:
            raise SetupNeeded("The saved API key is missing from the keychain. Add it again in Settings.")
        return AuthTarget(provider="aistudio", auth_mode="api_key", api_key=val, key_id=kid)

    if k.auth_mode == "express_key":
        val = _raw_get(key_secret(kid))
        if not val:
            raise SetupNeeded("The saved Agent Platform API key is missing from the keychain. Add it again in Auth.")
        return AuthTarget(
            provider="agent_platform",
            auth_mode="express_key",
            api_key=val,
            project_id=k.project_id,
            location=loc,
            quota_project_id=k.quota_project_id,
            key_id=kid,
        )

    if k.auth_mode == "service_account":
        raw_sa = _raw_get(sa_secret(kid))
        if not raw_sa:
            raise SetupNeeded("The saved Service Account JSON is missing from the keychain. Add it again in Auth.")
        return AuthTarget(
            provider="agent_platform",
            auth_mode="service_account",
            project_id=k.project_id,
            location=loc,
            quota_project_id=k.quota_project_id,
            service_account_json=raw_sa,
            key_id=kid,
        )

    proj = (env_gcp_project() or k.project_id).strip()
    if not proj:
        raise SetupNeeded("Google Cloud project ID is missing on this Agent Platform ADC profile.")
    return AuthTarget(
        provider="agent_platform",
        auth_mode="adc",
        project_id=proj,
        location=loc,
        quota_project_id=k.quota_project_id,
        key_id=kid,
    )


def resolve_voice_token(prof: VoiceProfile) -> str:
    """Return the synthesis voice ID (or decrypt a stateless `voicekey_` from the OS keychain)."""
    if prof.stateless or prof.voice.startswith("stateless:"):
        if prof.expires_at and time.time() > prof.expires_at:
            raise SetupNeeded(
                f"Stateless voice key for {prof.name!r} expired after 7 days. Re-create the voice in Voice Lab."
            )
        vk = _raw_get(voice_secret(prof.id))
        if not vk:
            raise SetupNeeded(
                f"Stateless voice key for {prof.name!r} is missing from the OS keychain. Re-create it in Voice Lab."
            )
        return vk
    return prof.voice


def mutate(fn) -> Settings:
    with _lock:
        s = load()
        fn(s)
        return save(s)


def resolve(profile_id: str = "") -> Voice:
    """The credential, voice and style to use: the given profile, else the active one, else env overrides."""
    s = load()
    pid = profile_id if any(v.id == profile_id for v in s.profiles) else s.active_profile
    prof = next((v for v in s.profiles if v.id == pid), None)
    if prof:
        auth = auth_for_key(prof.key_id)
        voice_tok = resolve_voice_token(prof)
        return Voice(auth.api_key, voice_tok, prof.style, prof, auth)
    if env_key() and s.voice_id:
        ek = env_key() or ""
        auth = AuthTarget(provider="aistudio", auth_mode="api_key", api_key=ek, key_id="env_key")
        return Voice(ek, s.voice_id, s.voice_style or DEFAULT_STYLE, None, auth)
    env_ap = env_agent_platform_target()
    if env_ap:
        voice_tok = s.voice_id or os.environ.get("DEMOLAB_VOICE", "kore").strip() or "kore"
        return Voice("", voice_tok, s.voice_style or DEFAULT_STYLE, None, env_ap)
    raise SetupNeeded(
        "Voice Demo Lab needs a voice first: configure AI Studio or Google Cloud Agent Platform in Auth and "
        "choose a voice in Voice Lab."
    )


def setup_needed() -> bool:
    try:
        resolve()
        return False
    except SetupNeeded:
        return True


def _file_secrets() -> dict:
    with _lock:
        f = HOME / "secrets.json"
        return json.loads(f.read_text()) if f.exists() else {}


def _write_file_secrets(d: dict) -> None:
    with _lock:
        HOME.mkdir(parents=True, exist_ok=True)
        f = HOME / "secrets.json"
        tmp = HOME / "secrets.json.tmp"
        tmp.write_text(json.dumps(d))
        tmp.chmod(0o600)
        tmp.replace(f)
        f.chmod(0o600)


def public_settings() -> dict:
    s = load()
    active = next((v for v in s.profiles if v.id == s.active_profile), None)
    active_key = next((k for k in s.keys if active and k.id == active.key_id), None)
    env_ap = env_agent_platform_target()
    active_provider: AuthProvider | Literal[""] = (
        active_key.provider
        if active_key
        else ("agent_platform" if env_ap else ("aistudio" if (s.keys or env_key()) else ""))
    )
    return {
        **s.model_dump(),
        "setup_needed": setup_needed(),
        "active": active.model_dump() if active else None,
        "active_provider": active_provider,
        "key_source": "env_agent_platform" if env_ap else ("env" if env_key() else "keychain"),
        # kept for older clients
        "voice_id": active.voice if active else "",
        "gemini_key_set": bool(s.keys) or bool(env_key()) or bool(env_ap),
        "fake_gemini": fake_gemini(),
    }


def fake_gemini() -> bool:
    """Test mode: no network calls to Gemini (silent audio, template scripts)."""
    return os.environ.get("DEMOLAB_FAKE_GEMINI") == "1"
