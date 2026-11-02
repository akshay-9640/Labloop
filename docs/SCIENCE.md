# Scientific contract: Summit SnAr benchmark (S01, draft for review)

Author: Claude (Opus 5.5), 2026-10-26. Reviewed by Codex on 2026-10-26.
Status: S01 accepted with amendments in `SCIENCE_REVIEW.md`; S02/S03 subsequently
implemented and integrated by Codex. The runtime contract is in
`labloop/science/snar.py`, `labloop/domains.py`, and the common engine. Design
proposals below retain the original review history; see README for current CLI usage.

## 1. What was inspected

| Item | Value |
|---|---|
| Repository | https://github.com/sustainable-processes/summit |
| `main` commit inspected | `1de682d05e97adcfb96cd8376e876cef2d6160d3` (committed 2024-07-27) |
| Latest PyPI release | `summit==0.8.9` (`requires_python >=3.8,<3.11`) |
| Files read | `summit/benchmarks/snar.py`, `summit/experiment.py`, `pyproject.toml`, `LICENSE`, `README.md` |
| Docs page | https://gosummit.readthedocs.io/en/latest/experiments_benchmarks/implemented_benchmarks.html |
| Kinetics source | C. A. Hone et al., React. Chem. Eng., 2017, 2, 103-108, DOI 10.1039/C6RE00109B |

Not verified: that the PyPI 0.8.9 sdist contains the same `snar.py` as the commit above.
Summit itself has NOT been installed or executed (see section 9).

## 2. Process modeled

Nucleophilic aromatic substitution of 2,4-difluoronitrobenzene (DFNB, 1) with
pyrrolidine (2) in ethanol in a 5 mL plug flow reactor. Four second-order reactions
(Hone et al.): 1+2 to ortho product (desired, 3), 1+2 to para product (4), and each
of these + 2 to the bis-substituted product (5). Summit integrates the five species
ODEs with `scipy.integrate.solve_ivp` over residence time and computes objectives
from outlet concentrations. This is a **mechanistic simulator**, label `simulated`.
It is neither physical data nor an emulator trained on data.

## 3. Native controls

| Name | Unit | Lower | Upper | Meaning |
|---|---|---|---|---|
| `tau` | min | 0.5 | 2.0 | residence time |
| `equiv_pldn` | mol/mol (equivalents) | 1.0 | 5.0 | pyrrolidine relative to DFNB |
| `conc_dfnb` | mol/L | 0.1 | 0.5 | DFNB at reactor inlet after mixing |
| `temperature` | degC | 30 | 120 | reactor temperature |

All four are continuous. Summit's `run_experiments` does not reject out-of-bounds
inputs, so LabLoop must validate bounds itself before calling it.

Fixed hidden constants in Summit: reactor volume 5 mL, DFNB reservoir 2.0 M,
pyrrolidine reservoir 4.2 M, ethanol density 0.789 g/mL at 25 degC for all temperatures.
Implied solvent flow fraction `1 - conc_dfnb/2.0 - equiv_pldn*conc_dfnb/4.2` is at
least 0.155 over the whole box (checked by test), so no hidden flow infeasibility.

## 4. Raw objectives

| Name | Unit | Direction | Formula (Summit) | Clipping in code |
|---|---|---|---|---|
| `sty` | kg m^-3 h^-1 | maximize | `60 * M_ortho * C_ortho / tau` | floored at 1e-6 |
| `e_factor` | kg/kg, dimensionless | minimize | (ethanol mass flow + non-product species mass flow) / product mass flow | capped at 1000; set to 1000 if no product |

Facts that matter for validation:

- Summit's domain declares `sty` bounds [0, 13000] and `e_factor` bounds [0, 500].
  The code can return `e_factor` up to 1000. Our independent recomputation gives
  847.6 at the upper corner. **Do not validate measurements against the declared bounds.**
- `sty` has an analytic ceiling of 12612.6 kg m^-3 h^-1 in the noiseless model
  (product concentration cannot exceed inlet DFNB 0.5 M; tau is at least 0.5 min).
  Any noiseless STY target above that is provably unattainable.
- `e_factor = 1000` and `sty = 1e-6` may reflect output clipping or a near-zero
  product case. Preserve the simulator-reported values and record explicit flags;
  distinguish these from an experiment that produced no reading.

## 5. Constraints

Summit SnAr has none besides the box bounds. LabLoop scenarios add constraints in
native units, for example `e_factor <= 20` (waste limit) or `temperature <= 90 degC`
(changed equipment availability). Each constraint carries its unit and its source
(`scenario`, `user`, or `benchmark`) so reports can say why a point is infeasible.

## 6. Noise and reproducibility

- `noise_level` default 0: output is deterministic up to solver tolerance.
- With `noise_level > 0`, Summit multiplies each outlet concentration by
  `1 + N(0, noise_level/100)`, then clips negatives to 0. The docs call this the
  "mean" of the noise; the code uses it as the standard deviation.
- **The noise RNG is `np.random.default_rng()` with no seed.** Noisy Summit runs are
  not reproducible as shipped. Proposal: run Summit with `noise_level=0` and apply
  LabLoop-owned seeded noise keyed by `(seed, attempt)` using the same formula, or
  replace `bench.rng` with a seeded generator per attempt. Either way record the seed.
- Noiseless "true" values must not enter planner-visible state. Since the model is
  deterministic, the evaluator recomputes them at evaluation time instead of storing them.
- Solver: `solve_ivp` defaults (RK45, rtol 1e-3, atol 1e-6). Expect relative error up
  to about 1e-3 against a tightly converged reference. Compare with tolerance 1e-2.

Code-level fidelity notes (preserve, do not silently fix):

1. Kelvin conversion uses `+ 273.71`, not `+ 273.15`, for both T and T_ref. Effect on
   STY in the reference cases is 0.04% to 1.21% (largest at the upper corner). A port must
   reproduce 273.71 to match Summit and document the divergence from the paper.
2. `_integrand` writes into the solver's state array, zeroing reactant concentrations
   below 1e-6 of their inlet value. Effect expected to be negligible; not measured.
3. Comments say "mM" but the values are mol/L. Rate constants are converted from
   1e-2 M^-1 s^-1 to M^-1 min^-1 by the factor 0.6, consistent with tau in minutes.
4. `q_1`, `q_2`, `q_eth` are computed but unused; E-factor treats the whole flow as ethanol.

## 7. Computational cost

Not measured for Summit. Our stdlib RK4 recomputation takes 2 to 80 ms per point on
this Mac (arm64, Python 3.9.6) for 400 to 20000 steps, and agrees with itself to
better than 1e-6 relative at 400 steps for the stiffest reference case. Simulation is
far cheaper than any LLM call, so planner calls, not experiments, dominate cost.

## 8. License and attribution

Summit is MIT licensed: "Copyright 2020 Kobi Felton, Jan Rittig, Alexei Lapkin".
Any vendored or ported code must keep that notice. Cite Hone et al. 2017 for the
kinetics and Felton, Rittig, Lapkin, "Summit: Benchmarking Machine Learning Methods
for Reaction Optimisation", Chemistry-Methods 2021, DOI 10.1002/cmtd.202000051
(Codex subsequently checked citation metadata against the pinned upstream README
and package metadata). No dataset is used by SnAr. See `THIRD_PARTY_NOTICES.md`.

## 9. Independent reference cases

Computed by `tests/test_science_reference.py`: a separately written fixed-step RK4 of
the same equations (Summit's constants, including 273.71), standard library only.
Ring and pyrrolidine mass balances hold to 1e-9 in every case. Step-count convergence
(2000 vs 20000 steps) is better than 3e-10 relative.

| Case | tau | equiv | conc | T degC | STY | E-factor | DFNB conversion |
|---|---|---|---|---|---|---|---|
| doc_example_10pct | 0.65 | 1.4 | 0.14 | 39 | 1197.3009 | 62.52111 | 0.461 |
| lower_corner | 0.5 | 1.0 | 0.1 | 30 | 412.3500 | 235.21098 | 0.170 |
| center | 1.25 | 3.0 | 0.3 | 75 | 2358.8655 | 17.18351 | 1.000 |
| upper_corner | 2.0 | 5.0 | 0.5 | 120 | 36.2884 | 847.58420 | 1.000 |
| short_hot_rich | 0.5 | 2.0 | 0.5 | 120 | 8984.8076 | 11.38138 | 1.000 |
| long_cold_lean | 2.0 | 1.0 | 0.1 | 30 | 272.1420 | 88.41471 | 0.451 |

**Subsequent Codex verification:** all six cases were compared with the pinned
upstream equation methods executed with SciPy's default solver. Maximum observed
relative difference was 0.049542%, passing the pre-existing 1% acceptance tolerance.
See `SCIENCE_REVIEW.md` and `verification/snar-source-crosscheck.json`. Full Summit
package behavior, PyPI/commit equality, and complete-domain error bounds remain
unverified. Claude's original environment limitation is preserved in his handoff.

## 10. Proposed domain schema `labloop.domain/0.1` (for Codex review)

Domain descriptor, stored once per run in `state["domain"]`:

```json
{
  "schema": "labloop.domain/0.1",
  "benchmark": {
    "id": "summit.snar", "kind": "simulated",
    "provider": "summit", "provider_version": "0.8.9",
    "source_commit": "1de682d05e97adcfb96cd8376e876cef2d6160d3",
    "adapter": "labloop.science.snar", "adapter_version": "0.1.0",
    "license": "MIT", "citations": ["10.1039/C6RE00109B"]
  },
  "controls": [
    {"name": "tau", "unit": "min", "lower": 0.5, "upper": 2.0},
    {"name": "equiv_pldn", "unit": "mol/mol", "lower": 1.0, "upper": 5.0},
    {"name": "conc_dfnb", "unit": "mol/L", "lower": 0.1, "upper": 0.5},
    {"name": "temperature", "unit": "degC", "lower": 30.0, "upper": 120.0}
  ],
  "objectives": [
    {"name": "sty", "unit": "kg m^-3 h^-1", "direction": "maximize", "sentinel": 1e-6},
    {"name": "e_factor", "unit": "kg/kg", "direction": "minimize", "sentinel": 1000.0}
  ],
  "primary_objective": "sty",
  "constraints": [
    {"name": "e_factor", "op": "<=", "value": 20.0, "unit": "kg/kg", "source": "scenario"}
  ],
  "noise": {"model": "multiplicative_gaussian_on_concentrations", "level_percent": 0.0, "seeded_by": "labloop"}
}
```

Observation record, superset of today's (`point`, `result`, `regime` keep their meaning):

```json
{"attempt": 4, "point": {"tau": 0.5, "equiv_pldn": 2.0, "conc_dfnb": 0.5, "temperature": 120.0},
 "result": {"sty": 8984.81, "e_factor": 11.381}, "result_kind": "simulated",
 "sentinels": [], "regime": {"...": "constraints in force"},
 "provenance": {"benchmark": "summit.snar", "provider_version": "0.8.9",
                "adapter_version": "0.1.0", "noise_seed": 7004, "wall_ms": 3.1}}
```

Rules:

- Units travel with the domain, not with each value. Values stay native; no
  normalization in stored evidence. A planner may normalize internally with the
  documented map `(x - lower) / (upper - lower)` but must propose native values.
- Synthetic runs get `kind: "synthetic"` with today's two controls, so existing runs
  and tests keep working. A run's `kind` is fixed at creation and shown in reports.
- `max_waste`/`target` in `RunConfig` become native-unit numbers checked against the
  domain (today they are forced into [0, 1]).

Engine places that hardcode the synthetic domain and would need Codex changes:
`benchmarks.validate_point` and `validate_measurement` (exact key sets, [0, 1]),
`benchmarks.feasible` (`waste`), `engine.best_observation` and `observed_target_twice`
(`productivity`), `engine.RunConfig.validate` ([0, 1] bounds), `engine.new_state`
(`max_control_a` constraint, benchmark name), the recovery scenario in `engine.advance`
(`max_control_a = 0.6`), `engine.report` (synthetic disclaimer), and both planners
(`control_a`, `control_b`). Proposed: each becomes a function of `state["domain"]`.

Scenario mapping for SnAr: clean; transient failure (adapter-injected outage, labeled
`injected`); changed constraint (temperature upper bound drops from 120 to 90 degC at a
fixed attempt); unattainable target (STY target above 12612.6, provably out of reach).

Objective formulation: maximize STY subject to `e_factor <= limit`. This is an
epsilon-constraint scalarization chosen to fit the current single-objective engine.
Summit's literature treats SnAr as two-objective (e.g. TSEMO, hypervolume); reporting
hypervolume is a later option and must be named if used.

## 11. Dependency options (decision needed before S02)

Summit 0.8.9 requires Python <3.11, numpy <2, pandas <2, torch <2, botorch 0.8, GPy,
gpyopt, numba 0.55 and llvmlite 0.38. `summit.benchmarks` imports `summit.strategies`,
which imports the ML stack, so even SnAr needs the full install. Install feasibility on
this arm64 Mac is unverified.

| Option | Runtime deps | Fidelity | Recommendation |
|---|---|---|---|
| A. Full `summit==0.8.9` in a separate pinned venv | heavy (torch) | exact | use once to verify B/C |
| B. Attributed port of `snar.py` equations, scipy `solve_ivp` | numpy, scipy | same solver | good if scipy is acceptable |
| C. Attributed port with a stdlib integrator | none | differs by solver error (about 1e-3) | **recommended** for the offline base CLI |

Recommendation: C as the runtime adapter, labeled "port of Summit 0.8.9 SnAr, verified
against Summit at N reference cases", plus an optional A-based cross-check test that
skips when Summit is not installed. This keeps the base CLI dependency-free (AGENTS.md
rule 6) without silently substituting a toy function.

## 12. Limits of a simulator-backed claim

- Results describe one published kinetic model, not a physical reactor. Heat transfer,
  mixing, dispersion, HF by-product handling, solubility, and pressure are not modeled.
- Ethanol density is fixed at 25 degC; E-factor counts all solvent as waste with no recycle.
- An agent that does well here has optimized a 4-input smooth function that takes
  milliseconds to evaluate. That says nothing about wet-lab performance or new chemistry.
- Equal attempted-experiment budgets matter more than wall time, because evaluations are cheap.
- Any LLM advantage must be shown against a numerical optimizer under the same budget
  (S03), across held-out seeds and scenarios, with failures kept in the report.

## 13. Original questions for review (resolved in SCIENCE_REVIEW.md)

1. Accept `labloop.domain/0.1` as drafted, or keep domain data outside `state`?
2. Adapter option C (stdlib port) vs B (scipy)?
3. Default waste limit: proposed `e_factor <= 20` (the center point gives 17.2). Needs a
   decision based on the demo story, not chemistry.
4. Who runs the one-time Summit cross-check (option A), and on which Python?
