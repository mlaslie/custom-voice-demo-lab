"""Tests for v0.14.0 Pronunciation Glossary (ENH-11) & Auto-Chapters / Thumbnail Pack (ENH-12)."""
from __future__ import annotations

import json
import pathlib
import subprocess

from fastapi.testclient import TestClient
from PIL import Image

from demolab import api, brands, config, distribution, gemini, jobs, pipeline, pronunciation, store
from demolab.models import Segment
from demolab.pronunciation import PronunciationEntry


def test_pronunciation_matching_precedence_and_non_cascading():
    global_entries = [
        PronunciationEntry(term="kubectl", spoken="kube control"),
        PronunciationEntry(term="gRPC", spoken="gee R P C"),
        PronunciationEntry(term="ADK", spoken="A D K", case_sensitive=True),
        PronunciationEntry(term="R", spoken="are", case_sensitive=True),  # must NOT cascade inside "gee R P C"
        PronunciationEntry(term="Cloud", spoken="Aurora Cloud", brand_id="brd_11111111"),
    ]
    proj_entries = [
        PronunciationEntry(term="kubectl", spoken="kube C T L"),
    ]

    resolved = pronunciation.resolve_entries(
        global_entries,
        brand_id="brd_11111111",
        project_entries=proj_entries,
    )
    spoken, matches = pronunciation.apply_pronunciations(
        "Use kubectl and gRPC on Cloud with ADK (not adk or mykubectlx).",
        resolved,
    )
    # Project overrides global for kubectl; brand applies for Cloud; ADK is case-sensitive; no cascade on R
    assert spoken == "Use kube C T L and gee R P C on Aurora Cloud with A D K (not adk or mykubectlx)."
    assert len(matches) == 4


def test_glossary_rewrites_tts_only_while_captions_stay_exact_and_mp4_embeds_chapters_and_thumb(tmp_path, monkeypatch):
    monkeypatch.setenv("DEMOLAB_FAKE_GEMINI", "1")
    monkeypatch.setenv("GEMINI_API_KEY", "test-fake-key-000000000000")
    monkeypatch.setattr(config, "HOME", tmp_path)
    monkeypatch.setattr(config, "SETTINGS", tmp_path / "settings.json")

    k = config.add_key("Test Key", "test-fake-key-000000000000")
    vp = config.VoiceProfile(name="Test Voice", key_id=k.id, voice="kore", kind="standard")
    config.mutate(lambda s: (s.profiles.append(vp), setattr(s, "active_profile", vp.id)))
    config.update(
        output_dir=str(tmp_path / "renders"),
        pronunciations=[
            PronunciationEntry(term="kubectl", spoken="kube control"),
            PronunciationEntry(term="gRPC", spoken="gee R P C"),
        ],
    )

    # Intercept gemini.synth to verify the EXACT string spoken by Gemini TTS
    spoken_texts: list[str] = []
    real_synth = gemini.synth

    def spy_synth(text, out_wav, voice, style, model, key=None):
        spoken_texts.append(text)
        return real_synth(text, out_wav, voice, style, model, key=key)

    monkeypatch.setattr(gemini, "synth", spy_synth)

    # Create a custom brand theme so the thumbnail inherits brand styling
    brand = brands.create_brand(
        "Vertex Demo Brand",
        intro_bg_color="#0F172A",
        intro_text_color="#FFFFFF",
        accent_colors=["#38BDF8", "#F472B6"],
    )

    p = store.create(
        name="gRPC & kubectl Walkthrough",
        scenario="slides",
        brand_id=brand.id,
        goal="Demonstrate gRPC routing and kubectl rollout checks.",
    )
    store.mutate(
        p.id,
        lambda q: (
            q.segments.extend([
                Segment(
                    type="card",
                    title="Intro to gRPC",
                    kicker="PLATFORM DEMO",
                    sub="Fast RPC services",
                    narration="Welcome. Today we inspect a gRPC service using kubectl.",
                ),
                Segment(
                    type="card",
                    title="Verify Rollout",
                    bullets=["Check gRPC health", "Run kubectl rollout status"],
                    narration="Run kubectl to confirm the gRPC rollout completed cleanly.",
                ),
                Segment(
                    type="card",
                    title="Thank you",
                    sub="Thanks for watching.",
                    narration="Thanks for watching.",
                ),
            ]),
            setattr(q, "script_approved", True),
        ),
    )

    res = pipeline.render(jobs.Job(id="job_v014", project_id=p.id, kind="render"), p.id, force=True)

    # 1. TTS received the spoken pronunciation rewrites!
    assert any("kube control" in t and "gee R P C" in t for t in spoken_texts), spoken_texts
    assert all("kubectl" not in t and "gRPC" not in t for t in spoken_texts), spoken_texts

    # 2. Captions (.vtt/.srt) preserved the EXACT technical spelling!
    proj = store.get(p.id)
    r0 = proj.renders[0]
    vtt_text = pathlib.Path(r0.subtitles_vtt).read_text(encoding="utf-8")
    assert "kubectl" in vtt_text and "gRPC" in vtt_text
    assert "kube control" not in vtt_text

    # 3. Embedded MP4 chapters verified via ffprobe!
    mp4 = pathlib.Path(res["file"])
    assert mp4.is_file()
    probe = subprocess.run(
        ["ffprobe", "-v", "error", "-show_chapters", "-of", "json", str(mp4)],
        capture_output=True, text=True, check=True,
    )
    mp4_chapters = json.loads(probe.stdout).get("chapters", [])
    assert len(mp4_chapters) == 3
    assert mp4_chapters[0]["tags"]["title"] == "Intro to gRPC"
    assert mp4_chapters[1]["tags"]["title"] == "Verify Rollout"
    assert mp4_chapters[2]["tags"]["title"] == "Thank you"

    # 4. Copy-ready chapters.txt & branded 1280x720 thumbnail.png generated!
    ch_file = pathlib.Path(r0.chapters_file)
    assert ch_file.is_file()
    ch_txt = ch_file.read_text(encoding="utf-8")
    assert "00:00 Intro to gRPC" in ch_txt
    assert "Verify Rollout" in ch_txt

    thumb_file = pathlib.Path(r0.thumbnail_file)
    assert thumb_file.is_file()
    with Image.open(thumb_file) as im:
        assert im.size == (1280, 720)

    # 5. API routes serve glossary, chapters, and thumbnail cleanly!
    client = TestClient(api.app, base_url="http://127.0.0.1")
    g_get = client.get("/api/pronunciations")
    assert g_get.status_code == 200
    assert len(g_get.json()["entries"]) == 2
    assert len(g_get.json()["presets"]) >= 8

    g_test = client.post("/api/pronunciations/test", json={"text": "kubectl calls gRPC"})
    assert g_test.status_code == 200
    assert g_test.json()["spoken"] == "kube control calls gee R P C"

    r_ch = client.get(f"/api/projects/{p.id}/renders/0/chapters")
    assert r_ch.status_code == 200
    assert len(r_ch.json()["chapters"]) == 3
    assert "00:00 Intro to gRPC" in r_ch.json()["text"]

    r_ch_dl = client.get(f"/api/projects/{p.id}/renders/0/chapters?download=1")
    assert r_ch_dl.status_code == 200
    assert "text/plain" in r_ch_dl.headers["content-type"]

    r_th = client.get(f"/api/projects/{p.id}/renders/0/thumbnail")
    assert r_th.status_code == 200
    assert r_th.headers["content-type"] == "image/png"
