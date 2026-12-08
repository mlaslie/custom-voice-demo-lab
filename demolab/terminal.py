"""Terminal / Code Walkthrough engine: live command capture, syntax highlighting, and 1080p/4K frame rendering.

Supports both standalone developer CLI demos (`scenario="terminal"`) and `terminal` segments mixed into
`hybrid` demos alongside title cards, slides, and live browser walkthroughs:
  - Optional live shell capture (`run_terminal_command`) to record real stdout/stderr & exit code.
  - Character-by-character live command typing with blinking cursor, progressive output streaming,
    syntax-highlighted commands & output (`bash`, `json`, `yaml`, `python`, `diff`, `plain`), and
    spotlight callout boxes on key output lines (by 1-based line number or regex/substring pattern).
"""
from __future__ import annotations

import os
import pathlib
import re
import subprocess
from typing import Iterable

from PIL import Image, ImageDraw, ImageFont

from . import store
from .models import Project, TerminalBlock, TerminalHighlight

MONO_FONTS_R = [
    "/System/Library/Fonts/Menlo.ttc",
    "/System/Library/Fonts/SFNSMono.ttf",
    "/System/Library/Fonts/Monaco.ttf",
    "/usr/share/fonts/truetype/dejavu/DejaVuSansMono.ttf",
]
MONO_FONTS_B = [
    "/System/Library/Fonts/Menlo.ttc",
    "/System/Library/Fonts/SFNSMono.ttf",
    "/usr/share/fonts/truetype/dejavu/DejaVuSansMono-Bold.ttf",
]
UI_FONTS_B = [
    "/System/Library/Fonts/SFNS.ttf",
    "/System/Library/Fonts/Supplemental/Arial Bold.ttf",
    "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf",
]
UI_CJK_FONTS = [
    "/System/Library/Fonts/STHeiti Medium.ttc",
    "/System/Library/Fonts/Hiragino Sans GB.ttc",
    "/System/Library/Fonts/Supplemental/Arial Unicode.ttf",
]
_CJK_RE = re.compile(r"[\u3040-\u30ff\u3400-\u4dbf\u4e00-\u9fff\uac00-\ud7af]")

_ANSI_RE = re.compile(r"\x1b\[[0-9;]*[A-Za-z]")
_URL_RE = re.compile(r"(https?://[^\s'\",)>]+)")
_PY_KW = {
    "def", "class", "import", "from", "return", "async", "await", "if", "elif", "else",
    "for", "while", "with", "as", "try", "except", "finally", "raise", "assert", "in",
    "not", "and", "or", "True", "False", "None", "lambda", "yield",
}

# High-contrast developer palette (inspired by Catppuccin Mocha / Google Cloud dark theme)
C_BG_OUTER = (9, 14, 26)
C_WIN_BG = (15, 23, 42)
C_CHROME_BG = (22, 33, 56)
C_BORDER = (51, 65, 85)
C_TEXT = (226, 232, 240)
C_MUTED = (148, 163, 184)
C_PROMPT = (52, 211, 153)
C_CMD = (96, 165, 250)
C_FLAG = (251, 191, 36)
C_STR = (110, 231, 183)
C_URL = (56, 189, 248)
C_VAR = (192, 132, 252)
C_OP = (251, 113, 133)
C_NUM = (252, 211, 77)
C_OK = (52, 211, 153)
C_ERR = (248, 113, 113)
C_WARN = (251, 191, 36)
C_KEY = (125, 211, 252)
C_COMMENT = (100, 116, 139)


def _load_font(paths: list[str], size: int, index: int = 0, text: str = ""):
    cand = (UI_CJK_FONTS + paths) if (text and _CJK_RE.search(text)) else paths
    for f in cand:
        if pathlib.Path(f).exists():
            try:
                return ImageFont.truetype(f, size, index=index)
            except Exception:
                try:
                    return ImageFont.truetype(f, size)
                except Exception:
                    continue
    return ImageFont.load_default(size)


def strip_ansi(text: str) -> str:
    return _ANSI_RE.sub("", text or "").replace("\r\n", "\n").replace("\r", "\n")


def run_terminal_command(
    pid: str,
    seg_id: str,
    command: str = "",
    cwd: str = "",
    timeout: float = 30.0,
) -> Project:
    """Execute a terminal segment's command and store its real stdout/stderr and exit code."""
    p0 = store.get(pid)
    seg0 = p0.segment(seg_id)
    if seg0.type != "terminal":
        raise ValueError(f"Segment {seg_id} is type {seg0.type!r}; expected 'terminal'.")
    tb0 = seg0.terminal or TerminalBlock()
    eff_cmd = (command or tb0.command or "").strip()
    if not eff_cmd:
        raise ValueError("Provide a CLI command to run.")
    eff_cwd = (cwd or tb0.cwd or "").strip()
    work_dir = pathlib.Path(eff_cwd).expanduser() if eff_cwd else None
    if work_dir is not None and not work_dir.is_dir():
        raise ValueError(f"Working directory does not exist: {work_dir}")

    child_env = {
        k: v
        for k, v in os.environ.items()
        if k not in ("DEMOLAB_IPC_TOKEN", "DEMOLAB_SIDECAR_TOKEN", "DEMOLAB_API_BASE")
    }
    proc = subprocess.run(
        eff_cmd,
        shell=True,
        cwd=str(work_dir) if work_dir else None,
        env=child_env,
        capture_output=True,
        text=True,
        timeout=max(1.0, min(120.0, float(timeout))),
    )
    combined = (proc.stdout or "") + (("\n" if proc.stdout and proc.stderr else "") + (proc.stderr or ""))
    clean = strip_ansi(combined).rstrip("\n")
    # Cap runaway output cleanly so terminal stays legible
    lines = clean.splitlines()
    if len(lines) > 120:
        lines = lines[:118] + [f"... ({len(lines) - 118} more lines truncated)"]
    clean = "\n".join(lines)[:16000]

    def apply(p: Project):
        s = p.segment(seg_id)
        cur = s.terminal or TerminalBlock()
        s.terminal = cur.model_copy(
            update={
                "command": eff_cmd,
                "output": clean,
                "exit_code": int(proc.returncode),
                **({"cwd": eff_cwd} if eff_cwd else {}),
            }
        )

    return store.mutate(pid, apply)


def resolve_highlighted_lines(output_lines: list[str], highlights: Iterable[TerminalHighlight]) -> list[tuple[set[int], str]]:
    """Resolve each TerminalHighlight into `(set_of_0_based_line_indices, label)`."""
    n = len(output_lines)
    groups: list[tuple[set[int], str]] = []
    for hl in highlights:
        matched: set[int] = set()
        for ln in hl.lines:
            idx = int(ln) - 1
            if 0 <= idx < n:
                matched.add(idx)
        pat = (hl.pattern or "").strip()
        if pat:
            try:
                rx = re.compile(pat, re.I)
                for i, line in enumerate(output_lines):
                    if rx.search(line):
                        matched.add(i)
            except re.error:
                low = pat.lower()
                for i, line in enumerate(output_lines):
                    if low in line.lower():
                        matched.add(i)
        if matched:
            groups.append((matched, (hl.label or "").strip()))
    return groups


def tokenize_command(cmd: str) -> list[tuple[str, tuple[int, int, int]]]:
    """Colorize a CLI command line into `(text, rgb)` spans."""
    if not cmd:
        return []
    tokens: list[tuple[str, tuple[int, int, int]]] = []
    # Split preserving whitespace and quoted strings
    parts = re.findall(r'"[^"]*"|\'[^\']*\'|\s+|[^\s"\']+', cmd)
    seen_cmd = False
    for part in parts:
        if part.isspace():
            tokens.append((part, C_TEXT))
        elif part in ("|", "&&", "||", ";", ">", ">>", "2>&1", "\\"):
            tokens.append((part, C_OP))
            seen_cmd = False
        elif (part.startswith('"') and part.endswith('"')) or (part.startswith("'") and part.endswith("'")):
            tokens.append((part, C_STR))
        elif part.startswith(("http://", "https://")):
            tokens.append((part, C_URL))
        elif part.startswith("$"):
            tokens.append((part, C_VAR))
        elif part.startswith("-"):
            tokens.append((part, C_FLAG))
        elif not seen_cmd:
            tokens.append((part, C_CMD))
            seen_cmd = True
        else:
            tokens.append((part, C_TEXT))
    return tokens


def tokenize_output_line(line: str, lang: str = "bash") -> list[tuple[str, tuple[int, int, int]]]:
    """Syntax-highlight one terminal output / code line into `(text, rgb)` spans."""
    if not line:
        return []
    lmode = (lang or "bash").strip().lower()

    if lmode == "diff":
        if line.startswith("+++") or line.startswith("---"):
            return [(line, C_MUTED)]
        if line.startswith("@@"):
            return [(line, C_URL)]
        if line.startswith("+"):
            return [(line, C_OK)]
        if line.startswith("-"):
            return [(line, C_ERR)]
        return [(line, C_TEXT)]

    if lmode in ("json", "yaml"):
        m_kv = re.match(r'^(\s*)("[^"]+"|[A-Za-z0-9_.-]+)(\s*:\s*)(.*)$', line)
        if m_kv:
            indent, key, sep, rest = m_kv.groups()
            spans: list[tuple[str, tuple[int, int, int]]] = [(indent, C_TEXT), (key, C_KEY), (sep, C_MUTED)]
            r_strip = rest.strip().rstrip(",")
            if r_strip.startswith('"') or r_strip.startswith("'"):
                spans.append((rest, C_STR))
            elif r_strip in ("true", "false", "null", "True", "False", "None"):
                spans.append((rest, C_VAR))
            elif re.match(r"^-?\d+(?:\.\d+)?$", r_strip):
                spans.append((rest, C_NUM))
            else:
                spans.append((rest, C_TEXT))
            return spans

    if lmode == "python":
        stripped = line.lstrip()
        if stripped.startswith("#"):
            return [(line, C_COMMENT)]
        parts = re.findall(r'#.*$|"[^"]*"|\'[^\']*\'|\b[A-Za-z_][A-Za-z0-9_]*\b|\b\d+(?:\.\d+)?\b|\s+|.', line)
        out: list[tuple[str, tuple[int, int, int]]] = []
        for pt in parts:
            if pt.startswith("#"):
                out.append((pt, C_COMMENT))
            elif pt.startswith(('"', "'")):
                out.append((pt, C_STR))
            elif pt in _PY_KW:
                out.append((pt, C_VAR))
            elif pt.isdigit():
                out.append((pt, C_NUM))
            else:
                out.append((pt, C_TEXT))
        return out

    # General CLI / bash output highlighting (status words, URLs, key: value prefixes)
    if re.search(r"\b(?:ERROR|FAIL(?:ED)?|CRITICAL|Exception|Traceback)\b|✗", line):
        return [(line, C_ERR)]
    if re.search(r"\b(?:WARN(?:ING)?|DEPRECATED)\b", line):
        return [(line, C_WARN)]

    spans = []
    pos = 0
    for m in _URL_RE.finditer(line):
        if m.start() > pos:
            spans.append((line[pos:m.start()], C_TEXT))
        spans.append((m.group(1), C_URL))
        pos = m.end()
    if pos < len(line):
        tail = line[pos:]
        if re.search(r"\b(?:PASSED|OK|READY|ACTIVE|SUCCESS|DEPLOYED|Done)\b|✓", tail):
            spans.append((tail, C_OK))
        else:
            spans.append((tail, C_TEXT))
    return spans or [(line, C_TEXT)]


def _wrap_output_lines(raw_lines: list[str], max_cols: int) -> tuple[list[str], list[int]]:
    """Hard-wrap long terminal output lines while tracking their original 0-based line index."""
    wrapped: list[str] = []
    orig_map: list[int] = []
    for orig_idx, line in enumerate(raw_lines):
        if len(line) <= max_cols:
            wrapped.append(line)
            orig_map.append(orig_idx)
        else:
            for start in range(0, len(line), max_cols):
                wrapped.append(line[start:start + max_cols])
                orig_map.append(orig_idx)
    return wrapped, orig_map


def render_terminal_frame(
    tb: TerminalBlock,
    *,
    width: int = 1920,
    height: int = 1080,
    title: str = "",
    typed_chars: int | None = None,
    show_cursor: bool = False,
    visible_output_lines: int | None = None,
    apply_highlights: bool = False,
    show_exit_badge: bool = True,
) -> Image.Image:
    """Render one crisp 1080p/4K terminal walkthrough frame with syntax highlighting and optional spotlight callouts."""
    sc = width / 1920.0
    s = lambda v: max(1, int(round(v * sc)))

    img = Image.new("RGBA", (width, height), (*C_BG_OUTER, 255))
    d = ImageDraw.Draw(img)

    # Subtle ambient top accent bar (Google 4-color brand bar)
    bar_h = s(5)
    seg_w = width // 4
    for idx, col in enumerate(((66, 133, 244), (234, 67, 53), (251, 188, 5), (52, 168, 83))):
        d.rectangle([idx * seg_w, 0, (idx + 1) * seg_w if idx < 3 else width, bar_h], fill=(*col, 255))

    # Elevated terminal window bounds
    mx, my = s(86), s(64)
    wx0, wy0, wx1, wy1 = mx, my, width - mx, height - my
    chrome_h = s(64)
    radius = s(22)

    # Soft drop shadow + main window
    d.rounded_rectangle([wx0 + s(6), wy0 + s(10), wx1 + s(6), wy1 + s(10)], radius=radius, fill=(2, 6, 23, 180))
    d.rounded_rectangle([wx0, wy0, wx1, wy1], radius=radius, fill=(*C_WIN_BG, 255), outline=(*C_BORDER, 255), width=s(2))
    d.rounded_rectangle([wx0, wy0, wx1, wy0 + chrome_h], radius=radius, fill=(*C_CHROME_BG, 255))
    d.rectangle([wx0, wy0 + chrome_h - radius, wx1, wy0 + chrome_h], fill=(*C_CHROME_BG, 255))
    d.line([(wx0, wy0 + chrome_h), (wx1, wy0 + chrome_h)], fill=(*C_BORDER, 255), width=s(2))

    # Traffic lights
    dot_r = s(8)
    dot_y = wy0 + chrome_h // 2
    for k, col in enumerate(((239, 68, 68), (245, 158, 11), (34, 197, 94))):
        dot_x = wx0 + s(32) + k * s(28)
        d.ellipse([dot_x - dot_r, dot_y - dot_r, dot_x + dot_r, dot_y + dot_r], fill=(*col, 255))

    win_title = (tb.window_title or tb.cwd or title or "Terminal").strip()
    f_title = _load_font(UI_FONTS_B, s(22), text=win_title)
    f_pill = _load_font(UI_FONTS_B, s(17))
    f_mono = _load_font(MONO_FONTS_R, s(26))
    f_mono_b = _load_font(MONO_FONTS_B, s(26))

    tw = int(d.textlength(win_title, font=f_title))
    d.text((wx0 + (wx1 - wx0 - tw) // 2, wy0 + (chrome_h - s(26)) // 2), win_title, font=f_title, fill=(*C_TEXT, 255))

    # Right chrome pills: language + exit status
    px_r = wx1 - s(24)
    if show_exit_badge and (visible_output_lines is None or visible_output_lines > 0):
        ok = tb.exit_code == 0
        ex_txt = "EXIT 0" if ok else f"EXIT {tb.exit_code}"
        ex_bg = (22, 163, 74, 235) if ok else (220, 38, 38, 235)
        pw = int(d.textlength(ex_txt, font=f_pill)) + s(24)
        d.rounded_rectangle([px_r - pw, wy0 + s(16), px_r, wy0 + chrome_h - s(16)], radius=s(10), fill=ex_bg)
        d.text((px_r - pw + s(12), wy0 + s(21)), ex_txt, font=f_pill, fill=(255, 255, 255, 255))
        px_r -= pw + s(10)

    lang_txt = (tb.lang or "bash").upper()
    lpw = int(d.textlength(lang_txt, font=f_pill)) + s(22)
    d.rounded_rectangle([px_r - lpw, wy0 + s(16), px_r, wy0 + chrome_h - s(16)], radius=s(10), fill=(51, 65, 85, 235))
    d.text((px_r - lpw + s(11), wy0 + s(21)), lang_txt, font=f_pill, fill=(*C_KEY, 255))

    # Terminal interior metrics
    pad_x = s(36)
    pad_y = s(28)
    inner_x0 = wx0 + pad_x
    inner_x1 = wx1 - pad_x
    inner_y0 = wy0 + chrome_h + pad_y
    inner_y1 = wy1 - pad_y
    line_h = s(38)
    char_w = max(1.0, float(d.textlength("M", font=f_mono)))
    max_cols = max(36, int((inner_x1 - inner_x0 - s(16)) // char_w))

    cur_y = inner_y0

    # 1. Command prompt line (live typed)
    if tb.command.strip():
        cmd_full = tb.command.strip()
        shown_cmd = cmd_full if typed_chars is None else cmd_full[:max(0, typed_chars)]
        prompt_str = f"{(tb.prompt or '$').strip()} "
        x_cur = float(inner_x0)
        d.text((x_cur, cur_y), prompt_str, font=f_mono_b, fill=(*C_PROMPT, 255))
        x_cur += d.textlength(prompt_str, font=f_mono_b)

        for tok_txt, tok_col in tokenize_command(shown_cmd):
            if x_cur + d.textlength(tok_txt, font=f_mono) > inner_x1:
                cur_y += line_h
                x_cur = float(inner_x0 + s(28))
            d.text((x_cur, cur_y), tok_txt, font=f_mono, fill=(*tok_col, 255))
            x_cur += d.textlength(tok_txt, font=f_mono)

        if show_cursor:
            d.rectangle([x_cur + s(2), cur_y + s(3), x_cur + s(16), cur_y + line_h - s(7)], fill=(96, 165, 250, 235))

        cur_y += int(line_h * 1.45)

    # 2. Output lines with smart viewport scrolling so highlighted lines stay 100% visible
    raw_out_lines = strip_ansi(tb.output).splitlines() if tb.output else []
    if visible_output_lines is not None:
        raw_out_lines = raw_out_lines[:max(0, visible_output_lines)]

    wrapped_lines, orig_indices = _wrap_output_lines(raw_out_lines, max_cols)
    max_vis_rows = max(4, int((inner_y1 - cur_y) // line_h))

    hl_groups = resolve_highlighted_lines(raw_out_lines, tb.highlights) if apply_highlights else []
    all_hl_orig: set[int] = set()
    for g_set, _ in hl_groups:
        all_hl_orig.update(g_set)

    # Choose scroll window
    start_row = 0
    if len(wrapped_lines) > max_vis_rows:
        if all_hl_orig:
            hl_rows = [ri for ri, oi in enumerate(orig_indices) if oi in all_hl_orig]
            if hl_rows:
                first_hl = min(hl_rows)
                last_hl = max(hl_rows)
                if last_hl >= max_vis_rows:
                    start_row = max(0, min(first_hl - 2, len(wrapped_lines) - max_vis_rows))
        else:
            start_row = max(0, len(wrapped_lines) - max_vis_rows)

    vis_slice = wrapped_lines[start_row:start_row + max_vis_rows]
    vis_orig = orig_indices[start_row:start_row + max_vis_rows]

    row_ys: list[tuple[int, int]] = []  # (orig_line_idx, y_top)
    for row_i, (line_txt, orig_i) in enumerate(zip(vis_slice, vis_orig)):
        y_top = cur_y + row_i * line_h
        row_ys.append((orig_i, y_top))
        x_cur = float(inner_x0)
        for tok_txt, tok_col in tokenize_output_line(line_txt, tb.lang):
            d.text((x_cur, y_top), tok_txt, font=f_mono, fill=(*tok_col, 255))
            x_cur += d.textlength(tok_txt, font=f_mono)

    # 3. Spotlight highlight boxes over key output lines
    if apply_highlights and hl_groups and row_ys:
        group_boxes: list[tuple[int, int, int, int, str]] = []
        for g_set, g_label in hl_groups:
            ys = [y for oi, y in row_ys if oi in g_set]
            if not ys:
                continue
            bx0 = inner_x0 - s(14)
            by0 = min(ys) - s(6)
            bx1 = inner_x1 + s(14)
            by1 = max(ys) + line_h + s(2)
            group_boxes.append((bx0, by0, bx1, by1, g_label))

        if group_boxes:
            dim = Image.new("RGBA", (width, height), (6, 10, 20, 96))
            dd = ImageDraw.Draw(dim)
            # Keep terminal chrome bright and cut out every highlighted output block
            dd.rectangle([wx0, wy0, wx1, wy0 + chrome_h], fill=(0, 0, 0, 0))
            for bx0, by0, bx1, by1, _ in group_boxes:
                dd.rounded_rectangle([bx0, by0, bx1, by1], radius=s(12), fill=(0, 0, 0, 0))
            img = Image.alpha_composite(img, dim)

            ov = Image.new("RGBA", (width, height), (0, 0, 0, 0))
            od = ImageDraw.Draw(ov)
            for bx0, by0, bx1, by1, g_label in group_boxes:
                od.rounded_rectangle([bx0 - s(3), by0 - s(3), bx1 + s(3), by1 + s(3)], radius=s(14), outline=(251, 188, 4, 155), width=s(5))
                od.rounded_rectangle([bx0, by0, bx1, by1], radius=s(12), outline=(26, 115, 232, 255), width=s(4))
                if g_label:
                    f_lbl = _load_font(UI_FONTS_B, s(21), text=g_label)
                    lw = int(od.textlength(g_label, font=f_lbl))
                    pw, ph = lw + s(28), s(38)
                    px = bx1 - pw - s(10)
                    py = by0 - ph - s(8) if by0 - ph - s(8) > wy0 + chrome_h + s(6) else min(wy1 - ph - s(8), by1 + s(8))
                    od.rounded_rectangle([px, py, px + pw, py + ph], radius=s(19), fill=(26, 115, 232, 248))
                    od.text((px + s(14), py + s(7)), g_label, font=f_lbl, fill=(255, 255, 255, 255))
            img = Image.alpha_composite(img, ov)

    return img.convert("RGB")
