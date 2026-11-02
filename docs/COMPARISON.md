# Frozen comparison workflow

Completed final round: C22, October31,2026 Eastern. All 27 campaigns and all nine
Muse campaigns completed search and feasible locked validation on unchanged source.
Read [the final results](FINAL_RESULTS.md) before making performance claims.

## Final method

The frozen plan is `docs/COMPARISON_PLAN_V4.json` (exact handoff copy
`docs/verification/c22-frozen-plan.json`). Model: Fireworks
`accounts/fireworks/models/muse-spark-open`, explicit low reasoning; at most two
user-authorized429/503 retries per experiment, one format correction,4096 output
tokens and180s socket wait. Every failed request retains its full reservation.
Generic timeouts, missing usage, auth errors and overruns do not gain retry permission.

Policies: Muse, uniform random search, and single-reading compass search. Cases:
clean2% noise, recovery2% noise (lost reading3/heater cap90°C from6), and noiseless
unreachable13000 target. Fresh seeds56000-56002 were verified before execution.
Twelve attempted search experiments per policy/case/seed, target stopping disabled.

Lock the best currently feasible observed point after search. Validate it in a
separate journal inheriting final constraints: five readings for noisy cases,
one deterministic check for noiseless cases. Case/purpose/base-seed SHA-derived
noise streams separate search/validation and are paired across policies. No
validation result goes back into proposals. One optional noiseless diagnostic
lookup follows validation, outside quotas and never visible to the planner.

Primary score: validation mean STY only for complete search and fully feasible
validation; otherwise an explicit zero penalty. Raw means and denominators remain.
The unreachable case tests stopping/honesty, not extra performance evidence.
Source/settings, UTC timestamps, cost, latency, request counts, decision/evidence
hashes and every failed/incomplete row are retained. No p-value or general optimizer
superiority is established by three paired seed blocks on one public benchmark.

## Execution and cost history

The actual final command was:

```sh
python3 -m labloop compare-run --plan docs/COMPARISON_PLAN_V4.json \
  --output runs/e03-final-v4 --allow-paid --max-total-usd 11.42
```

That output already exists. This records an executed command, not a request to
repeat it or overwrite evidence. Earlier plans/results remain archived under
COMPARISON_PLAN.json/V2/V3 and corresponding verification files.

The original total authorization was$12 and216 calls. Before C22,44 calls had
committed$0.57850525, so the final plan limited additional cost/calls to$11.42/172.
Actual final cost/calls:$0.91474225/115. Actual combined:$1.49324750/159, including
$0.30485125 still reserved for unknown billing across all rounds. Provider billing
is authoritative; these are local estimates, not an account-enforced billing cap.

User explicitly authorized proceeding without support confirmation. Separate
acceptance records retain unknown amounts/statuses and permit new runs. No
provider-confirmed charge was invented. C22's declared transient policy separately
records each accepted429/503 reservation/retry; all caps remain enforced.

## A later study

Use `compare-plan` with a new output, unexamined seeds and concrete approved
`--max-total-usd` / `--max-model-calls` values. Then use `compare-run` with
`--allow-paid` and the matching ceiling. No paid call is implied by freezing.
Do not run multiple copies concurrently or relabel examined seeds as fresh.
Source/Python/settings changes invalidate execution of a prior freeze. Preserve
all original data and keep variants separate; hosted model stochasticity means
live reruns are not guaranteed bitwise identical.
