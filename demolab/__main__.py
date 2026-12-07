"""Internal plugin runtime entrypoints: `python -m demolab mcp | serve | ensure`.

Voice Demo Lab runs strictly inside Google Antigravity (Sidecar) and Claude Desktop (MCP App) — never as a
standalone CLI or open browser web server.
"""
from __future__ import annotations

import argparse
import os
import socket


def _pick_port(requested: int | None) -> int:
    if requested and requested > 0:
        return requested
    with socket.socket() as sk:
        sk.bind(("127.0.0.1", 0))
        return sk.getsockname()[1]


def main() -> None:
    ap = argparse.ArgumentParser(prog="demolab", description="Voice Demo Lab plugin runtime")
    sub = ap.add_subparsers(dest="cmd", required=True)
    s = sub.add_parser("serve", help="run the token-authenticated local IPC API on 127.0.0.1")
    s.add_argument("--port", type=int)
    sub.add_parser("mcp", help="run the MCP server over stdio")
    sub.add_parser("ensure", help="ensure the local IPC backend is running and print its loopback URL")
    a = ap.parse_args()

    if a.cmd == "serve":
        import uvicorn
        from . import config

        os.environ["DEMOLAB_REQUIRE_IPC_TOKEN"] = "1"
        config.ipc_token()
        port = _pick_port(a.port or config.PORT)
        config.HOME.mkdir(parents=True, exist_ok=True)
        pf = config.HOME / "port"
        pf.write_text(str(port))
        pf.chmod(0o600)
        pid_file = config.HOME / "server.pid"
        my_pid = str(os.getpid())
        pid_file.write_text(my_pid)
        pid_file.chmod(0o600)
        try:
            uvicorn.run("demolab.api:app", host="127.0.0.1", port=port, log_level="warning")
        finally:
            try:
                if pid_file.is_file() and pid_file.read_text().strip() == my_pid:
                    pid_file.unlink(missing_ok=True)
            except OSError:
                pass
    elif a.cmd == "mcp":
        from .mcp_server import main as run
        run()
    elif a.cmd == "ensure":
        from .client import ensure_server
        print(ensure_server(), flush=True)


if __name__ == "__main__":
    main()
