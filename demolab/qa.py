"""Post-render Video QA engine: stream verification, audio-to-visual sync audit, and MP4 contact sheets.

Every rendered MP4 is audited before being presented to the user:
  1. Container & stream verification (`ffprobe` video dimensions, codecs, audio presence, duration match).
  2. Exact timeline alignment: maps spoken narration words onto every visual span (`still`, `action`,
     `fast_forward`, `result`) and checks for fast-forward speech collisions, duplicate result/FF images,
     unweighted multi-frame drift risks, flash frames, and narrow single-vendor source permission claims.
  3. True MP4 midpoint frame extraction (`ffmpeg`) composed into numbered QA Contact Sheet PNGs so the
     agent visually inspects what is on screen alongside the exact words spoken during each window.
"""
from __future__ import annotations

import hashlib
import json
import math
import pathlib
import re
import subprocess
import time

from PIL import Image, ImageDraw

from . import localize, store, subtitles
from .compose import FONTS_B, FONTS_R, _font
from .models import Project

_NARROW_SOURCE_ACL_RE = re.compile(
    r"\b(?:underlying\s+google\s+drive\s+(?:documents|files)|"
    r"google\s+drive\s+(?:and|or)\s+sharepoint\s+(?:files|documents|permissions|access))\b",
    re.I,
)
_BROAD_SOURCE_CUE_RE = re.compile(
    r"\b(?:all\s+(?:connected\s+)?(?:gemini\s+enterprise\s+)?sources|connected\s+sources|"
    r"microsoft\s+(?:365|three\s+sixty[- ]five)|o365|source\s+systems?)\b",
    re.I,
)


_STOPWORDS = {
    "the", "and", "for", "with", "that", "this", "from", "into", "your", "our", "are", "was", "were",
    "have", "has", "had", "not", "but", "you", "can", "will", "all", "one", "two", "now", "here",
    "then", "just", "next", "lets", "let", "see", "show", "shows", "showing", "click", "select",
    "open", "opens", "type", "enter", "using", "used", "over", "under", "about", "there", "their",
    "they", "them", "what", "when", "where", "which", "while", "how", "more", "most", "also", "very",
    "make", "makes", "take", "gives", "give", "back", "right", "left", "screen", "page", "step",
}


def _content_tokens(text: str) -> set[str]:
    toks = re.findall(r"[a-z0-9]{3,}", (text or "").lower())
    return {t for t in toks if t not in _STOPWORDS}


def _fmt_ts(sec: float) -> str:
    sec = max(0.0, float(sec))
    m = int(sec // 60)
    s = sec - m * 60
    return f"{m:02d}:{s:04.1f}"


def _file_sha1(path: str) -> str:
    p = pathlib.Path(path)
    if not p.is_file():
        return ""
    h = hashlib.sha1()
    with p.open("rb") as f:
        for chunk in iter(lambda: f.read(65536), b""):
            h.update(chunk)
    return h.hexdigest()


def probe_mp4(mp4_path: pathlib.Path) -> dict:
    """Inspect rendered MP4 streams and container duration via ffprobe."""
    if not mp4_path.is_file():
        return {"ok": False, "error": f"MP4 file not found: {mp4_path}"}
    try:
        proc = subprocess.run(
            [
                "ffprobe", "-v", "error",
                "-show_entries", "format=duration,size:stream=codec_type,codec_name,width,height,duration,sample_rate",
                "-of", "json",
                str(mp4_path),
            ],
            capture_output=True,
            text=True,
            check=True,
            timeout=20,
        )
        raw = json.loads(proc.stdout or "{}")
    except Exception as exc:
        return {"ok": False, "error": f"ffprobe failed: {exc}"}

    streams = raw.get("streams") or []
    fmt = raw.get("format") or {}
    v_stream = next((s for s in streams if s.get("codec_type") == "video"), None)
    a_stream = next((s for s in streams if s.get("codec_type") == "audio"), None)
    sub_stream = next((s for s in streams if s.get("codec_type") == "subtitle"), None)
    dur = float(fmt.get("duration") or (v_stream or {}).get("duration") or 0.0)
    size_bytes = int(fmt.get("size") or mp4_path.stat().st_size)
    sr_raw = (a_stream or {}).get("sample_rate")
    audio_sr = int(sr_raw) if sr_raw and str(sr_raw).isdigit() else 0
    return {
        "ok": bool(v_stream and a_stream and dur > 0.5 and size_bytes > 1024),
        "duration": round(dur, 3),
        "size_bytes": size_bytes,
        "has_video": v_stream is not None,
        "has_audio": a_stream is not None,
        "has_subtitles": sub_stream is not None,
        "video_codec": (v_stream or {}).get("codec_name", ""),
        "audio_codec": (a_stream or {}).get("codec_name", ""),
        "audio_sample_rate": audio_sr,
        "subtitle_codec": (sub_stream or {}).get("codec_name", ""),
        "width": int((v_stream or {}).get("width") or 0),
        "height": int((v_stream or {}).get("height") or 0),
    }


def _words_in_window(text: str, a0: float, a1: float, w0: float, w1: float) -> str:
    """Estimate the substring of `text` spoken during `[w0, w1]` within audio clip `[a0, a1]`."""
    words = text.strip().split()
    if not words or a1 <= a0:
        return ""
    ov0, ov1 = max(a0, w0), min(a1, w1)
    if ov1 - ov0 <= 0.08:
        return ""
    dur = a1 - a0
    i0 = max(0, min(len(words), int(math.floor(((ov0 - a0) / dur) * len(words)))))
    i1 = max(i0 + 1, min(len(words), int(math.ceil(((ov1 - a0) / dur) * len(words)))))
    return " ".join(words[i0:i1])


def _wrap_lines(draw: ImageDraw.ImageDraw, text: str, font, max_w: int, max_lines: int) -> list[str]:
    words = (text or "").strip().split()
    if not words:
        return ["(silent)"]
    lines: list[str] = []
    cur = ""
    for w in words:
        cand = f"{cur} {w}".strip() if cur else w
        if draw.textlength(cand, font=font) <= max_w:
            cur = cand
        elif draw.textlength(w, font=font) <= max_w:
            if cur:
                lines.append(cur)
                if len(lines) >= max_lines:
                    cur = w
                    break
            cur = w
        else:
            if cur:
                lines.append(cur)
                cur = ""
                if len(lines) >= max_lines:
                    break
            piece = ""
            for ch in w:
                if piece and draw.textlength(piece + ch, font=font) > max_w:
                    lines.append(piece)
                    piece = ch
                    if len(lines) >= max_lines:
                        break
                else:
                    piece += ch
            cur = piece
            if len(lines) >= max_lines:
                break
    if len(lines) < max_lines and cur:
        lines.append(cur)
    elif len(lines) == max_lines and cur and lines[-1] != cur:
        while lines[-1] and draw.textlength(lines[-1] + "…", font=font) > max_w:
            lines[-1] = lines[-1][:-1].rstrip()
        lines[-1] = lines[-1] + "…"
    return lines or ["(silent)"]


def _extract_frame(mp4_path: pathlib.Path, timestamp: float, out_png: pathlib.Path) -> bool:
    try:
        subprocess.run(
            [
                "ffmpeg", "-y", "-hide_banner", "-loglevel", "error",
                "-ss", f"{max(0.05, timestamp):.3f}",
                "-i", str(mp4_path),
                "-frames:v", "1",
                "-vf", "scale=960:540:flags=lanczos",
                str(out_png),
            ],
            check=True,
            timeout=20,
        )
        return out_png.is_file()
    except Exception:
        return False


def _build_contact_sheets(
    spans: list[dict],
    shots_dir: pathlib.Path,
    qa_dir: pathlib.Path,
    prefix: str,
) -> list[str]:
    """Compose 2x3 high-legibility QA contact sheets showing actual MP4 frames + highlight/live badges + spoken words."""
    if not spans:
        return []
    # Expand live-motion spans that captured a second settled sample so both the live action and end state are inspected.
    tiles: list[dict] = []
    for sp in spans:
        tiles.append({**sp, "_tile_shot": sp.get("extracted_frame", ""), "_tile_tag": ""})
        if sp.get("extracted_frame_late"):
            tiles.append({**sp, "_tile_shot": sp["extracted_frame_late"], "_tile_tag": "SETTLED"})

    cols, rows = 2, 3
    per_sheet = cols * rows
    sheet_w = 1920
    pad_x, pad_y = 32, 24
    header_h = 68
    cell_w = (sheet_w - pad_x * (cols + 1)) // cols      # 912
    thumb_w, thumb_h = 888, 500
    cell_h = thumb_h + 168
    sheet_h = header_h + pad_y * (rows + 1) + rows * cell_h

    f_hdr = _font(FONTS_B, 28)
    f_badge = _font(FONTS_B, 17)
    f_pill = _font(FONTS_B, 14)
    f_cap = _font(FONTS_B, 17)
    f_spk = _font(FONTS_R, 16)

    phase_colors = {
        "still": (51, 65, 85),
        "action": (26, 115, 232),
        "fast_forward": (217, 119, 6),
        "result": (13, 148, 136),
    }

    total_sheets = int(math.ceil(len(tiles) / per_sheet))
    out_paths: list[str] = []

    for s_idx in range(total_sheets):
        chunk = tiles[s_idx * per_sheet:(s_idx + 1) * per_sheet]
        canvas = Image.new("RGB", (sheet_w, sheet_h), (15, 23, 42))
        d = ImageDraw.Draw(canvas)
        d.text(
            (pad_x, 20),
            f"Voice Demo Lab Post-Render Visual QA  ·  Sheet {s_idx + 1}/{total_sheets}  "
            f"(Tiles {s_idx * per_sheet + 1}–{s_idx * per_sheet + len(chunk)} of {len(tiles)})",
            font=f_hdr,
            fill=(248, 250, 252),
        )

        for k, sp in enumerate(chunk):
            r_i, c_i = divmod(k, cols)
            x0 = pad_x + c_i * (cell_w + pad_x)
            y0 = header_h + pad_y + r_i * (cell_h + pad_y)
            d.rounded_rectangle([x0, y0, x0 + cell_w, y0 + cell_h], radius=14, fill=(30, 41, 59), outline=(71, 85, 105), width=2)

            phase = sp.get("phase", "still")
            p_col = phase_colors.get(phase, (51, 65, 85))
            tag_suffix = f" · {sp['_tile_tag']}" if sp.get("_tile_tag") else ""
            badge_txt = f"#{sp['span_index']:02d}  {sp['time_range']} ({sp['duration']:.1f}s)  ·  {phase.upper()}{tag_suffix}"
            d.rounded_rectangle([x0 + 12, y0 + 10, x0 + cell_w - 12, y0 + 40], radius=8, fill=p_col)
            d.text((x0 + 22, y0 + 14), badge_txt[:54], font=f_badge, fill=(255, 255, 255))

            # Right-aligned visual QA status pills (Highlight & Live Motion)
            px_right = x0 + cell_w - 18
            if sp.get("segment_type") == "step" and phase in ("action", "result"):
                has_hl = bool(sp.get("has_highlight"))
                hl_lbl = (sp.get("highlight_label") or "Box").strip()[:20]
                hl_txt = f"HL: {hl_lbl}" if has_hl else "NO HIGHLIGHT"
                hl_bg = (22, 163, 74) if has_hl else (220, 38, 38)
                pw = int(d.textlength(hl_txt, font=f_pill)) + 16
                d.rounded_rectangle([px_right - pw, y0 + 14, px_right, y0 + 36], radius=6, fill=hl_bg)
                d.text((px_right - pw + 8, y0 + 17), hl_txt, font=f_pill, fill=(255, 255, 255))
                px_right -= pw + 8

            if sp.get("has_live_motion"):
                lm_kind = str(sp.get("live_entry_kind") or "live").upper()
                lm_txt = f"LIVE:{lm_kind}"
                pw = int(d.textlength(lm_txt, font=f_pill)) + 16
                d.rounded_rectangle([px_right - pw, y0 + 14, px_right, y0 + 36], radius=6, fill=(124, 58, 237))
                d.text((px_right - pw + 8, y0 + 17), lm_txt, font=f_pill, fill=(255, 255, 255))

            shot_file = shots_dir / sp["_tile_shot"]
            if shot_file.is_file():
                with Image.open(shot_file) as tim:
                    thumb = tim.convert("RGB").resize((thumb_w, thumb_h), Image.LANCZOS)
                canvas.paste(thumb, (x0 + 12, y0 + 46))

            cap_line = f"{sp.get('title') or sp.get('segment_type', '')}: {sp.get('caption') or ''}".strip(": ")
            f_cap_eff = _font(FONTS_B, 17, text=cap_line)
            cap_wrapped = _wrap_lines(d, cap_line, f_cap_eff, thumb_w, 1)[0]
            d.text((x0 + 12, y0 + 552), cap_wrapped, font=f_cap_eff, fill=(147, 197, 253))

            expected = sp.get("expected_on_screen") or []
            if expected:
                exp_txt = "Verify on screen: " + " · ".join(expected)
                f_exp_eff = _font(FONTS_B, 14, text=exp_txt)
                exp_line = _wrap_lines(d, exp_txt, f_exp_eff, thumb_w, 1)[0]
                d.text((x0 + 12, y0 + 575), exp_line, font=f_exp_eff, fill=(134, 239, 172))
                spk_y = y0 + 596
            else:
                spk_y = y0 + 576

            spk = sp.get("spoken_during") or "(silent)"
            f_spk_eff = _font(FONTS_R, 16, text=spk)
            spk_lines = _wrap_lines(d, f"Spoken: {spk}", f_spk_eff, thumb_w, 3)
            for li, line in enumerate(spk_lines):
                d.text((x0 + 12, spk_y + li * 21), line, font=f_spk_eff, fill=(226, 232, 240))

        sheet_path = qa_dir / f"{prefix}_sheet_{s_idx + 1:02d}.png"
        canvas.save(sheet_path, format="PNG", optimize=True)
        out_paths.append(str(sheet_path))

    return out_paths


def inspect_render(
    pid: str,
    render_index: int = 0,
    timeline: dict | None = None,
    extract_frames: bool = True,
) -> dict:
    """Audit a rendered MP4 for stream integrity, visual-audio sync, fast-forward placement, and phrasing."""
    p = store.get(pid)
    if not p.renders:
        raise ValueError(f"Project {pid} has no renders to inspect.")
    if render_index < 0:
        render_index = 0
    if render_index >= len(p.renders):
        raise ValueError(f"render_index {render_index} out of range (total renders: {len(p.renders)}).")

    r = p.renders[render_index]
    mp4_path = pathlib.Path(r.file)
    qa_dir = store.sub(pid, "qa")
    stamp = int(r.created_at or time.time())
    prefix = f"render_{stamp}"
    shots_dir = qa_dir / f"{prefix}_frames"
    shots_dir.mkdir(parents=True, exist_ok=True)

    if timeline is None and r.qa_timeline_file:
        tl_path = pathlib.Path(r.qa_timeline_file)
        if tl_path.is_file():
            timeline = json.loads(tl_path.read_text(encoding="utf-8"))
    if timeline is None:
        timeline = {"visual_spans": [], "audio_spans": [], "total_seconds": r.seconds}

    tl_file = qa_dir / f"{prefix}_timeline.json"
    tl_file.write_text(json.dumps(timeline, indent=2), encoding="utf-8")

    probe = probe_mp4(mp4_path)
    errors: list[str] = []
    warnings: list[str] = []

    if not probe.get("ok"):
        errors.append(probe.get("error") or "MP4 stream verification failed.")
    else:
        if probe["width"] != r.width or probe["height"] != r.height:
            errors.append(
                f"Resolution mismatch: expected {r.width}x{r.height}, got {probe['width']}x{probe['height']}."
            )
        if probe.get("audio_sample_rate") and probe["audio_sample_rate"] != 48000:
            warnings.append(
                f"Audio sample rate is {probe['audio_sample_rate']} Hz (expected 48000 Hz clean AAC)."
            )
        tl_secs = float(timeline.get("total_seconds") or r.seconds or 0.0)
        if tl_secs > 0 and abs(probe["duration"] - tl_secs) > 1.5:
            warnings.append(
                f"MP4 duration ({probe['duration']:.1f}s) differs from composed timeline ({tl_secs:.1f}s)."
            )

    render_lang = (r.language or p.language or "en").strip().lower()
    if render_lang != (p.language or "en").strip().lower() and render_lang in p.localizations:
        active_segs, _, _, _ = localize.localized_segments(p, render_lang)
    else:
        active_segs = list(p.segments)
    seg_map = {s.id: s for s in active_segs}
    audio_spans = timeline.get("audio_spans") or []
    visual_spans = timeline.get("visual_spans") or []

    # Enrich audio spans with text & WPM checks (CJK-aware)
    enriched_audio: list[dict] = []
    for a in audio_spans:
        seg = seg_map.get(a.get("segment_id", ""))
        txt = ""
        if seg is not None:
            txt = seg.after_narration if a.get("kind") == "after_narration" else seg.narration
        wc = subtitles.effective_word_count(txt)
        dur = max(0.01, float(a.get("duration") or 0.0))
        wpm = round((wc / dur) * 60.0) if wc else 0
        if wc >= 10 and (wpm < 85 or wpm > 215):
            warnings.append(
                f"Segment '{seg.title if seg else a.get('segment_id')}' ({a.get('kind')}): "
                f"unusual speaking rate ({wpm} WPM over {dur:.1f}s)."
            )
        if txt and _NARROW_SOURCE_ACL_RE.search(txt) and not _BROAD_SOURCE_CUE_RE.search(txt):
            warnings.append(
                f"Segment '{seg.title if seg else a.get('segment_id')}' ({a.get('kind')}): "
                "mentions source permissions narrowly for Google Drive/SharePoint only — prefer source-agnostic "
                "phrasing covering all connected enterprise sources (e.g. Google Workspace, Microsoft 365, and connectors)."
            )
        enriched_audio.append({**a, "text": txt, "word_count": wc, "wpm": wpm})

    # Pre-compute result image hashes per segment to detect duplicate FF/result screenshots
    res_hashes: dict[str, set[str]] = {}
    for vs in visual_spans:
        if vs.get("phase") == "result" and vs.get("source_file"):
            h = _file_sha1(vs["source_file"])
            if h:
                res_hashes.setdefault(vs.get("segment_id", ""), set()).add(h)

    # Group action/result spans per segment to detect unweighted multi-frame drift risks
    spans_by_seg_phase: dict[tuple[str, str], list[dict]] = {}
    for vs in visual_spans:
        spans_by_seg_phase.setdefault((vs.get("segment_id", ""), vs.get("phase", "")), []).append(vs)

    for (sid, ph), group in spans_by_seg_phase.items():
        if ph in ("action", "result") and len(group) >= 3:
            total_d = sum(float(x.get("duration") or 0.0) for x in group)
            weights = {round(float(x.get("weight") or 1.0), 2) for x in group}
            if len(weights) == 1 and total_d >= 20.0:
                seg = seg_map.get(sid)
                warnings.append(
                    f"Segment '{seg.title if seg else sid}' ({ph}): {len(group)} frames share uniform weight=1.0 "
                    f"across {total_d:.1f}s — verify on the contact sheet that every screen transition matches "
                    "the exact spoken sentence, or set per-frame `weight` / split into separate `step` beats."
                )

    # Check declared `ff=True` actions vs rendered `fast_forward` spans
    ff_seg_ids = {vs.get("segment_id", "") for vs in visual_spans if vs.get("phase") == "fast_forward"}
    for s in p.segments:
        if s.type != "step":
            continue
        declares_ff = any(a.ff for a in s.actions)
        has_ff_span = s.id in ff_seg_ids
        if declares_ff and not has_ff_span:
            warnings.append(
                f"Step '{s.title or s.id}' declares `ff=True` in actions, but no fast-forward frame (`ff_what` / `phase='ff'`) was rendered."
            )

    # Enrich visual spans, verify highlights & live-entry coverage, check content alignment, and extract MP4 frames
    frame_lookup = {
        (s.id, f.id): f
        for s in p.segments
        if s.type == "step"
        for f in s.frames
    }
    aligned_spans: list[dict] = []
    narrated_step_spans = 0
    highlighted_step_spans = 0
    checked_match_spans = 0
    matched_content_spans = 0
    live_motion_spans = 0
    step_has_live_motion: dict[str, bool] = {}

    for idx, vs in enumerate(visual_spans, start=1):
        v0 = float(vs.get("t_start") or 0.0)
        v1 = float(vs.get("t_end") or 0.0)
        dur = max(0.0, v1 - v0)
        phase = vs.get("phase") or "still"
        sid = vs.get("segment_id") or ""
        seg = seg_map.get(sid)
        sf_obj = frame_lookup.get((sid, vs.get("frame_id") or ""))

        has_highlight = bool(vs.get("has_highlight")) if "has_highlight" in vs else bool(sf_obj and sf_obj.highlight)
        highlight_label = str(vs.get("highlight_label") or (sf_obj.highlight.label if sf_obj and sf_obj.highlight else "")).strip()
        highlight_box = vs.get("highlight_box")
        if highlight_box is None and sf_obj and sf_obj.highlight is not None:
            nx, ny, nw, nh = sf_obj.highlight.normalized(r.width, r.height)
            highlight_box = {"x": round(nx, 3), "y": round(ny, 3), "w": round(nw, 3), "h": round(nh, 3)}
        has_live_motion = bool(vs.get("has_live_motion")) if "has_live_motion" in vs else bool(
            sf_obj and (sf_obj.clip or sf_obj.live_entry is not None)
        )
        live_entry_kind = str(vs.get("live_entry_kind") or (sf_obj.live_entry.kind if sf_obj and sf_obj.live_entry else "")).strip()
        live_entry_text = str(
            vs.get("live_entry_text")
            or ((sf_obj.live_entry.text or sf_obj.live_entry.option) if sf_obj and sf_obj.live_entry else "")
        ).strip()
        if has_live_motion:
            live_motion_spans += 1
            if sid:
                step_has_live_motion[sid] = True

        spoken_parts: list[str] = []
        speech_overlap_sec = 0.0
        for a in enriched_audio:
            a0, a1 = float(a["t_start"]), float(a["t_end"])
            ov = min(v1, a1) - max(v0, a0)
            if ov > 0.08:
                speech_overlap_sec += ov
                snippet = _words_in_window(a["text"], a0, a1, v0, v1)
                if snippet:
                    spoken_parts.append(snippet)

        spoken_text = " ".join(spoken_parts).strip()

        # Build explicit on-screen expectations checklist for visual QA review
        expected_on_screen: list[str] = []
        if highlight_label:
            expected_on_screen.append(f"Highlight '{highlight_label}'")
        elif has_highlight:
            expected_on_screen.append("Highlighted UI region")
        if live_entry_text:
            expected_on_screen.append(f"Live {live_entry_kind or 'entry'}: '{live_entry_text[:48]}'")
        if seg is not None and seg.type == "step" and phase == "action":
            for act in seg.actions[:2]:
                act_desc = (act.label or act.target or act.value or "").strip()
                if act_desc and act.op in ("click", "fill", "highlight", "verify"):
                    expected_on_screen.append(f"{act.op}: {act_desc[:40]}")

        if phase == "fast_forward" and speech_overlap_sec > 0.20:
            errors.append(
                f"Fast-forward overlap error at {_fmt_ts(v0)}–{_fmt_ts(v1)} ('{vs.get('title')}'): "
                f"fast-forward banner overlaps {speech_overlap_sec:.1f}s of spoken narration."
            )
        if phase == "fast_forward" and vs.get("source_file"):
            fh = _file_sha1(vs["source_file"])
            if fh and fh in res_hashes.get(sid, set()):
                warnings.append(
                    f"Fast-forward frame at {_fmt_ts(v0)}–{_fmt_ts(v1)} ('{vs.get('title')}') uses the identical "
                    "screenshot as the completed `result` frame — use an in-progress/loading frame instead."
                )
        is_rapid_burst = live_entry_kind == "burst" and dur >= 0.35
        if dur < 1.8 and phase != "fast_forward" and not is_rapid_burst:
            warnings.append(
                f"Flash frame warning at {_fmt_ts(v0)}–{_fmt_ts(v1)} ('{vs.get('title')}' · {phase}): "
                f"on screen for only {dur:.2f}s."
            )

        # Mandatory highlight & spoken-to-visual match audit on narrated live step spans
        content_match_ok: bool | None = None
        if vs.get("segment_type") == "step" and phase in ("action", "result") and speech_overlap_sec >= 1.5:
            narrated_step_spans += 1
            if has_highlight:
                highlighted_step_spans += 1
                if highlight_box and (float(highlight_box.get("w", 0)) * float(highlight_box.get("h", 0)) > 0.88):
                    warnings.append(
                        f"Oversized highlight at {_fmt_ts(v0)}–{_fmt_ts(v1)} ('{vs.get('title')}' · {phase}): "
                        "highlight box covers >88% of the screen — tighten it around the specific option or output."
                    )
            else:
                warnings.append(
                    f"Missing highlight at {_fmt_ts(v0)}–{_fmt_ts(v1)} ('{vs.get('title')}' · {phase}): "
                    "narrated live website step has no `highlight` box — highlight the specific option, input, or output the narrator describes."
                )

            # Check keyword overlap between spoken narration and on-screen visual labels/actions
            visual_meta_text = " ".join(
                filter(
                    None,
                    [
                        highlight_label,
                        vs.get("caption", ""),
                        vs.get("title", ""),
                        live_entry_text,
                        " ".join(f"{a.target} {a.value} {a.label}" for a in (seg.actions if seg else [])),
                    ],
                )
            )
            spk_tokens = _content_tokens(spoken_text)
            vis_tokens = _content_tokens(visual_meta_text)
            if len(spk_tokens) >= 4 and len(vis_tokens) >= 1:
                checked_match_spans += 1
                overlap = spk_tokens & vis_tokens
                content_match_ok = len(overlap) > 0
                if content_match_ok:
                    matched_content_spans += 1
                else:
                    warnings.append(
                        f"Possible visual-narration mismatch at {_fmt_ts(v0)}–{_fmt_ts(v1)} ('{vs.get('title')}' · {phase}): "
                        f"visual labels ({highlight_label or vs.get('caption') or 'none'}) share no key terms with spoken narration — "
                        "verify on the QA contact sheet that what is spoken matches the highlighted element on screen."
                    )

        shot_name = f"span_{idx:03d}_{phase}.png"
        late_shot_name = ""
        t_mid = v0 + dur * (0.48 if has_live_motion else 0.5)
        if extract_frames and probe.get("ok"):
            _extract_frame(mp4_path, t_mid, shots_dir / shot_name)
            if has_live_motion and dur >= 2.5:
                late_shot_name = f"span_{idx:03d}_{phase}_settled.png"
                if not _extract_frame(mp4_path, v0 + dur * 0.86, shots_dir / late_shot_name):
                    late_shot_name = ""

        aligned_spans.append(
            {
                "span_index": idx,
                "segment_id": sid,
                "segment_type": vs.get("segment_type", ""),
                "title": vs.get("title", ""),
                "phase": phase,
                "caption": vs.get("caption", ""),
                "weight": vs.get("weight", 1.0),
                "has_highlight": has_highlight,
                "highlight_label": highlight_label,
                "highlight_box": highlight_box,
                "has_live_motion": has_live_motion,
                "live_entry_kind": live_entry_kind,
                "live_entry_text": live_entry_text,
                "expected_on_screen": expected_on_screen,
                "content_match_ok": content_match_ok,
                "ff_what": vs.get("ff_what", ""),
                "t_start": v0,
                "t_end": v1,
                "duration": round(dur, 2),
                "time_range": f"{_fmt_ts(v0)}–{_fmt_ts(v1)}",
                "speech_overlap_seconds": round(speech_overlap_sec, 2),
                "spoken_during": spoken_text,
                "extracted_frame": shot_name,
                "extracted_frame_path": str(shots_dir / shot_name),
                **({"extracted_frame_late": late_shot_name, "extracted_frame_late_path": str(shots_dir / late_shot_name)} if late_shot_name else {}),
            }
        )

    # Verify live data-entry coverage when web_capture_mode == "live_video"
    if p.web_capture_mode == "live_video":
        for s in p.segments:
            if s.type != "step":
                continue
            has_interactive_action = any(a.op in ("fill", "click", "press", "hover", "scroll") for a in s.actions)
            if has_interactive_action and not step_has_live_motion.get(s.id, False):
                warnings.append(
                    f"Live Data Entry mode (`live_video`) is selected, but step '{s.title or s.id}' rendered without "
                    "live data-entry motion (`live_entry`, `clip_path`, or multi-frame `during` burst)."
                )

    highlight_coverage = {
        "highlighted": highlighted_step_spans,
        "total": narrated_step_spans,
        "percent": round(100.0 * highlighted_step_spans / narrated_step_spans, 1) if narrated_step_spans else 100.0,
    }
    visual_match_summary = {
        "checked_step_spans": checked_match_spans,
        "matched_spans": matched_content_spans,
        "unmatched_spans": max(0, checked_match_spans - matched_content_spans),
        "live_motion_spans": live_motion_spans,
    }

    contact_sheets = (
        _build_contact_sheets(aligned_spans, shots_dir, qa_dir, prefix)
        if (extract_frames and probe.get("ok") and aligned_spans)
        else []
    )

    auto_status = "failed" if errors else "pending"
    all_issues = [f"ERROR: {e}" for e in errors] + [f"WARNING: {w}" for w in warnings]

    def _save_on_render(q: Project):
        if render_index < len(q.renders):
            target = q.renders[render_index]
            if target.qa_status != "passed" or errors:
                target.qa_status = auto_status
            target.qa_issues = all_issues
            target.qa_contact_sheets = contact_sheets
            target.qa_timeline_file = str(tl_file)

    store.mutate(pid, _save_on_render)

    report = {
        "project_id": pid,
        "render_index": render_index,
        "mp4_file": str(mp4_path),
        "web_capture_mode": p.web_capture_mode,
        "probe": probe,
        "qa_status": auto_status,
        "qa_gate_required": True,
        "automated_checks_clean": len(errors) == 0 and len(warnings) == 0,
        "errors": errors,
        "warnings": warnings,
        "highlight_coverage": highlight_coverage,
        "visual_match_summary": visual_match_summary,
        "span_count": len(aligned_spans),
        "contact_sheets": contact_sheets,
        "spans": aligned_spans,
        "next": (
            "MANDATORY POST-RENDER VISUAL QA GATE (DO NOT RETURN VIDEO TO USER UNTIL PASSED): "
            "Read EVERY PNG in `contact_sheets` (`read_file`) and verify: "
            "(1) every specific UI option, input field, or output mentioned in `spoken_during` is clearly visible, "
            "unscrolled, and accurately HIGHLIGHTED on screen (no `NO HIGHLIGHT` badges on narrated live steps, and "
            "every highlight box frames the exact control/output described), "
            "(2) in `live_video` mode, live data entry (typing/option selection/cursor motion or clip) is clearly "
            "visible and settles cleanly onto the final state, "
            "(3) fast-forward banners (`FAST_FORWARD`) appear ONLY on silent in-progress bridges between setup "
            "narration and result reveal, and "
            "(4) cross-platform capabilities are stated accurately without narrow single-vendor phrasing. "
            "If ANY mismatch or missing highlight is found, fix the frames/highlights/script and re-render "
            "(`render(..., force=True)`), then re-inspect; once verified clean, call "
            "`record_render_qa(project_id=..., status='passed', summary=...)` BEFORE presenting the video to the user."
        ),
    }
    (qa_dir / f"{prefix}_qa.json").write_text(json.dumps(report, indent=2), encoding="utf-8")
    return report


def record_qa_result(
    pid: str,
    status: str,
    summary: str = "",
    issues: list[str] | None = None,
    render_index: int = 0,
) -> Project:
    """Record explicit post-render QA sign-off (`status='passed' | 'failed'`) on a rendered video."""
    clean_status = status.strip().lower()
    if clean_status not in ("passed", "failed", "pending"):
        raise ValueError(f"Unsupported QA status {status!r}; expected 'passed', 'failed', or 'pending'.")

    def apply(p: Project):
        if not p.renders:
            raise ValueError(f"Project {pid} has no rendered videos.")
        idx = 0 if render_index < 0 else render_index
        if idx >= len(p.renders):
            raise ValueError(f"render_index {render_index} out of range (total renders: {len(p.renders)}).")
        r = p.renders[idx]
        r.qa_status = clean_status  # type: ignore[assignment]
        r.qa_summary = summary.strip()
        if issues is not None:
            r.qa_issues = [str(x) for x in issues]
        r.qa_reviewed_at = time.time()

    return store.mutate(pid, apply)
