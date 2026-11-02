# Dashboard data contract: labloop.dashboard/1

Owner: Codex. Implemented 2026-10-27. Claude owns the consumer in `web/`.

The dashboard consumes exported JSON, not SQLite or a live model connection.
This is a snapshot viewer first. Codex owns future execution controls/server.
No credentials or provider calls belong in browser code.

## Generate a snapshot

From the LabLoop project directory:

```sh
python3 -m labloop export-dashboard --run-dir runs/my-snar --output runs/my-snar/dashboard-v1.json
```

The input must contain `memory.sqlite3`. Reading uses SQLite read-only mode and
one transaction for consistent state/events/usage. It does not advance a campaign,
regenerate other files, inspect environment secrets, or call a model. Output must
be a new `.json` file; existing output is never overwritten. Exports contain
recorded hypotheses/rationales; review them before public sharing.

## Top-level fields

| Field | Meaning |
|---|---|
| `schema` | Exactly `labloop.dashboard/1`; reject other versions visibly |
| `exported_at` | UTC ISO timestamp; a snapshot is not a live connection |
| `campaign` | Metadata, controls/objective domain, current constraints, config |
| `summary` | Counts, native objective/target, best under current constraints |
| `evidence` | Evidence kind/label, physical-measurement flag, limitations |
| `model_usage` | Request attempts, estimated committed USD, reported tokens, uncertain requests |
| `observations` | Original tool measurements plus derived feasibility annotations |
| `failures` | Failed attempts with reasons; not measurements |
| `rejections` | Invalid proposals with reasons; not measurements |
| `events` | Ordered original decisions, measurements, changes, termination |

`campaign` contains `name` (directory basename only), `created_at`, `benchmark`,
`benchmark_kind`, `planner`, `scenario`, `status`, `attempts`, `experiment_budget`,
`config`, `domain`, `current_constraints`, and `model_provider`. `domain` and
`model_provider` are null when unavailable. Local planners are not LLMs.

`summary` contains `measurements`, `failures`, `rejections`, `objective` (name,
unit, direction), `target`, `best_feasible_attempt`, and `best_feasible_value`.
The last two are null when no measurement meets current constraints. Do not
substitute zero or the maximum raw reading for a null best candidate.

Each observation preserves `attempt`, `point`, `result`, `regime` (constraints at
measurement time), and `planner_kind`. Scientific observations retain `result_kind`,
`flags`, and `provenance`. Added fields are `feasible_at_measurement` (under its
original regime) and `feasible_now` (under current constraints).

Use native quantity names/units. Synthetic schema-1 campaigns have `domain: null`,
dimensionless `productivity`/`waste`, and controls `control_a`/`control_b`.
Scientific campaigns use `sty`, `e_factor`, and controls from `campaign.domain`.

Events contain `seq`, `type`, and `attempt`. Decision events include `planner`,
`proposal` (`point`, `hypothesis`, `rationale`, `kind`), constraints, and sometimes
`model_call_id`. Other types are `measurement`, `experiment_error`,
`proposal_rejected`, `constraint_changed`, `provider_access_rejected`,
`provider_recovery`, `model_response_rejected`, and `termination`. Preserve their order. Provider recovery/rejection events
use the completed experiment count as `attempt`; a rejection may also record
`planned_experiment_attempt` for the pending decision. They do not add experiments
or measurements. Optional `model_provider` records the actual provider/model.
Constraint changes occur before planning. A `constraint_changed` event can refer
to the next pending attempt (completed attempts + 1, within the experiment budget)
when planning failed before that experiment. This exception does not permit future
measurements or decisions. Resume must not append the same scenario constraint twice.
Missing observation attempts are failures/rejections, not zero measurements.
Imported strings are untrusted; render as text, never unsanitized HTML.

`model_usage.estimated_committed_usd` is a decimal string. All usage objects have
`request_attempts`, `uncertain_requests`, `reported_prompt_tokens`,
`reported_completion_tokens`, and `is_invoice: false`. Pricing/source descriptions
are optional when no requests exist. Uncertain reservations remain counted.

## Display requirements

- Distinguish local algorithms from Muse and show actual provider/model on routed
  events. Bundled fixtures remain offline/derived examples; the user's first live
  Fireworks snapshot is separate under ignored `runs/auto-first/`.
- Show attempts/budget, measurements/errors/rejections, status and snapshot time.
- Plot the native primary objective against attempt, with target and failure/change
  markers. Distinguish current-feasible and historical-infeasible readings.
- Show current constraints, current best feasible candidate, and ordered evidence.
- Keep `evidence.label` visible and all limitations accessible. Stopping or exhausting
  a budget is not success; two target readings are not statistical confirmation.
- A selected maximum is not replicated quality. This exports one campaign, not
  the earlier E02 study's validation score.

## Development fixtures

`docs/dashboard-fixtures/` contains generated local simulator exports:

- `snar-empty.json`: initialized, no observations/best value.
- `snar-recovery.json`: 12 attempts; injected outage at 3 and heater limit at 6.
- `snar-unattainable.json`: 8 attempts; target 13000; honest budget exhaustion.

Development seeds 43000-43002 are examined cases, not new evaluation holdouts.
These use local compass search, zero noise, and no API calls. Source databases
stay in ignored `runs/c06-dashboard-fixtures-v1/`. Generation details and hashes
are in `docs/verification/c06-dashboard-fixtures.json`.
