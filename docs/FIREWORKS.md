# Muse Spark Open on Fireworks

Updated 2026-10-28, America/Los_Angeles.

The user's award email grants $100 in Fireworks credits. They confirmed redeeming
the award and seeing the balance in their account. This replaces the earlier
pending $25 application estimate. The assistant has not logged into the account,
accessed a key or made any Fireworks inference request.

## Private one-request verification

Create an API key in the Fireworks account showing the credit. Follow the
[official quickstart](https://docs.fireworks.ai/getting-started/quickstart) if needed.
Use the Fireworks key, separately from the Meta and Baseten keys.

In a normal terminal:

```sh
cd path/to/labloop   # your checkout: the folder containing START_HERE.md
python3 scripts/muse_smoke.py --provider fireworks
```

Paste only the key value at the hidden prompt, then press Enter. Characters do
not appear. The key is used inside that process, never written to source/files,
and removed/restored in its environment afterward. No shell export is required.

This explicitly permits at most one paid request with a $1 estimated local
ceiling and 2048 generated-token cap. It creates `runs/fireworks-verification-01`,
or resumes it only if untouched and still configured for the same one-call limits.
It refuses used/failed/uncertain runs. It does not use or reset the failed Baseten
campaign. No automatic retry or automatic provider failover occurs.

Equivalent environment-variable CLI (the helper above is simpler):

```sh
python3 -m labloop run --benchmark snar --planner fireworks \
  --run-dir runs/my-fireworks-test --budget 1 --steps 1 \
  --model-budget-usd 1 --max-model-calls 1 --max-output-tokens 2048 --allow-paid
```

This alternative requires FIREWORKS_API_KEY in the same process environment.
Default/import/test/context modes make no inference requests.

## Exact provider configuration

- Model: `accounts/fireworks/models/muse-spark-open`.
- Endpoint: `https://api.fireworks.ai/inference/v1/chat/completions`.
- Authorization: Bearer with FIREWORKS_API_KEY.
- Uses one validated experiment/stop function call, not unrestricted execution.
- Model-default reasoning is retained; no Muse-specific effort semantics are assumed.
  Output is capped and hidden reasoning is not saved.
- Strict provider/model/endpoint/version metadata prevents routing an existing
  Baseten campaign through Fireworks. Request reservations/usage/cached decisions
  stay in the selected campaign's SQLite journal and survive resume.
- Timeout/unknown usage preserves the estimate and stops further spending.
  Reported prompt/completion usage is recorded; reasoning is not counted again.

Only the first live run can establish actual account/model compatibility.
Offline tests and a publicly listed model do not establish your private access.

2026-10-28 update: the user's `runs/auto-first` successfully routed a live Fireworks
Muse decision, produced one feasible simulated measurement, and recorded 1433
prompt / 1348 completion tokens. Local estimate $0.00752025; invoice not checked.
Receipt: `docs/verification/c10b-first-live-muse.json`. No additional call by Codex.

## Cost and availability checked publicly

The current [model page](https://fireworks.ai/models/fireworks/muse-spark-open)
lists serverless availability on US-only capacity with no US-only premium,
function calling, and $1.25 input / $0.15 cached input / $4.25 output per million
tokens. Local estimates ignore cache discounts and use input/output rates only.
Actual invoices and grant terms remain authoritative. Reservations are per-run
estimates, not a provider-enforced account cap or a tokenizer-certified bound.

A cached tracking-URL copy described a limited preview ending October 29; the
canonical page fetched on October 28 instead states standard serverless availability.
Use the current canonical page and account response; do not assume availability
is guaranteed through the submission deadline or switch to dedicated GPUs automatically.

Public sources inspected:

- [Muse Spark Open model page](https://fireworks.ai/models/fireworks/muse-spark-open)
- [Chat Completions API](https://docs.fireworks.ai/api-reference/post-chatcompletions)
- [Tool calling](https://docs.fireworks.ai/guides/function-calling)
- [Reasoning](https://docs.fireworks.ai/guides/reasoning)
- [Quickstart and private key creation](https://docs.fireworks.ai/getting-started/quickstart)

## Scientific provenance

The Fireworks route uses the same SnAr simulator and strict evidence boundary.
Measurements remain simulated. The earlier frozen E02 study belongs to its archived
source snapshot; changed runtime hashes must not be relabelled as live-Muse evidence.
A model comparison needs a fresh predeclared protocol and authorized paid execution.
# Current client and interrupted comparison

C19 increases Fireworks' finite socket timeout from 45 to 180 seconds (adapter
0.1.1), keeping output/call/dollar limits and no automatic retry. Future known
timeout and connection failures receive distinct sanitized labels; both retain
their reservations. This is an offline-tested resilience change, not live proof
of the original failure's cause or a fix for provider availability.

The original C17 plan/results remain historical and unchanged. They do not match
the newer runtime hashes. Prepare a new source freeze with unexamined seeds before
any later comparison, once usage is resolved and the remaining approved budget is
accounted for. No new paid study or key access accompanied C19.

