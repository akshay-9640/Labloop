# Direct Muse repair pilot: verified local result

November1,2026 (America/New_York). This is a separate real-software experiment;
the original chemistry comparison and narrated demo remain unchanged.

**Result:** direct Meta API `muse-spark-1.3` proposed a two-line guard (plus a blank line)
for dateutil issue1508. The candidate passed the search and locked validation
checks and Claude's independent regression suite. One request, estimated cost
**$0.00759525**,1306 input tokens and1403 completion tokens, no unknown outcomes.
No HTTP retries or model-side patch corrections were needed. Stop paid work on
this completed task; there is no requirement to spend the remaining allowance.

| Checks | Original python-dateutil2.9.0.post0 | Muse candidate |
|---|---:|---:|
| Search | 9/14 pass; all5 defect cases fail | 14/14 pass |
| Locked expanded validation | Not supplied to the planner | 175/175 pass |
| Independent required regressions | 56/87 pass; all31 defect cases fail | 87/87 pass |
| Independent informational checks | Not part of success gate | 3/3 pass |

The suites overlap; these counts must not be added as distinct independent cases.
The independent harness catches no-op, reject-everything and drop-timezone fake
patches, and its controls are valid. It was written before the candidate; its
SHA256 matches the pre-call frozen plan. No locked-validation feedback went back
to Muse. The source stayed unchanged during the live pilot.

Muse's recorded patch inserts this guard before computing the UTC offset:

```python
if hour_offset > 23 or min_offset > 59:
    raise ValueError(timestr)
```

Existing parser handling converts that failure into ParserError. The candidate
preserves all56 valid/unaffected checks in the independent suite. This is a
known defect in a pinned old version, with a previously proposed upstream fix
seen during development. It is not a new discovery or a blinded model study.
The upstream patch was not sent to the runtime model. This is not dateutil's
complete test suite or an upstream-accepted contribution; no PR was sent.

## Evidence and reproduction

- [Exact patch, tokens, cost and verification receipt](verification/c29-direct-muse-code-repair.json)
- [Pre-call frozen plan](verification/c29-code-repair-plan.json)
- [Independent regression report](verification/c29-code-repair-regression.json)
- Local original evidence: `runs/real-world-dateutil-01/`, including append-only
  SQLite events, pristine reference, model proposal, candidate, locked source,
  baseline and independent results. Private run files are excluded from release.

The separate optional pilot currently supports macOS's tested sandbox and the
local Python framework interpreter. Install dependencies explicitly; no packages
or model calls run on import:

```sh
python3 -m pip install --target .local/repair-tools python-dateutil==2.9.0.post0 six==1.17.0
python3 -B scripts/repair_pilot.py prepare --run-dir runs/new-repair-pilot
```

Preparation is offline and must reproduce the failing original before any paid
request. To run a NEW paid investigation, explicit `execute --allow-paid` is
required. The completed run rejects re-execution. Existing private setup supplies
the saved Meta key; the pilot deliberately ignores an inherited MODEL_API_KEY
override. The chemical CLI's normal environment-variable behavior is unchanged.

Every new pilot request reserves its estimated maximum before dispatch and is
counted against a **shared$5 pilot stage across run folders**, inside the **$70
investigation ceiling**. Unknown outcomes retain the full reservation and stop
new spending. Local byte-based token allowances are conservative estimates, not
a provider-enforced billing guarantee. Provider billing remains authoritative.
There are no paid compute/search charges in this pilot.

## S06 review integration

All46 of Claude's tests pass after fixing the10 failing cases. With six additional
integration checks, the complete project suite passes **247 tests**. Logs are in
`runs/code-repair-integration/`. Claude's original review is preserved unchanged
in [its handoff](handoffs/CLAUDE_CODE_REPAIR_REVIEW.md).

- F1: literal-root read permits startup; the exact framework Python executable
  is invoked directly, avoiding broad process/fork permissions. No general
  `process*` or `mach-lookup` allow remains.
- F2: a positive grammar for the numeric-offset branch replaces the whole-file
  name/call allowlist. Introspection, rebinding callables, global/async definitions,
  comprehensions and out-of-scope attributes/calls are rejected before execution.
- F3/F4: non-finite/malformed model JSON is metered as rejected; evaluator output
  is bounded, schema-checked and recorded as an error when malformed.
- F5: only literal boolean True opts into spending.
- F7: the live planner tags every request to one shared pilot stage; a new folder
  cannot obtain a fresh$5 allocation. The generic70-dollar budget object remains
  separately testable with general-stage reservations.
- F6 remains conservative by design: a credential/pre-dispatch failure retains
  its reservation instead of assuming zero usage. It is not evidence of a charge.
- F8/F9: file-backed bounded output, CPU/wall-clock limits and timeout errors are
  handled. The driver validates patch scope before execution and catches syntax
  errors. The runner is not a general cross-platform code sandbox, and no hard
  resident-memory bound is claimed. Independent regression workers are separate
  processes; the primary candidate/validation evaluator uses the OS sandbox.

Real canaries verified outside-file reads/writes, candidate writes, loopback
network access and inherited key/token variables are blocked. The model sees no
keys or test oracle. These controls support this narrow task, not arbitrary
untrusted code. The existing179-second video still demonstrates chemistry; it
does not show this new software-repair feature.

## Post-C29 hardening (S08, November 2, 2026)

This hardening was made **after** the verified C29 experiment. C29 ran with the
filter frozen in `docs/verification/c29-code-repair-plan.json`
(`labloop/code_repair.py` SHA-256 `07311d75...6150`). The plan, receipts, journal,
`runs/submission-candidate-final-v4` and `runs/labloop-submission-ready.zip` are
unchanged and still describe the code that ran. The current `code_repair.py` has a
different hash, so a future run needs a new frozen plan.

Claude's S07 review found two patch-filter gaps, and Codex reproduced both by
calling `apply_proposal` only. No adversarial candidate was executed, and neither
gap affects the recorded C29 patch:

- **R1, structure outside the branch:** an edit could add `elif len_li:` at the
  branch's own indentation, moving the following timezone-name block and later
  sibling clauses under a new clause. `apply_proposal` now compares the whole-file
  AST (ignoring line positions) with only the branch's editable statements
  removed. The branch test, its sibling clauses, every parent and the statements
  after the end marker must be identical, and the branch test must occur once.
- **R2, memory amplification:** `hour_offset = len('x' * 86400 * 86400)` (about
  7.5 GB if run) was accepted. Arithmetic operands and assigned values in the
  branch must now be typed numbers (numeric names, bounded literals, `int()`/`len()`,
  `res.hour`/`res.tzoffset`, or a tuple of numbers indexed by a condition). That
  rules out string and tuple repetition, concatenation and rebinding a token to a
  number name. Augmented assignment is limited to `+ - *` (`<<=` and `**=` were
  also accepted before), and at most six multiplications are allowed in the branch.

`tests/test_code_repair_hardening.py` checks these statically, without executing
any candidate. The exact recorded C29 edit is still accepted, and with the optional
dateutil install it reproduces the recorded patched-source hash. Remaining limits
are unchanged: this is a narrow filter for one branch, not a general secure Python
executor. The macOS sandbox has CPU, wall-clock and output limits but no proven
hard resident-memory limit. Memory safety relies on the static rules above.
