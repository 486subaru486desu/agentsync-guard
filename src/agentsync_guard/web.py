"""Loopback-only HTTP transport for the bundled dashboard. No file serving from the project."""

from __future__ import annotations

import json
import secrets
import threading
import webbrowser
from contextlib import nullcontext
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from tempfile import TemporaryDirectory

from agentsync_guard.config import ConfigError, load_config
from agentsync_guard.dashboard import DashboardError, create_demo, workspace

_ASSETS = {
    "/": ("index.html", "text/html"),
    "/dashboard.js": ("dashboard.js", "text/javascript"),
    "/dashboard.css": ("dashboard.css", "text/css"),
    "/logo.svg": ("logo.svg", "image/svg+xml"),
}
_MAX_REQUEST = 3_200_000


class DashboardServer(ThreadingHTTPServer):
    """One process, one project, one randomly generated launch credential."""

    def __init__(self, root: Path, port: int = 0, *, demo: bool = False) -> None:
        self.root = root.resolve()
        self.demo = demo
        self.token = secrets.token_urlsafe(32)
        self.lock = threading.Lock()
        super().__init__(("127.0.0.1", port), _Handler)
        self.host = f"127.0.0.1:{self.server_port}"
        self.origin = f"http://{self.host}"

    @property
    def url(self) -> str:
        return f"{self.origin}/#{self.token}"


class _Handler(BaseHTTPRequestHandler):
    server: DashboardServer
    timeout = 10

    def log_message(self, format: str, *args: object) -> None:
        # Never log request data or workspace content.
        pass

    def _send(self, code: int, body: bytes, mime: str) -> None:
        self.send_response(code)
        self.send_header("Content-Type", f"{mime}; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Referrer-Policy", "no-referrer")
        self.send_header("Cross-Origin-Resource-Policy", "same-origin")
        self.send_header(
            "Content-Security-Policy",
            "default-src 'self'; object-src 'none'; base-uri 'none'; frame-ancestors 'none'; "
            "form-action 'none'",
        )
        self.end_headers()
        self.wfile.write(body)

    def _json(self, code: int, data: dict) -> None:
        self._send(code, json.dumps(data, ensure_ascii=False).encode(), "application/json")

    def do_GET(self) -> None:
        if self.headers.get("Host") != self.server.host or self.path not in _ASSETS:
            self._json(404, {"error": "invalid"})
            return
        name, mime = _ASSETS[self.path]
        body = (Path(__file__).with_name("static") / name).read_bytes()
        self._send(200, body, mime)

    def do_POST(self) -> None:
        if (
            self.headers.get("Host") != self.server.host
            or self.headers.get("Origin") != self.server.origin
            or not secrets.compare_digest(
                self.headers.get("X-Agentsync-Token", "").encode(), self.server.token.encode()
            )
        ):
            self._json(403, {"error": "session"})
            return
        if self.path not in ("/api/state", "/api/preview", "/api/apply", "/api/audit"):
            self._json(404, {"error": "invalid"})
            return
        try:
            if (
                self.headers.get_content_type() != "application/json"
                or "Transfer-Encoding" in self.headers
            ):
                raise DashboardError("invalid")
            size = int(self.headers.get("Content-Length", "0"))
            if not 0 < size <= _MAX_REQUEST:
                self._json(413, {"error": "tooLarge"})
                return
            payload = json.loads(self.rfile.read(size).decode("utf-8"))
            if not isinstance(payload, dict):
                raise DashboardError("invalid")
            with self.server.lock:
                result = workspace(self.server.root, self.path[5:], payload, demo=self.server.demo)
        except DashboardError as exc:
            self._json(409 if str(exc) in {"stale", "blocked"} else 400, {"error": str(exc)})
        except (ConfigError, OSError):
            self._json(422, {"error": "configuration"})
        except (ValueError, RecursionError):
            self._json(400, {"error": "invalid"})
        else:
            self._json(200, result)


def serve(root: Path, *, port: int, open_browser: bool, demo: bool) -> None:
    with TemporaryDirectory(prefix="agentsync-") if demo else nullcontext() as tmp:
        if tmp is not None:
            root = Path(tmp)
            create_demo(root)
        if not load_config(root, required=False).config_path:
            raise ConfigError("Run agentsync-guard init in this project or try web --demo.")
        with DashboardServer(root, port, demo=demo) as server:
            print("Local dashboard. Keep this URL private. Stop with Ctrl+C.", flush=True)
            print(server.url, flush=True)
            if open_browser:
                webbrowser.open(server.url)
            try:
                server.serve_forever()
            except KeyboardInterrupt:
                pass
