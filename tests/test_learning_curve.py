"""Learning-curve extraction and SVG rendering from recorded campaign logs."""

import json
import tempfile
import unittest
from pathlib import Path

from labloop.learning_curve import (best_series_from_snapshot, best_series_from_state,
                                    load_series, render_svg)
from labloop.engine import RunConfig, new_state

ROOT = Path(__file__).resolve().parents[1]


def _state_with_observations():
    state = new_state(RunConfig(seed=7, experiment_budget=12, target=6000.0,
                                planner="compass-search", scenario="clean", benchmark="snar",
                                noise_level_percent=0.0, max_e_factor=20.0, stop_on_target=False))
    readings = [(1, 5000.0, 8.0), (2, 4000.0, 8.0), (4, 9000.0, 8.0), (5, 99999.0, 25.0)]
    for attempt, sty, e_factor in readings:
        state["observations"].append(
            {"attempt": attempt, "point": {"tau": 0.5, "equiv_pldn": 1.4, "conc_dfnb": 0.5,
                                           "temperature": 90.0},
             "result": {"sty": sty, "e_factor": e_factor}, "result_kind": "simulated",
             "flags": [], "provenance": {}, "regime": state["constraints"], "planner_kind": "explore"})
    state["attempts"] = 5
    return state


class SeriesTests(unittest.TestCase):
    def test_state_series_is_best_feasible_so_far(self):
        points = best_series_from_state(_state_with_observations())
        # Attempt 3 produced no measurement; attempt 5 is infeasible (e_factor 25 > 20).
        self.assertEqual(points, [(1, 5000.0), (2, 5000.0), (3, 5000.0), (4, 9000.0), (5, 9000.0)])

    def test_snapshot_series_uses_recorded_feasibility(self):
        payload = {"campaign": {"attempts": 3},
                   "summary": {"objective": {"name": "sty", "unit": "kg m^-3 h^-1",
                                             "direction": "maximize"}},
                   "observations": [
                       {"attempt": 1, "result": {"sty": 100.0}, "feasible_now": True},
                       {"attempt": 2, "result": {"sty": 500.0}, "feasible_now": False},
                       {"attempt": 3, "result": {"sty": 300.0}, "feasible_now": True}]}
        self.assertEqual(best_series_from_snapshot(payload), [(1, 100.0), (2, 100.0), (3, 300.0)])

    def test_recorded_muse_campaign_ends_at_the_verified_best(self):
        points, item = load_series(ROOT / "docs" / "dashboard-fixtures" / "muse-final-recovery.json")
        self.assertEqual(item["name"], "sty")
        self.assertEqual(points[-1][0], 12)
        self.assertAlmostEqual(points[-1][1], 11429.214710172599, places=6)
        values = [value for _, value in points]
        self.assertEqual(values, sorted(values))

    def test_load_series_rejects_unknown_shapes(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "x.json"
            path.write_text(json.dumps({"hello": "world"}), encoding="utf-8")
            with self.assertRaises(ValueError):
                load_series(path)


class RenderTests(unittest.TestCase):
    def test_svg_contains_labels_final_values_and_caption(self):
        svg = render_svg([("Muse (LabLoop agent)", [(1, 5000.0), (12, 11429.2147)]),
                          ("Random search", [(1, 4000.0), (12, 6477.2072)])],
                         "Title", "Experiments run (attempts)", "Best feasible sty (kg m^-3 h^-1)",
                         "Simulated results only.")
        self.assertIn("<svg", svg)
        self.assertIn("Muse (LabLoop agent)", svg)
        self.assertIn("11,429.2", svg)
        self.assertIn("6,477.2", svg)
        self.assertIn("Simulated results only.", svg)

    def test_svg_rejects_empty_series(self):
        with self.assertRaises(ValueError):
            render_svg([("Empty", [])], "Title", "x", "y")


if __name__ == "__main__":
    unittest.main()
