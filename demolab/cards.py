"""Title cards: Google Cloud default or Custom Brand Theme styled cards, rendered in pure Pillow at 2x supersampling.

Zero browser/Playwright dependency — cards render in ~30 ms offline with crisp antialiased typography,
auto-CJK font fallback, optional extracted `.pptx`/Google Slides template backdrops, and custom brand palettes.
"""
from __future__ import annotations

import hashlib
import json
import pathlib
import re
from typing import Any

from PIL import Image, ImageDraw, ImageFont

W, H = 1920, 1080
SCALE = 2
SW, SH = W * SCALE, H * SCALE

BLUE = (66, 133, 244)       # #4285F4
RED = (234, 67, 53)         # #EA4335
YELLOW = (251, 188, 4)      # #FBBC04
GREEN = (52, 168, 83)       # #34A853
COLORS = [BLUE, RED, YELLOW, GREEN]

KICKER_BLUE = (26, 115, 232)    # #1A73E8
INK_TITLE = (32, 33, 36)        # #202124
INK_BODY = (60, 64, 67)         # #3C4043
INK_SUB = (95, 99, 104)         # #5F6368
FOOT_BLUE = (232, 240, 254)     # #E8F0FE

BOLD_FONTS = [
    "/System/Library/Fonts/SFNS.ttf",
    "/System/Library/Fonts/Supplemental/Arial Bold.ttf",
    "/Library/Fonts/Arial Bold.ttf",
    "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf",
]
REG_FONTS = [
    "/System/Library/Fonts/HelveticaNeue.ttc",
    "/System/Library/Fonts/Supplemental/Arial.ttf",
    "/Library/Fonts/Arial.ttf",
    "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
]
SERIF_BOLD_FONTS = [
    "/System/Library/Fonts/Supplemental/Georgia Bold.ttf",
    "/System/Library/Fonts/Supplemental/Times New Roman Bold.ttf",
    "/usr/share/fonts/truetype/dejavu/DejaVuSerif-Bold.ttf",
]
SERIF_REG_FONTS = [
    "/System/Library/Fonts/Supplemental/Georgia.ttf",
    "/System/Library/Fonts/Supplemental/Times New Roman.ttf",
    "/usr/share/fonts/truetype/dejavu/DejaVuSerif.ttf",
]
MONO_BOLD_FONTS = [
    "/System/Library/Fonts/Menlo.ttc",
    "/System/Library/Fonts/Supplemental/Courier New Bold.ttf",
    "/usr/share/fonts/truetype/dejavu/DejaVuSansMono-Bold.ttf",
]
MONO_REG_FONTS = [
    "/System/Library/Fonts/Menlo.ttc",
    "/System/Library/Fonts/Supplemental/Courier New.ttf",
    "/usr/share/fonts/truetype/dejavu/DejaVuSansMono.ttf",
]
CJK_BOLD_FONTS = [
    "/System/Library/Fonts/STHeiti Medium.ttc",
    "/System/Library/Fonts/Hiragino Sans GB.ttc",
    "/System/Library/Fonts/Supplemental/Arial Unicode.ttf",
    "/usr/share/fonts/opentype/noto/NotoSansCJK-Bold.ttc",
]
CJK_REG_FONTS = [
    "/System/Library/Fonts/Hiragino Sans GB.ttc",
    "/System/Library/Fonts/STHeiti Light.ttc",
    "/System/Library/Fonts/Supplemental/Arial Unicode.ttf",
    "/usr/share/fonts/opentype/noto/NotoSansCJK-Regular.ttc",
]
_CJK_RE = re.compile(r"[\u3040-\u30ff\u3400-\u4dbf\u4e00-\u9fff\uac00-\ud7af]")
_SERIF_HINTS = ("georgia", "cambria", "times", "garamond", "playfair", "merriweather", "lora", "serif", "palatino")
_MONO_HINTS = ("mono", "consolas", "courier", "menlo", "fira code", "jetbrains")


def _font_candidates_for_family(family: str, bold: bool) -> list[str]:
    fam = (family or "").strip().lower()
    base = BOLD_FONTS if bold else REG_FONTS
    if not fam:
        return base
    if any(h in fam for h in _SERIF_HINTS):
        return (SERIF_BOLD_FONTS if bold else SERIF_REG_FONTS) + base
    if any(h in fam for h in _MONO_HINTS):
        return (MONO_BOLD_FONTS if bold else MONO_REG_FONTS) + base
    # Check macOS/Linux system font dirs for a matching font filename
    clean = re.sub(r"[^a-z0-9]+", "", fam)
    found: list[str] = []
    for root in (
        pathlib.Path("/System/Library/Fonts"),
        pathlib.Path("/System/Library/Fonts/Supplemental"),
        pathlib.Path("/Library/Fonts"),
        pathlib.Path("/usr/share/fonts"),
    ):
        if not root.is_dir():
            continue
        try:
            for p in root.iterdir():
                if p.suffix.lower() not in (".ttf", ".otf", ".ttc"):
                    continue
                stem = re.sub(r"[^a-z0-9]+", "", p.stem.lower())
                if clean and clean in stem:
                    if bold and "bold" in stem:
                        found.insert(0, str(p))
                    elif not bold and "bold" not in stem and "italic" not in stem:
                        found.insert(0, str(p))
                    else:
                        found.append(str(p))
        except OSError:
            continue
    return found + base


def _font(paths: list[str], size: int, text: str = "", bold: bool = False) -> ImageFont.FreeTypeFont | ImageFont.ImageFont:
    cand_paths = paths
    if text and _CJK_RE.search(text):
        cand_paths = (CJK_BOLD_FONTS if (bold or paths is BOLD_FONTS) else CJK_REG_FONTS) + paths
    for p in cand_paths:
        if pathlib.Path(p).exists():
            try:
                return ImageFont.truetype(p, size)
            except Exception:
                continue
    return ImageFont.load_default(size)


def _wrap(draw: ImageDraw.ImageDraw, text: str, font, max_width: int) -> list[str]:
    lines: list[str] = []
    for para in (text or "").splitlines() or [""]:
        words = para.split()
        if not words:
            lines.append("")
            continue
        cur = ""
        for w in words:
            trial = f"{cur} {w}".strip() if cur else w
            if draw.textlength(trial, font=font) <= max_width:
                cur = trial
            elif draw.textlength(w, font=font) <= max_width:
                if cur:
                    lines.append(cur)
                cur = w
            else:
                if cur:
                    lines.append(cur)
                    cur = ""
                piece = ""
                for ch in w:
                    if piece and draw.textlength(piece + ch, font=font) > max_width:
                        lines.append(piece)
                        piece = ch
                    else:
                        piece += ch
                cur = piece
        if cur:
            lines.append(cur)
    return lines


def _hex_rgb(hx: str, fallback: tuple[int, int, int]) -> tuple[int, int, int]:
    raw = (hx or "").strip().lstrip("#")
    if len(raw) == 6:
        try:
            return int(raw[0:2], 16), int(raw[2:4], 16), int(raw[4:6], 16)
        except ValueError:
            pass
    return fallback


def _is_dark_rgb(rgb: tuple[int, int, int]) -> bool:
    return (0.2126 * rgb[0] + 0.7152 * rgb[1] + 0.0722 * rgb[2]) / 255.0 < 0.46


def _blend_rgb(fg: tuple[int, int, int], bg: tuple[int, int, int], alpha: float) -> tuple[int, int, int]:
    a = max(0.0, min(1.0, alpha))
    return (
        int(round(fg[0] * a + bg[0] * (1.0 - a))),
        int(round(fg[1] * a + bg[1] * (1.0 - a))),
        int(round(fg[2] * a + bg[2] * (1.0 - a))),
    )


def _brand_colors_for_role(brand: Any, role: str) -> dict[str, Any]:
    """Resolve palette, fonts, layout, and optional backdrop path for a card role ('intro'|'content'|'closing')."""
    if brand is None:
        return {
            "bg": (255, 255, 255),
            "ink_title": INK_TITLE,
            "ink_body": INK_BODY,
            "ink_sub": INK_SUB,
            "kicker": KICKER_BLUE,
            "footer": FOOT_BLUE,
            "accents": list(COLORS),
            "layout": "classic",
            "show_top_bar": True,
            "show_dots": True,
            "backdrop": None,
            "heading_font": "",
            "body_font": "",
        }

    accents = [_hex_rgb(hx, COLORS[i % 4]) for i, hx in enumerate(brand.accent_colors or [])] or list(COLORS)
    while len(accents) < 4:
        accents.append(accents[len(accents) % len(accents)])

    if role == "intro":
        bg_hex = brand.intro_bg_color or brand.bg_color
        ink_hex = brand.intro_text_color or brand.text_color
        bg_file = brand.asset_path(brand.intro_bg_file) or brand.asset_path(brand.content_bg_file)
    elif role == "closing":
        bg_hex = brand.closing_bg_color or brand.intro_bg_color or brand.bg_color
        ink_hex = brand.closing_text_color or brand.intro_text_color or brand.text_color
        bg_file = brand.asset_path(brand.closing_bg_file) or brand.asset_path(brand.intro_bg_file)
    else:
        bg_hex = brand.bg_color
        ink_hex = brand.text_color
        bg_file = brand.asset_path(brand.content_bg_file)

    bg = _hex_rgb(bg_hex, (255, 255, 255))
    ink_title = _hex_rgb(ink_hex, INK_TITLE)
    # Guarantee legibility if bg is dark and ink is also dark (or vice versa)
    if _is_dark_rgb(bg) == _is_dark_rgb(ink_title):
        ink_title = (255, 255, 255) if _is_dark_rgb(bg) else (24, 24, 27)
    ink_sub = _blend_rgb(ink_title, bg, 0.74) if _is_dark_rgb(bg) else _hex_rgb(brand.sub_color, INK_SUB)
    ink_body = _blend_rgb(ink_title, bg, 0.88)
    kicker = _hex_rgb(brand.kicker_color, accents[0])
    # Ensure kicker contrasts well on dark covers
    if _is_dark_rgb(bg) and _is_dark_rgb(kicker):
        kicker = next((c for c in accents if not _is_dark_rgb(c)), _blend_rgb(accents[0], (255, 255, 255), 0.45))
    elif not _is_dark_rgb(bg) and not _is_dark_rgb(kicker) and (0.2126 * kicker[0] + 0.7152 * kicker[1] + 0.0722 * kicker[2]) / 255.0 > 0.78:
        kicker = _blend_rgb(kicker, (0, 0, 0), 0.55)
    footer = _hex_rgb(brand.footer_color, _blend_rgb(accents[0], bg, 0.16))

    use_backdrop = bg_file if (brand.card_layout == "template_backdrop" and bg_file is not None) else None
    return {
        "bg": bg,
        "ink_title": ink_title,
        "ink_body": ink_body,
        "ink_sub": ink_sub,
        "kicker": kicker,
        "footer": footer,
        "accents": accents,
        "layout": brand.card_layout,
        "show_top_bar": bool(brand.show_top_bar) and use_backdrop is None,
        "show_dots": bool(brand.show_dots) and use_backdrop is None,
        "backdrop": use_backdrop,
        "heading_font": brand.heading_font or "",
        "body_font": brand.body_font or "",
    }


def render_card_image(
    c: dict,
    width: int = W,
    height: int = H,
    *,
    brand: Any = None,
    role: str = "content",
) -> Image.Image:
    """Render a single styled title card at `width`x`height` with supersampling."""
    ss = 2.0 if width <= 1920 else 1.5
    sw, sh = int(round(width * ss)), int(round(height * ss))
    u = sw / 1920.0
    sc = lambda v: max(1, int(round(v * u)))

    st = _brand_colors_for_role(brand, role)
    accents: list[tuple[int, int, int]] = st["accents"]

    if st["backdrop"] is not None:
        img = Image.open(st["backdrop"]).convert("RGB").resize((sw, sh), Image.LANCZOS)
    else:
        img = Image.new("RGB", (sw, sh), st["bg"])
    d = ImageDraw.Draw(img)

    layout = st["layout"]
    if st["backdrop"] is None:
        if layout == "left_accent":
            # Vertical brand accent bar along the left edge + subtle footer tint
            stripe_w = sc(22)
            seg_h = sh // max(1, min(len(accents), 3))
            for i in range(min(len(accents), 3)):
                y0 = i * seg_h
                y1 = sh if i == min(len(accents), 3) - 1 else (i + 1) * seg_h
                d.rectangle([0, y0, stripe_w, y1], fill=accents[i])
            d.rectangle([stripe_w, sh - sc(8), sw, sh], fill=st["footer"])
        elif layout == "editorial":
            # Thin top accent bar + clean editorial frame
            d.rectangle([0, 0, sw, sc(10)], fill=accents[0])
            d.rectangle([0, sh - sc(10), sw, sh], fill=st["footer"])
        else:
            # Classic top multi-color bar + subtle bottom bar
            if st["show_top_bar"]:
                bar_h = sc(12)
                n_bars = len(accents)
                seg_w = sw // n_bars
                for i, col in enumerate(accents):
                    x0 = i * seg_w
                    x1 = sw if i == n_bars - 1 else (i + 1) * seg_w
                    d.rectangle([x0, 0, x1, bar_h], fill=col)
            d.rectangle([0, sh - sc(8), sw, sh], fill=st["footer"])

    centered = layout == "editorial" and not c.get("bullets")
    margin_x = sc(160)
    max_w = sw - 2 * margin_x

    kicker = (c.get("kicker") or "").strip().upper()
    title_txt = (c.get("title") or "").strip()
    sub_txt = (c.get("sub") or "").strip()
    bullets = [b.strip() for b in (c.get("bullets") or []) if str(b).strip()]
    all_txt = " ".join([kicker, title_txt, sub_txt, *bullets])

    h_fonts = _font_candidates_for_family(st["heading_font"], bold=True)
    b_fonts = _font_candidates_for_family(st["body_font"], bold=False)

    f_kicker = _font(h_fonts, sc(26), kicker, bold=True)
    title_pt = sc(64 if bullets else 74)
    f_title = _font(h_fonts, title_pt, title_txt or all_txt, bold=True)
    f_sub = _font(b_fonts, sc(34), sub_txt or all_txt, bold=False)
    f_bullet = _font(b_fonts, sc(33), " ".join(bullets) or all_txt, bold=False)

    title_lines = _wrap(d, title_txt, f_title, max_w)
    sub_lines = _wrap(d, sub_txt, f_sub, max_w) if sub_txt else []
    bullet_blocks = [_wrap(d, b, f_bullet, max_w - sc(42)) for b in bullets]

    show_dots = st["show_dots"] and layout == "classic"
    show_rule = (st["backdrop"] is not None) or (layout in ("left_accent", "editorial"))

    dots_h = sc(18 + 30) if show_dots else (sc(24) if show_rule else 0)
    kicker_h = sc(38) if kicker else 0
    title_line_h = int(title_pt * 1.18)
    title_h = len(title_lines) * title_line_h
    sub_line_h = int(sc(34) * 1.38)
    sub_h = (sc(24) + len(sub_lines) * sub_line_h) if sub_lines else 0
    bul_line_h = int(sc(33) * 1.42)
    bul_h = 0
    if bullet_blocks:
        bul_h = sc(36) + sum(len(bl) * bul_line_h + sc(14) for bl in bullet_blocks)

    total_h = dots_h + kicker_h + title_h + sub_h + bul_h
    y = max(sc(110), (sh - total_h) // 2)

    if show_dots:
        dot_r = sc(9)
        for i, col in enumerate(accents[:4]):
            cx = margin_x + i * sc(30) + dot_r
            cy = y + dot_r
            d.ellipse([cx - dot_r, cy - dot_r, cx + dot_r, cy + dot_r], fill=col)
        y += dots_h
    elif show_rule:
        rule_w = sc(110)
        rx0 = (sw - rule_w) // 2 if centered else margin_x
        d.rounded_rectangle([rx0, y, rx0 + rule_w, y + sc(8)], radius=sc(4), fill=accents[0])
        y += dots_h

    # Kicker
    if kicker:
        kx = int((sw - d.textlength(kicker, font=f_kicker)) // 2) if centered else margin_x
        d.text((kx, y), kicker, font=f_kicker, fill=st["kicker"])
        y += kicker_h

    # Title
    for line in title_lines:
        tx = int((sw - d.textlength(line, font=f_title)) // 2) if centered else margin_x
        d.text((tx, y), line, font=f_title, fill=st["ink_title"])
        y += title_line_h

    # Subtitle
    if sub_lines:
        y += sc(24)
        for line in sub_lines:
            sx = int((sw - d.textlength(line, font=f_sub)) // 2) if centered else margin_x
            d.text((sx, y), line, font=f_sub, fill=st["ink_sub"])
            y += sub_line_h

    # Bullets
    if bullet_blocks:
        y += sc(36)
        b_rad = sc(8)
        for i, bl in enumerate(bullet_blocks):
            col = accents[i % len(accents)]
            cy = y + int(bul_line_h * 0.48)
            cx = margin_x + b_rad
            d.ellipse([cx - b_rad, cy - b_rad, cx + b_rad, cy + b_rad], fill=col)
            for line in bl:
                d.text((margin_x + sc(38), y), line, font=f_bullet, fill=st["ink_body"])
                y += bul_line_h
            y += sc(14)

    return img.resize((width, height), Image.LANCZOS)


def render_cards(
    cards: list[dict],
    out_dir: pathlib.Path,
    width: int = W,
    height: int = H,
    *,
    brand: Any = None,
) -> dict[str, pathlib.Path]:
    """Render each distinct card to out_dir/<hash>.png; returns {key: path}. Key = card_key(c, brand=brand)."""
    out_dir.mkdir(parents=True, exist_ok=True)
    paths: dict[str, pathlib.Path] = {}
    suffix = "" if (width, height) == (W, H) else f"_{width}x{height}"
    for c in cards:
        role = c.get("role") or "content"
        k = card_key(c, brand=brand, role=role)
        out = out_dir / f"{k}{suffix}.png"
        paths[k] = out
        if not out.exists():
            render_card_image(c, width=width, height=height, brand=brand, role=role).save(out, format="PNG")
    return paths


def card_key(c: dict, *, brand: Any = None, role: str = "") -> str:
    eff_role = role or c.get("role") or "content"
    payload: dict[str, Any] = {k: c.get(k) for k in ("title", "kicker", "sub", "bullets")}
    if brand is not None:
        payload["_brand"] = brand.cache_fingerprint()
        payload["_role"] = eff_role
    sig = json.dumps(payload, sort_keys=True)
    return hashlib.sha1(sig.encode()).hexdigest()[:12]


_THANK_YOU_RE = re.compile(
    r"\bthank\s*you\b|\bthanks\b|\bgracias\b|\bmerci\b|\bvielen\s+dank\b|\bdanke\b|"
    r"\bobrigad[oa]\b|\bgrazie\b|\bbedankt\b|\bdziękujemy\b|ありがとう|谢谢|감사",
    re.I,
)


def is_thank_you_segment(seg) -> bool:
    """Return True if a Segment or card/slide dict already serves as a closing Thank You slide."""
    if isinstance(seg, dict):
        stype = seg.get("type", "card")
        title = seg.get("title") or ""
        kicker = seg.get("kicker") or ""
    else:
        stype = getattr(seg, "type", "")
        title = getattr(seg, "title", "") or ""
        kicker = getattr(seg, "kicker", "") or ""
    if stype not in ("card", "slide"):
        return False
    return bool(_THANK_YOU_RE.search(title) or _THANK_YOU_RE.search(kicker))


def thank_you_card(project_name: str = "", sub: str = "Thanks for watching.", title: str = "Thank you") -> dict:
    """Default closing Thank You card appended whenever a script doesn't end with one."""
    clean_title = (title or "").strip() or "Thank you"
    clean_sub = (sub or "").strip() or "Thanks for watching."
    return {
        "title": clean_title,
        "kicker": (project_name or "").strip()[:64],
        "sub": clean_sub,
        "bullets": [],
        "role": "closing",
    }
