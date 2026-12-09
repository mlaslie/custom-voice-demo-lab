"""Compose the final 1080p MP4 from stills (cards, slides), AGY browser step sequences, and narration clips.

Supports three visual piece types:
  - `Still`: 1080p title card or slide image timed to its narration clip(s).
  - `StepSequence`: live website walkthrough frames captured from Antigravity's built-in browser (`before`,
    `during`, `result`), with spotlight callouts (`HighlightBox`), smooth zoom-ins (`zoom_to`), fast-forward
    banners, and sample-accurate alignment for `narration` + `after_narration`.
  - `Recorded`: event-timeline segment composer kept for timing unit-test and raw-stream compatibility.
"""
from __future__ import annotations

import array as _array
import bisect
import json
import math
import os
import pathlib
import re
import shutil
import subprocess
import wave
from dataclasses import dataclass, field

from PIL import Image, ImageDraw, ImageFont

from . import subtitles, terminal
from .models import HighlightBox, LiveEntry, StepFrame, TerminalBlock

W, H = 1920, 1080
FPS = 30
FF_FPS = 15
SR = 24000
OUT_AUDIO_SR = 48000
GAP_KEEP = 0.9       # a silent stretch keeps this much at 1x ...
GAP_REST = 0.15      # ... and plays the rest sped up (8 s of silence -> ~2 s)
GAP_MAX = 3.5        # never longer than this
STILL_READ = 4.0     # an un-narrated card stays on screen this long
LEAD = 0.5           # still pieces: silence before narration starts
TAIL = 0.9           # still pieces: silence after narration ends
XFADE = 0.4
SLIDE_XFADE = 0.25

FONTS_B = [
    "/System/Library/Fonts/SFNS.ttf",
    "/System/Library/Fonts/Supplemental/Arial Bold.ttf",
    "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf",
]
FONTS_R = [
    "/System/Library/Fonts/HelveticaNeue.ttc",
    "/System/Library/Fonts/Supplemental/Arial.ttf",
    "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
]
FONTS_CJK = [
    "/System/Library/Fonts/Hiragino Sans GB.ttc",
    "/System/Library/Fonts/STHeiti Medium.ttc",
    "/System/Library/Fonts/Supplemental/Arial Unicode.ttf",
]
_CJK_FONT_RE = re.compile(r"[\u3040-\u30ff\u3400-\u4dbf\u4e00-\u9fff\uac00-\ud7af]")


def _font(paths: list[str], size: int, text: str = ""):
    cand = (FONTS_CJK + paths) if (text and _CJK_FONT_RE.search(text)) else paths
    for f in cand:
        if pathlib.Path(f).exists():
            try:
                return ImageFont.truetype(f, size)
            except Exception:
                continue
    return ImageFont.load_default(size)


@dataclass
class Still:
    image: pathlib.Path
    clips: list[tuple[pathlib.Path, float]] = field(default_factory=list)   # narration wavs, in order
    seg_id: str = ""
    seg_type: str = "card"
    title: str = ""


@dataclass
class StepSequence:
    seg_id: str
    frames: list[StepFrame]
    frames_dir: pathlib.Path
    narration_clip: tuple[pathlib.Path, float] | None = None
    after_clip: tuple[pathlib.Path, float] | None = None
    title: str = ""
    web_capture_mode: str = ""


@dataclass
class TerminalSequence:
    seg_id: str
    terminal: TerminalBlock
    narration_clip: tuple[pathlib.Path, float] | None = None
    after_clip: tuple[pathlib.Path, float] | None = None
    title: str = ""


@dataclass
class Recorded:
    seg_id: str


# ---- timing helpers -----------------------------------------------------------------------------

def gap_out_len(raw: float) -> float:
    if raw <= GAP_KEEP:
        return raw
    return min(GAP_KEEP + (raw - GAP_KEEP) * GAP_REST, GAP_MAX)


def ff_out_len(raw: float) -> float:
    return max(3.0, min(8.0, 3.0 + raw / 40.0))


def build_segments(events, t0, t1):
    """[(raw_a, raw_b, out_len, label)] covering t0..t1; label None = 1x."""
    segs, cur, open_ff = [], t0, None
    for e in events:
        if e["kind"] == "ff_start":
            open_ff = e
        elif e["kind"] == "ff_end" and open_ff:
            a, b = max(open_ff["t"], cur), e["t"]
            if b - a <= ff_out_len(b - a):   # too short to be worth fast-forwarding: play it at 1x
                open_ff = None
                continue
            if a > cur:
                segs.append((cur, a, a - cur, None))
            if b > a:
                segs.append((a, b, ff_out_len(b - a), open_ff.get("what", "")))
            cur, open_ff = max(cur, b), None
    segs.append((cur, t1, t1 - cur, None))
    return [s for s in segs if s[1] > s[0]]


def tighten(segs, events):
    says = sorted((e["t"], e["t"] + e["dur"]) for e in events if e["kind"] == "say")
    out = []
    for a, b, ol, lab in segs:
        if lab is not None:
            out.append((a, b, ol, lab))
            continue
        cur = a
        for sa, sb in says + [(b, b)]:
            sa, sb = max(sa, a), min(sb, b)
            if sb < cur or sa > b:
                continue
            if sa > cur:
                out.append((cur, sa, gap_out_len(sa - cur), None))
            if sb > max(sa, cur):
                out.append((max(sa, cur), sb, sb - max(sa, cur), None))
            cur = max(cur, sb)
        if cur < b:
            out.append((cur, b, gap_out_len(b - cur), None))
    return [s for s in out if s[1] > s[0]]


def map_time(segs, t):
    out = 0.0
    for a, b, ol, lab in segs:
        if t <= b:
            return out + max(0.0, t - a) * (ol / (b - a))
        out += ol
    return out


# ---- visual overlays (fast-forward banner, spotlight highlight, smooth zoom) --------------------

def banner(img: Image.Image, elapsed: float, what: str, speed: float) -> Image.Image:
    im = img.convert("RGBA")
    ov = Image.new("RGBA", im.size, (0, 0, 0, 0))
    d = ImageDraw.Draw(ov)
    iw, ih = im.size
    sc = iw / 1920.0
    s = lambda v: max(1, int(round(v * sc)))
    d.rectangle([0, 0, iw, ih], fill=(0, 0, 0, 70))
    f1, f2, f3 = _font(FONTS_B, s(44)), _font(FONTS_R, s(26)), _font(FONTS_B, s(26))
    title, spd = f"Fast-forwarding  ·  {int(elapsed)} s", f"×{speed:.0f}"
    tw = d.textlength("Fast-forwarding  ·  9999 s", font=f1)   # fixed width: the box doesn't jitter
    sw = d.textlength(spd, font=f3)
    bw = int(s(130) + tw + s(30) + sw + s(40))
    while what and d.textlength(what, font=f2) > bw - s(130) - s(40):
        what = what[:-2].rstrip() + "…"
    bh = s(150)
    x, y = (iw - bw) // 2, ih - bh - s(70)
    d.rounded_rectangle([x, y, x + bw, y + bh], radius=s(28), fill=(16, 32, 64, 225), outline=(138, 180, 248, 255), width=s(3))
    gx, gy = x + s(40), y + s(45)
    for k in (0, s(34)):
        d.polygon([(gx + k, gy), (gx + k + s(32), gy + s(30)), (gx + k, gy + s(60))], fill=(138, 180, 248, 255))
    d.text((x + s(130), y + s(26)), title, font=f1, fill=(255, 255, 255, 255))
    d.text((x + s(130), y + s(88)), what, font=f2, fill=(210, 227, 252, 255))
    d.text((x + bw - s(40) - sw, y + s(38)), spd, font=f3, fill=(251, 188, 4, 255))
    return Image.alpha_composite(im, ov).convert("RGB")


def _build_highlight_layers(
    iw: int,
    ih: int,
    box: HighlightBox,
) -> tuple[Image.Image, Image.Image]:
    """Pre-render the dim cutout and Google-styled spotlight border + label pill for fast reuse."""
    sc = iw / 1920.0
    s = lambda v: max(1, int(round(v * sc)))
    nx, ny, nw, nh = box.normalized(iw, ih)
    pad = s(10)
    x0 = max(s(4), int(nx * iw) - pad)
    y0 = max(s(4), int(ny * ih) - pad)
    x1 = min(iw - s(4), int((nx + nw) * iw) + pad)
    y1 = min(ih - s(4), int((ny + nh) * ih) + pad)

    dim = Image.new("RGBA", (iw, ih), (16, 24, 40, 82))
    dd = ImageDraw.Draw(dim)
    dd.rounded_rectangle([x0, y0, x1, y1], radius=s(14), fill=(0, 0, 0, 0))

    ov = Image.new("RGBA", (iw, ih), (0, 0, 0, 0))
    od = ImageDraw.Draw(ov)
    od.rounded_rectangle([x0 - s(3), y0 - s(3), x1 + s(3), y1 + s(3)], radius=s(16), outline=(251, 188, 4, 150), width=s(6))
    od.rounded_rectangle([x0, y0, x1, y1], radius=s(14), outline=(26, 115, 232, 255), width=s(4))

    if box.label.strip():
        label = box.label.strip()
        f_lbl = _font(FONTS_B, s(24), text=label)
        tw = int(od.textlength(label, font=f_lbl))
        pw, ph = tw + s(32), s(42)
        px = min(max(s(12), x0), iw - pw - s(12))
        py = y0 - ph - s(10) if y0 >= ph + s(18) else min(ih - ph - s(12), y1 + s(10))
        od.rounded_rectangle([px, py, px + pw, py + ph], radius=s(21), fill=(26, 115, 232, 245))
        od.text((px + s(16), py + s(8)), label, font=f_lbl, fill=(255, 255, 255, 255))

    return dim, ov


def apply_highlight(img: Image.Image, box: HighlightBox) -> Image.Image:
    """Draw a spotlight callout over a browser screenshot region."""
    base = img.convert("RGBA")
    dim, ov = _build_highlight_layers(base.width, base.height, box)
    comp = Image.alpha_composite(base, dim)
    return Image.alpha_composite(comp, ov).convert("RGB")


def _brand_hex_rgb(hx: str, fallback: tuple[int, int, int] = (26, 115, 232)) -> tuple[int, int, int]:
    raw = (hx or "").strip().lstrip("#")
    if len(raw) == 6:
        try:
            return int(raw[0:2], 16), int(raw[2:4], 16), int(raw[4:6], 16)
        except ValueError:
            pass
    return fallback


def apply_brand_overlay(
    img: Image.Image,
    brand,
    *,
    is_card: bool = False,
    is_slide: bool = False,
    is_intro: bool = False,
) -> Image.Image:
    """Composite brand corner logo watermark and/or lower-third speaker badge onto a video frame."""
    if brand is None:
        return img

    show_wm = bool(getattr(brand, "watermark_enabled", False)) and (
        (is_card and bool(getattr(brand, "watermark_on_cards", True)))
        or (is_slide and bool(getattr(brand, "watermark_on_slides", False)))
        or (not is_card and not is_slide and bool(getattr(brand, "watermark_on_live", True)))
    )
    logo_path = brand.asset_path(getattr(brand, "logo_file", "")) if show_wm else None
    show_wm = bool(show_wm and logo_path is not None)

    speaker_name = (getattr(brand, "speaker_name", "") or "").strip()
    speaker_title = (getattr(brand, "speaker_title", "") or "").strip()
    lt_mode = getattr(brand, "lower_third_mode", "intro_only")
    show_lt = bool(getattr(brand, "lower_third_enabled", False)) and bool(speaker_name) and (
        is_intro or lt_mode == "all_segments"
    )

    if not show_wm and not show_lt:
        return img

    base = img.convert("RGBA")
    iw, ih = base.size
    sc = iw / 1920.0
    s = lambda v: max(1, int(round(v * sc)))
    margin = s(42)

    wm_pos = getattr(brand, "watermark_position", "bottom-right") or "bottom-right"

    if show_wm and logo_path is not None:
        try:
            logo = Image.open(logo_path).convert("RGBA")
            scale = float(getattr(brand, "watermark_scale", 0.11) or 0.11)
            max_w = max(s(48), int(round(iw * scale)))
            max_h = max(s(36), int(round(ih * min(0.16, scale * 1.15))))
            logo.thumbnail((max_w, max_h), Image.LANCZOS)
            opacity = float(getattr(brand, "watermark_opacity", 0.85) or 0.85)
            if opacity < 0.99:
                r, g, b, a = logo.split()
                a = a.point(lambda px: int(round(px * opacity)))
                logo = Image.merge("RGBA", (r, g, b, a))
            if wm_pos == "top-left":
                lx, ly = margin, margin
            elif wm_pos == "top-right":
                lx, ly = iw - margin - logo.width, margin
            elif wm_pos == "bottom-left":
                lx, ly = margin, ih - margin - logo.height
            else:
                lx, ly = iw - margin - logo.width, ih - margin - logo.height
            base.alpha_composite(logo, (max(0, lx), max(0, ly)))
        except Exception:
            pass

    if show_lt:
        ov = Image.new("RGBA", (iw, ih), (0, 0, 0, 0))
        d = ImageDraw.Draw(ov)
        f_name = _font(FONTS_B, s(30), text=speaker_name)
        f_title = _font(FONTS_R, s(21), text=speaker_title) if speaker_title else None
        nw = int(d.textlength(speaker_name, font=f_name))
        tw = int(d.textlength(speaker_title, font=f_title)) if (speaker_title and f_title) else 0
        stripe_w = s(8)
        pad_x = s(22)
        pad_y = s(14)
        bw = min(int(iw * 0.52), stripe_w + pad_x * 2 + max(nw, tw) + s(12))
        bh = pad_y * 2 + s(34) + (s(28) if speaker_title else 0)

        # Place bottom-left unless watermark occupies bottom-left, in which case place bottom-right
        if wm_pos == "bottom-left" and show_wm:
            bx = iw - margin - bw
        else:
            bx = margin
        by = ih - margin - bh

        accent_rgb = _brand_hex_rgb(brand.primary_accent(), (26, 115, 232))
        d.rounded_rectangle(
            [bx, by, bx + bw, by + bh],
            radius=s(14),
            fill=(15, 23, 42, 224),
            outline=(255, 255, 255, 42),
            width=s(2),
        )
        d.rounded_rectangle(
            [bx + s(6), by + s(10), bx + s(6) + stripe_w, by + bh - s(10)],
            radius=s(4),
            fill=(*accent_rgb, 255),
        )
        tx = bx + s(6) + stripe_w + pad_x - s(6)
        d.text((tx, by + pad_y - s(2)), speaker_name, font=f_name, fill=(248, 250, 252, 255))
        if speaker_title and f_title:
            d.text((tx, by + pad_y + s(34)), speaker_title, font=f_title, fill=(203, 213, 225, 245))
        base = Image.alpha_composite(base, ov)

    return base.convert("RGB")


def _draw_cursor_and_ripple(
    ov: Image.Image,
    x: float,
    y: float,
    ripple_progress: float = 0.0,
) -> None:
    """Draw a crisp vector mouse cursor and optional expanding click ripple onto an RGBA overlay."""
    iw, _ = ov.size
    sc = iw / 1920.0
    s = lambda v: max(1, int(round(v * sc)))
    d = ImageDraw.Draw(ov)

    if 0.0 < ripple_progress < 1.0:
        r = s(10 + 38 * ripple_progress)
        alpha_blue = int(round(220 * (1.0 - ripple_progress)))
        alpha_gold = int(round(160 * (1.0 - ripple_progress)))
        d.ellipse([x - r, y - r, x + r, y + r], outline=(26, 115, 232, alpha_blue), width=s(4))
        r2 = max(1, int(r * 0.62))
        d.ellipse([x - r2, y - r2, x + r2, y + r2], outline=(251, 188, 4, alpha_gold), width=s(3))

    # Crisp arrow pointer with dark outline & soft shadow
    pts_rel = [
        (0, 0), (0, 34), (9, 26), (15, 38), (20, 35), (14, 23), (25, 23),
    ]
    shadow = [(x + px * sc + s(2), y + py * sc + s(3)) for px, py in pts_rel]
    poly = [(x + px * sc, y + py * sc) for px, py in pts_rel]
    d.polygon(shadow, fill=(15, 23, 42, 115))
    d.polygon(poly, fill=(255, 255, 255, 255), outline=(15, 23, 42, 255))


def render_live_entry_frame(
    base_highlighted: Image.Image,
    entry: LiveEntry,
    highlight: HighlightBox | None,
    progress: float,
) -> Image.Image:
    """Render one animated live data-entry frame (cursor glide, click ripple, progressive typing / selection pill)."""
    prog = max(0.0, min(1.0, progress))
    im = base_highlighted.convert("RGBA")
    iw, ih = im.size
    sc = iw / 1920.0
    s = lambda v: max(1, int(round(v * sc)))

    box = entry.target_box or highlight or HighlightBox(x=0.35, y=0.40, w=0.30, h=0.10)
    nx, ny, nw, nh = box.normalized(iw, ih)
    x0, y0 = int(nx * iw), int(ny * ih)
    x1, y1 = int((nx + nw) * iw), int((ny + nh) * ih)
    cx = x0 + (x1 - x0) * (0.28 if entry.kind == "type" else 0.5)
    cy = y0 + (y1 - y0) * 0.5

    if entry.cursor_from and len(entry.cursor_from) >= 2:
        sx = max(0.02, min(0.98, float(entry.cursor_from[0]))) * iw
        sy = max(0.02, min(0.98, float(entry.cursor_from[1]))) * ih
    else:
        sx = max(iw * 0.08, min(iw * 0.92, cx - iw * 0.14 if cx > iw * 0.25 else cx + iw * 0.14))
        sy = max(ih * 0.10, min(ih * 0.90, cy + ih * 0.16 if cy < ih * 0.78 else cy - ih * 0.16))

    ov = Image.new("RGBA", (iw, ih), (0, 0, 0, 0))
    od = ImageDraw.Draw(ov)

    # 1. Cursor trajectory & click ripple
    if prog < 0.28:
        t = prog / 0.28
        ease = 0.5 - 0.5 * math.cos(math.pi * t)
        px = sx + (cx - sx) * ease
        py = sy + (cy - sy) * ease
        ripple = 0.0
    elif prog < 0.44:
        px, py = cx, cy
        ripple = (prog - 0.28) / 0.16
    else:
        # Park cursor slightly off-center so typed/selected UI text stays unobstructed
        t_park = min(1.0, (prog - 0.44) / 0.18)
        ease_p = 0.5 - 0.5 * math.cos(math.pi * t_park)
        park_x = min(iw - s(36), x1 + s(18))
        park_y = min(ih - s(44), y1 + s(10))
        px = cx + (park_x - cx) * ease_p
        py = cy + (park_y - cy) * ease_p
        ripple = 0.0

    # 2. Live typing or option-selection HUD anchored to the target box
    if entry.kind == "type" and entry.text.strip() and prog >= 0.34:
        full_text = entry.text.strip()
        type_prog = min(1.0, (prog - 0.34) / 0.54)
        n_chars = max(1, int(round(len(full_text) * type_prog)))
        shown = full_text[:n_chars]
        caret_on = type_prog < 1.0 and (int(prog * 18) % 2 == 0)
        display_str = shown + ("|" if caret_on else "")

        f_tag = _font(FONTS_B, s(18))
        f_txt = _font(FONTS_R, s(24))
        tag_str = "LIVE INPUT" if type_prog < 1.0 else "ENTERED"
        max_bar_w = min(iw - s(48), max(x1 - x0, s(460)))
        bar_w = min(max_bar_w, max(s(320), int(od.textlength(display_str, font=f_txt)) + s(180)))
        bar_h = s(56)
        bx = min(max(s(20), x0), iw - bar_w - s(20))
        by = min(ih - bar_h - s(16), y1 + s(14)) if (y1 + bar_h + s(24) < ih) else max(s(16), y0 - bar_h - s(14))

        od.rounded_rectangle([bx, by, bx + bar_w, by + bar_h], radius=s(14), fill=(15, 23, 42, 236), outline=(26, 115, 232, 255), width=s(3))
        tag_w = int(od.textlength(tag_str, font=f_tag)) + s(22)
        tag_bg = (26, 115, 232, 255) if type_prog < 1.0 else (24, 128, 56, 255)
        od.rounded_rectangle([bx + s(10), by + s(11), bx + s(10) + tag_w, by + bar_h - s(11)], radius=s(9), fill=tag_bg)
        od.text((bx + s(21), by + s(16)), tag_str, font=f_tag, fill=(255, 255, 255, 255))

        txt_x = bx + s(22) + tag_w
        avail_w = bar_w - (txt_x - bx) - s(16)
        trimmed = display_str
        while len(trimmed) > 4 and od.textlength(trimmed, font=f_txt) > avail_w:
            trimmed = "…" + trimmed[2:]
        od.text((txt_x, by + s(13)), trimmed, font=f_txt, fill=(248, 250, 252, 255))

    elif entry.kind == "select" and (entry.option.strip() or entry.text.strip()) and prog >= 0.34:
        opt_label = (entry.option or entry.text).strip()
        sel_done = prog >= 0.62
        f_tag = _font(FONTS_B, s(18))
        f_txt = _font(FONTS_B, s(23))
        tag_str = "SELECTED" if sel_done else "SELECTING"
        tag_bg = (24, 128, 56, 255) if sel_done else (26, 115, 232, 255)
        tag_w = int(od.textlength(tag_str, font=f_tag)) + s(22)
        txt_w = int(od.textlength(opt_label, font=f_txt))
        bar_w = min(iw - s(48), max(s(260), tag_w + txt_w + s(48)))
        bar_h = s(52)
        bx = min(max(s(20), x0), iw - bar_w - s(20))
        by = min(ih - bar_h - s(16), y1 + s(14)) if (y1 + bar_h + s(24) < ih) else max(s(16), y0 - bar_h - s(14))

        od.rounded_rectangle([bx, by, bx + bar_w, by + bar_h], radius=s(14), fill=(15, 23, 42, 236), outline=(52, 168, 83, 255) if sel_done else (26, 115, 232, 255), width=s(3))
        od.rounded_rectangle([bx + s(10), by + s(10), bx + s(10) + tag_w, by + bar_h - s(10)], radius=s(9), fill=tag_bg)
        od.text((bx + s(21), by + s(15)), tag_str, font=f_tag, fill=(255, 255, 255, 255))
        od.text((bx + s(22) + tag_w, by + s(12)), opt_label, font=f_txt, fill=(255, 255, 255, 255))

    _draw_cursor_and_ripple(ov, px, py, ripple_progress=ripple)
    return Image.alpha_composite(im, ov).convert("RGB")


def _extract_clip_frames(
    clip_path: pathlib.Path,
    out_dir: pathlib.Path,
    width: int,
    height: int,
    highlight: HighlightBox | None,
    fps: int = FF_FPS,
) -> list[pathlib.Path]:
    """Extract scaled 16:9 frames from a live `.mp4`/`.webm` clip and composite optional highlight overlay."""
    out_dir.mkdir(parents=True, exist_ok=True)
    vf = (
        f"fps={fps},"
        f"scale={width}:{height}:force_original_aspect_ratio=decrease,"
        f"pad={width}:{height}:(ow-iw)/2:(oh-ih)/2:color=#0f172a"
    )
    subprocess.run(
        [
            "ffmpeg", "-y", "-hide_banner", "-loglevel", "error",
            "-i", str(clip_path),
            "-vf", vf,
            "-q:v", "3",
            str(out_dir / "f_%05d.jpg"),
        ],
        check=True,
    )
    frames = sorted(out_dir.glob("f_*.jpg"))
    if highlight and frames:
        dim, ov = _build_highlight_layers(width, height, highlight)
        for fp in frames:
            with Image.open(fp) as opened:
                comp = Image.alpha_composite(opened.convert("RGBA"), dim)
                Image.alpha_composite(comp, ov).convert("RGB").save(fp, quality=93)
    return frames


def _zoom_crop(img: Image.Image, box: HighlightBox, progress: float, width: int = W, height: int = H) -> Image.Image:
    """Smooth cosine-eased pan/zoom from full frame toward `box` (clamped to <=1.65x zoom)."""
    iw, ih = img.size
    nx, ny, nw, nh = box.normalized(iw, ih)
    cx = (nx + nw / 2.0) * iw
    cy = (ny + nh / 2.0) * ih
    # Leave generous breathing room around target box and preserve 16:9 aspect
    target_scale = max(nw * 1.45, nh * 1.45, 1.0 / 1.65)
    target_scale = min(1.0, target_scale)
    ease = 0.5 - 0.5 * math.cos(math.pi * max(0.0, min(1.0, progress)))
    cur_scale = 1.0 + (target_scale - 1.0) * ease
    cw, ch = iw * cur_scale, ih * cur_scale
    left = max(0.0, min(iw - cw, cx - cw / 2.0))
    top = max(0.0, min(ih - ch, cy - ch / 2.0))
    return img.crop((int(left), int(top), int(left + cw), int(top + ch))).resize((width, height), Image.LANCZOS)


def _wav_len(p: pathlib.Path) -> float:
    with wave.open(str(p)) as w:
        return w.getnframes() / w.getframerate()


def _taper_pcm_bytes(data: bytes, sr: int = SR, fade_ms: float = 5.0) -> bytes:
    """Apply a short raised-cosine taper to start/end of 16-bit mono PCM bytes to prevent splice clicks."""
    even_len = len(data) - (len(data) % 2)
    if even_len < 64:
        return data[:even_len]
    arr = _array.array("h")
    arr.frombytes(data[:even_len])
    fade = min(int(sr * (fade_ms / 1000.0)), len(arr) // 4)
    if fade > 1 and (arr[0] != 0 or arr[-1] != 0):
        for k in range(fade):
            gain = 0.5 * (1.0 - math.cos(math.pi * k / fade))
            arr[k] = int(round(arr[k] * gain))
            arr[-1 - k] = int(round(arr[-1 - k] * gain))
    return arr.tobytes()


def _measure_constant_gain_db(
    narr_wav: pathlib.Path,
    target_i: float = -16.0,
    target_tp: float = -1.5,
) -> float | None:
    """Measure integrated LUFS/TP and return a constant linear gain in dB (zero dynamic gain pumping)."""
    try:
        proc = subprocess.run(
            [
                "ffmpeg", "-hide_banner", "-nostats", "-i", str(narr_wav),
                "-af", f"loudnorm=I={target_i}:TP={target_tp}:LRA=11:print_format=json",
                "-f", "null", "-",
            ],
            capture_output=True,
            text=True,
            timeout=60,
        )
        m = re.search(r"\{\s*\"input_i\"[\s\S]*?\}", proc.stderr or "")
        if not m:
            return None
        stats = json.loads(m.group(0))
        in_i = float(stats["input_i"])
        in_tp = float(stats.get("input_tp", -12.0))
    except Exception:
        return None
    if not math.isfinite(in_i) or in_i <= -70.0:
        return None
    lufs_gain = target_i - in_i
    # Cap gain so the loudest transient needs at most 1.5 dB of transparent true-peak limiting
    tp_cap = (target_tp - in_tp) + 1.5 if math.isfinite(in_tp) else lufs_gain
    return round(max(-12.0, min(8.0, lufs_gain, tp_cap)), 2)


# ---- compose ------------------------------------------------------------------------------------

def compose(
    pieces: list[Still | StepSequence | TerminalSequence | Recorded],
    events: list[dict],
    frames: list[tuple[float, str]],
    frames_dir: pathlib.Path,
    work: pathlib.Path,
    out: pathlib.Path,
    width: int = W,
    height: int = H,
    timeline_out: dict | None = None,
    subtitle_texts: dict[tuple[str, str], str] | None = None,
    subtitles_out: tuple[pathlib.Path, pathlib.Path] | None = None,
    subtitle_lang: str = "eng",
    subtitle_title: str = "English",
    normalize_audio: bool = True,
    brand=None,
    video_title: str = "",
) -> float:
    """Returns the rendered MP4 video length in seconds (and populates `timeline_out` if provided)."""
    work.mkdir(parents=True, exist_ok=True)
    fts = [f[0] for f in frames]
    entries: list[tuple[pathlib.Path, float]] = []
    placed: list[tuple[pathlib.Path, float]] = []
    visual_spans: list[dict] = []
    audio_spans: list[dict] = []
    T = 0.0
    nblend = 0
    nstep = 0

    jpgs: dict[pathlib.Path, pathlib.Path] = {}
    step_bases: dict[tuple[str, str, str], pathlib.Path] = {}

    def to_jpg(f: pathlib.Path) -> pathlib.Path:
        if f.suffix.lower() in (".jpg", ".jpeg") and f.parent == work:
            return f
        if f not in jpgs:
            jpgs[f] = work / f"still{len(jpgs):04d}.jpg"
            Image.open(f).convert("RGB").resize((width, height), Image.LANCZOS).save(jpgs[f], quality=95)
        return jpgs[f]

    def add(f: pathlib.Path, d: float):
        nonlocal T
        if d <= 0:
            return
        jf = to_jpg(f)
        if entries and entries[-1][0] == jf:
            entries[-1] = (jf, entries[-1][1] + d)
        else:
            entries.append((jf, d))
        T += d

    def raw_frame(t):
        i = max(0, bisect.bisect_right(fts, t) - 1)
        return frames_dir / frames[i][1]

    def crossfade(a: pathlib.Path, b: pathlib.Path, dur: float = XFADE):
        nonlocal nblend
        ja, jb = to_jpg(a), to_jpg(b)
        if ja == jb:
            return
        n = max(2, round(dur * FF_FPS))
        ia, ib = Image.open(ja).convert("RGB"), Image.open(jb).convert("RGB")
        for k in range(1, n):
            g = work / f"x{nblend:05d}_{k}.jpg"
            Image.blend(ia, ib.resize(ia.size), k / n).save(g, quality=92)
            add(g, dur / n)
        nblend += 1

    def prepare_step_base(sf: StepFrame, sdir: pathlib.Path) -> pathlib.Path:
        nonlocal nstep
        hl_sig = sf.highlight.model_dump_json() if sf.highlight else ""
        cache_k = (str(sdir), sf.clip or sf.file, hl_sig)
        if cache_k in step_bases and step_bases[cache_k].exists():
            return step_bases[cache_k]
        clip_p = (sdir / sf.clip) if sf.clip else None
        if clip_p is not None and clip_p.is_file():
            nstep += 1
            first_raw = work / f"clipfirst{nstep:05d}.png"
            subprocess.run(
                [
                    "ffmpeg", "-y", "-hide_banner", "-loglevel", "error",
                    "-i", str(clip_p),
                    "-frames:v", "1",
                    str(first_raw),
                ],
                check=True,
            )
            with Image.open(first_raw) as opened:
                im = opened.convert("RGB").resize((width, height), Image.LANCZOS)
        else:
            raw_p = sdir / sf.file
            with Image.open(raw_p) as opened:
                im = opened.convert("RGB").resize((width, height), Image.LANCZOS)
        if sf.highlight:
            im = apply_highlight(im, sf.highlight)
        if brand is not None:
            im = apply_brand_overlay(im, brand, is_card=False, is_slide=False, is_intro=False)
        nstep += 1
        out_p = work / f"stepbase{nstep:05d}.jpg"
        im.save(out_p, quality=95)
        step_bases[cache_k] = out_p
        return out_p

    def emit_step_frames(
        sfs: list[StepFrame],
        sdir: pathlib.Path,
        total_dur: float,
        prev: pathlib.Path | None,
        lead_xfade: float = XFADE,
        seg_id: str = "",
        seg_title: str = "",
        span_phase: str = "action",
        render_ff: bool = False,
        web_capture_mode: str = "",
    ) -> pathlib.Path | None:
        nonlocal nstep
        if not sfs:
            return prev
        bases = [prepare_step_base(sf, sdir) for sf in sfs]
        if prev is not None:
            crossfade(prev, bases[0], lead_xfade)

        during_count = sum(1 for sf in sfs if sf.phase == "during")
        is_live_burst = web_capture_mode == "live_video" and during_count >= 2 and not render_ff
        xfade_dur = 0.06 if is_live_burst else 0.24
        inner_xfades = max(0, len(sfs) - 1) * xfade_dur
        usable = max(0.6 * len(sfs), total_dur - inner_xfades)
        weights = [max(0.1, float(sf.weight or 1.0)) for sf in sfs]
        w_sum = sum(weights) or float(len(sfs))

        last_emitted = bases[0]
        for idx, (sf, base_jpg, w_i) in enumerate(zip(sfs, bases, weights)):
            clip_file = (sdir / sf.clip) if sf.clip else None
            clip_frames: list[pathlib.Path] = []
            if not render_ff and clip_file is not None and clip_file.is_file():
                nstep += 1
                clip_frames = _extract_clip_frames(
                    clip_file,
                    work / f"clip_{nstep:05d}",
                    width,
                    height,
                    sf.highlight,
                    fps=FF_FPS,
                )

            if idx > 0:
                crossfade(last_emitted, clip_frames[0] if clip_frames else base_jpg, xfade_dur)
            t0 = T
            if render_ff:
                dur = ff_out_len(sf.ff_elapsed or 25.0)
            else:
                dur = usable * (w_i / w_sum)

            used_clip = False
            used_live_entry = False

            if render_ff and (sf.ff_what or sf.phase == "ff"):
                ff_label = sf.ff_what.strip() or sf.caption.strip() or "Processing request"
                raw_wait = max(dur * 2.5, sf.ff_elapsed or 25.0)
                n = max(2, round(dur * FF_FPS))
                step_dt = dur / n
                speed = raw_wait / dur
                src_im = Image.open(base_jpg).convert("RGB")
                for k in range(n):
                    nstep += 1
                    g = work / f"stepff{nstep:06d}.jpg"
                    im_k = _zoom_crop(src_im, sf.zoom_to, k / max(1, n - 1), width, height) if sf.zoom_to else src_im
                    banner(im_k, (k + 0.5) * step_dt * speed, ff_label, speed).save(g, quality=92)
                    add(g, step_dt)
                    last_emitted = g
            elif clip_frames:
                used_clip = True
                natural_dur = len(clip_frames) / FF_FPS
                if natural_dur <= dur:
                    frame_dt = 1.0 / FF_FPS
                    for cf in clip_frames[:-1]:
                        add(cf, frame_dt)
                    rem = max(frame_dt, dur - frame_dt * (len(clip_frames) - 1))
                    add(clip_frames[-1], rem)
                else:
                    frame_dt = dur / len(clip_frames)
                    for cf in clip_frames:
                        add(cf, frame_dt)
                last_emitted = clip_frames[-1]
            elif sf.live_entry is not None:
                used_live_entry = True
                n = max(6, min(150, round(dur * FF_FPS)))
                step_dt = dur / n
                src_im = Image.open(base_jpg).convert("RGB")
                for k in range(n):
                    nstep += 1
                    g = work / f"steplive{nstep:06d}.jpg"
                    prog = k / max(1, n - 1)
                    im_k = render_live_entry_frame(src_im, sf.live_entry, sf.highlight, prog)
                    if sf.zoom_to:
                        im_k = _zoom_crop(im_k, sf.zoom_to, min(1.0, prog * 1.2), width, height)
                    im_k.save(g, quality=93)
                    add(g, step_dt)
                    last_emitted = g
            elif sf.zoom_to:
                n = max(2, round(dur * FF_FPS))
                step_dt = dur / n
                src_im = Image.open(base_jpg).convert("RGB")
                for k in range(n):
                    nstep += 1
                    g = work / f"stepzm{nstep:06d}.jpg"
                    _zoom_crop(src_im, sf.zoom_to, min(1.0, (k / max(1, n - 1)) * 1.25), width, height).save(g, quality=93)
                    add(g, step_dt)
                    last_emitted = g
            else:
                add(base_jpg, dur)
                last_emitted = base_jpg

            hl_box_dict = None
            if sf.highlight is not None:
                nx, ny, nw, nh = sf.highlight.normalized(width, height)
                hl_box_dict = {"x": round(nx, 3), "y": round(ny, 3), "w": round(nw, 3), "h": round(nh, 3)}
            has_live_motion = bool(used_clip or used_live_entry or (is_live_burst and sf.phase == "during"))
            live_kind = (
                "clip"
                if used_clip
                else (sf.live_entry.kind if sf.live_entry else ("burst" if (is_live_burst and sf.phase == "during") else ""))
            )
            live_text = (sf.live_entry.text or sf.live_entry.option) if sf.live_entry else ""

            visual_spans.append(
                {
                    "segment_id": seg_id,
                    "segment_type": "step",
                    "title": seg_title,
                    "phase": "fast_forward" if render_ff else span_phase,
                    "frame_id": sf.id,
                    "source_file": str(sdir / sf.file),
                    "clip_file": str(clip_file) if used_clip and clip_file else "",
                    "caption": sf.caption,
                    "weight": float(sf.weight or 1.0),
                    "web_capture_mode": web_capture_mode,
                    "has_highlight": bool(sf.highlight is not None),
                    "highlight_label": sf.highlight.label.strip() if sf.highlight else "",
                    "highlight_box": hl_box_dict,
                    "has_live_motion": has_live_motion,
                    "live_entry_kind": live_kind,
                    "live_entry_text": live_text,
                    "ff_what": (sf.ff_what or sf.caption) if render_ff else "",
                    "ff_elapsed": float(sf.ff_elapsed or 0.0) if render_ff else 0.0,
                    "t_start": round(t0, 3),
                    "t_end": round(T, 3),
                    "duration": round(T - t0, 3),
                }
            )
        return last_emitted

    def _stamp_path(
        src: pathlib.Path,
        *,
        is_card: bool = False,
        is_slide: bool = False,
        is_intro: bool = False,
    ) -> pathlib.Path:
        nonlocal nstep
        if brand is None:
            return src
        im = Image.open(src).convert("RGB").resize((width, height), Image.LANCZOS)
        stamped = apply_brand_overlay(im, brand, is_card=is_card, is_slide=is_slide, is_intro=is_intro)
        if stamped is im:
            return src
        nstep += 1
        out_jpg = work / f"brd_{nstep:06d}.jpg"
        stamped.save(out_jpg, quality=94)
        return out_jpg

    prev_kind, prev_last = None, None
    for piece_idx, pc in enumerate(pieces):
        is_intro_piece = piece_idx == 0
        if isinstance(pc, Still):
            first = _stamp_path(
                pc.image,
                is_card=(pc.seg_type == "card"),
                is_slide=(pc.seg_type == "slide"),
                is_intro=is_intro_piece,
            )
            if prev_last is not None:
                crossfade(prev_last, first, XFADE if prev_kind == "rec" else SLIDE_XFADE)
            t0 = T
            if not pc.clips:
                add(first, STILL_READ)
            else:
                t = T + LEAD
                for wav, _ in pc.clips:
                    wlen = _wav_len(wav)
                    placed.append((wav, t))
                    audio_spans.append(
                        {
                            "segment_id": pc.seg_id,
                            "kind": "narration",
                            "wav": str(wav),
                            "t_start": round(t, 3),
                            "t_end": round(t + wlen, 3),
                            "duration": round(wlen, 3),
                        }
                    )
                    t += wlen + 0.6
                add(first, (t - T) - 0.6 + TAIL)
            visual_spans.append(
                {
                    "segment_id": pc.seg_id,
                    "segment_type": pc.seg_type or "card",
                    "title": pc.title,
                    "phase": "still",
                    "frame_id": "",
                    "source_file": str(pc.image),
                    "caption": pc.title,
                    "weight": 1.0,
                    "ff_what": "",
                    "ff_elapsed": 0.0,
                    "t_start": round(t0, 3),
                    "t_end": round(T, 3),
                    "duration": round(T - t0, 3),
                }
            )
            prev_kind, prev_last = "still", first
            continue

        if isinstance(pc, StepSequence):
            if not pc.frames:
                continue
            res_frames = [f for f in pc.frames if f.phase == "result"]
            non_res = [f for f in pc.frames if f.phase != "result"]
            if pc.after_clip:
                if not res_frames:
                    if len(pc.frames) >= 2:
                        non_res, res_frames = pc.frames[:-1], [pc.frames[-1]]
                    else:
                        non_res, res_frames = pc.frames, pc.frames
                if not non_res:
                    non_res = [res_frames[0].model_copy(update={"phase": "before", "ff_what": "", "ff_elapsed": 0})]
            else:
                if not non_res and res_frames:
                    if len(res_frames) == 1:
                        non_res = [res_frames[0].model_copy(update={"phase": "before", "ff_what": "", "ff_elapsed": 0})]
                        res_frames = []
                    else:
                        non_res = [res_frames[0].model_copy(update={"phase": "before", "ff_what": "", "ff_elapsed": 0})]
                        res_frames = res_frames[1:]

            # Separate silent fast-forward frames (`phase == "ff"` or `ff_what != ""`) from clean action frames
            # so a dimming fast-forward HUD NEVER plays on top of 1x spoken narration.
            ff_frames = [f for f in non_res if f.phase == "ff" or bool(f.ff_what.strip())]
            act_frames = [f for f in non_res if f not in ff_frames]
            if not act_frames and pc.narration_clip and ff_frames:
                act_frames = [
                    ff_frames[0].model_copy(update={"phase": "before", "ff_what": "", "ff_elapsed": 0})
                ]
            elif not act_frames and not ff_frames and res_frames:
                act_frames = [res_frames[0].model_copy(update={"phase": "before", "ff_what": "", "ff_elapsed": 0})]

            cur_last = prev_last

            # Phase 1: clean action frames + 1x primary narration (never obscured by fast-forward banners)
            if act_frames:
                first_act_preview = prepare_step_base(act_frames[0], pc.frames_dir)
                if cur_last is not None:
                    crossfade(cur_last, first_act_preview, XFADE)
                if pc.narration_clip:
                    wav1, _ = pc.narration_clip
                    dur1 = _wav_len(wav1)
                    placed.append((wav1, T + 0.35))
                    audio_spans.append(
                        {
                            "segment_id": pc.seg_id,
                            "kind": "narration",
                            "wav": str(wav1),
                            "t_start": round(T + 0.35, 3),
                            "t_end": round(T + 0.35 + dur1, 3),
                            "duration": round(dur1, 3),
                        }
                    )
                    act_dur = 0.35 + dur1 + (0.35 if (ff_frames or res_frames) else TAIL)
                else:
                    act_dur = 1.6 if (ff_frames or res_frames) else STILL_READ
                cur_last = emit_step_frames(
                    act_frames,
                    pc.frames_dir,
                    act_dur,
                    prev=None,
                    seg_id=pc.seg_id,
                    seg_title=pc.title,
                    span_phase="action",
                    render_ff=False,
                    web_capture_mode=pc.web_capture_mode,
                )

            # Phase 1.5: silent fast-forward bridge AFTER primary narration completes & BEFORE result reveal
            if ff_frames:
                first_ff_preview = prepare_step_base(ff_frames[0], pc.frames_dir)
                if cur_last is not None:
                    crossfade(cur_last, first_ff_preview, XFADE if not act_frames else 0.24)
                cur_last = emit_step_frames(
                    ff_frames,
                    pc.frames_dir,
                    0.0,
                    prev=None,
                    seg_id=pc.seg_id,
                    seg_title=pc.title,
                    span_phase="fast_forward",
                    render_ff=True,
                    web_capture_mode=pc.web_capture_mode,
                )

            # Phase 2: result frames (+ after_narration when present)
            if res_frames:
                first_res_preview = prepare_step_base(res_frames[0], pc.frames_dir)
                if cur_last is not None:
                    crossfade(cur_last, first_res_preview, 0.28)
                if pc.after_clip:
                    wav2, _ = pc.after_clip
                    dur2 = _wav_len(wav2)
                    placed.append((wav2, T + 0.25))
                    audio_spans.append(
                        {
                            "segment_id": pc.seg_id,
                            "kind": "after_narration",
                            "wav": str(wav2),
                            "t_start": round(T + 0.25, 3),
                            "t_end": round(T + 0.25 + dur2, 3),
                            "duration": round(dur2, 3),
                        }
                    )
                    res_dur = 0.25 + dur2 + TAIL
                else:
                    res_dur = max(2.4, 2.2 * len(res_frames))
                cur_last = emit_step_frames(
                    res_frames,
                    pc.frames_dir,
                    res_dur,
                    prev=None,
                    seg_id=pc.seg_id,
                    seg_title=pc.title,
                    span_phase="result",
                    render_ff=False,
                    web_capture_mode=pc.web_capture_mode,
                )

            prev_kind, prev_last = "rec", cur_last
            continue

        if isinstance(pc, TerminalSequence):
            tb = pc.terminal
            cmd_str = (tb.command or "").strip()
            out_lines = terminal.strip_ansi(tb.output).splitlines() if tb.output else []
            hl_groups = terminal.resolve_highlighted_lines(out_lines, tb.highlights)
            has_hl = bool(hl_groups)
            hl_label = ", ".join(lbl for _, lbl in hl_groups if lbl) or (
                tb.highlights[0].label.strip() if tb.highlights else ""
            )

            def _term_img(**kw) -> Image.Image:
                im = terminal.render_terminal_frame(tb, width=width, height=height, title=pc.title, **kw)
                return apply_brand_overlay(im, brand, is_card=False, is_slide=False, is_intro=is_intro_piece) if brand is not None else im

            # Entry frame (pre-typing blank prompt when typing live, else full output)
            nstep += 1
            entry_jpg = work / f"term_{nstep:06d}.jpg"
            _term_img(
                typed_chars=0 if (cmd_str and tb.type_command) else None,
                show_cursor=bool(cmd_str and tb.type_command),
                visible_output_lines=0 if (cmd_str and tb.type_command) else None,
                apply_highlights=False,
                show_exit_badge=not (cmd_str and tb.type_command),
            ).save(entry_jpg, quality=94)

            if prev_last is not None:
                crossfade(prev_last, entry_jpg, XFADE)

            # Phase 1: primary narration — live command typing + progressive output reveal
            t0 = T
            if pc.narration_clip:
                wav1, _ = pc.narration_clip
                dur1 = _wav_len(wav1)
                placed.append((wav1, T + 0.35))
                audio_spans.append(
                    {
                        "segment_id": pc.seg_id,
                        "kind": "narration",
                        "wav": str(wav1),
                        "t_start": round(T + 0.35, 3),
                        "t_end": round(T + 0.35 + dur1, 3),
                        "duration": round(dur1, 3),
                    }
                )
                act_dur = 0.35 + dur1 + (0.35 if pc.after_clip else TAIL)
            else:
                act_dur = 3.2 if pc.after_clip else STILL_READ

            last_term = entry_jpg
            used_typing = bool(cmd_str and tb.type_command)
            if used_typing:
                # 40% live character-by-character typing, 18% progressive output streaming, 42% settled output
                type_budget = max(0.8, min(act_dur * 0.44, max(1.2, len(cmd_str) * 0.055)))
                type_steps = max(4, min(len(cmd_str) + 1, int(round(type_budget * 10))))
                dt_t = type_budget / type_steps
                for k in range(type_steps):
                    chars = int(round(len(cmd_str) * (k + 1) / type_steps))
                    nstep += 1
                    g = work / f"term_{nstep:06d}.jpg"
                    _term_img(
                        typed_chars=chars,
                        show_cursor=True,
                        visible_output_lines=0,
                        apply_highlights=False,
                        show_exit_badge=False,
                    ).save(g, quality=93)
                    add(g, dt_t)
                    last_term = g

                rem_dur = max(0.4, act_dur - type_budget)
                if out_lines:
                    stream_steps = min(6, len(out_lines))
                    stream_budget = min(rem_dur * 0.35, 0.9)
                    dt_s = stream_budget / stream_steps
                    for k in range(stream_steps):
                        vis_n = max(1, int(round(len(out_lines) * (k + 1) / stream_steps)))
                        nstep += 1
                        g = work / f"term_{nstep:06d}.jpg"
                        _term_img(
                            typed_chars=None,
                            show_cursor=False,
                            visible_output_lines=vis_n,
                            apply_highlights=False,
                            show_exit_badge=(k == stream_steps - 1),
                        ).save(g, quality=93)
                        add(g, dt_s)
                        last_term = g
                    hold_dur = max(0.3, rem_dur - stream_budget)
                else:
                    hold_dur = rem_dur

                nstep += 1
                settled_jpg = work / f"term_{nstep:06d}.jpg"
                # If no after_clip exists, spotlight highlights right at the end of narration!
                inline_hl = bool(has_hl and not pc.after_clip)
                _term_img(
                    typed_chars=None,
                    show_cursor=False,
                    visible_output_lines=None,
                    apply_highlights=inline_hl,
                    show_exit_badge=True,
                ).save(settled_jpg, quality=94)
                add(settled_jpg, hold_dur)
                last_term = settled_jpg
            else:
                inline_hl = bool(has_hl and not pc.after_clip)
                nstep += 1
                static_jpg = work / f"term_{nstep:06d}.jpg"
                _term_img(
                    apply_highlights=inline_hl,
                    show_exit_badge=True,
                ).save(static_jpg, quality=94)
                add(static_jpg, act_dur)
                last_term = static_jpg

            visual_spans.append(
                {
                    "segment_id": pc.seg_id,
                    "segment_type": "terminal",
                    "title": pc.title,
                    "phase": "action",
                    "frame_id": "",
                    "source_file": "",
                    "caption": cmd_str[:80] or pc.title,
                    "weight": 1.0,
                    "web_capture_mode": "",
                    "has_highlight": bool(has_hl and not pc.after_clip) or bool(cmd_str),
                    "highlight_label": hl_label if (has_hl and not pc.after_clip) else (cmd_str[:32] if cmd_str else ""),
                    "highlight_box": None,
                    "has_live_motion": used_typing,
                    "live_entry_kind": "terminal_type" if used_typing else "",
                    "live_entry_text": cmd_str,
                    "ff_what": "",
                    "ff_elapsed": 0.0,
                    "t_start": round(t0, 3),
                    "t_end": round(T, 3),
                    "duration": round(T - t0, 3),
                }
            )

            # Phase 2: after_narration — spotlight key output lines cleanly
            if pc.after_clip:
                nstep += 1
                hl_jpg = work / f"term_{nstep:06d}.jpg"
                _term_img(
                    typed_chars=None,
                    show_cursor=False,
                    visible_output_lines=None,
                    apply_highlights=has_hl,
                    show_exit_badge=True,
                ).save(hl_jpg, quality=94)
                crossfade(last_term, hl_jpg, 0.25)
                t_res0 = T
                wav2, _ = pc.after_clip
                dur2 = _wav_len(wav2)
                placed.append((wav2, T + 0.25))
                audio_spans.append(
                    {
                        "segment_id": pc.seg_id,
                        "kind": "after_narration",
                        "wav": str(wav2),
                        "t_start": round(T + 0.25, 3),
                        "t_end": round(T + 0.25 + dur2, 3),
                        "duration": round(dur2, 3),
                    }
                )
                res_dur = 0.25 + dur2 + TAIL
                add(hl_jpg, res_dur)
                last_term = hl_jpg
                visual_spans.append(
                    {
                        "segment_id": pc.seg_id,
                        "segment_type": "terminal",
                        "title": pc.title,
                        "phase": "result",
                        "frame_id": "",
                        "source_file": "",
                        "caption": hl_label or "Terminal output",
                        "weight": 1.0,
                        "web_capture_mode": "",
                        "has_highlight": has_hl,
                        "highlight_label": hl_label,
                        "highlight_box": None,
                        "has_live_motion": False,
                        "live_entry_kind": "",
                        "live_entry_text": "",
                        "ff_what": "",
                        "ff_elapsed": 0.0,
                        "t_start": round(t_res0, 3),
                        "t_end": round(T, 3),
                        "duration": round(T - t_res0, 3),
                    }
                )

            prev_kind, prev_last = "rec", last_term
            continue

        # Legacy Recorded event-stream piece
        win = [e for e in events if e.get("seg") == pc.seg_id and e["kind"] in ("seg_start", "seg_end")]
        if len(win) < 2:
            continue
        a, b = win[0]["t"], win[1]["t"]
        evs = [e for e in events if a <= e["t"] <= b]
        segs = tighten(build_segments(evs, a, b), evs)
        if prev_last is not None and prev_kind == "still":
            crossfade(prev_last, raw_frame(a + 0.05))
        T0 = T
        for e in evs:
            if e["kind"] == "say":
                placed.append((pathlib.Path(e["wav"]), T0 + map_time(segs, e["t"])))
        for sa, sb, ol, lab in segs:
            n = max(1, round(ol * (FF_FPS if lab is not None else FPS)))
            step, speed = ol / n, (sb - sa) / ol
            for k in range(n):
                raw = sa + (k + 0.5) * step * speed
                f = raw_frame(raw)
                if lab is not None:
                    g = work / f"ff{len(entries):06d}.jpg"
                    banner(Image.open(f), raw - sa, lab, speed).save(g, quality=90)
                    f = g
                add(f, step)
        prev_kind, prev_last = "rec", raw_frame(b)

    if not entries:
        raise ValueError("Nothing to render: the script has no renderable segments.")

    def _ffconcat_quote(path: pathlib.Path) -> str:
        return str(path).replace("'", "'\\''")

    lst = work / "concat.txt"
    lst.write_text(
        "ffconcat version 1.0\n"
        + "".join(f"file '{_ffconcat_quote(p)}'\nduration {d:.4f}\n" for p, d in entries)
        + f"file '{_ffconcat_quote(entries[-1][0])}'\n",
        encoding="utf-8",
    )

    pcm = bytearray(int(T * SR + SR) * 2)
    for wav, t in placed:
        with wave.open(str(wav)) as w:
            data = _taper_pcm_bytes(w.readframes(w.getnframes()), SR)
        off = int(t * SR) * 2
        pcm[off:off + len(data)] = data[:max(0, len(pcm) - off)]
    narr = work / "narration.wav"
    with wave.open(str(narr), "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(SR)
        w.writeframes(bytes(pcm))

    from . import distribution

    chapters = distribution.build_chapters({"visual_spans": visual_spans, "total_seconds": T}, total_seconds=T)
    chapters_meta: pathlib.Path | None = None
    if chapters:
        chapters_meta = distribution.write_ffmetadata(chapters, work / "chapters.ffmeta", title=video_title)

    if timeline_out is not None:
        timeline_out["total_seconds"] = round(T, 3)
        timeline_out["width"] = width
        timeline_out["height"] = height
        timeline_out["visual_spans"] = visual_spans
        timeline_out["audio_spans"] = audio_spans
        timeline_out["chapters"] = chapters

    sub_files: tuple[pathlib.Path, pathlib.Path] | None = None
    if subtitle_texts and audio_spans:
        sub_files = subtitles.write_subtitles(
            subtitle_texts,
            audio_spans,
            work / "captions.vtt",
            work / "captions.srt",
        )

    has_audio_signal = bool(placed) and os.environ.get("DEMOLAB_FAKE_GEMINI") != "1"
    if has_audio_signal:
        samp = _array.array("h")
        samp.frombytes(bytes(pcm))
        if len(samp) > 10:
            sampled = samp[::32]
            hi = max(abs(x) for x in sampled)
            has_audio_signal = hi > 16 and (max(sampled) != min(sampled))
        else:
            has_audio_signal = False

    out.parent.mkdir(parents=True, exist_ok=True)
    tmp = out.with_suffix(".part.mp4")
    ff_cmd: list[str] = [
        "ffmpeg", "-y", "-hide_banner", "-loglevel", "error",
        "-f", "concat", "-safe", "0", "-i", str(lst),
        "-i", str(narr),
    ]
    next_in = 2
    sub_idx: int | None = None
    meta_idx: int | None = None
    if sub_files:
        ff_cmd.extend(["-i", str(sub_files[1])])
        sub_idx = next_in
        next_in += 1
    if chapters_meta is not None:
        ff_cmd.extend(["-i", str(chapters_meta)])
        meta_idx = next_in
        next_in += 1
    ff_cmd.extend(["-vf", f"fps={FPS},scale={width}:{height}:flags=lanczos,format=yuv420p"])
    if normalize_audio and has_audio_signal:
        gain_db = _measure_constant_gain_db(narr)
        if gain_db is not None and abs(gain_db) >= 0.05:
            ff_cmd.extend(["-af", f"volume={gain_db:.2f}dB,alimiter=limit=0.841395:attack=5:release=50:level=false"])
        else:
            ff_cmd.extend(["-af", "alimiter=limit=0.841395:attack=5:release=50:level=false"])
    ff_cmd.extend(["-map", "0:v:0", "-map", "1:a:0"])
    if sub_idx is not None:
        ff_cmd.extend(["-map", f"{sub_idx}:s:0"])
    if meta_idx is not None:
        ff_cmd.extend(["-map_metadata", str(meta_idx), "-map_chapters", str(meta_idx)])
    ff_cmd.extend(["-c:v", "libx264", "-preset", "medium", "-crf", "18", "-tune", "stillimage"])
    ff_cmd.extend(["-ar", str(OUT_AUDIO_SR), "-c:a", "aac", "-b:a", "192k"])
    if sub_idx is not None:
        clean_sub_lang = re.sub(r"[^a-z]", "", (subtitle_lang or "eng").lower())[:3] or "eng"
        clean_sub_title = (subtitle_title or "English").strip() or "English"
        ff_cmd.extend(
            [
                "-c:s", "mov_text",
                "-metadata:s:s:0", f"language={clean_sub_lang}",
                "-metadata:s:s:0", f"title={clean_sub_title}",
            ]
        )
    ff_cmd.extend(["-movflags", "+faststart", "-t", f"{T:.2f}", str(tmp)])
    subprocess.run(ff_cmd, check=True)
    tmp.replace(out)   # no half-written MP4 under the final name if ffmpeg fails
    if sub_files and subtitles_out:
        vtt_dest, srt_dest = subtitles_out
        vtt_dest.parent.mkdir(parents=True, exist_ok=True)
        srt_dest.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(sub_files[0], vtt_dest)
        shutil.copy2(sub_files[1], srt_dest)
    return T
