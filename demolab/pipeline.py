"""Render: narration (TTS, cached) -> pure-Pillow title cards -> slides + AGY browser frames -> MP4."""
from __future__ import annotations

import array
import concurrent.futures
import math
import pathlib
import re
import shutil
import subprocess
import threading
import time
import wave
from typing import NamedTuple

import httpx

from . import brands, config, distribution, gemini, localize, pronunciation, qa, sources, store, subtitles
from .cards import card_key, is_thank_you_segment, render_cards, thank_you_card
from .compose import StepSequence, Still, TerminalSequence, compose
from .models import Project, RESOLUTION_DIMS, Render, Resolution, TerminalBlock, normalize_resolution


class Voicing(NamedTuple):
    voice: str
    style: str
    model: str
    key: str
    speed: float
    auth: config.AuthTarget | None = None


def voice_for(p: Project | None = None, profile_id: str = "") -> Voicing:
    """How a project is narrated: its profile (else the active one), then the project's overrides."""
    v = config.resolve(profile_id or (p.profile_id if p else ""))
    speed = (p.speed if p and p.speed else v.profile.speed if v.profile else 1.0)
    return Voicing(
        (p and p.voice_id) or v.voice,
        (p and p.voice_style) or v.style,
        config.load().tts_model,
        v.key,
        config.clamp_speed(speed),
        v.auth,
    )


def speed_for(p: Project) -> float:
    try:
        return voice_for(p).speed
    except config.SetupNeeded:
        return config.clamp_speed(p.speed or 1.0)


def _polish_pcm(wav_path: pathlib.Path) -> None:
    """Remove isolated sub-12ms vocoder pause ticks in dead silence and apply 5ms raised-cosine edge fades."""
    with wave.open(str(wav_path), "rb") as w:
        sr = w.getframerate()
        ch = w.getnchannels()
        sw = w.getsampwidth()
        raw = w.readframes(w.getnframes())
    if ch != 1 or sw != 2:
        return
    arr = array.array("h")
    arr.frombytes(raw)
    n = len(arr)
    if n < 240:
        return

    # 1. Suppress isolated micro-ticks (<= 12ms, peak <= 2200) surrounded by >= 20ms of dead silence
    quiet_thresh = 100
    max_gap = max(12, int(sr * 0.002))      # bridge <= 2ms ringing zero-crossings within one tick
    max_tick_len = int(sr * 0.012)          # 12ms = 288 samples @ 24kHz
    guard = int(sr * 0.025)                 # 25ms silence guard on each side
    pad = max(6, int(sr * 0.0005))
    i = 0
    while i < n:
        if abs(arr[i]) <= quiet_thresh:
            i += 1
            continue
        s = i
        e = i + 1
        while e < n:
            if abs(arr[e]) > quiet_thresh:
                e += 1
            else:
                # look ahead up to max_gap for continuation of a ringing impulse
                nxt = e + 1
                while nxt < min(n, e + max_gap) and abs(arr[nxt]) <= quiet_thresh:
                    nxt += 1
                if nxt < min(n, e + max_gap) and abs(arr[nxt]) > quiet_thresh:
                    e = nxt + 1
                else:
                    break
        dur_samples = e - s
        if dur_samples <= max_tick_len:
            pk = max(abs(arr[k]) for k in range(s, e))
            if pk <= 2200:
                g_lo_s, g_lo_e = max(0, s - guard), max(0, s - pad)
                g_hi_s, g_hi_e = min(n, e + pad), min(n, e + guard)
                bands_ok = True
                has_band = False
                for bs, be in ((g_lo_s, g_lo_e), (g_hi_s, g_hi_e)):
                    if be - bs >= int(sr * 0.010):
                        has_band = True
                        b_slice = [abs(arr[k]) for k in range(bs, be)]
                        b_rms = math.sqrt(sum(float(x) * x for x in b_slice) / len(b_slice))
                        b_slice.sort()
                        b_p95 = b_slice[int(len(b_slice) * 0.95)]
                        if b_rms > 50.0 or b_p95 > 95:
                            bands_ok = False
                            break
                if has_band and bands_ok:
                    z_s, z_e = max(0, s - pad), min(n, e + pad)
                    for k in range(z_s, z_e):
                        arr[k] = 0
        i = e

    # 2. Apply 5ms raised-cosine fade-in & fade-out at clip boundaries
    fade = min(int(sr * 0.005), n // 4)
    for k in range(fade):
        gain = 0.5 * (1.0 - math.cos(math.pi * k / fade))
        arr[k] = int(round(arr[k] * gain))
        arr[-1 - k] = int(round(arr[-1 - k] * gain))

    tmp = wav_path.with_suffix(".polish.wav")
    with wave.open(str(tmp), "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(sr)
        w.writeframes(arr.tobytes())
    tmp.replace(wav_path)


def _tempo(raw: pathlib.Path, speed: float, *, clean: bool | None = None) -> pathlib.Path:
    """Repair raw TTS vocoder micro-clicks, remove dead-pause ticks, and time-stretch to `speed`."""
    do_clean = (not config.fake_gemini()) if clean is None else bool(clean)
    need_tempo = abs(speed - 1) >= 0.005
    if not do_clean and not need_tempo:
        return raw
    tag = f"c1-{speed:.2f}" if do_clean else f"{speed:.2f}"
    out = raw.with_name(f"{raw.stem}@{tag}.wav")
    if not out.exists():
        filters: list[str] = []
        if do_clean:
            filters.append("adeclick=w=55:o=75:t=1.65")
        if need_tempo:
            filters.append(f"atempo={speed}")
        tmp = out.with_suffix(".part.wav")
        subprocess.run(
            [
                "ffmpeg", "-y", "-hide_banner", "-loglevel", "error", "-i", str(raw),
                "-filter:a", ",".join(filters), "-ar", str(gemini.SR), "-ac", "1", "-c:a", "pcm_s16le",
                str(tmp),
            ],
            check=True,
        )
        if do_clean:
            _polish_pcm(tmp)
        tmp.replace(out)
    return out


TTS_MAX_RETRIES = 3


def expected_tts_bounds(text: str) -> tuple[float, float]:
    """Return `(min_sec, max_sec)` healthy raw 1.0x TTS duration bounds for `text` (CJK-aware)."""
    eff_words = subtitles.effective_word_count(text)
    if eff_words <= 0:
        return (0.1, 10.0)
    min_sec = 0.25 if eff_words < 8 else max(0.8, eff_words / 5.5)
    max_sec = max(8.0, (eff_words / 0.85) + 6.0)
    return (round(min_sec, 2), round(max_sec, 2))


def is_anomalous_tts(text: str, raw_seconds: float) -> str:
    """Return an empty string when `raw_seconds` is healthy, else a concise runaway/truncation reason."""
    if raw_seconds <= 0.05:
        return f"empty TTS clip ({raw_seconds:.2f}s)"
    min_s, max_s = expected_tts_bounds(text)
    eff_w = subtitles.effective_word_count(text)
    if raw_seconds > max_s:
        return f"runaway TTS clip ({raw_seconds:.1f}s for ~{eff_w} words; max expected {max_s:.1f}s)"
    if raw_seconds < min_s:
        return f"truncated TTS clip ({raw_seconds:.2f}s for ~{eff_w} words; min expected {min_s:.1f}s)"
    return ""


def _synth_guarded(
    text: str,
    raw: pathlib.Path,
    *,
    voice: str,
    style: str,
    model: str,
    key: config.AuthTarget | str,
    max_retries: int = TTS_MAX_RETRIES,
    on_retry=None,
) -> int:
    """Synthesize `text` into `raw` with automatic runaway/truncation detection & retry. Returns retry count."""
    if raw.exists():
        try:
            existing_secs = gemini.wav_seconds(raw)
        except Exception:
            existing_secs = 0.0
        bad = is_anomalous_tts(text, existing_secs)
        if not bad:
            return 0
        # Cached WAV is corrupted or anomalous — purge it and any tempo-derived siblings before re-synthesizing
        raw.unlink(missing_ok=True)
        for derived in raw.parent.glob(f"{raw.stem}@*.wav"):
            derived.unlink(missing_ok=True)

    attempts = max(1, int(max_retries))
    last_reason = ""
    retries_used = 0
    for attempt in range(1, attempts + 1):
        tmp = raw.with_name(f"{raw.stem}.try{attempt}.wav")
        eff_style = (
            f"{style}; concise steady delivery without long pauses"
            if (attempt > 1 and style)
            else style
        )
        try:
            secs = gemini.synth(text, tmp, voice, eff_style, model, key=key)
        except Exception:
            tmp.unlink(missing_ok=True)
            raise
        reason = is_anomalous_tts(text, secs)
        if not reason:
            tmp.replace(raw)
            return retries_used
        last_reason = reason
        tmp.unlink(missing_ok=True)
        if attempt < attempts:
            retries_used += 1
            if on_retry is not None:
                try:
                    on_retry(attempt, reason)
                except Exception:
                    pass
    raise gemini.GeminiError(
        f"TTS runaway/truncation guard rejected audio after {attempts} attempt(s): {last_reason}."
    )


def _spoken_text_for(text: str, p: Project | None = None, brand_id: str = "") -> str:
    st = config.load()
    eff_brand = brand_id
    if not eff_brand and p is not None:
        b = brands.resolve_for_project(p, st)
        eff_brand = b.id if b else ""
    elif not eff_brand:
        eff_brand = st.default_brand_id or ""
    entries = pronunciation.resolve_entries(
        st.pronunciations,
        brand_id=eff_brand,
        project_entries=p.pronunciations if p is not None else None,
    )
    spoken, _ = pronunciation.apply_pronunciations(text, entries)
    return spoken


def narrate(
    p: Project,
    text: str,
    *,
    language_name: str = "",
    max_retries: int = TTS_MAX_RETRIES,
    on_retry=None,
) -> tuple[pathlib.Path, float]:
    v = voice_for(p)
    scope = v.auth.cache_scope() if v.auth else ""
    eff_style = v.style
    if language_name and language_name.lower() != "english":
        eff_style = f"{v.style}; speak naturally in {language_name}" if v.style else f"speak naturally in {language_name}"
    spoken = _spoken_text_for(text, p)
    raw = store.sub(p.id, "audio") / f"{gemini.tts_cache_key(spoken, v.voice, eff_style, v.model, scope=scope)}.wav"
    _synth_guarded(
        spoken,
        raw,
        voice=v.voice,
        style=eff_style,
        model=v.model,
        key=v.auth or v.key,
        max_retries=max_retries,
        on_retry=on_retry,
    )
    wav = _tempo(raw, v.speed)
    return wav, gemini.wav_seconds(wav)


def preview(
    text: str,
    pid: str | None = None,
    profile_id: str = "",
    key_id: str = "",
    voice: str = "",
    style: str | None = None,
    speed: float | None = None,
    brand_id: str = "",
) -> pathlib.Path:
    """Speak text in a project's voice, a profile, or (while choosing) any voice with a saved credential."""
    proj = store.get(pid) if pid else None
    if key_id and voice:
        auth = config.auth_for_key(key_id)
        model, speed0 = config.load().tts_model, 1.0
        style = config.DEFAULT_STYLE if style is None else style
        target: config.AuthTarget | str = auth
        scope = auth.cache_scope()
    else:
        v = voice_for(proj, profile_id)
        voice, model, speed0 = v.voice, v.model, v.speed
        style = v.style if style is None else style
        target = v.auth or v.key
        scope = v.auth.cache_scope() if v.auth else ""
    spoken = _spoken_text_for(text, proj, brand_id=brand_id)
    raw = config.HOME / "previews" / f"{gemini.tts_cache_key(spoken, voice, style, model, scope=scope)}.wav"
    _synth_guarded(spoken, raw, voice=voice, style=style, model=model, key=target)
    return _tempo(raw, config.clamp_speed(speed0 if speed is None else speed))


VERIFY_TEXT = "Voice check. This voice is ready to narrate your demos."


def verify_profile(vid: str) -> config.VoiceProfile:
    """Prove a saved credential + voice pair works end to end and record the result."""
    s = config.load()
    v = s.profile(vid)
    err = ""
    try:
        auth = config.auth_for_key(v.key_id)
        voice_tok = config.resolve_voice_token(v)
        if not v.stateless:
            ids = {x["id"] for x in gemini.list_voices(auth)}
            if v.voice not in ids:
                raise gemini.GeminiError(
                    f"This credential's {auth.project_label()} has no voice {v.voice!r}. "
                    "Use a credential from the project that created the voice, or pick another voice."
                )
        wav = (
            config.HOME
            / "previews"
            / f"{gemini.tts_cache_key(VERIFY_TEXT, voice_tok, v.style, s.tts_model, scope=auth.cache_scope())}.wav"
        )
        if not wav.exists() and gemini.synth(VERIFY_TEXT, wav, voice_tok, v.style, s.tts_model, key=auth) < 0.5:
            raise gemini.GeminiError("The voice returned almost no audio.")
    except (gemini.GeminiError, config.SetupNeeded, httpx.HTTPError) as e:
        err = str(e)[:400] or e.__class__.__name__

    def record(q: config.Settings):
        prof = q.profile(vid)
        prof.verified_at, prof.verify_error = (0, err) if err else (time.time(), "")

    return config.mutate(record).profile(vid)


def _slug(s: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", s.lower()).strip("-")[:50] or "demo"


def effective_resolution(p: Project, override: str = "", st: config.Settings | None = None) -> Resolution:
    if (override or "").strip():
        return normalize_resolution(override)
    if (p.resolution or "").strip():
        return normalize_resolution(p.resolution)
    return normalize_resolution((st or config.load()).default_resolution)


def render(
    job,
    pid: str,
    force: bool = False,
    keep_build: bool = False,
    resolution: str = "",
    language: str = "",
    auto_translate: bool = False,
) -> dict:
    p = store.get(pid)
    if not p.segments:
        raise ValueError("The project has no script yet.")
    if not p.script_approved and not force:
        raise ValueError("Approve the script before rendering (or pass force).")

    base_lang = localize.normalize_language(p.language or "en")
    target_lang = localize.normalize_language(language or base_lang.code)
    if target_lang.code != base_lang.code and target_lang.code not in p.localizations:
        if auto_translate:
            job.say(f"Translating script into {target_lang.name} ({target_lang.code})", 0.01)
            p = localize.translate_project(pid, target_lang.code)
        else:
            raise ValueError(
                f"No localization saved for {target_lang.name} ({target_lang.code}). "
                "Call `localize_project` / `save_localization` first or pass `auto_translate=True`."
            )
    render_segs, lang_spec, ty_title, ty_sub = localize.localized_segments(p, target_lang.code)

    steps = [s for s in render_segs if s.type == "step"]
    terms = [s for s in render_segs if s.type == "terminal"]
    if steps:
        if not p.base_url:
            raise ValueError("The script has website steps (`step`) but the project has no `base_url`.")
        missing = [s.title or s.id for s in steps if not s.frames]
        if missing:
            raise ValueError(
                "Capture AGY browser frames (`record_step_frames`) before rendering for step(s): "
                + ", ".join(missing)
            )
    bad_slides = [
        s.title or f"segment {i + 1}"
        for i, s in enumerate(render_segs)
        if s.type == "slide" and (s.slide is None or not 0 <= s.slide < len(p.slides))
    ]
    if bad_slides:
        raise ValueError(
            "Slide index out of range for segment(s): " + ", ".join(bad_slides)
        )
    if not shutil.which("ffmpeg"):
        raise RuntimeError("ffmpeg is not installed (`brew install ffmpeg`).")

    st = config.load()
    res = effective_resolution(p, resolution, st)
    w, h = RESOLUTION_DIMS[res]
    out_root = pathlib.Path(st.output_dir).expanduser()
    vol = out_root.parts[:3] if out_root.parts[1:2] == ("Volumes",) else None
    if vol and not pathlib.Path(*vol).exists():   # don't silently write to the internal disk instead
        raise RuntimeError(f"The render folder's drive {pathlib.Path(*vol)} is not mounted.")
    build = out_root / ".build" / p.id
    shutil.rmtree(build, ignore_errors=True)
    build.mkdir(parents=True)

    # 1. narration (Gemini TTS, cached by text+voice+style+model+scope; bounded parallel synthesis + runaway guard)
    texts = [(s.id, s.narration) for s in render_segs if s.narration.strip()] + \
            [(f"{s.id}:after", s.after_narration) for s in (steps + terms) if s.after_narration.strip()]
    unique_texts = list(dict.fromkeys(t.strip() for _, t in texts))
    synth_by_text: dict[str, tuple[pathlib.Path, float]] = {}
    tts_retries = 0
    if unique_texts:
        progress_lock = threading.Lock()
        completed = 0
        total_u = len(unique_texts)
        lang_tag = f" ({lang_spec.name})" if lang_spec.code != base_lang.code else ""
        job.say(f"Narrating{lang_tag} 0/{total_u}", 0.02)

        def _on_retry(attempt: int, reason: str) -> None:
            nonlocal tts_retries
            with progress_lock:
                tts_retries += 1
            job.say(f"TTS guard retrying clip (attempt {attempt + 1}): {reason}", None)

        def _synth_one(clean_text: str) -> tuple[str, tuple[pathlib.Path, float]]:
            try:
                return clean_text, narrate(p, clean_text, language_name=lang_spec.name, on_retry=_on_retry)
            except TypeError:
                return clean_text, narrate(p, clean_text)

        workers = min(3, total_u)
        with concurrent.futures.ThreadPoolExecutor(max_workers=workers) as ex:
            futs = [ex.submit(_synth_one, txt) for txt in unique_texts]
            for fut in concurrent.futures.as_completed(futs):
                txt, clip = fut.result()
                synth_by_text[txt] = clip
                with progress_lock:
                    completed += 1
                    job.say(f"Narrating{lang_tag} {completed}/{total_u}", 0.45 * completed / total_u)
    audio: dict[str, tuple[pathlib.Path, float]] = {
        key: synth_by_text[text.strip()] for key, text in texts
    }

    # 2. title cards (pure Pillow, supersampled) + guaranteed closing Thank You slide
    job.say(f"Rendering {res.upper()} title cards", 0.50)
    active_brand = brands.resolve_for_project(p, st)
    auto_thank_you = (
        None
        if is_thank_you_segment(render_segs[-1])
        else thank_you_card(p.name, sub=ty_sub, title=ty_title)
    )
    cards: list[dict] = []
    seg_card_roles: dict[str, str] = {}
    for idx, s in enumerate(render_segs):
        if s.type != "card":
            continue
        if idx == 0:
            role = "intro"
        elif idx == len(render_segs) - 1 and is_thank_you_segment(s):
            role = "closing"
        else:
            role = "content"
        seg_card_roles[s.id] = role
        d = s.model_dump(include={"title", "kicker", "sub", "bullets"})
        d["role"] = role
        cards.append(d)
    if auto_thank_you is not None:
        cards.append(auto_thank_you)
    card_png = render_cards(cards, config.HOME / "cards", width=w, height=h, brand=active_brand) if cards else {}

    # 3. compose MP4 from cards, slides, terminal sequences, and captured AGY browser frames
    job.say(f"Composing {res.upper()} ({w}x{h}) video", 0.65)
    pieces: list[Still | StepSequence | TerminalSequence] = []
    subtitle_texts: dict[tuple[str, str], str] = {}
    slides_dir = sources.slides_for_resolution(p, width=w, height=h)
    step_frames_dir = store.sub(p.id, "frames")
    for s in render_segs:
        clip = [audio[s.id]] if s.id in audio else []
        if s.narration.strip():
            subtitle_texts[(s.id, "narration")] = s.narration.strip()
        if s.type == "card":
            role = seg_card_roles.get(s.id, "content")
            pieces.append(
                Still(
                    card_png[card_key(s.model_dump(), brand=active_brand, role=role)],
                    clip,
                    seg_id=s.id,
                    seg_type="card",
                    title=s.title,
                )
            )
        elif s.type == "slide" and s.slide is not None and s.slide < len(p.slides):
            pieces.append(Still(slides_dir / p.slides[s.slide], clip, seg_id=s.id, seg_type="slide", title=s.title))
        elif s.type == "step":
            if s.after_narration.strip():
                subtitle_texts[(s.id, "after_narration")] = s.after_narration.strip()
            pieces.append(
                StepSequence(
                    seg_id=s.id,
                    frames=s.frames,
                    frames_dir=step_frames_dir,
                    narration_clip=audio.get(s.id),
                    after_clip=audio.get(f"{s.id}:after"),
                    title=s.title,
                    web_capture_mode=p.web_capture_mode,
                )
            )
        elif s.type == "terminal":
            if s.after_narration.strip():
                subtitle_texts[(s.id, "after_narration")] = s.after_narration.strip()
            pieces.append(
                TerminalSequence(
                    seg_id=s.id,
                    terminal=s.terminal or TerminalBlock(),
                    narration_clip=audio.get(s.id),
                    after_clip=audio.get(f"{s.id}:after"),
                    title=s.title,
                )
            )
    if auto_thank_you is not None:
        pieces.append(
            Still(
                card_png[card_key(auto_thank_you, brand=active_brand, role="closing")],
                [],
                seg_id="auto_thank_you",
                seg_type="card",
                title=ty_title,
            )
        )
    lang_slug = f"-{lang_spec.code}" if lang_spec.code != base_lang.code else ""
    name = f"{_slug(p.name)}{lang_slug}-{res}-{time.strftime('%Y%m%d-%H%M%S')}.mp4"
    out = out_root / name
    vtt_out = out.with_suffix(".vtt")
    srt_out = out.with_suffix(".srt")
    timeline: dict = {}
    secs = compose(
        pieces,
        [],
        [],
        build / "frames",
        build / "work",
        out,
        width=w,
        height=h,
        timeline_out=timeline,
        subtitle_texts=subtitle_texts,
        subtitles_out=(vtt_out, srt_out),
        subtitle_lang=lang_spec.iso639_2,
        subtitle_title=lang_spec.name,
        brand=active_brand,
        video_title=p.name,
    )
    if not keep_build:
        shutil.rmtree(build, ignore_errors=True)

    # 4. Distribution Pack: copy-ready chapters.txt summary + crisp 16:9 branded thumbnail.png
    chapters_list = timeline.get("chapters") or distribution.build_chapters(timeline, total_seconds=secs)
    chapters_out = out.with_suffix(".chapters.txt")
    cites = [r_item.title for r_item in p.research] if p.research else []
    chapters_out.write_text(
        distribution.format_description(
            project_name=p.name,
            goal=p.goal,
            chapters=chapters_list,
            language_name=lang_spec.name,
            brand_name=active_brand.name if active_brand else "",
            citations=cites,
        ),
        encoding="utf-8",
    )
    first_seg = render_segs[0] if render_segs else None
    thumb_out = out.with_suffix(".thumb.png")
    distribution.render_thumbnail(
        title=(first_seg.title if first_seg and first_seg.title else p.name),
        kicker=(first_seg.kicker if first_seg and first_seg.kicker else (active_brand.name if active_brand else p.name)),
        subtitle=(first_seg.sub if first_seg and first_seg.sub else p.goal),
        duration_seconds=secs,
        brand=active_brand,
        out_path=thumb_out,
    )

    r = Render(
        file=str(out),
        created_at=time.time(),
        seconds=secs,
        segments=len(render_segs),
        resolution=res,
        width=w,
        height=h,
        language=lang_spec.code,
        language_name=lang_spec.name,
        brand_id=active_brand.id if active_brand else "",
        brand_name=active_brand.name if active_brand else "",
        subtitles_vtt=str(vtt_out) if vtt_out.is_file() else "",
        subtitles_srt=str(srt_out) if srt_out.is_file() else "",
        chapters_file=str(chapters_out) if chapters_out.is_file() else "",
        thumbnail_file=str(thumb_out) if thumb_out.is_file() else "",
        chapters=chapters_list,
    )
    store.mutate(pid, lambda q: q.renders.insert(0, r))
    job.say("Running post-render QA & building contact sheets", 0.92)
    qa_report = qa.inspect_render(pid, render_index=0, timeline=timeline, extract_frames=True)
    job.say(f"Rendered {secs / 60:.1f} min -> {out} (QA: {len(qa_report['errors'])} errors, {len(qa_report['warnings'])} warnings)", 1.0)
    return {
        "file": str(out),
        "seconds": secs,
        "resolution": res,
        "width": w,
        "height": h,
        "language": lang_spec.code,
        "language_name": lang_spec.name,
        "brand_id": active_brand.id if active_brand else "",
        "brand_name": active_brand.name if active_brand else "",
        "chapters_file": str(chapters_out) if chapters_out.is_file() else "",
        "thumbnail_file": str(thumb_out) if thumb_out.is_file() else "",
        "chapters": chapters_list,
        "tts_retries": tts_retries,
        "web_capture_mode": p.web_capture_mode,
        "qa_gate_required": True,
        "qa": {
            "qa_status": qa_report["qa_status"],
            "automated_checks_clean": qa_report["automated_checks_clean"],
            "errors": qa_report["errors"],
            "warnings": qa_report["warnings"],
            "highlight_coverage": qa_report.get("highlight_coverage", {}),
            "visual_match_summary": qa_report.get("visual_match_summary", {}),
            "span_count": qa_report["span_count"],
            "contact_sheets": qa_report["contact_sheets"],
            "next": qa_report["next"],
        },
    }
