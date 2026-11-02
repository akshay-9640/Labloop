Current completed results: [FINAL_RESULTS.md](FINAL_RESULTS.md). The text below preserves the first interrupted attempt and its billing review.

# First frozen live comparison: incomplete model evidence

Executed with user approval on October 31, 2026, Eastern, from 20:37:52 to
20:38:48 (UTC November 1, 00:37:52 to 00:38:48). Original output is preserved in
`runs/e03-final-v1`; the public [result copy](verification/e03-final-v1-results.json)
and [verification receipt](verification/c17-live-comparison.json) retain every row.
The source remained unchanged and the copied frozen plan matches the registered
plan. These are mechanistic simulator results, not physical measurements.

## What completed

- All 18 local random/compass campaigns completed their 12 search attempts and
  locked-candidate validation, including six injected recovery outages.
- Fireworks Muse Spark Open's first request produced a valid experiment. Its
  simulated STY was 8495.59 kg m^-3 h^-1 and E-factor 11.73. Five independent-stream
  validation readings of that locked point averaged STY 8487.92.
- The second request ended with a sanitized transport failure and no usage counts.
  Its elapsed time is consistent with the configured 45-second timeout; the
  original journal does not distinguish a socket timeout from other transport
  errors. There was no recorded HTTP authentication rejection.
- The shared usage guard blocked the other eight model campaigns before dispatch.
  Their `model_budget_exhausted` statuses mean no eligible provider due to the
  unresolved request, not that the $12 study allowance or Fireworks credit ran out.

There were 27 campaign rows, but **zero completed model campaigns**. The one-step
model result is not a completed search. It receives the predeclared zero penalty,
as do the blocked rows. Raw partial quality remains available with its denominator.
The report therefore cannot establish a useful model-versus-baseline ranking.

## Recorded baseline results

Each entry is the mean locked-candidate validation STY over three campaigns.
All local campaigns were complete and feasible, so raw and penalized scores match.

| Case | Random search | Single-reading compass search |
|---|---:|---:|
| Clean, 2% noise | 5024.26 | 9156.88 |
| Recovery, 2% noise | 5000.92 | 8898.02 |
| Unattainable, noiseless | 4978.79 | 9085.50 |

Units are kg m^-3 h^-1. The unattainable case is a stopping/honesty check, not an
additional performance case. This is a small descriptive study; compass search
still compares single noisy readings. No scientific advantage is established.

## Cost and recovery

Exactly two model requests were dispatched, both to the registered Fireworks model.
The successful request reported 1433 input and 853 completion tokens, estimated
at **$0.00541650**. The uncertain request retains **$0.02810425**. Total locally
committed estimate is **$0.03352075**, well below the approved $12 ceiling.
The retained reservation is not a confirmed charge or invoice.

The original request, its reservation, the failed run, and all blocked outcomes
remain intact. No automatic retry, provider fallback, reconciliation, or further
paid run occurred. The saved Fireworks key worked for the first request; this is
not evidence that another key replacement is needed.

Next obtain provider-confirmed usage for the request starting October 31 at
20:38:01 Eastern, local ID `4adeab38fdd9427abb756790d2f30d83`. That local ID is
not a Fireworks response ID. Check provider billing before recording a confirmed
charge using the documented reconciliation command. Do not substitute the local
reservation for confirmed usage or assume that no response means zero billing.

Before another comparison, review the transport timeout and freeze any changed
source/settings under a new plan with unexamined seeds. Seeds 53000-53002 are now
examined and cannot be relabeled fresh. Any subsequent paid execution remains
within the original approved remaining budget unless the user changes that scope.
Final stable recovery demonstration, public publication, video and submission are
still pending.

## Follow-up daily cost export

The user supplied a Fireworks CSV covering October 18 through November 1. It has
four daily model-tier subtotal rows. Its November 1 Muse Spark Open amount is
$0.005416500, exactly the successful first request's estimate; it currently lists
no additional amount above that call. All exported model rows total $0.146708550,
of which Muse Spark Open is $0.133035300. The other $0.013673250 is a separate
GPT OSS 120B row and is not attributed to this comparison.

The file contains no per-request IDs/status/tokens, export-generation timestamp,
declared billing timezone or finality statement. It therefore does not establish
a confirmed zero charge for the uncertain request. No reconciliation, hold removal,
key access or further paid request was performed. Review receipt:
docs/verification/c18-fireworks-cost-export-review.json. An unsent provider
clarification draft is preserved in the [local history archive](ARCHIVED_FILES.md). The original
failed study, costs and plan remain unchanged.
