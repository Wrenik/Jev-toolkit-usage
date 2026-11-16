"""python -m jev_dash [--port N] [--open]   local dashboard for all Jev tools (read-only, 127.0.0.1 only)"""

from __future__ import annotations

import argparse
import threading
import webbrowser

from .server import DEFAULT_PORT, serve


def main() -> int:
    ap = argparse.ArgumentParser(prog="jev_dash", description=__doc__)
    ap.add_argument("--port", type=int, default=DEFAULT_PORT)
    ap.add_argument("--open", action="store_true", help="open the page in your browser")
    a = ap.parse_args()
    if a.open:
        threading.Timer(0.8, lambda: webbrowser.open(f"http://127.0.0.1:{a.port}/")).start()
    try:
        serve(a.port)
    except OSError as err:
        print(f"could not start on port {a.port}: {err} (already running? try --port)")
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
