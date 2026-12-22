"""XBench Integrated launcher: Launch Electrochem Research Studio Local Web service and open the browser.

in XBench of Python environment. No separate venv.
Default port 8765, and app.py match.If the port is in use, see the log.
"""

from __future__ import annotations

import sys
import threading
import time
import webbrowser
from pathlib import Path

_HERE = Path(__file__).resolve().parent
if str(_HERE) not in sys.path:
    sys.path.insert(0, str(_HERE))

HOST = "127.0.0.1"
PORT = 8765
URL = f"http://{HOST}:{PORT}"


def _open_browser_after_delay(delay: float = 1.5) -> None:
    """Wait for the service to start, before opening the browser."""
    time.sleep(delay)
    webbrowser.open(URL)


def main() -> None:
    print(f"[Electrochem] Start local service {URL} …", flush=True)
    print("[Electrochem] Close this window to stop the server.", flush=True)

    threading.Thread(target=_open_browser_after_delay, daemon=True).start()

    try:
        import uvicorn
    except ImportError:
        print(
            "[Electrochem] Missing uvicorn, First go to XBench Install dependencies: \n"
            "  Select the launch card“Install dependencies”button, or run manually: \n"
            f"  {sys.executable} -m pip install uvicorn[standard] fastapi "
            "python-multipart numpy pandas matplotlib plotly",
            file=sys.stderr,
        )
        sys.exit(1)

    # Import app after path is set up
    import app as electrochem_app  # noqa: PLC0415

    uvicorn.run(
        electrochem_app.app,
        host=HOST,
        port=PORT,
        log_level="info",
    )


if __name__ == "__main__":
    main()
