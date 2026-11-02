"""Loopback-only dashboard server. All routes are read-only; no execution API."""

import json
import sqlite3
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import urlsplit

from .dashboard import build_dashboard


WEB_ROOT = Path(__file__).resolve().parents[1] / "web"
ASSETS = {"/": ("index.html", "text/html; charset=utf-8"),
          "/index.html": ("index.html", "text/html; charset=utf-8"),
          "/styles.css": ("styles.css", "text/css; charset=utf-8"),
          "/app.js": ("app.js", "text/javascript; charset=utf-8"),
          "/model.js": ("model.js", "text/javascript; charset=utf-8")}
for name in ("snar-recovery", "snar-unattainable", "snar-empty", "synthetic-recovery"):
    ASSETS["/fixtures/" + name + ".json"] = ("fixtures/" + name + ".json", "application/json")
for name in ("hostile-strings", "model-usage", "malformed", "unsupported-schema"):
    ASSETS["/tests/fixtures/" + name + ".json"] = ("tests/fixtures/" + name + ".json", "application/json")


def make_server(run_dir, port=8000):
    if type(port) is not int or not 0 <= port <= 65535:
        raise ValueError("Dashboard port must be between 0 and 65535.")
    campaign = Path(run_dir).resolve()
    build_dashboard(campaign)  # Fail before binding; this never creates a run.
    if not (WEB_ROOT / "index.html").is_file():
        raise ValueError("The dashboard assets are missing from this project.")

    class Handler(BaseHTTPRequestHandler):
        def reply(self, code, body, content_type="text/plain; charset=utf-8"):
            self.send_response(code)
            self.send_header("Content-Type", content_type)
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Cache-Control", "no-store")
            self.send_header("X-Content-Type-Options", "nosniff")
            self.send_header("X-Frame-Options", "DENY")
            self.end_headers()
            if self.command != "HEAD":
                self.wfile.write(body)

        def do_GET(self):
            hosts = {"127.0.0.1:" + str(self.server.server_port), "localhost:" + str(self.server.server_port)}
            origin = self.headers.get("Origin")
            if self.headers.get("Host") not in hosts or (origin and origin not in {"http://" + h for h in hosts}):
                self.reply(403, b"This dashboard is available only from its local origin.")
                return
            path = urlsplit(self.path).path
            if path == "/snapshot.json":
                try:
                    body = (json.dumps(build_dashboard(campaign), allow_nan=False) + "\n").encode("utf-8")
                except (ValueError, OSError, sqlite3.Error):
                    self.reply(503, b"Campaign snapshot could not be read; retry after the writer finishes.")
                    return
                self.reply(200, body, "application/json")
                return
            if path not in ASSETS:
                self.reply(404, b"No dashboard resource at this path.")
                return
            name, content_type = ASSETS[path]
            asset = WEB_ROOT / name
            if WEB_ROOT.resolve() not in asset.resolve().parents:
                self.reply(404, b"Dashboard asset is unavailable.")
                return
            try:
                body = asset.read_bytes()
            except OSError:
                self.reply(404, b"Dashboard asset is unavailable.")
                return
            self.reply(200, body, content_type)

        do_HEAD = do_GET

        def do_POST(self):
            self.reply(405, b"This dashboard cannot run or modify experiments.")

        def log_message(self, *_):
            pass  # Avoid copying URL/query content into logs.

    return ThreadingHTTPServer(("127.0.0.1", port), Handler)


def serve_dashboard(run_dir, port=8000):
    with make_server(run_dir, port) as server:
        print("Dashboard: http://127.0.0.1:" + str(server.server_port) + "/?campaign=current", flush=True)
        print("Read-only campaign view; Refresh campaign reads the latest checkpoint. Ctrl-C stops the server.", flush=True)
        try:
            server.serve_forever()
        except KeyboardInterrupt:
            pass
