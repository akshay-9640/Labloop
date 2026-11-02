# Internal evaluation protocol and evidence audit

Owner: Codex, reassigned after the user clarified that Mistral is unavailable.
Review status (updated 2026-10-31): internal validation by the engine integrator;
Claude's S05 review is delivered in `docs/handoffs/CLAUDE_EVALUATION_REVIEW.md`.
Codex validated and integrated its findings in a separate post-hoc analysis; see
`docs/REVIEW_INTEGRATION.md`. Claude wrote the simulator and baseline, so this is
not an independent model audit. Preserve the original
frozen plan/results, including their historical review-status strings.

## E01: current audit findings

- Search, recovery and replication all execute through the same engine/RunStore.
  Failed and rejected attempts consume the quota; solver calls are additionally
  counted. The injected outage consumes an attempt without invoking the simulator.
- Planners receive copied observed state. Simulator outputs are checked for native
  keys, finite values, evidence kind and declared provenance. These checks are not
  cryptographic proof that a physical instrument produced a reading.
- SQLite checkpoints preserve each completed step. Crash recovery between an
  external experiment and its checkpoint is not an exactly-once guarantee for a
  real instrument. Future external actions need idempotency/reconciliation.
- Existing regressions cover noisy resume equivalence, current bounds, persistent
  outages, invalid proposals/readings, evidence mutation, and honest unreachable
  targets. The evaluator adds tests for missing campaigns and metered replication.
- Compass search uses single readings. Selecting its highest noisy observation
  can produce optimistic estimates; fresh measurements of a locked candidate are
  required before reporting replicated candidate quality.
- The simulator is reference-checked at 38 points. Upstream mid-run concentration
  clamping is not copied, its isolated effect is unmeasured, and physical validity
  or full-domain numerical equivalence is not established by this evaluation.

## Predeclared E02 method (written before study execution)

The default plan uses seeds 41000-41009, separate from development/integration
seeds and from unit-test seeds (91000). Cases: clean and recovery with zero noise,
unattainable STY-13000 with zero noise, and clean/recovery with 2% concentration
noise. Policies: uniform random search and the specifically named bounded compass
search baseline. No model endpoint, GPU, or paid service is used.

Every campaign allocates **30 search attempts plus 5 validation attempts**.
Early target stopping is disabled. After search, select its best currently feasible
observed STY and lock that exact native point. Validation performs only repeated
measurements of that point through the engine, using fresh attempt-index noise
draws. It never reselects a candidate using validation results. Both policies get
the same budgets and paired seed/attempt noise blocks.

Primary metric: the mean validation STY for an error-free campaign if all five
allocated validation attempts produce feasible readings; otherwise an explicitly
defined penalty score of zero. The penalty is not a fabricated measurement. Raw
readings, raw means, incomplete runs, feasibility fraction and errors are retained.

Secondary outputs: search observed target attainment, raw validation mean/STY
standard deviation and E-factor mean, target reached in all five fresh readings,
selected reading minus validation mean, failures, rejections, actual attempts and
simulator calls, and number of distinct search trajectories. No p-value or
statistical superiority claim is planned. Strict all-reading feasibility is a
scoring convention, not proof of a latent process constraint or significance.

Noiseless compass trajectories may be identical across seeds. Report that
duplication instead of counting it as independent stochastic evidence. The same
seed blocks across policies are paired, not independent samples.

No candidate means zero validation calls, an explicit no-candidate outcome, and
the declared penalty score. Unexpected errors keep a row and partial evidence;
they never disappear from the denominator. All run directories and the JSONL
ledger remain available for review.

## Freezing and running

After implementation and tests, freeze exact runtime hashes, seed lists, settings,
metrics, timestamp, and Python version using:

    python3 -m labloop audit-plan --output docs/EVALUATION_PLAN.json

Then execute that same frozen protocol:

    python3 -m labloop audit-run --plan docs/EVALUATION_PLAN.json --output runs/e02-internal-v1

The runner checks the plan digest and source hashes before execution, refuses
to overwrite previous results, and records whether sources remained unchanged.
The plan is a local predeclared snapshot, not an external preregistration or an
independent review. A changed runtime requires a new plan and transparent notes;
do not silently reuse examined cases as fresh held-out cases.

## Results

The plan was frozen before execution with SHA-256:
`f6b26d6a78eada2ed4b88d3b11db726010dc3533971045aca42935509cbb90dd`.

Completed 100 campaigns: 3000 search attempts and 500 validation attempts, 3500
total allocated/used attempts. Actual simulator calls: 3460; the difference is
40 explicitly injected outages. Campaign errors: 0. Runtime hashes remained
unchanged throughout. All 78 local tests passed before the study. No paid models,
network inference, or cloud resources were used.

One noisy random-search campaign failed the strict all-five-readings feasibility
criterion and received the declared penalty score; its raw readings and means
remain in the results. All unreachable-target campaigns correctly failed to
replicate the STY-13000 target. Noiseless compass search produced one unique
trajectory per case despite ten seed blocks, so those duplicates must not be
treated as independent stochastic replications.

Full results: `docs/verification/e02-internal-results.json`.
Readable report: `runs/e02-internal-v1/report.md`.
Per-campaign traces and the incremental ledger: `runs/e02-internal-v1/`.
The frozen code/settings/Python version are in `docs/EVALUATION_PLAN.json`.

These outcomes were not used to change the scoring rule or the runtime policies.
Seeds 41000-41009 are now examined evaluation cases; they are suitable for
reproduction, not a fresh future holdout. Future studies need a new explicit plan
and an unexamined seed set. Claude review is delivered and its findings are
integrated as post-hoc disclosures (see review status above). Descriptive
baseline scores establish no LLM advantage, physical result, or global optimum.

## Subsequent provider integration (2026-10-27)

C05 added the guarded Baseten adapter after this study. It changes runtime hashes;
the original frozen plan correctly rejects the changed source. Preserve that plan
and its results as historical evidence. The source snapshot in
`handoff-bundles/claude-e02-peer-review.zip` predates C05 and can reproduce the prior
study on its recorded Python version. New provider tests use fake HTTP responses;
they are not a live-Muse evaluation. A new study needs new explicit conditions,
fresh cases, and authorized paid execution.


## Post-hoc review integration (2026-10-31)

The frozen historical files remain unchanged. Independent recomputation of the
stored evidence confirms 20 distinct random decision/outcome paths and 18 compass
paths across cases, not 100 independent investigations. Noisy recovery compass has
7 decision paths versus 10 evidence hashes. Validation reused 50 product-noise
draws across paired policies/cases; their realized mean factor was1.0051488482.
This observed offset is not proof of systematic bias. All60 noiseless campaigns
have identical validation readings, which check determinism rather than add
independent replication evidence. Unattainable/noiseless runs check target honesty.

Noisy clean random has raw validation mean7095.60 and penalized mean6699.60 because
one campaign fails the declared all-readings feasibility rule. Keep both numbers.
The recorded plan freeze and first campaign timestamps are about0.103 seconds apart;
freezing/execution were back-to-back by the author, not independently preregistered.

29 cached noiseless diagnostic lookups were made outside the original study for
selected-minus-noiseless and validation-minus-noiseless metrics, never exposed to
planners. Full dispositions/limits: `docs/REVIEW_INTEGRATION.md`; derived evidence:
`docs/verification/c15-e02-review-integration.json`. Future comparisons use the new
`compare-plan`/`compare-run` workflow in `docs/COMPARISON.md`, with timestamps, separate
noise streams, decision-only path counts and explicit raw/penalty denominators.
