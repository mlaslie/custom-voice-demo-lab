from __future__ import annotations

import json
import pathlib
import urllib.parse

import pytest
from fastapi.testclient import TestClient
from PIL import Image

from demolab import agy_browser, config, store
from demolab.api import app
from demolab.models import Project


@pytest.fixture
def isolated_client(tmp_path: pathlib.Path, monkeypatch: pytest.MonkeyPatch) -> TestClient:
    monkeypatch.setenv("DEMOLAB_FAKE_GEMINI", "1")
    monkeypatch.delenv("GEMINI_API_KEY", raising=False)
    monkeypatch.setattr(config, "HOME", tmp_path)
    monkeypatch.setattr(config, "SETTINGS", tmp_path / "settings.json")
    monkeypatch.setattr(store, "ROOT", tmp_path / "projects")
    return TestClient(app, base_url="http://127.0.0.1")


def _configure_voice(c: TestClient) -> None:
    kid = c.post("/api/keys", json={"name": "Test", "key": "AIzaFAKEFAKEFAKEFAKE9999"}).json()["key"]["id"]
    c.post(
        "/api/profiles",
        json={"name": "Voice", "key_id": kid, "voice": "voice_test0001", "kind": "custom"},
    ).raise_for_status()


def _make_shot(path: pathlib.Path, size: tuple[int, int] = (1440, 900), color: tuple[int, int, int] = (20, 90, 180)) -> pathlib.Path:
    img = Image.new("RGB", size, color)
    img.save(path, format="PNG")
    return path


def _create_website_project_with_step(
    c: TestClient,
    tmp_path: pathlib.Path,
    *,
    base_url: str = "https://console.cloud.google.com/healthcare",
    target_account: str = "",
) -> tuple[str, str]:
    payload: dict = {
        "name": "Web Auth Test Demo",
        "base_url": base_url,
        "goal": "Verify auth gating and switching.",
    }
    if target_account:
        payload["target_account"] = target_account
    proj = c.post("/api/projects", json=payload).json()
    pid = proj["id"]

    segs = [
        {
            "type": "step",
            "title": "Open Dashboard",
            "narration": "We inspect the live dashboard.",
            "actions": [{"op": "goto", "value": base_url}],
        }
    ]
    put = c.put(f"/api/projects/{pid}/segments", json=segs)
    put.raise_for_status()
    step_id = put.json()["project"]["segments"][0]["id"]

    shot = _make_shot(tmp_path / f"step_{pid}.png")
    c.post(
        f"/api/projects/{pid}/segments/{step_id}/frames",
        json={"frames": [{"path": str(shot), "phase": "before", "caption": "Landing"}]},
    ).raise_for_status()
    c.post(f"/api/projects/{pid}/approve", json={"approved": True}).raise_for_status()
    return pid, step_id


def test_backward_compatibility_with_legacy_project_json(isolated_client: TestClient, tmp_path: pathlib.Path):
    legacy_dir = tmp_path / "projects" / "prj_legacy001"
    legacy_dir.mkdir(parents=True, exist_ok=True)
    legacy_payload = {
        "id": "prj_legacy001",
        "name": "Legacy Website Project",
        "scenario": "website",
        "base_url": "https://console.cloud.google.com",
        "web_auth": {
            "status": "authenticated",
            "checked_url": "https://console.cloud.google.com",
            "account_hint": "legacy-project",
            "notes": "Saved on older schema",
            "updated_at": 1700000000.0,
        },
        "has_login": True,
    }
    (legacy_dir / "project.json").write_text(json.dumps(legacy_payload))

    loaded = store.get("prj_legacy001")
    assert isinstance(loaded, Project)
    assert loaded.web_auth.status == "authenticated"
    assert loaded.web_auth.detected_account == ""
    assert loaded.web_auth.target_account == ""
    assert loaded.web_auth.preview_shot == ""
    assert loaded.has_login is True

    listing = isolated_client.get("/api/projects").json()
    assert len(listing) == 1
    assert listing[0]["web_auth_status"] == "authenticated"
    assert listing[0]["web_auth_account"] == "legacy-project"


def test_preflight_screenshot_ingestion_replacement_and_hint_synthesis(isolated_client: TestClient, tmp_path: pathlib.Path):
    proj = isolated_client.post(
        "/api/projects",
        json={
            "name": "Preflight Shot Demo",
            "base_url": "https://console.cloud.google.com/vertex-ai",
            "target_account": "alice@example.com",
        },
    ).json()
    pid = proj["id"]
    assert proj["web_auth"]["target_account"] == "alice@example.com"
    assert proj["has_login"] is False

    shot1 = _make_shot(tmp_path / "preflight1.png", size=(1440, 900), color=(30, 60, 120))
    res1 = isolated_client.post(
        f"/api/projects/{pid}/web-auth",
        json={
            "status": "confirm_account",
            "detected_account": "alice@example.com",
            "detected_org_or_project": "health-prod",
            "screenshot_path": str(shot1),
            "notes": "Preflight check",
        },
    )
    res1.raise_for_status()
    p1 = res1.json()
    shot_name_1 = p1["web_auth"]["preview_shot"]
    assert shot_name_1.startswith("auth_preview_") and shot_name_1.endswith(".png")
    assert p1["web_auth"]["account_hint"] == "alice@example.com · health-prod"
    # Omitted target_account in POST preserves existing target_account
    assert p1["web_auth"]["target_account"] == "alice@example.com"

    checks_dir = store.sub(pid, "checks")
    assert (checks_dir / shot_name_1).is_file()
    with Image.open(checks_dir / shot_name_1) as im:
        assert im.size == (1920, 1080)

    r_img = isolated_client.get(f"/api/projects/{pid}/checks/{shot_name_1}")
    assert r_img.status_code == 200
    assert r_img.headers["content-type"] == "image/png"

    # Second call with empty screenshot_path preserves preview_shot
    res2 = isolated_client.post(
        f"/api/projects/{pid}/web-auth",
        json={
            "status": "confirm_account",
            "detected_account": "alice@example.com",
            "notes": "No new shot",
        },
    )
    res2.raise_for_status()
    assert res2.json()["web_auth"]["preview_shot"] == shot_name_1
    assert res2.json()["web_auth"]["account_hint"] == "alice@example.com"

    # Third call with new screenshot replaces & unlinks old preview_shot
    shot2 = _make_shot(tmp_path / "preflight2.png", size=(2560, 1440), color=(10, 120, 80))
    res3 = isolated_client.post(
        f"/api/projects/{pid}/web-auth",
        json={
            "status": "authenticated",
            "detected_account": "alice@example.com",
            "detected_org_or_project": "health-prod",
            "screenshot_path": str(shot2),
        },
    )
    res3.raise_for_status()
    shot_name_2 = res3.json()["web_auth"]["preview_shot"]
    assert shot_name_2 != shot_name_1
    assert not (checks_dir / shot_name_1).exists()
    assert (checks_dir / shot_name_2).is_file()
    with Image.open(checks_dir / shot_name_2) as im:
        assert im.size == (3840, 2160)


def test_confirm_account_readiness_gate_and_confirm_endpoint(isolated_client: TestClient, tmp_path: pathlib.Path):
    _configure_voice(isolated_client)
    pid, _ = _create_website_project_with_step(isolated_client, tmp_path)

    isolated_client.post(
        f"/api/projects/{pid}/web-auth",
        json={
            "status": "confirm_account",
            "detected_account": "demo@example.com",
            "detected_org_or_project": "fhir-demo-proj",
        },
    ).raise_for_status()

    r_blocked = isolated_client.get(f"/api/projects/{pid}/readiness").json()
    assert r_blocked["ready"] is False
    assert r_blocked["web_auth_status"] == "confirm_account"
    assert any("confirm_account" in b and "demo@example.com" in b for b in r_blocked["blockers"])

    confirmed = isolated_client.post(
        f"/api/projects/{pid}/web-auth/confirm",
        json={"target_account": "demo@example.com"},
    )
    confirmed.raise_for_status()
    proj = confirmed.json()
    assert proj["web_auth"]["status"] == "authenticated"
    assert proj["web_auth"]["target_account"] == "demo@example.com"
    assert proj["has_login"] is True

    # Confirming again with empty target_account keeps existing target_account
    confirmed2 = isolated_client.post(
        f"/api/projects/{pid}/web-auth/confirm",
        json={"target_account": ""},
    ).json()
    assert confirmed2["web_auth"]["target_account"] == "demo@example.com"

    r_ready = isolated_client.get(f"/api/projects/{pid}/readiness").json()
    assert r_ready["ready"] is True
    assert r_ready["blockers"] == []


def test_target_account_mismatch_auto_downgrade_and_confirm_override(isolated_client: TestClient, tmp_path: pathlib.Path):
    _configure_voice(isolated_client)
    pid, _ = _create_website_project_with_step(
        isolated_client,
        tmp_path,
        target_account="intended@company.com",
    )

    # Attempt to record authenticated with a mismatched detected account -> auto-downgraded to confirm_account
    res_mismatch = isolated_client.post(
        f"/api/projects/{pid}/web-auth",
        json={
            "status": "authenticated",
            "detected_account": "personal@gmail.com",
            "detected_org_or_project": "personal-sandbox",
            "notes": "Checked header",
        },
    )
    res_mismatch.raise_for_status()
    p_m = res_mismatch.json()
    assert p_m["web_auth"]["status"] == "confirm_account"
    assert p_m["has_login"] is False
    assert "personal@gmail.com" in p_m["web_auth"]["notes"]
    assert "intended@company.com" in p_m["web_auth"]["notes"]

    # confirm_override=True forces authenticated despite mismatch
    res_override = isolated_client.post(
        f"/api/projects/{pid}/web-auth",
        json={
            "status": "authenticated",
            "detected_account": "personal@gmail.com",
            "detected_org_or_project": "personal-sandbox",
            "confirm_override": True,
        },
    )
    res_override.raise_for_status()
    p_ov = res_override.json()
    assert p_ov["web_auth"]["status"] == "authenticated"
    assert p_ov["has_login"] is True

    # Case-insensitive substring match against detected_org_or_project stays authenticated
    res_match = isolated_client.post(
        f"/api/projects/{pid}/web-auth",
        json={
            "status": "authenticated",
            "detected_account": "someone@company.com",
            "detected_org_or_project": "prod-fhir",
            "target_account": "PROD-FHIR",
        },
    )
    res_match.raise_for_status()
    assert res_match.json()["web_auth"]["status"] == "authenticated"
    assert res_match.json()["has_login"] is True

    # Target-only UI save (same status, only target_account passed) preserves detected identity & triggers mismatch
    res_ui_target = isolated_client.post(
        f"/api/projects/{pid}/web-auth",
        json={
            "status": "authenticated",
            "target_account": "different@company.com",
        },
    )
    res_ui_target.raise_for_status()
    p_ui = res_ui_target.json()
    assert p_ui["web_auth"]["status"] == "confirm_account"
    assert p_ui["has_login"] is False
    assert p_ui["web_auth"]["detected_account"] == "someone@company.com"
    assert p_ui["web_auth"]["detected_org_or_project"] == "prod-fhir"
    assert p_ui["web_auth"]["target_account"] == "different@company.com"


def test_switch_web_auth_google_vs_localhost_and_clear_step_frames(isolated_client: TestClient, tmp_path: pathlib.Path):
    _configure_voice(isolated_client)
    # 1. Google Cloud project with clear_step_frames=True
    gcp_url = "https://console.cloud.google.com/healthcare?project=old-proj"
    pid_gcp, step_gcp = _create_website_project_with_step(isolated_client, tmp_path, base_url=gcp_url)
    isolated_client.post(
        f"/api/projects/{pid_gcp}/web-auth",
        json={
            "status": "authenticated",
            "detected_account": "old@example.com",
            "detected_org_or_project": "old-proj",
        },
    ).raise_for_status()

    frames_dir = store.sub(pid_gcp, "frames")
    assert any(frames_dir.iterdir())

    sw_gcp = isolated_client.post(
        f"/api/projects/{pid_gcp}/web-auth/switch",
        json={"target_account": "new@example.com", "clear_step_frames": True},
    )
    sw_gcp.raise_for_status()
    body_gcp = sw_gcp.json()
    p_gcp = body_gcp["project"]
    plan_gcp = body_gcp["switch_plan"]

    assert p_gcp["web_auth"]["status"] == "switching_account"
    assert p_gcp["has_login"] is False
    assert p_gcp["web_auth"]["detected_account"] == ""
    assert p_gcp["web_auth"]["detected_org_or_project"] == ""
    assert p_gcp["web_auth"]["account_hint"] == ""
    assert p_gcp["web_auth"]["auth_wall_kind"] == ""
    assert p_gcp["web_auth"]["login_url"] == ""
    assert p_gcp["web_auth"]["target_account"] == "new@example.com"
    assert "old@example.com" in p_gcp["web_auth"]["notes"]

    # Step frames & checks were cleared
    assert p_gcp["checks"] == []
    assert next(s for s in p_gcp["segments"] if s["id"] == step_gcp)["frames"] == []
    assert list(frames_dir.iterdir()) == []

    assert plan_gcp["provider"] == "google"
    assert plan_gcp["strategy"] == "idp_account_chooser"
    assert plan_gcp["cleared_step_frames"] is True
    assert plan_gcp["action_url"] == f"https://accounts.google.com/AccountChooser?continue={urllib.parse.quote(gcp_url, safe='')}"

    # Readiness reports switching_account blocker
    r_sw = isolated_client.get(f"/api/projects/{pid_gcp}/readiness").json()
    assert r_sw["ready"] is False
    assert any("switching_account" in b for b in r_sw["blockers"])

    # 2. Localhost project with clear_step_frames=False
    local_url = "http://localhost:5173/admin"
    pid_loc, step_loc = _create_website_project_with_step(isolated_client, tmp_path, base_url=local_url)
    sw_loc = isolated_client.post(
        f"/api/projects/{pid_loc}/web-auth/switch",
        json={"target_account": "admin@local", "clear_step_frames": False, "notes": "Manual switch"},
    )
    sw_loc.raise_for_status()
    body_loc = sw_loc.json()
    p_loc = body_loc["project"]
    plan_loc = body_loc["switch_plan"]

    assert p_loc["web_auth"]["notes"] == "Manual switch"
    assert len(next(s for s in p_loc["segments"] if s["id"] == step_loc)["frames"]) == 1
    assert len(p_loc["checks"]) == 1
    assert any(store.sub(pid_loc, "frames").iterdir())

    assert plan_loc["provider"] == "localhost"
    assert plan_loc["strategy"] == "origin_storage_wipe"
    assert plan_loc["action_url"] == local_url
    assert plan_loc["cleared_step_frames"] is False
    assert "localStorage" in plan_loc["clear_storage_script"]
    assert "sessionStorage" in plan_loc["clear_storage_script"]
    assert "indexedDB" in plan_loc["clear_storage_script"]
    assert "clearCookies" in plan_loc["clear_storage_script"]

    # Check Microsoft & GitHub plan classification directly
    ms_plan = agy_browser.build_auth_switch_plan("https://portal.azure.com/#home")
    assert ms_plan["provider"] == "microsoft"
    assert ms_plan["strategy"] == "idp_account_chooser"
    assert "login.microsoftonline.com" in ms_plan["action_url"]

    gh_plan = agy_browser.build_auth_switch_plan("https://github.com/org/repo")
    assert gh_plan["provider"] == "github"
    assert gh_plan["strategy"] == "idp_account_chooser"

    gen_plan = agy_browser.build_auth_switch_plan("https://demo.example.org/app")
    assert gen_plan["provider"] == "generic"
    assert gen_plan["strategy"] == "origin_storage_wipe"
    assert gen_plan["action_url"] == "https://demo.example.org/app"


def test_web_auth_plan_projects_summary_readiness_blockers_and_delete_login(isolated_client: TestClient, tmp_path: pathlib.Path):
    _configure_voice(isolated_client)
    pid, _ = _create_website_project_with_step(
        isolated_client,
        tmp_path,
        base_url="https://console.cloud.google.com/run",
        target_account="speaker@company.com",
    )

    # 1. GET /web-auth/plan
    plan_res = isolated_client.get(f"/api/projects/{pid}/web-auth/plan")
    plan_res.raise_for_status()
    plan_data = plan_res.json()
    assert plan_data["switch_plan"]["provider"] == "google"
    assert plan_data["switch_plan"]["target_account"] == "speaker@company.com"
    heuristics = plan_data["probe_heuristics"]
    kinds = {layer["kind"] for layer in heuristics["logged_out_layers"]}
    assert {"idp_blocked", "login_url", "dom_login_form"} <= kinds
    assert "active_identity_hints" in heuristics

    # 2. Readiness unchecked blocker
    r_unch = isolated_client.get(f"/api/projects/{pid}/readiness").json()
    assert r_unch["ready"] is False
    assert any("unchecked" in b for b in r_unch["blockers"])

    # 3. Readiness login_required blocker with auth_wall_kind
    isolated_client.post(
        f"/api/projects/{pid}/web-auth",
        json={
            "status": "login_required",
            "auth_wall_kind": "idp_blocked",
            "login_url": "https://accounts.google.com/v3/signin",
        },
    ).raise_for_status()
    r_req = isolated_client.get(f"/api/projects/{pid}/readiness").json()
    assert r_req["ready"] is False
    assert any("login_required" in b and "idp_blocked" in b for b in r_req["blockers"])

    # 4. Authenticate with preview shot & check GET /api/projects summary fields
    shot = _make_shot(tmp_path / "ok.png")
    p_ok = isolated_client.post(
        f"/api/projects/{pid}/web-auth",
        json={
            "status": "authenticated",
            "detected_account": "speaker@company.com",
            "detected_org_or_project": "cloud-run-demo",
            "screenshot_path": str(shot),
        },
    ).json()
    shot_file = p_ok["web_auth"]["preview_shot"]
    assert (store.sub(pid, "checks") / shot_file).is_file()

    summary_list = isolated_client.get("/api/projects").json()
    item = next(x for x in summary_list if x["id"] == pid)
    assert item["web_auth_status"] == "authenticated"
    assert item["web_auth_account"] == "speaker@company.com"

    # 5. DELETE /login preserves target_account by default and unlinks preview_shot
    del_keep = isolated_client.delete(f"/api/projects/{pid}/login")
    del_keep.raise_for_status()
    p_reset = del_keep.json()
    assert p_reset["web_auth"]["status"] == "unchecked"
    assert p_reset["has_login"] is False
    assert p_reset["web_auth"]["preview_shot"] == ""
    assert p_reset["web_auth"]["target_account"] == "speaker@company.com"
    assert not (store.sub(pid, "checks") / shot_file).exists()

    # 6. DELETE /login?clear_target=true clears target_account too
    del_clear = isolated_client.delete(f"/api/projects/{pid}/login?clear_target=true")
    del_clear.raise_for_status()
    assert del_clear.json()["web_auth"]["target_account"] == ""


def test_mcp_pre_demo_browser_gate_confirm_active_account_and_post_login_quick_check(
    isolated_client: TestClient,
    tmp_path: pathlib.Path,
    monkeypatch: pytest.MonkeyPatch,
):
    """Verify both pre-demo Web UI flows via MCP tools:
    (A) Already logged in on launch -> auto-holds `confirm_account` -> user confirms -> demo proceeds.
    (B) Logged out on launch -> `login_required` -> user logs in -> quick check `authenticated` -> demo proceeds.
    """
    from demolab import mcp_server

    _configure_voice(isolated_client)
    monkeypatch.setattr(
        mcp_server.client,
        "call",
        lambda method, path, **kw: isolated_client.request(method, path, **kw).json(),
    )

    sample_segs = [
        {
            "type": "card",
            "title": "Cloud Console Demo",
            "narration": "Welcome to our live web user interface walkthrough.",
        },
        {
            "type": "step",
            "title": "Inspect Cloud Run Services",
            "narration": "We open the Cloud Run services dashboard.",
            "actions": [{"op": "goto", "value": "https://console.cloud.google.com/run"}],
            "after_narration": "The deployed service is healthy and serving traffic.",
        },
        {
            "type": "card",
            "title": "Summary",
            "bullets": ["Verified account", "Live walkthrough"],
            "narration": "Thanks for watching.",
        },
    ]

    # --- Flow A: Browser launches and finds an ALREADY logged-in account (no target_account set) ---
    started_a = mcp_server.start_demo(
        title="Cloud Run Web UI Demo",
        goal="Demonstrate Cloud Run service inspection.",
        brief="Live web UI demo",
        base_url="https://console.cloud.google.com/run",
    )
    pid_a = started_a["id"]
    assert started_a["web_auth_gate_required"] is True

    # Attempting to write_script BEFORE launching browser / confirming login is hard-blocked
    blocked_a = mcp_server.write_script(pid_a, sample_segs)
    assert blocked_a["saved"] is False
    assert blocked_a["auth_gate_required"] is True
    assert blocked_a["web_auth_status"] == "unchecked"

    # Initial browser probe sees an active account -> even if status='authenticated' is passed, it holds confirm_account!
    shot_a = _make_shot(tmp_path / "already_logged_in.png")
    probed_a = mcp_server.record_web_auth(
        pid_a,
        status="authenticated",
        detected_account="existing-user@company.com",
        detected_org_or_project="prod-cloud",
        screenshot_path=str(shot_a),
    )
    assert probed_a["web_auth"]["status"] == "confirm_account"
    assert probed_a["web_auth"]["user_confirmed"] is False
    assert probed_a["action_required"] == "confirm_or_switch_account"

    # Still blocked until user confirms whether existing-user@company.com is the right account
    blocked_confirm = mcp_server.write_script(pid_a, sample_segs)
    assert blocked_confirm["saved"] is False
    assert blocked_confirm["web_auth_status"] == "confirm_account"

    # User confirms the active account -> demo immediately proceeds!
    confirmed_a = mcp_server.confirm_web_auth(pid_a)
    assert confirmed_a["web_auth"]["status"] == "authenticated"
    assert confirmed_a["web_auth"]["user_confirmed"] is True
    assert confirmed_a["web_auth"]["verified_at"] > 0

    saved_a = mcp_server.write_script(pid_a, sample_segs)
    assert saved_a["saved"] is True
    step_a = saved_a["segment_ids"][1]
    frames_a = mcp_server.record_step_frames(
        pid_a,
        step_a,
        frames=[{"path": str(shot_a), "phase": "result", "caption": "Cloud Run list"}],
    )
    assert frames_a["segments"][1]["frames"] == 1

    # --- Flow B: Browser launches logged out -> user logs in -> quick check -> move on to demo ---
    started_b = mcp_server.start_demo(
        title="SaaS Dashboard Web UI Demo",
        goal="Demonstrate workspace analytics.",
        brief="Live SaaS walkthrough",
        base_url="https://app.example.com/analytics",
    )
    pid_b = started_b["id"]

    logged_out_b = mcp_server.record_web_auth(
        pid_b,
        status="login_required",
        auth_wall_kind="dom_login_form",
        login_url="https://app.example.com/login",
    )
    assert logged_out_b["web_auth"]["status"] == "login_required"
    assert logged_out_b["action_required"] == "wait_for_user_login"
    assert mcp_server.write_script(pid_b, sample_segs)["saved"] is False

    # User logs in -> quick check runs with status='authenticated' -> immediately verified!
    shot_b = _make_shot(tmp_path / "post_login_check.png")
    quick_check_b = mcp_server.record_web_auth(
        pid_b,
        status="authenticated",
        detected_account="demo@example.com",
        detected_org_or_project="Acme Workspace",
        screenshot_path=str(shot_b),
    )
    assert quick_check_b["web_auth"]["status"] == "authenticated"
    assert quick_check_b["web_auth"]["user_confirmed"] is True
    assert quick_check_b["web_auth"]["verified_at"] > 0
    assert quick_check_b["action_required"] == "none"

    saved_b = mcp_server.write_script(pid_b, sample_segs)
    assert saved_b["saved"] is True
