"""Origin Total Scattering Web Entry point: Start the local service in an app window(Edge --app) or the default browser."""

from __future__ import annotations

import os
import secrets
import shutil
import subprocess
import sys
import threading
import time
import webbrowser
from pathlib import Path

from origin_web_server import WEB_DIST, OriginWebServer, OriginWebService

STARTUP_GRACE_SECONDS = 90
STALE_PING_SECONDS = 180
BYE_GRACE_SECONDS = 4


def _find_edge() -> str | None:
    found = shutil.which("msedge")
    if found:
        return found
    for variable in ("ProgramFiles(x86)", "ProgramFiles", "LOCALAPPDATA"):
        base = os.environ.get(variable)
        if not base:
            continue
        candidate = Path(base) / "Microsoft" / "Edge" / "Application" / "msedge.exe"
        if candidate.is_file():
            return str(candidate)
    return None


def _open_window(url: str) -> None:
    edge = _find_edge()
    if edge is not None:
        subprocess.Popen([edge, f"--app={url}", "--window-size=1320,920"])
        return
    webbrowser.open(url)


def _should_stop(service: OriginWebService, started: float) -> bool:
    if service.runner.busy:
        return False
    now = time.monotonic()
    if service.bye_at is not None and now - service.bye_at > BYE_GRACE_SECONDS:
        return True
    if not service.seen_client:
        return now - started > STARTUP_GRACE_SECONDS
    return now - service.last_ping > STALE_PING_SECONDS


def main() -> int:
    if not (WEB_DIST / "index.html").is_file():
        print("[Error] Web interface has not been built.First go to web directory and run: npm install && npm run build", file=sys.stderr)
        return 2
    service = OriginWebService()
    token = secrets.token_urlsafe(24)
    server = OriginWebServer(service, token)
    port = server.server_address[1]
    thread = threading.Thread(target=server.serve_forever, name="origin-web-server", daemon=True)
    thread.start()
    url = f"http://127.0.0.1:{port}/?t={token}"
    print(f"[INFO] Origin Total Scattering Launched: {url}", flush=True)
    print("[INFO] Close the app window to exit.", flush=True)
    started = time.monotonic()
    _open_window(url)
    try:
        while not _should_stop(service, started):
            time.sleep(0.5)
    except KeyboardInterrupt:
        pass
    finally:
        server.shutdown()
        service.close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
