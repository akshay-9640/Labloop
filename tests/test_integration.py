"""Scientific integration checks; independent held-out evaluation remains E02."""

import copy
import io
import json
import tempfile
import unittest
from contextlib import redirect_stdout
from pathlib import Path
from unittest.mock import Mock, patch

from labloop.cli import main
from labloop.context import build_packet
from labloop.domains import action_error
from labloop.engine import RunConfig, advance, best_observation, export_run, new_state
from labloop.evaluation import evaluate
from labloop.planners import Proposal, get_planner
from labloop.science.snar import SnarBenchmark
from labloop.storage import RunStore


class FixedPlanner:
    name = "fixed-test"

    def __init__(self, point):
        self.point = point

    def propose(self, state):
        return Proposal(dict(self.point), "Test", "Test")


class ScientificIntegration(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)

    def tearDown(self):
        self.temp.cleanup()

    def config(self, **kwargs):
        values = dict(benchmark="snar", planner="compass-search", target=6000,
                      experiment_budget=20, stop_on_target=False)
        values.update(kwargs)
        return RunConfig(**values)

    def create(self, name="run", **kwargs):
        store = RunStore(self.root / name)
        self.addCleanup(store.close)
        store.initialize(new_state(self.config(**kwargs)))
        return store

    def test_native_schema_and_envelope_are_persisted_without_normalization(self):
        store = self.create(scenario="clean", experiment_budget=1)
        state = advance(store, 1, FixedPlanner(dict(tau=2.0, equiv_pldn=5.0, conc_dfnb=0.5, temperature=120.0)))
        observed = state["observations"][0]
        self.assertEqual(state["schema_version"], 2)
        self.assertEqual(observed["result_kind"], "simulated")
        self.assertGreater(observed["result"]["e_factor"], 500)
        self.assertEqual(observed["flags"], [])
        self.assertIn("source_commit", observed["provenance"])
        self.assertEqual(observed["point"]["temperature"], 120.0)
        self.assertIsNone(best_observation(state))
        export_run(store)
        self.assertIn("kg m^-3 h^-1", (store.run_dir / "report.md").read_text())

    def test_sqlite_resume_reproduces_noisy_scientific_evidence_and_events(self):
        whole = self.create("whole", noise_level_percent=2)
        split = self.create("split", noise_level_percent=2)
        with patch("socket.socket", side_effect=AssertionError("No network allowed")):
            advance(whole, 20)
            advance(split, 5)
            split.close()
            with RunStore(self.root / "split") as reopened:
                advance(reopened, 15)
                a, b = whole.load(), reopened.load()
                a.pop("created_at")
                b.pop("created_at")
                self.assertEqual(a, b)
                self.assertEqual(whole.events(), reopened.events())

    def test_outage_constraint_and_budget_accounting_use_main_engine(self):
        store = self.create(experiment_budget=30)
        benchmark = SnarBenchmark()
        with patch.object(benchmark, "measure", wraps=benchmark.measure) as measure:
            state = advance(store, 100, benchmark=benchmark)
        self.assertEqual(measure.call_count, 29)
        self.assertEqual(len(state["observations"]) + len(state["failures"]) + len(state["rejections"]), 30)
        self.assertEqual(state["failures"][0]["attempt"], 3)
        retried = next(o for o in state["observations"] if o["attempt"] == 4)
        self.assertEqual(retried["point"], state["failures"][0]["point"])
        self.assertTrue(all(o["point"]["temperature"] <= 90 for o in state["observations"] if o["attempt"] >= 6))
        self.assertEqual(sum(e["type"] == "constraint_changed" for e in store.events()), 1)
        self.assertEqual(state["status"], "budget_exhausted")

    def test_unattainable_target_never_becomes_a_success(self):
        store = self.create(scenario="unattainable", target=13000, stop_on_target=True)
        state = advance(store, 100)
        self.assertEqual(state["status"], "budget_exhausted")
        self.assertEqual(state["attempts"], 20)
        self.assertLess(best_observation(state)["result"]["sty"], 12612.6)
        self.assertFalse(any(e.get("reason") == "target_observed_twice" for e in store.events()))
        before = store.events()
        advance(store, 20)
        self.assertEqual(store.events(), before)

    def test_unattainable_scenario_rejects_noise_or_reachable_target(self):
        for changes in (dict(noise_level_percent=2, target=13000), dict(target=1000)):
            with self.assertRaises(ValueError):
                new_state(self.config(scenario="unattainable", **changes))

    def test_confirmation_rule_is_explicit_and_disabled_for_fixed_budget(self):
        store = self.create(scenario="clean", target=100, stop_on_target=True)
        state = advance(store, 20)
        self.assertEqual((state["status"], state["attempts"]), ("target_observed_twice", 2))
        self.assertEqual(state["observations"][0]["point"], state["observations"][1]["point"])
        self.assertTrue(any(e.get("planner") == "engine-target-confirmation" for e in store.events()))
        fixed = self.create("fixed", scenario="clean", target=100)
        self.assertEqual(advance(fixed, 20)["attempts"], 20)
        self.assertFalse(any(e.get("planner") == "engine-target-confirmation" for e in fixed.events()))

    def test_false_evidence_kind_is_recorded_as_error_not_measurement(self):
        store = self.create(scenario="clean", experiment_budget=1)
        point = dict(tau=0.5, equiv_pldn=2.0, conc_dfnb=0.5, temperature=120.0)
        envelope = SnarBenchmark().measure(point, 1, 7)
        envelope["result_kind"] = "physical"
        tool = Mock()
        tool.measure.return_value = envelope
        state = advance(store, 1, FixedPlanner(point), tool)
        self.assertEqual(state["observations"], [])
        self.assertEqual(state["failures"][0]["invalid_raw_measurement"]["result_kind"], "physical")

    def test_provenance_mismatch_is_rejected(self):
        store = self.create(scenario="clean", experiment_budget=1)
        point = dict(tau=0.5, equiv_pldn=2.0, conc_dfnb=0.5, temperature=120.0)
        envelope = SnarBenchmark().measure(point, 1, 7)
        envelope["provenance"]["source_commit"] = "unreviewed"
        tool = Mock()
        tool.measure.return_value = envelope
        state = advance(store, 1, FixedPlanner(point), tool)
        self.assertEqual(state["observations"], [])
        self.assertIn("provenance", state["failures"][0]["reason"])

    def test_bad_constraint_units_fail_before_tool_execution(self):
        state = new_state(self.config())
        state["constraints"][0]["unit"] = "degC"
        with RunStore(self.root / "bad") as store:
            store.initialize(state)
            tool = Mock()
            with self.assertRaises(ValueError):
                advance(store, 1, benchmark=tool)
            tool.measure.assert_not_called()
            self.assertEqual(store.load()["attempts"], 0)

    def test_adapter_domain_mismatch_stops_resume(self):
        state = new_state(self.config())
        state["domain"]["benchmark"]["adapter_version"] = "different-version"
        with RunStore(self.root / "changed") as store:
            store.initialize(state)
            with self.assertRaises(ValueError):
                advance(store, 1)

    def test_legacy_config_and_schema_resume_without_rewriting(self):
        state = new_state(RunConfig(experiment_budget=8, stop_on_target=False))
        for key in ("benchmark", "noise_level_percent", "max_e_factor"):
            state["config"].pop(key)
        with RunStore(self.root / "legacy") as store:
            store.initialize(state)
            state = advance(store, 8)
            self.assertEqual(state["schema_version"], 1)
            self.assertNotIn("domain", state)
            self.assertEqual(state["attempts"], 8)

    def test_malformed_rejected_proposal_does_not_crash_compass_resume(self):
        state = new_state(self.config())
        state["rejections"] = [{"attempt": 1, "point": {"wrong_control": "bad"}}]
        state["attempts"] = 1
        proposal = get_planner("compass-search", "snar").propose(state)
        self.assertEqual(action_error(proposal.point, state), "")

    def test_exhausted_search_stops_without_fabricating_an_experiment(self):
        state = new_state(self.config(scenario="clean"))
        for item in state["domain"]["controls"]:
            value = (item["lower"] + item["upper"]) / 2
            state["constraints"].extend(dict(name=item["name"], value=value, op=op,
                                             unit=item["unit"], source="test") for op in ("<=", ">="))
        with RunStore(self.root / "exhausted") as store:
            store.initialize(state)
            state = advance(store, 20)
            self.assertEqual(state["status"], "planner_exhausted")
            self.assertEqual(state["attempts"], 1)
            self.assertEqual(len(state["observations"]), 1)
            events = store.events()
            self.assertEqual(advance(store, 20), state)
            self.assertEqual(store.events(), events)

    def test_scientific_context_packet_includes_native_evidence(self):
        store = self.create()
        advance(store, 2)
        packet = build_packet(store.run_dir)
        self.assertIn('"sty"', packet)
        self.assertIn('"source_commit"', packet)
        self.assertIn('"benchmark": "summit.snar"', packet)

    def test_cli_native_defaults_and_unattainable_mode(self):
        path = self.root / "cli"
        with redirect_stdout(io.StringIO()):
            self.assertEqual(main(["run", "--run-dir", str(path), "--benchmark", "snar",
                                   "--scenario", "unattainable", "--budget", "8", "--steps", "8"]), 0)
        state = json.loads((path / "state.json").read_text())
        self.assertEqual(state["config"]["target"], 13000)
        self.assertEqual(state["config"]["planner"], "compass-search")
        self.assertEqual(state["status"], "budget_exhausted")

    def test_scientific_comparison_records_named_policies_native_units_and_all_runs(self):
        result = evaluate(self.root / "comparison", seeds=2, budget=8, benchmark="snar", seed_start=1000)
        self.assertEqual(len(result["runs"]), 12)
        self.assertEqual({r["planner"] for r in result["runs"]}, {"random", "compass-search"})
        self.assertEqual({r["seed"] for r in result["runs"]}, {1000, 1001})
        self.assertTrue(all(r["attempts"] == 8 for r in result["runs"]))
        self.assertTrue(all(r["objective"]["unit"] == "kg m^-3 h^-1" for r in result["runs"]))
        self.assertTrue(all(r["status"] == "budget_exhausted" for r in result["runs"]))
        self.assertEqual(result["paid_model_calls"], 0)


if __name__ == "__main__":
    unittest.main()
