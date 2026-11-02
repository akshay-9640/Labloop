import http.client
import json
import tempfile
import threading
import unittest
from pathlib import Path
from unittest.mock import patch

from labloop.engine import RunConfig, advance, new_state
from labloop.storage import RunStore
from labloop.viewer import make_server


class ViewerTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.run_dir = Path(self.temp.name) / "campaign"
        with RunStore(self.run_dir) as store:
            store.initialize(new_state(RunConfig(experiment_budget=8, stop_on_target=False)))
        self.server = make_server(self.run_dir, port=0)
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        self.thread.start()
        self.addCleanup(self.close_server)

    def close_server(self):
        self.server.shutdown()
        self.server.server_close()
        self.thread.join(timeout=3)

    def request(self, path, method="GET", headers=None):
        connection = http.client.HTTPConnection("127.0.0.1", self.server.server_port, timeout=3)
        try:
            connection.request(method, path, headers=headers or {})
            response = connection.getresponse()
            return response.status, dict(response.getheaders()), response.read()
        finally:
            connection.close()

    def test_snapshot_refresh_is_read_only_and_observes_new_checkpoints(self):
        database = self.run_dir / "memory.sqlite3"
        before = database.read_bytes()
        code, headers, body = self.request("/snapshot.json")
        self.assertEqual(code, 200)
        self.assertEqual(headers["Cache-Control"], "no-store")
        self.assertNotIn("Access-Control-Allow-Origin", headers)
        self.assertEqual(json.loads(body)["campaign"]["attempts"], 0)
        self.assertEqual(database.read_bytes(), before)
        with RunStore(self.run_dir) as store:
            advance(store, 2)
        body = self.request("/snapshot.json")[2]
        self.assertEqual(json.loads(body)["campaign"]["attempts"], 2)
        self.assertEqual(json.loads(body)["model_usage"]["request_attempts"], 0)

    def test_only_dashboard_assets_are_served(self):
        for path in ("/", "/app.js", "/model.js", "/styles.css", "/fixtures/snar-empty.json"):
            self.assertEqual(self.request(path)[0], 200, path)
        for path in ("/memory.sqlite3", "/../README.md", "/%2e%2e/.env", "/.env", "/labloop/cli.py", "/fixtures/"):
            self.assertEqual(self.request(path)[0], 404, path)
        code, headers, body = self.request("/", method="HEAD")
        self.assertEqual(code, 200)
        self.assertEqual(body, b"")
        self.assertGreater(int(headers["Content-Length"]), 0)

    def test_cross_origin_and_unexpected_hosts_are_rejected(self):
        self.assertEqual(self.server.server_address[0], "127.0.0.1")
        self.assertEqual(self.request("/snapshot.json", headers={"Origin": "https://example.com"})[0], 403)
        self.assertEqual(self.request("/snapshot.json", headers={"Host": "example.com"})[0], 403)

    def test_no_execution_routes_and_no_post_mutations(self):
        self.assertEqual(self.request("/run", method="POST")[0], 405)
        self.assertEqual(self.request("/snapshot.json", method="POST")[0], 405)
        with RunStore(self.run_dir, read_only=True) as store:
            self.assertEqual(store.load()["attempts"], 0)

    def test_missing_run_and_invalid_port_fail_before_binding(self):
        with patch("labloop.viewer.ThreadingHTTPServer", side_effect=AssertionError("Must not bind")):
            for port in (-1, 65536, True):
                with self.assertRaises(ValueError):
                    make_server(self.run_dir, port=port)
            missing = Path(self.temp.name) / "missing"
            with self.assertRaises(ValueError):
                make_server(missing, port=0)
            self.assertFalse(missing.exists())
