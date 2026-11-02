# Nine public repairs: runbook (S10 and S11)

## Primary commands: replay everything offline

These need the pinned sources and tools from step 1. They read no key and make
no model request.

```sh
# S10: nine saved proposals (plus the separate C33 row)
python3 -B scripts/public_repairs_replay.py --output runs/my-s10-replay --html \
  --c33-vendor .local/pypdf-3978-reference --c33-samples runs/internet-pypdf-3978-01
# S11: the follow-up proposals for N09 and N10, under the S11 criteria
python3 -B scripts/public_repairs_s11.py replay --output runs/my-s11-replay
```

Use these instead of the S10 campaign CLI's `replay`. That CLI refuses to run
on the completed S10 plan because of the documented post-run test-file change.
The S11 sections are near the end of this file.

## S10 campaign steps

Every command below was run on November 2, 2026 on macOS (arm64), from the LabLoop
project root (the folder containing `START_HERE.md`). Only step 5 can spend
money. All the others are offline: they read no key and make no model request.

| Step | Cost | What it does |
|---|---|---|
| 1. Prepare sources | Free (public downloads) | Pinned public dateutil and pypdf checkouts, plus pinned local test tools |
| 2. Check readiness | Free, offline | Verifies the commits, a clean worktree and the tools |
| 3. List and inspect | Free, offline | Cases, scopes, the exact task text the model sees, prior fixes |
| 4. Prepare a campaign | Free, offline | Reproduces each baseline, runs the controls and freezes criteria and sources |
| 5. Run the campaign | **Paid** (direct Meta) | Up to 3 metered `muse-spark-1.3` requests per case |
| 6. Status and resume | Free, offline; a resume is paid | Shows costs and outcomes; a re-run never resets counts |
| 7. Replay | Free, offline | Re-applies the saved proposals to pristine source and measures them now |
| 8. Export evidence | Free, offline | Writes the sanitized public JSON |

Requirements: Python 3.9 for the driver, an explicitly installed `python3.11`
on PATH for the checks, `git`, `uv` and macOS `/usr/bin/sandbox-exec`. The base
LabLoop CLI and its tests stay standard-library only.

## 1. Prepare sources (public, free)

```sh
mkdir -p .local/s10-sources
git clone https://github.com/dateutil/dateutil.git .local/s10-sources/dateutil-head
git -C .local/s10-sources/dateutil-head checkout a78cbd81d5d03b5f126eb36edb92bca78972c804
git clone https://github.com/py-pdf/pypdf.git .local/s10-sources/pypdf-head
git -C .local/s10-sources/pypdf-head checkout dbe8728eb43380fa10bc338dc932d22b9c091251
uv pip install --python python3.11 --target .local/s10-tools 'pillow==12.0.0'
uv pip install --python python3.11 --no-deps --target .local/s10-tools 'freezegun==1.5.5' 'six==1.17.0'
```

pytest 8.4.2 comes from the existing `.local/pypdf-test-tools` folder (see
PDF_SPACE_REPAIR_RESULTS.md). `--no-deps` keeps a released dateutil from
shadowing the candidate under test. These folders are local dependencies and are
never put in a source release.

## 2-3. Readiness, list and inspect (offline)

```sh
python3 -B scripts/public_repairs.py sources
python3 -B scripts/public_repairs.py list
python3 -B scripts/public_repairs.py inspect N03
```

## 4. Prepare and freeze a campaign (offline)

```sh
python3 -B scripts/public_repairs.py prepare --campaign runs/my-s10-campaign
```

For every case, this:
- runs the public search checks, the prewritten validation checks and the
  selected upstream test files on the unchanged pinned source;
- requires at least one non-control search check to fail and every `control_`
  check to pass;
- runs a generated reject-all control, which must fail;
- runs a Claude-written reference patch, a feasibility control that is never
  shown to the model.

It writes `plan.json` with hashes of the driver, checks, references, tests,
scopes and task text. A later run refuses to start if any of them changed. It
takes about 50 seconds.

## 5. Run the bounded paid campaign (spends money)

```sh
python3 -B scripts/public_repairs.py run --campaign runs/my-s10-campaign --allow-paid
```

- **Key:** reads the privately saved direct Meta key only after `--allow-paid`.
  The key is never printed, put in a prompt, exported or passed to a worker.
- **Limits:**
  - 3 requests per case;
  - 6,000 output tokens per request;
  - a 72,000-byte prompt cap.
- **Ledger:** every reservation goes through the same
  `.local/real-world-investigation.sqlite3` used by C29 and C33. It enforces:
  - the $70 total ceiling;
  - a $10 campaign sublimit;
  - a $1 per-case sublimit, keyed by case rather than by folder.
- **Stop rules:**
  - any unknown provider outcome, overrun or provider error retains its full
    reservation and stops the campaign;
  - there are no automatic retries;
  - validation results are never sent back to the model.
- **Concurrency:** a global lock in `.local/s10-nine/` prevents two drivers.

## 6. Status and resume

```sh
python3 -B scripts/public_repairs.py status --campaign runs/my-s10-campaign
```

Re-running step 5 resumes. A case with `outcome.json` is skipped. A stopped case
continues with only its remaining requests, because request counts live in
`.local/s10-nine/<case>/memory.sqlite3`, not in the run folder. A new folder
does not reset them.

## 7. Replay the saved proposals (offline)

```sh
python3 -B scripts/public_repairs.py replay --campaign runs/s10-nine-repairs-02 \
  --output "$PWD/runs/my-s10-replay" --with-c33
```

Pass an absolute `--output`, as shown. In the frozen CLI, `--with-c33` resolves a
relative output against `scripts/` (a known minor bug). The CLI is not edited
because that would change the campaign's frozen hashes.

After the run, `tests/test_public_repairs.py` received a one-line fix so its
sandbox canaries use system temp folders, which exist in any clean copy. That
file is in the frozen hash list, so `run` and `replay` on `runs/s10-nine-repairs-02`
now refuse, as designed. The campaign replay above ran before that edit.

From a release copy, or from the public evidence file alone, use the separate
replay script. It needs no campaign folder, and it requires the driver, checks
and references to match the frozen plan. It reports the test-file change instead
of refusing:

```sh
python3 -B scripts/public_repairs_replay.py --output runs/my-replay --html \
  --c33-vendor .local/pypdf-3978-reference --c33-samples runs/internet-pypdf-3978-01
```

`--sources`, `--tools` and `--test-tools` point it at dependency folders kept
elsewhere. It writes `replay.json` and a read-only `replay.html`. Tested result:
7 `verified_local_repair`, 1 `upstream_regression` (N09), 1 `scope_rejected`
(N10), and C33 `verified_local_repair`.

For each case, replay:
- re-applies the saved model proposal to the pristine pinned source and repeats
  the scope checks;
- re-measures the baseline, the search checks, the validation checks and the
  upstream tests in the sandbox;
- prints the status it measures now, not a stored label.

`--with-c33` also re-runs the earlier C33 PDF-spacing proposal through its own
documented recheck, reported separately with its integration caveat. Use a new
output folder each time.

## 8. Export sanitized evidence (offline)

```sh
python3 -B scripts/public_repairs.py report --campaign runs/s10-nine-repairs-02 \
  --replay runs/my-s10-replay/replay.json --out docs/verification/s10-nine-public-repairs.json
```

## Tests

```sh
python3 -B -m unittest tests.test_public_repairs tests.test_public_repairs_replay -v
python3 -B -m unittest discover -s tests
```

The tests use fake keys and transports and never call a provider. The
sandbox-canary tests run only where `sandbox-exec` and `python3.11` exist.

## Safety boundary

Candidate code runs only in the pinned Python 3.11 under a deny-by-default
macOS sandbox:
- no network;
- no reads outside the system, runtime, candidate and tool folders, so no key
  access;
- writes only to a fresh temporary folder;
- a clean environment;
- CPU, wall-clock and file-size limits, and per-check 4-second alarms for
  hang-prone cases.

Patches must:
- match the frozen source hash;
- edit only the named function bodies, leaving signatures and the rest of the
  file AST-identical;
- pass a grammar filter: no imports, new functions, lambdas or dangerous names,
  and no unbounded repetition or powers unless already present in that body.

This is a narrow patch-task boundary, not a general secure code service. No hard
memory (RSS) limit is guaranteed.

## S11 follow-up for N09 and N10

S11 is a disclosed continuation for the two S10 failures, not a re-run of S10.
S10's outcomes stay terminal and unchanged.

What changed:
- **Stricter filter (Codex finding F1):** imports, `global`/`nonlocal`, lambdas
  and nested functions or classes may only remain as the original, unchanged
  occurrences. Before, any new one was accepted if the function already
  contained one of that type.
- **Explicit rules in the prompt:** the model now receives the exact per-function
  statement and expression rules, plus a written public requirement for each
  case. For N09, that requirement includes the upstream palette-mode contract.
- **New criteria:** new validation checks were written and frozen before any
  S11 request.

```sh
python3 -B scripts/public_repairs_s11.py prepare --campaign runs/my-s11-plan       # offline, ~12 s
python3 -B scripts/public_repairs_s11.py status --campaign runs/s11-two-repairs-01 # offline
python3 -B scripts/public_repairs_s11.py run --campaign runs/my-s11-plan --allow-paid   # PAID
python3 -B scripts/public_repairs_s11.py report --campaign runs/s11-two-repairs-01 \
  --out docs/verification/s11-two-repairs.json                                   # offline
python3 -B scripts/public_repairs_s11.py replay --output runs/my-s11-replay        # offline
```

- **Request caps:** lifetime caps are counted on the same per-case journals S10
  used: 4 requests for N09 and 6 for N10. A new folder can't reset them.
- **Money:** the same ledger, the same $10 campaign limit and the same $1
  per-case limit, with S10's spending already counted.
- **Paths:** all paths are resolved to absolute before use.

## S12: the last N09 attempt

S12 is a disclosed engineering iteration on N09 only, inside its existing
lifetime cap of 4 requests (lifetime requests 3 and 4). It is not a blind or
first-pass evaluation.
- **Public in S12:** every previously known N09 check (S10 and S11), plus an
  explicit requirement to keep `/Indexed` samples as palette indices.
- **Hidden in S12:** only fresh final checks, frozen before any S12 request.
  Their expected pixels come from a small independent bit packer, unpacker and
  palette lookup.
- **Feedback:** public results may be fed back between the two requests. The
  final checks run once, and S12 stops if they or the upstream rule fail.

```sh
python3 -B scripts/public_repairs_s12.py prepare --campaign runs/my-s12-plan        # offline
python3 -B scripts/public_repairs_s12.py status --campaign runs/s12-n09-01          # offline, phase-aware totals
python3 -B scripts/public_repairs_s12.py run --campaign runs/my-s12-plan --allow-paid   # PAID
python3 -B scripts/public_repairs_s12.py report --campaign runs/s12-n09-01 \
  --out docs/verification/s12-n09-last-image-repair.json                            # offline
python3 -B scripts/public_repairs_s12.py replay --output runs/my-s12-replay         # offline
```

S12 metering notes start with `S12:` in the same N09 journal. Use the S12
`status` or `report` for phase totals. The S11 report helper classifies only
S10 and S11, so it must not be re-run to overwrite `s11-two-repairs.json`.
