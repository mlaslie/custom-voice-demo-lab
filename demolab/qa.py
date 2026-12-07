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

from . import store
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
                "-show_entries", "format=duration,size:stream=codec_type,codec_name,width,height,duration",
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
    dur = float(fmt.get("duration") or (v_stream or {}).get("duration") or 0.0)
    size_bytes = int(fmt.get("size") or mp4_path.stat().st_size)
    return {
        "ok": bool(v_stream and a_stream and dur > 0.5 and size_bytes > 1024),
        "duration": round(dur, 3),
        "size_bytes": size_bytes,
        "has_video": v_stream is not None,
        "has_audio": a_stream is not None,
        "video_codec": (v_stream or {}).get("codec_name", ""),
        "audio_codec": (a_stream or {}).get("codec_name", ""),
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
    cur = words[0]
    for w in words[1:]:
        cand = f"{cur} {w}"
        if draw.textlength(cand, font=font) <= max_w:
            cur = cand
        else:
            lines.append(cur)
            cur = w
            if len(lines) >= max_lines:
                break
    if len(lines) < max_lines and cur:
        lines.append(cur)
    elif len(lines) == max_lines and cur and lines[-1] != cur:
        while lines[-1] and draw.textlength(lines[-1] + "…", font=font) > max_w:
            lines[-1] = lines[-1][:-1].rstrip()
        lines[-1] = lines[-1] + "…"
    return lines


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
    """Compose 2x3 high-legibility QA contact sheets showing actual MP4 frames + timestamps + spoken words."""
    if not spans:
        return []
    cols, rows = 2, 3
    per_sheet = cols * rows
    sheet_w, sheet_h = 1920, 1560
    pad_x, pad_y = 32, 24
    header_h = 68
    cell_w = (sheet_w - pad_x * (cols + 1)) // cols      # 912
    cell_h = (sheet_h - header_h - pad_y * (rows + 1)) // rows  # 465
    thumb_w = cell_w - 24                                 # 888
    thumb_h = int(round(thumb_w * 9 / 16))                # 499 -> clamp to fit cell_h with text

    # Ensure generous room for header bar + 3 lines of spoken text inside each tile
    thumb_h = min(thumb_h, cell_h - 134)                  # 331 -> 16:9 width 588, or taller sheet!
    sheet_h = header_h + pad_y * (rows + 1) + rows * (500 + 148)  # 68 + 96 + 1944 = 2108
    cell_h = 500 + 148
    thumb_w, thumb_h = 888, 500

    f_hdr = _font(FONTS_B, 28)
    f_badge = _font(FONTS_B, 18)
    f_cap = _font(FONTS_B, 17)
    f_spk = _font(FONTS_R, 16)

    phase_colors = {
        "still": (51, 65, 85),
        "action": (26, 115, 232),
        "fast_forward": (217, 119, 6),
        "result": (13, 148, 136),
    }

    total_sheets = int(math.ceil(len(spans) / per_sheet))
    out_paths: list[str] = []

    for s_idx in range(total_sheets):
        chunk = spans[s_idx * per_sheet:(s_idx + 1) * per_sheet]
        canvas = Image.new("RGB", (sheet_w, sheet_h), (15, 23, 42))
        d = ImageDraw.Draw(canvas)
        d.text(
            (pad_x, 20),
            f"Voice Demo Lab Post-Render QA  ·  Sheet {s_idx + 1}/{total_sheets}  "
            f"(Spans {s_idx * per_sheet + 1}–{s_idx * per_sheet + len(chunk)} of {len(spans)})",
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
            badge_txt = f"#{sp['span_index']:02d}  {sp['time_range']} ({sp['duration']:.1f}s)  ·  {phase.upper()}"
            d.rounded_rectangle([x0 + 12, y0 + 10, x0 + cell_w - 12, y0 + 40], radius=8, fill=p_col)
            d.text((x0 + 22, y0 + 14), badge_txt[:82], font=f_badge, fill=(255, 255, 255))

            shot_file = shots_dir / sp["extracted_frame"]
            if shot_file.is_file():
                with Image.open(shot_file) as tim:
                    thumb = tim.convert("RGB").resize((thumb_w, thumb_h), Image.LANCZOS)
                canvas.paste(thumb, (x0 + 12, y0 + 46))

            cap_line = f"{sp.get('title') or sp.get('segment_type', '')}: {sp.get('caption') or ''}".strip(": ")
            cap_wrapped = _wrap_lines(d, cap_line, f_cap, thumb_w, 1)[0]
            d.text((x0 + 12, y0 + 554), cap_wrapped, font=f_cap, fill=(147, 197, 253))

            spk = sp.get("spoken_during") or "(silent)"
            spk_lines = _wrap_lines(d, f"Spoken: {spk}", f_spk, thumb_w, 3)
            for li, line in enumerate(spk_lines):
                d.text((x0 + 12, y0 + 578 + li * 21), line, font=f_spk, fill=(226, 232, 240))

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
        tl_secs = float(timeline.get("total_seconds") or r.seconds or 0.0)
        if tl_secs > 0 and abs(probe["duration"] - tl_secs) > 1.5:
            warnings.append(
                f"MP4 duration ({probe['duration']:.1f}s) differs from composed timeline ({tl_secs:.1f}s)."
            )

    seg_map = {s.id: s for s in p.segments}
    audio_spans = timeline.get("audio_spans") or []
    visual_spans = timeline.get("visual_spans") or []

    # Enrich audio spans with text & WPM checks
    enriched_audio: list[dict] = []
    for a in audio_spans:
        seg = seg_map.get(a.get("segment_id", ""))
        txt = ""
        if seg is not None:
            txt = seg.after_narration if a.get("kind") == "after_narration" else seg.narration
        wc = len(txt.split())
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

    # Enrich visual spans, check FF speech collisions, and extract actual MP4 frames
    aligned_spans: list[dict] = []
    for idx, vs in enumerate(visual_spans, start=1):
        v0 = float(vs.get("t_start") or 0.0)
        v1 = float(vs.get("t_end") or 0.0)
        dur = max(0.0, v1 - v0)
        phase = vs.get("phase") or "still"
        sid = vs.get("segment_id") or ""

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
        if dur < 1.8 and phase != "fast_forward":
            warnings.append(
                f"Flash frame warning at {_fmt_ts(v0)}–{_fmt_ts(v1)} ('{vs.get('title')}' · {phase}): "
                f"on screen for only {dur:.2f}s."
            )

        shot_name = f"span_{idx:03d}_{phase}.png"
        t_mid = v0 + dur * 0.5
        if extract_frames and probe.get("ok"):
            _extract_frame(mp4_path, t_mid, shots_dir / shot_name)

        aligned_spans.append(
            {
                "span_index": idx,
                "segment_id": sid,
                "segment_type": vs.get("segment_type", ""),
                "title": vs.get("title", ""),
                "phase": phase,
                "caption": vs.get("caption", ""),
                "weight": vs.get("weight", 1.0),
                "ff_what": vs.get("ff_what", ""),
                "t_start": v0,
                "t_end": v1,
                "duration": round(dur, 2),
                "time_range": f"{_fmt_ts(v0)}–{_fmt_ts(v1)}",
                "speech_overlap_seconds": round(speech_overlap_sec, 2),
                "spoken_during": spoken_text,
                "extracted_frame": shot_name,
                "extracted_frame_path": str(shots_dir / shot_name),
            }
        )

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
        "probe": probe,
        "qa_status": auto_status,
        "automated_checks_clean": len(errors) == 0 and len(warnings) == 0,
        "errors": errors,
        "warnings": warnings,
        "span_count": len(aligned_spans),
        "contact_sheets": contact_sheets,
        "spans": aligned_spans,
        "next": (
            "MANDATORY VISUAL-AUDIO QA REVIEW: Read each PNG in `contact_sheets` (`read_file`) and verify that: "
            "(1) every UI element, field, or slide point mentioned in `spoken_during` is clearly visible and "
            "unscrolled on that exact frame, (2) fast-forward banners (`FAST_FORWARD`) appear ONLY on silent "
            "in-progress bridges between setup narration and result reveal, and (3) cross-platform capabilities "
            "(such as enterprise source permission enforcement across Google Workspace, Microsoft 365, and "
            "connectors) are stated accurately without narrow single-vendor phrasing. If ANY issue is found, "
            "fix the script/frames/slides and re-render before presenting the video to the user; once verified "
            "clean, call `record_render_qa(project_id=..., status='passed', summary=...)`."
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
