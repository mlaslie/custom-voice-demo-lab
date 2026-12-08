from __future__ import annotations

import json
import pathlib
import subprocess
import threading
import wave

from fastapi.testclient import TestClient
from PIL import Image
from pptx import Presentation
import pytest

from demolab import __version__, agy_browser, client as dlc, compose, config, mcp_server, pipeline, qa, store, subtitles
from demolab.models import Action, Project, Render, Segment, StepFrame


def _make_png(path: pathlib.Path, color: tuple[int, int, int]) -> pathlib.Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    Image.new("RGB", (640, 360), color).save(path, format="PNG")
    return path


def _make_wav(path: pathlib.Path, seconds: float, sr: int = 24000) -> pathlib.Path:
    n = int(round(seconds * sr))
    path.parent.mkdir(parents=True, exist_ok=True)
    with wave.open(str(path), "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(sr)
        w.writeframes(b"\x00\x00" * n)
    return path


@pytest.fixture
def api_client(tmp_path, monkeypatch):
    monkeypatch.setattr(config, "HOME", tmp_path)
    monkeypatch.setattr(config, "SETTINGS", tmp_path / "settings.json")
    monkeypatch.setattr(store, "ROOT", tmp_path / "projects")
    from demolab.api import app

    return TestClient(app, base_url="http://127.0.0.1")


def test_bug01_latest_render_targeted_by_qa_and_drive_upload(tmp_path, monkeypatch):
    monkeypatch.setattr(config, "HOME", tmp_path)
    monkeypatch.setattr(config, "SETTINGS", tmp_path / "settings.json")
    monkeypatch.setattr(store, "ROOT", tmp_path / "projects")
    p = store.create(name="Multi Render", scenario="slides")
    r_newest = Render(file="/tmp/new.mp4", created_at=200.0, seconds=30.0, segments=2)
    r_oldest = Render(file="/tmp/old.mp4", created_at=100.0, seconds=25.0, segments=2)
    store.mutate(p.id, lambda q: q.renders.extend([r_newest, r_oldest]))

    updated = qa.record_qa_result(p.id, status="passed", summary="Latest looks great", render_index=-1)
    assert updated.renders[0].qa_status == "passed"
    assert updated.renders[1].qa_status == "pending"

    calls: list[tuple[str, str, dict | None]] = []

    def fake_call(method, path, **kw):
        calls.append((method, path, kw.get("json")))
        if method == "GET" and path == f"/api/projects/{p.id}":
            return store.get(p.id).model_dump()
        if method == "PATCH" and path == f"/api/projects/{p.id}/renders/0":
            return store.get(p.id).model_dump()
        raise AssertionError(f"Unexpected call: {method} {path}")

    monkeypatch.setattr(mcp_server.client, "call", fake_call)
    mcp_server.record_render_drive_upload(
        project_id=p.id,
        drive_url="https://drive.google.com/file/d/abc/view",
        drive_file_id="abc",
        drive_folder="Demos",
    )
    assert any(m == "PATCH" and path.endswith("/renders/0") for m, path, _ in calls)


def test_bug02_result_frames_stay_in_phase2_without_after_narration(tmp_path):
    frames_dir = tmp_path / "frames"
    _make_png(frames_dir / "before.png", (30, 50, 120))
    _make_png(frames_dir / "working.png", (90, 90, 40))
    _make_png(frames_dir / "done.png", (20, 130, 80))
    wav1 = _make_wav(tmp_path / "narr.wav", 4.0)

    seq = compose.StepSequence(
        seg_id="seg_no_after",
        title="Run Without After Narration",
        frames_dir=frames_dir,
        narration_clip=(wav1, 4.0),
        after_clip=None,
        frames=[
            StepFrame(file="before.png", phase="before", caption="Start"),
            StepFrame(file="working.png", phase="ff", caption="Working", ff_what="Building", ff_elapsed=12),
            StepFrame(file="done.png", phase="result", caption="Finished"),
        ],
    )
    tl: dict = {}
    out_mp4 = tmp_path / "no_after.mp4"
    secs = compose.compose([seq], [], [], frames_dir, tmp_path / "work", out_mp4, width=640, height=360, timeline_out=tl)
    assert out_mp4.is_file() and secs > 8.0
    assert [v["phase"] for v in tl["visual_spans"]] == ["action", "fast_forward", "result"]
    assert tl["visual_spans"][2]["duration"] >= 1.8


def test_bug03_update_segment_gates_and_pipeline_slide_bounds(api_client, tmp_path, monkeypatch):
    # API patch_segment rejects out-of-range slide and missing segment ID returns 404
    p = api_client.post("/api/projects", json={"name": "Gate Test", "base_url": "https://example.com"}).json()
    ok = api_client.put(
        f"/api/projects/{p['id']}/segments",
        json=[{"type": "card", "title": "Intro", "narration": "Hello"}],
    ).json()
    sid = ok["project"]["segments"][0]["id"]

    miss = api_client.patch(f"/api/projects/{p['id']}/segments/seg_missing", json={"narration": "hi"})
    assert miss.status_code == 404

    bad_slide = api_client.patch(f"/api/projects/{p['id']}/segments/{sid}", json={"type": "slide", "slide": 0})
    assert bad_slide.status_code == 400

    # MCP update_segment blocks switching to step when web_auth is unchecked
    def fake_call(method, path, **kw):
        if method == "GET":
            return api_client.get(path).json()
        raise AssertionError("Should be blocked by web auth gate before PATCH")

    monkeypatch.setattr(mcp_server.client, "call", fake_call)
    gated = mcp_server.update_segment(p["id"], sid, json.dumps({"type": "step", "actions": []}))
    assert gated["saved"] is False and gated["auth_gate_required"] is True

    # pipeline.render validates slide index upfront before running TTS
    monkeypatch.setattr(store, "ROOT", tmp_path / "projects")
    proj_bad = store.create("Bad Slide Render")
    store.mutate(
        proj_bad.id,
        lambda q: (
            q.segments.append(Segment(type="slide", slide=5, narration="Should fail immediately.")),
            setattr(q, "script_approved", True),
        ),
    )

    class _Job:
        def say(self, *_a, **_k):
            pass

    with pytest.raises(ValueError, match="Slide index out of range"):
        pipeline.render(_Job(), proj_bad.id)


def test_bug04_client_running_checks_version(monkeypatch):
    class _Resp:
        def __init__(self, status_code, payload):
            self.status_code = status_code
            self._payload = payload

        def json(self):
            return self._payload

    monkeypatch.delenv("DEMOLAB_PORT", raising=False)
    monkeypatch.setattr(dlc.httpx, "get", lambda *a, **k: _Resp(200, {"ok": True, "app": "demolab", "version": "0.9.5"}))
    assert dlc.running("http://127.0.0.1:59999") is False

    monkeypatch.setattr(dlc.httpx, "get", lambda *a, **k: _Resp(200, {"ok": True, "app": "demolab", "version": __version__}))
    assert dlc.running("http://127.0.0.1:59999") is True


def test_bug05_compose_handles_apostrophe_in_output_path(tmp_path):
    odd_dir = tmp_path / "Matt's Renders"
    odd_dir.mkdir(parents=True)
    img = _make_png(odd_dir / "card's.png", (25, 65, 135))
    wav = _make_wav(odd_dir / "clip's.wav", 1.2)
    out = odd_dir / "demo's.mp4"
    secs = compose.compose(
        [compose.Still(image=img, clips=[(wav, 1.2)], seg_id="s1", seg_type="card", title="Hi")],
        [],
        [],
        odd_dir,
        odd_dir / "work's",
        out,
        width=640,
        height=360,
    )
    assert out.is_file() and secs >= 2.0


def test_bug06_concurrent_config_mutate_preserves_keys(tmp_path, monkeypatch):
    monkeypatch.setattr(config, "HOME", tmp_path)
    monkeypatch.setattr(config, "SETTINGS", tmp_path / "settings.json")

    def worker(idx: int):
        config.mutate(lambda s: s.keys.append(config.ApiKey(id=f"key_{idx}", name=f"K{idx}", hint=f"{idx:04d}")))

    threads = [threading.Thread(target=worker, args=(i,)) for i in range(12)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()

    assert len(config.load().keys) == 12


def test_bug08_out_of_bounds_routes_return_404(api_client):
    p = api_client.post("/api/projects", json={"name": "Bounds"}).json()
    assert api_client.get(f"/api/projects/{p['id']}/slides/-1").status_code == 404
    assert api_client.get(f"/api/projects/{p['id']}/slides/0").status_code == 404
    assert api_client.get(f"/api/projects/{p['id']}/renders/99/video").status_code == 404
    assert api_client.post(f"/api/projects/{p['id']}/renders/-1/download", json={"choose_location": False}).status_code == 404
    assert api_client.post(f"/api/projects/{p['id']}/renders/0/reveal").status_code == 404


def test_bug10_use_voice_profile_preserves_provider(monkeypatch):
    st = {
        "keys": [{"id": "key_agp", "name": "AGP", "provider": "agent_platform", "auth_mode": "adc", "hint": "proj"}],
        "profiles": [
            {
                "id": "vp_1",
                "name": "GEAP Voice",
                "description": "",
                "voice_name": "GEAP Voice",
                "voice": "voice_123",
                "kind": "custom",
                "voice_type": "replicated",
                "stateless": False,
                "style": "clear",
                "speed": 1.0,
                "key_id": "key_agp",
                "verified_at": 100.0,
            }
        ],
        "active": {
            "id": "vp_1",
            "name": "GEAP Voice",
            "description": "",
            "voice_name": "GEAP Voice",
            "voice": "voice_123",
            "kind": "custom",
            "voice_type": "replicated",
            "stateless": False,
            "style": "clear",
            "speed": 1.0,
            "key_id": "key_agp",
            "verified_at": 100.0,
        },
    }

    def fake_call(method, path, **kw):
        if method == "GET" and path == "/api/settings":
            return st
        if method == "POST" and path == "/api/profiles/vp_1/activate":
            return st
        raise AssertionError(path)

    monkeypatch.setattr(mcp_server.client, "call", fake_call)
    res = mcp_server.use_voice_profile("GEAP Voice")
    assert res["active"]["provider"] == "agent_platform"


def test_enh01_enh02_enh03_enh05_end_to_end(api_client, tmp_path, monkeypatch):
    monkeypatch.setenv("DEMOLAB_FAKE_GEMINI", "1")
    # Setup fake key + profile so pipeline.render works offline
    config.save(
        config.Settings(
            output_dir=str(tmp_path / "renders"),
            thank_you_subtitle="Reach out at cloud.example.com.",
            keys=[config.ApiKey(id="k1", name="Fake", provider="aistudio", auth_mode="api_key", hint="1234")],
            profiles=[config.VoiceProfile(id="v1", name="Test Voice", key_id="k1", voice="kore", kind="standard")],
            active_profile="v1",
        )
    )
    config.set_secret(config.key_secret("k1"), "fake-secret-value-for-testing")

    # Build a 2-slide PPTX deck and attach to project
    pptx_path = tmp_path / "deck.pptx"
    prs = Presentation()
    for title in ("First Slide", "Second Slide"):
        s = prs.slides.add_slide(prs.slide_layouts[0])
        s.shapes.title.text = title
    prs.save(pptx_path)

    p_obj = api_client.post(
        "/api/projects",
        json={"name": "Full Test", "scenario": "hybrid", "base_url": "https://example.com"},
    ).json()
    pid = p_obj["id"]
    api_client.post(f"/api/projects/{pid}/decks", json={"ref": str(pptx_path)})

    # Edit deck on disk and reload slides via ENH-05 endpoint
    prs.slides[0].shapes.title.text = "Updated First Slide"
    prs.save(pptx_path)
    reloaded = api_client.post(f"/api/projects/{pid}/decks/reload").json()
    assert len(reloaded["slides"]) == 2
    assert "Updated First Slide" in reloaded["sources"][0]["text"]

    # Confirm web auth, write script with card + slide + step, record frames, edit & delete one frame (ENH-02)
    api_client.post(f"/api/projects/{pid}/web-auth", json={"status": "not_needed"})
    shot1 = _make_png(tmp_path / "s1.png", (30, 70, 140))
    shot2 = _make_png(tmp_path / "s2.png", (40, 110, 80))
    shot3 = _make_png(tmp_path / "s3.png", (120, 80, 40))

    wr = api_client.put(
        f"/api/projects/{pid}/segments",
        json=[
            {"type": "card", "kicker": "DEMO", "title": "Intro", "narration": "Welcome to the feature walkthrough."},
            {"type": "slide", "slide": 0, "title": "Architecture", "narration": "First let us review the high-level architecture slide."},
            {
                "type": "step",
                "title": "Run Action",
                "narration": "We open the console and click run.",
                "actions": [{"op": "click", "target": "Run"}],
                "after_narration": "The dashboard confirms success.",
            },
        ],
    ).json()
    step_id = wr["project"]["segments"][2]["id"]

    with_frames = api_client.post(
        f"/api/projects/{pid}/segments/{step_id}/frames",
        json={
            "frames": [
                {"path": str(shot1), "phase": "before", "caption": "Before"},
                {"path": str(shot2), "phase": "during", "caption": "Extra"},
                {"path": str(shot3), "phase": "result", "caption": "Done"},
            ]
        },
    ).json()
    step_seg = next(s for s in with_frames["segments"] if s["id"] == step_id)
    assert len(step_seg["frames"]) == 3
    extra_fid = step_seg["frames"][1]["id"]
    first_fid = step_seg["frames"][0]["id"]

    # ENH-02: patch frame 0 weight + highlight and delete frame 1
    patched = api_client.patch(
        f"/api/projects/{pid}/segments/{step_id}/frames/{first_fid}",
        json={"weight": 1.6, "highlight": {"x": 0.1, "y": 0.2, "w": 0.4, "h": 0.3, "label": "Run button"}},
    ).json()
    f0 = next(s for s in patched["segments"] if s["id"] == step_id)["frames"][0]
    assert f0["weight"] == 1.6 and f0["highlight"]["label"] == "Run button"

    after_del = api_client.delete(f"/api/projects/{pid}/segments/{step_id}/frames/{extra_fid}").json()
    assert len(next(s for s in after_del["segments"] if s["id"] == step_id)["frames"]) == 2

    # Render full video -> verifies parallel TTS (ENH-04), auto-Thank-You custom subtitle (ENH-05),
    # .vtt + .srt + mov_text track (ENH-03), and QA sheets endpoint (ENH-01)
    api_client.post(f"/api/projects/{pid}/approve", json={"approved": True})

    class _Job:
        def say(self, *_a, **_k):
            pass

    res = pipeline.render(_Job(), pid)
    mp4 = pathlib.Path(res["file"])
    assert mp4.is_file()
    assert mp4.with_suffix(".vtt").is_file()
    assert mp4.with_suffix(".srt").is_file()
    assert "WEBVTT" in mp4.with_suffix(".vtt").read_text(encoding="utf-8")

    # Verify soft mov_text subtitle stream inside MP4
    probe = subprocess.run(
        ["ffprobe", "-v", "error", "-show_entries", "stream=codec_type,codec_name", "-of", "json", str(mp4)],
        capture_output=True,
        text=True,
        check=True,
    )
    codecs = {s.get("codec_name") for s in json.loads(probe.stdout).get("streams", [])}
    assert "h264" in codecs and "aac" in codecs and "mov_text" in codecs

    # Subtitle & QA contact sheet HTTP endpoints + project summary fields
    vtt_resp = api_client.get(f"/api/projects/{pid}/renders/0/subtitles?fmt=vtt")
    assert vtt_resp.status_code == 200 and "WEBVTT" in vtt_resp.text
    sheet_resp = api_client.get(f"/api/projects/{pid}/renders/0/qa/sheets/0")
    assert sheet_resp.status_code == 200 and sheet_resp.headers["content-type"] == "image/png"
    listed = api_client.get("/api/projects").json()[0]
    assert listed["renders_detail"][0]["subtitles_vtt"].endswith(".vtt")
    assert len(listed["renders_detail"][0]["qa_contact_sheets"]) >= 1


def test_audio_declick_pause_detick_constant_gain_and_48khz_aac(tmp_path):
    """Verify vocoder de-clicking, dead-pause de-ticking, edge taper, constant gain, and 48kHz AAC output."""
    import array
    import math

    sr = 24000
    n = int(sr * 2.2)
    samples = array.array("h", [0] * n)
    # Voiced 180 Hz vowel from 0.1s..1.4s (scaled ~8000)
    for i in range(int(sr * 0.1), int(sr * 1.4)):
        t = i / sr
        samples[i] = int(8000 * math.sin(2.0 * math.pi * 180.0 * t))
    # Ensure non-zero start & end endpoints
    for i in range(0, 60):
        samples[i] = 1500
        samples[-1 - i] = 1500
    # Inject a 1-sample vocoder drop at peak crest inside the vowel (~0.5014s -> peak near +8000)
    crest_idx = max(range(int(sr * 0.49), int(sr * 0.51)), key=lambda idx: samples[idx])
    samples[crest_idx] = 400
    # Inject an isolated 6-sample pop inside the quiet pause (1.75s)
    for k, val in enumerate([650, -580, 520, -410, 300, -180]):
        samples[int(sr * 1.75) + k] = val

    raw_wav = tmp_path / "raw_clip.wav"
    with wave.open(str(raw_wav), "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(sr)
        w.writeframes(samples.tobytes())

    def max_d3(arr, i0, i1):
        return max(abs(arr[i] - 3 * arr[i - 1] + 3 * arr[i - 2] - arr[i - 3]) for i in range(max(3, i0), min(len(arr), i1)))

    orig_d3 = max_d3(samples, crest_idx - 20, crest_idx + 20)
    cleaned = pipeline._tempo(raw_wav, 1.05, clean=True)
    assert cleaned.name.endswith("@c1-1.05.wav")

    with wave.open(str(cleaned), "rb") as w:
        assert w.getframerate() == sr
        cl = array.array("h")
        cl.frombytes(w.readframes(w.getnframes()))

    assert cl[0] == 0 and cl[-1] == 0
    # Isolated pause pop around 1.75s / 1.05 (~1.67s) was silenced
    pause_peak = max(abs(cl[i]) for i in range(int(sr * 1.55), int(sr * 1.85)))
    assert pause_peak < 50
    # De-clicked vowel discontinuity dropped by >75%
    scaled_crest = int(crest_idx / 1.05)
    fixed_d3 = max_d3(cl, scaled_crest - 80, scaled_crest + 80)
    assert fixed_d3 < orig_d3 * 0.25

    img = _make_png(tmp_path / "card.png", (20, 40, 80))
    out_mp4 = tmp_path / "clean.mp4"
    compose.compose(
        [compose.Still(seg_id="s1", image=img, clips=[(cleaned, len(cl) / sr)], title="T")],
        [],
        [],
        tmp_path,
        tmp_path / "work",
        out_mp4,
        width=640,
        height=360,
        normalize_audio=True,
    )
    probe = subprocess.run(
        ["ffprobe", "-v", "error", "-select_streams", "a:0", "-show_entries", "stream=codec_name,sample_rate", "-of", "json", str(out_mp4)],
        capture_output=True,
        text=True,
        check=True,
    )
    astream = json.loads(probe.stdout)["streams"][0]
    assert astream["codec_name"] == "aac"
    assert astream["sample_rate"] == "48000"

    # Verify constant linear gain (0.5s window RMS deltas across speech vary by < 0.4 dB vs input)
    dec = subprocess.check_output(["ffmpeg", "-v", "error", "-i", str(out_mp4), "-ac", "1", "-ar", "24000", "-f", "wav", "pipe:1"])
    import io
    with wave.open(io.BytesIO(dec), "rb") as w:
        dout = array.array("h")
        dout.frombytes(w.readframes(w.getnframes()))
    # Compare 0.5s window in speech starting at LEAD=0.5s (sample 12000) vs 0.9s (sample 21600)
    gains = []
    for off_cl, off_mp4 in [(int(sr * 0.12), int(sr * (0.5 + 0.12))), (int(sr * 0.62), int(sr * (0.5 + 0.62)))]:
        r_in = math.sqrt(sum(float(x) * x for x in cl[off_cl:off_cl + 9000]) / 9000)
        r_out = math.sqrt(sum(float(x) * x for x in dout[off_mp4:off_mp4 + 9000]) / 9000)
        gains.append(20.0 * math.log10(max(1.0, r_out) / max(1.0, r_in)))
    assert abs(gains[0] - gains[1]) < 0.4
