import pytest
from fastapi.testclient import TestClient

from demolab import config, script, store
from demolab.models import Project

GOOD = [
    {"type": "card", "kicker": "DEMO", "title": "Policy editor", "narration": "Here is the policy editor."},
    {"type": "slide", "slide": 1, "narration": "The second slide shows the architecture."},
    {"type": "step", "title": "Open it", "narration": "We open the editor.",
     "actions": [{"op": "goto", "value": "/policies"}, {"op": "click", "selector": "role=button[name=\"New\"]"}],
     "after_narration": "The editor is open."},
    {"type": "card", "title": "Recap", "bullets": ["One", "Two"], "narration": "That is the editor."},
]


def project(**kw) -> Project:
    return Project(**{"name": "t", "slides": ["a.png", "b.png"], "base_url": "http://localhost:9", **kw})


def test_good_script_passes():
    segs, errors, warnings = script.validate(GOOD, project())
    assert errors == [] and warnings == [] and [s.type for s in segs] == ["card", "slide", "step", "card"]
    assert 5 < script.seconds(segs) < 30


def test_errors_and_warnings_name_the_segment():
    bad = [
        {"type": "slide", "slide": 7, "narration": "x"},
        {"type": "step", "narration": "Go to https://example.com", "actions": [{"op": "click"}]},
        {"type": "banner", "narration": "x"},
        {"type": "card", "narration": "**bold** text"},
    ]
    segs, errors, warnings = script.validate(bad, project(base_url=""))
    joined = "\n".join(errors)
    assert "segment 1 (slide): slide must be 0 to 1" in joined
    assert "web steps need the project's base_url" in joined and "a click action needs a selector" in joined
    assert "segment 3: type" in joined
    assert any("contains a URL" in w for w in warnings) and any("markdown" in w for w in warnings)
    assert any("opens with an intro card" in w for w in warnings)


def test_no_slides_says_how_to_attach():
    _, errors, _ = script.validate([{"type": "slide", "slide": 0, "narration": "x"}], Project(name="t"))
    assert "attach the deck with start_demo" in errors[0]


@pytest.fixture
def client(tmp_path, monkeypatch):
    monkeypatch.setattr(config, "HOME", tmp_path)
    monkeypatch.setattr(config, "SETTINGS", tmp_path / "settings.json")
    monkeypatch.setattr(store, "ROOT", tmp_path / "projects")
    from demolab.api import app
    return TestClient(app, base_url="http://127.0.0.1")


def test_write_script_through_the_api(client):
    p = client.post("/api/projects", json={"name": "Demo", "brief": "We reviewed the editor.",
                                           "base_url": "http://localhost:9"}).json()
    assert p["brief"] == "We reviewed the editor."
    r = client.put(f"/api/projects/{p['id']}/segments", json=[GOOD[1]])
    assert r.status_code == 400 and "has no slides" in r.json()["detail"]["errors"][0]
    assert client.get(f"/api/projects/{p['id']}").json()["segments"] == []      # nothing saved
    ok = client.put(f"/api/projects/{p['id']}/segments", json=[GOOD[0], GOOD[2], GOOD[3]]).json()
    assert ok["warnings"] == [] and len(ok["project"]["segments"]) == 3 and not ok["project"]["script_approved"]


def test_thank_you_card_detection_and_auto_append(tmp_path, monkeypatch):
    from demolab import cards, pipeline
    from demolab.models import Segment

    assert cards.is_thank_you_segment(Segment(type="card", title="Thank you", narration="Thanks."))
    assert cards.is_thank_you_segment(Segment(type="card", kicker="THANKS FOR WATCHING", title="See you soon"))
    assert cards.is_thank_you_segment(Segment(type="slide", slide=0, title="Thank You!"))
    assert not cards.is_thank_you_segment(Segment(type="card", title="Key Takeaways", narration="Recap"))
    assert not cards.is_thank_you_segment(Segment(type="step", title="Thank you page", narration="Verify"))

    ty = cards.thank_you_card("Introducing CellGemma")
    assert ty["title"] == "Thank you" and ty["kicker"] == "Introducing CellGemma"
    img = cards.render_card_image(ty)
    assert img.size == (1920, 1080)

    monkeypatch.setattr(config, "HOME", tmp_path)
    monkeypatch.setattr(config, "SETTINGS", tmp_path / "settings.json")
    monkeypatch.setattr(store, "ROOT", tmp_path / "projects")
    out_dir = tmp_path / "renders"
    out_dir.mkdir()
    config.save(config.Settings(output_dir=str(out_dir)))

    captured_pieces = []

    def fake_narrate(_p, _text):
        wav = tmp_path / "clip.wav"
        wav.write_bytes(b"RIFF")
        return wav, 1.5

    def fake_compose(pieces, *_args, **_kwargs):
        captured_pieces.clear()
        captured_pieces.extend(pieces)
        return 10.0

    monkeypatch.setattr(pipeline, "narrate", fake_narrate)
    monkeypatch.setattr(pipeline, "compose", fake_compose)
    monkeypatch.setattr(pipeline.shutil, "which", lambda _cmd: "/usr/bin/ffmpeg")

    class _Job:
        def say(self, *_a, **_k):
            pass

    # 1. Project without a Thank You card gets one appended automatically
    p1 = store.create("CellGemma Demo")
    store.mutate(
        p1.id,
        lambda q: (
            q.segments.extend([
                Segment(type="card", kicker="DEMO", title="Intro", narration="Welcome."),
                Segment(type="card", title="Recap", bullets=["Point 1"], narration="All done."),
            ]),
            setattr(q, "script_approved", True),
        ),
    )
    pipeline.render(_Job(), p1.id)
    assert len(captured_pieces) == 3
    assert captured_pieces[-1].clips == []
    assert cards.card_key(cards.thank_you_card("CellGemma Demo")) in captured_pieces[-1].image.name

    # 2. Project that already ends with a Thank You card does NOT duplicate it
    p2 = store.create("Already Thanked")
    store.mutate(
        p2.id,
        lambda q: (
            q.segments.extend([
                Segment(type="card", kicker="DEMO", title="Intro", narration="Welcome."),
                Segment(type="card", title="Thank you", sub="Thanks for watching.", narration="Thank you."),
            ]),
            setattr(q, "script_approved", True),
        ),
    )
    pipeline.render(_Job(), p2.id)
    assert len(captured_pieces) == 2
    assert len(captured_pieces[-1].clips) == 1
