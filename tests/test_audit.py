"""Evaluation protocol checks use development seeds, not the frozen study seeds."""

import copy
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from labloop.audit.protocol import (CASES, CountedBenchmark, LockedCandidate, digest, freeze_plan,
                                   make_plan, replication_metrics, run_campaign, run_study, validate_plan)
from labloop.benchmarks import ExperimentFailure
from labloop.engine import RunConfig, new_state
from labloop.storage import RunStore


class EvaluationProtocol(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)

    def tearDown(self):
        self.temp.cleanup()

    def small_plan(self):
        return make_plan(seeds=[91000], search_budget=8, validation_budget=2)

    def test_plan_change_or_runtime_change_is_rejected_before_evaluation(self):
        plan = self.small_plan()
        validate_plan(plan)
        tampered = copy.deepcopy(plan)
        tampered["search_attempt_budget"] = 9
        with self.assertRaises(ValueError):
            validate_plan(tampered)
        with patch("labloop.audit.protocol.source_hashes", return_value={"changed.py": "different"}):
            with self.assertRaises(ValueError):
                validate_plan(plan)

    def test_default_plan_freezing_executes_no_experiments_and_never_overwrites(self):
        path = self.root / "plan.json"
        with patch.object(CountedBenchmark, "measure", side_effect=AssertionError("Plan creation must not execute experiments")):
            plan = freeze_plan(path)
        self.assertEqual(json.loads(path.read_text())["plan_sha256"], plan["plan_sha256"])
        with self.assertRaises(FileExistsError):
            freeze_plan(path)

    def test_development_seeds_duplicate_seeds_and_invalid_budgets_rejected(self):
        for kwargs in ({"seeds": [1000]}, {"seeds": [2001]}, {"seeds": [91000, 91000]},
                       {"seeds": [91000], "validation_budget": 1}, {"seeds": [91000], "search_budget": 0}):
            with self.assertRaises(ValueError):
                make_plan(**kwargs)

    def test_validation_candidate_is_locked_and_all_calls_are_metered(self):
        plan = self.small_plan()
        row = run_campaign(plan, CASES[0], "compass-search", 91000, self.root / "campaign")
        self.assertIsNone(row["error"])
        self.assertEqual((row["search_attempts"], row["validation_attempts"], row["attempts_used"]), (8, 2, 10))
        self.assertEqual(row["simulator_calls"], 10)
        with RunStore(self.root / "campaign") as store:
            state, events = store.load(), store.events()
        repeated = [o for o in state["observations"] if o["attempt"] > 8]
        self.assertEqual(len(repeated), 2)
        self.assertTrue(all(o["point"] == row["candidate"] for o in repeated))
        self.assertTrue(all(e["planner"] == LockedCandidate.name for e in events if e["type"] == "decision" and e["attempt"] > 8))
        self.assertFalse(state["config"]["stop_on_target"])

    def test_outage_counts_as_an_attempt_and_not_a_simulator_measurement(self):
        plan = self.small_plan()
        row = run_campaign(plan, CASES[1], "compass-search", 91000, self.root / "recovery")
        self.assertEqual(row["failures"], 1)
        self.assertEqual(row["attempts_used"], 10)
        self.assertEqual(row["simulator_calls"], 9)

    def test_failed_campaign_kept_with_zero_penalty_score_and_raw_failures(self):
        class FailedInstrument(CountedBenchmark):
            def measure(self, point, attempt, seed):
                self.calls += 1
                raise ExperimentFailure("Persistent measurement failure")

        row = run_campaign(self.small_plan(), CASES[0], "compass-search", 91000,
                           self.root / "failed", benchmark_factory=FailedInstrument)
        self.assertEqual(row["status"], "no_feasible_search_candidate")
        self.assertEqual((row["search_attempts"], row["validation_attempts"]), (8, 0))
        self.assertEqual(row["failures"], 8)
        self.assertEqual(row["penalized_validation_score"], 0)
        self.assertIsNone(row["validation_mean_sty"])

    def test_constructor_error_returns_an_error_row_instead_of_dropping_campaign(self):
        def broken_factory(*_):
            raise ValueError("Unavailable test instrument")

        row = run_campaign(self.small_plan(), CASES[0], "random", 91000,
                           self.root / "broken", benchmark_factory=broken_factory)
        self.assertEqual(row["status"], "evaluation_error")
        self.assertIn("Unavailable", row["error"])
        self.assertEqual(row["penalized_validation_score"], 0)

    def test_noise_validation_draws_are_new_and_not_reselected(self):
        row = run_campaign(self.small_plan(), CASES[3], "compass-search", 91000, self.root / "noise")
        with RunStore(self.root / "noise") as store:
            state = store.load()
        validation = [o for o in state["observations"] if o["attempt"] > 8]
        search = [o for o in state["observations"] if o["attempt"] <= 8]
        self.assertTrue(all(o["point"] == row["candidate"] for o in validation))
        self.assertTrue({o["provenance"]["noise_seed"] for o in validation}.isdisjoint(
                        {o["provenance"]["noise_seed"] for o in search}))

    def test_penalty_score_never_replaces_raw_measurements(self):
        state = new_state(RunConfig(benchmark="snar", planner="compass-search", target=6000))
        point = dict(tau=1.25, equiv_pldn=3.0, conc_dfnb=0.3, temperature=75.0)
        observations = [{"point": point, "result": {"sty": 7000.0, "e_factor": 19.0}},
                        {"point": point, "result": {"sty": 7100.0, "e_factor": 21.0}}]
        frozen = copy.deepcopy(observations)
        metrics = replication_metrics(observations, state, 2)
        self.assertEqual(metrics["penalized_validation_score"], 0.0)
        self.assertEqual(metrics["validation_mean_sty"], 7050.0)
        self.assertEqual(metrics["validation_feasible_fraction"], 0.5)
        self.assertEqual(observations, frozen)

    def test_full_small_study_retains_every_case_and_is_offline(self):
        plan = self.small_plan()
        with patch("socket.socket", side_effect=AssertionError("No network")):
            result = run_study(plan, self.root / "study")
        self.assertEqual(result["campaign_count"], 10)
        self.assertEqual(result["allocated_attempts"], 100)
        self.assertTrue(result["runtime_sources_unchanged"])
        self.assertEqual(result["campaign_errors"], 0)
        self.assertEqual(result["paid_model_calls"], 0)
        impossible = [r for r in result["runs"] if r["case"] == "unattainable-noise0"]
        self.assertTrue(all(not r["all_validation_readings_reach_target"] for r in impossible))
        with self.assertRaises(ValueError):
            run_study(plan, self.root / "study")


if __name__ == "__main__":
    unittest.main()
