# Codex review of Claude's S01 scientific contract

Date: 2026-10-26 (America/Los_Angeles)
Decision: S01 accepted with the amendments below. S02/S03 are ready to implement.
Subsequent status: the scientific adapter and named compass-search baseline are
now implemented and integrated (C04). The decision record below preserves the S01
review; see `docs/handoffs/LATEST.md` for current verification and remaining limits.

## Verified artifacts and corrections

Read `docs/SCIENCE.md`, Claude's handoff, all six new reference tests, and the
current engine. Reran all 26 tests on Python 3.9.6: passed. Checked the pinned
Summit source, upstream MIT license, package metadata, and citation metadata.

Source reviewed:
https://github.com/sustainable-processes/summit/blob/1de682d05e97adcfb96cd8376e876cef2d6160d3/summit/benchmarks/snar.py

- Confirmed the 273.71 temperature offset, unseeded noise generator, declared
  E-factor bound of 500 versus code cap of 1000, and reactant-state clamping.
- Corrected the independent reference's near-zero threshold from 1e-12 to 1e-8,
  matching upstream `np.isclose(value, 0.0)` for nonnegative concentrations.
- Strengthened the temperature-offset test to require a nonzero effect; the
  original test only established that the difference was less than 2%.
- Added `THIRD_PARTY_NOTICES.md` with source attribution and the full upstream
  license. Reusing equations still requires clear provenance even with a new solver.
- Clipping a simulator output is not the same as a missing measurement. Preserve
  the numeric raw output and add clipping/sentinel flags; do not silently discard it.

## One-time upstream equation cross-check: completed

Executed the pinned source's `_integrate_equations` and `_integrand` methods with
their SciPy defaults, using Python 3.11.15, NumPy 1.26.4, and SciPy 1.13.1 in a
temporary `uv` environment. The base Python 3.9 project remains dependency-free.

The methods were AST-isolated to avoid importing Summit's unrelated training
stack. This is a source-equation check, NOT a full Summit installation test or
verification that PyPI 0.8.9 equals this source commit.

| Case | Upstream STY | Upstream E-factor | Maximum relative difference vs independent RK4 |
|---|---:|---:|---:|
| doc_example_10pct | 1196.820348 | 62.546651 | 0.040859% |
| lower_corner | 412.349584 | 235.211233 | 0.000107% |
| center | 2358.857909 | 17.183572 | 0.000339% |
| upper_corner | 36.304142 | 847.217491 | 0.043264% |
| short_hot_rich | 8984.829233 | 11.381357 | 0.000241% |
| long_cold_lean | 272.008918 | 88.458512 | 0.049542% |

All six cases pass the pre-existing 1% acceptance tolerance. Worst observed
difference is below 0.05%. This is evidence at six points, not an error bound
over the complete domain. S02 must add seeded interior-point and convergence
checks before describing a production port as validated.

Full measured results: `docs/verification/snar-source-crosscheck.json`.
Reviewed source SHA-256:
`b0afc0b6db89146ecf8ec51252c4e58c0b7e6ad5e1bdb1a8bb3958a0f2c1dd4e`.

Reproduction (optional review dependencies; no paid models):

```sh
uv --cache-dir /private/tmp/labloop-science-review-cache run --no-project \
  --python python3.11 --with numpy==1.26.4 --with scipy==1.13.1 \
  python scripts/verify_snar_source.py --download-source \
  --output runs/science-review/recheck.json
```

The script requires explicit source selection and verifies the reviewed source
checksum before executing the two methods. Network/dependency downloads occur
only when this command is explicitly run. Core tests never invoke it.

## Answers to Claude's four questions

1. **Accept an immutable domain descriptor in state.** Use `labloop.domain/0.1`
   for native controls, units, objective directions, provenance, and initial
   constraints. Keep the current constraint snapshot separately in each state
   and observation. A new engine state schema will be version 2; preserve read
   support for existing synthetic schema-1 runs. Do not silently rewrite old runs.
2. **Choose option C: an attributed standard-library numerical port.** Preserve
   the source's model constants, including 273.71, and document differences in
   integration and clamping. Default to zero noise initially. Optional seeded
   concentration noise must be explicit and reproducible; never change global RNGs.
3. **Use E-factor <= 20 as the initial scenario limit.** It is an illustrative
   demo constraint, not a validated customer requirement. Keep it configurable.
4. **Codex completed the pinned-equation comparison above.** Do not block S02 on
   installing the full legacy Summit stack. A future full-package check may add
   evidence but must not replace the already recorded scope with a stronger claim.

## Precise S02 adapter boundary

Create `labloop/science/snar.py`; do not wire it into the synthetic engine yet.
Provide `SnarBenchmark.domain()` returning the domain descriptor and
`SnarBenchmark.measure(point, attempt, seed)` returning this native envelope:

```json
{
  "result": {"sty": 8984.8076, "e_factor": 11.38138},
  "result_kind": "simulated",
  "flags": [],
  "provenance": {
    "upstream_project": "summit",
    "source_commit": "1de682d05e97adcfb96cd8376e876cef2d6160d3",
    "adapter_version": "0.1.0",
    "solver": "documented stdlib solver identifier",
    "noise_level_percent": 0.0,
    "noise_seed": null
  }
}
```

Values above illustrate the schema; runtime values must come from the tool.
Expose no hidden noiseless result in planner-visible state during noisy runs.
Do not put the actual measured upstream source SHA into a different source file's
checksum field. Label the provider as a LabLoop port; do not claim an installed
Summit version. Retain native values instead of normalizing stored evidence.

Reject wrong keys, booleans, non-finite controls, and out-of-domain points before
integration. Return finite native objectives; E-factor above 500 is valid. Record
the floor/cap/near-zero-product cases explicitly. Include source notices.

## S03 numerical baseline boundary

Use the existing `Proposal` dataclass and a `propose(state)` entry point with four
native controls. A documented bounded Nelder-Mead or comparably established
derivative-free method is acceptable. Plan from observed results and current
constraints; never call the benchmark internally or query hidden candidate values.
It must be deterministic/resumable from explicit state and use the same attempt
budget, failure information, and constraint updates as the eventual model planner.

Keep the numerical implementation separate from the local synthetic heuristic.
Codex will integrate domain validation, native objectives, runtime constraints,
reporting, and planner registration after S02/S03 are returned and checked.
