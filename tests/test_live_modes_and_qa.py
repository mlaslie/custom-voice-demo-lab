from __future__ import annotations

import pathlib
import subprocess
import wave

import pytest
from fastapi.testclient import TestClient
from PIL import Image

from demolab import agy_browser, compose, config, mcp_server, qa, store
from demolab.api import app
from demolab.models import Action, HighlightBox, LiveEntry, Render, Segment, StepFrame, normalize_web_capture_mode


@pytest.fixture
def isolated_client(tmp_path: pathlib.Path, monkeypatch: pytest.MonkeyPatch) -> TestClient:
    monkeypatch.setenv("DEMOLAB_FAKE_GEMINI", "1")
    monkeypatch.delenv("GEMINI_API_KEY", raising=False)
    monkeypatch.setattr(config, "HOME", tmp_path)
    monkeypatch.setattr(config, "SETTINGS", tmp_path / "settings.json")
    monkeypatch.setattr(store, "ROOT", tmp_path / "projects")
    return TestClient(app, base_url="http://127.0.0.1")


def _make_wav(path: pathlib.Path, seconds: float, sr: int = 24000) -> pathlib.Path:
    n = int(round(seconds * sr))
    path.parent.mkdir(parents=True, exist_ok=True)
    with wave.open(str(path), "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(sr)
        w.writeframes(b"\x10\x00" * n)
    return path


def _make_png(path: pathlib.Path, color: tuple[int, int, int], size: tuple[int, int] = (1280, 720)) -> pathlib.Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    Image.new("RGB", size, color).save(path, format="PNG")
    return path


def _make_short_mp4(path: pathlib.Path, seconds: float = 2.0) -> pathlib.Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    subprocess.run(
        [
            "ffmpeg", "-y", "-hide_banner", "-loglevel", "error",
            "-f", "lavfi", "-i", f"testsrc2=size=640x360:rate=15:duration={seconds}",
            "-c:v", "libx264", "-pix_fmt", "yuv420p",
            str(path),
        ],
        check=True,
    )
    return path


def test_web_capture_mode_normalization_and_api_gating(isolated_client: TestClient):
    assert normalize_web_capture_mode("live_video") == "live_video"
    assert normalize_web_capture_mode("Live Data Entry") == "live_video"
    assert normalize_web_capture_mode("screenshots") == "screenshots"
    assert normalize_web_capture_mode("annotated_screenshots") == "screenshots"
    assert normalize_web_capture_mode("") == ""
    with pytest.raises(ValueError):
        normalize_web_capture_mode("invalid_mode")

    # Create website project without mode -> web_capture_mode_required is True in readiness & summary
    p_raw = isolated_client.post(
        "/api/projects",
        json={"name": "Console Mode Prompt", "scenario": "website", "base_url": "https://console.cloud.google.com"},
    ).json()
    assert p_raw["web_capture_mode"] == ""
    readiness = isolated_client.get(f"/api/projects/{p_raw['id']}/readiness").json()
    assert readiness["web_capture_mode_required"] is True
    assert any("web_capture_mode" in w for w in readiness["warnings"])

    summary = mcp_server._summary(p_raw)
    assert summary["web_capture_mode_required"] is True

    # Patch mode to live_video -> clears mode requirement
    patched = isolated_client.patch(
        f"/api/projects/{p_raw['id']}",
        json={"web_capture_mode": "live_video"},
    ).json()
    assert patched["web_capture_mode"] == "live_video"
    readiness2 = isolated_client.get(f"/api/projects/{p_raw['id']}/readiness").json()
    assert readiness2["web_capture_mode_required"] is False


def test_live_video_mode_with_live_entry_and_two_point_visual_qa(tmp_path: pathlib.Path):
    p = store.create(
        name="Live Data Entry Demo",
        scenario="website",
        web_capture_mode="live_video",
        base_url="https://console.cloud.google.com/agent-platform",
    )
    seg = Segment(
        id="seg_entry",
        type="step",
        title="Enter Prompt and Select Model",
        narration="First we type our customer support prompt into the prompt editor field and select Gemini two point five Flash.",
        after_narration="Next we review the optimized output score panel right next to the original baseline.",
        actions=[
            Action(op="fill", target="Prompt editor", value="Summarize customer tickets in 3 bullets"),
            Action(op="click", target="Optimize button"),
        ],
    )
    p.segments = [seg]
    store.save(p)

    shot_in = _make_png(tmp_path / "input.png", (32, 48, 86))
    shot_out = _make_png(tmp_path / "output.png", (24, 96, 72))

    # record_step_frames auto-propagates highlight from live_entry.target_box when omitted
    p = agy_browser.record_step_frames(
        p.id,
        seg.id,
        [
            {
                "path": str(shot_in),
                "phase": "before",
                "caption": "Prompt editor input",
                "live_entry": {
                    "kind": "type",
                    "text": "Summarize customer tickets in 3 bullets",
                    "target_box": {"x": 0.12, "y": 0.25, "w": 0.55, "h": 0.20, "label": "Prompt editor"},
                },
            },
            {
                "path": str(shot_out),
                "phase": "result",
                "caption": "Optimized output score panel",
                "highlight": {"x": 0.52, "y": 0.24, "w": 0.42, "h": 0.42, "label": "Optimized output"},
            },
        ],
    )
    step = p.segments[0]
    assert step.frames[0].highlight is not None
    assert step.frames[0].highlight.label == "Prompt editor"
    assert step.frames[0].live_entry is not None
    assert step.frames[0].live_entry.kind == "type"

    wav1 = _make_wav(tmp_path / "n1.wav", 8.5)
    wav2 = _make_wav(tmp_path / "n2.wav", 6.5)
    mp4_out = tmp_path / "live_entry.mp4"
    tl: dict = {}
    secs = compose.compose(
        [
            compose.StepSequence(
                seg_id=step.id,
                title=step.title,
                frames=step.frames,
                frames_dir=store.sub(p.id, "frames"),
                narration_clip=(wav1, 8.5),
                after_clip=(wav2, 6.5),
                web_capture_mode="live_video",
            )
        ],
        [], [], store.sub(p.id, "frames"), tmp_path / "work", mp4_out, width=640, height=360, timeline_out=tl,
    )
    assert mp4_out.is_file() and secs > 8.0
    assert tl["visual_spans"][0]["has_live_motion"] is True
    assert tl["visual_spans"][0]["live_entry_kind"] == "type"
    assert tl["visual_spans"][0]["has_highlight"] is True

    store.mutate(
        p.id,
        lambda q: q.renders.insert(
            0, Render(file=str(mp4_out), created_at=1700001000.0, seconds=secs, segments=1, resolution="1080p", width=640, height=360)
        ),
    )
    rep = qa.inspect_render(p.id, render_index=0, timeline=tl, extract_frames=True)
    assert rep["errors"] == []
    assert rep["warnings"] == []
    assert rep["highlight_coverage"] == {"highlighted": 2, "total": 2, "percent": 100.0}
    assert rep["visual_match_summary"]["live_motion_spans"] == 1
    assert rep["visual_match_summary"]["unmatched_spans"] == 0
    # Live motion span extracts BOTH midpoint and settled frames for visual QA!
    assert rep["spans"][0].get("extracted_frame_late")
    assert pathlib.Path(rep["spans"][0]["extracted_frame_late_path"]).is_file()
    assert len(rep["contact_sheets"]) == 1
    assert pathlib.Path(rep["contact_sheets"][0]).is_file()


def test_live_video_mode_ingests_and_composes_mp4_clip_with_highlight(tmp_path: pathlib.Path):
    p = store.create(
        name="Clip Demo",
        scenario="website",
        web_capture_mode="live_video",
        base_url="https://example.com/app",
    )
    seg = Segment(
        id="seg_clip",
        type="step",
        title="Select Region Dropdown",
        narration="We select the us central region option from the live deployment dropdown.",
        actions=[Action(op="click", target="Region dropdown")],
    )
    p.segments = [seg]
    store.save(p)

    clip_src = _make_short_mp4(tmp_path / "region_select.mp4", seconds=1.8)
    # No PNG path supplied — record_step_frames auto-extracts poster PNG from the clip!
    p = agy_browser.record_step_frames(
        p.id,
        seg.id,
        [
            {
                "clip_path": str(clip_src),
                "phase": "during",
                "caption": "Region dropdown selection",
                "highlight": {"x": 0.20, "y": 0.30, "w": 0.35, "h": 0.14, "label": "Region dropdown"},
            }
        ],
    )
    sf = p.segments[0].frames[0]
    frames_dir = store.sub(p.id, "frames")
    assert sf.clip.endswith(".mp4")
    assert (frames_dir / sf.clip).is_file()
    assert (frames_dir / sf.file).is_file()

    wav = _make_wav(tmp_path / "clip_narr.wav", 3.2)
    mp4_out = tmp_path / "clip_out.mp4"
    tl: dict = {}
    compose.compose(
        [
            compose.StepSequence(
                seg_id=seg.id,
                title=seg.title,
                frames=p.segments[0].frames,
                frames_dir=frames_dir,
                narration_clip=(wav, 3.2),
                web_capture_mode="live_video",
            )
        ],
        [], [], frames_dir, tmp_path / "work", mp4_out, width=640, height=360, timeline_out=tl,
    )
    assert mp4_out.is_file()
    assert tl["visual_spans"][0]["has_live_motion"] is True
    assert tl["visual_spans"][0]["live_entry_kind"] == "clip"
    assert tl["visual_spans"][0]["has_highlight"] is True


def test_live_video_mode_builds_real_clip_from_clip_frames(tmp_path: pathlib.Path):
    p = store.create(
        name="Real Live Typing Clip Demo",
        scenario="website",
        web_capture_mode="live_video",
        base_url="https://www.wikipedia.org/",
    )
    seg = Segment(
        id="seg_real_type",
        type="step",
        title="Type Query Live",
        narration="We type Google Cloud Platform character by character directly into the live search input box.",
        actions=[Action(op="fill", target="Search Input", value="Google Cloud Platform")],
    )
    p.segments = [seg]
    store.save(p)

    burst_paths = [
        str(_make_png(tmp_path / f"key_{i:02d}.png", (20 + i * 20, 60 + i * 10, 140)))
        for i in range(6)
    ]
    p = agy_browser.record_step_frames(
        p.id,
        seg.id,
        [
            {
                "clip_frames": burst_paths,
                "clip_fps": 8,
                "phase": "during",
                "caption": "Live character-by-character typing in search box",
                "highlight": {"x": 0.33, "y": 0.58, "w": 0.28, "h": 0.06, "label": "Search Input"},
            }
        ],
    )
    sf = p.segments[0].frames[0]
    frames_dir = store.sub(p.id, "frames")
    assert sf.clip.endswith(".mp4")
    assert (frames_dir / sf.clip).is_file()
    assert (frames_dir / sf.file).is_file()

    wav = _make_wav(tmp_path / "real_type.wav", 6.5)
    mp4_out = tmp_path / "real_type_out.mp4"
    tl: dict = {}
    secs = compose.compose(
        [
            compose.StepSequence(
                seg_id=seg.id,
                title=seg.title,
                frames=p.segments[0].frames,
                frames_dir=frames_dir,
                narration_clip=(wav, 6.5),
                web_capture_mode="live_video",
            )
        ],
        [], [], frames_dir, tmp_path / "work", mp4_out, width=640, height=360, timeline_out=tl,
    )
    assert mp4_out.is_file() and secs > 6.5
    assert tl["visual_spans"][0]["has_live_motion"] is True
    assert tl["visual_spans"][0]["live_entry_kind"] == "clip"
    assert tl["visual_spans"][0]["has_highlight"] is True

    store.mutate(
        p.id,
        lambda q: q.renders.insert(
            0, Render(file=str(mp4_out), created_at=1700003000.0, seconds=secs, segments=1, resolution="1080p", width=640, height=360)
        ),
    )
    rep = qa.inspect_render(p.id, render_index=0, timeline=tl, extract_frames=True)
    assert rep["errors"] == []
    assert rep["warnings"] == []
    assert rep["highlight_coverage"] == {"highlighted": 1, "total": 1, "percent": 100.0}
    assert rep["spans"][0].get("extracted_frame_late")


def test_post_render_qa_flags_missing_highlights_mismatches_and_static_live_mode(tmp_path: pathlib.Path):
    p = store.create(
        name="QA Catch Demo",
        scenario="website",
        web_capture_mode="live_video",
        base_url="https://example.com",
    )
    frames_dir = store.sub(p.id, "frames")
    f1 = _make_png(frames_dir / "a.png", (40, 40, 90))
    f2 = _make_png(frames_dir / "b.png", (90, 40, 40))

    seg = Segment(
        id="seg_bad",
        type="step",
        title="Configure Billing",
        narration="We configure budget alerts and monthly spending thresholds for our production environment.",
        after_narration="The dashboard displays zero active security vulnerabilities across all container images.",
        actions=[Action(op="fill", target="Budget threshold", value="500")],
        frames=[
            # Missing highlight AND static in live_video mode
            StepFrame(file=f1.name, phase="before", caption="Budget screen"),
            # Has highlight, but completely mismatched label vs after_narration AND oversized (>88%)
            StepFrame(
                file=f2.name,
                phase="result",
                caption="Footer links",
                highlight=HighlightBox(x=0.01, y=0.01, w=0.98, h=0.95, label="Privacy Policy"),
            ),
        ],
    )
    p.segments = [seg]
    store.save(p)

    # Readiness should flag both missing highlight and static-only live_video
    rdy = agy_browser.check_readiness(p)
    assert len(rdy["missing_highlights"]) == 1
    assert any("lack a `highlight` box" in w for w in rdy["warnings"])
    assert any("live_video" in w for w in rdy["warnings"])

    wav1 = _make_wav(tmp_path / "w1.wav", 4.0)
    wav2 = _make_wav(tmp_path / "w2.wav", 4.0)
    mp4_out = tmp_path / "bad.mp4"
    tl: dict = {}
    secs = compose.compose(
        [
            compose.StepSequence(
                seg_id=seg.id,
                title=seg.title,
                frames=seg.frames,
                frames_dir=frames_dir,
                narration_clip=(wav1, 4.0),
                after_clip=(wav2, 4.0),
                web_capture_mode="live_video",
            )
        ],
        [], [], frames_dir, tmp_path / "work", mp4_out, width=640, height=360, timeline_out=tl,
    )
    store.mutate(
        p.id,
        lambda q: q.renders.insert(
            0, Render(file=str(mp4_out), created_at=1700002000.0, seconds=secs, segments=1, resolution="1080p", width=640, height=360)
        ),
    )

    rep = qa.inspect_render(p.id, render_index=0, timeline=tl, extract_frames=False)
    assert rep["qa_gate_required"] is True
    assert rep["highlight_coverage"] == {"highlighted": 1, "total": 2, "percent": 50.0}
    assert any("Missing highlight" in w for w in rep["warnings"])
    assert any("Oversized highlight" in w for w in rep["warnings"])
    assert any("Possible visual-narration mismatch" in w for w in rep["warnings"])
    assert any("rendered without live data-entry motion" in w for w in rep["warnings"])

    # Verify MCP _job helper enforces qa_gate_required on completed render jobs until QA passes
    job_payload = {
        "id": "job_1",
        "kind": "render",
        "state": "done",
        "message": "Done",
        "result": {"file": str(mp4_out), "qa": {"qa_status": "pending", "next": "Check sheets"}},
        "error": "",
        "log": [],
    }
    wrapped = mcp_server._job(job_payload)
    assert wrapped["qa_gate_required"] is True
