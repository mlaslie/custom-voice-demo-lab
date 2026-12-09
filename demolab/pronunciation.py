"""Pronunciation Glossary & Acronym Dictionary applied exclusively at Gemini TTS synthesis time.

Exact technical spelling stays intact on slides, title cards, terminal output, and .vtt/.srt captions,
while spoken narration automatically rewrites configured terms (e.g. `kubectl` -> `kube control`,
`gRPC` -> `gee R P C`) using longest-first, whole-token boundary matching.
"""
from __future__ import annotations

import re
from typing import Any

from pydantic import BaseModel, field_validator


class PronunciationEntry(BaseModel):
    term: str
    spoken: str
    case_sensitive: bool = False
    brand_id: str = ""  # "" = global workspace entry; "brd_..." = scoped to a specific Brand Theme

    @field_validator("term", "spoken", mode="before")
    @classmethod
    def _strip(cls, v: Any) -> str:
        return str(v or "").strip()


TECH_PRESETS: list[dict[str, Any]] = [
    {"term": "kubectl", "spoken": "kube control", "case_sensitive": False},
    {"term": "gRPC", "spoken": "gee R P C", "case_sensitive": False},
    {"term": "PostgreSQL", "spoken": "post-gres Q L", "case_sensitive": False},
    {"term": "SQLite", "spoken": "sequel lite", "case_sensitive": False},
    {"term": "PyPI", "spoken": "pie P I", "case_sensitive": False},
    {"term": "OAuth", "spoken": "oh-auth", "case_sensitive": False},
    {"term": "YAML", "spoken": "yammel", "case_sensitive": False},
    {"term": "nginx", "spoken": "engine X", "case_sensitive": False},
    {"term": "ADK", "spoken": "A D K", "case_sensitive": True},
    {"term": "MCP", "spoken": "M C P", "case_sensitive": True},
    {"term": "RAG", "spoken": "rag", "case_sensitive": True},
    {"term": "CLI", "spoken": "C L I", "case_sensitive": True},
]


def resolve_entries(
    global_entries: list[PronunciationEntry] | None = None,
    *,
    brand_id: str = "",
    project_entries: list[PronunciationEntry] | None = None,
) -> list[PronunciationEntry]:
    """Merge workspace global, active brand, and project entries (most specific wins on duplicate terms)."""
    merged: dict[tuple[str, bool], PronunciationEntry] = {}

    def _add(entry: PronunciationEntry) -> None:
        if not entry.term or not entry.spoken:
            return
        key = (entry.term if entry.case_sensitive else entry.term.lower(), entry.case_sensitive)
        merged[key] = entry

    for e in global_entries or []:
        if not (e.brand_id or "").strip():
            _add(e)
    if brand_id:
        for e in global_entries or []:
            if (e.brand_id or "").strip() == brand_id:
                _add(e)
    for e in project_entries or []:
        _add(e)

    # Sort longest terms first so e.g. "Google Cloud CLI" beats "CLI"
    return sorted(merged.values(), key=lambda x: (-len(x.term), x.term.lower()))


def apply_pronunciations(
    text: str,
    entries: list[PronunciationEntry],
) -> tuple[str, list[dict[str, str]]]:
    """Rewrite `text` for TTS using `entries`. Returns `(spoken_text, applied_matches)`."""
    if not text or not entries:
        return text, []

    ordered = sorted(
        [e for e in entries if e.term and e.spoken],
        key=lambda x: (-len(x.term), x.term.lower()),
    )
    if not ordered:
        return text, []

    # Build a single-pass regex across case-sensitive and case-insensitive entries so replacements never cascade
    # into each other (e.g. rewriting `gRPC` -> `gee R P C` won't accidentally re-trigger another entry).
    out = text
    applied: list[dict[str, str]] = []

    # Separate placeholders to prevent cascading rewrites while honoring per-entry case sensitivity
    tokens: list[str] = []
    for entry in ordered:
        flags = 0 if entry.case_sensitive else re.IGNORECASE
        pat = re.compile(rf"(?<![A-Za-z0-9_]){re.escape(entry.term)}(?![A-Za-z0-9_])", flags)

        def _repl(m: re.Match[str], _entry: PronunciationEntry = entry) -> str:
            idx = len(tokens)
            tokens.append(_entry.spoken)
            applied.append({"term": m.group(0), "spoken": _entry.spoken})
            return f"\x00PRON{idx}\x00"

        out = pat.sub(_repl, out)

    if tokens:
        out = re.sub(r"\x00PRON(\d+)\x00", lambda m: tokens[int(m.group(1))], out)
    return out, applied
