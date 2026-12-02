"""Talk to the local IPC service, starting it on an ephemeral 127.0.0.1 port if not running.

The service requires the 0600 secret in `~/.demolab/ipc.token` (`X-Demolab-Token`) and records its
ephemeral loopback port in `~/.demolab/port` (`0600`). It never serves standalone browser HTML.
"""
from __future__ import annotations

import os
import socket
import subprocess
import sys
import time

import httpx

from . import config

BASE = ""


def _port_file():
    return config.HOME / "port"


def _saved_port() -> int:
    env_p = os.environ.get("DEMOLAB_PORT", "").strip()
    if env_p:
        try:
            p = int(env_p)
            if p > 0:
                return p
        except ValueError:
            pass
    try:
        return int(_port_file().read_text().strip())
    except (OSError, ValueError):
        return 0


def _in_use(port: int) -> bool:
    if port <= 0:
        return False
    with socket.socket() as sk:
        sk.settimeout(0.5)
        return sk.connect_ex(("127.0.0.1", port)) == 0


def _free_port() -> int:
    with socket.socket() as sk:
        sk.bind(("127.0.0.1", 0))
        return sk.getsockname()[1]


def _ipc_headers(extra: dict | None = None) -> dict[str, str]:
    h = {"X-Demolab-Token": config.ipc_token()}
    if extra:
        h.update(extra)
    return h


def running(base: str = "") -> bool:
    target = base or BASE
    if not target:
        return False
    try:
        r = httpx.get(f"{target}/api/health", headers=_ipc_headers(), timeout=1.5)
        return r.status_code == 200 and r.json().get("app") == "demolab"
    except Exception:
        return False


def ensure_server(timeout: float = 30) -> str:
    global BASE
    if BASE and running(BASE):
        return BASE

    saved = _saved_port()
    if saved > 0:
        cand = f"http://127.0.0.1:{saved}"
        if running(cand):
            BASE = cand
            return BASE

    env_port = int(os.environ.get("DEMOLAB_PORT", "0") or "0")
    if env_port > 0:
        if _in_use(env_port):
            cand = f"http://127.0.0.1:{env_port}"
            if running(cand):
                BASE = cand
                return BASE
            raise RuntimeError(f"Port {env_port} (DEMOLAB_PORT) is in use by another program.")
        port = env_port
    else:
        port = _free_port()

    BASE = f"http://127.0.0.1:{port}"
    config.HOME.mkdir(parents=True, exist_ok=True)
    tok = config.ipc_token()
    env = {
        **os.environ,
        "DEMOLAB_IPC_TOKEN": tok,
        "DEMOLAB_REQUIRE_IPC_TOKEN": "1",
    }
    log = open(config.HOME / "server.log", "ab")
    subprocess.Popen(
        [sys.executable, "-m", "demolab", "serve", "--port", str(port)],
        stdout=log,
        stderr=log,
        stdin=subprocess.DEVNULL,
        env=env,
        start_new_session=True,
    )
    t0 = time.time()
    while time.time() - t0 < timeout:
        if running(BASE):
            pf = _port_file()
            pf.write_text(str(port))
            pf.chmod(0o600)
            return BASE
        time.sleep(0.25)
    raise RuntimeError(f"The Voice Demo Lab service did not start; see {config.HOME / 'server.log'}")


class ApiError(RuntimeError):
    def __init__(self, method: str, path: str, status: int, detail):
        self.status, self.detail = status, detail
        super().__init__(f"{method} {path} -> {status}: {detail}")


def call(method: str, path: str, **kw):
    ensure_server()
    hdrs = _ipc_headers(kw.pop("headers", None))
    r = httpx.request(method, f"{BASE}{path}", headers=hdrs, timeout=kw.pop("timeout", 600), **kw)
    if r.status_code >= 400:
        try:
            detail = r.json().get("detail")
        except Exception:
            detail = r.text[:400]
        raise ApiError(method, path, r.status_code, detail)
    return r.json() if "json" in r.headers.get("content-type", "") else r.content


def wait_job(job: dict, timeout: float = 900, poll: float = 1.5) -> dict:
    t0 = time.time()
    while job["state"] == "running" and time.time() - t0 < timeout:
        time.sleep(poll)
        job = call("GET", f"/api/jobs/{job['id']}")
    return job
