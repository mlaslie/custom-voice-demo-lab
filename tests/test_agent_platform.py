import base64
import io
import json
import time
import wave

from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import rsa
from fastapi.testclient import TestClient
import httpx
import pytest

from demolab import config, gemini, pipeline, store


@pytest.fixture
def home(tmp_path, monkeypatch):
    monkeypatch.setenv("DEMOLAB_FAKE_GEMINI", "1")
    monkeypatch.delenv("GEMINI_API_KEY", raising=False)
    monkeypatch.setattr(config, "HOME", tmp_path)
    monkeypatch.setattr(config, "SETTINGS", tmp_path / "settings.json")
    monkeypatch.setattr(store, "ROOT", tmp_path / "projects")
    gemini.invalidate_voices_cache()
    return tmp_path


def _silent_wav_bytes(seconds: float = 0.25) -> bytes:
    buf = io.BytesIO()
    with wave.open(buf, "wb") as wf:
        wf.setnchannels(1)
        wf.setsampwidth(2)
        wf.setframerate(24000)
        wf.writeframes(b"\x00\x00" * int(24000 * seconds))
    return buf.getvalue()


def _silent_wav_b64(seconds: float = 0.25) -> str:
    return base64.b64encode(_silent_wav_bytes(seconds)).decode("ascii")


def _fake_service_account_json(project_id: str = "sa-enterprise-proj") -> str:
    key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    pem = key.private_bytes(
        encoding=serialization.Encoding.PEM,
        format=serialization.PrivateFormat.PKCS8,
        encryption_algorithm=serialization.NoEncryption(),
    ).decode("ascii")
    return json.dumps({
        "type": "service_account",
        "project_id": project_id,
        "private_key_id": "keyid123",
        "private_key": pem,
        "client_email": f"narrator@{project_id}.iam.gserviceaccount.com",
        "client_id": "1234567890",
        "auth_uri": "https://accounts.google.com/o/oauth2/auth",
        "token_uri": "https://oauth2.googleapis.com/token",
    })


def test_agent_platform_adc_service_account_and_express_modes(home, monkeypatch):
    from demolab.api import app

    c = TestClient(app, base_url="http://127.0.0.1")

    adc_st = c.get("/api/gcp/adc-status").json()
    assert adc_st["available"] is True
    assert "demo-agent-platform" in adc_st["gcloud_projects"]

    # When ADC is unavailable locally, saving an ADC connection fails verification cleanly
    monkeypatch.setenv("DEMOLAB_FAKE_NO_ADC", "1")
    fail_adc = c.post("/api/keys", json={
        "provider": "agent_platform",
        "auth_mode": "adc",
        "project_id": "my-agp-proj",
        "location": "global",
    })
    assert fail_adc.status_code == 502
    monkeypatch.delenv("DEMOLAB_FAKE_NO_ADC", raising=False)

    # 1. Connect Agent Platform via ADC
    r_adc = c.post("/api/keys", json={
        "name": "Corp ADC",
        "provider": "agent_platform",
        "auth_mode": "adc",
        "project_id": "my-agp-proj",
        "location": "us-central1",
    })
    assert r_adc.status_code == 200
    adc_key = r_adc.json()["key"]
    assert adc_key["provider"] == "agent_platform"
    assert adc_key["auth_mode"] == "adc"
    assert adc_key["project_id"] == "my-agp-proj"
    assert adc_key["location"] == "us-central1"

    # 2. Connect Agent Platform via Service Account JSON (secret never echoed back!)
    sa_raw = _fake_service_account_json("sa-prod-proj")
    r_sa = c.post("/api/keys", json={
        "name": "Prod SA",
        "provider": "agent_platform",
        "auth_mode": "service_account",
        "location": "global",
        "service_account_json": sa_raw,
    })
    assert r_sa.status_code == 200
    sa_key = r_sa.json()["key"]
    assert sa_key["project_id"] == "sa-prod-proj"
    assert sa_key["service_account_email"] == "narrator@sa-prod-proj.iam.gserviceaccount.com"
    settings_dump = json.dumps(c.get("/api/settings").json())
    assert "BEGIN PRIVATE KEY" not in settings_dump

    secrets_on_disk = json.loads((home / "secrets.json").read_text())
    assert config.sa_secret(sa_key["id"]) in secrets_on_disk

    # 3. Connect Agent Platform via Express API key
    r_exp = c.post("/api/keys", json={
        "name": "Express Key",
        "provider": "vertexai",  # alias normalized to agent_platform
        "auth_mode": "express_key",
        "key": "AQ.FAKEEXPRESSKEY9876",
        "project_id": "express-proj",
    })
    assert r_exp.status_code == 200
    exp_key = r_exp.json()["key"]
    assert exp_key["provider"] == "agent_platform"
    assert exp_key["auth_mode"] == "express_key"
    assert exp_key["hint"] == "9876"
    assert "FAKEEXPRESSKEY" not in json.dumps(c.get("/api/settings").json())

    # Pair a voice on the Agent Platform ADC credential and verify active_provider
    st = c.post("/api/profiles", json={
        "name": "AGP Kore",
        "key_id": adc_key["id"],
        "voice": "kore",
        "kind": "standard",
    }).json()
    assert st["setup_needed"] is False
    assert st["active_provider"] == "agent_platform"
    assert st["active"]["verified_at"] > 0

    prev = c.post("/api/voice/preview", json={"text": "Testing Agent Platform synthesis"})
    assert prev.status_code == 200 and prev.content[:4] == b"RIFF"

    # Deleting unused SA and Express credentials cleans up keychain secrets
    c.delete(f"/api/keys/{sa_key['id']}")
    c.delete(f"/api/keys/{exp_key['id']}")
    secrets_after = json.loads((home / "secrets.json").read_text())
    assert config.sa_secret(sa_key["id"]) not in secrets_after
    assert config.key_secret(exp_key["id"]) not in secrets_after


def test_stateless_voicekey_and_prompted_voice_design(home):
    from demolab.api import app

    c = TestClient(app, base_url="http://127.0.0.1")
    kid = c.post("/api/keys", json={
        "name": "Enterprise AGP",
        "provider": "agent_platform",
        "auth_mode": "adc",
        "project_id": "voice-lab-proj",
    }).json()["key"]["id"]

    wav_b64 = _silent_wav_b64()

    # 1. Stateless replication (`store=False` -> `voicekey_...` stored in keychain, never in settings.json)
    r_stateless = c.post("/api/custom-voices", json={
        "key_id": kid,
        "name": "Zero-Retention Speaker",
        "store": False,
        "source_audio_b64": wav_b64,
        "consent_audio_b64": wav_b64,
    })
    assert r_stateless.status_code == 200
    body = r_stateless.json()
    assert "voice_key" not in body["voice"]
    assert "voicekey_" not in json.dumps(body)
    prof = body["settings"]["active"]
    assert prof["stateless"] is True
    assert prof["voice_type"] == "stateless"
    assert prof["voice"].startswith("stateless:vp_")
    assert prof["verified_at"] > 0
    assert prof["expires_at"] > time.time()

    secrets = json.loads((home / "secrets.json").read_text())
    assert secrets[config.voice_secret(prof["id"])].startswith("voicekey_")
    assert "voicekey_" not in (home / "settings.json").read_text()

    # Synthesize preview using stateless voice profile
    ok_prev = c.post("/api/voice/preview", json={"text": "Hello from stateless voice", "profile_id": prof["id"]})
    assert ok_prev.status_code == 200 and ok_prev.content[:4] == b"RIFF"

    # 2. Prompted Voice Design & Remix (`gemini-3.8-flash-tts`)
    r_design = c.post("/api/custom-voices/design", json={
        "key_id": kid,
        "name": "Keynote Persona",
        "prompt": "Warm, articulate technical keynote speaker with smooth baritone resonance.",
        "base_voice": "Puck",
    })
    assert r_design.status_code == 200
    d_body = r_design.json()
    assert d_body["voice"]["voice_type"] == "prompted"
    assert d_body["voice"]["id"].startswith("voice_")
    active = d_body["settings"]["active"]
    assert active["voice_type"] == "prompted"
    assert active["verified_at"] > 0

    voices = c.get(f"/api/keys/{kid}/voices").json()
    assert any(v["id"] == d_body["voice"]["id"] and v["voice_type"] == "prompted" for v in voices["custom"])

    # Deleting stateless profile wipes its `voice_key:` entry from keychain
    c.delete(f"/api/profiles/{prof['id']}")
    secrets_after = json.loads((home / "secrets.json").read_text())
    assert config.voice_secret(prof["id"]) not in secrets_after


def test_env_agent_platform_zero_config(home, monkeypatch):
    monkeypatch.setenv("GOOGLE_GENAI_USE_VERTEXAI", "1")
    monkeypatch.setenv("GOOGLE_CLOUD_PROJECT", "env-zero-cfg-proj")
    monkeypatch.setenv("GOOGLE_CLOUD_LOCATION", "us")
    monkeypatch.setenv("DEMOLAB_VOICE", "puck")

    assert config.setup_needed() is False
    resolved = config.resolve()
    assert resolved.voice == "puck"
    assert resolved.auth is not None
    assert resolved.auth.provider == "agent_platform"
    assert resolved.auth.project_id == "env-zero-cfg-proj"
    assert resolved.auth.location == "us"

    pub = config.public_settings()
    assert pub["active_provider"] == "agent_platform"
    assert pub["key_source"] == "env_agent_platform"


def test_wire_routing_for_agent_platform_global_custom_vs_regional_standard(tmp_path, monkeypatch):
    """Verify real `google-genai` HTTP URLs, auth headers, and JSON payloads without live network calls."""
    monkeypatch.delenv("DEMOLAB_FAKE_GEMINI", raising=False)
    monkeypatch.setattr(config, "HOME", tmp_path)
    monkeypatch.setattr(config, "SETTINGS", tmp_path / "settings.json")
    gemini.invalidate_voices_cache()

    pcm_24k = b"\x00\x00" * 24000
    pcm_b64 = base64.b64encode(pcm_24k).decode("ascii")
    captured: list[tuple[str, str, dict, dict]] = []

    class MockTransport(httpx.BaseTransport):
        def handle_request(self, request: httpx.Request) -> httpx.Response:
            body_obj = json.loads(request.content.decode("utf-8")) if request.content else {}
            captured.append((request.method, str(request.url), dict(request.headers), body_obj))
            path = request.url.path
            if path.endswith("/voices") and request.method == "GET":
                return httpx.Response(200, json={
                    "voices": [
                        {"id": "voice_corp01", "display_name": "Corp Replicated", "type": "replicated"},
                        {"id": "voice_design01", "display_name": "Corp Prompted", "type": "prompted"},
                        {"id": "Kore", "display_name": "Kore", "type": "prebuilt", "language_code": "en-US"},
                    ]
                })
            if path.endswith("/voices") and request.method == "POST":
                if body_obj.get("store") is True and "model" in body_obj.get("voice", {}):
                    return httpx.Response(
                        400,
                        json={
                            "error": {
                                "code": 400,
                                "message": "Model should not be set when store is true.",
                                "status": "INVALID_ARGUMENT",
                            }
                        },
                    )
                if body_obj.get("store") is False:
                    return httpx.Response(200, json={
                        "key": "voicekey_ephemeral999",
                        "expire_time": "2027-01-01T00:00:00Z",
                    })
                return httpx.Response(200, json={
                    "id": "voices/voice_new999",
                    "display_name": body_obj.get("voice", {}).get("display_name", "Created"),
                    "type": body_obj.get("voice", {}).get("type", "replicated"),
                })
            if "/voices/" in path and request.method == "DELETE":
                return httpx.Response(200, json={})
            if ":generateContent" in path:
                return httpx.Response(200, json={
                    "candidates": [{"content": {"parts": [{"inlineData": {"mimeType": "audio/pcm", "data": pcm_b64}}]}}]
                })
            return httpx.Response(200, json={
                "publisherModels": [{"name": "publishers/google/models/gemini-3.8-flash-tts"}]
            })

    class FakeUserAdcCreds:
        token = "ya29.mock_adc_token"
        quota_project_id = None
        valid = True
        expired = False

        def refresh(self, req):
            pass

        def with_quota_project(self, qp: str):
            clone = FakeUserAdcCreds()
            clone.quota_project_id = qp
            return clone

    import google.auth
    monkeypatch.setattr(google.auth, "default", lambda scopes=None: (FakeUserAdcCreds(), None))
    hc = httpx.Client(transport=MockTransport())
    monkeypatch.setattr(gemini, "_TEST_HTTPX_CLIENT", hc)

    agp_regional = config.AuthTarget(
        provider="agent_platform",
        auth_mode="adc",
        project_id="corp-ai-prod",
        location="us-central1",
    )

    # 1. list_voices ALWAYS routes to `locations/global/voices` and binds x-goog-user-project
    voices = gemini.list_voices(agp_regional)
    assert len(voices) == 3
    m, url, hdrs, _ = captured[-1]
    assert m == "GET"
    assert url.startswith("https://aiplatform.googleapis.com/v1beta1/projects/corp-ai-prod/locations/global/voices")
    assert hdrs.get("authorization") == "Bearer ya29.mock_adc_token"
    assert hdrs.get("x-goog-user-project") == "corp-ai-prod"

    # 2. Standard prebuilt voice honors regional endpoint (`us-central1-aiplatform.googleapis.com`)
    out_std = tmp_path / "std.wav"
    secs = gemini.synth("Regional standard test", out_std, "Kore", "warm", "gemini-3.8-flash-tts", key=agp_regional)
    assert abs(secs - 1.0) < 0.05
    m, url, _, body_obj = captured[-1]
    assert m == "POST"
    assert url == (
        "https://us-central1-aiplatform.googleapis.com/v1beta1/projects/corp-ai-prod/"
        "locations/us-central1/publishers/google/models/gemini-3.8-flash-tts:generateContent"
    )
    assert body_obj["generationConfig"]["speechConfig"]["voiceConfig"]["voice"] == "Kore"
    assert body_obj["contents"][0]["parts"][0]["speechMetadata"]["style"] == "warm"

    # 3. Custom `voice_...` and `voicekey_...` automatically route through `locations/global` even when location='us-central1'
    out_cust = tmp_path / "cust.wav"
    gemini.synth("Global custom test", out_cust, "voice_corp01", "crisp", "gemini-3.8-flash-tts", key=agp_regional)
    _, url_cust, _, _ = captured[-1]
    assert url_cust == (
        "https://aiplatform.googleapis.com/v1beta1/projects/corp-ai-prod/"
        "locations/global/publishers/google/models/gemini-3.8-flash-tts:generateContent"
    )

    # 4. Prompted Voice Design + Remix (`store=True`) omits `voice.model` and sends `type: "prompted"` to `locations/global/voices`
    designed = gemini.design_custom_voice(
        agp_regional,
        "Remixed Narrator",
        "Slightly deeper and calmer pacing",
        base_voice="Puck",
        model="gemini-3.8-flash-tts",
    )
    assert designed["id"] == "voice_new999" and designed["voice_type"] == "prompted"
    _, url_des, _, body_des = captured[-1]
    assert url_des == "https://aiplatform.googleapis.com/v1beta1/projects/corp-ai-prod/locations/global/voices"
    assert body_des["store"] is True
    assert "model" not in body_des["voice"]
    assert body_des["voice"]["type"] == "prompted"
    assert body_des["voice"]["prompted"] == {"input": "Slightly deeper and calmer pacing", "base_voice": "Puck"}

    # 5. Stateful (`store=True`) omits `voice.model`; Stateless (`store=False`) sends `store: False` and returns `voicekey_...`
    wav_raw = _silent_wav_bytes()
    stored_rep = gemini.create_custom_voice(
        agp_regional,
        "Stored Clone",
        wav_raw,
        wav_raw,
        model="gemini-3.8-flash-tts",
        store=True,
    )
    assert stored_rep["id"] == "voice_new999" and stored_rep["stateless"] is False
    _, _, _, body_stored = captured[-1]
    assert body_stored["store"] is True
    assert "model" not in body_stored["voice"]
    assert body_stored["voice"]["display_name"] == "Stored Clone"

    stateless = gemini.create_custom_voice(
        agp_regional,
        "Ephemeral Clone",
        wav_raw,
        wav_raw,
        model="gemini-3.8-flash-lite-tts",
        store=False,
    )
    assert stateless["stateless"] is True
    assert stateless["voice_key"] == "voicekey_ephemeral999"
    _, _, _, body_stateless = captured[-1]
    assert body_stateless["store"] is False
    assert body_stateless["voice"]["model"] == "gemini-3.8-flash-tts"

    # 6. AI Studio still routes cleanly to generativelanguage.googleapis.com/v1beta with x-goog-api-key
    aistudio_auth = config.AuthTarget(provider="aistudio", auth_mode="api_key", api_key="AIzaMOCKKEY1234567890")
    gemini.synth("AI Studio check", tmp_path / "ais.wav", "voice_corp01", "", "gemini-3.8-flash-tts", key=aistudio_auth)
    _, url_ais, hdrs_ais, _ = captured[-1]
    assert url_ais == "https://generativelanguage.googleapis.com/v1beta/models/gemini-3.8-flash-tts:generateContent"
    assert hdrs_ais.get("x-goog-api-key") == "AIzaMOCKKEY1234567890"
