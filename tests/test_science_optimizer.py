"""S03: compass-search baseline uses observed evidence only, within current native bounds."""

import copy
import json
import tempfile
import unittest
from unittest import mock

from labloop.science import snar
from labloop.cli import main
from labloop.engine import CONSTRAINT_ATTEMPT, TEMPERATURE_LIMIT, RunConfig, advance, best_observation, new_state
from labloop.storage import RunStore
from labloop.science.domain import validate_point
from labloop.science.optimizer import CompassSearchPlanner
from labloop.science.snar import SnarBenchmark


class CountingBenchmark(SnarBenchmark):
    calls = 0

    def measure(self, point, attempt, seed):
        self.calls += 1
        return super().measure(point, attempt, seed)


def fresh_state(bench, seed=7, budget=30, scenario="clean"):
    return new_state(RunConfig(seed=seed, experiment_budget=budget, scenario=scenario,
                               benchmark="snar", planner="compass-search", target=6000,
                               max_e_factor=bench.max_e_factor, noise_level_percent=bench.noise_level_percent,
                               stop_on_target=False))


def advance_state(state, planner, benchmark, steps):
    with tempfile.TemporaryDirectory() as directory:
        with RunStore(directory) as store:
            store.initialize(state)
            return advance(store, steps, planner, benchmark)


def run(budget=30, scenario="recovery", seed=7, chunks=None):
    bench = CountingBenchmark()
    with tempfile.TemporaryDirectory() as directory:
        with RunStore(directory) as store:
            store.initialize(fresh_state(bench, seed, budget, scenario))
        for steps in chunks or [budget]:
            with RunStore(directory) as store:
                state = advance(store, steps, benchmark=bench)
    return state, bench


def obs(attempt, tau, equiv, conc, temp, sty, e):
    return {"attempt": attempt, "point": {"tau": tau, "equiv_pldn": equiv, "conc_dfnb": conc, "temperature": temp},
            "result": {"sty": sty, "e_factor": e}}


class CompassSearch(unittest.TestCase):
    def test_equal_budget_accounting_and_metered_calls(self):
        state, bench = run(30)
        self.assertEqual(state["attempts"], 30)
        self.assertEqual(len(state["observations"]) + len(state["failures"]) + len(state["rejections"]), 30)
        self.assertEqual(state["status"], "budget_exhausted")
        # The injected outage never reaches the simulator; every other attempt is one metered call.
        self.assertEqual(bench.calls, 29)
        self.assertEqual(len(state["observations"]), 29)

    def test_proposals_stay_in_current_native_bounds(self):
        state, _ = run(40)
        self.assertEqual(state["rejections"], [])
        for o in state["observations"]:
            self.assertEqual(validate_point(o["point"], state["domain"], o["regime"]), "")
            if o["attempt"] >= CONSTRAINT_ATTEMPT:
                self.assertLessEqual(o["point"]["temperature"], 90.0)

    def test_failed_point_retried_once_then_skipped(self):
        state, _ = run(6)
        failed = state["failures"][0]
        retry = next(o for o in state["observations"] if o["attempt"] == failed["attempt"] + 1)
        self.assertEqual(retry["point"], failed["point"])
        self.assertEqual(retry["planner_kind"], "repeat")
        base = fresh_state(SnarBenchmark(), 7, 30, "clean")
        first = CompassSearchPlanner().propose(base).point
        base["failures"] = [{"attempt": 1, "point": first}, {"attempt": 2, "point": first}]
        base["attempts"] = 2
        self.assertNotEqual(CompassSearchPlanner().propose(base).point, first)

    def test_incumbent_outside_changed_bounds_is_ignored(self):
        state = fresh_state(SnarBenchmark(), 7, 30, "clean")
        state["observations"] = [obs(1, 0.5, 2.0, 0.5, 120.0, 9000.0, 11.0), obs(2, 1.25, 3.0, 0.3, 75.0, 2000.0, 17.0)]
        state["attempts"] = 2
        state["constraints"].append(dict(TEMPERATURE_LIMIT))
        p = CompassSearchPlanner().propose(state)
        self.assertLessEqual(p.point["temperature"], 90.0)
        self.assertIn("around attempt 2", p.rationale)

    def test_feasibility_first_ranking(self):
        state = fresh_state(SnarBenchmark(), 7, 30, "clean")
        state["observations"] = [obs(1, 0.5, 2.0, 0.5, 75.0, 9000.0, 40.0), obs(2, 1.0, 2.0, 0.3, 75.0, 100.0, 25.0)]
        state["attempts"] = 2
        self.assertIn("around attempt 2", CompassSearchPlanner().propose(state).rationale)
        state["observations"].append(obs(3, 2.0, 2.0, 0.3, 75.0, 50.0, 19.0))
        state["attempts"] = 3
        self.assertIn("around attempt 3", CompassSearchPlanner().propose(state).rationale)

    def test_resume_is_deterministic(self):
        whole, _ = run(30)
        split, _ = run(30, chunks=[7, 11, 12])
        self.assertEqual(whole["observations"], split["observations"])
        self.assertEqual(whole["failures"], split["failures"])

    def test_propose_is_pure_and_never_calls_the_simulator(self):
        state, _ = run(15)
        frozen = json.dumps(state, sort_keys=True)
        with mock.patch.object(snar, "integrate", side_effect=AssertionError("simulator called")), \
                mock.patch.object(SnarBenchmark, "measure", side_effect=AssertionError("simulator called")):
            a = CompassSearchPlanner().propose(state)
            b = CompassSearchPlanner().propose(copy.deepcopy(state))
        self.assertEqual(a, b)
        self.assertEqual(json.dumps(state, sort_keys=True), frozen)

    def test_no_duplicate_points_over_long_run(self):
        state, _ = run(200, scenario="clean")
        keys = [tuple(sorted(o["point"].items())) for o in state["observations"]]
        self.assertEqual(len(keys), len(set(keys)))

    def test_restarts_after_all_steps_are_exhausted(self):
        bench = SnarBenchmark()
        state = fresh_state(bench, 7, 60, "clean")
        units = {control["name"]: control["unit"] for control in state["domain"]["controls"]}
        for name, value in (("tau", 1.0), ("equiv_pldn", 2.0), ("conc_dfnb", 0.3)):  # leave only temperature free
            state["constraints"] += [{"name": name, "op": op, "value": value, "unit": units[name], "source": "test"}
                                     for op in ("<=", ">=")]
        state = advance_state(state, CompassSearchPlanner(), bench, 60)
        kinds = [o["planner_kind"] for o in state["observations"]]
        self.assertIn("explore", kinds[1:])
        temps = [o["point"]["temperature"] for o in state["observations"]]
        self.assertEqual(len(temps), len(set(temps)))

    def test_improves_on_its_starting_point(self):
        state, _ = run(30, scenario="clean")
        best = best_observation(state)
        self.assertGreater(best["result"]["sty"], state["observations"][0]["result"]["sty"])
        self.assertLessEqual(best["result"]["e_factor"], 20.0)

    def test_integrated_cli_runs(self):
        with tempfile.TemporaryDirectory() as directory, mock.patch("builtins.print") as out:
            self.assertEqual(main(["run", "--run-dir", directory, "--benchmark", "snar",
                                   "--budget", "8", "--seed", "3", "--fixed-budget"]), 0)
        self.assertIn("summit.snar (simulated)", out.call_args_list[0][0][0])


if __name__ == "__main__":
    unittest.main()
