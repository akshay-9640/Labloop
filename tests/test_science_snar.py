"""S02: the SnAr port against the independent RK4 reference and measured upstream values."""

import json
import math
import random
import unittest
from pathlib import Path
from unittest import mock

from labloop.benchmarks import ExperimentFailure
from labloop.science import snar
from labloop.science.snar import SnarBenchmark
from test_science_reference import REFERENCE, snar as reference_snar

NAMES = ("tau", "equiv_pldn", "conc_dfnb", "temperature")
CROSSCHECK = Path(__file__).resolve().parents[1] / "docs" / "verification" / "snar-source-crosscheck.json"


def point(values):
    return dict(zip(NAMES, values))


def interior_points(n=32, seed=20261026):
    rng = random.Random(seed)
    bounds = [(c["lower"], c["upper"]) for c in SnarBenchmark().domain()["controls"]]
    return [tuple(lo + (0.02 + 0.96 * rng.random()) * (hi - lo) for lo, hi in bounds) for _ in range(n)]


def rel(a, b):
    return abs(a - b) / abs(b)


class AgreementWithReferences(unittest.TestCase):
    def test_measured_upstream_cases(self):
        # Upstream used solve_ivp defaults (rtol 1e-3); observed gap is below 5e-4.
        cases = json.loads(CROSSCHECK.read_text())["cases"]
        self.assertEqual(len(cases), 6)
        for case in cases:
            got = SnarBenchmark().measure(case["point"], 1, 7)["result"]
            for k in ("sty", "e_factor"):
                self.assertLess(rel(got[k], case["upstream_equation_result"][k]), 1e-3, case["name"])
                self.assertLess(rel(got[k], case["independent_rk4_result"][k]), 1e-6, case["name"])

    def test_reference_table(self):
        for name, (x, (sty, e)) in REFERENCE.items():
            got = SnarBenchmark().measure(point(x), 1, 7)["result"]
            self.assertLess(rel(got["sty"], sty), 1e-5, name)
            self.assertLess(rel(got["e_factor"], e), 1e-5, name)

    def test_32_seeded_interior_points_match_independent_rk4(self):
        points = interior_points()
        self.assertEqual(len(set(points)), 32)
        for x in points:
            got = SnarBenchmark().measure(point(x), 1, 7)["result"]
            sty, e, _ = reference_snar(*x)
            self.assertLess(rel(got["sty"], sty), 1e-6, x)
            self.assertLess(rel(got["e_factor"], e), 1e-6, x)


class SolverChecks(unittest.TestCase):
    def test_tolerance_convergence(self):
        for tau, equiv, conc, temp in interior_points(8, seed=11):
            c0, k = [conc, equiv * conc, 0, 0, 0], snar.rate_constants(temp)
            loose, tight = snar.integrate(c0, k, tau, rtol=1e-6, atol=1e-10), snar.integrate(c0, k, tau)
            self.assertLess(rel(loose[2], tight[2]), 1e-5)

    def test_mass_balances_at_interior_points(self):
        for tau, equiv, conc, temp in interior_points():
            c = snar.integrate([conc, equiv * conc, 0, 0, 0], snar.rate_constants(temp), tau)
            self.assertLess(abs((c[0] + c[2] + c[3] + c[4]) / conc - 1), 1e-9)
            self.assertLess(abs((c[1] + c[2] + c[3] + 2 * c[4]) / (equiv * conc) - 1), 1e-9)
            self.assertGreaterEqual(min(c), 0.0)

    def test_step_limit_is_an_experiment_failure(self):
        with self.assertRaises(ExperimentFailure):
            snar.integrate([0.5, 2.5, 0, 0, 0], snar.rate_constants(120), 2.0, max_steps=3)

    def test_mass_balance_violation_is_an_experiment_failure(self):
        with mock.patch.object(snar, "integrate", return_value=[0.1, 0.1, 0.1, 0.1, 0.1]):
            with self.assertRaises(ExperimentFailure):
                SnarBenchmark().measure(point(REFERENCE["center"][0]), 1, 7)


class Envelope(unittest.TestCase):
    def test_shape_and_provenance(self):
        env = SnarBenchmark().measure(point(REFERENCE["short_hot_rich"][0]), 4, 7)
        self.assertEqual(set(env), {"result", "result_kind", "flags", "provenance"})
        self.assertEqual(set(env["result"]), {"sty", "e_factor"})
        self.assertEqual(env["result_kind"], "simulated")
        self.assertEqual(env["flags"], [])
        prov = env["provenance"]
        self.assertEqual(prov["upstream_project"], "summit")
        self.assertEqual(prov["source_commit"], "1de682d05e97adcfb96cd8376e876cef2d6160d3")
        self.assertEqual(prov["adapter_version"], "0.1.0")
        self.assertEqual((prov["noise_level_percent"], prov["noise_seed"]), (0.0, None))
        self.assertIn("dopri5", prov["solver"])
        self.assertTrue(all(math.isfinite(v) for v in env["result"].values()))
        json.dumps(env, allow_nan=False)

    def test_e_factor_above_summit_declared_500_is_valid(self):
        env = SnarBenchmark().measure(point(REFERENCE["upper_corner"][0]), 1, 7)
        self.assertGreater(env["result"]["e_factor"], 500)
        self.assertEqual(env["flags"], [])

    def test_deterministic_without_noise(self):
        x = point(REFERENCE["center"][0])
        self.assertEqual(SnarBenchmark().measure(x, 1, 7), SnarBenchmark().measure(x, 9, 3))

    def test_clipping_flags(self):
        sty, e, flags = snar.objectives([0.1, 0.1, 0.0, 0.0, 0.0], 1.0)
        self.assertEqual((sty, e), (1e-6, 1000.0))
        self.assertEqual(flags, ["sty_floored_at_1e-6", "product_near_zero_e_factor_set_1000"])
        sty, e, flags = snar.objectives([0.1, 0.1, 1e-6, 0.0, 0.0], 1.0)
        self.assertEqual(e, 1000.0)
        self.assertEqual(flags, ["e_factor_capped_at_1000"])


class Noise(unittest.TestCase):
    def test_seeded_reproducible_and_private(self):
        x = point(REFERENCE["center"][0])
        before = random.getstate()
        a = SnarBenchmark(noise_level_percent=2).measure(x, 5, 7)
        self.assertEqual(random.getstate(), before)
        self.assertEqual(a, SnarBenchmark(noise_level_percent=2).measure(x, 5, 7))
        self.assertNotEqual(a["result"], SnarBenchmark(noise_level_percent=2).measure(x, 6, 7)["result"])
        self.assertEqual(a["provenance"]["noise_seed"], 7 * 1000003 + 5)
        clean = SnarBenchmark().measure(x, 5, 7)["result"]
        self.assertNotEqual(a["result"], clean)
        self.assertLess(rel(a["result"]["sty"], clean["sty"]), 0.1)
        self.assertNotIn("noiseless", json.dumps(a))


class Validation(unittest.TestCase):
    def test_rejects_bad_points_before_integration(self):
        good = point(REFERENCE["center"][0])
        bad = [dict(good, extra=1.0), {k: v for k, v in good.items() if k != "tau"},
               dict(good, tau=True), dict(good, tau=float("nan")), dict(good, temperature=float("inf")),
               dict(good, tau="1.0"), dict(good, tau=0.49), dict(good, temperature=120.0001), "not a dict"]
        with mock.patch.object(snar, "integrate", side_effect=AssertionError("integrated")):
            for p in bad:
                with self.assertRaises(ValueError, msg=repr(p)):
                    SnarBenchmark().measure(p, 1, 7)

    def test_constructor_validation(self):
        for kwargs in ({"noise_level_percent": -1}, {"max_e_factor": float("nan")}, {"noise_level_percent": True}):
            with self.assertRaises(ValueError):
                SnarBenchmark(**kwargs)

    def test_domain_descriptor(self):
        bench = SnarBenchmark(max_e_factor=25)
        d = bench.domain()
        self.assertEqual(d["schema"], "labloop.domain/0.1")
        self.assertEqual(d["benchmark"]["kind"], "simulated")
        self.assertNotIn("provider_version", d["benchmark"])
        self.assertIn("LabLoop port", d["benchmark"]["implementation"])
        self.assertEqual([c["name"] for c in d["controls"]], list(NAMES))
        self.assertEqual(d["constraints"][0]["value"], 25.0)
        d["controls"][0]["upper"] = 99
        self.assertEqual(bench.domain()["controls"][0]["upper"], 2.0)


if __name__ == "__main__":
    unittest.main()
