"""MCP server (stdio) for Google Antigravity and Claude Desktop App.

Self-contained embedded-panel architecture (zero external system browser, zero standalone CLI):
  1. Research-grounded authoring: gather authoritative docs, blogs, videos, slide notes & live UI context,
     store citations via `save_research`, and draft narration via `script_guide` + `write_script`.
  2. Three automated scenarios (+ hybrid):
     - In-host created slides + session context + user instructions
     - User-provided slides (Google Slides URL/ID, `.pdf` + `.gslides.json`, or `.pptx`) + context + directions
     - Live website (e.g. `console.cloud.google.com`) + user context + instructions, orchestrated 100% inside
       the host's built-in browser (Antigravity's `browser` subagent or Claude Desktop's built-in side-panel
       browser) with a 4-part login/identity preflight, confirm/switch gate (`record_web_auth`,
       `confirm_web_auth`, `prepare_web_auth_switch`), and 1080p/4K step frame capture (`record_step_frames`).
  3. Embedded Studio UI:
     - Google Antigravity: native Sidecar auxiliary pane (`[Voice Demo Studio](sidecar://custom-voice-demo-lab/studio/)`)
     - Claude Desktop App: SEP-1865 MCP App (`ui://voice-demo-lab/studio.html` attached to `open_studio`)
     Configure Google AI Studio or Google Cloud Agent Platform credentials safely in the OS keychain,
     design/replicate custom `gemini-3.8-flash-tts` voices, review/approve scripts, and watch MP4 renders.
"""
from __future__ import annotations

import json
import pathlib
import re

from mcp.server.mcpserver import MCPServer
from mcp.types import ToolAnnotations

from . import __version__, client, config

READ = ToolAnnotations(readOnlyHint=True)
SIDECAR_PILL = "[Voice Demo Studio](sidecar://custom-voice-demo-lab/studio/)"
PLUGIN_PILL = "[Voice Demo Lab](customization://custom-voice-demo-lab)"
STUDIO_APP_URI = "ui://voice-demo-lab/studio.html"

mcp = MCPServer(
    "voice-demo-lab",
    version=__version__,
    instructions=(
        "Voice Demo Lab is a self-contained embedded plugin for Google Antigravity and Claude Desktop App that "
        "automates grounded, narrated 1080p/4K demo/overview videos from slides (created in session or user-provided "
        "Google Slides / PDF / PPTX) and live websites, voiced in the user's custom or standard Gemini TTS voice "
        "(`gemini-3.8-flash-tts`) via either Google AI Studio or Google Cloud Agent Platform (ADC, Service Account "
        "JSON, or Express API key). Never launch external system browsers or ask for raw credentials in chat. "
        "Workflow: "
        "1) `get_settings()` — if `setup_needed` is true, check `get_agent_platform_adc_status()` / "
        "`connect_agent_platform_adc(...)` when the user wants Google Cloud Agent Platform via ADC, or call "
        f"`open_studio(page='setup')` (and in Antigravity share {SIDECAR_PILL} in chat) so they can configure "
        "credentials and choose/create a voice inside the embedded Studio panel. "
        "2) `start_demo(..., web_capture_mode=..., target_account=...)` — attach slide decks and/or `base_url` "
        "(plus optional `target_account` email/project/workspace hint). "
        "WHEN A LIVE WEBSITE OR HYBRID DEMO IS SELECTED (`scenario='website'|'hybrid'` or `base_url` set) and the "
        "user has not already chosen a mode, ALWAYS ASK the user which live demo mode they want before capturing: "
        "(1) `live_video` (Live Data Entry / Interactive — shows live typing, option selection, cursor motion & click "
        "ripples, rapid bursts, or recorded clips), or (2) `screenshots` (Annotated Screenshots — crisp key-state "
        "screenshots with spotlight highlights and smooth transitions). Save their choice via `start_demo` or "
        "`update_project(project_id, web_capture_mode=...)`. "
        "BOTH modes MUST attach a `highlight` box on every narrated UI option, input field, or output so what the "
        "narrator mentions is visually spotlighted on screen. "
        "3) MANDATORY PRE-DEMO BROWSER LOGIN & ACCOUNT GATE for any Web UI or Hybrid demo (`base_url` / "
        "`scenario='website'|'hybrid'`): PRIOR to writing the demo script or capturing demo frames, ALWAYS launch "
        "the host's built-in browser (Antigravity `browser` subagent or Claude Desktop built-in browser) to `base_url`: "
        "(a) If the user is NOT logged in (`login_required`), record `record_web_auth(status='login_required', ...)`, "
        "leave the Browser pane on the login screen, ask the user to log in, and STOP/WAIT; once the user confirms "
        "they logged in, run a quick verification check on `base_url` (confirming login succeeded + extracting "
        "`detected_account`, `detected_org_or_project`, and a 16:9 screenshot) and call "
        "`record_web_auth(status='authenticated', ...)` before moving on to the demo; "
        "(b) If an account IS ALREADY logged in when the browser launches, record `record_web_auth` (which holds "
        "`status='confirm_account'`) and ASK the user whether that logged-in account is the right one — if yes, call "
        "`confirm_web_auth(project_id)`, run a quick check if needed, and move on to the demo; if no, call "
        "`prepare_web_auth_switch(project_id)` so they can sign into the right account, then run the quick check once "
        "they sign in. (`write_script` and `record_step_frames` are hard-gated until `web_auth.status` is "
        "`'authenticated'` or `'not_needed'`). "
        "4) Research reality first (delegate to `demo-researcher` or use `search_web` / docs / slides / browser) "
        "and persist verified sources via `save_research(...)`. "
        "5) Read `script_guide()`, call `write_script(...)`, open/link Voice Demo Studio (`open_studio`), and wait "
        "for user approval (`approve_script` only when explicitly approved). "
        "6) For `step` segments (once auth is `authenticated` or `not_needed`), execute the walkthrough in the "
        "built-in browser and save `before` / `during` / `result` screenshots via `record_step_frames(...)` "
        "(passing either `path` or `image_b64` / `data_url`). "
        "7) Verify with `check_demo_readiness(...)` and run `render(...)`. "
        "8) MANDATORY POST-RENDER VISUAL QA GATE BEFORE RETURNING ANY VIDEO: After `render(...)` finishes, ALWAYS "
        "inspect the rendered MP4 via `inspect_render_qa(project_id=...)` (or `qa` in the render job result), "
        "visually read EVERY contact sheet PNG (`read_file`) to confirm (a) every specific UI option, input, or "
        "output the narrator mentions is clearly visible, unscrolled, HIGHLIGHTED accurately, and closely matches "
        "the spoken narration, (b) in `live_video` mode live data entry / selection renders cleanly, (c) fast-forward "
        "banners appear ONLY on silent in-progress bridges (never over spoken narration or finished result screens), "
        "and (d) cross-platform capabilities are stated generically across all connected sources. Fix any mismatch "
        "or missing highlight and re-render before presenting the video to the user, then record "
        "`record_render_qa(project_id=..., status='passed', ...)`."
    ),
)


def _decks(p: dict) -> list[dict]:
    """Each deck with its slides' text and speaker notes, so the script can explain what each slide means."""
    return [
        {
            "label": s["label"],
            "kind": s["kind"],
            "slides": f"{s['slide_offset']}..{s['slide_offset'] + s['slide_count'] - 1}"
            if s["slide_count"]
            else "none (text only)",
            "content": s["text"][:14000],
        }
        for s in p["sources"]
        if s["kind"] in ("pptx", "pdf", "gslides")
    ]


def _summary(p: dict, decks: bool = False) -> dict:
    needs_web = p.get("scenario", "slides") in ("website", "hybrid") or bool((p.get("base_url") or "").strip())
    wcm = p.get("web_capture_mode", "")
    out = {
        "id": p["id"],
        "name": p["name"],
        "scenario": p.get("scenario", "slides"),
        "language": p.get("language", "en"),
        "localizations": sorted((p.get("localizations") or {}).keys()),
        "web_capture_mode": wcm,
        "web_capture_mode_required": bool(needs_web and not wcm),
        "base_url": p["base_url"],
        "goal": p["goal"],
        "audience": p.get("audience", ""),
        "instructions": p["instructions"],
        "resolution": p.get("resolution") or "(settings default)",
        "voice_profile": p.get("profile_id") or "(active profile)",
        "speed": p.get("speed") or "(the voice's)",
        "archived": bool(p.get("archived", False)),
        "script_approved": p["script_approved"],
        "web_auth": p.get("web_auth", {"status": "unchecked"}),
        "research_summary": p.get("research_summary", ""),
        "research_count": len(p.get("research", [])),
        "research": [
            {
                "id": r["id"],
                "title": r["title"],
                "source_type": r["source_type"],
                "url_or_path": r["url_or_path"],
                "verified_claims": r["verified_claims"],
            }
            for r in p.get("research", [])
        ],
        "slide_count": len(p["slides"]),
        "segments": [
            {
                k: (len(v) if k == "frames" else v)
                for k, v in s.items()
                if v not in ("", [], None) or k in ("type", "narration")
            }
            | ({"frame_files": [f["file"] for f in s.get("frames", [])]} if s.get("frames") else {})
            for s in p["segments"]
        ],
        "renders": [r["file"] for r in p["renders"]],
        "renders_detail": [
            {
                "index": idx,
                "file": r["file"],
                "seconds": r["seconds"],
                "resolution": r.get("resolution", "1080p"),
                "width": r.get("width", 1920),
                "height": r.get("height", 1080),
                "language": r.get("language", "en"),
                "language_name": r.get("language_name", "English"),
                "qa_status": r.get("qa_status", "pending"),
                **({"qa_summary": r["qa_summary"]} if r.get("qa_summary") else {}),
                **({"qa_issues": r["qa_issues"]} if r.get("qa_issues") else {}),
                **({"qa_contact_sheets": r["qa_contact_sheets"]} if r.get("qa_contact_sheets") else {}),
                **({"subtitles_vtt": r["subtitles_vtt"]} if r.get("subtitles_vtt") else {}),
                **({"subtitles_srt": r["subtitles_srt"]} if r.get("subtitles_srt") else {}),
                **({"drive_url": r["drive_url"]} if r.get("drive_url") else {}),
                **({"drive_file_id": r["drive_file_id"]} if r.get("drive_file_id") else {}),
                **({"drive_folder": r["drive_folder"]} if r.get("drive_folder") else {}),
            }
            for idx, r in enumerate(p["renders"])
        ],
        "studio_route": f"/projects/{p['id']}",
        "app_uri": STUDIO_APP_URI,
        "sidecar_pill": SIDECAR_PILL,
    }
    if decks:
        out["decks"] = _decks(p)
    return out


def _job(j: dict) -> dict:
    out = {k: j[k] for k in ("id", "kind", "state", "message", "result", "error")} | {"log": j["log"][-12:]}
    if j.get("kind") == "render" and j.get("state") == "done" and isinstance(j.get("result"), dict):
        qa_info = j["result"].get("qa") or {}
        if qa_info.get("qa_status") != "passed":
            out["qa_gate_required"] = True
            out["qa_next"] = (
                qa_info.get("next")
                or "MANDATORY: Inspect QA contact sheets (`inspect_render_qa` + `read_file`) and call `record_render_qa(status='passed')` before presenting the video to the user."
            )
    return out


def _studio_route(project_id: str = "", page: str = "") -> str:
    clean_page = page.strip().strip("/")
    if clean_page in ("setup", "auth", "voice-lab", "templates", "settings"):
        return f"/{clean_page}"
    if project_id.strip():
        return f"/projects/{project_id.strip()}"
    return "/"


def _render_mcp_app_html(route: str = "") -> str:
    """Build a self-contained SEP-1865 MCP App HTML document with inlined CSS/JS and loopback IPC bootstrap."""
    base = client.ensure_server()
    effective_route = route.strip()
    if not effective_route:
        try:
            effective_route = str(client.call("GET", "/api/ui-state").get("route") or "/")
        except Exception:
            effective_route = "/"
    if not effective_route.startswith("/"):
        effective_route = f"/{effective_route}"

    static_dir = pathlib.Path(__file__).resolve().parent / "static"
    index_path = static_dir / "index.html"
    if not index_path.is_file():
        return (
            "<!doctype html><html><body><p>Voice Demo Studio bundle not built yet. "
            "Run <code>npm run build</code> in <code>web/</code>.</p></body></html>"
        )
    html = index_path.read_text(encoding="utf-8")

    # Inline any stylesheet links
    def _inline_css(match: re.Match[str]) -> str:
        href = match.group(1).lstrip("/")
        css_file = (static_dir / href).resolve()
        if static_dir.resolve() in css_file.parents and css_file.is_file():
            css_text = css_file.read_text(encoding="utf-8").replace("</style", "<\\/style")
            return f"<style>{css_text}</style>"
        return ""

    html = re.sub(r'<link\s+[^>]*rel="stylesheet"[^>]*href="([^"]+)"[^>]*/?>', _inline_css, html)

    # Extract external JS bundles from <head> so we can place inline scripts safely at end of <body>
    js_chunks: list[str] = []

    def _collect_js(match: re.Match[str]) -> str:
        src = match.group(1).lstrip("/")
        js_file = (static_dir / src).resolve()
        if static_dir.resolve() in js_file.parents and js_file.is_file():
            raw_js = js_file.read_text(encoding="utf-8")
            escaped_js = re.sub(r"</(script)", r"<\\/\1", raw_js, flags=re.IGNORECASE)
            js_chunks.append(escaped_js)
        return ""

    html = re.sub(r'<script\s+[^>]*src="([^"]+)"[^>]*>\s*</script>', _collect_js, html)

    embed_json = json.dumps(
        {
            "mode": "mcp-app",
            "apiBase": base,
            "ipcToken": config.ipc_token(),
            "initialRoute": effective_route,
        }
    ).replace("</", "<\\/")
    boot_script = f"<script>window.__DEMOLAB_EMBED__ = {embed_json};</script>"
    html = html.replace("</head>", f"    {boot_script}\n  </head>", 1)

    if js_chunks:
        bundle_tags = "\n".join(f"<script>{chunk}</script>" for chunk in js_chunks)
        html = html.replace("</body>", f"{bundle_tags}\n  </body>", 1)
    return html


@mcp.resource(
    STUDIO_APP_URI,
    name="Voice Demo Studio",
    title="Voice Demo Studio",
    description=(
        "Embedded Voice Demo Studio UI for AI Studio & Agent Platform auth, custom Gemini 3.8 TTS voices, "
        "script approval, browser session verification, and 1080p/4K MP4 playback."
    ),
    mime_type="text/html;profile=mcp-app",
    meta={
        "ui": {
            "prefersBorder": False,
            "permissions": {"microphone": {}, "clipboardWrite": {}},
            "csp": {
                "connectDomains": ["http://127.0.0.1:*", "http://localhost:*"],
                "resourceDomains": ["http://127.0.0.1:*", "http://localhost:*"],
            },
        }
    },
)
def studio_app_resource() -> str:
    return _render_mcp_app_html()


@mcp.tool(meta={"ui": {"resourceUri": STUDIO_APP_URI}})
def open_studio(project_id: str = "", page: str = "") -> dict:
    """Open Voice Demo Studio inside the host's embedded panel (Claude Desktop MCP App view or Google
    Antigravity Sidecar auxiliary pane — never launches an external system browser).
    - `page`: `""` (project view or project list), `"setup"` / `"auth"` (AI Studio or Google Cloud Agent Platform
      authentication), `"voice-lab"` (default voice & delivery, custom voice replication, Voice Design/Remix, standard catalog), or
      `"settings"` (output folder, default resolution, audience, TTS model)."""
    client.ensure_server()
    route = _studio_route(project_id=project_id, page=page)
    client.call("POST", "/api/ui-state", json={"route": route})
    return {
        "route": route,
        "app_uri": STUDIO_APP_URI,
        "sidecar_pill": SIDECAR_PILL,
        "plugin_pill": PLUGIN_PILL,
        "hint": (
            f"Voice Demo Studio is ready at route `{route}` inside the embedded panel "
            f"(in Google Antigravity, also include {SIDECAR_PILL} verbatim in your chat reply so the user can "
            "toggle the side pane with one click)."
        ),
    }


def _cred_summary(k: dict) -> dict:
    out = {
        "id": k["id"],
        "name": k["name"],
        "provider": k.get("provider", "aistudio"),
        "auth_mode": k.get("auth_mode", "api_key"),
        "ends_with": k.get("hint", ""),
    }
    if k.get("project_id"):
        out["project_id"] = k["project_id"]
        out["location"] = k.get("location", "global")
    if k.get("service_account_email"):
        out["service_account_email"] = k["service_account_email"]
    return out


@mcp.tool(annotations=READ)
def get_settings() -> dict:
    """Setup state (`setup_needed`, `active_provider`, `studio_route`, `sidecar_pill`), active voice profile,
    saved profiles, saved credential summaries (never raw keys or Service Account JSONs), TTS model,
    default resolution, and output directory."""
    st = client.call("GET", "/api/settings")
    keys_by_id = {k["id"]: k for k in st["keys"]}
    return {
        **{k: st[k] for k in ("setup_needed", "tts_model", "output_dir", "audience", "fake_gemini")},
        "thank_you_subtitle": st.get("thank_you_subtitle", "Thanks for watching."),
        "active_provider": st.get("active_provider", ""),
        "default_resolution": st.get("default_resolution", "1080p"),
        "studio_route": "/setup" if st["setup_needed"] else "/settings",
        "app_uri": STUDIO_APP_URI,
        "sidecar_pill": SIDECAR_PILL,
        "active_profile": _profile(st["active"], keys_by_id) if st["active"] else None,
        "profiles": [_profile(v, keys_by_id) for v in st["profiles"]],
        "keys": [_cred_summary(k) for k in st["keys"]],
    }


def _profile(v: dict, keys_by_id: dict[str, dict] | None = None) -> dict:
    cred = (keys_by_id or {}).get(v.get("key_id", ""), {})
    return (
        {k: v[k] for k in ("id", "name", "description", "voice_name", "voice", "kind", "style", "speed")}
        | {
            "voice_type": v.get("voice_type", "prebuilt" if v.get("kind") == "standard" else "replicated"),
            "stateless": bool(v.get("stateless")),
            "provider": cred.get("provider", "aistudio"),
            "verified": bool(v.get("verified_at")),
            **({"expires_at": v["expires_at"]} if v.get("expires_at") else {}),
            **({"verify_error": v["verify_error"]} if v.get("verify_error") else {}),
        }
    )


@mcp.tool(annotations=READ)
def get_agent_platform_adc_status() -> dict:
    """Inspect local Google Cloud Application Default Credentials (`gcloud` / Workload Identity) readiness
    and discovered non-secret Google Cloud project IDs."""
    return client.call("GET", "/api/gcp/adc-status")


@mcp.tool()
def connect_agent_platform_adc(
    project_id: str,
    location: str = "global",
    name: str = "",
    quota_project_id: str = "",
) -> dict:
    """Connect and verify a Google Cloud Agent Platform project using local Application Default Credentials
    (`adc` — zero secrets passed in tool arguments). Custom voices on `gemini-3.8-flash-tts` automatically
    route through `global`."""
    r = client.call(
        "POST",
        "/api/keys",
        json={
            "name": name,
            "provider": "agent_platform",
            "auth_mode": "adc",
            "project_id": project_id,
            "location": location,
            "quota_project_id": quota_project_id,
        },
        timeout=90,
    )
    return {
        "credential": _cred_summary(r["key"]),
        "custom_voices": r["custom_voices"],
        "standard_voices": r.get("standard_voices", 0),
        "sidecar_pill": SIDECAR_PILL,
    }


@mcp.tool()
def design_voice(
    name: str,
    prompt: str,
    base_voice: str = "",
    credential: str = "",
    description: str = "",
    style: str = "",
    speed: float = 1.0,
    activate: bool = True,
) -> dict:
    """Create and verify a custom `gemini-3.8-flash-tts` voice via Voice Design or Voice Remix (`type='prompted'`)
    using an already-saved AI Studio or Google Cloud Agent Platform credential.
    - `prompt`: Natural-language description of vocal timbre, accent, age, and delivery (or relative edits when `base_voice` is set).
    - `base_voice`: Optional prebuilt speaker name (e.g. `'Puck'`, `'Kore'`) or existing `voice_...` ID to remix."""
    st = client.call("GET", "/api/settings")
    if not st["keys"]:
        raise ValueError(
            f"No AI Studio or Agent Platform credentials saved yet. Configure one in {SIDECAR_PILL} (/auth) or call `connect_agent_platform_adc`."
        )
    chosen_kid = ""
    if credential.strip():
        want = credential.strip().lower()
        hit = next(
            (k for k in st["keys"] if want in (k["id"].lower(), k["name"].lower(), k.get("project_id", "").lower())),
            None,
        )
        if not hit:
            raise ValueError(f"No saved credential matching {credential!r}.")
        chosen_kid = hit["id"]
    elif st.get("active") and st["active"].get("key_id"):
        chosen_kid = st["active"]["key_id"]
    else:
        chosen_kid = st["keys"][0]["id"]

    body: dict = {
        "key_id": chosen_kid,
        "name": name,
        "prompt": prompt,
        "base_voice": base_voice,
        "description": description,
        "speed": speed,
        "activate": activate,
    }
    if style.strip():
        body["style"] = style.strip()
    r = client.call("POST", "/api/custom-voices/design", json=body, timeout=180)
    keys_by_id = {k["id"]: k for k in r["settings"]["keys"]}
    return {
        "voice": r["voice"],
        "active_profile": _profile(r["settings"]["active"], keys_by_id) if r["settings"].get("active") else None,
        "sidecar_pill": SIDECAR_PILL,
    }


@mcp.tool()
def update_settings(
    tts_model: str | None = None,
    output_dir: str | None = None,
    default_resolution: str | None = None,
    audience: str | None = None,
    thank_you_subtitle: str | None = None,
) -> dict:
    """Update non-secret settings (`tts_model`, `output_dir`, `default_resolution` '1080p'|'4k', `audience`, `thank_you_subtitle`)."""
    body = {
        k: v
        for k, v in dict(
            tts_model=tts_model,
            output_dir=output_dir,
            default_resolution=default_resolution,
            audience=audience,
            thank_you_subtitle=thank_you_subtitle,
        ).items()
        if v is not None
    }
    client.call("PUT", "/api/settings", json=body)
    return get_settings()


@mcp.tool(annotations=READ)
def list_voice_profiles() -> dict:
    """List saved voice profiles (each pairing an AI Studio or Agent Platform credential with a custom or standard Gemini TTS voice) and the active profile."""
    st = client.call("GET", "/api/settings")
    keys_by_id = {k["id"]: k for k in st["keys"]}
    return {
        "active": st["active_profile"],
        "active_provider": st.get("active_provider", ""),
        "profiles": [_profile(v, keys_by_id) for v in st["profiles"]],
        "setup_needed": st["setup_needed"],
        "studio_route": "/voice-lab",
        "app_uri": STUDIO_APP_URI,
        "sidecar_pill": SIDECAR_PILL,
    }


def _find_profile(st: dict, profile: str) -> dict:
    want = profile.lower().strip()
    for v in st["profiles"]:
        if want in (v["id"].lower(), v["name"].lower()):
            return v
    names = ", ".join(v["name"] for v in st["profiles"]) or "none yet"
    raise ValueError(
        f"No voice profile called {profile!r}. Saved profiles: {names}. "
        f"Call `open_studio(page='voice-lab')` or open {SIDECAR_PILL} to add one."
    )


@mcp.tool()
def verify_voice_profile(profile: str = "") -> dict:
    """Test a saved voice profile end-to-end (key valid, voice accessible, short phrase synthesized)."""
    st = client.call("GET", "/api/settings")
    v = _find_profile(st, profile) if profile else st["active"]
    if not v:
        return {
            "verified": False,
            "error": "No voice set up yet.",
            "studio_route": "/setup",
            "app_uri": STUDIO_APP_URI,
            "sidecar_pill": SIDECAR_PILL,
        }
    r = client.call("POST", f"/api/profiles/{v['id']}/verify", timeout=120)
    return {
        "profile": v["name"],
        "verified": r["ok"],
        **(
            {
                "error": r["error"],
                "studio_route": "/voice-lab",
                "app_uri": STUDIO_APP_URI,
                "sidecar_pill": SIDECAR_PILL,
            }
            if not r["ok"]
            else {}
        ),
    }


@mcp.tool()
def use_voice_profile(profile: str, project_id: str = "") -> dict:
    """Switch narrator voice profile globally (when `project_id` is empty) or for a single project."""
    st_cur = client.call("GET", "/api/settings")
    keys_by_id = {k["id"]: k for k in st_cur["keys"]}
    v = _find_profile(st_cur, profile)
    if project_id:
        return _summary(client.call("PATCH", f"/api/projects/{project_id}", json={"profile_id": v["id"]})) | {
            "voice_profile": _profile(v, keys_by_id)
        }
    st = client.call("POST", f"/api/profiles/{v['id']}/activate")
    return {"active": _profile(st["active"], keys_by_id)}


@mcp.tool(annotations=READ)
def list_projects(status: str = "active") -> list:
    """List demo video projects, most recently updated first.
    `status`: `'active'` (default — excludes archived projects), `'archived'`, or `'all'`."""
    clean = status.strip().lower() or "active"
    if clean not in ("active", "archived", "all"):
        raise ValueError("status must be 'active', 'archived', or 'all'.")
    return client.call("GET", f"/api/projects?status={clean}")


@mcp.tool()
def bulk_update_projects(project_ids: list[str], action: str) -> dict:
    """Archive, unarchive, or delete multiple projects at once (`action`: `'archive'`, `'unarchive'`, or `'delete'`)."""
    clean_action = action.strip().lower()
    if clean_action not in ("archive", "unarchive", "delete"):
        raise ValueError("action must be 'archive', 'unarchive', or 'delete'.")
    return client.call("POST", "/api/projects/bulk", json={"project_ids": project_ids, "action": clean_action})


@mcp.tool()
def start_demo(
    title: str,
    goal: str,
    brief: str,
    scenario: str = "",
    language: str = "en",
    web_capture_mode: str = "",
    audience: str = "",
    instructions: str = "",
    base_url: str = "",
    decks: list[str] | None = None,
    gslides_jsons: list[str] | None = None,
    voice_profile: str = "",
    resolution: str = "",
    target_account: str = "",
) -> dict:
    """Create a new automated demo video project in Google Antigravity or Claude Desktop App.
    Supports:
    1) Session-created slides + context + user instructions (`scenario='slides'`, pass exported PDF/PPTX or Google Slides URL in `decks`)
    2) User-provided slides + context + directions (`scenario='slides'`, pass Google Slides URL, `.pdf`, or `.pptx` in `decks`)
    3) Live website + user context + instructions (`scenario='website'`, pass `base_url` e.g. `'https://console.cloud.google.com'`)
    4) Terminal / CLI code walkthrough (`scenario='terminal'`, live command typing, syntax-highlighted output, and output line spotlighting)
    5) Hybrid slides + live website + terminal (`scenario='hybrid'`, pass any combination)

    For live website / hybrid demos, set `web_capture_mode`:
      - `'live_video'` — Live Data Entry / Interactive (typing, option selection, cursor motion + click ripples, rapid bursts, or video clips)
      - `'screenshots'` — Annotated Screenshots (key-state 16:9 screenshots with spotlight highlights & smooth transitions)
    If omitted for a website/hybrid demo, `web_capture_mode_required` is returned as `True` — ask the user which mode they want and persist it via `update_project(project_id, web_capture_mode=...)`.

    Pass `target_account` when the user specifies an expected email, workspace, or cloud project so the
    website preflight probe can verify whether the active browser session matches.

    Tip for Google Slides in Antigravity: run `gslides readonly export <ID> deck.pdf --format pdf` and
    `gslides readonly info <ID> --json > deck.gslides.json` in your shell first so both 1080p slide visuals
    AND speaker notes are ingested cleanly, then pass `decks=['/abs/path/deck.pdf']`."""
    st = client.call("GET", "/api/settings")
    if st["setup_needed"]:
        return {
            "setup_needed": True,
            "studio_route": "/setup",
            "app_uri": STUDIO_APP_URI,
            "sidecar_pill": SIDECAR_PILL,
            "next": (
                f"Call `open_studio(page='setup')` (and in Antigravity include {SIDECAR_PILL} in your reply) so the "
                "user can configure AI Studio or Google Cloud Agent Platform and choose a voice (or call "
                "`connect_agent_platform_adc` if they asked to use local ADC); call `start_demo` again once done."
            ),
        }

    inferred_scenario = scenario.strip().lower()
    if inferred_scenario not in ("slides", "website", "terminal", "hybrid"):
        if base_url.strip() and decks:
            inferred_scenario = "hybrid"
        elif base_url.strip():
            inferred_scenario = "website"
        else:
            inferred_scenario = "slides"

    body: dict = dict(
        name=title,
        scenario=inferred_scenario,
        language=language.strip() or "en",
        goal=goal,
        brief=brief,
        audience=audience,
        instructions=instructions,
        base_url=base_url,
    )
    if web_capture_mode.strip():
        body["web_capture_mode"] = web_capture_mode.strip()
    if target_account.strip():
        body["target_account"] = target_account.strip()
    if resolution.strip():
        body["resolution"] = resolution.strip().lower()
    if voice_profile:
        body["profile_id"] = _find_profile(st, voice_profile)["id"]
    p = client.call("POST", "/api/projects", json=body)

    problems = []
    json_list = gslides_jsons or []
    for idx, ref in enumerate(decks or []):
        gjson = json_list[idx] if idx < len(json_list) else ""
        try:
            p = client.call(
                "POST",
                f"/api/projects/{p['id']}/decks",
                json={"ref": ref, "gslides_json": gjson},
            )
        except Exception as e:
            problems.append(f"{ref}: {e}")

    out = _summary(p, decks=True)
    if problems:
        out["deck_problems"] = problems
    if base_url.strip() or inferred_scenario in ("website", "hybrid"):
        out["web_auth_gate_required"] = True
        mode_prompt = (
            "FIRST, ASK THE USER WHICH LIVE DEMO MODE THEY WANT (`web_capture_mode` is unset): "
            "(1) `live_video` — Live Data Entry (shows live typing, option selection, cursor motion/ripples, or clips) "
            "or (2) `screenshots` — Annotated Screenshots (crisp key-state screenshots with spotlight callouts). "
            "Save their choice with `update_project(project_id, web_capture_mode=...)`. "
            if not out.get("web_capture_mode")
            else f"Live demo mode: `{out['web_capture_mode']}` (highlight every narrated option, input, or output!). "
        )
        out["next"] = (
            mode_prompt
            + "MANDATORY STEP 1 (PRIOR TO DEMO): Launch the host's built-in browser to `base_url` right now. "
            "• If NOT logged in: call `record_web_auth(status='login_required', ...)`, keep the Browser pane open on "
            "the login page, ask the user to log in, and wait; once they log in, do a quick check on `base_url` and "
            "call `record_web_auth(status='authenticated', ...)` to move on to the demo. "
            "• If ALREADY logged in: call `record_web_auth(status='confirm_account', detected_account=..., ...)` and "
            "ask the user to confirm if the currently logged-in account is correct (`confirm_web_auth` if yes, or "
            "`prepare_web_auth_switch` if they need a different account). "
            "STEP 2 (ONCE CONFIRMED): Research (`save_research`), author script (`script_guide` -> `write_script`), "
            f"open Studio (`open_studio` / {SIDECAR_PILL}), capture live browser frames with mandatory `highlight` callouts "
            "(`record_step_frames`), `render`, and complete mandatory post-render visual QA (`inspect_render_qa` -> `record_render_qa`)."
        )
    else:
        out["next"] = (
            "1) Research authoritative docs/blogs/videos for the slide topics (`demo-researcher`) and call `save_research`. "
            f"2) Read `script_guide`, call `write_script`, and share {SIDECAR_PILL} with the user."
        )
    return out


@mcp.tool()
def save_research(
    project_id: str,
    summary: str,
    items: list[dict],
    append: bool = False,
) -> dict:
    """Save verified research findings so the narration script is grounded in reality (technical docs, recent
    blogs/announcements, release notes, videos, slide speaker notes, and live UI facts).
    Each item in `items`:
      `{"title": "...", "source_type": "docs"|"blog"|"video"|"slide"|"webpage"|"code"|"context",
        "url_or_path": "...", "summary": "...", "verified_claims": ["claim 1", "claim 2"]}`."""
    p = client.call(
        "POST",
        f"/api/projects/{project_id}/research",
        json={"summary": summary, "items": items, "append": append},
    )
    return _summary(p)


def _web_auth_gate_error(p: dict, has_step_segments: bool = False) -> dict | None:
    """Return a structured pre-demo browser auth gate response when a web/hybrid demo has not confirmed login yet."""
    needs_web = (
        has_step_segments
        or p.get("scenario") in ("website", "hybrid")
        or bool((p.get("base_url") or "").strip())
    )
    if not needs_web:
        return None
    wa = p.get("web_auth") or {}
    st = wa.get("status", "unchecked")
    if st in ("authenticated", "not_needed") or (st == "unchecked" and p.get("has_login")):
        return None

    who = wa.get("detected_account") or wa.get("account_hint") or "detected account"
    target_url = p.get("base_url") or wa.get("checked_url") or "the target URL"
    if st == "confirm_account":
        msg = (
            f"Pre-demo account confirmation required: browser is currently logged into {who} on {target_url}. "
            "Ask the user whether this is the right account for the demo — call `confirm_web_auth(project_id)` once "
            "they confirm (or `prepare_web_auth_switch(project_id)` to switch accounts) before proceeding."
        )
    elif st in ("login_required", "switching_account"):
        msg = (
            f"Pre-demo login & quick check required (`{st}`): wait for the user to log in inside the built-in Browser "
            f"pane at {target_url}, then run a quick browser check (verify login succeeded + capture detected_account "
            "and screenshot) and call `record_web_auth(project_id, status='authenticated', ...)` before proceeding."
        )
    else:
        msg = (
            f"Pre-demo browser launch required (`{st}`): launch the built-in browser at {target_url} first. "
            "If logged out, call `record_web_auth(status='login_required', ...)`, have the user log in, then do a "
            "quick check and call `record_web_auth(status='authenticated', ...)`. If already logged in, call "
            "`record_web_auth(status='confirm_account', detected_account=..., ...)` and ask the user to confirm via "
            "`confirm_web_auth` before proceeding."
        )
    return {
        "auth_gate_required": True,
        "web_auth_status": st,
        "detected_account": wa.get("detected_account", ""),
        "target_account": wa.get("target_account", ""),
        "error": msg,
        "next": msg,
    }


@mcp.tool()
def record_web_auth(
    project_id: str,
    status: str,  # "authenticated" | "confirm_account" | "login_required" | "switching_account" | "not_needed" | "unchecked"
    checked_url: str = "",
    account_hint: str = "",
    detected_account: str = "",
    detected_org_or_project: str = "",
    target_account: str = "",
    auth_wall_kind: str = "",
    login_url: str = "",
    screenshot_path: str = "",
    screenshot_b64: str = "",
    clear_step_frames: bool = False,
    confirm_override: bool = False,
    notes: str = "",
) -> dict:
    """Record the outcome of launching/checking the built-in browser prior to a web UI or hybrid demo.
    - When the browser launches and an account is ALREADY logged in, this automatically holds `status='confirm_account'`
      until the user confirms via `confirm_web_auth` (unless `confirm_override=True`).
    - When the prior state was `'login_required'` or `'switching_account'` (the user just logged in) and you run the
      quick post-login check with `status='authenticated'`, it marks the session verified (`status='authenticated'`)
      so you can move right on to the demo!"""
    payload: dict = {
        "status": status,
        "checked_url": checked_url,
        "account_hint": account_hint,
        "detected_account": detected_account,
        "detected_org_or_project": detected_org_or_project,
        "target_account": target_account.strip() or None,
        "auth_wall_kind": auth_wall_kind,
        "login_url": login_url,
        "screenshot_path": screenshot_path,
        "screenshot_b64": screenshot_b64,
        "clear_step_frames": clear_step_frames,
        "confirm_override": confirm_override,
        "require_account_confirmation": True,
        "notes": notes,
    }
    p = client.call(
        "POST",
        f"/api/projects/{project_id}/web-auth",
        json=payload,
    )
    out = _summary(p)
    wa = out.get("web_auth") or {}
    eff_status = wa.get("status", "unchecked")
    who = wa.get("detected_account") or wa.get("account_hint") or "the active session"
    if eff_status == "confirm_account":
        out["action_required"] = "confirm_or_switch_account"
        out["next"] = (
            f"Browser is currently logged in as `{who}`. Ask the user if `{who}` is the right account for this demo: "
            "if YES, call `confirm_web_auth(project_id)` and move on to the demo; if NO, call "
            "`prepare_web_auth_switch(project_id)` so they can log into the right account."
        )
    elif eff_status in ("login_required", "switching_account"):
        out["action_required"] = "wait_for_user_login"
        out["next"] = (
            "Leave the built-in Browser pane open on the login screen, ask the user in plain text to log in and reply "
            "when ready, and STOP/WAIT. Once they reply, run a quick check on `base_url` (verify login succeeded + "
            "capture `detected_account` and screenshot) and call `record_web_auth(project_id, status='authenticated', ...)`."
        )
    elif eff_status in ("authenticated", "not_needed"):
        out["action_required"] = "none"
        out["next"] = (
            "Quick browser check verified! Move right on to the demo: inspect live UI / save grounded research "
            "(`save_research`), write the script (`write_script`), capture step frames (`record_step_frames`), and `render`."
        )
    return out


@mcp.tool()
def confirm_web_auth(project_id: str, target_account: str = "") -> dict:
    """Confirm that the currently logged-in browser account is the right one (`status='authenticated'`), allowing the
    web UI demo to proceed immediately."""
    p = client.call(
        "POST",
        f"/api/projects/{project_id}/web-auth/confirm",
        json={"target_account": target_account},
    )
    out = _summary(p)
    out["next"] = (
        "Account confirmed! Perform a quick check of the target page if needed, then move on to the demo "
        "(`save_research` -> `script_guide` -> `write_script` -> `record_step_frames` -> `render`)."
    )
    return out


@mcp.tool()
def prepare_web_auth_switch(
    project_id: str,
    target_account: str = "",
    clear_step_frames: bool = True,
    notes: str = "",
) -> dict:
    """Prepare a tiered logout / account-switch plan (`idp_account_chooser` for Google/Entra/IdP SSO, or
    `origin_storage_wipe` for localhost/first-party apps), optionally clearing stale step frames
    (`clear_step_frames=True`), and set `web_auth.status='switching_account'`.
    Returns the updated project summary plus `switch_plan`."""
    res = client.call(
        "POST",
        f"/api/projects/{project_id}/web-auth/switch",
        json={
            "target_account": target_account,
            "clear_step_frames": clear_step_frames,
            "notes": notes,
        },
    )
    return _summary(res["project"]) | {"switch_plan": res["switch_plan"]}


@mcp.tool(annotations=READ)
def script_guide() -> str:
    """Authoring guide: segment types (`card`, `slide`, `step`), research grounding rules, in-AGY browser step
    actions & frame choreography, house style, and writing natural narration for Gemini TTS."""
    from .script import GUIDE
    return GUIDE


@mcp.tool()
def write_script(project_id: str, segments: list[dict]) -> dict:
    """Validate and save the complete narration script (in playing order; read `script_guide` first).
    For web UI or hybrid demos, browser login & account confirmation MUST be completed prior to calling `write_script`.
    If validation `errors` occur, nothing is saved — fix them and retry. Saving resets `script_approved`."""
    p_cur = client.call("GET", f"/api/projects/{project_id}")
    has_steps = any(isinstance(s, dict) and s.get("type") == "step" for s in (segments or []))
    gate = _web_auth_gate_error(p_cur, has_step_segments=has_steps)
    if gate is not None:
        return {"saved": False, **gate}

    try:
        r = client.call("PUT", f"/api/projects/{project_id}/segments", json=segments)
    except client.ApiError as e:
        if isinstance(e.detail, dict) and "errors" in e.detail:
            return {"saved": False, **e.detail}
        raise
    return {
        "saved": True,
        "warnings": r["warnings"],
        "estimated_minutes": round(r["seconds"] / 60, 1),
        "segments": len(r["project"]["segments"]),
        "segment_ids": [s["id"] for s in r["project"]["segments"]],
        "studio_route": f"/projects/{project_id}?tab=script",
        "app_uri": STUDIO_APP_URI,
        "sidecar_pill": SIDECAR_PILL,
        "next": (
            f"Call `open_studio(project_id={project_id!r})` (and in Antigravity share {SIDECAR_PILL} in chat) with a "
            "concise outline of the script so the user can review, preview the voice, and approve. If the script has "
            "`step` segments, capture their built-in browser frames via `record_step_frames` before rendering."
        ),
    }


@mcp.tool(annotations=READ)
def get_project(project_id: str) -> dict:
    """Return full project state: scenario, brief, grounded research, AGY browser auth status, decks with slide
    text & speaker notes, script segments (including captured frame counts), and renders."""
    return _summary(client.call("GET", f"/api/projects/{project_id}"), decks=True)


@mcp.tool()
def update_project(
    project_id: str,
    name: str | None = None,
    scenario: str | None = None,
    web_capture_mode: str | None = None,
    base_url: str | None = None,
    goal: str | None = None,
    brief: str | None = None,
    audience: str | None = None,
    instructions: str | None = None,
    research_summary: str | None = None,
    resolution: str | None = None,
    brand_id: str | None = None,
    voice_style: str | None = None,
    speed: float | None = None,
    archived: bool | None = None,
    decks: list[str] | None = None,
) -> dict:
    """Update project metadata, `web_capture_mode` (`'live_video'` | `'screenshots'` | `''`), `archived` state, resolution (`'1080p'`, `'4k'`, or `''`), pacing (`speed` 0.7..1.4), `voice_style`, or attach more decks."""
    body = {
        k: v
        for k, v in dict(
            name=name,
            scenario=scenario,
            web_capture_mode=web_capture_mode,
            base_url=base_url,
            goal=goal,
            brief=brief,
            audience=audience,
            instructions=instructions,
            research_summary=research_summary,
            resolution=resolution,
            brand_id=brand_id,
            voice_style=voice_style,
            speed=speed,
            archived=archived,
        ).items()
        if v is not None
    }
    p = client.call("PATCH", f"/api/projects/{project_id}", json=body)
    for ref in decks or []:
        p = client.call("POST", f"/api/projects/{project_id}/decks", json={"ref": ref})
    return _summary(p, decks=bool(decks))


@mcp.tool()
def reload_project_decks(project_id: str) -> dict:
    """Re-ingest all attached slide decks (`.pptx`, `.pdf`, Google Slides) to pick up updated slides & speaker notes while preserving script segments."""
    return _summary(client.call("POST", f"/api/projects/{project_id}/decks/reload", json={}), decks=True)


@mcp.tool()
def update_segment(project_id: str, segment_id: str, changes_json: str) -> dict:
    """Patch one segment with a JSON object of fields (see `script_guide`). Validates Web Auth gate & segment fields. Resets `script_approved`."""
    from .models import Project
    from .script import validate

    p_cur = client.call("GET", f"/api/projects/{project_id}")
    changes = json.loads(changes_json)
    if not isinstance(changes, dict):
        raise ValueError("changes_json must decode to a JSON object.")

    idx = next((i for i, s in enumerate(p_cur.get("segments", [])) if s.get("id") == segment_id), -1)
    if idx < 0:
        raise ValueError(f"Segment {segment_id!r} not found in project {project_id!r}.")
    merged = {**p_cur["segments"][idx], **{k: v for k, v in changes.items() if k != "id"}}
    if merged.get("type") == "step":
        gate = _web_auth_gate_error(p_cur, has_step_segments=True)
        if gate is not None:
            return {"saved": False, **gate}

    proj_obj = Project.model_validate(p_cur)
    _, errors, warnings = validate([merged], proj_obj)
    if errors:
        return {"saved": False, "errors": errors, "warnings": warnings}

    return _summary(
        client.call(
            "PATCH",
            f"/api/projects/{project_id}/segments/{segment_id}",
            json=changes,
        )
    ) | ({"warnings": warnings} if warnings else {})


@mcp.tool()
def approve_script(project_id: str, approved: bool = True) -> dict:
    """Mark the script approved for rendering. Call ONLY after explicit user approval in chat or Voice Demo Studio."""
    return _summary(client.call("POST", f"/api/projects/{project_id}/approve", json={"approved": approved}))


@mcp.tool()
def record_step_frames(
    project_id: str,
    segment_id: str,
    frames: list[dict],
    append: bool = False,
) -> dict:
    """Attach 1+ screenshots and/or live video clips captured from the host's built-in browser to a `step` segment.
    Each dict in `frames` must include at least one of `path`, `image_b64` / `data_url`, `clip_path`, or `clip_frames`:
      - `clip_frames`: RECOMMENDED for `live_video` mode! Ordered list of real browser screenshot PNG paths captured
        live via `page.screenshot()` during real typing (`page.keyboard.type`), dropdown selection, or UI clicks (with
        optional `clip_fps`, default `8.0`). Automatically assembled into a smooth 16:9 `.mp4` clip showing genuine
        live UI data entry (zero simulated overlays!) with `highlight` composited cleanly on every frame.
      - `clip_path` / `video_path`: optional pre-recorded local `.mp4`/`.webm` screen recording clip for `live_video` mode
      - `path`: absolute path to a local screenshot PNG/JPEG file
      - `image_b64` / `data_url`: raw base64 string or `data:image/...;base64,...` data URL when screenshots are in memory
      - `phase`: `"before"` | `"during"` | `"ff"` | `"result"` (`before`/`during` play cleanly during `narration`;
        `ff` plays as a silent fast-forward bridge right after `narration`; `result` plays during `after_narration`)
      - `caption`: short description shown in Studio
      - `weight`: optional relative timing share within a phase (e.g. `0.25` vs `0.75` to match spoken sentence length)
      - `highlight`: REQUIRED on every narrated option, input, or output (`{"x": 0.1, "y": 0.2, "w": 0.5, "h": 0.2, "label": "Enabled status"}` — 0..1 normalized or 1920x1080 px)
      - `live_entry`: optional subtle cursor/click fallback when a real live browser frame sequence cannot be captured
      - `zoom_to`: optional `{"x": ..., "y": ..., "w": ..., "h": ...}` for smooth camera zoom-in
      - `ff_what` / `ff_elapsed`: optional silent fast-forward banner text & simulated wait seconds (e.g. `25`)."""
    p_cur = client.call("GET", f"/api/projects/{project_id}")
    gate = _web_auth_gate_error(p_cur, has_step_segments=True)
    if gate is not None:
        return {"recorded": False, **gate}

    p = client.call(
        "POST",
        f"/api/projects/{project_id}/segments/{segment_id}/frames",
        json={"frames": frames, "append": append},
    )
    return _summary(p)


@mcp.tool(annotations=READ)
def check_demo_readiness(project_id: str) -> dict:
    """Check whether the project is ready to render: voice profile configured, script approved, grounded
    research recorded, built-in browser login & active account confirmed (for website/hybrid demos), and every `step` segment has frames."""
    return client.call("GET", f"/api/projects/{project_id}/readiness")


@mcp.tool()
def preview_voice(text: str, project_id: str = "", speed: float | None = None) -> dict:
    """Synthesize a short test clip in the project's voice (or active profile) and return WAV path, seconds, and WPM."""
    import httpx

    client.ensure_server()
    r = httpx.post(
        f"{client.BASE}/api/voice/preview",
        headers=client._ipc_headers(),
        timeout=180,
        json={"text": text, "project_id": project_id or None, "speed": speed},
    )
    if r.status_code >= 400:
        raise client.ApiError("POST", "/api/voice/preview", r.status_code, r.json().get("detail"))
    out = config.HOME / "previews" / "last_preview.wav"
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_bytes(r.content)
    return {
        "wav": str(out),
        "seconds": float(r.headers["X-Seconds"]),
        "words_per_minute": int(r.headers["X-Words-Per-Minute"]),
    }


@mcp.tool(annotations=READ)
def list_languages() -> list:
    """List supported languages for multi-language dubbing & localized `.vtt`/`.srt` closed captions."""
    return client.call("GET", "/api/languages")


@mcp.tool()
def localize_project(
    project_id: str,
    language: str,
    translations: list[dict] | None = None,
    thank_you_title: str = "",
    thank_you_sub: str = "",
) -> dict:
    """Create or update a localized dubbing script for `language` (e.g. `'es'`, `'fr'`, `'de'`, `'ja'`, `'pt'`).
    - When `translations` is omitted, automatically translates the project's script using the saved Gemini credential.
    - When `translations` is provided, saves those exact per-segment translations (`[{segment_id, title, narration, after_narration, ...}]`).
    Then call `render(project_id, language=...)` to dub the video in the user's same custom voice with localized `.vtt`/`.srt` captions."""
    if translations is not None:
        p = client.call(
            "PUT",
            f"/api/projects/{project_id}/localizations/{language}",
            json={
                "segments": translations,
                "thank_you_title": thank_you_title,
                "thank_you_sub": thank_you_sub,
            },
        )
    else:
        p = client.call(
            "POST",
            f"/api/projects/{project_id}/localizations/translate",
            json={"language": language},
            timeout=180,
        )
    return _summary(p)


@mcp.tool()
def run_terminal_step(
    project_id: str,
    segment_id: str,
    command: str = "",
    cwd: str = "",
    timeout: float = 30.0,
) -> dict:
    """Execute a CLI command for a `terminal` segment and store its real stdout/stderr and exit code for rendering."""
    p = client.call(
        "POST",
        f"/api/projects/{project_id}/segments/{segment_id}/terminal/run",
        json={"command": command, "cwd": cwd, "timeout": timeout},
        timeout=max(35, int(timeout) + 10),
    )
    return _summary(p)


@mcp.tool()
def render(
    project_id: str,
    wait: bool = False,
    force: bool = False,
    resolution: str = "",
    language: str = "",
    auto_translate: bool = False,
) -> dict:
    """Render the approved project to MP4 (`1080p` default, or `4k` / `3840x2160` native vector slides, cards & terminals).
    Pass `language` (e.g. `'es'`, `'fr'`, `'ja'`, `'de'`) to dub with the user's same custom voice and localized captions
    (set `auto_translate=True` to translate on the fly if no localization is saved yet).
    Pass `wait=True` for short/medium demos or poll with `get_job`."""
    payload: dict = {"force": force, "auto_translate": auto_translate}
    if resolution.strip():
        payload["resolution"] = resolution.strip().lower()
    if language.strip():
        payload["language"] = language.strip()
    j = client.call("POST", f"/api/projects/{project_id}/render", json=payload)
    return _job(client.wait_job(j, timeout=3600) if wait else j)


@mcp.tool(annotations=READ)
def get_job(job_id: str) -> dict:
    """Get status, progress message, result, and recent log lines of a background render job."""
    return _job(client.call("GET", f"/api/jobs/{job_id}"))


@mcp.tool()
def inspect_render_qa(project_id: str, render_index: int = 0) -> dict:
    """Run mandatory post-render QA on a rendered MP4 (`render_index=0` is the latest render):
    verifies MP4 video/audio streams via ffprobe, maps exact spoken narration words onto every visual span,
    checks for fast-forward speech overlaps, duplicate result/FF screens, unweighted multi-frame sync drift,
    and narrow source-permission phrasing, and extracts numbered MP4 QA Contact Sheet PNGs (`contact_sheets`)
    for visual `read_file` verification BEFORE returning the video to the user."""
    return client.call("POST", f"/api/projects/{project_id}/renders/{render_index}/qa/inspect", json={})


@mcp.tool()
def record_render_qa(
    project_id: str,
    status: str,
    summary: str = "",
    issues: list[str] | None = None,
    render_index: int = 0,
) -> dict:
    """Record post-render QA sign-off (`status='passed' | 'failed'`) after visually reviewing all QA contact sheets
    and verifying visual-audio sync, fast-forward placement, and source-agnostic accuracy."""
    p = client.call(
        "POST",
        f"/api/projects/{project_id}/renders/{render_index}/qa/record",
        json={"status": status, "summary": summary, "issues": issues},
    )
    return _summary(p)


@mcp.tool()
def sync_gdrive_state(
    connected: bool,
    account_email: str = "",
    folders: list[dict] | None = None,
    root_id: str = "",
    merge_folders: bool = False,
    parent_override: str = "",
) -> dict:
    """Sync Google Drive (`gdrive`) plugin connection status and folder hierarchy into Voice Demo Studio so
    the Studio sidecar unlocks 'Push to Google Drive' and populates its graphical folder picker modal.

    Typical workflow in Antigravity once `gdrive` is signed in:
      1. Check `list_plugin_accounts` for the signed-in Google account email.
      2. Run `gdrive readonly search --type folder --max 400 --json` via `run_command`.
      3. Pass the parsed JSON list of `{id, name, parents}` dicts to `sync_gdrive_state(connected=True, account_email=..., folders=...)`."""
    return client.call(
        "POST",
        "/api/gdrive/state",
        json={
            "connected": connected,
            "account_email": account_email,
            "folders": folders,
            "root_id": root_id,
            "merge_folders": merge_folders,
            "parent_override": parent_override,
        },
    )


@mcp.tool()
def record_render_drive_upload(
    project_id: str,
    drive_url: str,
    drive_file_id: str = "",
    drive_folder: str = "",
    render_index: int = 0,
) -> dict:
    """Record the Google Drive shareable URL and file ID on a rendered MP4 after uploading it via Antigravity's
    official Google Drive (`gdrive`) plugin, so Voice Demo Studio displays an 'Open in Google Drive' button.
    `render_index`: 0-based index into `project.renders` (`0` and negative values target the most recent render)."""
    p = client.call("GET", f"/api/projects/{project_id}")
    renders = p.get("renders", [])
    if not renders:
        raise ValueError(f"Project {project_id} has no rendered videos yet.")
    idx = 0 if render_index < 0 else render_index
    if idx >= len(renders):
        raise ValueError(f"render_index {render_index} out of range (total renders: {len(renders)}).")
    updated = client.call(
        "PATCH",
        f"/api/projects/{project_id}/renders/{idx}",
        json={
            "drive_url": drive_url,
            "drive_file_id": drive_file_id,
            "drive_folder": drive_folder,
        },
    )
    return _summary(updated)


@mcp.tool()
def list_brand_themes() -> dict:
    """List all saved Custom Brand Themes (imported from PowerPoint `.pptx`/`.potx`/`.thmx`, Google Slides, or created manually) and the active `default_brand_id`."""
    return client.call("GET", "/api/brands")


@mcp.tool()
def import_brand_from_pptx(
    path: str,
    name: str = "",
    speaker_name: str = "",
    speaker_title: str = "",
    set_as_default: bool = False,
) -> dict:
    """Natively import a Custom Brand Theme (palette, fonts, corner logo watermark, and placeholder-free cover/content/closing backdrops)
    from a local Microsoft PowerPoint `.pptx`, `.potx`, or `.thmx` template file (100% offline, zero Google/Office dependency)."""
    return client.call(
        "POST",
        "/api/brands/import/pptx",
        json={
            "path": path,
            "name": name,
            "speaker_name": speaker_name,
            "speaker_title": speaker_title,
            "set_as_default": set_as_default,
        },
    )


@mcp.tool()
def import_brand_from_gslides(
    url_or_id: str,
    name: str = "",
    speaker_name: str = "",
    speaker_title: str = "",
    set_as_default: bool = False,
) -> dict:
    """Natively import a Custom Brand Theme (palette, fonts, corner logo watermark, and placeholder-free cover/content/closing backdrops)
    from a Google Slides presentation URL or ID via the `gslides` plugin (zero Microsoft Office dependency)."""
    return client.call(
        "POST",
        "/api/brands/import/gslides",
        json={
            "url_or_id": url_or_id,
            "name": name,
            "speaker_name": speaker_name,
            "speaker_title": speaker_title,
            "set_as_default": set_as_default,
        },
    )


@mcp.tool()
def update_brand_theme(
    brand_id: str,
    changes_json: str,
) -> dict:
    """Update any settings on a saved Brand Theme (colors, `card_layout`, `watermark_enabled`, `watermark_position`,
    `watermark_opacity`, `watermark_scale`, `lower_third_enabled`, `speaker_name`, `speaker_title`, `lower_third_mode`)."""
    changes = json.loads(changes_json)
    if not isinstance(changes, dict):
        raise ValueError("changes_json must decode to a JSON object.")
    return client.call("PATCH", f"/api/brands/{brand_id}", json=changes)


@mcp.tool()
def use_brand_theme(brand_id: str, project_id: str = "") -> dict:
    """Assign a saved Brand Theme (`brand_id='brd_...'`, `''` for default, or `'none'` to disable) globally (when `project_id` is empty) or for a specific project."""
    if project_id.strip():
        p = client.call("PATCH", f"/api/projects/{project_id.strip()}", json={"brand_id": brand_id})
        return _summary(p)
    return client.call("PUT", "/api/settings", json={"default_brand_id": brand_id})


@mcp.tool()
def list_pronunciations() -> dict:
    """List workspace & per-brand Pronunciation Glossary entries (applied at TTS synthesis time while preserving technical spelling on screen & captions) plus built-in tech presets."""
    return client.call("GET", "/api/pronunciations")


@mcp.tool()
def save_pronunciations(entries: list[dict]) -> dict:
    """Replace the workspace Pronunciation Glossary with a list of `{term, spoken, case_sensitive?, brand_id?}` objects (e.g. `{"term": "kubectl", "spoken": "kube control"}`)."""
    return client.call("PUT", "/api/pronunciations", json={"entries": entries})


@mcp.tool()
def test_pronunciation(text: str, brand_id: str = "", project_id: str = "") -> dict:
    """Preview how the active Pronunciation Glossary rewrites a sentence before Gemini TTS synthesis, returning `{original, spoken, matches}`."""
    return client.call(
        "POST",
        "/api/pronunciations/test",
        json={"text": text, "brand_id": brand_id, "project_id": project_id},
    )


@mcp.tool()
def get_render_distribution_pack(project_id: str, render_index: int = 0) -> dict:
    """Return the Distribution Pack for a rendered MP4 (`render_index=0` = latest): embedded MP4 chapter markers, copy-ready `chapters.txt` description text, 16:9 branded `thumbnail.png` path, and `.vtt`/`.srt` caption paths."""
    p = client.call("GET", f"/api/projects/{project_id}")
    renders = p.get("renders", [])
    if not renders:
        raise ValueError(f"Project {project_id} has no rendered videos yet.")
    idx = 0 if render_index < 0 else render_index
    if idx >= len(renders):
        raise ValueError(f"render_index {render_index} out of range (total renders: {len(renders)}).")
    r = renders[idx]
    ch = client.call("GET", f"/api/projects/{project_id}/renders/{idx}/chapters")
    return {
        "project_id": project_id,
        "render_index": idx,
        "mp4_file": r.get("file", ""),
        "thumbnail_file": r.get("thumbnail_file", ""),
        "chapters_file": r.get("chapters_file", ""),
        "subtitles_vtt": r.get("subtitles_vtt", ""),
        "subtitles_srt": r.get("subtitles_srt", ""),
        "chapters": ch.get("chapters", []),
        "description_text": ch.get("text", ""),
    }


def main() -> None:
    mcp.run()
