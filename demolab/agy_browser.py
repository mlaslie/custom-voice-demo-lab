"""Built-in Browser onboarding, frame ingestion, and pre-render readiness checks.

All live website demos (e.g. Google Cloud Console, SaaS dashboards, localhost apps) run 100% inside
the host's built-in browser (Google Antigravity's `browser` subagent or Claude Desktop's built-in
Chromium side-panel browser) — zero external Playwright or standalone browser windows:
  1. Onboarding check: the built-in browser navigates to `base_url`, checks if the user is signed in,
     pauses for interactive sign-in inside the Browser pane if needed, and records status via `record_web_auth`.
  2. Live step execution & capture: the built-in browser performs each `step` segment's actions and captures
     `before` / `during` / `result` screenshots (via local file `path` or `image_b64` / `data_url`), which
     are normalized to 1080p/4K here via `record_step_frames`.
"""
from __future__ import annotations

import base64
import io
import pathlib
import shutil
import subprocess
import tempfile
import time
import urllib.parse

from PIL import Image

from . import config, store
from .models import Check, HighlightBox, LiveEntry, Project, StepFrame, WebAuth, WebAuthStatus, new_id

_VIDEO_EXTS = {".mp4", ".webm", ".mov", ".mkv", ".m4v"}

W, H = 1920, 1080

PROBE_HEURISTICS: dict[str, object] = {
    "logged_out_layers": [
        {
            "kind": "idp_blocked",
            "order": 1,
            "description": "Navigation blocked or redirected to an external identity provider host.",
            "signals": [
                "NAVIGATION_NEEDS_PERMISSION",
                "BROWSER_HOST_FACTS blocked auth origin",
            ],
            "auth_hosts": [
                "accounts.google.com",
                "login.microsoftonline.com",
                "login.live.com",
                "*.okta.com",
                "*.oktapreview.com",
                "*.auth0.com",
                "github.com/login",
                "github.com/session",
            ],
        },
        {
            "kind": "login_url",
            "order": 2,
            "description": "Final URL path or HTTP auth status indicates a login or SSO gate.",
            "url_patterns": ["/login", "/signin", "/sign-in", "/sso", "/auth", "/oauth"],
            "http_statuses": [401, 403],
        },
        {
            "kind": "dom_login_form",
            "order": 3,
            "description": "Visible password input or sign-in / SSO CTA without authenticated app chrome.",
            "dom_signals": [
                'input[type="password"]',
                'button or link matching "Sign in", "Log in", "Continue with SSO", "Continue with Google"',
                "Missing authenticated workspace header, project switcher, or account avatar menu",
            ],
        },
    ],
    "http_auth": {
        "kind": "http_auth",
        "description": "Browser HTTP 401/403 Basic or Digest authentication challenge.",
    },
    "active_identity_hints": {
        "google_cloud_console": {
            "account_selectors": [
                'button[aria-label*="Google Account"]',
                'a[aria-label*="Google Account"]',
                "[data-ogsr-up] img, header [aria-label*='@']",
            ],
            "org_or_project_extraction": [
                "URL query parameter `project=<project-id>`",
                "Cloud Console top-bar project switcher button label",
            ],
        },
        "generic_saas": {
            "account_extraction": [
                "Top-right profile/avatar button aria-label or popover text (email or handle)",
            ],
            "org_or_project_extraction": [
                "Active workspace, organization, or tenant switcher text in header/sidebar",
                "Origin host and port for localhost/self-hosted apps",
            ],
        },
        "safety_rule": "Never read, extract, or transmit passwords, cookies, API keys, or session tokens.",
    },
}


def _classify_provider(hostname: str) -> str:
    host = hostname.lower().strip("[]")
    if not host:
        return "generic"
    if host in ("localhost", "127.0.0.1", "::1", "0.0.0.0") or host.endswith((".localhost", ".local")):
        return "localhost"
    if host == "google.com" or host.endswith(".google.com"):
        return "google"
    if host in (
        "microsoftonline.com",
        "live.com",
        "azure.com",
        "office.com",
        "office365.com",
        "sharepoint.com",
        "microsoft.com",
    ) or host.endswith((
        ".microsoftonline.com",
        ".live.com",
        ".azure.com",
        ".azure.net",
        ".office.com",
        ".office365.com",
        ".sharepoint.com",
        ".microsoft.com",
        ".visualstudio.com",
    )):
        return "microsoft"
    if host == "github.com" or host.endswith(".github.com"):
        return "github"
    return "generic"


def build_auth_switch_plan(
    base_url: str,
    target_account: str = "",
    cleared_step_frames: bool = False,
) -> dict:
    """Build a tiered logout / account-switching plan for the target `base_url`."""
    raw_url = (base_url or "").strip()
    parsed = urllib.parse.urlparse(raw_url if "://" in raw_url or not raw_url else f"https://{raw_url}")
    hostname = (parsed.hostname or "").lower()
    provider = _classify_provider(hostname)
    target = (target_account or "").strip()
    encoded_url = urllib.parse.quote(raw_url, safe="")

    if provider == "google":
        strategy = "idp_account_chooser"
        action_url = (
            f"https://accounts.google.com/AccountChooser?continue={encoded_url}"
            if raw_url
            else "https://accounts.google.com/AccountChooser"
        )
    elif provider == "microsoft":
        strategy = "idp_account_chooser"
        action_url = (
            f"https://login.microsoftonline.com/common/oauth2/v2.0/logout?post_logout_redirect_uri={encoded_url}"
            if raw_url
            else "https://login.microsoftonline.com/common/oauth2/v2.0/logout"
        )
    elif provider == "github":
        strategy = "idp_account_chooser"
        action_url = "https://github.com/logout"
    else:
        strategy = "origin_storage_wipe"
        action_url = raw_url

    clear_storage_script = (
        "// 1. Run inside page context on the target origin (execute_browser_javascript / page.evaluate):\n"
        "(async () => {\n"
        "  try { localStorage.clear(); } catch (e) {}\n"
        "  try { sessionStorage.clear(); } catch (e) {}\n"
        "  if (window.indexedDB && indexedDB.databases) {\n"
        "    try {\n"
        "      const dbs = await indexedDB.databases();\n"
        "      await Promise.all(dbs.map((db) => db && db.name && new Promise((resolve) => {\n"
        "        const req = indexedDB.deleteDatabase(db.name);\n"
        "        req.onsuccess = req.onerror = req.onblocked = () => resolve();\n"
        "      })));\n"
        "    } catch (e) {}\n"
        "  }\n"
        "  try {\n"
        "    for (const raw of document.cookie.split(';')) {\n"
        "      const name = raw.split('=')[0].trim();\n"
        "      if (!name) continue;\n"
        "      document.cookie = `${name}=; expires=Thu, 01 Jan 1970 00:00:00 GMT; path=/`;\n"
        "      document.cookie = `${name}=; expires=Thu, 01 Jan 1970 00:00:00 GMT; path=/; domain=${location.hostname}`;\n"
        "    }\n"
        "  } catch (e) {}\n"
        "  location.reload();\n"
        "})();\n"
        "// 2. When Playwright context is available, also clear HttpOnly session cookies and reload:\n"
        "// await page.context().clearCookies();\n"
        "// await page.reload({ waitUntil: 'domcontentloaded' });"
    )

    target_note = (
        f"Target account/project: `{target}`."
        if target
        else "Ask the user which account/project they want to sign into inside the Browser pane."
    )
    frames_note = " Previously captured step frames were cleared." if cleared_step_frames else ""

    if strategy == "idp_account_chooser":
        agent_instructions = (
            f"Switch account via `{provider}` IdP chooser (`{strategy}`). "
            f"Navigate the existing Antigravity Browser tab to `{action_url}` (or open the in-app avatar menu on "
            f"`{raw_url or hostname}` if `{hostname}` / IdP navigation requires user permission), ask the user to "
            f"choose or sign in with the desired account inside the Browser pane, and stop/wait for their reply. "
            f"{target_note} Once they confirm, navigate back to `{raw_url or action_url}`, verify the active "
            f"identity and capture a preflight screenshot, then call `record_web_auth(status='authenticated', ...)`."
            f"{frames_note}"
        )
    else:
        agent_instructions = (
            f"Switch account on `{raw_url or hostname or 'target origin'}` via `{strategy}`. "
            f"Navigate the Antigravity Browser tab to `{raw_url or '/'}`, execute `clear_storage_script` "
            f"(and `page.context().clearCookies()` if Playwright context is accessible) to wipe localStorage, "
            f"sessionStorage, IndexedDB, and cookies, then reload `{raw_url or '/'}` to confirm the login screen "
            f"appears. Capture a preflight screenshot, call `record_web_auth(status='login_required', ...)`, and "
            f"ask the user to sign in inside the Browser pane. {target_note} Once they confirm, verify the new "
            f"identity and call `record_web_auth(status='authenticated', ...)`."
            f"{frames_note}"
        )

    return {
        "provider": provider,
        "strategy": strategy,
        "base_url": raw_url,
        "hostname": hostname,
        "action_url": action_url,
        "target_account": target,
        "cleared_step_frames": cleared_step_frames,
        "clear_storage_script": clear_storage_script,
        "agent_instructions": agent_instructions,
    }


def _clear_project_step_frames(pid: str, p: Project) -> None:
    frames_dir = store.sub(pid, "frames")
    for item in frames_dir.iterdir():
        if item.is_file():
            item.unlink(missing_ok=True)
    for s in p.segments:
        if s.type == "step":
            s.frames = []
    p.checks = []


def _fit_1080p(img: Image.Image) -> Image.Image:
    """Normalize a browser screenshot to 1920x1080 (or 3840x2160 if Retina HiDPI >=2560px) RGB."""
    rgb = img.convert("RGB")
    tw, th = (3840, 2160) if rgb.width >= 2560 else (W, H)
    if rgb.size == (tw, th):
        return rgb
    ratio = rgb.width / max(1, rgb.height)
    target = tw / th
    if abs(ratio - target) < 0.03:
        return rgb.resize((tw, th), Image.LANCZOS)
    # Scale up or down to fill full target height or width (Image.thumbnail never upscales <1080p!)
    bg = rgb.getpixel((0, 0))
    scale = min(tw / max(1, rgb.width), th / max(1, rgb.height))
    nw = max(1, min(tw, int(round(rgb.width * scale))))
    nh = max(1, min(th, int(round(rgb.height * scale))))
    fitted = rgb.resize((nw, nh), Image.LANCZOS)
    canvas = Image.new("RGB", (tw, th), bg)
    canvas.paste(fitted, ((tw - nw) // 2, (th - nh) // 2))
    return canvas


def _decode_image_b64(raw_b64: str) -> Image.Image:
    """Decode a raw base64 string or `data:image/...;base64,...` data URL into a PIL Image."""
    cleaned = raw_b64.strip()
    if cleaned.startswith("data:") and "," in cleaned:
        cleaned = cleaned.split(",", 1)[1]
    raw_bytes = base64.b64decode(cleaned)
    with Image.open(io.BytesIO(raw_bytes)) as im:
        return im.copy()


def record_web_auth(
    pid: str,
    status: str,
    checked_url: str = "",
    account_hint: str = "",
    detected_account: str = "",
    detected_org_or_project: str = "",
    target_account: str | None = None,
    auth_wall_kind: str = "",
    login_url: str = "",
    screenshot_path: str = "",
    screenshot_b64: str = "",
    clear_step_frames: bool = False,
    confirm_override: bool = False,
    require_account_confirmation: bool = False,
    notes: str = "",
) -> Project:
    """Record the result of probing/verifying user login and active identity in the built-in browser."""
    det_acct = detected_account.strip()
    det_org = detected_org_or_project.strip()
    hint = account_hint.strip() or " · ".join(x for x in (det_acct, det_org) if x)
    shot_str = (screenshot_path or "").strip()
    shot_b64 = (screenshot_b64 or "").strip()

    def apply(p: Project):
        prev_status = p.web_auth.status
        prev_confirmed = p.web_auth.user_confirmed
        effective_target = p.web_auth.target_account if target_account is None else target_account.strip()
        target_only_update = (
            status == prev_status
            and target_account is not None
            and not clear_step_frames
            and not confirm_override
            and not any((
                checked_url.strip(),
                account_hint.strip(),
                det_acct,
                det_org,
                auth_wall_kind.strip(),
                login_url.strip(),
                shot_str,
                shot_b64,
                notes.strip(),
            ))
        )
        eff_det_acct = p.web_auth.detected_account if target_only_update else det_acct
        eff_det_org = p.web_auth.detected_org_or_project if target_only_update else det_org
        eff_hint = p.web_auth.account_hint if target_only_update else hint
        eff_checked_url = (
            (p.web_auth.checked_url or p.base_url)
            if target_only_update
            else (checked_url.strip() or p.base_url)
        )
        eff_wall = p.web_auth.auth_wall_kind if target_only_update else auth_wall_kind.strip()
        eff_login_url = p.web_auth.login_url if target_only_update else login_url.strip()
        final_status = status
        final_notes = p.web_auth.notes if target_only_update else notes.strip()

        if (
            final_status == "authenticated"
            and not confirm_override
            and effective_target
            and (eff_det_acct or eff_hint)
            and effective_target.lower() not in f"{eff_det_acct} {eff_det_org} {eff_hint}".lower()
        ):
            final_status = "confirm_account"
            mismatch_note = (
                f"Detected account/project ({eff_hint or eff_det_acct}) does not match expected target "
                f"({effective_target}); confirm or switch account."
            )
            final_notes = f"{final_notes} — {mismatch_note}" if final_notes else mismatch_note
        elif (
            final_status == "authenticated"
            and require_account_confirmation
            and not confirm_override
            and not prev_confirmed
            and prev_status not in ("login_required", "switching_account")
        ):
            # When the browser launches and finds an already-logged-in session, always ask the user
            # to confirm whether that pre-existing account is the right one before starting the demo.
            final_status = "confirm_account"
            who_label = eff_hint or eff_det_acct or "active session"
            gate_note = f"Active session detected ({who_label}) — confirm with the user before starting the demo."
            if gate_note not in final_notes:
                final_notes = f"{final_notes} — {gate_note}" if final_notes else gate_note

        now = time.time()
        is_verified_ok = final_status in ("authenticated", "not_needed")
        eff_confirmed = True if is_verified_ok else False
        eff_verified_at = (p.web_auth.verified_at or now) if (target_only_update and is_verified_ok) else (now if is_verified_ok else 0)

        auth = WebAuth(
            status=final_status,  # type: ignore[arg-type]
            checked_url=eff_checked_url,
            account_hint=eff_hint,
            detected_account=eff_det_acct,
            detected_org_or_project=eff_det_org,
            target_account=effective_target,
            auth_wall_kind=eff_wall,
            login_url=eff_login_url,
            preview_shot=p.web_auth.preview_shot,
            user_confirmed=eff_confirmed,
            verified_at=eff_verified_at,
            notes=final_notes,
            updated_at=now,
        )

        if shot_b64:
            checks_dir = store.sub(pid, "checks")
            new_shot = f"auth_preview_{new_id('')[:6]}.png"
            im = _decode_image_b64(shot_b64)
            _fit_1080p(im).save(checks_dir / new_shot, format="PNG")
            old_shot = pathlib.Path(auth.preview_shot).name if auth.preview_shot else ""
            if old_shot and old_shot != new_shot:
                (checks_dir / old_shot).unlink(missing_ok=True)
            auth.preview_shot = new_shot
        elif shot_str:
            src = pathlib.Path(shot_str).expanduser()
            if src.is_file():
                checks_dir = store.sub(pid, "checks")
                new_shot = f"auth_preview_{new_id('')[:6]}.png"
                with Image.open(src) as im:
                    _fit_1080p(im).save(checks_dir / new_shot, format="PNG")
                old_shot = pathlib.Path(auth.preview_shot).name if auth.preview_shot else ""
                if old_shot and old_shot != new_shot:
                    (checks_dir / old_shot).unlink(missing_ok=True)
                auth.preview_shot = new_shot

        if clear_step_frames:
            _clear_project_step_frames(pid, p)

        p.web_auth = auth
        p.has_login = auth.status in ("authenticated", "not_needed")

    return store.mutate(pid, apply)


def _assemble_clip_from_frames(
    frame_paths: list[pathlib.Path],
    out_mp4: pathlib.Path,
    out_poster_png: pathlib.Path,
    fps: float = 8.0,
) -> None:
    """Assemble an ordered sequence of real live browser screenshots into a smooth 16:9 MP4 clip."""
    eff_fps = max(0.5, min(30.0, float(fps or 8.0)))
    step_dt = 1.0 / eff_fps
    with tempfile.TemporaryDirectory(prefix="demolab_burst_") as td:
        tmp_dir = pathlib.Path(td)
        norm_files: list[pathlib.Path] = []
        for idx, src in enumerate(frame_paths, start=1):
            dst = tmp_dir / f"f_{idx:05d}.png"
            with Image.open(src) as im:
                _fit_1080p(im).save(dst, format="PNG")
            norm_files.append(dst)

        # Save the final settled frame as the crisp poster preview PNG
        shutil.copy2(norm_files[-1], out_poster_png)

        def _q(p: pathlib.Path) -> str:
            return str(p).replace("'", "'\\''")

        lines = ["ffconcat version 1.0"]
        for idx, nf in enumerate(norm_files):
            if idx == 0:
                dur = max(step_dt, 0.25)
            elif idx == len(norm_files) - 1:
                dur = max(step_dt, 0.65)
            else:
                dur = step_dt
            lines.append(f"file '{_q(nf)}'")
            lines.append(f"duration {dur:.4f}")
        lines.append(f"file '{_q(norm_files[-1])}'")
        concat_txt = tmp_dir / "concat.txt"
        concat_txt.write_text("\n".join(lines) + "\n", encoding="utf-8")

        subprocess.run(
            [
                "ffmpeg", "-y", "-hide_banner", "-loglevel", "error",
                "-f", "concat", "-safe", "0", "-i", str(concat_txt),
                "-fps_mode", "cfr", "-r", "15",
                "-c:v", "libx264", "-preset", "veryfast", "-crf", "17",
                "-pix_fmt", "yuv420p", "-movflags", "+faststart",
                str(out_mp4),
            ],
            check=True,
        )


def _extract_clip_poster(clip_file: pathlib.Path, out_png: pathlib.Path) -> None:
    """Extract a crisp 16:9 poster frame from a live video clip using ffmpeg."""
    tmp = out_png.with_suffix(".raw.png")
    try:
        subprocess.run(
            [
                "ffmpeg", "-y", "-hide_banner", "-loglevel", "error",
                "-i", str(clip_file),
                "-frames:v", "1",
                str(tmp),
            ],
            check=True,
        )
        with Image.open(tmp) as im:
            _fit_1080p(im).save(out_png, format="PNG")
    finally:
        tmp.unlink(missing_ok=True)


def confirm_web_auth(pid: str, target_account: str = "") -> Project:
    """Confirm the detected browser account/session so live capture and rendering can proceed."""
    cleaned_target = target_account.strip()

    def apply(p: Project):
        now = time.time()
        p.web_auth.status = "authenticated"
        if cleaned_target:
            p.web_auth.target_account = cleaned_target
        p.web_auth.auth_wall_kind = ""
        p.web_auth.login_url = ""
        p.web_auth.user_confirmed = True
        p.web_auth.verified_at = now
        p.web_auth.updated_at = now
        p.has_login = True

    return store.mutate(pid, apply)


def switch_web_auth(
    pid: str,
    target_account: str = "",
    clear_step_frames: bool = True,
    notes: str = "",
) -> tuple[Project, dict]:
    """Mark project as `switching_account`, optionally clear step frames, and return `(project, switch_plan)`."""
    cleaned_target = target_account.strip()
    cleaned_notes = notes.strip()

    def apply(p: Project):
        prev_parts = [x for x in (p.web_auth.detected_account, p.web_auth.detected_org_or_project) if x]
        prev_summary = p.web_auth.account_hint or " · ".join(prev_parts)
        note_text = cleaned_notes or (
            f"Switching from previous account: {prev_summary}"
            if prev_summary
            else "Switching account in built-in Browser."
        )
        p.web_auth.status = "switching_account"
        p.web_auth.checked_url = p.web_auth.checked_url or p.base_url
        p.web_auth.detected_account = ""
        p.web_auth.detected_org_or_project = ""
        p.web_auth.account_hint = ""
        p.web_auth.auth_wall_kind = ""
        p.web_auth.login_url = ""
        p.web_auth.user_confirmed = False
        p.web_auth.verified_at = 0
        if cleaned_target:
            p.web_auth.target_account = cleaned_target
        p.web_auth.notes = note_text
        p.web_auth.updated_at = time.time()
        p.has_login = False
        if clear_step_frames:
            _clear_project_step_frames(pid, p)

    project = store.mutate(pid, apply)
    switch_plan = build_auth_switch_plan(
        project.base_url,
        target_account=project.web_auth.target_account,
        cleared_step_frames=clear_step_frames,
    )
    return project, switch_plan


def reset_web_auth(pid: str, clear_target: bool = False, notes: str = "Reset in Studio") -> Project:
    """Reset web auth to `unchecked`, unlink `preview_shot`, and preserve `target_account` unless `clear_target`."""
    def apply(p: Project):
        if p.web_auth.preview_shot:
            checks_dir = store.sub(pid, "checks")
            (checks_dir / pathlib.Path(p.web_auth.preview_shot).name).unlink(missing_ok=True)
        kept_target = "" if clear_target else p.web_auth.target_account
        p.web_auth = WebAuth(
            status="unchecked",
            target_account=kept_target,
            notes=notes.strip(),
            updated_at=time.time(),
        )
        p.has_login = False

    return store.mutate(pid, apply)


def record_step_frames(
    pid: str,
    seg_id: str,
    frames_in: list[dict],
    append: bool = False,
) -> Project:
    """Ingest 1+ screenshots and/or live video clips captured by the built-in browser for a `step` segment."""
    if not frames_in:
        raise ValueError("Provide at least one captured screenshot or video clip in `frames`.")

    p0 = store.get(pid)
    seg0 = p0.segment(seg_id)
    if seg0.type != "step":
        raise ValueError(f"Segment {seg_id} is type {seg0.type!r}; only 'step' segments accept browser frames.")

    frames_dir = store.sub(pid, "frames")
    start_idx = len(seg0.frames) if append else 0
    built: list[StepFrame] = []

    for offset, raw in enumerate(frames_in):
        raw_b64 = str(raw.get("image_b64") or raw.get("data_url") or raw.get("screenshot_b64") or "").strip()
        src_str = str(raw.get("path") or raw.get("file") or "").strip()
        clip_str = str(raw.get("clip_path") or raw.get("video_path") or raw.get("clip") or "").strip()
        raw_clip_frames = raw.get("clip_frames") or []
        if not isinstance(raw_clip_frames, list):
            raise ValueError(f"Frame {offset + 1}: `clip_frames` must be a list of image file paths.")
        if not raw_b64 and not src_str and not clip_str and not raw_clip_frames:
            raise ValueError(
                f"Frame {offset + 1} is missing `path`, `image_b64` / `data_url`, `clip_path`, or `clip_frames`."
            )

        fid = new_id("frm_")
        out_name = f"{seg_id}_{start_idx + offset + 1:02d}_{fid[-6:]}.png"
        clip_name = ""

        if raw_clip_frames:
            resolved_burst: list[pathlib.Path] = []
            for item in raw_clip_frames:
                p_str = str(item.get("path") if isinstance(item, dict) else item or "").strip()
                if not p_str:
                    continue
                fp = pathlib.Path(p_str).expanduser()
                if not fp.is_file():
                    cand = frames_dir / fp.name
                    if cand.is_file():
                        fp = cand
                    else:
                        raise FileNotFoundError(f"Burst frame file not found: {fp}")
                resolved_burst.append(fp)
            if not resolved_burst:
                raise ValueError(f"Frame {offset + 1}: `clip_frames` contained no valid image paths.")
            clip_name = f"{seg_id}_{start_idx + offset + 1:02d}_{fid[-6:]}.mp4"
            clip_fps = float(raw.get("clip_fps") or 8.0)
            _assemble_clip_from_frames(resolved_burst, frames_dir / clip_name, frames_dir / out_name, fps=clip_fps)
        elif clip_str:
            csrc = pathlib.Path(clip_str).expanduser()
            if not csrc.is_file():
                cand = frames_dir / csrc.name
                if cand.is_file():
                    csrc = cand
                else:
                    raise FileNotFoundError(f"Video clip file not found: {csrc}")
            ext = csrc.suffix.lower()
            if ext not in _VIDEO_EXTS:
                raise ValueError(f"Unsupported video clip format {ext!r}; expected one of {sorted(_VIDEO_EXTS)}.")
            clip_name = f"{seg_id}_{start_idx + offset + 1:02d}_{fid[-6:]}{ext}"
            shutil.copy2(csrc, frames_dir / clip_name)

        if raw_b64:
            im = _decode_image_b64(raw_b64)
            _fit_1080p(im).save(frames_dir / out_name, format="PNG")
        elif src_str:
            src = pathlib.Path(src_str).expanduser()
            if not src.is_file():
                cand = frames_dir / src.name
                if cand.is_file():
                    src = cand
                else:
                    raise FileNotFoundError(f"Screenshot file not found: {src}")
            with Image.open(src) as im:
                _fit_1080p(im).save(frames_dir / out_name, format="PNG")
        elif clip_name and not (frames_dir / out_name).is_file():
            _extract_clip_poster(frames_dir / clip_name, frames_dir / out_name)

        hl = HighlightBox.model_validate(raw["highlight"]) if raw.get("highlight") else None
        zm = HighlightBox.model_validate(raw["zoom_to"]) if raw.get("zoom_to") else None
        le = LiveEntry.model_validate(raw["live_entry"]) if raw.get("live_entry") else None
        # Ensure live_entry interactions always carry a visible highlight callout on their target box.
        if le is not None and hl is None and le.target_box is not None:
            hl_label = le.target_box.label or le.option or (le.text[:40] if le.text else "")
            hl = HighlightBox(
                x=le.target_box.x,
                y=le.target_box.y,
                w=le.target_box.w,
                h=le.target_box.h,
                label=hl_label,
            )
        elif le is not None and le.target_box is None and hl is not None:
            le = le.model_copy(update={"target_box": hl})

        ff_w = str(raw.get("ff_what") or "").strip()
        raw_phase = str(raw.get("phase") or "").strip()
        eff_phase = raw_phase or ("ff" if ff_w else "during")
        built.append(
            StepFrame(
                id=fid,
                file=out_name,
                clip=clip_name,
                phase=eff_phase,  # type: ignore[arg-type]
                caption=str(raw.get("caption") or "").strip(),
                weight=max(0.1, float(raw.get("weight") or 1.0)),
                highlight=hl,
                zoom_to=zm,
                live_entry=le,
                ff_what=ff_w,
                ff_elapsed=float(raw.get("ff_elapsed") or 0),
            )
        )

    def apply(p: Project):
        s = p.segment(seg_id)
        if not append:
            for old in s.frames:
                (frames_dir / old.file).unlink(missing_ok=True)
                if old.clip:
                    (frames_dir / old.clip).unlink(missing_ok=True)
            s.frames = built
        else:
            s.frames.extend(built)
        p.checks = [c for c in p.checks if c.segment_id != seg_id]
        p.checks.append(Check(segment_id=seg_id, index=0, ok=True, shot=s.frames[-1].file))

    return store.mutate(pid, apply)


def update_step_frame(pid: str, seg_id: str, frame_id: str, changes: dict) -> Project:
    """Update visual timing (`weight`), `phase`, `caption`, fast-forward metadata, `highlight`, `zoom_to`, or `live_entry`."""
    def apply(p: Project):
        seg = p.segment(seg_id)
        if seg.type != "step":
            raise ValueError(f"Segment {seg_id} is type {seg.type!r}; only 'step' segments have browser frames.")
        idx = next((i for i, f in enumerate(seg.frames) if f.id == frame_id), -1)
        if idx < 0:
            raise KeyError(frame_id)
        cur = seg.frames[idx].model_dump()
        for k in ("phase", "caption", "ff_what", "ff_elapsed", "weight", "highlight", "zoom_to", "live_entry"):
            if k not in changes:
                continue
            val = changes[k]
            if k == "weight":
                cur[k] = max(0.1, float(val if val is not None else 1.0))
            elif k == "ff_elapsed":
                cur[k] = max(0.0, float(val if val is not None else 0.0))
            elif k in ("highlight", "zoom_to"):
                cur[k] = HighlightBox.model_validate(val).model_dump() if val else None
            elif k == "live_entry":
                cur[k] = LiveEntry.model_validate(val).model_dump() if val else None
            elif k in ("caption", "ff_what"):
                cur[k] = str(val or "").strip()
            else:
                cur[k] = val
        seg.frames[idx] = StepFrame.model_validate(cur)

    return store.mutate(pid, apply)


def delete_step_frame(pid: str, seg_id: str, frame_id: str) -> Project:
    """Delete a captured frame from a `step` segment and remove its image/clip from disk."""
    frames_dir = store.sub(pid, "frames")
    removed_files: list[str] = []

    def apply(p: Project):
        seg = p.segment(seg_id)
        if seg.type != "step":
            raise ValueError(f"Segment {seg_id} is type {seg.type!r}.")
        target = next((f for f in seg.frames if f.id == frame_id), None)
        if target is None:
            raise KeyError(frame_id)
        if target.file:
            removed_files.append(target.file)
        if target.clip:
            removed_files.append(target.clip)
        seg.frames = [f for f in seg.frames if f.id != frame_id]
        p.checks = [c for c in p.checks if c.segment_id != seg_id]
        if seg.frames:
            p.checks.append(Check(segment_id=seg_id, index=0, ok=True, shot=seg.frames[-1].file))

    updated = store.mutate(pid, apply)
    for fname in removed_files:
        if fname:
            (frames_dir / pathlib.Path(fname).name).unlink(missing_ok=True)
    return updated


def _web_auth_blocker(p: Project) -> str:
    st = p.web_auth.status
    if st == "confirm_account":
        who = p.web_auth.detected_account or p.web_auth.account_hint or "detected session"
        target = f" (expected {p.web_auth.target_account})" if p.web_auth.target_account else ""
        return (
            f"Account confirmation required (`confirm_account`): Antigravity Browser is signed in as "
            f"{who}{target}. Confirm with `confirm_web_auth` (or Studio Rehearse tab) or switch accounts "
            "with `prepare_web_auth_switch`."
        )
    if st == "switching_account":
        target = f" to {p.web_auth.target_account}" if p.web_auth.target_account else ""
        return (
            f"Account switch in progress (`switching_account`): finish switching{target} inside "
            "Antigravity's Browser pane and verify via `record_web_auth(status='authenticated')`."
        )
    if st == "login_required":
        wall = f" ({p.web_auth.auth_wall_kind})" if p.web_auth.auth_wall_kind else ""
        return (
            f"Website sign-in required (`login_required`{wall}): sign in inside Antigravity's Browser pane, "
            "then call `record_web_auth(status='authenticated')`."
        )
    return (
        f"Website login onboarding is `{st}` — probe `base_url` in Antigravity's browser "
        "and call `record_web_auth(status='authenticated' | 'not_needed')` first."
    )


def check_readiness(p: Project) -> dict:
    """Verify whether a project is completely ready for final MP4 rendering."""
    try:
        config.resolve(p.profile_id)
        voice_ready = True
    except config.SetupNeeded:
        voice_ready = False

    steps = [s for s in p.segments if s.type == "step"]
    needs_web_auth = bool(steps) or p.scenario in ("website", "hybrid") or bool(p.base_url.strip())
    web_auth_ok = True if not needs_web_auth else (
        p.web_auth.status in ("authenticated", "not_needed")
        or (p.web_auth.status == "unchecked" and p.has_login)
    )
    missing_frames = [
        {"segment_id": s.id, "title": s.title or f"Step {i + 1}"}
        for i, s in enumerate(p.segments)
        if s.type == "step" and not s.frames
    ]
    has_research = bool(p.research) or bool(p.research_summary.strip())

    blockers: list[str] = []
    warnings: list[str] = []

    if not voice_ready:
        blockers.append(
            "Voice setup needed: open Voice Demo Studio (/setup) to configure AI Studio or Google Cloud Agent Platform and pick a voice."
        )
    if needs_web_auth and not web_auth_ok:
        blockers.append(_web_auth_blocker(p))
    if not p.segments:
        blockers.append("No script segments exist yet (`write_script`).")
    elif not p.script_approved:
        blockers.append("Script has not been approved yet (`approve_script` or Approve button in Studio).")

    if steps:
        if not p.base_url:
            blockers.append("Script includes live website steps (`step`), but project `base_url` is empty.")
        if missing_frames:
            labels = ", ".join(f"{m['title']} ({m['segment_id']})" for m in missing_frames)
            blockers.append(f"Missing captured browser frames (`record_step_frames`) for: {labels}.")

    bad_slides = [
        f"{s.title or f'Slide segment {i + 1}'} (slide {s.slide})"
        for i, s in enumerate(p.segments)
        if s.type == "slide" and (s.slide is None or not 0 <= s.slide < len(p.slides))
    ]
    if bad_slides:
        blockers.append(
            f"Slide index out of range (project has {len(p.slides)} slides): {', '.join(bad_slides)}."
        )

    if not has_research:
        warnings.append(
            "No grounded research items saved (`save_research`). Ensure every technical claim is backed by docs, blogs, or slides."
        )

    web_capture_mode_required = bool(needs_web_auth and not p.web_capture_mode)
    if web_capture_mode_required:
        warnings.append(
            "Live website demo mode (`web_capture_mode`) has not been selected yet — ask the user to choose "
            "`live_video` (live data entry / interactive typing & selection) or `screenshots` (annotated screenshots)."
        )

    missing_highlights: list[dict] = []
    for s in steps:
        if not s.frames:
            continue
        act_f = [f for f in s.frames if f.phase not in ("result", "ff") and not f.ff_what.strip()]
        res_f = [f for f in s.frames if f.phase == "result"]
        ff_f = [f for f in s.frames if f.phase == "ff" or bool(f.ff_what.strip())]
        if len(act_f) >= 3 and len({round(float(f.weight or 1.0), 2) for f in act_f}) == 1 and len(s.narration.split()) >= 35:
            warnings.append(
                f"Step '{s.title or s.id}' has {len(act_f)} unweighted action frames across {len(s.narration.split())} words — "
                "pass proportional `weight` per frame (matching sentence length) or split into separate `step` segments so visuals stay in sync with narration."
            )
        if any(a.ff for a in s.actions) and not ff_f:
            warnings.append(
                f"Step '{s.title or s.id}' declares `ff=True` in actions without a fast-forward frame (`phase='ff'` / `ff_what`)."
            )
        # Mandatory highlight readiness check (applies to BOTH live_video and screenshots modes)
        if s.narration.strip() and act_f and not any(f.highlight is not None for f in act_f):
            missing_highlights.append({"segment_id": s.id, "title": s.title or s.id, "phase": "action"})
            warnings.append(
                f"Step '{s.title or s.id}' action frame(s) lack a `highlight` box — highlight the specific UI option or field the narrator describes."
            )
        if s.after_narration.strip() and res_f and not any(f.highlight is not None for f in res_f):
            missing_highlights.append({"segment_id": s.id, "title": s.title or s.id, "phase": "result"})
            warnings.append(
                f"Step '{s.title or s.id}' result frame(s) lack a `highlight` box — highlight the output or confirmation the narrator calls out."
            )
        # Live data-entry mode check
        if p.web_capture_mode == "live_video":
            has_interactive_action = any(a.op in ("fill", "click", "press", "hover", "scroll") for a in s.actions)
            during_count = sum(1 for f in act_f if f.phase == "during")
            has_live_motion = any(bool(f.clip) or f.live_entry is not None for f in act_f) or during_count >= 2
            if has_interactive_action and not has_live_motion:
                warnings.append(
                    f"Step '{s.title or s.id}' is in `live_video` mode with interactive actions but only static screenshots — "
                    "attach `live_entry` (typing/select/click animation), a `clip_path` recording, or a multi-frame `during` burst."
                )

    return {
        "ready": len(blockers) == 0,
        "blockers": blockers,
        "warnings": warnings,
        "voice_ready": voice_ready,
        "script_approved": p.script_approved,
        "has_research": has_research,
        "research_count": len(p.research),
        "step_count": len(steps),
        "web_auth_status": p.web_auth.status,
        "web_capture_mode": p.web_capture_mode,
        "web_capture_mode_required": web_capture_mode_required,
        "missing_step_frames": missing_frames,
        "missing_highlights": missing_highlights,
    }
