# Baseten hackathon setup

Updated: 2026-10-27, America/Los_Angeles.

The user's selection email awards $100 in Baseten credits and up to 2M tokens
per minute on the hackathon model. The rate limit is throughput, not another token
credit balance. Account balance and live access have not been independently checked.

Model: `meta-models/muse-spark-open-1026` (exactly).
Endpoint: `https://inference.baseten.co/v1/chat/completions`.
The client fixes both values; the normal unsuffixed model is not substituted.

The one-time credential link belongs to the user. It has not been opened by the
assistant and is deliberately excluded from project memory and source bundles.
Retrieve the key yourself from the email and retain it in your password manager.
Do not paste it into chat, source code, a handoff, or a public repository.

## First user-run request

For the one-request verification, the simplest entry point is:

```sh
python3 scripts/muse_smoke.py
```

Run it in a real terminal from this project folder. It prompts for the key with
hidden input and makes it available only inside that process; no separate export
or key file is needed. It resumes `runs/muse-verification-01` only when that run
has zero attempts and zero model requests and still has a one-call/$1 estimated
limit. Otherwise it refuses to retry. If no run exists, it starts that same bounded
configuration. Calling this helper explicitly enables its one paid decision.
The original environment-variable setup below remains supported.

If a run exists with only `memory.sqlite3`, status ready and an empty request
journal, it did not reach model dispatch. A missing/unexported key can produce
this state; inspect the terminal error rather than assuming a successful call.
Use resume for the existing run, not another run command on the same directory.

In the same zsh terminal, load the key with a hidden prompt. The key itself does
not become a shell-history command:

```sh
cd path/to/labloop   # your checkout: the folder containing START_HERE.md
read -s "BASETEN_API_KEY?Baseten API key: "
export BASETEN_API_KEY
echo
```

The client reads the process environment. No extra SDK or package installation
is needed. The following command is an explicit paid opt-in for one decision:

```sh
python3 -m labloop run \
  --benchmark snar --planner baseten \
  --run-dir runs/baseten-smoke \
  --budget 3 --steps 1 \
  --model-budget-usd 1 --max-model-calls 3 \
  --max-output-tokens 2048 --allow-paid
```

Use a new run directory for a new campaign. To continue that same campaign, with
its existing request/cost limits still enforced:

```sh
python3 -m labloop resume --run-dir runs/baseten-smoke --steps 2 --allow-paid
python3 -m labloop status --run-dir runs/baseten-smoke
```

The assistant has not run these commands against Baseten. Offline transport tests
pass; first live compatibility and actual account billing remain unverified.

## Current smoke outcome: HTTP 403

The user ran the one-request verification. It returned HTTP 403 at
2026-10-27 19:20:34 UTC, with zero measurements and no reported token usage.
The ledger retains $0.018204 as a local estimate/reservation, not a confirmed
invoice. The user confirmed entering the key from Baseten's hackathon email.
The status alone does not identify whether key validity, permissions or filtering
caused the rejection. The recorded endpoint/slug/auth match the supplied setup.

Do not rerun/reset this failed campaign to work around its one-request limit.
For a private, non-generating model-list access check:

```sh
python3 scripts/check_baseten_access.py
```

The earlier interpretation and support draft is preserved in the
[local history archive](ARCHIVED_FILES.md). Model-list permissions can differ from restricted hackathon inference;
this check never establishes successful live generation by itself. No assistant
retry, key retrieval, or message to support has been performed.

## Limits and request behavior

- Offline policies stay the default. `--allow-paid` is required on each live
  invocation, including resume, plus an explicit positive model budget.
- Maximum request count, output tokens, context bytes, and conservative estimated
  dollar reservations are enforced per run. Reasoning is set to `low`; the output
  cap includes reasoning. Neither setting establishes deterministic model output.
- Only two declared function calls are accepted: propose an experiment or stop
  with uncertainty. The model cannot execute Python, fabricate measurements, or
  declare a verified success. Native bounds are rechecked by the engine.
- Notebook context is bounded: recent readings/errors, best current feasible
  evidence, and prior brief hypotheses. Credentials, the source model equations,
  and hidden reasoning are not sent as notebook content.
- Request reservations are committed to SQLite before dispatch. A cached valid
  decision can be reused after an interruption without making the same paid call
  again. Request counts and usage survive resume.
- There are no automatic network retries. Timeouts, missing usage, or an interrupted
  reservation retain their conservative amount and block further automatic spend.
  Inspect provider usage before reconciling an uncertain request; do not delete
  the ledger to work around the limit.
- API keys, HTTP response bodies, and hidden reasoning are not logged. Brief tool
  decisions, token counts, local request IDs, and pricing assumptions are audited.

If a run stops, the safe termination details (including an HTTP status when
available) are in its `events.jsonl`. Keep credential values out of anything shared.

## Pricing assumptions

Public Muse Spark Open base-model rates checked on 2026-10-27 are $1.25 / million
input tokens and $4.25 / million output tokens. Cached-input discounts are ignored
conservatively. A separate price for the hackathon-suffixed slug was not published
in the inspected sources. These are local cost estimates, not confirmed invoices.

The preflight input allowance uses UTF-8 request bytes plus a template allowance;
it is not a tokenizer-certified bound. Reported token usage is recorded after the
response. Usage exceeding assumptions stops further calls. The local budget is
not a provider-enforced billing cap or a cross-project/account-wide limit.

Sources inspected:

- [Baseten pricing](https://www.baseten.co/pricing/)
- [Chat Completions](https://docs.baseten.co/reference/inference-api/chat-completions)
- [Model support and limitations](https://docs.baseten.co/inference/model-apis/overview)
- [Reasoning and token usage](https://docs.baseten.co/inference/model-apis/reasoning)
- [Function calling](https://docs.baseten.co/inference/function-calling)

Muse Spark Open supports function calling; JSON/structured-output mode is not
advertised for it. The adapter requests a single function call and validates its
arguments itself. Reasoning tokens are included in reported completion tokens;
they are not counted twice in the usage estimate.

## Evaluation provenance

This provider integration changes runtime source hashes. The earlier frozen E02
plan/results remain evidence for their original source snapshot; do not rewrite
that plan to claim it tested the new provider. The archived
`handoff-bundles/claude-e02-peer-review.zip` contains the earlier source snapshot.
A scientific comparison involving actual Muse decisions needs a new explicit
protocol, fresh cases, and authorized paid usage. None has been run yet.
