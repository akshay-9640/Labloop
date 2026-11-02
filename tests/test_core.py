import copy
import io
import json
import tempfile
import unittest
import zipfile
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path
from unittest.mock import Mock, patch

from labloop.benchmarks import ExperimentFailure, SyntheticProcess
from labloop.cli import main
from labloop.context import CONTEXT_FILES, build_packet
from labloop.engine import RunConfig, advance, best_observation, export_run, new_state
from labloop.evaluation import evaluate
from labloop.handoff import create_bundle
from labloop.planners import Proposal
from labloop.storage import RunStore


class FixedPlanner:
    name = "test-fixed"

    def __init__(self, point):
        self.point = point

    def propose(self, state):
        return Proposal(dict(self.point), "Test hypothesis", "Test rationale")


class CoreTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)

    def tearDown(self):
        self.temp.cleanup()

    def create(self, name="run", **kwargs):
        store = RunStore(self.root / name)
        self.addCleanup(store.close)
        store.initialize(new_state(RunConfig(**kwargs)))
        return store

    def test_resume_matches_uninterrupted_execution_and_evidence(self):
        uninterrupted = self.create("whole", stop_on_target=False)
        split = self.create("split", stop_on_target=False)
        advance(uninterrupted, 20)
        advance(split, 5)
        split.close()
        with RunStore(self.root / "split") as reopened:
            advance(reopened, 15)
            left, right = uninterrupted.load(), reopened.load()
            left.pop("created_at")
            right.pop("created_at")
            self.assertEqual(left, right)
            self.assertEqual(uninterrupted.events(), reopened.events())

    def test_outage_is_recorded_without_fabrication_and_retried(self):
        store = self.create(stop_on_target=False)
        state = advance(store, 4)
        self.assertEqual([o["attempt"] for o in state["observations"]], [1, 2, 4])
        self.assertEqual(state["failures"][0]["attempt"], 3)
        self.assertEqual(state["failures"][0]["point"], state["observations"][-1]["point"])
        repeat = [e for e in store.events() if e["type"] == "decision" and e["attempt"] == 4][0]
        self.assertEqual(repeat["proposal"]["kind"], "repeat")

    def test_constraint_change_persists_and_future_actions_obey_it(self):
        store = self.create(stop_on_target=False)
        state = advance(store, 20)
        self.assertEqual(state["constraints"]["max_control_a"], 0.6)
        self.assertTrue(any(o["point"]["control_a"] > 0.6 for o in state["observations"] if o["attempt"] < 6))
        self.assertTrue(all(o["point"]["control_a"] <= 0.6 for o in state["observations"] if o["attempt"] >= 6))
        self.assertEqual(sum(e["type"] == "constraint_changed" for e in store.events()), 1)

    def test_budget_survives_resume_and_terminal_runs_are_idempotent(self):
        store = self.create(experiment_budget=7, target=1.0)
        advance(store, 4)
        state = advance(store, 100)
        self.assertEqual(state["attempts"], 7)
        self.assertEqual(state["status"], "budget_exhausted")
        events = store.events()
        self.assertEqual(advance(store, 100), state)
        self.assertEqual(store.events(), events)

    def test_invalid_proposals_consume_budget_but_never_execute(self):
        store = self.create(experiment_budget=3)
        benchmark = Mock()
        state = advance(store, 10, FixedPlanner({"control_a": 10.0, "control_b": 0.5}), benchmark)
        benchmark.measure.assert_not_called()
        self.assertEqual(state["observations"], [])
        self.assertEqual(len(state["rejections"]), 3)
        self.assertEqual(state["status"], "budget_exhausted")

    def test_nonfinite_proposal_is_rejected_and_remains_auditable(self):
        store = self.create(experiment_budget=1)
        advance(store, 1, FixedPlanner({"control_a": float("nan"), "control_b": 0.5}))
        state = export_run(store)
        self.assertEqual(state["rejections"][0]["point"]["control_a"], "nan")
        json.loads((store.run_dir / "state.json").read_text())

    def test_invalid_tool_reading_is_not_scored_and_raw_evidence_is_retained(self):
        store = self.create(experiment_budget=1)
        benchmark = Mock()
        benchmark.measure.return_value = {"productivity": float("inf"), "waste": 0.1}
        advance(store, 1, FixedPlanner({"control_a": 0.5, "control_b": 0.5}), benchmark)
        state = store.load()
        self.assertEqual(state["observations"], [])
        self.assertEqual(state["failures"][0]["invalid_raw_measurement"]["productivity"], "inf")

    def test_planner_cannot_mutate_the_evidence_it_receives(self):
        store = self.create(experiment_budget=1)

        class MutatingPlanner:
            name = "adversarial-test"

            def propose(self, state):
                state["config"]["experiment_budget"] = 1000
                state["observations"].append({"fabricated": True})
                return Proposal({"control_a": 0.4, "control_b": 0.4}, "Test", "Test")

        state = advance(store, 5, MutatingPlanner())
        self.assertEqual(state["config"]["experiment_budget"], 1)
        self.assertEqual(len(state["observations"]), 1)
        self.assertNotIn("fabricated", state["observations"][0])

    def test_repeated_measurement_failure_is_bounded_and_changes_setting(self):
        store = self.create(experiment_budget=6)
        benchmark = Mock()
        benchmark.measure.side_effect = ExperimentFailure("Persistent instrument outage")
        state = advance(store, 100, benchmark=benchmark)
        self.assertEqual(state["attempts"], 6)
        self.assertEqual(len(state["failures"]), 6)
        points = [tuple(sorted(f["point"].items())) for f in state["failures"]]
        self.assertGreater(len(set(points)), 1)
        self.assertEqual(state["status"], "budget_exhausted")

    def test_observed_target_needs_two_tool_measurements_at_same_setting(self):
        store = self.create(scenario="clean", experiment_budget=5, target=0.8)
        benchmark = Mock()
        benchmark.measure.return_value = {"productivity": 0.9, "waste": 0.1}
        state = advance(store, 1, FixedPlanner({"control_a": 0.5, "control_b": 0.5}), benchmark)
        self.assertEqual(state["status"], "paused")
        state = advance(store, 5, FixedPlanner({"control_a": 0.5, "control_b": 0.5}), benchmark)
        self.assertEqual(state["status"], "target_observed_twice")
        self.assertEqual(benchmark.measure.call_count, 2)

    def test_current_best_excludes_historical_infeasible_points(self):
        state = new_state(RunConfig())
        state["constraints"]["max_control_a"] = 0.6
        state["observations"] = [
            {"point": {"control_a": 0.8, "control_b": 0.3}, "result": {"productivity": 0.99, "waste": 0.1}},
            {"point": {"control_a": 0.5, "control_b": 0.5}, "result": {"productivity": 0.6, "waste": 0.1}},
        ]
        self.assertEqual(best_observation(state)["result"]["productivity"], 0.6)
        self.assertEqual(len(state["observations"]), 2)

    def test_stale_checkpoint_cannot_append_events_or_overwrite_state(self):
        store = self.create()
        stale = copy.deepcopy(store.load())
        advance(store, 1)
        before = store.events()
        with self.assertRaises(ValueError):
            store.checkpoint(stale, [{"type": "fabricated-event"}], expected_attempts=0)
        self.assertEqual(store.load()["attempts"], 1)
        self.assertEqual(store.events(), before)

    def test_existing_campaign_cannot_be_overwritten(self):
        store = self.create()
        advance(store, 2)
        with self.assertRaises(ValueError):
            store.initialize(new_state(RunConfig()))
        self.assertEqual(store.load()["attempts"], 2)

    def test_local_execution_never_opens_network_connections(self):
        store = self.create(experiment_budget=5)
        with patch("socket.socket", side_effect=AssertionError("Network access forbidden in local mode")):
            state = advance(store, 5)
            export_run(store)
        self.assertEqual(state["model_calls"], 0)
        self.assertEqual(state["model_cost_usd"], 0.0)

    def test_context_packet_uses_allowlist_and_includes_selected_run(self):
        store = self.create()
        advance(store, 2)
        project = self.root / "project"
        for filename in CONTEXT_FILES:
            target = project / filename
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_text("Public project context", encoding="utf-8")
        (project / ".env").write_text("PRIVATE_KEY=must-not-export", encoding="utf-8")
        with patch("labloop.context.PROJECT_ROOT", project):
            packet = build_packet(store.run_dir)
        self.assertIn('"attempts": 2', packet)
        self.assertNotIn("must-not-export", packet)
        self.assertIn("not automatic synchronization", packet)

    def test_evaluation_keeps_equal_budgets_and_all_results(self):
        result = evaluate(self.root / "evaluation", seeds=2, budget=8)
        self.assertEqual(len(result["runs"]), 8)
        self.assertTrue(all(r["attempts"] == 8 for r in result["runs"]))
        self.assertEqual(result["paid_model_calls"], 0)
        self.assertTrue(all(r["experiment_errors"] == 1 for r in result["runs"] if r["scenario"] == "recovery"))
        with self.assertRaises(ValueError):
            evaluate(self.root / "evaluation", seeds=2, budget=8)

    def test_cli_run_resume_and_export(self):
        path = str(self.root / "cli")
        with redirect_stdout(io.StringIO()):
            self.assertEqual(main(["run", "--run-dir", path, "--steps", "2", "--budget", "5"]), 0)
            self.assertEqual(main(["resume", "--run-dir", path, "--steps", "10"]), 0)
        self.assertEqual(json.loads((Path(path) / "state.json").read_text())["attempts"], 5)
        self.assertIn("not a validated chemistry simulator", (Path(path) / "report.md").read_text())
        with redirect_stderr(io.StringIO()):
            self.assertEqual(main(["run", "--run-dir", path]), 2)

    def test_invalid_configuration_rejected_before_any_run(self):
        for config in (RunConfig(experiment_budget=0), RunConfig(target=float("nan")),
                       RunConfig(planner="muse"), RunConfig(scenario="unknown")):
            with self.assertRaises(ValueError):
                new_state(config)

    def test_handoff_contains_code_context_and_task_without_private_files(self):
        output = self.root / "claude.zip"
        with patch("socket.socket", side_effect=AssertionError("No network")):
            count = create_bundle("claude", output)
        with zipfile.ZipFile(output) as archive:
            names = archive.namelist()
            self.assertEqual(len(names), count)
            self.assertIn("labloop/labloop/engine.py", names)
            self.assertIn("labloop/CONTEXT_PACKET.md", names)
            self.assertIn("labloop/NEXT_TASK.md", names)
            current_task = Path(__file__).resolve().parents[1] / "docs/prompts/CLAUDE_TASK.md"
            self.assertEqual(archive.read("labloop/NEXT_TASK.md"), current_task.read_bytes())
            self.assertIn("labloop/docs/DASHBOARD_CONTRACT.md", names)
            self.assertIn("labloop/docs/dashboard-fixtures/snar-recovery.json", names)
            self.assertIn("labloop/web/index.html", names)
            self.assertIn("labloop/web/model.js", names)
            self.assertIn("labloop/web/tests/model.test.js", names)
            self.assertFalse(any("/.env" in name or "/runs/" in name or name.endswith(".sqlite3") for name in names))
            manifest = json.loads(archive.read("labloop/BUNDLE_MANIFEST.json"))
            self.assertEqual(manifest["target"], "claude")
        with self.assertRaises(ValueError):
            create_bundle("claude", output)

    def test_bundle_excludes_unlisted_secret_files(self):
        project = self.root / "private-project"
        (project / "labloop").mkdir(parents=True)
        (project / "labloop" / "core.py").write_text("# source", encoding="utf-8")
        (project / "labloop" / "secret.json").write_text("private", encoding="utf-8")
        (project / ".env").write_text("API_KEY=private", encoding="utf-8")
        (project / "docs/prompts").mkdir(parents=True)
        (project / "docs/prompts/CLAUDE_TASK.md").write_text("Task", encoding="utf-8")
        output = self.root / "filtered.zip"
        with patch("labloop.handoff.PROJECT_ROOT", project), patch("labloop.handoff.build_packet", return_value="Context"):
            create_bundle("claude", output)
        with zipfile.ZipFile(output) as archive:
            self.assertNotIn("labloop/.env", archive.namelist())
            self.assertNotIn("labloop/labloop/secret.json", archive.namelist())


if __name__ == "__main__":
    unittest.main()
