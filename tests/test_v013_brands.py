"""Tests for v0.13.0 Custom Brand Themes & Watermarks (native PowerPoint .pptx/.potx/.thmx & Google Slides)."""
from __future__ import annotations

import io
import pathlib
import zipfile

from fastapi.testclient import TestClient
from lxml import etree
from PIL import Image, ImageDraw
from pptx import Presentation
from pptx.dml.color import RGBColor
from pptx.enum.shapes import MSO_SHAPE
from pptx.util import Inches

from demolab import api, brands, cards, compose, config, jobs, pipeline, store
from demolab.models import Segment


def _make_logo_png(color: tuple[int, int, int] = (0, 209, 255)) -> bytes:
    im = Image.new("RGBA", (240, 80), (0, 0, 0, 0))
    d = ImageDraw.Draw(im)
    d.rounded_rectangle([8, 8, 72, 72], radius=16, fill=(*color, 255))
    d.rounded_rectangle([88, 22, 228, 58], radius=10, fill=(255, 255, 255, 240))
    buf = io.BytesIO()
    im.save(buf, format="PNG")
    return buf.getvalue()


def _build_sample_pptx(dest: pathlib.Path, *, as_potx: bool = False) -> pathlib.Path:
    """Create a real 16:9 PowerPoint template with custom theme1.xml, master logo, and dark/light slides."""
    prs = Presentation()
    prs.slide_width = Inches(13.333)
    prs.slide_height = Inches(7.5)

    logo_path = dest.with_suffix(".logo.png")
    logo_path.write_bytes(_make_logo_png((0, 209, 255)))

    # Slide 1: Dark navy cover slide with accent stripe & corner logo
    s1 = prs.slides.add_slide(prs.slide_layouts[0])
    bg1 = s1.background.fill
    bg1.solid()
    bg1.fore_color.rgb = RGBColor(0x0B, 0x13, 0x2B)
    bar1 = s1.shapes.add_shape(MSO_SHAPE.RECTANGLE, Inches(0), Inches(0), Inches(13.333), Inches(0.18))
    bar1.fill.solid()
    bar1.fill.fore_color.rgb = RGBColor(0x00, 0xD1, 0xFF)
    bar1.line.fill.background()
    s1.shapes.add_picture(str(logo_path), Inches(11.3), Inches(6.6), width=Inches(1.6))
    s1.shapes.title.text = "Placeholder Cover Title"

    # Slide 2: Crisp light content slide with left vertical accent bar & corner logo
    s2 = prs.slides.add_slide(prs.slide_layouts[1])
    bg2 = s2.background.fill
    bg2.solid()
    bg2.fore_color.rgb = RGBColor(0xF8, 0xFA, 0xFC)
    bar2 = s2.shapes.add_shape(MSO_SHAPE.RECTANGLE, Inches(0), Inches(0), Inches(0.22), Inches(7.5))
    bar2.fill.solid()
    bar2.fill.fore_color.rgb = RGBColor(0x0B, 0x13, 0x2B)
    bar2.line.fill.background()
    s2.shapes.add_picture(str(logo_path), Inches(11.3), Inches(6.6), width=Inches(1.6))
    s2.shapes.title.text = "Placeholder Content Heading"

    # Slide 3: Dark closing slide
    s3 = prs.slides.add_slide(prs.slide_layouts[0])
    bg3 = s3.background.fill
    bg3.solid()
    bg3.fore_color.rgb = RGBColor(0x0B, 0x13, 0x2B)
    s3.shapes.add_picture(str(logo_path), Inches(11.3), Inches(6.6), width=Inches(1.6))
    s3.shapes.title.text = "Thank You"

    tmp_pptx = dest.with_suffix(".tmp.pptx")
    prs.save(str(tmp_pptx))

    # Patch theme1.xml inside the OOXML zip to use custom corporate palette & fonts (and .potx content type if requested)
    with zipfile.ZipFile(tmp_pptx, "r") as zin, zipfile.ZipFile(dest, "w", zipfile.ZIP_DEFLATED) as zout:
        for item in zin.infolist():
            raw = zin.read(item.filename)
            if item.filename == "ppt/theme/theme1.xml":
                root = etree.fromstring(raw)
                ns = {"a": "http://schemas.openxmlformats.org/drawingml/2006/main"}
                clr_map = {
                    "dk1": "0B132B", "lt1": "F8FAFC", "dk2": "1C2541", "lt2": "E2E8F0",
                    "accent1": "00D1FF", "accent2": "FF6B6B", "accent3": "38BDF8", "accent4": "34D399",
                }
                clr_scheme = root.find(".//a:clrScheme", ns)
                if clr_scheme is not None:
                    for tag, hx in clr_map.items():
                        node = clr_scheme.find(f"a:{tag}", ns)
                        if node is not None:
                            for ch in list(node):
                                node.remove(ch)
                            el = etree.SubElement(node, "{http://schemas.openxmlformats.org/drawingml/2006/main}srgbClr")
                            el.set("val", hx)
                for path_expr, fam in ((".//a:majorFont/a:latin", "Georgia"), (".//a:minorFont/a:latin", "Arial")):
                    fn = root.find(path_expr, ns)
                    if fn is not None:
                        fn.set("typeface", fam)
                raw = etree.tostring(root, xml_declaration=True, encoding="UTF-8")
            elif as_potx and item.filename == "[Content_Types].xml":
                raw = raw.replace(
                    b"presentationml.presentation.main+xml",
                    b"presentationml.template.main+xml",
                )
            zout.writestr(item, raw)
    tmp_pptx.unlink(missing_ok=True)
    logo_path.unlink(missing_ok=True)
    return dest


def _build_sample_thmx(dest: pathlib.Path) -> pathlib.Path:
    xml = b"""<?xml version="1.0" encoding="UTF-8"?>
<a:theme xmlns:a="http://schemas.openxmlformats.org/drawingml/2006/main" name="CustomOfficeTheme">
  <a:themeElements>
    <a:clrScheme name="Custom">
      <a:dk1><a:srgbClr val="111827"/></a:dk1>
      <a:lt1><a:srgbClr val="FFFFFF"/></a:lt1>
      <a:dk2><a:srgbClr val="1E3A8A"/></a:dk2>
      <a:lt2><a:srgbClr val="F3F4F6"/></a:lt2>
      <a:accent1><a:srgbClr val="7C3AED"/></a:accent1>
      <a:accent2><a:srgbClr val="EC4899"/></a:accent2>
      <a:accent3><a:srgbClr val="14B8A6"/></a:accent3>
      <a:accent4><a:srgbClr val="F59E0B"/></a:accent4>
    </a:clrScheme>
    <a:fontScheme name="CustomFonts">
      <a:majorFont><a:latin typeface="Georgia"/></a:majorFont>
      <a:minorFont><a:latin typeface="Helvetica Neue"/></a:minorFont>
    </a:fontScheme>
  </a:themeElements>
</a:theme>"""
    with zipfile.ZipFile(dest, "w", zipfile.ZIP_DEFLATED) as zf:
        zf.writestr("theme/theme/theme1.xml", xml)
    return dest


def _sample_gslides_ast() -> dict:
    return {
        "presentationId": "1AbCdEfGhIjKlMnOpQrStUvWxYz",
        "title": "Solstice AI Brand Template",
        "pageSize": {
            "width": {"magnitude": 9144000, "unit": "EMU"},
            "height": {"magnitude": 5143500, "unit": "EMU"},
        },
        "masters": [
            {
                "pageProperties": {
                    "colorScheme": {
                        "colors": [
                            {"type": "DARK1", "color": {"rgbColor": {"red": 0.06, "green": 0.18, "blue": 0.15}}},
                            {"type": "LIGHT1", "color": {"rgbColor": {"red": 0.98, "green": 0.97, "blue": 0.95}}},
                            {"type": "ACCENT1", "color": {"rgbColor": {"red": 0.91, "green": 0.71, "blue": 0.30}}},
                            {"type": "ACCENT2", "color": {"rgbColor": {"red": 0.16, "green": 0.62, "blue": 0.56}}},
                        ]
                    }
                },
                "pageElements": [],
            }
        ],
        "slides": [
            {
                "objectId": "p_cover",
                "pageProperties": {
                    "pageBackgroundFill": {
                        "solidFill": {"color": {"rgbColor": {"red": 0.059, "green": 0.180, "blue": 0.149}}}
                    }
                },
                "pageElements": [
                    {
                        "objectId": "gold_bar",
                        "size": {"width": {"magnitude": 9144000}, "height": {"magnitude": 130000}},
                        "transform": {"scaleX": 1, "scaleY": 1, "translateX": 0, "translateY": 0},
                        "shape": {
                            "shapeType": "RECTANGLE",
                            "shapeProperties": {
                                "shapeBackgroundFill": {
                                    "solidFill": {"color": {"rgbColor": {"red": 0.914, "green": 0.706, "blue": 0.298}}}
                                }
                            },
                        },
                    },
                    {
                        "objectId": "cover_txt",
                        "shape": {
                            "shapeType": "TEXT_BOX",
                            "text": {
                                "textElements": [
                                    {"textRun": {"content": "Template Cover\n", "style": {"fontFamily": "Georgia", "fontSize": {"magnitude": 44}}}}
                                ]
                            },
                        },
                    },
                ],
            },
            {
                "objectId": "p_content",
                "pageProperties": {
                    "pageBackgroundFill": {
                        "solidFill": {"color": {"rgbColor": {"red": 0.980, "green": 0.969, "blue": 0.949}}}
                    }
                },
                "pageElements": [
                    {
                        "objectId": "body_txt",
                        "shape": {
                            "shapeType": "TEXT_BOX",
                            "text": {
                                "textElements": [
                                    {"textRun": {"content": "Body text sample\n", "style": {"fontFamily": "Roboto", "fontSize": {"magnitude": 16}}}}
                                ]
                            },
                        },
                    }
                ],
            },
            {
                "objectId": "p_close",
                "pageProperties": {
                    "pageBackgroundFill": {
                        "solidFill": {"color": {"rgbColor": {"red": 0.059, "green": 0.180, "blue": 0.149}}}
                    }
                },
                "pageElements": [],
            },
        ],
    }


def test_import_pptx_potx_and_thmx_natively_offline(tmp_path, monkeypatch):
    monkeypatch.setattr(config, "HOME", tmp_path)
    monkeypatch.setattr(config, "SETTINGS", tmp_path / "settings.json")

    # 1. Standard .pptx template
    pptx_file = _build_sample_pptx(tmp_path / "aurora.pptx")
    b1 = brands.import_from_pptx(
        pptx_file,
        name="Aurora Cloud",
        speaker_name="Matt Laslie",
        speaker_title="Principal Architect",
    )
    assert b1.source_kind == "pptx"
    assert b1.accent_colors[0] == "#00D1FF"
    assert b1.heading_font == "Georgia"
    assert b1.logo_file == "logo.png"
    assert (brands.brand_dir(b1.id) / "logo.png").is_file()
    assert b1.card_layout == "template_backdrop"
    assert b1.intro_bg_file == "intro_bg.png"
    assert b1.content_bg_file == "content_bg.png"
    assert b1.closing_bg_file == "closing_bg.png"
    # Dark cover gets white ink; light content gets dark ink
    assert brands.is_dark(b1.intro_bg_color)
    assert not brands.is_dark(b1.intro_text_color)
    assert not brands.is_dark(b1.bg_color)
    assert brands.is_dark(b1.text_color)
    assert b1.lower_third_enabled is True

    # 2. PowerPoint .potx template
    potx_file = _build_sample_pptx(tmp_path / "aurora.potx", as_potx=True)
    b2 = brands.import_from_pptx(potx_file)
    assert b2.source_kind == "potx"
    assert b2.accent_colors[0] == "#00D1FF"
    assert b2.logo_file == "logo.png"

    # 3. Office .thmx theme archive
    thmx_file = _build_sample_thmx(tmp_path / "violet.thmx")
    b3 = brands.import_from_pptx(thmx_file)
    assert b3.source_kind == "thmx"
    assert b3.accent_colors[0] == "#7C3AED"
    assert b3.heading_font == "Georgia"
    assert b3.card_layout == "left_accent"


def test_import_gslides_ast_natively_without_office(tmp_path, monkeypatch):
    monkeypatch.setattr(config, "HOME", tmp_path)
    monkeypatch.setattr(config, "SETTINGS", tmp_path / "settings.json")

    b = brands.import_from_gslides(
        "https://docs.google.com/presentation/d/1AbCdEfGhIjKlMnOpQrStUvWxYz/edit",
        ast_json=_sample_gslides_ast(),
        logo_bytes=_make_logo_png((233, 180, 76)),
        speaker_name="Matt Laslie",
        speaker_title="Solstice AI",
        set_as_default=True,
    )
    assert b.source_kind == "gslides"
    assert b.name == "Solstice AI Brand Template"
    assert b.heading_font == "Georgia"
    assert b.body_font == "Roboto"
    assert b.logo_file == "logo.png"
    assert brands.is_dark(b.intro_bg_color)
    assert not brands.is_dark(b.bg_color)
    assert b.intro_bg_file == "intro_bg.png"
    assert config.load().default_brand_id == b.id

    # Verify cards + watermark + lower-third compose cleanly across roles
    intro_im = cards.render_card_image(
        {"kicker": "SOLSTICE AI", "title": "Quarterly Launch", "sub": "Automated Brand Demo", "bullets": []},
        width=960, height=540, brand=b, role="intro",
    )
    stamped = compose.apply_brand_overlay(intro_im, b, is_card=True, is_intro=True)
    assert stamped.size == (960, 540)
    # Dark cover center remains dark (white text on emerald background)
    assert stamped.getpixel((480, 40))[1] > stamped.getpixel((480, 40))[2]


def test_brand_api_and_end_to_end_branded_render(tmp_path, monkeypatch):
    monkeypatch.setenv("DEMOLAB_FAKE_GEMINI", "1")
    monkeypatch.setenv("GEMINI_API_KEY", "test-fake-key-000000000000")
    monkeypatch.setattr(config, "HOME", tmp_path)
    monkeypatch.setattr(config, "SETTINGS", tmp_path / "settings.json")
    k = config.add_key("Test Key", "test-fake-key-000000000000")
    vp = config.VoiceProfile(name="Test Voice", key_id=k.id, voice="kore", kind="standard")
    config.mutate(lambda s: (s.profiles.append(vp), setattr(s, "active_profile", vp.id)))
    config.update(output_dir=str(tmp_path / "renders"))

    client = TestClient(api.app, base_url="http://127.0.0.1")

    # Upload .pptx via multipart endpoint
    pptx_file = _build_sample_pptx(tmp_path / "client-template.pptx")
    with pptx_file.open("rb") as fh:
        r_up = client.post(
            "/api/brands/import/pptx-upload",
            files={"file": ("client-template.pptx", fh, "application/vnd.openxmlformats-officedocument.presentationml.presentation")},
            data={"name": "Client Brand", "speaker_name": "Alex Rivera", "speaker_title": "VP Engineering"},
        )
    assert r_up.status_code == 200, r_up.text
    b_id = r_up.json()["id"]

    # Import Google Slides via AST JSON endpoint
    r_gs = client.post(
        "/api/brands/import/gslides",
        json={"url_or_id": "1AbCdEfGhIjKlMnOpQrStUvWxYz", "ast_json": _sample_gslides_ast()},
    )
    assert r_gs.status_code == 200, r_gs.text

    # List & live preview endpoints
    r_list = client.get("/api/brands")
    assert r_list.status_code == 200
    assert len(r_list.json()["brands"]) == 2

    r_prev = client.get(f"/api/brands/{b_id}/preview?role=intro")
    assert r_prev.status_code == 200
    assert r_prev.headers["content-type"] == "image/png"
    assert Image.open(io.BytesIO(r_prev.content)).size == (960, 540)

    # Create project assigned to the PowerPoint brand and render end-to-end
    p = store.create(name="Branded Launch Demo", scenario="slides", brand_id=b_id)
    store.mutate(
        p.id,
        lambda q: (
            q.segments.extend([
                Segment(type="card", title="Welcome to Client Brand", kicker="LAUNCH", sub="Powered by template", narration="Welcome to our branded product launch overview."),
                Segment(type="card", title="Key Capabilities", bullets=["Native PowerPoint import", "Corner logo watermark"], narration="Here are the key capabilities extracted directly from your template."),
            ]),
            setattr(q, "script_approved", True),
        ),
    )

    res = pipeline.render(jobs.Job(id="job_test", project_id=p.id, kind="render"), p.id, force=True)
    assert res["brand_id"] == b_id
    assert res["brand_name"] == "Client Brand"
    assert pathlib.Path(res["file"]).is_file()
