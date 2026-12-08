from __future__ import annotations

import json
import pathlib
import subprocess
import wave

import pytest
from fastapi.testclient import TestClient

from demolab import agy_browser, compose, config, gemini, localize, pipeline, qa, store, subtitles, terminal
from demolab.api import app
from demolab.models import Segment, TerminalBlock, TerminalHighlight


@pytest.fixture
def isolated_env(tmp_path: pathlib.Path, monkeypatch: pytest.MonkeyPatch) -> TestClient:
    monkeypatch.setenv("DEMOLAB_FAKE_GEMINI", "1")
    monkeypatch.delenv("GEMINI_API_KEY", raising=False)
    monkeypatch.setattr(config, "HOME", tmp_path)
    monkeypatch.setattr(config, "SETTINGS", tmp_path / "settings.json")
    monkeypatch.setattr(store, "ROOT", tmp_path / "projects")
    c = TestClient(app, base_url="http://127.0.0.1")
    c.put("/api/settings", json={"output_dir": str(tmp_path / "renders")}).raise_for_status()
    kid = c.post("/api/keys", json={"name": "Test", "key": "AIzaFAKEFAKEFAKEFAKE9999"}).json()["key"]["id"]
    c.post(
        "/api/profiles",
        json={"name": "Custom Voice", "key_id": kid, "voice": "voice_test0001", "kind": "custom"},
    ).raise_for_status()
    return c


def _write_wav(path: pathlib.Path, seconds: float, sr: int = 24000) -> float:
    path.parent.mkdir(parents=True, exist_ok=True)
    n = int(round(seconds * sr))
    with wave.open(str(path), "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(sr)
        w.writeframes(b"\x10\x00" * n)
    return seconds


# ---- Feature 1: Automatic TTS Runaway Guard & Auto-Retry ----------------------------------------

def test_tts_runaway_guard_bounds_and_cjk_awareness():
    # English 25-word intro (similar to the 364.9s glitch we observed)
    en_25 = "Welcome to this quick example of Live Data Entry mode where you watch live typing option selection and spotlight callouts in action on a website."
    assert pipeline.is_anomalous_tts(en_25, 10.5) == ""
    assert "runaway" in pipeline.is_anomalous_tts(en_25, 364.9)
    assert "truncated" in pipeline.is_anomalous_tts(en_25, 0.4)

    # Japanese CJK sentence (no spaces)
    ja = "このデモでは、グーグルクラウドの最新機能と自動化された音声ナレーションをご紹介します。"
    assert subtitles.effective_word_count(ja) >= 12
    assert pipeline.is_anomalous_tts(ja, 7.5) == ""
    assert "runaway" in pipeline.is_anomalous_tts(ja, 120.0)


def test_tts_runaway_guard_retries_anomalous_audio_and_purges_bad_cache(
    isolated_env: TestClient,
    monkeypatch: pytest.MonkeyPatch,
):
    p = store.create(name="Guard Test", scenario="slides")
    text = "Welcome to this quick walkthrough of automatic runaway audio protection for Voice Demo Lab."
    calls: list[dict] = []

    def fake_flaky_synth(txt, out, voice, style, model, key=None):
        calls.append({"attempt": len(calls) + 1, "style": style})
        if len(calls) == 1:
            return _write_wav(out, 210.0)   # catastrophic runaway clip!
        if len(calls) == 2:
            return _write_wav(out, 0.2)     # truncated glitch!
        return _write_wav(out, 6.2)         # healthy 3rd attempt!

    monkeypatch.setattr(gemini, "synth", fake_flaky_synth)

    retries_seen: list[tuple[int, str]] = []
    wav, secs = pipeline.narrate(p, text, on_retry=lambda a, r: retries_seen.append((a, r)))
    assert len(calls) == 3
    assert len(retries_seen) == 2
    assert "runaway" in retries_seen[0][1]
    assert "truncated" in retries_seen[1][1]
    assert "concise steady delivery" in calls[1]["style"]
    assert 5.5 <= secs <= 7.0
    assert wav.is_file()

    # Subsequent call hits healthy cache (no extra synth calls)
    wav2, secs2 = pipeline.narrate(p, text)
    assert len(calls) == 3
    assert wav2 == wav and abs(secs2 - secs) < 0.05

    # Corrupt cached WAV with runaway duration -> guard auto-purges & re-synthesizes!
    raw_files = [f for f in store.sub(p.id, "audio").glob("*.wav") if "@" not in f.name]
    assert len(raw_files) == 1
    _write_wav(raw_files[0], 300.0)
    wav3, secs3 = pipeline.narrate(p, text)
    assert len(calls) == 4
    assert 5.5 <= secs3 <= 7.0


def test_tts_runaway_guard_fails_cleanly_after_max_retries(
    isolated_env: TestClient,
    monkeypatch: pytest.MonkeyPatch,
):
    p = store.create(name="Guard Exhaust", scenario="slides")
    text = "This sentence always triggers a runaway clip in our failure simulation test case."
    monkeypatch.setattr(gemini, "synth", lambda txt, out, *a, **kw: _write_wav(out, 400.0))

    with pytest.raises(gemini.GeminiError, match="TTS runaway/truncation guard"):
        pipeline.narrate(p, text, max_retries=2)


# ---- Feature 2: Multi-Language Dubbing & Localized Captions -------------------------------------

class _StubJob:
    def __init__(self) -> None:
        self.logs: list[str] = []

    def say(self, msg: str, pct: float | None = None) -> None:
        self.logs.append(msg)


def test_multilanguage_dubbing_and_localized_captions_end_to_end(isolated_env: TestClient):
    # 1. Supported languages endpoint & normalization
    langs = isolated_env.get("/api/languages").json()
    codes = {l["code"] for l in langs}
    assert {"en", "es", "fr", "de", "ja", "pt"}.issubset(codes)
    assert localize.normalize_language("Spanish").code == "es"
    assert localize.normalize_language("ja-JP").iso639_2 == "jpn"

    # 2. Create and approve a project
    p = isolated_env.post("/api/projects", json={"name": "Cloud Launch Dub", "scenario": "slides"}).json()
    pid = p["id"]
    put = isolated_env.put(
        f"/api/projects/{pid}/segments",
        json=[
            {
                "type": "card",
                "kicker": "GOOGLE CLOUD",
                "title": "Agent Platform Overview",
                "sub": "Build and deploy AI agents at scale",
                "narration": "Welcome to this overview of Agent Platform on Google Cloud.",
            },
            {
                "type": "card",
                "kicker": "RECAP",
                "title": "Thank you",
                "sub": "Thanks for watching.",
                "narration": "Thank you for watching this quick demo.",
            },
        ],
    )
    put.raise_for_status()
    segs = put.json()["project"]["segments"]
    isolated_env.post(f"/api/projects/{pid}/approve", json={"approved": True}).raise_for_status()

    # 3. Auto-translate into Spanish via API
    tr_es = isolated_env.post(f"/api/projects/{pid}/localizations/translate", json={"language": "es"})
    tr_es.raise_for_status()
    p_es = tr_es.json()
    assert "es" in p_es["localizations"]
    assert p_es["localizations"]["es"]["language_name"] == "Spanish"
    assert "[ES]" in p_es["localizations"]["es"]["segments"][segs[0]["id"]]["narration"]

    # 4. Save explicit Japanese localization via PUT endpoint (testing CJK captions!)
    tr_ja = isolated_env.put(
        f"/api/projects/{pid}/localizations/ja",
        json={
            "segments": [
                {
                    "segment_id": segs[0]["id"],
                    "title": "エージェントプラットフォーム概要",
                    "narration": "グーグルクラウドのエージェントプラットフォームの概要へようこそ。本番環境で安全にエージェントを構築できます。",
                },
                {
                    "segment_id": segs[1]["id"],
                    "title": "ありがとうございました",
                    "narration": "ご視聴ありがとうございました。",
                },
            ],
            "thank_you_title": "ありがとうございました",
            "thank_you_sub": "ご視聴ありがとうございました。",
        },
    )
    tr_ja.raise_for_status()

    # 5. Render Spanish dubbed MP4 and verify filename, localized captions, and ISO 639-2 subtitle metadata
    res_es = pipeline.render(_StubJob(), pid, resolution="1080p", language="es")
    assert res_es["language"] == "es"
    assert res_es["language_name"] == "Spanish"
    assert "-es-1080p-" in res_es["file"]
    mp4_es = pathlib.Path(res_es["file"])
    vtt_es = mp4_es.with_suffix(".vtt")
    assert mp4_es.is_file() and vtt_es.is_file()
    assert "[ES]" in vtt_es.read_text(encoding="utf-8")

    # Verify ffprobe sees embedded `spa` subtitle stream tag
    ffp = subprocess.run(
        ["ffprobe", "-v", "error", "-show_entries", "stream=codec_type,codec_name:stream_tags=language", "-of", "json", str(mp4_es)],
        capture_output=True, text=True, check=True,
    )
    streams = json.loads(ffp.stdout)["streams"]
    sub_s = next(s for s in streams if s["codec_type"] == "subtitle")
    assert sub_s["tags"]["language"] == "spa"

    # 6. Render Japanese dubbed MP4 and verify CJK subtitle wrapping & `jpn` metadata
    res_ja = pipeline.render(_StubJob(), pid, resolution="1080p", language="ja")
    assert res_ja["language"] == "ja"
    assert res_ja["qa"]["errors"] == []
    vtt_ja = pathlib.Path(res_ja["file"]).with_suffix(".vtt").read_text(encoding="utf-8")
    assert "エージェントプラットフォーム" in vtt_ja
    ffp_ja = subprocess.run(
        ["ffprobe", "-v", "error", "-show_entries", "stream=codec_type:stream_tags=language", "-of", "json", res_ja["file"]],
        capture_output=True, text=True, check=True,
    )
    sub_ja = next(s for s in json.loads(ffp_ja.stdout)["streams"] if s["codec_type"] == "subtitle")
    assert sub_ja["tags"]["language"] == "jpn"


# ---- Feature 3: Terminal / Code Walkthrough Mode ------------------------------------------------

def test_terminal_walkthrough_mode_live_runner_highlights_and_render(isolated_env: TestClient):
    # 1. Create standalone `scenario="terminal"` project (zero base_url / web_auth required!)
    p = isolated_env.post(
        "/api/projects",
        json={"name": "Cloud CLI Walkthrough", "scenario": "terminal", "goal": "Show live CLI deployment output."},
    ).json()
    pid = p["id"]
    assert p["scenario"] == "terminal"

    put = isolated_env.put(
        f"/api/projects/{pid}/segments",
        json=[
            {
                "type": "card",
                "kicker": "CLI DEMO",
                "title": "Deploying with Cloud CLI",
                "narration": "In this quick developer demo we run a command and inspect the live output.",
            },
            {
                "type": "terminal",
                "title": "Inspect Service Status",
                "narration": "First we run our verification command right inside the terminal.",
                "after_narration": "Look at the highlighted Service URL and READY status confirming deployment succeeded.",
                "terminal": {
                    "command": 'python3 -c \'print("Building service...\\nService URL: https://demo-api.a.run.app\\nStatus: READY")\'',
                    "lang": "bash",
                    "cwd": "~/demo-api",
                    "type_command": True,
                    "highlights": [
                        {"pattern": "Service URL:", "label": "Live HTTPS Endpoint"},
                        {"lines": [3], "label": "Service Ready"},
                    ],
                },
            },
            {
                "type": "card",
                "title": "Thank you",
                "narration": "Thanks for watching this terminal walkthrough.",
            },
        ],
    )
    put.raise_for_status()
    segs = put.json()["project"]["segments"]
    term_seg_id = segs[1]["id"]

    # 2. Run the REAL shell command via API to capture live stdout & exit code
    run_res = isolated_env.post(
        f"/api/projects/{pid}/segments/{term_seg_id}/terminal/run",
        json={"cwd": str(pathlib.Path.cwd())},
    )
    run_res.raise_for_status()
    updated_term = next(s for s in run_res.json()["segments"] if s["id"] == term_seg_id)["terminal"]
    assert updated_term["exit_code"] == 0
    assert "Service URL: https://demo-api.a.run.app" in updated_term["output"]
    assert "Status: READY" in updated_term["output"]

    # 3. Readiness is 100% green without base_url or web auth!
    isolated_env.post(f"/api/projects/{pid}/approve", json={"approved": True}).raise_for_status()
    rdy = isolated_env.get(f"/api/projects/{pid}/readiness").json()
    assert rdy["ready"] is True
    assert rdy["blockers"] == []
    assert rdy["web_capture_mode_required"] is False

    # 4. Syntax highlighters & line highlighter resolution unit check
    assert len(terminal.tokenize_command("gcloud run deploy --region us-central1 'svc'")) >= 5
    assert len(terminal.tokenize_output_line('  "status": "READY"', "json")) >= 3
    assert len(terminal.tokenize_output_line("+ added line", "diff")) == 1
    hl_groups = terminal.resolve_highlighted_lines(
        updated_term["output"].splitlines(),
        [TerminalHighlight(pattern="Service URL:", label="Live HTTPS Endpoint"), TerminalHighlight(lines=[3], label="Ready")],
    )
    assert len(hl_groups) == 2
    assert hl_groups[0][0] == {1}
    assert hl_groups[1][0] == {2}

    # 5. Render full 1080p MP4 with live command typing & highlighted output lines + verify QA!
    res = pipeline.render(_StubJob(), pid, resolution="1080p")
    mp4 = pathlib.Path(res["file"])
    assert mp4.is_file() and res["seconds"] > 10.0
    assert res["qa"]["errors"] == []
    assert len(res["qa"]["contact_sheets"]) >= 1
    assert pathlib.Path(res["qa"]["contact_sheets"][0]).is_file()
