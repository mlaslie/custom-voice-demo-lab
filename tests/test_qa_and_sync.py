from __future__ import annotations

import pathlib
import wave

from PIL import Image

from demolab import agy_browser, compose, qa, store
from demolab.models import Action, HighlightBox, Render, Segment, StepFrame


def _make_wav(path: pathlib.Path, seconds: float, sr: int = 24000) -> pathlib.Path:
    n = int(round(seconds * sr))
    path.parent.mkdir(parents=True, exist_ok=True)
    with wave.open(str(path), "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(sr)
        w.writeframes(b"\x10\x00" * n)
    return path


def _make_png(path: pathlib.Path, color: tuple[int, int, int]) -> pathlib.Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    Image.new("RGB", (640, 360), color).save(path, format="PNG")
    return path


def test_fast_forward_never_overlaps_spoken_narration_and_weights_apply(tmp_path: pathlib.Path):
    frames_dir = tmp_path / "frames"
    _make_png(frames_dir / "menu.png", (30, 60, 120))
    _make_png(frames_dir / "builder.png", (40, 100, 160))
    _make_png(frames_dir / "working.png", (90, 90, 40))
    _make_png(frames_dir / "done.png", (20, 130, 80))

    wav1 = _make_wav(tmp_path / "narr.wav", 10.0)
    wav2 = _make_wav(tmp_path / "after.wav", 5.0)

    seq = compose.StepSequence(
        seg_id="seg_sync",
        title="Create Skill",
        frames_dir=frames_dir,
        narration_clip=(wav1, 10.0),
        after_clip=(wav2, 5.0),
        frames=[
            StepFrame(file="menu.png", phase="before", caption="Quick menu", weight=0.2),
            StepFrame(file="builder.png", phase="during", caption="Walk through fields", weight=0.8),
            StepFrame(file="working.png", phase="ff", caption="Generating skill", ff_what="Drafting skill", ff_elapsed=25),
            StepFrame(file="done.png", phase="result", caption="Saved skill"),
        ],
    )

    out_mp4 = tmp_path / "out.mp4"
    timeline: dict = {}
    secs = compose.compose([seq], [], [], frames_dir, tmp_path / "work", out_mp4, width=640, height=360, timeline_out=timeline)
    assert out_mp4.is_file() and secs > 18.0

    vspans = timeline["visual_spans"]
    aspans = timeline["audio_spans"]
    assert [v["phase"] for v in vspans] == ["action", "action", "fast_forward", "result"]

    # Weighted 0.2 vs 0.8 -> second action frame gets 4x the screen time of the first
    d_menu, d_builder = vspans[0]["duration"], vspans[1]["duration"]
    assert abs((d_builder / d_menu) - 4.0) < 0.15

    # Fast-forward span MUST have zero overlap with both primary narration and after_narration
    ff_span = vspans[2]
    for a in aspans:
        ov = min(ff_span["t_end"], a["t_end"]) - max(ff_span["t_start"], a["t_start"])
        assert ov <= 0.05, f"Fast-forward overlapped audio {a}: {ov}s"


def test_single_ff_tagged_frame_splits_clean_narration_then_silent_ff_bridge(tmp_path: pathlib.Path):
    frames_dir = tmp_path / "frames"
    _make_png(frames_dir / "populated.png", (60, 80, 140))
    _make_png(frames_dir / "saved.png", (30, 140, 90))
    wav1 = _make_wav(tmp_path / "n1.wav", 6.0)
    wav2 = _make_wav(tmp_path / "n2.wav", 4.0)

    seq = compose.StepSequence(
        seg_id="seg_legacy_ff",
        title="Legacy FF Frame",
        frames_dir=frames_dir,
        narration_clip=(wav1, 6.0),
        after_clip=(wav2, 4.0),
        frames=[
            StepFrame(file="populated.png", phase="before", ff_what="Drafting skill", ff_elapsed=20),
            StepFrame(file="saved.png", phase="result"),
        ],
    )
    out_mp4 = tmp_path / "legacy.mp4"
    timeline: dict = {}
    compose.compose([seq], [], [], frames_dir, tmp_path / "work", out_mp4, width=640, height=360, timeline_out=timeline)
    phases = [v["phase"] for v in timeline["visual_spans"]]
    assert phases == ["action", "fast_forward", "result"]
    ff_span = timeline["visual_spans"][1]
    for a in timeline["audio_spans"]:
        ov = min(ff_span["t_end"], a["t_end"]) - max(ff_span["t_start"], a["t_start"])
        assert ov <= 0.05


def test_inspect_render_qa_detects_narrow_phrasing_and_builds_contact_sheet(tmp_path: pathlib.Path):
    p = store.create(name="QA Demo", scenario="website", web_capture_mode="screenshots", base_url="https://example.com")
    frames_dir = store.sub(p.id, "frames")
    f1 = _make_png(frames_dir / "b.png", (40, 70, 120))
    f2 = _make_png(frames_dir / "w.png", (80, 80, 40))
    f3 = _make_png(frames_dir / "r.png", (30, 120, 70))

    seg = Segment(
        id="seg_1",
        type="step",
        title="Share Skill",
        narration="We open the Share dialog and add a teammate.",
        after_narration="Sharing a skill never overrides permissions on any underlying Google Drive documents.",
        actions=[Action(op="click", target="Share")],
        frames=[
            StepFrame(
                file=f1.name,
                phase="before",
                caption="Share button",
                highlight=HighlightBox(x=0.72, y=0.08, w=0.16, h=0.08, label="Share dialog"),
            ),
            StepFrame(file=f2.name, phase="ff", caption="Saving share", ff_what="Updating permissions", ff_elapsed=15),
            StepFrame(
                file=f3.name,
                phase="result",
                caption="Share permissions modal",
                highlight=HighlightBox(x=0.25, y=0.22, w=0.48, h=0.44, label="Sharing permissions"),
            ),
        ],
    )
    p.segments = [seg]
    store.save(p)

    wav1 = _make_wav(tmp_path / "s1.wav", 3.5)
    wav2 = _make_wav(tmp_path / "s2.wav", 9.0)
    mp4_out = tmp_path / "qa_test.mp4"
    tl: dict = {}
    secs = compose.compose(
        [compose.StepSequence(seg_id="seg_1", title="Share Skill", frames=seg.frames, frames_dir=frames_dir, narration_clip=(wav1, 3.5), after_clip=(wav2, 9.0))],
        [], [], frames_dir, tmp_path / "work", mp4_out, width=640, height=360, timeline_out=tl,
    )
    store.mutate(
        p.id,
        lambda q: q.renders.insert(
            0, Render(file=str(mp4_out), created_at=1700000000.0, seconds=secs, segments=1, resolution="1080p", width=640, height=360)
        ),
    )

    rep = qa.inspect_render(p.id, render_index=0, timeline=tl, extract_frames=True)
    assert rep["errors"] == []
    assert any("source-agnostic" in w for w in rep["warnings"])
    assert len(rep["contact_sheets"]) == 1
    assert pathlib.Path(rep["contact_sheets"][0]).is_file()

    # Fix phrasing to generic enterprise sources -> warning disappears, then sign off QA
    def _fix_text(q):
        q.segments[0].after_narration = (
            "Sharing a skill never overrides permissions across all connected Gemini Enterprise sources, "
            "whether Google Workspace, Microsoft three sixty-five, or other source systems."
        )

    store.mutate(p.id, _fix_text)
    rep2 = qa.inspect_render(p.id, render_index=0, timeline=tl, extract_frames=False)
    assert rep2["warnings"] == []

    updated = qa.record_qa_result(p.id, status="passed", summary="Verified all spans and contact sheets.")
    assert updated.renders[0].qa_status == "passed"


def test_readiness_warns_on_unweighted_multiframe_and_missing_ff(tmp_path: pathlib.Path):
    p = store.create(name="Readiness Sync", scenario="website", base_url="https://example.com")
    p.has_login = True
    p.script_approved = True
    p.research_summary = "Verified docs"
    long_narr = " ".join(["word"] * 42)
    p.segments = [
        Segment(
            id="seg_a",
            type="step",
            title="Multi Screen Step",
            narration=long_narr,
            actions=[Action(op="wait_for", value="Done", ff=True, what="Building")],
            frames=[
                StepFrame(file="a.png", phase="before"),
                StepFrame(file="b.png", phase="during"),
                StepFrame(file="c.png", phase="during"),
                StepFrame(file="d.png", phase="result"),
            ],
        )
    ]
    res = agy_browser.check_readiness(p)
    assert any("unweighted action frames" in w for w in res["warnings"])
    assert any("declares `ff=True`" in w for w in res["warnings"])


def test_fit_1080p_upscales_non_16x9_sub_1080p_screenshots_to_full_height():
    # Regression test: 1024x640 (16:10) screenshots must upscale to 1728x1080 rather than floating at 1024x640
    src = Image.new("RGB", (1024, 640), (255, 255, 255))
    # Draw dark header bar at top (y=0..40) and bottom bar (y=600..640)
    for x in range(1024):
        for y in range(40):
            src.putpixel((x, y), (15, 23, 42))
        for y in range(600, 640):
            src.putpixel((x, y), (15, 23, 42))
    out = agy_browser._fit_1080p(src)
    assert out.size == (1920, 1080)
    # Center top (x=960, y=5) and center bottom (x=960, y=1075) must contain the upscaled dark bars, NOT white padding!
    assert out.getpixel((960, 5))[0] < 50
    assert out.getpixel((960, 1075))[0] < 50

