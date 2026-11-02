# One provider pool for LabLoop

Implemented 2026-10-28. Keys, settings and project usage stay under the private,
Git-ignored `.local/` directory. Existing one-off provider commands remain available.

## Register once

In a real terminal, from the LabLoop folder:

```sh
python3 -m labloop providers setup
python3 -m labloop providers status
```

Setup prompts privately for Fireworks, Meta and Baseten keys. Paste only the key
value, then Enter; input stays invisible. Blank input skips a provider. Existing
saved keys are kept unless `--replace` is supplied. Existing environment keys can
be saved by explicit setup so another terminal can reuse them. No API calls occur.

Keys are plaintext private local files with owner-only mode 0600 inside 0700
directories, not encrypted vault entries. They are excluded from Git and source
handoff ZIPs. Do not paste keys in chat or share `.local/`. Only the selected key
is read at an explicitly paid dispatch. Status reads configuration/presence, never
key values, and its usage scan uses read-only experiment databases.

| Resource | Reported starting allowance | Role |
|---|---:|---|
| Meta | $150 | Direct Muse Spark 1.3, Standard mode |
| Baseten | $100 | Muse Spark Open, exact hackathon slug |
| Fireworks | $100 redeemed per user | Muse Spark Open serverless |
| Modal | $30/month | Compute registry only; execution adapter pending |

These are separate accounts. A credit award does not establish key validity or
model access. Meta's hosted Spark and Spark Open are distinct models; every
routed decision records the actual provider/model. Contributor mode is not used.

## Use the same command regardless of provider

```sh
python3 -m labloop run --benchmark snar --planner auto \
  --run-dir runs/auto-first --budget 3 --steps 1 \
  --model-budget-usd 1 --max-model-calls 3 --allow-paid
```

This explicitly permits paid planning, but attempts at most one decision now.
The campaign has three lifetime attempts and at most three model requests, with
a $1 estimated local ceiling and the existing 2048 output cap. Use a new directory
for a new campaign. Continue the same campaign without selecting a provider:

```sh
python3 -m labloop resume --run-dir runs/auto-first --steps 2 --allow-paid
```

The default offline planners are unchanged. Setup, status, tests, context and
handoff creation never trigger inference. No paid command above has been run by
the assistant. Each resume still requires explicit `--allow-paid`.

## Routing and accounting

- Among enabled, configured providers with enough estimated headroom, prefer
  providers with a recorded successful call over unverified providers. Within
  that group, choose the lowest fraction of allowance already committed. Ties
  prefer Fireworks, then Meta, then Baseten. Unverified providers can bootstrap
  when no proven provider is eligible; unused credits alone do not prove access.
- Baseten starts disabled after the saved HTTP 403. Its uncertain reservation is
  retained. The router skips disabled providers, missing keys, exhausted allowances
  and providers with unresolved requests; it does not issue health-check inference.
- A provider is eligible but unverified until actual API access succeeds. An
  explicit transport HTTP 401 excludes that provider as `access_denied` and allows
  a different eligible provider to handle the pending decision. Both requests
  count toward the original request/spend caps; the rejected request's full
  estimate remains reserved until provider-confirmed reconciliation. This is not
  a claim of zero billing. Timeouts, HTTP 403/5xx and other uncertain outcomes
  stop the campaign without fallback or automatic resume.
- An existing automatic campaign stopped on a recorded HTTP 401 can use the same
  `resume ... --allow-paid` command, provided a request remains (or a successful
  response is already cached). Preserve measurements, original journal rows and
  all original caps. A new nullable `experiment_attempt` journal column separates
  the scientific attempt from the request ordinal; legacy rows retain their values.
  Recovery/rejection events appear in the dashboard without adding measurements.
- A completed response recorded as `response_rejected` with valid token usage
  permits one format correction for that pending experiment in automatic mode.
  A correction prompt includes a fixed validation code and schema reminders, not
  raw rejected output or private reasoning. Prefer the same provider for this
  correction; do not treat a format error as an authentication failure. Both
  responses stay metered. A second invalid reply stops, and resume cannot reset
  this per-experiment allowance. Original request/spend ceilings still apply.
  A saved automatic campaign stopped on its first metered invalid reply can
  resume with `--allow-paid`; unknown outcomes and overruns remain blocked.
- Per-run limits cover all selected providers together. Project reservations in
  `.local/usage.sqlite3` also serialize credit checks across automatic campaigns.
  Record the reservation before dispatch; a crash leaves it counted conservatively.
- The project usage registry imports historical journals under `runs/` read-only,
  deduplicating request IDs. Successful cached decisions keep their original provider
  after interruption; they can be executed without another paid call or key read.
- Status uses local token/cost estimates and retained reservations. It does not poll
  provider billing, know usage outside this project, or guarantee a live balance.
  The provider invoice remains authoritative. Unreadable usage history blocks new
  automatic spending until reviewed.
- Explicit legacy `--planner meta/baseten/fireworks` calls retain their per-run
  guards. Their saved usage is included in the next project scan, but concurrent
  legacy calls do not acquire the automatic pool's project reservation. Use `auto`
  consistently when relying on the shared project allowance checks.
- Modal is not an inference fallback. Its allowance is monthly compute and cannot
  be combined with the three model wallets. No Modal deployment/execution is added here.

The inspected Standard token rates match across these three registered models:
$1.25 input and $4.25 output per million tokens; cache discounts are ignored
conservatively. Rates or model changes need a reviewed adapter update. Input-byte
allowances are not tokenizer-certified bounds, and these limits are not provider
account billing caps.

## Usage and configuration

```sh
python3 -m labloop providers status --json
python3 -m labloop providers budget meta --usd 100
python3 -m labloop providers disable meta
python3 -m labloop providers enable meta
python3 -m labloop providers setup --provider meta --replace
```

`budget` sets the total project allowance, not an account-balance snapshot. Lower
it to leave room for outside usage. Enabling a provider does not clear an unknown
request or verify access. Settings apply to subsequent credit checks.

After consulting provider usage, a confirmed charge can be recorded explicitly:

```sh
python3 -m labloop providers reconcile --request-id REQUEST_ID \
  --charged-usd CONFIRMED_AMOUNT --confirm-provider-usage
```

Use the local request ID printed in status. Do not guess a zero charge from an
HTTP error. Reconciliation is a separate project record; original request journals
and failed campaign evidence are preserved. No reconciliation was performed here.

## Models and sources checked

### Explicitly accepting an unknown reservation

By default an unknown outcome blocks further spending. If the user explicitly
chooses to continue despite that uncertainty, a separate acceptance record can
permit new campaigns while keeping the full reservation and the unknown status:

```sh
python3 -m labloop providers accept-uncertainty --request-id REQUEST_ID \
  --confirm-retain-reservation
```

This is not provider-confirmed reconciliation and does not assert zero billing.
It cannot accept an in-flight reservation, authentication rejection or usage
overrun, and it does not allow the original failed run to redispatch its request.
Only the reviewed unknown ID is accepted; any subsequent unknown request blocks
again. The full amount still consumes the provider/project allowance. A later
increase beyond the accepted amount restores the block. Separate run/study caps
remain in force. Never invoke this automatically or infer user acceptance from
an aggregate usage chart. C20's direct user instruction to continue is its source
of authorization, recorded separately from C18's billing evidence.

For the C20 comparison continuation, the previous $0.03352075 commitment remains
counted. The new plan caps additional cost at $11.96 and additional requests at214,
keeping the combined local estimate below $12 and total requests at most216.

C22 also supports a separately recorded auto-planner opt-in:
`--transient-retries 2` (default0, maximum2). Exact HTTP429/503 failures can trigger
up to two additional requests for that pending experiment, with1s/2s backoff.
Every request has its own journal row and consumes its full reservation unless
trustworthy usage is returned. This configuration authorizes the corresponding
uncertainty-acceptance records; it does not assert confirmed billing. Retry counts
persist through request history, and no call, token or dollar limit is reset.
Timeouts, generic transport failures, auth rejection, missing usage and overruns
do not gain this retry permission. Only a usable tool decision can cause a
simulator measurement. The frozen C22 plan explicitly declares this policy.

- Meta: `muse-spark-1.3`, `https://api.meta.ai/v1/chat/completions`, `MODEL_API_KEY`.
  [Chat protocol](https://dev.meta.ai/docs/protocols/chat-completions),
  [schema](https://dev.meta.ai/docs/api-reference/chat-completions/schemas),
  [Standard pricing](https://dev.meta.ai/docs/pricing-rate-limits).
  The inspected schema documents `tool_choice: auto`; a plain-text completion is
  rejected locally because a valid tool decision is required. No hidden reasoning
  is stored or replayed; each proposal receives the bounded observed notebook.
- Baseten: `meta-models/muse-spark-open-1026`; [existing setup](BASETEN.md).
- Fireworks: `accounts/fireworks/models/muse-spark-open`; [existing setup](FIREWORKS.md).

All integration tests use fake keys/transports. Separately, the user's first
`runs/auto-first` Fireworks call succeeded and produced a simulated measurement
(receipt: `docs/verification/c10b-first-live-muse.json`). Direct Meta access subsequently
succeeded in the explicitly authorized C11 key check: one valid Muse Spark 1.3 tool
call, 1337 prompt / 633 completion tokens, $0.00436150 estimate. Receipt:
`docs/verification/c11-direct-meta-key-live.json`. This used the changed saved key
without fallback or retry. The old 401 reservation and automatic-routing hold are
preserved; successful verification does not clear historical unknown usage.
Baseten inference, scientific superiority, physical results, and Modal execution
remain unestablished. The earlier frozen E02 study remains tied to its archived
source; mixed-model routing requires its own predeclared evaluation for new claims.

The user's second `auto-first` request returned direct Meta HTTP 401. The saved
campaign has one measurement, two of three model requests, and $0.02691300 in
estimated committed cost ($0.00752025 Fireworks plus $0.01939275 Meta reservation).
Read-only preflight selected Fireworks; the user subsequently resumed successfully.
The third request succeeded via Fireworks ($0.00775875 estimated), producing a
second feasible simulated reading, STY 5824.9606. The run then stopped at its
original three-request cap, with total estimate $0.03467175 including the retained
Meta reservation. This is not exhaustion of the $1 cost ceiling or proof of
provider credit exhaustion. Ordinary resume will not extend this terminal run.
Offline recovery checks: `docs/verification/c10c-auth-recovery-offline-checks.json`;
live recovery receipt: `docs/verification/c10d-live-recovery.json`.

For a separate, longer integration test with the saved keys (not yet executed):

```sh
python3 -m labloop run --benchmark snar --planner auto \
  --run-dir runs/auto-recovery-02 --scenario recovery \
  --budget 10 --steps 10 --fixed-budget \
  --max-model-calls 12 --model-budget-usd 1 --allow-paid
```

This explicitly authorizes up to ten experiment attempts now, within twelve model
requests and a $1 local estimated cost ceiling. Fixed budget keeps testing after
early target readings. The scenario intentionally injects an outage at attempt 3
and a tighter temperature constraint at attempt 6. It starts an independent
notebook; the original `auto-first` evidence and usage remain preserved and counted
by the project pool. This is a development test, not a held-out performance study.
