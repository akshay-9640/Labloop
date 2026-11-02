# Nine public software repairs: measured results (S10, S11 and S12)

November 2, 2026, America/New_York. These are real bugs in two widely used
open-source Python libraries (python-dateutil and pypdf), run on real code.
They are separate from the simulated chemistry application.

**Final status: all 9 issues now have verified local patches written by Muse,
but only after three disclosed rounds, not on the first try.**
- **Round 1 (S10):** 7 of 9 verified, 2 failed. That result stays unchanged.
- **Round 2 (S11):** a review-found filter gap was fixed first. N10 then
  verified. N09 failed hidden validation. That failure also stays in the record.
- **Round 3 (S12):** a disclosed engineering iteration on N09 alone. Every
  known N09 check was public, and fresh hidden checks were added. N09 verified
  on lifetime request 3.
- **Not first-pass or blind:** this is not a first-pass, blind or single-run
  9 of 9.
- **Cost:** 16 direct Meta requests (13 in S10, 2 in S11, 1 in S12), 57,045
  prompt and 40,281 completion tokens, an estimated **$0.24250050**. The shared
  investigation total is **$0.30013225** of the $70 ceiling, with no unknowns.

## First round (S10): 7 of 9

The table below records S10 exactly as measured. S11 results are in
[the follow-up section](#follow-up-s11-n09-and-n10).

| | Issue | Problem | Requests | Est. cost | Measured outcome |
|---|---|---|---|---|---|
| N01 | [dateutil 1653](https://github.com/dateutil/dateutil/issues/1653) | `tzstr` rejects offsets with seconds, e.g. `LMT-0:14:44` | 3 | $0.04435650 | **Verified** on the 3rd request |
| N02 | [dateutil 1611](https://github.com/dateutil/dateutil/issues/1611) | `DTSTART;TZID=…;VALUE=…` silently loses the timezone | 1 | $0.01058450 | **Verified** |
| N03 | [dateutil 1591](https://github.com/dateutil/dateutil/issues/1591) | Tab-folded calendar lines rejected | 1 | $0.00718825 | **Verified** |
| N04 | [dateutil 1441](https://github.com/dateutil/dateutil/issues/1441) | A zero recurrence interval loops forever | 1 | $0.00774425 | **Verified** |
| N05 | [dateutil 1588](https://github.com/dateutil/dateutil/issues/1588) | `BYDAY=MO,1FR` returns an intersection, not a union | 1 | $0.01877100 | **Verified** |
| N06 | [pypdf 4335](https://github.com/py-pdf/pypdf/issues/4335) | Merging into a page with `/Annots null` drops annotations | 1 | $0.00627875 | **Verified** |
| N08 | [pypdf 4317](https://github.com/py-pdf/pypdf/issues/4317) | Unfiltered `/Indexed` images extract as black | 1 | $0.01761300 | **Verified** |
| N09 | [pypdf 4316](https://github.com/py-pdf/pypdf/issues/4316) | 2- and 4-bit gray images extract as black | 1 | $0.01215400 | **Failed:** broke an upstream test |
| N10 | [pypdf 4111](https://github.com/py-pdf/pypdf/issues/4111) | Deduplicate, then compress, drops shared content | 3 | $0.05636675 | **Failed:** all 3 patches rejected before execution |

**Cost:** 13 direct Meta `muse-spark-1.3` requests, 39,806 prompt tokens and
30,894 completion tokens, for an estimated **$0.18105700**. There were no
unknown outcomes. The shared investigation total, including the earlier dateutil
(C29) and PDF-spacing (C33) work, is **$0.23868875** of the $70 hard ceiling.
These are public-rate estimates, not invoices.

**"Verified"** means all three of these, measured on the pinned public source:
1. All public search checks pass.
2. All prewritten validation checks pass. Their results were never shown to the
   model.
3. No upstream project test that passed before the patch fails after it.

   This is a no-new-regressions rule, not "all upstream tests pass". The
   unchanged pinned baselines, run inside the no-network sandbox, are:
   - dateutil `test_tz`: 351 passed, 167 skipped;
   - dateutil `test_rrule`: 738 passed, 1 skipped;
   - pypdf `test_page` + `test_writer`: 313 passed, 5 failed, 6 skipped;
   - pypdf `test_images` + `test_filters`: 98 passed, 12 failed, 17 skipped.

   The baseline failures were not investigated individually; they fail before any
   patch, so they are excluded from the comparison.

A separate offline replay re-applies each saved patch to pristine source and
reproduces every row above, with no new model calls.

## Two examples

**N05, calendar rules (dateutil).** `FREQ=MONTHLY;BYDAY=MO,1FR` should mean
"every Monday, plus the first Friday". Before the patch, dateutil kept only days
that were both, which is none, so the rule returned nothing at all. Muse changed
one three-line condition in `rrule._iter`. The dates now match an independent
calendar enumerator in 12 of 12 checks, including yearly rules, last-weekday
ordinals and combination with `BYMONTHDAY`. All 738 upstream recurrence tests
that passed before still pass.

**N01, recovery after failure (dateutil).** The first proposal parsed the
seconds but left one token marked unused, so the public checks still failed.
The second used `getattr`, which isn't in that function's original code, and was
rejected before it ran. The third passed 3/3 search checks, 12/12 validation
checks and the upstream timezone suite.

## The two failures

- **N09:** Muse's patch turned low-bit gray images into true grayscale. It passed
  all 4 search checks and all 7 validation checks. It then broke an upstream
  pypdf test, `test_low_bit_devicergb_image_mode`, which requires those images to
  stay palette images. Under the frozen rules, held-out results are never fed
  back, so the case stopped. A passing approach exists: the pre-run reference
  control, described below, keeps palette mode and adds a gray palette.
- **N10:** each of the 3 proposals had the right idea: don't release content that
  another page still uses. Each was rejected before execution because it used
  `try` or `break`, which aren't in the original scoped functions. This is partly
  a harness limitation: the system prompt didn't state that rule, so the model
  learned it only from the rejection messages.

## Follow-up (S11): N09 and N10

**Why it exists:** the original goal was nine repairs. S10 left two failures,
and Codex's independent review (F1) found a gap in the patch filter. It was a
disclosed second phase with its own frozen plan, `runs/s11-two-repairs-01/`.
S10's terminal outcomes are unchanged.

**What changed before any S11 request:**
1. **F1 fixed.** A new import, `global`, lambda or nested function used to pass
   if the function already contained that construct type. Now these constructs
   may only be the original occurrences, unchanged. Tests cover new and altered
   cases, including Codex's import-plus-alias probe, which was never executed.
   All seven verified S10 patches still pass the stricter filter.
2. **The real filter rules are in the prompt:** allowed statement and expression
   types for each function. Their omission caused N10's S10 failure.
3. **New public requirements:**
   - **N09:** the upstream palette-mode contract (`_handle_flate` keeps low-bit
     gray images in mode `P`), checked together with pixel values.
   - **N10:** keep shared content, and still release unshared content.
4. **New hidden validation, written and frozen before any S11 request:**
   - N09: padding, filtered and unfiltered paths, RGB and indexed images, and
     other bit depths;
   - N10: release after the last user, compression order, partial compression;
   - plus all of S10's validation checks for both cases.
5. **Controls:** both baselines fail, every control passes, and reject-all
   patches fail. Claude's reference patches pass; they were never sent and are
   not counted. Muse's original S10 patches still fail under the S11 criteria.

**Limits:** lifetime request caps are counted on the same per-case journals
(N09: 4, N10: 6). Money uses the same $70 ledger and the same $10 campaign and
$1 per-case limits, with S10's spending included.

| | S11 request (lifetime #) | Est. cost | Result |
|---|---|---|---|
| N10 | 1st (#4) | $0.01382375 | **Verified:** search 4/4, validation 11/11. Upstream page/writer tests: 313 pass, with the same 5 failures and 6 skips as the baseline, so no new regressions |
| N09 | 1st (#2) | $0.02379575 | **Failed validation (16/17):** gray images fixed in mode `P`, but low-bit samples were rescaled for `/Indexed` images too, so a 2-bit indexed image showed wrong colours (`control_indexed_two_bit_flate`) |

N10's patch skips releasing an old content-array element while another page's
`/Contents` still references it. Unshared parts are still released, and the
last page that uses a shared part releases it.

After S11, N09 had 2 lifetime requests left. S11 recommended stopping, so that
hidden checks wouldn't be published again. The user then assigned S12, which
uses those requests as openly disclosed engineering (below). The S11 outcome is
unchanged.

## Round 3 (S12): the last N09 attempt

**Why:** the user assigned completion of the nine-fix goal within N09's
existing lifetime cap of 4 (`docs/prompts/CLAUDE_S12_LAST_IMAGE_REPAIR.md`).
There was no new money or request allowance. Plan: `runs/s12-n09-01/`.

**What was public:** all 27 previously known N09 checks, from S10 and S11,
including the indexed-color check that caught S11's patch. Also public:
- written requirements:
  - correct gray levels;
  - the palette-mode contract;
  - `/Indexed` samples must stay palette indices;
  - RGB, 1-bit and 8-bit images unchanged;
  - row padding, filtered and unfiltered paths;
- Muse's own two earlier patches and why they failed;
- the exact filter rules.

**What was hidden:** 28 fresh final checks, written and frozen before the
request. Their expected pixels come from a small independent bit packer and
unpacker and a palette lookup, using new sample patterns, widths, heights and
palettes. They ran once, after the public checks passed, and were never shown
or fed back.

**Controls before the request:**
- The baseline fails 15/27 public and 18/28 final checks, and every control
  passes.
- The reject-all patch fails.
- Claude's reference patch passes everything; it was never sent and isn't
  counted.
- Both of Muse's earlier N09 patches fail the S12 public checks. The fresh
  final checks independently catch both failure modes.

**Limits:** lifetime requests 3 and 4 only, counted on the same N09 journal and
marked `S12:` in the metering notes. Money uses the same $70, $10 and $1 limits.

| Lifetime request | Cost | Result |
|---|---|---|
| #3 (first S12) | $0.02382400 | **Verified:** public 27/27, fresh final 28/28. Upstream `test_images` + `test_filters`: 98 passed, with the same 12 failures and 17 skips as the baseline, so no new regressions |

Request #4 wasn't needed.

Muse's patch:
- scales low-bit samples only for `/DeviceGray`, so `/Indexed` samples stay
  palette indices;
- gives those images an identity gray palette in both the filtered and
  unfiltered paths, keeping mode `P`.

N09 in total: 3 requests, $0.05977375.

## Method and safeguards

- **Pinned code:**
  - dateutil `a78cbd81d5d03b5f126eb36edb92bca78972c804`;
  - pypdf `dbe8728eb43380fa10bc338dc932d22b9c091251`.

  Both were the current upstream heads when checked, so every bug reproduced on
  current code, not an old release.
- **Before any model request:** for each case, the unchanged code failed its
  public checks for the reported reason, and every `control_` check passed. A
  generated reject-all patch failed. A reference patch that I (Claude) wrote
  passed every check. That reference is a feasibility control: it was never sent
  to the model and isn't counted as a repair.
- **Frozen plan:** the criteria, the source hashes and the exact task text are in
  `plan.json`. A run refuses to start if any of them changed.
- **What the model saw:** a short symptom description I wrote, the source of the
  allowed functions, and the public search results. It never saw validation
  results, reference patches, issue discussions or the prior fixes.
- **Patch rules:**
  - each patch must match the source hash;
  - it may edit only the named function bodies;
  - the rest of the file must stay AST-identical;
  - no imports, new functions, lambdas or dangerous names;
  - no new statement types or unbounded repetition.
- **Sandbox:** candidates run under Python 3.11 in a deny-by-default macOS
  sandbox:
  - no network or key access;
  - writes only to a fresh temporary folder;
  - CPU, wall-clock and file-size limits;
  - 4-second alarms on hang-prone checks.
- **Budget:** the same $70 ledger as the earlier experiments, with a $10 campaign
  and $1 per-case sublimit. Per-case request counts can't be reset by starting a
  new folder.

## Replacements and rejections

The research shortlist had nine candidates. N07, [pypdf 4277](https://github.com/py-pdf/pypdf/issues/4277),
reproduced: an attribute-form `dc:title` crashes. **It was rejected because the
expected value isn't established.** The issue has no discussion and points only
to an external fork patch, and the XMP rules allow attribute form only for simple
values. [pypdf 4111](https://github.com/py-pdf/pypdf/issues/4111) replaced it as
N10: a maintainer confirmed it, it has a generated reproduction, and it has a
byte-level check.

Before any model call, the first frozen plan was superseded. My first N09
reference regressed the same upstream test, which showed that N09's scope had to
include the unfiltered image path. That scope was widened and the plan
re-frozen; the checks were unchanged. Both earlier folders are kept locally.

## What this does not show

- **Not new discoveries:** these are known public issues, and most have open or
  closed proposed fixes. They are disclosed in the evidence file.
- **Prior fix text:** I read the issue reports. Some include a suggested fix, and
  N05's verified patch is logically equivalent to the one in its issue. That text
  was not in any prompt, but prior training exposure can't be ruled out.
- **Not upstream-accepted:** nothing was submitted upstream. Local checks on
  pinned commits aren't a maintainer review.
- **Not a general secure executor:** this is a narrow patch-task boundary, with
  no hard memory (RSS) guarantee.
- **C33** (pypdf 3978, PDF spacing) is an earlier, separate task. It is not one
  of these nine. Its original paid run ended at the request cap, and the saved
  patch passed only after Codex corrected a filter gap. It re-verifies offline
  (3/3 and 26/26), but it was integration-assisted, not unattended.

## Evidence and replay

- **S12 public evidence:** [verification/s12-n09-last-image-repair.json](verification/s12-n09-last-image-repair.json).
  It holds the exact S12 proposal and patch, the requirements, the earlier
  failures, the controls, the final and upstream results, and N09's totals by
  phase. Replay it offline with
  `python3 -B scripts/public_repairs_s12.py replay --output runs/my-s12-replay`.
- **S11 public evidence:** [verification/s11-two-repairs.json](verification/s11-two-repairs.json).
  It holds the exact S11 proposals and patches, the frozen requirements and
  rules, baselines, old and new outcomes, and cumulative requests, tokens and
  cost by phase. Replay it offline with
  `python3 -B scripts/public_repairs_s11.py replay --output runs/my-s11-replay`.
- **Public evidence:** [verification/s10-nine-public-repairs.json](verification/s10-nine-public-repairs.json).
  It holds, for every attempt, the exact proposals and patches, the task text,
  the baseline and validation summaries, the controls, the costs, prior work and
  the rejection records.
- **Runbook:** [NINE_REPAIRS_RUNBOOK.md](NINE_REPAIRS_RUNBOOK.md). It has the
  tested commands for preparation, the paid run, resume, replay and export.
- **Offline replay from the evidence file**, with no key and no model call. It
  needs the pinned sources and tools prepared as in the runbook:

  ```sh
  python3 -B scripts/public_repairs_replay.py --output runs/my-replay --html
  ```

  This writes `replay.json` and a read-only `replay.html` view.
- **Local-only folders** (not part of the source release):
  - `runs/s10-nine-repairs-02/`: the frozen plan, live attempts and logs;
  - `runs/s10-replay-01/` and `runs/s10-replay-from-evidence-01/`: the replays;
  - `.local/s10-nine/`: the private per-case journals.
