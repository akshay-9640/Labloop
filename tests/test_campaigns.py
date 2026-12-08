"""Campaign presets, the safety ceiling, budget accounting and plateau stopping."""

import tempfile
import unittest
from decimal import Decimal

from labloop.campaigns import (SAFETY_CEILING_USD, build_config, campaign_summary,
                               ceiling_check, describe_preset, preset_names)
from labloop.engine import RunConfig, advance, new_state, verified_improvements
from labloop.storage import RunStore


class PresetTests(unittest.TestCase):
    def test_presets_exist_and_build_valid_configs(self):
        self.assertEqual(preset_names(), ["demo-offline", "final-study", "flagship-discovery"])
        for name in preset_names():
            config, steps = build_config(name)
            self.assertGreater(steps, 0)
            self.assertLessEqual(Decimal(str(config.model_budget_usd)), SAFETY_CEILING_USD)

    def test_flagship_is_a_large_campaign_under_the_ceiling(self):
        config, _ = build_config("flagship-discovery")
        self.assertGreaterEqual(config.experiment_budget, 100)
        self.assertGreater(config.model_budget_usd, 10.0)
        self.assertIsNotNone(config.plateau_patience)
        self.assertFalse(config.stop_on_target)

    def test_ceiling_check_rejects_budgets_above_the_ceiling(self):
        config = RunConfig(benchmark="snar", planner="compass-search", model_budget_usd=100.01)
        with self.assertRaises(ValueError):
            ceiling_check(config)

    def test_unknown_preset_and_unknown_override_rejected(self):
        with self.assertRaises(ValueError):
            build_config("nope")
        with self.assertRaises(ValueError):
            build_config("demo-offline", not_a_setting=1)

    def test_explicit_override_wins(self):
        config, _ = build_config("demo-offline", seed=123)
        self.assertEqual(config.seed, 123)

    def test_describe_preset_reports_budgets(self):
        info = describe_preset("flagship-discovery")
        self.assertEqual(info["config"]["experiment_budget"], 300)
        self.assertIn("discovery", info["description"].lower())


def _snar_state(**overrides):
    values = {"seed": 7, "experiment_budget": 20, "target": 6000.0, "planner": "compass-search",
              "scenario": "clean", "benchmark": "snar", "noise_level_percent": 0.0,
              "max_e_factor": 20.0, "stop_on_target": False}
    values.update(overrides)
    return new_state(RunConfig(**values))


def _observation(state, attempt, sty, e_factor=8.0):
    return {"attempt": attempt,
            "point": {"tau": 0.5, "equiv_pldn": 1.4, "conc_dfnb": 0.5, "temperature": 90.0},
            "result": {"sty": sty, "e_factor": e_factor}, "result_kind": "simulated",
            "flags": [], "provenance": {}, "regime": state["constraints"], "planner_kind": "explore"}


class AccountingTests(unittest.TestCase):
    def test_verified_improvements_count_only_new_bests(self):
        state = _snar_state()
        for attempt, sty in ((1, 5000.0), (2, 4000.0), (3, 7000.0), (4, 7000.0), (5, 9000.0)):
            state["observations"].append(_observation(state, attempt, sty))
        self.assertEqual(verified_improvements(state), 3)

    def test_infeasible_readings_do_not_count(self):
        state = _snar_state()
        state["observations"].append(_observation(state, 1, 5000.0))
        state["observations"].append(_observation(state, 2, 99999.0, e_factor=25.0))
        self.assertEqual(verified_improvements(state), 1)

    def test_campaign_summary_reports_cost_per_improvement(self):
        state = _snar_state()
        state["observations"].append(_observation(state, 1, 5000.0))
        state["observations"].append(_observation(state, 2, 9000.0))
        state["attempts"] = 2
        state["model_calls"] = 4
        state["model_cost_usd"] = 0.10
        summary = campaign_summary(state)
        self.assertEqual(summary["verified_improvements"], 2)
        self.assertAlmostEqual(summary["cost_per_verified_improvement_usd"], 0.05)
        self.assertEqual(summary["best_feasible_value"], 9000.0)
        self.assertEqual(summary["experiments_attempted"], 2)


class PlateauTests(unittest.TestCase):
    def test_plateau_stops_a_run_that_stopped_improving(self):
        state = _snar_state(plateau_patience=2)
        state["observations"].append(_observation(state, 1, 1e12))
        state["attempts"] = 1
        state["status"] = "paused"
        with tempfile.TemporaryDirectory() as folder:
            with RunStore(folder) as store:
                store.initialize(state)
                out = advance(store, 10)
        self.assertEqual(out["status"], "plateau_reached")
        self.assertEqual(out["attempts"], 3)

    def test_plateau_patience_must_be_positive(self):
        with self.assertRaises(ValueError):
            RunConfig(plateau_patience=0).validate()


if __name__ == "__main__":
    unittest.main()
