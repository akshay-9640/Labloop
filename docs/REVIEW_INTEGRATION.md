# Claude S05 integration and disposition

Codex checked the delivered review on 2026-10-31 (Eastern). This is a project peer
review, not independent validation: Claude wrote the simulator/baseline, and Codex
integrated the engine. The original E02 frozen plan, results and campaign databases
remain unchanged. New interpretation is explicitly post-hoc.

Reproduction of the new analysis, using the original local E02 run databases:

```sh
python3 scripts/review_e02.py --output runs/my-e02-posthoc-review
```

The checked output is `runs/e02-posthoc-review-v1/`. It made **29 cached noiseless
diagnostic simulator lookups** outside the old experiment budgets, no searches or
model calls. These reference values are never passed to planners. The public
summary is `docs/verification/c15-e02-review-integration.json`.

| Finding | Disposition | Actual check / change |
|---|---|---|
| M1 shared validation noise | Accepted with interpretation qualification | Independently recovered 50 shared product-noise draws; realized mean factor 1.0051488482. Added selected-minus-noiseless and validation-minus-noiseless post-hoc diagnostics. This positive realized block mean is not proof of systematic estimator bias. New comparison separates noise by case and search/validation purpose, paired across policies. |
| M2 effective diversity | Accepted | Decision/outcome hashes across cases: random 20 paths in 50 campaigns; compass 18 in 50. All 60 noiseless campaigns have zero validation standard deviation. Noiseless validation is a determinism check, and the unreachable case is a target-honesty check, not extra performance evidence. |
| M3 path naming | Accepted | Noisy recovery compass has 7 distinct decision paths but 10 evidence records. New reports label the two separately. Old result fields remain untouched. |
| L1 raw versus penalty | Accepted | Noisy clean random raw mean 7095.60 versus penalized mean 6699.60, with one penalized campaign. New reports show both, their denominators and incomplete/infeasible counts. |
| L2 freeze timing | Accepted as disclosure | Retained plan timestamp 2026-10-26 19:13:45.734982 UTC; first campaign 19:13:45.837563 UTC. Freezing and execution were back-to-back by the author, not external preregistration or reviewed in advance. Do not backdate or invent chronology. |
| L3 execution timestamps | Accepted for future runs | New comparison records study/campaign start and finish UTC, Python version and exact input plan-file SHA-256. Missing historical times cannot be reconstructed with certainty. |

The standalone old-source reproduction was performed by Claude as reported in its
handoff, not rerun by Codex during this integration. Codex independently checked
the stored study via read-only run access and unchanged simulator-source hash.
Counts and path/noise/penalty findings above were recomputed, not merely copied.

The old study compares local policies only. A new Muse comparison must use a new
plan and fresh seed blocks; it cannot inherit an advantage claim from E02. See
`docs/COMPARISON.md`. No physical discovery, global optimum, statistical significance
or universal LLM benefit is established by either the old study or this analysis.
