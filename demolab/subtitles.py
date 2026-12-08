"""Generate synchronized WebVTT (`.vtt`) and SubRip (`.srt`) closed captions from timeline audio spans."""
from __future__ import annotations

import pathlib
import re

from .models import Project

_SENTENCE_SPLIT_RE = re.compile(r"(?<=[.!?。！？])\s*")
_CJK_RE = re.compile(r"[\u3040-\u30ff\u3400-\u4dbf\u4e00-\u9fff\uac00-\ud7af]")


def effective_word_count(text: str) -> int:
    """Estimate spoken word count across both space-delimited scripts and CJK scripts."""
    clean = (text or "").strip()
    if not clean:
        return 0
    cjk_chars = len(_CJK_RE.findall(clean))
    non_cjk = _CJK_RE.sub(" ", clean)
    latin_words = len(non_cjk.split())
    return max(1, latin_words + int(round(cjk_chars / 2.2)))


def _fmt_ts(sec: float, *, sep: str) -> str:
    ms_total = max(0, int(round(float(sec) * 1000.0)))
    h, rem = divmod(ms_total, 3_600_000)
    m, rem = divmod(rem, 60_000)
    s, ms = divmod(rem, 1000)
    return f"{h:02d}:{m:02d}:{s:02d}{sep}{ms:03d}"


def _chunk_text(text: str, max_words: int = 12, max_chars: int = 76) -> list[str]:
    clean = " ".join((text or "").strip().split())
    if not clean:
        return []
    is_cjk_heavy = len(_CJK_RE.findall(clean)) > max(4, len(clean) // 5)
    cjk_max = 32
    chunks: list[str] = []
    for sent in _SENTENCE_SPLIT_RE.split(clean):
        sent = sent.strip()
        if not sent:
            continue
        if is_cjk_heavy and len(sent) > cjk_max:
            cur_s = ""
            for ch in sent:
                cur_s += ch
                if len(cur_s) >= cjk_max or (len(cur_s) >= 20 and ch in "、，,。！？"):
                    chunks.append(cur_s.strip())
                    cur_s = ""
            if cur_s.strip():
                chunks.append(cur_s.strip())
            continue
        words = sent.split()
        if not words:
            continue
        cur: list[str] = []
        cur_len = 0
        for w in words:
            add_len = len(w) + (1 if cur else 0)
            if cur and (len(cur) >= max_words or cur_len + add_len > max_chars):
                chunks.append(" ".join(cur))
                cur = [w]
                cur_len = len(w)
            else:
                cur.append(w)
                cur_len += add_len
        if cur:
            chunks.append(" ".join(cur))
    return chunks


def build_cues_from_texts(
    segment_texts: dict[tuple[str, str], str],
    audio_spans: list[dict],
) -> list[dict]:
    """Split each spoken audio span into readable timed caption cues (`start`, `end`, `text`)."""
    cues: list[dict] = []
    last_end = 0.0
    for span in sorted(audio_spans, key=lambda x: float(x.get("t_start") or 0.0)):
        sid = str(span.get("segment_id") or "")
        kind = str(span.get("kind") or "narration")
        t0 = max(last_end, float(span.get("t_start") or 0.0))
        t1 = float(span.get("t_end") or t0)
        text = (segment_texts.get((sid, kind)) or "").strip()
        if not text or t1 <= t0 + 0.05:
            continue

        parts = _chunk_text(text)
        if not parts:
            continue
        total_words = sum(max(1, effective_word_count(p)) for p in parts)
        dur = t1 - t0
        cur_t = t0
        for idx, part in enumerate(parts):
            share = max(1, effective_word_count(part)) / total_words
            nxt_t = t1 if idx == len(parts) - 1 else min(t1, cur_t + dur * share)
            if nxt_t <= cur_t + 0.02:
                nxt_t = min(t1, cur_t + 0.02)
            cues.append({"start": round(cur_t, 3), "end": round(nxt_t, 3), "text": part})
            cur_t = nxt_t
        last_end = max(last_end, t1)
    return cues


def build_cues(p: Project, audio_spans: list[dict]) -> list[dict]:
    """Convenience wrapper building caption cues directly from a `Project` and `audio_spans`."""
    texts: dict[tuple[str, str], str] = {}
    for s in p.segments:
        if s.narration.strip():
            texts[(s.id, "narration")] = s.narration.strip()
        if s.after_narration.strip():
            texts[(s.id, "after_narration")] = s.after_narration.strip()
    return build_cues_from_texts(texts, audio_spans)


def to_vtt(cues: list[dict]) -> str:
    lines = ["WEBVTT", ""]
    for c in cues:
        lines.append(f"{_fmt_ts(c['start'], sep='.')} --> {_fmt_ts(c['end'], sep='.')}")
        lines.append(c["text"])
        lines.append("")
    return "\n".join(lines)


def to_srt(cues: list[dict]) -> str:
    lines: list[str] = []
    for idx, c in enumerate(cues, start=1):
        lines.append(str(idx))
        lines.append(f"{_fmt_ts(c['start'], sep=',')} --> {_fmt_ts(c['end'], sep=',')}")
        lines.append(c["text"])
        lines.append("")
    return "\n".join(lines)


def write_subtitles(
    segment_texts: dict[tuple[str, str], str],
    audio_spans: list[dict],
    vtt_path: pathlib.Path,
    srt_path: pathlib.Path,
) -> tuple[pathlib.Path, pathlib.Path] | None:
    """Write `.vtt` and `.srt` files if there is at least one spoken cue; return paths or None."""
    cues = build_cues_from_texts(segment_texts, audio_spans)
    if not cues:
        return None
    vtt_path.parent.mkdir(parents=True, exist_ok=True)
    srt_path.parent.mkdir(parents=True, exist_ok=True)
    vtt_path.write_text(to_vtt(cues), encoding="utf-8")
    srt_path.write_text(to_srt(cues), encoding="utf-8")
    return vtt_path, srt_path
