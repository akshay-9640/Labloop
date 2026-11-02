# Public PDF text-extraction problem: verified local improvement

November 2, 2026, America/New_York. This is actual PDF processing, separate from
the simulated chemistry application and the earlier dateutil experiment.

## Problem and observed result

Public [pypdf issue 3978](https://github.com/py-pdf/pypdf/issues/3978) reports that
spaces disappear from text extracted from composite-font PDFs. When a font has
no mapped space glyph, the library can use the width of an unrelated CID 32 as
its estimate of a space. The provided minimal PDFs differ only in an unused
width entry, yet the current code extracts different text.

The defect reproduced on main revision
`0447b44c28facc5997d02d41cc7c3bb1cb535647` (version string 6.21.4), downloaded
on November 2. This upstream revision requires Python 3.10+; the optional runner
uses the existing Python 3.11 runtime. LabLoop's base remains Python 3.9 compatible.

| Example | Original code | Saved Muse patch |
|---|---|---|
| Minimal bug PDF | `abcde` | `abc de` |
| Equivalent control PDF | `abc de` | `abc de` |
| Larger supplied PDF, opening words | `Queriesareparsedbeforetheyareplanned.` | `Queries are parsed before they are planned.` |

The candidate uses the library's existing default-width fallback when a Type0
font has no mapped space. It preserves the original `space_char` string and
doesn't delete unrelated character widths. Explicitly mapped spaces still use
their declared widths. This does **not** recover missing font metrics or prove
that all PDF spacing is correct; the issue discussion expressly distinguishes
fallbacks from a complete font-metric solution.

## Actual execution and limits

- Direct Meta `muse-spark-1.3`: **3 requests**, 3,316 input tokens and 10,798
  completion tokens; estimated commitment **$0.05003650**, no unknown outcomes.
  The first response reached its output cap and was rejected but fully metered.
- The next two responses contained patches. A new filter I wrote omitted
  conditional expressions, so both were rejected before execution. The original
  paid run honestly ended `request_limit_reached`; it is preserved unchanged.
- I corrected that integration defect, added a guard test and evaluated the
  already-saved third proposal offline. No additional model call or change to
  the candidate patch was needed. This involved human/assistant integration;
  it is not an unattended end-to-end repair claim.
- **Search: 3/3 pass**, versus 1/3 originally.
- **Prewritten validation: 26/26 pass**, versus 15/26 originally. These include
  plain/layout extraction, unused-width variants and preservation of real spaces.
  Criteria were written before the model proposals and weren't changed. Search
  and validation overlap; do not add them as distinct independent examples.
- **Selected upstream font tests: 28/28 pass on both original and patched code.**
  These are additional post-hoc regressions, not the entire upstream suite.
  Earlier sandbox-harness setup and missing-fixture failures are preserved in
  the logs; the final runs use both required fixtures from the same revision.
- No upstream PR/comment, upload or publication was made. The public report
  mentions an author-fork proposal; that patch source was not inspected or sent
  to Muse. This is a known defect, not a new discovery or proof of no prior work.

The new-investigation commitment, including the earlier dateutil call, is
**$0.05763175**, inside the shared $5 pilot allocation and the user's $70 total
ceiling. No paid compute/search was used. These are public-rate estimates,
not an invoice or a provider account-balance verification. Stop paid calls for
this tested outcome.

## Evidence and offline reproduction

- [Sanitized receipt and exact saved proposal](verification/c33-pypdf-space-repair.json)
- Original run: local `runs/internet-pypdf-3978-01/`, including provenance,
  pre-call plan, original implementation snapshots, baseline and all proposals.
- First offline recheck and upstream logs: local
  `runs/internet-pypdf-3978-recheck-01/`.
- Reproducible final offline recheck: local
  `runs/internet-pypdf-3978-recheck-02/`, with the patch, 3/26 check reports and
  final project regression log. Local PDFs, third-party source and private
  journals are not included in source releases.

With the explicitly downloaded pinned source and the issue's three samples
already present, reproduce the public saved proposal without credentials:

```sh
python3 -B scripts/pdf_space_recheck.py \
  --vendor .local/pypdf-3978-reference \
  --samples runs/internet-pypdf-3978-01 \
  --proposal docs/verification/c33-pypdf-space-repair.json \
  --output runs/my-pdf-recheck
```

Use a new output directory. This optional command requires the tested macOS
`sandbox-exec` and a Python 3.11 executable on PATH. It makes no downloads,
key reads or model requests. Input URLs and SHA-256 values are in the receipt;
third-party PDF redistribution rights have not been established, so the samples
remain local. pypdf's BSD notice is in THIRD_PARTY_NOTICES.md.

The sandbox denies outside reads/writes, candidate writes and network access;
the worker receives a clean environment. CPU, wall and output bounds are applied.
This is a narrow patch task, not a general secure arbitrary-code service, and no
hard resident-memory guarantee is claimed.

The accepted S09 source ZIP and narrated chemistry video remain unchanged.
They predate this experiment and do not include or demonstrate this PDF feature.
