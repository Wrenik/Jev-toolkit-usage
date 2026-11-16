"""The dashboard's local HTTP server: GET only, 127.0.0.1 only, Host header checked (stops DNS rebinding).

It serves the page, `/api/overview` and `/api/log/<name>`. It has no endpoint that changes anything.
The data holds prompts when `JEV_LOG_STATE=on`, so the server never binds to anything but the loopback address.
"""

from __future__ import annotations

import json
from http.server import BaseHTTPRequestHandler
from pathlib import Path
from typing import Any
from urllib.parse import parse_qs, urlparse

from jev_core.localserver import GuardedServer

from . import data
from .page import PAGE

DEFAULT_PORT = 8770


def make_handler(var: Path) -> type[BaseHTTPRequestHandler]:
    class Handler(BaseHTTPRequestHandler):
        def _send(self, status: int, body: bytes, ctype: str) -> None:
            self.send_response(status)
            self.send_header("Content-Type", ctype)
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Cache-Control", "no-store")
            self.send_header("X-Content-Type-Options", "nosniff")
            self.send_header("Referrer-Policy", "no-referrer")
            self.send_header(
                "Content-Security-Policy",
                "default-src 'none'; script-src 'unsafe-inline'; style-src 'unsafe-inline'; connect-src 'self'; base-uri 'none'; form-action 'none'; frame-ancestors 'none'",
            )
            self.end_headers()
            self.wfile.write(body)

        def _json(self, payload: Any, status: int = 200) -> None:
            self._send(status, json.dumps(payload).encode(), "application/json")

        def do_GET(self) -> None:  # noqa: N802 (http.server API)
            port = int(self.server.server_address[1])  # type: ignore[index]
            if self.headers.get("Host") not in (f"127.0.0.1:{port}", f"localhost:{port}"):
                self._json({"ok": False, "error": "wrong Host header"}, 403)
                return
            url = urlparse(self.path)
            if url.path in ("/", "/index.html"):
                self._send(200, PAGE.encode(), "text/html; charset=utf-8")
            elif url.path == "/api/overview":
                self._json(data.overview(var))
            elif url.path.startswith("/api/log/"):
                name = url.path.rsplit("/", 1)[1]
                if name != "judge" and name not in data.LOGS:
                    self._json({"ok": False, "error": "unknown log"}, 404)
                    return
                try:
                    limit = max(1, min(1000, int(parse_qs(url.query).get("limit", ["200"])[0])))
                except ValueError:
                    limit = 200
                self._json({"ok": True, "records": data.log_records(var, name, limit)})
            else:
                self._json({"ok": False}, 404)

        def do_POST(self) -> None:  # noqa: N802
            self._json({"ok": False, "error": "read-only"}, 405)

        def log_message(self, *args: Any) -> None:
            pass

    return Handler


def serve(port: int = DEFAULT_PORT, var: Path | None = None) -> None:
    var = var or data.default_var()
    httpd = GuardedServer(("127.0.0.1", port), make_handler(var))
    print(f"jev dashboard on http://127.0.0.1:{port}/   (reads {var}; Ctrl+C stops it)")
    try:
        httpd.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        httpd.server_close()
