import importlib.util
import io
import os
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path
from unittest.mock import Mock, patch

from labloop.engine import RunConfig, advance, new_state
from labloop.providers.baseten import BasetenPlanner
from labloop.storage import RunStore

spec = importlib.util.spec_from_file_location("labloop_muse_smoke", Path(__file__).resolve().parents[1] / "scripts/muse_smoke.py")
smoke = importlib.util.module_from_spec(spec)
spec.loader.exec_module(smoke)


class MuseSmokeTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.path = Path(self.temp.name) / "smoke"
        self.stdout = io.StringIO()
        self.stderr = io.StringIO()

    def create(self):
        config = RunConfig(benchmark="snar", planner="baseten", experiment_budget=1,
                           model_budget_usd=1, max_model_calls=1, target=6000)
        with RunStore(self.path) as store:
            store.initialize(new_state(config))

    def test_hidden_prompt_resumes_existing_run_and_restores_environment(self):
        self.create()
        database = self.path / "memory.sqlite3"
        before = database.read_bytes()
        def fake_cli(args):
            self.assertEqual(args, ["resume", "--run-dir", str(self.path), "--steps", "1", "--allow-paid"])
            self.assertEqual(os.environ["BASETEN_API_KEY"], "test-key-never-real")
            return 0
        with patch.dict(os.environ, {"BASETEN_API_KEY": "previous-test-value"}), \
                patch.object(smoke.sys.stdin, "isatty", return_value=True), \
                patch.object(smoke.getpass, "getpass", return_value="test-key-never-real"), \
                patch.object(smoke, "labloop_main", side_effect=fake_cli), \
                redirect_stdout(self.stdout), redirect_stderr(self.stderr):
            self.assertEqual(smoke.main(["--run-dir", str(self.path)]), 0)
            self.assertEqual(os.environ["BASETEN_API_KEY"], "previous-test-value")
        self.assertEqual(database.read_bytes(), before)
        self.assertNotIn("test-key-never-real", self.stdout.getvalue() + self.stderr.getvalue())

    def test_new_run_uses_one_call_limits_and_blank_key_never_dispatches(self):
        with patch.object(smoke.sys.stdin, "isatty", return_value=True), \
                patch.object(smoke.getpass, "getpass", return_value=" "), \
                patch.object(smoke, "labloop_main") as cli, redirect_stdout(self.stdout), redirect_stderr(self.stderr):
            self.assertEqual(smoke.main(["--run-dir", str(self.path)]), 2)
            cli.assert_not_called()
            self.assertFalse(self.path.exists())
        with patch.dict(os.environ, {}, clear=True), patch.object(smoke.sys.stdin, "isatty", return_value=True), \
                patch.object(smoke.getpass, "getpass", return_value="fake-key"), \
                patch.object(smoke, "labloop_main", return_value=0) as cli, redirect_stdout(self.stdout):
            self.assertEqual(smoke.main(["--run-dir", str(self.path)]), 0)
            args = cli.call_args.args[0]
            self.assertEqual(args[args.index("--max-model-calls") + 1], "1")
            self.assertEqual(args[args.index("--model-budget-usd") + 1], "1")
            self.assertIn("--allow-paid", args)
            self.assertNotIn("BASETEN_API_KEY", os.environ)

    def test_noninteractive_and_already_used_runs_do_not_prompt_or_dispatch(self):
        with patch.object(smoke.sys.stdin, "isatty", return_value=False), \
                patch.object(smoke.getpass, "getpass") as prompt, \
                patch.object(smoke, "labloop_main") as cli, redirect_stderr(self.stderr):
            self.assertEqual(smoke.main(["--run-dir", str(self.path)]), 2)
            prompt.assert_not_called()
            cli.assert_not_called()
        self.create()
        with RunStore(self.path) as store:
            state = store.load()
            state["status"] = "provider_error"
            store.checkpoint(state, [], expected_attempts=0)
        with patch.object(smoke.sys.stdin, "isatty", return_value=True), \
                patch.object(smoke.getpass, "getpass") as prompt, \
                patch.object(smoke, "labloop_main") as cli, redirect_stderr(self.stderr):
            self.assertEqual(smoke.main(["--run-dir", str(self.path)]), 2)
            prompt.assert_not_called()
            cli.assert_not_called()

    def test_missing_exported_key_reproduces_empty_journal_without_network(self):
        self.create()
        transport = Mock(side_effect=AssertionError("No network allowed"))
        with RunStore(self.path) as store, patch.dict(os.environ, {}, clear=True):
            with self.assertRaisesRegex(ValueError, "Set BASETEN_API_KEY"):
                advance(store, 1, planner=BasetenPlanner(store, allow_paid=True, transport=transport))
            self.assertEqual(store.load()["model_calls"], 0)
            self.assertEqual(store.events(), [])
            self.assertEqual(store.load()["attempts"], 0)
            transport.assert_not_called()

    def test_fireworks_selection_uses_only_fireworks_key_and_separate_planner(self):
        def fake_cli(args):
            self.assertEqual(args[args.index("--planner") + 1], "fireworks")
            self.assertEqual(args[args.index("--max-model-calls") + 1], "1")
            self.assertEqual(os.environ["FIREWORKS_API_KEY"], "fake-fireworks-key")
            self.assertEqual(os.environ["BASETEN_API_KEY"], "leave-baseten-alone")
            return 0
        with patch.dict(os.environ, {"BASETEN_API_KEY": "leave-baseten-alone"}, clear=True), \
                patch.object(smoke.sys.stdin, "isatty", return_value=True), \
                patch.object(smoke.getpass, "getpass", return_value="fake-fireworks-key"), \
                patch.object(smoke, "labloop_main", side_effect=fake_cli), redirect_stdout(self.stdout):
            self.assertEqual(smoke.main(["--provider", "fireworks", "--run-dir", str(self.path)]), 0)
            self.assertNotIn("FIREWORKS_API_KEY", os.environ)
            self.assertEqual(os.environ["BASETEN_API_KEY"], "leave-baseten-alone")
        self.assertNotIn("fake-fireworks-key", self.stdout.getvalue())

    def test_fireworks_helper_will_not_reuse_a_baseten_campaign(self):
        self.create()
        with patch.object(smoke.sys.stdin, "isatty", return_value=True), \
                patch.object(smoke.getpass, "getpass") as prompt, \
                patch.object(smoke, "labloop_main") as cli, redirect_stderr(self.stderr):
            self.assertEqual(smoke.main(["--provider", "fireworks", "--run-dir", str(self.path)]), 2)
            prompt.assert_not_called()
            cli.assert_not_called()
