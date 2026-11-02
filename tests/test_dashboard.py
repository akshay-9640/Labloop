import io
import json
import sqlite3
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path
from unittest.mock import Mock, patch

from labloop.cli import main
from labloop.dashboard import build_dashboard, write_dashboard
from labloop.engine import RunConfig, advance, new_state
from labloop.planners import Proposal
from labloop.providers.budget import UsageLedger
from labloop.storage import RunStore


class DashboardTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)

    def create(self, **kwargs):
        path = self.root / "campaign #1?"
        with RunStore(path) as store:
            store.initialize(new_state(RunConfig(**kwargs)))
        return path

    def test_read_only_export_preserves_database_and_does_not_open_network(self):
        path = self.create(experiment_budget=8, stop_on_target=False)
        with RunStore(path) as store:
            advance(store, 8)
            events = store.events()
        database = path / "memory.sqlite3"
        before = database.read_bytes()
        with patch("socket.socket", side_effect=AssertionError("No network")), \
                patch.dict("os.environ", {"BASETEN_API_KEY": "never-export-this"}):
            payload = build_dashboard(path)
        self.assertEqual(database.read_bytes(), before)
        self.assertEqual(payload["events"], events)
        self.assertEqual(payload["summary"]["failures"], 1)
        self.assertEqual(payload["model_usage"]["request_attempts"], 0)
        self.assertNotIn("never-export-this", json.dumps(payload))
        self.assertFalse((path / "state.json").exists())

    def test_read_only_connection_rejects_writes_including_initialize(self):
        path = self.create()
        with RunStore(path, read_only=True) as store:
            with self.assertRaises(sqlite3.OperationalError):
                store.connection.execute("DELETE FROM state")
            self.assertEqual(store.load()["attempts"], 0)

    def test_missing_run_does_not_create_directory_or_output(self):
        path = self.root / "missing"
        output = self.root / "output" / "snapshot.json"
        with self.assertRaises(ValueError):
            write_dashboard(path, output)
        self.assertFalse(path.exists())
        self.assertFalse(output.parent.exists())

    def test_historical_feasibility_and_current_best_remain_distinct(self):
        path = self.create(experiment_budget=6, stop_on_target=False)
        planner = Mock(spec=["name", "propose"])
        planner.name = "test-fixed"
        planner.propose.return_value = Proposal({"control_a": 0.9, "control_b": 0.5}, "Test", "Test")
        benchmark = Mock()
        benchmark.measure.return_value = {"productivity": 0.95, "waste": 0.1}
        with RunStore(path) as store:
            advance(store, 5, planner, benchmark)
            planner.propose.return_value = Proposal({"control_a": 0.5, "control_b": 0.5}, "Test", "Test")
            benchmark.measure.return_value = {"productivity": 0.6, "waste": 0.1}
            advance(store, 1, planner, benchmark)
            originals = store.load()["observations"]
        payload = build_dashboard(path)
        self.assertTrue(payload["observations"][0]["feasible_at_measurement"])
        self.assertFalse(payload["observations"][0]["feasible_now"])
        self.assertEqual(payload["summary"]["best_feasible_attempt"], 6)
        self.assertEqual(payload["summary"]["best_feasible_value"], 0.6)
        for raw, exported in zip(originals, payload["observations"]):
            self.assertEqual(raw, {key: exported[key] for key in raw})

    def test_empty_run_has_null_best_and_native_units_remain_native(self):
        path = self.create(benchmark="snar", planner="compass-search", target=6000)
        empty = build_dashboard(path)
        self.assertIsNone(empty["summary"]["best_feasible_value"])
        self.assertFalse(empty["evidence"]["physical_measurements"])
        self.assertIsNotNone(empty["campaign"]["domain"])
        with RunStore(path) as store:
            advance(store, 1)
            raw = store.load()["observations"][0]
        payload = build_dashboard(path)
        self.assertEqual(payload["summary"]["objective"]["name"], "sty")
        self.assertEqual(payload["observations"][0]["result"], raw["result"])
        self.assertEqual(payload["observations"][0]["provenance"], raw["provenance"])

    def test_uncertain_request_reservations_survive_export(self):
        path = self.create()
        with RunStore(path) as store:
            ledger = UsageLedger(store.connection)
            ledger.reserve(1, "test-hash", 1000, 2048, 3, 1)
        usage = build_dashboard(path)["model_usage"]
        self.assertEqual(usage["uncertain_requests"], 1)
        self.assertEqual(usage["request_attempts"], 1)
        self.assertGreater(float(usage["estimated_committed_usd"]), 0)
        self.assertFalse(usage["is_invoice"])

    def test_existing_export_cannot_be_overwritten(self):
        path = self.create()
        output = self.root / "snapshot.json"
        write_dashboard(path, output)
        first = output.read_bytes()
        with self.assertRaises(FileExistsError):
            write_dashboard(path, output)
        self.assertEqual(output.read_bytes(), first)
        with self.assertRaises(ValueError):
            write_dashboard(path, self.root / "snapshot.html")

    def test_rejected_nonfinite_actions_stay_auditable(self):
        path = self.create(experiment_budget=1)
        planner = Mock(spec=["name", "propose"])
        planner.name = "invalid"
        planner.propose.return_value = Proposal({"control_a": float("nan"), "control_b": 0.5}, "Test", "Test")
        with RunStore(path) as store:
            advance(store, 1, planner)
        output = self.root / "rejected.json"
        write_dashboard(path, output)
        payload = json.loads(output.read_text())
        self.assertEqual(payload["rejections"][0]["point"]["control_a"], "nan")
        self.assertEqual(payload["summary"]["measurements"], 0)
        self.assertEqual(payload["summary"]["rejections"], 1)

    def test_cli_exports_without_advancing_and_reports_missing_run(self):
        path = self.create()
        output = self.root / "cli.json"
        with redirect_stdout(io.StringIO()):
            self.assertEqual(main(["export-dashboard", "--run-dir", str(path), "--output", str(output)]), 0)
        self.assertEqual(json.loads(output.read_text())["campaign"]["attempts"], 0)
        with redirect_stderr(io.StringIO()):
            self.assertEqual(main(["export-dashboard", "--run-dir", str(self.root / "absent"),
                                   "--output", str(output)]), 2)
