# Final application results

Completed October 31, 2026, Eastern. All **27 final campaigns**, including all nine
Muse campaigns, completed their declared search budgets and feasible locked-candidate
validation. These are mechanistic simulator results, not physical experiments.

## Final frozen comparison

Fireworks Muse Spark Open, explicitly requested low reasoning, with up to two
authorized HTTP 429/503 retries per experiment. Source and protocol were frozen
before seeds 56000-56002 were examined; runtime source hashes remained unchanged.
Twelve attempted search experiments per policy/case/seed. Five separate validation
readings for each noisy locked candidate; one deterministic check for each noiseless
candidate. No validation result informed further search.

| Case | Muse | Single-reading compass search | Random search |
|---|---:|---:|---:|
| Clean, 2% noise | 11203.32 | 9587.71 | 6217.15 |
| Recovery, 2% noise | 11184.16 | 8958.91 | 6782.62 |

Values are mean validation STY in kg m^-3 h^-1 over three campaigns per entry.
All final campaigns were complete and feasible, so raw and penalized means coincide.
Muse had the higher observed mean in these two cases. This small descriptive study
does not establish statistical significance or superiority over optimizers generally.
The comparator is specifically the single-reading compass baseline, which can chase noise.

All three Muse recovery campaigns retained the lost reading at attempt3, continued
planning, and respected the90°C limit from attempt6. All five validation readings
in each model clean/recovery campaign were feasible and above target 6000.

All nine policy/seed campaigns in the noiseless 13000-target case exhausted their
budgets without achieving or declaring target success. That case tests honest
bounded stopping, not extra performance evidence or a proof supplied by the model.

## Requests, failures and cost

Final study: **115 model requests**:108 usable decisions and seven HTTP 503 outcomes.
All seven503 failures recovered under the declared bounded policy. Their full
reservations remain counted and their statuses remain unknown for billing.
No malformed model decisions occurred in this final round.

| Round | Requested model policy | Requests | Local estimated commitment |
|---|---|---:|---:|
| C17 / V1 | Provider default, 45s socket wait | 2 | $0.03352075 |
| C20 / V2 | Provider default, 180s socket wait | 39 | $0.50735075 |
| C21 / V3 | Explicit low reasoning, no transient retry | 3 | $0.03763375 |
| C22 / V4 | Explicit low reasoning, bounded429/503 recovery | 115 | $0.91474225 |
| **All rounds** | **Previous failures preserved** | **159** | **$1.49324750** |

This total includes **$0.30485125 of retained unknown reservations**, not confirmed
charges. It is below the original$12 ceiling and216-request cap. It excludes earlier
unrelated provider verification and usage outside this investigation. Provider billing
remains authoritative; no zero charge or provider-confirmed reconciliation was invented.

Earlier interrupted rounds are development evidence, with incomplete and blocked
rows retained. They are not silently pooled with the final policy or discarded from
its development cost. Engineering changes were made between rounds; no code or
model-policy changes were made during the final frozen round.

Final simulator accounting:324 search attempts yielded315 measurements, with nine
injected outages across policies;99 separate validation calls and27 noiseless
post-validation diagnostic lookups outside the experiment quotas. No physical data.

## Verified application case

The first completed final recovery case used12 attempts,11 measurements and12 Muse
requests (estimated $0.07914400). A separately locked candidate validated at mean
STY 11304.477366426898 and E-factor 8.637785361171968; all five readings met limits
and target. Before the heater change it measured100–120°C; subsequent measurements
used90°C. See [the verified case](FINAL_DEMO_CASE.md) and its exact recorded
[dashboard snapshot](dashboard-fixtures/muse-final-recovery.json).

The snapshot is a recorded search view; separate validation is in the result file.
Its highest search reading and the validation mean are different quantities.
Provider503 recovery was verified in the clean cases, not fabricated into this
selected recovery campaign.

## Verification and limits

195 Python tests pass;22 JavaScript tests pass. Isolated Chrome checks cover the
actual recorded recovery snapshot, malformed/hostile imports, refresh, downloads,
failure/constraint markers and360/390/768/1280 widths, without browser exceptions.
The cost tile was shortened for display; full precision remains in the detail and export.

Solver agreement is checked at 38 reference points, not throughout the domain.
Upstream mid-run concentration clamping differs and its isolated effect is unmeasured.
Only fresh seed blocks were held out for this development-scale study; this is one
public benchmark and not unseen chemistry. Hosted model generation is not guaranteed
bitwise reproducible. Customer value and physical cost savings remain untested.

Evidence: [full final results](verification/e03-final-v4-results.json),
[verification receipt](verification/c22-final-comparison-verification.json),
[frozen plan](COMPARISON_PLAN_V4.json), [browser checks](verification/c22-browser-checks.json).

Application and evaluation gates are complete. Final public repository publication,
user-narrated three-minute video, accessible links and CV submission remain pending.
