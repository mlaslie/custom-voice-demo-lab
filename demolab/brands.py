"""Custom Brand Themes & Watermarks imported natively from PowerPoint (.pptx/.potx/.thmx) or Google Slides.

Each brand theme is persisted locally under `~/.demolab/brands/<brand_id>/`:
  - `brand.json`      — palette, fonts, card layout, watermark, and lower-third speaker badge settings
  - `logo.png`        — optional transparent PNG logo extracted from the template or uploaded manually
  - `intro_bg.png`    — optional clean placeholder-free 16:9 backdrop for opening cards
  - `content_bg.png`  — optional clean placeholder-free 16:9 backdrop for content/recap cards
  - `closing_bg.png`  — optional clean placeholder-free 16:9 backdrop for closing Thank You cards

Microsoft Office templates (`.pptx`, `.potx`, `.thmx`) are extracted 100% locally via `pptx_render` + `lxml`
with zero Google account or PowerPoint/LibreOffice dependency. Google Slides templates are extracted natively
from the Google Slides JSON AST via the `gslides` CLI (or a supplied JSON AST) with zero Microsoft Office
dependency.
"""
from __future__ import annotations

import hashlib
import io
import json
import pathlib
import re
import shutil
import subprocess
import tempfile
import threading
import time
import uuid
from typing import Any, Literal

import httpx
from PIL import Image, ImageDraw
from pydantic import BaseModel, Field, field_validator

from . import config, pptx_render, sources

_LOCK = threading.RLock()
_HEX_RE = re.compile(r"^#[0-9a-fA-F]{6}$")

BrandSourceKind = Literal["manual", "pptx", "potx", "thmx", "gslides"]
CardLayout = Literal["classic", "left_accent", "editorial", "template_backdrop"]
WatermarkPosition = Literal["bottom-right", "top-right", "bottom-left", "top-left"]
LowerThirdMode = Literal["intro_only", "all_segments"]

DEFAULT_ACCENTS = ["#4285F4", "#EA4335", "#FBBC04", "#34A853"]


def _new_brand_id() -> str:
    return "brd_" + uuid.uuid4().hex[:8]


def brands_root() -> pathlib.Path:
    return config.HOME / "brands"


def brand_dir(bid: str) -> pathlib.Path:
    if not re.fullmatch(r"brd_[0-9a-fA-F]{6,16}", bid):
        raise ValueError(f"Invalid brand id: {bid!r}")
    return brands_root() / bid


def normalize_hex(value: str | None, fallback: str = "") -> str:
    raw = (value or "").strip()
    if not raw:
        return fallback
    if not raw.startswith("#"):
        raw = "#" + raw
    if len(raw) == 4:
        raw = "#" + "".join(ch * 2 for ch in raw[1:])
    if not _HEX_RE.match(raw):
        return fallback
    return raw.upper()


def hex_to_rgb(hx: str, fallback: tuple[int, int, int] = (32, 33, 36)) -> tuple[int, int, int]:
    norm = normalize_hex(hx)
    if not norm:
        return fallback
    return int(norm[1:3], 16), int(norm[3:5], 16), int(norm[5:7], 16)


def rgb_to_hex(rgb: tuple[int, int, int]) -> str:
    r = max(0, min(255, int(rgb[0])))
    g = max(0, min(255, int(rgb[1])))
    b = max(0, min(255, int(rgb[2])))
    return f"#{r:02X}{g:02X}{b:02X}"


def luminance(hx_or_rgb: str | tuple[int, int, int]) -> float:
    rgb = hex_to_rgb(hx_or_rgb) if isinstance(hx_or_rgb, str) else hx_or_rgb
    return (0.2126 * rgb[0] + 0.7152 * rgb[1] + 0.0722 * rgb[2]) / 255.0


def is_dark(hx_or_rgb: str | tuple[int, int, int]) -> bool:
    return luminance(hx_or_rgb) < 0.46


def blend_hex(fg: str, bg: str, alpha: float) -> str:
    r1, g1, b1 = hex_to_rgb(fg)
    r2, g2, b2 = hex_to_rgb(bg)
    a = max(0.0, min(1.0, alpha))
    return rgb_to_hex((
        int(round(r1 * a + r2 * (1.0 - a))),
        int(round(g1 * a + g2 * (1.0 - a))),
        int(round(b1 * a + b2 * (1.0 - a))),
    ))


def _sample_region_rgb(im: Image.Image) -> tuple[int, int, int]:
    """Sample average RGB across the central text region of a backdrop image."""
    w, h = im.size
    crop = im.convert("RGB").crop((int(w * 0.12), int(h * 0.22), int(w * 0.85), int(h * 0.78)))
    small = crop.resize((24, 16), Image.BILINEAR)
    raw = small.tobytes()
    n = max(1, len(raw) // 3)
    return (
        sum(raw[0::3]) // n,
        sum(raw[1::3]) // n,
        sum(raw[2::3]) // n,
    )


def _has_visual_detail(im: Image.Image) -> bool:
    """Return True if a rendered backdrop contains artwork, non-white fill, gradients, or shapes."""
    small = im.convert("RGB").resize((48, 27), Image.BILINEAR)
    raw = small.tobytes()
    # Pure white flat canvas has no interesting template chrome
    non_white = sum(
        1 for i in range(0, len(raw), 3) if raw[i] < 248 or raw[i + 1] < 248 or raw[i + 2] < 248
    )
    return non_white >= 12


class BrandTheme(BaseModel):
    id: str = Field(default_factory=_new_brand_id)
    name: str
    source_kind: BrandSourceKind = "manual"
    source_ref: str = ""

    # Palette
    bg_color: str = "#FFFFFF"
    intro_bg_color: str = ""
    closing_bg_color: str = ""
    text_color: str = "#202124"
    intro_text_color: str = ""
    closing_text_color: str = ""
    sub_color: str = "#5F6368"
    kicker_color: str = "#1A73E8"
    footer_color: str = "#E8F0FE"
    accent_colors: list[str] = Field(default_factory=lambda: list(DEFAULT_ACCENTS))

    # Typography & card layout
    heading_font: str = ""
    body_font: str = ""
    card_layout: CardLayout = "classic"
    show_top_bar: bool = True
    show_dots: bool = True

    # Logo & watermark
    logo_file: str = ""
    watermark_enabled: bool = True
    watermark_position: WatermarkPosition = "bottom-right"
    watermark_opacity: float = 0.85
    watermark_scale: float = 0.11
    watermark_on_cards: bool = True
    watermark_on_slides: bool = False
    watermark_on_live: bool = True

    # Extracted placeholder-free layout backdrops (filenames inside brand_dir(id))
    intro_bg_file: str = ""
    content_bg_file: str = ""
    closing_bg_file: str = ""
    backdrop_has_logo: bool = False

    # Lower-third speaker badge
    lower_third_enabled: bool = False
    speaker_name: str = ""
    speaker_title: str = ""
    lower_third_mode: LowerThirdMode = "intro_only"

    created_at: float = Field(default_factory=time.time)
    updated_at: float = Field(default_factory=time.time)

    @field_validator("bg_color", "text_color", "sub_color", "kicker_color", "footer_color", mode="before")
    @classmethod
    def _val_req_hex(cls, v: Any) -> str:
        norm = normalize_hex(str(v or ""))
        if not norm:
            raise ValueError(f"Expected #RRGGBB hex color, got {v!r}")
        return norm

    @field_validator("intro_bg_color", "closing_bg_color", "intro_text_color", "closing_text_color", mode="before")
    @classmethod
    def _val_opt_hex(cls, v: Any) -> str:
        return normalize_hex(str(v or ""), fallback="")

    @field_validator("accent_colors", mode="before")
    @classmethod
    def _val_accents(cls, v: Any) -> list[str]:
        if not isinstance(v, list):
            return list(DEFAULT_ACCENTS)
        out = [h for item in v if (h := normalize_hex(str(item or "")))]
        return out[:6] or list(DEFAULT_ACCENTS)

    @field_validator("watermark_opacity")
    @classmethod
    def _clamp_opacity(cls, v: float) -> float:
        return round(max(0.05, min(1.0, float(v))), 2)

    @field_validator("watermark_scale")
    @classmethod
    def _clamp_scale(cls, v: float) -> float:
        return round(max(0.04, min(0.28, float(v))), 3)

    def asset_path(self, filename: str) -> pathlib.Path | None:
        if not filename:
            return None
        safe = pathlib.Path(filename).name
        p = brand_dir(self.id) / safe
        return p if p.is_file() else None

    def primary_accent(self) -> str:
        return self.accent_colors[0] if self.accent_colors else "#1A73E8"

    def cache_fingerprint(self) -> str:
        payload = self.model_dump(exclude={"created_at"})
        return hashlib.sha1(json.dumps(payload, sort_keys=True).encode()).hexdigest()[:12]


# ---- Persistence --------------------------------------------------------------------------------

def _save(theme: BrandTheme) -> BrandTheme:
    with _LOCK:
        d = brand_dir(theme.id)
        d.mkdir(parents=True, exist_ok=True)
        theme.updated_at = time.time()
        dest = d / "brand.json"
        tmp = d / "brand.json.tmp"
        tmp.write_text(theme.model_dump_json(indent=2), encoding="utf-8")
        tmp.replace(dest)
        return theme


def list_brands() -> list[BrandTheme]:
    root = brands_root()
    if not root.is_dir():
        return []
    out: list[BrandTheme] = []
    for sub in sorted(root.iterdir()):
        f = sub / "brand.json"
        if f.is_file():
            try:
                out.append(BrandTheme.model_validate_json(f.read_text(encoding="utf-8")))
            except Exception:
                continue
    out.sort(key=lambda b: b.updated_at, reverse=True)
    return out


def get_brand(bid: str) -> BrandTheme:
    f = brand_dir(bid) / "brand.json"
    if not f.is_file():
        raise KeyError(bid)
    return BrandTheme.model_validate_json(f.read_text(encoding="utf-8"))


def create_brand(name: str, **overrides: Any) -> BrandTheme:
    clean = (name or "").strip() or "Custom Brand"
    theme = BrandTheme(name=clean, **overrides)
    return _save(theme)


def update_brand(bid: str, patch: dict[str, Any]) -> BrandTheme:
    with _LOCK:
        cur = get_brand(bid)
        data = cur.model_dump()
        for k, v in patch.items():
            if k in ("id", "created_at"):
                continue
            if k in data and v is not None:
                data[k] = v
        updated = BrandTheme.model_validate(data)
        return _save(updated)


def delete_brand(bid: str) -> None:
    with _LOCK:
        d = brand_dir(bid)
        if not d.exists():
            raise KeyError(bid)
        shutil.rmtree(d)
        # Clear default_brand_id if it pointed here
        st = config.load()
        if st.default_brand_id == bid:
            config.update(default_brand_id="")


def save_brand_logo(bid: str, raw_bytes: bytes, filename: str = "logo.png") -> BrandTheme:
    with _LOCK:
        cur = get_brand(bid)
        d = brand_dir(bid)
        d.mkdir(parents=True, exist_ok=True)
        if filename.lower().endswith(".svg"):
            import resvg_py
            png_bytes = resvg_py.svg_to_bytes(svg_string=raw_bytes.decode("utf-8", errors="ignore"), width=512)
            im = Image.open(io.BytesIO(png_bytes)).convert("RGBA")
        else:
            im = Image.open(io.BytesIO(raw_bytes)).convert("RGBA")
        # Trim transparent border cleanly while preserving aspect ratio
        bbox = im.getbbox()
        if bbox:
            im = im.crop(bbox)
        out = d / "logo.png"
        im.save(out, format="PNG")
        cur.logo_file = "logo.png"
        cur.watermark_enabled = True
        return _save(cur)


def resolve_for_project(p, st: config.Settings | None = None) -> BrandTheme | None:
    """Resolve the active BrandTheme for a project (`brand_id='none'` disables branding cleanly)."""
    pid_brand = (getattr(p, "brand_id", "") or "").strip()
    if pid_brand.lower() == "none":
        return None
    target_id = pid_brand or ((st or config.load()).default_brand_id or "").strip()
    if not target_id or target_id.lower() == "none":
        return None
    try:
        return get_brand(target_id)
    except (KeyError, ValueError):
        return None


# ---- Native Microsoft Office Importer (.pptx / .potx / .thmx) -----------------------------------

def _pick_theme_palette(colors: dict[str, str]) -> dict[str, Any]:
    """Derive clean brand colors from an OOXML or Google Slides color scheme map."""
    lt1 = normalize_hex(colors.get("lt1"), "#FFFFFF")
    dk1 = normalize_hex(colors.get("dk1"), "#202124")
    lt2 = normalize_hex(colors.get("lt2"), "#F1F5F9")
    dk2 = normalize_hex(colors.get("dk2"), "#1E293B")
    accents: list[str] = []
    for k in ("accent1", "accent2", "accent3", "accent4", "accent5", "accent6"):
        c = normalize_hex(colors.get(k))
        if c and c not in accents:
            accents.append(c)
    if not accents:
        accents = list(DEFAULT_ACCENTS)

    # Ensure bg_color is the lighter neutral and text_color contrasts against it
    bg = lt1 if luminance(lt1) >= luminance(dk1) else dk1
    ink = dk1 if is_dark(dk1) else "#202124"
    if abs(luminance(bg) - luminance(ink)) < 0.35:
        ink = "#FFFFFF" if is_dark(bg) else "#111827"
    sub = blend_hex(ink, bg, 0.70)
    kicker = accents[0]
    if abs(luminance(kicker) - luminance(bg)) < 0.22:
        kicker = dk2 if not is_dark(bg) else "#93C5FD"
    footer = blend_hex(accents[0], bg, 0.14) if not is_dark(bg) else blend_hex(accents[0], bg, 0.24)
    return {
        "bg_color": bg,
        "text_color": ink,
        "sub_color": sub,
        "kicker_color": kicker,
        "footer_color": footer,
        "accent_colors": accents[:4],
        "dk2": dk2,
        "lt2": lt2,
    }


def _contrast_ink_for_bg(bg_hex: str, preferred_dark: str, preferred_light: str = "#FFFFFF") -> str:
    return preferred_light if is_dark(bg_hex) else preferred_dark


def import_from_pptx(
    path: str | pathlib.Path,
    *,
    name: str = "",
    speaker_name: str = "",
    speaker_title: str = "",
    set_as_default: bool = False,
) -> BrandTheme:
    """Natively import a BrandTheme from a local `.pptx`, `.potx`, or `.thmx` file (100% offline)."""
    src = pathlib.Path(path).expanduser()
    if not src.is_file():
        raise FileNotFoundError(f"PowerPoint template not found: {src}")
    ext = src.suffix.lower().lstrip(".")
    if ext not in ("pptx", "potx", "thmx"):
        raise ValueError(f"Unsupported PowerPoint template extension '.{ext}'; expected .pptx, .potx, or .thmx.")

    extracted = pptx_render.extract_pptx_brand_assets(src)
    pal = _pick_theme_palette(extracted["colors"])

    brand_name = (name or "").strip() or re.sub(r"[-_]+", " ", src.stem).strip().title() or "PowerPoint Brand"
    theme = BrandTheme(
        name=brand_name,
        source_kind=ext,  # type: ignore[arg-type]
        source_ref=str(src),
        bg_color=pal["bg_color"],
        text_color=pal["text_color"],
        sub_color=pal["sub_color"],
        kicker_color=pal["kicker_color"],
        footer_color=pal["footer_color"],
        accent_colors=pal["accent_colors"],
        heading_font=extracted.get("major_font") or "",
        body_font=extracted.get("minor_font") or "",
        watermark_position=extracted.get("logo_corner") or "bottom-right",
        speaker_name=speaker_name.strip(),
        speaker_title=speaker_title.strip(),
        lower_third_enabled=bool(speaker_name.strip()),
    )

    d = brand_dir(theme.id)
    d.mkdir(parents=True, exist_ok=True)

    logo_png: bytes | None = extracted.get("logo_png")
    if logo_png:
        im_logo = Image.open(io.BytesIO(logo_png)).convert("RGBA")
        bbox = im_logo.getbbox()
        if bbox:
            im_logo = im_logo.crop(bbox)
        im_logo.save(d / "logo.png", format="PNG")
        theme.logo_file = "logo.png"
        theme.watermark_enabled = True
    else:
        theme.watermark_enabled = False

    backdrops: dict[str, Image.Image] = extracted.get("backdrops") or {}
    saved_any_backdrop = False
    for role, field_name, bg_field, ink_field in (
        ("intro", "intro_bg_file", "intro_bg_color", "intro_text_color"),
        ("content", "content_bg_file", "bg_color", "text_color"),
        ("closing", "closing_bg_file", "closing_bg_color", "closing_text_color"),
    ):
        im_bg = backdrops.get(role)
        if im_bg is None:
            continue
        avg_rgb = _sample_region_rgb(im_bg)
        avg_hex = rgb_to_hex(avg_rgb)
        if _has_visual_detail(im_bg):
            fname = f"{role}_bg.png"
            im_bg.save(d / fname, format="PNG")
            setattr(theme, field_name, fname)
            saved_any_backdrop = True
        if role in ("intro", "closing"):
            setattr(theme, bg_field, avg_hex)
            setattr(theme, ink_field, _contrast_ink_for_bg(avg_hex, pal["text_color"], "#FFFFFF"))
        else:
            theme.bg_color = avg_hex
            theme.text_color = _contrast_ink_for_bg(avg_hex, pal["text_color"], "#FFFFFF")
            theme.sub_color = blend_hex(theme.text_color, theme.bg_color, 0.72)

    if saved_any_backdrop:
        theme.card_layout = "template_backdrop"
        # Only skip card watermark if the extracted master/layout backdrop already bakes the logo in
        baked = bool(logo_png and extracted.get("logo_in_master"))
        theme.backdrop_has_logo = baked
        theme.watermark_on_cards = not baked
    else:
        theme.card_layout = "left_accent"

    _save(theme)
    if set_as_default:
        config.update(default_brand_id=theme.id)
    return theme


# ---- Native Google Slides Importer (URL / ID / AST JSON) ----------------------------------------

def _gslides_rgb_to_hex(rgb_obj: dict[str, Any] | None) -> str:
    if not isinstance(rgb_obj, dict):
        return ""
    r = int(round(float(rgb_obj.get("red", 0.0)) * 255))
    g = int(round(float(rgb_obj.get("green", 0.0)) * 255))
    b = int(round(float(rgb_obj.get("blue", 0.0)) * 255))
    return rgb_to_hex((r, g, b))


def _gslides_resolve_color(color_obj: dict[str, Any] | None, scheme: dict[str, str]) -> str:
    if not isinstance(color_obj, dict):
        return ""
    if "rgbColor" in color_obj:
        return _gslides_rgb_to_hex(color_obj["rgbColor"])
    if "opaqueColor" in color_obj:
        return _gslides_resolve_color(color_obj["opaqueColor"], scheme)
    tc = color_obj.get("themeColor")
    if isinstance(tc, str):
        mapping = {
            "DARK1": "dk1", "LIGHT1": "lt1", "DARK2": "dk2", "LIGHT2": "lt2",
            "ACCENT1": "accent1", "ACCENT2": "accent2", "ACCENT3": "accent3",
            "ACCENT4": "accent4", "ACCENT5": "accent5", "ACCENT6": "accent6",
            "TEXT1": "dk1", "BACKGROUND1": "lt1", "TEXT2": "dk2", "BACKGROUND2": "lt2",
        }
        return scheme.get(mapping.get(tc.upper(), ""), "")
    return ""


def _gslides_page_bg(page: dict[str, Any], scheme: dict[str, str]) -> str:
    bg = page.get("pageProperties", {}).get("pageBackgroundFill", {})
    solid = bg.get("solidFill", {})
    return _gslides_resolve_color(solid.get("color"), scheme)


def _gslides_element_bounds_norm(
    el: dict[str, Any],
    page_w: float,
    page_h: float,
) -> tuple[float, float, float, float]:
    sz = el.get("size", {})
    w_emu = float(sz.get("width", {}).get("magnitude", 0.0))
    h_emu = float(sz.get("height", {}).get("magnitude", 0.0))
    tr = el.get("transform", {})
    sx = float(tr.get("scaleX", 1.0))
    sy = float(tr.get("scaleY", 1.0))
    tx = float(tr.get("translateX", 0.0))
    ty = float(tr.get("translateY", 0.0))
    w = abs(w_emu * sx)
    h = abs(h_emu * sy)
    return (
        tx / max(page_w, 1.0),
        ty / max(page_h, 1.0),
        w / max(page_w, 1.0),
        h / max(page_h, 1.0),
    )


def _gslides_shape_has_text(el: dict[str, Any]) -> bool:
    for te in el.get("shape", {}).get("text", {}).get("textElements", []):
        if (te.get("textRun", {}).get("content") or "").strip():
            return True
    return False


def _render_gslides_backdrop(
    page: dict[str, Any],
    *,
    bg_hex: str,
    scheme: dict[str, str],
    page_w: float,
    page_h: float,
    logo_im: Image.Image | None,
    logo_norm_box: tuple[float, float, float, float] | None,
    width: int = 1920,
    height: int = 1080,
) -> Image.Image:
    """Render a clean placeholder-free 16:9 backdrop from a Google Slides page's background & decorative shapes."""
    im = Image.new("RGBA", (width, height), (*hex_to_rgb(bg_hex, (255, 255, 255)), 255))
    draw = ImageDraw.Draw(im)

    for el in page.get("pageElements", []):
        if "shape" not in el:
            continue
        if _gslides_shape_has_text(el):
            continue
        if el.get("shape", {}).get("placeholder"):
            continue
        sp = el.get("shape", {}).get("shapeProperties", {})
        fill = sp.get("shapeBackgroundFill", {})
        if fill.get("propertyState") == "NOT_RENDERED":
            continue
        solid = fill.get("solidFill", {})
        col_hex = _gslides_resolve_color(solid.get("color"), scheme)
        if not col_hex:
            continue
        alpha = float(solid.get("alpha", 1.0))
        nx, ny, nw, nh = _gslides_element_bounds_norm(el, page_w, page_h)
        if nw <= 0.001 or nh <= 0.001:
            continue
        x0, y0 = int(round(nx * width)), int(round(ny * height))
        x1, y1 = int(round((nx + nw) * width)), int(round((ny + nh) * height))
        rgba = (*hex_to_rgb(col_hex), max(0, min(255, int(round(alpha * 255)))))
        stype = (el.get("shape", {}).get("shapeType") or "RECTANGLE").upper()
        if stype == "ELLIPSE":
            draw.ellipse([x0, y0, x1, y1], fill=rgba)
        elif stype == "ROUND_RECTANGLE":
            rad = max(4, min(x1 - x0, y1 - y0) // 6)
            draw.rounded_rectangle([x0, y0, x1, y1], radius=rad, fill=rgba)
        else:
            draw.rectangle([x0, y0, x1, y1], fill=rgba)

    if logo_im is not None and logo_norm_box is not None:
        nx, ny, nw, nh = logo_norm_box
        tw = max(24, int(round(nw * width)))
        th = max(24, int(round(nh * height)))
        resized = logo_im.copy()
        resized.thumbnail((tw, th), Image.LANCZOS)
        px = int(round(nx * width))
        py = int(round(ny * height))
        im.alpha_composite(resized, (max(0, min(width - resized.width, px)), max(0, min(height - resized.height, py))))

    return im.convert("RGB")


def _extract_gslides_scheme(ast: dict[str, Any]) -> dict[str, str]:
    scheme: dict[str, str] = {}
    masters = ast.get("masters") or []
    if masters:
        colors = masters[0].get("pageProperties", {}).get("colorScheme", {}).get("colors") or []
        key_map = {
            "DARK1": "dk1", "LIGHT1": "lt1", "DARK2": "dk2", "LIGHT2": "lt2",
            "ACCENT1": "accent1", "ACCENT2": "accent2", "ACCENT3": "accent3",
            "ACCENT4": "accent4", "ACCENT5": "accent5", "ACCENT6": "accent6",
        }
        for c in colors:
            t = (c.get("type") or "").upper()
            hx = _gslides_rgb_to_hex(c.get("color", {}).get("rgbColor"))
            if t in key_map and hx:
                scheme[key_map[t]] = hx
    return scheme


def _fetch_gslides_ast_and_images(pres_id: str) -> tuple[dict[str, Any], dict[str, bytes]]:
    cli = sources._find_gslides_cli()
    if not cli:
        raise ValueError(
            "Google Slides CLI (`gslides`) is not installed. Connect the Google Slides plugin "
            "or pass a pre-exported Google Slides JSON AST."
        )
    r = subprocess.run([cli, "readonly", "info", pres_id, "--json"], capture_output=True, text=True, timeout=60)
    if r.returncode != 0 or not r.stdout.strip().startswith("{"):
        detail = (r.stderr or r.stdout).strip()[:300]
        raise ValueError(f"Could not read Google Slides presentation {pres_id}: {detail or 'auth required'}")
    ast = json.loads(r.stdout)

    # Try downloading embedded logo images via contentUrl (short-lived signed URLs from Slides API)
    images: dict[str, bytes] = {}
    for collection in (ast.get("masters") or [], ast.get("layouts") or [], (ast.get("slides") or [])[:4]):
        for page in collection:
            for el in page.get("pageElements", []):
                img = el.get("image")
                if not img:
                    continue
                url = img.get("contentUrl") or img.get("sourceUrl") or ""
                eid = el.get("objectId") or ""
                if url and eid and eid not in images:
                    try:
                        resp = httpx.get(url, timeout=15.0, follow_redirects=True)
                        if resp.status_code == 200 and resp.content:
                            images[eid] = resp.content
                    except Exception:
                        continue
    return ast, images


def import_from_gslides(
    url_or_id: str,
    *,
    name: str = "",
    ast_json: dict[str, Any] | None = None,
    logo_bytes: bytes | None = None,
    speaker_name: str = "",
    speaker_title: str = "",
    set_as_default: bool = False,
) -> BrandTheme:
    """Natively import a BrandTheme from a Google Slides URL/ID or JSON AST (zero Microsoft Office required)."""
    raw_ref = (url_or_id or "").strip()
    pres_id = sources.extract_gslides_id(raw_ref) or (
        raw_ref if re.fullmatch(r"[A-Za-z0-9_-]{12,}", raw_ref) else None
    )
    if ast_json is None:
        if not pres_id:
            raise ValueError(f"Provide a Google Slides URL or presentation ID, got {url_or_id!r}.")
        ast, fetched_images = _fetch_gslides_ast_and_images(pres_id)
    else:
        ast = ast_json
        pres_id = pres_id or ast.get("presentationId") or "gslides_ast"
        fetched_images = {}

    scheme = _extract_gslides_scheme(ast)
    pal = _pick_theme_palette(scheme)

    ps = ast.get("pageSize") or {}
    page_w = float(ps.get("width", {}).get("magnitude", 9144000.0))
    page_h = float(ps.get("height", {}).get("magnitude", 5143500.0))

    slides = ast.get("slides") or []
    masters = ast.get("masters") or []
    layouts = ast.get("layouts") or []

    # Discover actual fonts & custom accent colors used across slides/masters/layouts
    font_weights: list[tuple[float, str]] = []
    custom_accents: list[str] = []
    for page in [*slides[:5], *masters[:1], *layouts[:4]]:
        for el in page.get("pageElements", []):
            sh = el.get("shape")
            if not sh:
                continue
            # Decorative non-text shape fill colors make great brand accent candidates
            if not _gslides_shape_has_text(el):
                c = _gslides_resolve_color(
                    sh.get("shapeProperties", {}).get("shapeBackgroundFill", {}).get("solidFill", {}).get("color"),
                    scheme,
                )
                if c and c not in ("#FFFFFF", "#000000") and c not in custom_accents:
                    custom_accents.append(c)
            for te in sh.get("text", {}).get("textElements", []):
                tr = te.get("textRun")
                if not tr or not (tr.get("content") or "").strip():
                    continue
                st = tr.get("style") or {}
                fam = (st.get("fontFamily") or "").strip()
                fs = float((st.get("fontSize") or {}).get("magnitude") or 16.0)
                if fam:
                    font_weights.append((fs, fam))

    heading_font = ""
    body_font = ""
    if font_weights:
        font_weights.sort(key=lambda x: x[0], reverse=True)
        heading_font = font_weights[0][1]
        for fs, fam in reversed(font_weights):
            if fs <= 24.0:
                body_font = fam
                break
        if not body_font:
            body_font = heading_font

    # Find best corner logo image across master -> layouts -> slides
    best_logo: tuple[float, bytes, str, tuple[float, float, float, float]] | None = None
    search_pages = [
        *[(0, p) for p in masters[:1]],
        *[(1, p) for p in layouts[:4]],
        *[(2, p) for p in slides[:4]],
    ]
    for prio, page in search_pages:
        for el in page.get("pageElements", []):
            if "image" not in el:
                continue
            eid = el.get("objectId") or ""
            raw_img = fetched_images.get(eid)
            if raw_img is None:
                continue
            nx, ny, nw, nh = _gslides_element_bounds_norm(el, page_w, page_h)
            area = nw * nh
            if area > 0.38 or area < 0.0005:
                continue
            cx, cy = nx + nw / 2.0, ny + nh / 2.0
            corner = f"{'top' if cy < 0.5 else 'bottom'}-{'left' if cx < 0.5 else 'right'}"
            score = (20.0 - prio * 3.0) + (4.0 if (cx < 0.3 or cx > 0.7) else 0.0) + (4.0 if (cy < 0.25 or cy > 0.75) else 0.0)
            if best_logo is None or score > best_logo[0]:
                best_logo = (score, raw_img, corner, (nx, ny, nw, nh))

    logo_im: Image.Image | None = None
    logo_corner = "bottom-right"
    logo_box: tuple[float, float, float, float] | None = None
    if logo_bytes is not None:
        logo_im = Image.open(io.BytesIO(logo_bytes)).convert("RGBA")
        bbox = logo_im.getbbox()
        if bbox:
            logo_im = logo_im.crop(bbox)
    elif best_logo is not None:
        try:
            logo_im = Image.open(io.BytesIO(best_logo[1])).convert("RGBA")
            bbox = logo_im.getbbox()
            if bbox:
                logo_im = logo_im.crop(bbox)
            logo_corner = best_logo[2]
            logo_box = best_logo[3]
        except Exception:
            logo_im = None

    # Determine intro, content, and closing pages & background colors
    intro_page = slides[0] if slides else (layouts[0] if layouts else {})
    content_page = slides[1] if len(slides) >= 2 else (slides[0] if slides else {})
    closing_page = slides[-1] if len(slides) >= 3 else intro_page

    intro_bg = _gslides_page_bg(intro_page, scheme) or pal["bg_color"]
    content_bg = _gslides_page_bg(content_page, scheme) or pal["bg_color"]
    closing_bg = _gslides_page_bg(closing_page, scheme) or intro_bg

    # Merge custom decorative shape colors ahead of default Google scheme accents
    merged_accents = list(dict.fromkeys([*custom_accents, *pal["accent_colors"]]))[:4]
    if not merged_accents:
        merged_accents = list(DEFAULT_ACCENTS)

    content_ink = _contrast_ink_for_bg(content_bg, pal["text_color"], "#FFFFFF")
    intro_ink = _contrast_ink_for_bg(intro_bg, pal["text_color"], "#FFFFFF")
    closing_ink = _contrast_ink_for_bg(closing_bg, pal["text_color"], "#FFFFFF")
    kicker_col = merged_accents[0]
    if abs(luminance(kicker_col) - luminance(content_bg)) < 0.22 and len(merged_accents) > 1:
        kicker_col = merged_accents[1]

    brand_name = (name or "").strip() or (ast.get("title") or "").strip() or "Google Slides Brand"
    ref_url = (
        raw_ref
        if raw_ref.startswith("http")
        else f"https://docs.google.com/presentation/d/{pres_id}/edit"
    )

    theme = BrandTheme(
        name=brand_name,
        source_kind="gslides",
        source_ref=ref_url,
        bg_color=content_bg,
        intro_bg_color=intro_bg,
        closing_bg_color=closing_bg,
        text_color=content_ink,
        intro_text_color=intro_ink,
        closing_text_color=closing_ink,
        sub_color=blend_hex(content_ink, content_bg, 0.72),
        kicker_color=kicker_col,
        footer_color=blend_hex(merged_accents[0], content_bg, 0.16),
        accent_colors=merged_accents,
        heading_font=heading_font,
        body_font=body_font,
        watermark_position=logo_corner,  # type: ignore[arg-type]
        speaker_name=speaker_name.strip(),
        speaker_title=speaker_title.strip(),
        lower_third_enabled=bool(speaker_name.strip()),
    )

    d = brand_dir(theme.id)
    d.mkdir(parents=True, exist_ok=True)
    if logo_im is not None:
        logo_im.save(d / "logo.png", format="PNG")
        theme.logo_file = "logo.png"
        theme.watermark_enabled = True
    else:
        theme.watermark_enabled = False

    # Render clean placeholder-free native 16:9 backdrops from Google Slides pages
    saved_any = False
    for role, page, bg_hex, field_name in (
        ("intro", intro_page, intro_bg, "intro_bg_file"),
        ("content", content_page, content_bg, "content_bg_file"),
        ("closing", closing_page, closing_bg, "closing_bg_file"),
    ):
        if not page:
            continue
        im_bg = _render_gslides_backdrop(
            page,
            bg_hex=bg_hex,
            scheme=scheme,
            page_w=page_w,
            page_h=page_h,
            logo_im=logo_im if logo_box is not None else None,
            logo_norm_box=logo_box,
        )
        if _has_visual_detail(im_bg):
            fname = f"{role}_bg.png"
            im_bg.save(d / fname, format="PNG")
            setattr(theme, field_name, fname)
            saved_any = True

    if saved_any:
        theme.card_layout = "template_backdrop"
        theme.backdrop_has_logo = bool(logo_im is not None and logo_box is not None)
        theme.watermark_on_cards = not theme.backdrop_has_logo
    else:
        theme.card_layout = "left_accent"

    _save(theme)
    if set_as_default:
        config.update(default_brand_id=theme.id)
    return theme
