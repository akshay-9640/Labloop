"""SnAr flow-reactor simulator: a LabLoop standard-library port of Summit's SnAr model.

Results are `simulated`: one published kinetic model, not physical measurements.

Ported equations: summit/benchmarks/snar.py at commit
1de682d05e97adcfb96cd8376e876cef2d6160d3 (https://github.com/sustainable-processes/summit),
kinetics from C. A. Hone et al., React. Chem. Eng., 2017, 2, 103-108, DOI 10.1039/C6RE00109B.
Model constants are kept as upstream, including the 273.71 Kelvin offset.

Differences from upstream (see docs/SCIENCE.md and docs/handoffs/CLAUDE.md):
- Solver: adaptive Dormand-Prince 5(4) written here, rtol 1e-9 / atol 1e-13, instead of
  scipy solve_ivp RK45 defaults (rtol 1e-3). Upstream values differ by up to about 5e-4 relative.
- Upstream zeroes reactant concentrations below 1e-6 of inlet inside the rate function
  by mutating the solver state; this port does not. Negative round-off is clipped to 0.
- Optional noise is seeded per (seed, attempt) with a private RNG; upstream is unseeded.

Upstream license (MIT), retained as required:

Copyright 2020 Kobi Felton, Jan Rittig, Alexei Lapkin

Permission is hereby granted, free of charge, to any person obtaining a copy of this
software and associated documentation files (the "Software"), to deal in the Software
without restriction, including without limitation the rights to use, copy, modify, merge,
publish, distribute, sublicense, and/or sell copies of the Software, and to permit persons
to whom the Software is furnished to do so, subject to the following conditions:

The above copyright notice and this permission notice shall be included in all copies or
substantial portions of the Software.

THE SOFTWARE IS PROVIDED "AS IS", WITHOUT WARRANTY OF ANY KIND, EXPRESS OR IMPLIED,
INCLUDING BUT NOT LIMITED TO THE WARRANTIES OF MERCHANTABILITY, FITNESS FOR A PARTICULAR
PURPOSE AND NONINFRINGEMENT. IN NO EVENT SHALL THE AUTHORS OR COPYRIGHT HOLDERS BE LIABLE
FOR ANY CLAIM, DAMAGES OR OTHER LIABILITY, WHETHER IN AN ACTION OF CONTRACT, TORT OR
OTHERWISE, ARISING FROM, OUT OF OR IN CONNECTION WITH THE SOFTWARE OR THE USE OR OTHER
DEALINGS IN THE SOFTWARE.
"""

import copy
import math
import random

from ..benchmarks import ExperimentFailure
from .domain import SCHEMA, validate_point

ADAPTER_VERSION = "0.1.0"
SOURCE_COMMIT = "1de682d05e97adcfb96cd8376e876cef2d6160d3"
RTOL, ATOL, MAX_STEPS = 1e-9, 1e-13, 20000
SOLVER = "labloop-dopri5-stdlib rtol=1e-9 atol=1e-13"

M = (159.09, 71.12, 210.21, 210.21, 261.33)  # g/mol: DFNB, pyrrolidine, ortho (product), para, bis
KINETICS = ((57.9, 33.3), (2.70, 35.3), (0.865, 38.9), (1.63, 44.8))  # k_ref 1e-2 /M/s at 90 C, Ea kJ/mol
VOLUME_ML, RHO_ETHANOL = 5.0, 0.789
STY_FLOOR, E_FACTOR_CAP, PRODUCT_ZERO = 1e-6, 1e3, 1e-8  # upstream rules; 1e-8 = np.isclose atol

_DOMAIN = {
    "schema": SCHEMA,
    "benchmark": {
        "id": "summit.snar", "kind": "simulated",
        "implementation": "labloop.science.snar (LabLoop port; Summit is not installed or called)",
        "adapter_version": ADAPTER_VERSION,
        "upstream_project": "summit", "upstream_file": "summit/benchmarks/snar.py",
        "source_commit": SOURCE_COMMIT, "license": "MIT", "notice": "labloop/science/snar.py docstring",
        "citations": ["10.1039/C6RE00109B", "10.1002/cmtd.202000051"],
    },
    "controls": [
        {"name": "tau", "unit": "min", "lower": 0.5, "upper": 2.0, "description": "residence time"},
        {"name": "equiv_pldn", "unit": "mol/mol", "lower": 1.0, "upper": 5.0,
         "description": "pyrrolidine equivalents relative to DFNB"},
        {"name": "conc_dfnb", "unit": "mol/L", "lower": 0.1, "upper": 0.5,
         "description": "DFNB concentration at reactor inlet"},
        {"name": "temperature", "unit": "degC", "lower": 30.0, "upper": 120.0,
         "description": "reactor temperature"},
    ],
    "objectives": [
        {"name": "sty", "unit": "kg m^-3 h^-1", "direction": "maximize", "sentinel": STY_FLOOR},
        {"name": "e_factor", "unit": "kg/kg", "direction": "minimize", "sentinel": E_FACTOR_CAP},
    ],
    "primary_objective": "sty",
}


def _rates(c, k):
    a, b, p, q, _ = c
    r1, r2, r3, r4 = k[0] * a * b, k[1] * a * b, k[2] * b * p, k[3] * b * q
    return (-r1 - r2, -r1 - r2 - r3 - r4, r1 - r3, r2 - r4, r3 + r4)


# Dormand-Prince 5(4) tableau.
_A = ((), (1 / 5,), (3 / 40, 9 / 40), (44 / 45, -56 / 15, 32 / 9),
      (19372 / 6561, -25360 / 2187, 64448 / 6561, -212 / 729),
      (9017 / 3168, -355 / 33, 46732 / 5247, 49 / 176, -5103 / 18656),
      (35 / 384, 0, 500 / 1113, 125 / 192, -2187 / 6784, 11 / 84))
_B5 = _A[6] + (0,)
_B4 = (5179 / 57600, 0, 7571 / 16695, 393 / 640, -92097 / 339200, 187 / 2100, 1 / 40)


def integrate(c0, k, t_end, rtol=RTOL, atol=ATOL, max_steps=MAX_STEPS):
    """Adaptive DOPRI5 from 0 to t_end. Raises ExperimentFailure if it does not finish."""
    y, t, h = list(c0), 0.0, t_end / 100
    for _ in range(max_steps):
        h = min(h, t_end - t)
        stages = []
        for row in _A:
            yi = [y[j] + h * sum(a * s[j] for a, s in zip(row, stages)) for j in range(5)]
            stages.append(_rates(yi, k))
        y5 = yi  # the 7th stage input equals the 5th-order solution (FSAL property)
        err = max(abs(h * sum((b5 - b4) * s[j] for b5, b4, s in zip(_B5, _B4, stages)))
                  / (atol + rtol * max(abs(y[j]), abs(y5[j]))) for j in range(5))
        if err <= 1.0:
            t, y = t + h, y5
            if t >= t_end * (1 - 1e-15):
                return [max(0.0, v) for v in y]
        h *= min(5.0, max(0.2, 0.9 * (err or 1e-10) ** -0.2))
    raise ExperimentFailure("ODE solver did not reach the residence time within %d steps." % max_steps)


def rate_constants(temperature):
    """M^-1 min^-1. 0.6 converts 1e-2 M^-1 s^-1; 273.71 is upstream's offset (not 273.15)."""
    t, t_ref = temperature + 273.71, 90 + 273.71
    return [0.6 * kr * math.exp(-ea / 8.314e-3 * (1 / t - 1 / t_ref)) for kr, ea in KINETICS]


def objectives(c, tau):
    """Upstream STY and E-factor from outlet concentrations (mol/L), with clipping flags."""
    flags = []
    q_tot = VOLUME_ML / tau  # mL/min
    sty = 60 * M[2] * c[2] / tau  # kg m^-3 h^-1
    if sty < STY_FLOOR:
        sty = STY_FLOOR
        flags.append("sty_floored_at_1e-6")
    if c[2] <= PRODUCT_ZERO:
        e_factor = E_FACTOR_CAP
        flags.append("product_near_zero_e_factor_set_1000")
    else:
        waste = q_tot * RHO_ETHANOL + 1e-3 * q_tot * sum(M[i] * c[i] for i in (0, 1, 3, 4))
        e_factor = waste / (1e-3 * M[2] * c[2] * q_tot)
        if e_factor > E_FACTOR_CAP:
            e_factor = E_FACTOR_CAP
            flags.append("e_factor_capped_at_1000")
    return sty, e_factor, flags


class SnarBenchmark:
    name = "summit-snar-port-v0.1.0"

    def __init__(self, noise_level_percent=0.0, max_e_factor=20.0):
        for v in (noise_level_percent, max_e_factor):
            if isinstance(v, bool) or not isinstance(v, (int, float)) or not math.isfinite(v) or v < 0:
                raise ValueError("noise_level_percent and max_e_factor must be finite and >= 0.")
        self.noise_level_percent = float(noise_level_percent)
        self.max_e_factor = float(max_e_factor)

    def domain(self):
        """A fresh copy of the domain descriptor with this instance's initial constraints."""
        d = copy.deepcopy(_DOMAIN)
        d["constraints"] = [{"name": "e_factor", "op": "<=", "value": self.max_e_factor, "unit": "kg/kg",
                             "source": "scenario (illustrative demo limit, not a customer requirement)"}]
        d["noise"] = {"model": "multiplicative_gaussian_on_outlet_concentrations",
                      "level_percent": self.noise_level_percent,
                      "seeded_by": "labloop: seed * 1000003 + attempt, private random.Random"}
        return d

    def measure(self, point, attempt, seed):
        error = validate_point(point, _DOMAIN)  # full native domain; runtime constraints are the engine's job
        if error:
            raise ValueError(error)
        tau, equiv, conc, temp = (float(point[n]) for n in ("tau", "equiv_pldn", "conc_dfnb", "temperature"))
        c = integrate([conc, equiv * conc, 0.0, 0.0, 0.0], rate_constants(temp), tau)
        ring = (c[0] + c[2] + c[3] + c[4]) / conc - 1
        amine = (c[1] + c[2] + c[3] + 2 * c[4]) / (equiv * conc) - 1
        if max(abs(ring), abs(amine)) > 1e-6:
            raise ExperimentFailure("Mass balance check failed (%.2e, %.2e); no measurement." % (ring, amine))
        flags, noise_seed = [], None
        if self.noise_level_percent > 0:
            noise_seed = seed * 1000003 + attempt
            rng = random.Random(noise_seed)
            c = [v * (1 + rng.gauss(0.0, self.noise_level_percent / 100)) for v in c]
            if min(c) < 0:
                flags.append("noise_negative_concentration_clipped_to_0")
                c = [max(0.0, v) for v in c]
        sty, e_factor, clip_flags = objectives(c, tau)
        return {"result": {"sty": sty, "e_factor": e_factor}, "result_kind": "simulated",
                "flags": flags + clip_flags,
                "provenance": {"upstream_project": "summit", "source_commit": SOURCE_COMMIT,
                               "adapter_version": ADAPTER_VERSION, "solver": SOLVER,
                               "noise_level_percent": self.noise_level_percent, "noise_seed": noise_seed}}
