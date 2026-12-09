"""Auto-Chapters (FFmpeg ffmetadata), Copy-Ready Description, and Branded 16:9 Thumbnail Pack."""
from __future__ import annotations

import pathlib
from typing import Any

from PIL import Image, ImageDraw

from . import cards, compose


def format_timestamp(seconds: float) -> str:
    total = max(0, int(round(seconds)))
    h, rem = divmod(total, 3600)
    m, s = divmod(rem, 60)
    if h > 0:
        return f"{h}:{m:02d}:{s:02d}"
    return f"{m:02d}:{s:02d}"


def format_duration_badge(seconds: float) -> str:
    total = max(1, int(round(seconds)))
    h, rem = divmod(total, 3600)
    m, s = divmod(rem, 60)
    if h > 0:
        return f"{h}:{m:02d}:{s:02d}"
    return f"{m}:{s:02d}"


def build_chapters(timeline: dict[str, Any], total_seconds: float | None = None) -> list[dict[str, Any]]:
    """Collapse visual spans belonging to the same segment into clean, contiguous MP4 chapters starting at 00:00."""
    spans = timeline.get("visual_spans") or []
    dur_total = float(total_seconds if total_seconds is not None else (timeline.get("total_seconds") or 0.0))
    if not spans:
        return []

    chapters: list[dict[str, Any]] = []
    for sp in spans:
        sid = str(sp.get("segment_id") or "")
        title = (sp.get("title") or sp.get("caption") or f"Section {len(chapters) + 1}").strip()
        t0 = float(sp.get("t_start") or 0.0)
        t1 = float(sp.get("t_end") or t0)
        if chapters and sid and chapters[-1]["segment_id"] == sid:
            chapters[-1]["end"] = max(chapters[-1]["end"], t1)
        else:
            chapters.append(
                {
                    "index": len(chapters),
                    "segment_id": sid,
                    "title": title,
                    "start": round(t0, 3),
                    "end": round(max(t1, t0 + 0.1), 3),
                }
            )

    if not chapters:
        return []

    # YouTube, QuickTime, and VLC require the first chapter to start at 00:00
    chapters[0]["start"] = 0.0
    for i in range(len(chapters)):
        if i + 1 < len(chapters):
            # Keep chapter boundaries contiguous without gaps
            next_start = max(chapters[i]["start"] + 0.1, chapters[i + 1]["start"])
            chapters[i]["end"] = round(next_start, 3)
            chapters[i + 1]["start"] = round(next_start, 3)
        elif dur_total > chapters[i]["start"]:
            chapters[i]["end"] = round(max(chapters[i]["end"], dur_total), 3)
        chapters[i]["index"] = i
        chapters[i]["timestamp"] = format_timestamp(chapters[i]["start"])
    return chapters


def _ffmeta_escape(val: str) -> str:
    out = (val or "").replace("\\", "\\\\")
    for ch in ("=", ";", "#"):
        out = out.replace(ch, "\\" + ch)
    return out.replace("\r\n", " ").replace("\n", " ").replace("\r", " ").strip()


def write_ffmetadata(
    chapters: list[dict[str, Any]],
    dest: pathlib.Path,
    *,
    title: str = "",
) -> pathlib.Path:
    """Write an FFmpeg `;FFMETADATA1` file with millisecond-accurate `[CHAPTER]` blocks."""
    lines = [";FFMETADATA1"]
    if title.strip():
        lines.append(f"title={_ffmeta_escape(title)}")
    for ch in chapters:
        start_ms = max(0, int(round(float(ch["start"]) * 1000)))
        end_ms = max(start_ms + 100, int(round(float(ch["end"]) * 1000)))
        lines.extend(
            [
                "",
                "[CHAPTER]",
                "TIMEBASE=1/1000",
                f"START={start_ms}",
                f"END={end_ms}",
                f"title={_ffmeta_escape(str(ch.get('title') or 'Chapter'))}",
            ]
        )
    dest.parent.mkdir(parents=True, exist_ok=True)
    dest.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return dest


def format_description(
    *,
    project_name: str,
    goal: str = "",
    chapters: list[dict[str, Any]] | None = None,
    language_name: str = "English",
    brand_name: str = "",
    citations: list[str] | None = None,
) -> str:
    """Generate a copy-ready video description with YouTube/Drive/Slack-compatible chapter timestamps."""
    lines: list[str] = [project_name.strip() or "Demo Video"]
    meta_bits = [b for b in (brand_name.strip(), language_name.strip() if language_name.lower() != "english" else "") if b]
    if meta_bits:
        lines.append(" · ".join(meta_bits))
    if goal.strip():
        lines.extend(["", goal.strip()])
    if chapters:
        lines.extend(["", "Chapters:"])
        for ch in chapters:
            lines.append(f"{ch['timestamp']} {ch['title']}")
    clean_cites = list(dict.fromkeys(c.strip() for c in (citations or []) if str(c).strip()))
    if clean_cites:
        lines.extend(["", "References:"])
        for c in clean_cites[:8]:
            lines.append(f"- {c}")
    return "\n".join(lines).strip() + "\n"


def render_thumbnail(
    *,
    title: str,
    kicker: str = "",
    subtitle: str = "",
    duration_seconds: float = 0.0,
    brand: Any = None,
    out_path: pathlib.Path,
    width: int = 1280,
    height: int = 720,
) -> pathlib.Path:
    """Render a crisp 16:9 (1280x720) branded video thumbnail with bold title & duration pill."""
    card_data = {
        "kicker": (kicker or (brand.name if brand is not None else "VOICE DEMO LAB")).strip()[:56],
        "title": (title or "Product Walkthrough").strip()[:90],
        "sub": (subtitle or "").strip()[:110],
        "bullets": [],
    }
    im = cards.render_card_image(card_data, width=width, height=height, brand=brand, role="intro")
    # Apply brand watermark cleanly (skip lower-third on small thumbnails so it stays crisp and uncluttered)
    if brand is not None:
        wm_brand = brand.model_copy(update={"lower_third_enabled": False})
        im = compose.apply_brand_overlay(im, wm_brand, is_card=True, is_slide=False, is_intro=True)

    # Add crisp duration pill in top-right (or bottom-left if top-right watermark is set)
    if duration_seconds > 0.5:
        badge = format_duration_badge(duration_seconds)
        base = im.convert("RGBA")
        ov = Image.new("RGBA", (width, height), (0, 0, 0, 0))
        d = ImageDraw.Draw(ov)
        f_dur = compose._font(compose.FONTS_B, max(16, int(round(28 * width / 1280.0))), text=badge)
        tw = int(d.textlength(badge, font=f_dur))
        px_pad, py_pad = 18, 9
        pw, ph = tw + px_pad * 2, 46
        margin = 32
        wm_pos = getattr(brand, "watermark_position", "bottom-right") if brand is not None else "bottom-right"
        if wm_pos == "top-right":
            bx, by = width - margin - pw, height - margin - ph
        else:
            bx, by = width - margin - pw, margin
        accent_rgb = compose._brand_hex_rgb(brand.primary_accent(), (26, 115, 232)) if brand is not None else (26, 115, 232)
        d.rounded_rectangle(
            [bx, by, bx + pw, by + ph],
            radius=12,
            fill=(15, 23, 42, 228),
            outline=(*accent_rgb, 230),
            width=2,
        )
        d.text((bx + px_pad, by + py_pad - 2), badge, font=f_dur, fill=(248, 250, 252, 255))
        im = Image.alpha_composite(base, ov).convert("RGB")

    out_path.parent.mkdir(parents=True, exist_ok=True)
    im.save(out_path, format="PNG", optimize=True)
    return out_path
