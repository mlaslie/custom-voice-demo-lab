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

from . import client, config

READ = ToolAnnotations(readOnlyHint=True)
SIDECAR_PILL = "[Voice Demo Studio](sidecar://custom-voice-demo-lab/studio/)"
PLUGIN_PILL = "[Voice Demo Lab](customization://custom-voice-demo-lab)"
STUDIO_APP_URI = "ui://voice-demo-lab/studio.html"

mcp = MCPServer(
    "voice-demo-lab",
    version="0.9.3",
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
        "2) `start_demo(..., target_account=...)` — attach slide decks and/or `base_url` (plus optional "
        "`target_account` email/project/workspace hint). "
        "3) For website/hybrid demos (`base_url`), run the 4-part Website Auth Probe, Account Gate & Switch "
        "Flow BEFORE capturing step frames using the host's built-in browser (Antigravity `browser` subagent or "
        "Claude Desktop built-in browser): "
        "(a) Run the 3-layer preflight probe + active-identity extraction at `base_url` (check host-level auth "
        "blocks, login/SSO URL redirects, and DOM/accessibility login forms; if signed in, extract visible "
        "`detected_account`, `detected_org_or_project`, and a clean 16:9 preflight `screenshot_path` or "
        "`screenshot_b64` — never inspect or extract passwords/tokens); "
        "(b) Gate via `record_web_auth`: if logged out (`login_required`), leave the Browser pane on the login "
        "page, ask the user in plain text to sign in in the Browser pane, and stop/wait; if signed in and "
        "unconfirmed (or `target_account` mismatches), record `confirm_account` and ask the user to confirm "
        "(`confirm_web_auth`), switch (`prepare_web_auth_switch`), or treat as public (`not_needed`); "
        "(c) For account switches, `prepare_web_auth_switch` returns a `switch_plan` (`idp_account_chooser` for "
        "Google/Entra/IdP SSO vs `origin_storage_wipe` for localhost/first-party apps) and clears stale step "
        "frames when requested before pausing for user sign-in. "
        "4) Research reality first (delegate to `demo-researcher` or use `search_web` / docs / slides / browser) "
        "and persist verified sources via `save_research(...)`. "
        "5) Read `script_guide()`, call `write_script(...)`, open/link Voice Demo Studio (`open_studio`), and wait "
        "for user approval (`approve_script` only when explicitly approved). "
        "6) For `step` segments (once auth is `authenticated` or `not_needed`), execute the walkthrough in the "
        "built-in browser and save `before` / `during` / `result` screenshots via `record_step_frames(...)` "
        "(passing either `path` or `image_b64` / `data_url`). "
        "7) Verify with `check_demo_readiness(...)` and run `render(...)`."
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
    out = {
        "id": p["id"],
        "name": p["name"],
        "scenario": p.get("scenario", "slides"),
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
    return {k: j[k] for k in ("id", "kind", "state", "message", "result", "error")} | {"log": j["log"][-12:]}


def _studio_route(project_id: str = "", page: str = "") -> str:
    clean_page = page.strip().strip("/")
    if clean_page in ("setup", "auth", "voice-lab", "settings"):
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
) -> dict:
    """Update non-secret settings (`tts_model`, `output_dir`, `default_resolution` '1080p'|'4k', `audience`)."""
    body = {
        k: v
        for k, v in dict(
            tts_model=tts_model,
            output_dir=output_dir,
            default_resolution=default_resolution,
            audience=audience,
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
    v = _find_profile(client.call("GET", "/api/settings"), profile)
    if project_id:
        return _summary(client.call("PATCH", f"/api/projects/{project_id}", json={"profile_id": v["id"]})) | {
            "voice_profile": _profile(v)
        }
    st = client.call("POST", f"/api/profiles/{v['id']}/activate")
    return {"active": _profile(st["active"])}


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
    4) Hybrid slides + live website (`scenario='hybrid'`, pass both `decks` and `base_url`)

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
    if inferred_scenario not in ("slides", "website", "hybrid"):
        if base_url.strip() and decks:
            inferred_scenario = "hybrid"
        elif base_url.strip():
            inferred_scenario = "website"
        else:
            inferred_scenario = "slides"

    body: dict = dict(
        name=title,
        scenario=inferred_scenario,
        goal=goal,
        brief=brief,
        audience=audience,
        instructions=instructions,
        base_url=base_url,
    )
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
    if base_url.strip():
        out["next"] = (
            "1) Run the Identity & Session Probe at `base_url` in Antigravity's `browser` subagent, call "
            "`record_web_auth`, and complete the Confirm/Switch gate (`confirm_web_auth` or "
            "`prepare_web_auth_switch` if switching/logged out) BEFORE capturing step frames. "
            "2) Research technical docs/blogs/slides (`demo-researcher`) and call `save_research`. "
            f"3) Read `script_guide`, call `write_script`, and share {SIDECAR_PILL} with the user."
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
    """Record the outcome of the 3-layer browser login & active-identity preflight probe for a website/hybrid demo.
    - `status`: `"authenticated"` (confirmed signed in), `"confirm_account"` (signed-in session detected; waiting
      for user confirm/switch gate), `"login_required"` (paused waiting for user to sign in inside the built-in
      Browser pane), `"switching_account"` (switching accounts via `prepare_web_auth_switch`), `"not_needed"` (public
      site requiring no login), or `"unchecked"`.
    - `detected_account`: visible email/handle extracted from the UI (never pass passwords, cookies, or tokens).
    - `detected_org_or_project`: visible GCP project, workspace, or org label extracted from the UI.
    - `target_account`: optional expected account/project; pass `""` on routine calls to preserve any previously
      set `target_account`. If `target_account` mismatches when `status="authenticated"`, the backend auto-downgrades
      to `"confirm_account"` unless `confirm_override=True`.
    - `auth_wall_kind`: `"" | "idp_blocked" | "login_url" | "dom_login_form" | "http_auth"`.
    - `login_url`: redirected login or IdP URL when a login gate is encountered.
    - `screenshot_path`: local 16:9 preflight screenshot file path for Studio preview.
    - `screenshot_b64`: optional raw base64 or `data:image/...;base64,...` preflight screenshot (when the host's
      built-in browser returns in-memory screenshot bytes instead of a file path).
    - `clear_step_frames`: set `True` to wipe stale step frames from an earlier account.
    - `confirm_override`: set `True` only after the user confirms overriding a `target_account` mismatch."""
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
        "notes": notes,
    }
    p = client.call(
        "POST",
        f"/api/projects/{project_id}/web-auth",
        json=payload,
    )
    return _summary(p)


@mcp.tool()
def confirm_web_auth(project_id: str, target_account: str = "") -> dict:
    """Confirm the detected active browser account/session for a website or hybrid demo (`status='authenticated'`).
    Pass `target_account` only to set or update the expected account; leave empty to keep the existing one."""
    p = client.call(
        "POST",
        f"/api/projects/{project_id}/web-auth/confirm",
        json={"target_account": target_account},
    )
    return _summary(p)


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
    If validation `errors` occur, nothing is saved — fix them and retry. Saving resets `script_approved`."""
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
    base_url: str | None = None,
    goal: str | None = None,
    brief: str | None = None,
    audience: str | None = None,
    instructions: str | None = None,
    research_summary: str | None = None,
    resolution: str | None = None,
    voice_style: str | None = None,
    speed: float | None = None,
    archived: bool | None = None,
    decks: list[str] | None = None,
) -> dict:
    """Update project metadata, `archived` state, resolution (`'1080p'`, `'4k'`, or `''`), pacing (`speed` 0.7..1.4), `voice_style`, or attach more decks."""
    body = {
        k: v
        for k, v in dict(
            name=name,
            scenario=scenario,
            base_url=base_url,
            goal=goal,
            brief=brief,
            audience=audience,
            instructions=instructions,
            research_summary=research_summary,
            resolution=resolution,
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
def update_segment(project_id: str, segment_id: str, changes_json: str) -> dict:
    """Patch one segment with a JSON object of fields (see `script_guide`). Resets `script_approved`."""
    return _summary(
        client.call(
            "PATCH",
            f"/api/projects/{project_id}/segments/{segment_id}",
            json=json.loads(changes_json),
        )
    )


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
    """Attach 1+ screenshots captured from the host's built-in browser (Antigravity `browser` subagent or Claude
    Desktop built-in side-panel browser) to a `step` segment.
    Each dict in `frames` must include either `path` OR `image_b64` / `data_url`:
      - `path`: absolute path to a local screenshot PNG/JPEG file
      - `image_b64` / `data_url`: raw base64 string or `data:image/...;base64,...` data URL when screenshots are in memory
      - `phase`: `"before"` | `"during"` | `"result"` (`before`/`during` play during `narration`; `result` plays during `after_narration`)
      - `caption`: short description shown in Studio
      - `highlight`: optional `{"x": 0.1, "y": 0.2, "w": 0.5, "h": 0.2, "label": "Enabled status"}` (0..1 normalized or 1920x1080 px)
      - `zoom_to`: optional `{"x": ..., "y": ..., "w": ..., "h": ...}` for smooth camera zoom-in
      - `ff_what` / `ff_elapsed`: optional fast-forward banner text & simulated wait seconds (e.g. `45`)."""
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


@mcp.tool()
def render(project_id: str, wait: bool = False, force: bool = False, resolution: str = "") -> dict:
    """Render the approved project to MP4 (`1080p` default, or `4k` / `3840x2160` native vector slides & cards).
    Pass `wait=True` for short/medium demos or poll with `get_job`."""
    payload: dict = {"force": force}
    if resolution.strip():
        payload["resolution"] = resolution.strip().lower()
    j = client.call("POST", f"/api/projects/{project_id}/render", json=payload)
    return _job(client.wait_job(j, timeout=3600) if wait else j)


@mcp.tool(annotations=READ)
def get_job(job_id: str) -> dict:
    """Get status, progress message, result, and recent log lines of a background render job."""
    return _job(client.call("GET", f"/api/jobs/{job_id}"))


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
    render_index: int = -1,
) -> dict:
    """Record the Google Drive shareable URL and file ID on a rendered MP4 after uploading it via Antigravity's
    official Google Drive (`gdrive`) plugin, so Voice Demo Studio displays an 'Open in Google Drive' button.
    `render_index`: 0-based index into `project.renders` (defaults to `-1` for the most recent render)."""
    p = client.call("GET", f"/api/projects/{project_id}")
    renders = p.get("renders", [])
    if not renders:
        raise ValueError(f"Project {project_id} has no rendered videos yet.")
    idx = len(renders) - 1 if render_index < 0 else render_index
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


def main() -> None:
    mcp.run()
