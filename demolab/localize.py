"""Multi-language dubbing & localized caption registry, translation, and script projection.

Allows any approved Voice Demo Lab project to be dubbed into target languages (Spanish, French, German,
Japanese, Portuguese, Italian, Chinese, Korean, etc.) using the user's same custom replicated or standard
Gemini 3.8 Flash TTS voice while producing synchronized localized `.vtt`/`.srt` and embedded MP4 subtitles.
"""
from __future__ import annotations

import time
from dataclasses import dataclass

from . import config, gemini, store
from .models import LocalizedScript, Project, Segment, SegmentTranslation


@dataclass(frozen=True)
class LanguageSpec:
    code: str            # BCP-47 short code (e.g. "es")
    iso639_2: str        # 3-letter ISO 639-2 code for ffmpeg mov_text metadata (e.g. "spa")
    name: str            # English display name (e.g. "Spanish")
    native_name: str     # Native display name (e.g. "Español")
    thank_you_title: str
    thank_you_sub: str


SUPPORTED_LANGUAGES: tuple[LanguageSpec, ...] = (
    LanguageSpec("en", "eng", "English", "English", "Thank you", "Thanks for watching."),
    LanguageSpec("es", "spa", "Spanish", "Español", "Gracias", "Gracias por ver este video."),
    LanguageSpec("fr", "fra", "French", "Français", "Merci", "Merci d'avoir regardé."),
    LanguageSpec("de", "deu", "German", "Deutsch", "Vielen Dank", "Vielen Dank fürs Zuschauen."),
    LanguageSpec("ja", "jpn", "Japanese", "日本語", "ありがとうございました", "ご視聴ありがとうございました。"),
    LanguageSpec("pt", "por", "Portuguese", "Português", "Obrigado", "Obrigado por assistir."),
    LanguageSpec("it", "ita", "Italian", "Italiano", "Grazie", "Grazie per aver guardato."),
    LanguageSpec("zh", "zho", "Chinese", "中文", "谢谢观看", "感谢您的观看。"),
    LanguageSpec("ko", "kor", "Korean", "한국어", "감사합니다", "시청해 주셔서 감사합니다."),
    LanguageSpec("hi", "hin", "Hindi", "हिन्दी", "धन्यवाद", "देखने के लिए धन्यवाद।"),
    LanguageSpec("nl", "nld", "Dutch", "Nederlands", "Bedankt", "Bedankt voor het kijken."),
    LanguageSpec("pl", "pol", "Polish", "Polski", "Dziękujemy", "Dziękujemy za obejrzenie."),
)

_LANG_BY_KEY: dict[str, LanguageSpec] = {}
for _spec in SUPPORTED_LANGUAGES:
    for _k in (_spec.code, _spec.iso639_2, _spec.name, _spec.native_name):
        _LANG_BY_KEY[_k.lower()] = _spec
_LANG_BY_KEY.update(
    {
        "en-us": _LANG_BY_KEY["en"],
        "en-gb": _LANG_BY_KEY["en"],
        "es-es": _LANG_BY_KEY["es"],
        "es-mx": _LANG_BY_KEY["es"],
        "es-419": _LANG_BY_KEY["es"],
        "fr-fr": _LANG_BY_KEY["fr"],
        "fr-ca": _LANG_BY_KEY["fr"],
        "de-de": _LANG_BY_KEY["de"],
        "ja-jp": _LANG_BY_KEY["ja"],
        "jp": _LANG_BY_KEY["ja"],
        "pt-br": _LANG_BY_KEY["pt"],
        "pt-pt": _LANG_BY_KEY["pt"],
        "it-it": _LANG_BY_KEY["it"],
        "zh-cn": _LANG_BY_KEY["zh"],
        "zh-tw": _LANG_BY_KEY["zh"],
        "zh-hans": _LANG_BY_KEY["zh"],
        "mandarin": _LANG_BY_KEY["zh"],
        "ko-kr": _LANG_BY_KEY["ko"],
        "hi-in": _LANG_BY_KEY["hi"],
        "nl-nl": _LANG_BY_KEY["nl"],
        "pl-pl": _LANG_BY_KEY["pl"],
    }
)


def list_languages() -> list[dict]:
    return [
        {
            "code": s.code,
            "iso639_2": s.iso639_2,
            "name": s.name,
            "native_name": s.native_name,
            "thank_you_title": s.thank_you_title,
            "thank_you_sub": s.thank_you_sub,
        }
        for s in SUPPORTED_LANGUAGES
    ]


def normalize_language(value: str | None, default: str = "en") -> LanguageSpec:
    """Resolve a language code or name (e.g. 'es', 'es-MX', 'Spanish', 'Español', 'ja') to a LanguageSpec."""
    raw = (value or "").strip().lower().replace("_", "-")
    if not raw:
        return _LANG_BY_KEY[default]
    if raw in _LANG_BY_KEY:
        return _LANG_BY_KEY[raw]
    short = raw.split("-", 1)[0]
    if short in _LANG_BY_KEY:
        return _LANG_BY_KEY[short]
    supported = ", ".join(f"{s.code} ({s.name})" for s in SUPPORTED_LANGUAGES)
    raise ValueError(f"Unsupported language {value!r}. Supported languages: {supported}.")


def build_source_payload(p: Project, default_thank_you_sub: str = "Thanks for watching.") -> dict:
    """Extract all localizable text fields from `p.segments` into a clean structured dict."""
    segs_out: list[dict] = []
    for s in p.segments:
        ff_map = {f.id: f.ff_what for f in s.frames if f.ff_what.strip()}
        hl_map: dict[str, str] = {}
        for f in s.frames:
            if f.highlight and f.highlight.label.strip():
                hl_map[f.id] = f.highlight.label.strip()
        if s.terminal:
            for idx, th in enumerate(s.terminal.highlights):
                if th.label.strip():
                    hl_map[f"term:{idx}"] = th.label.strip()
        segs_out.append(
            {
                "segment_id": s.id,
                "title": s.title,
                "kicker": s.kicker,
                "sub": s.sub,
                "bullets": list(s.bullets),
                "narration": s.narration,
                "after_narration": s.after_narration,
                "ff_what": ff_map,
                "highlight_labels": hl_map,
            }
        )
    return {
        "segments": segs_out,
        "thank_you_title": "Thank you",
        "thank_you_sub": default_thank_you_sub,
    }


def save_localization(
    pid: str,
    language: str,
    translations: list[dict] | dict[str, dict],
    *,
    thank_you_title: str = "",
    thank_you_sub: str = "",
) -> Project:
    """Persist translated segment copy for `language` onto project `pid`."""
    spec = normalize_language(language)
    p0 = store.get(pid)
    valid_ids = {s.id for s in p0.segments}

    items: list[dict]
    if isinstance(translations, dict):
        items = [{"segment_id": sid, **val} for sid, val in translations.items()]
    else:
        items = list(translations)

    parsed: dict[str, SegmentTranslation] = {}
    for raw in items:
        sid = str(raw.get("segment_id") or raw.get("id") or "").strip()
        if not sid or sid not in valid_ids:
            continue
        parsed[sid] = SegmentTranslation.model_validate({**raw, "segment_id": sid})

    if not parsed and p0.segments:
        raise ValueError("No valid `segment_id` translations matched this project's script segments.")

    loc = LocalizedScript(
        language=spec.code,
        language_name=spec.name,
        segments=parsed,
        thank_you_title=thank_you_title.strip() or spec.thank_you_title,
        thank_you_sub=thank_you_sub.strip() or spec.thank_you_sub,
        updated_at=time.time(),
    )

    def apply(p: Project):
        p.localizations[spec.code] = loc

    return store.mutate(pid, apply)


def translate_project(pid: str, target_language: str) -> Project:
    """Auto-translate a project's script into `target_language` using the saved Gemini credential and persist it."""
    spec = normalize_language(target_language)
    p = store.get(pid)
    if not p.segments:
        raise ValueError("Write a script before translating the project.")

    st = config.load()
    v = config.resolve(p.profile_id)
    src_payload = build_source_payload(p, default_thank_you_sub=st.thank_you_subtitle)
    translated = gemini.translate_script_payload(
        src_payload,
        target_language_name=spec.name,
        target_language_code=spec.code,
        key=v.auth or v.key,
    )
    raw_segs = translated.get("segments") or []
    return save_localization(
        pid,
        spec.code,
        raw_segs,
        thank_you_title=str(translated.get("thank_you_title") or spec.thank_you_title),
        thank_you_sub=str(translated.get("thank_you_sub") or spec.thank_you_sub),
    )


def delete_localization(pid: str, language: str) -> Project:
    """Remove a saved localization track from a project."""
    spec = normalize_language(language)

    def apply(p: Project):
        p.localizations.pop(spec.code, None)

    return store.mutate(pid, apply)


def localized_segments(p: Project, language: str) -> tuple[list[Segment], LanguageSpec, str, str]:
    """Return `(segments_for_render, lang_spec, thank_you_title, thank_you_sub)` without mutating `p`."""
    base_spec = normalize_language(p.language or "en")
    target_spec = normalize_language(language or base_spec.code)
    st_sub = config.load().thank_you_subtitle

    if target_spec.code == base_spec.code and target_spec.code not in p.localizations:
        return list(p.segments), base_spec, "Thank you", st_sub

    loc = p.localizations.get(target_spec.code)
    if loc is None:
        raise ValueError(
            f"Project {p.id!r} has no localization for {target_spec.name} ({target_spec.code!r}) yet. "
            f"Translate it first (`localize_project` or `save_localization`)."
        )

    out_segs: list[Segment] = []
    for s in p.segments:
        tr = loc.segments.get(s.id)
        if tr is None:
            out_segs.append(s)
            continue
        new_frames = []
        for f in s.frames:
            f_updates: dict = {}
            if f.id in tr.ff_what and tr.ff_what[f.id].strip():
                f_updates["ff_what"] = tr.ff_what[f.id].strip()
            if f.highlight is not None and f.id in tr.highlight_labels and tr.highlight_labels[f.id].strip():
                f_updates["highlight"] = f.highlight.model_copy(
                    update={"label": tr.highlight_labels[f.id].strip()}
                )
            new_frames.append(f.model_copy(update=f_updates) if f_updates else f)

        new_term = s.terminal
        if s.terminal is not None and s.terminal.highlights:
            new_th = []
            for idx, th in enumerate(s.terminal.highlights):
                key = f"term:{idx}"
                if key in tr.highlight_labels and tr.highlight_labels[key].strip():
                    new_th.append(th.model_copy(update={"label": tr.highlight_labels[key].strip()}))
                else:
                    new_th.append(th)
            new_term = s.terminal.model_copy(update={"highlights": new_th})

        out_segs.append(
            s.model_copy(
                update={
                    "title": tr.title.strip() or s.title,
                    "kicker": tr.kicker.strip() or s.kicker,
                    "sub": tr.sub.strip() or s.sub,
                    "bullets": tr.bullets if tr.bullets else s.bullets,
                    "narration": tr.narration.strip() if tr.narration.strip() else s.narration,
                    "after_narration": tr.after_narration.strip() if tr.after_narration.strip() else s.after_narration,
                    "frames": new_frames,
                    "terminal": new_term,
                }
            )
        )

    ty_title = loc.thank_you_title.strip() or target_spec.thank_you_title
    ty_sub = loc.thank_you_sub.strip() or target_spec.thank_you_sub
    return out_segs, target_spec, ty_title, ty_sub
