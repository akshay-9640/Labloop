# LabLoop

An AI experiment agent that proposes a step, runs independent measurements,
records what happened and uses the evidence to plan again. Built for the Meta
Global AI Developer Hackathon by Akshay Kumar Boddu with Claude and Codex help.

## What the demo shows

**Ten selected known public software bugs have locally verified Muse patches:**
one earlier pypdf spacing repair, plus nine additional dateutil/pypdf cases.
Muse Spark 1.3 through Meta's direct API generated the counted repair proposals;
the test executors, not the model, produced the measurements.

| Investigation | Outcome | Requests | Estimated model cost |
|---|---|---:|---:|
| Earlier PDF spacing task | Verified after a filter integration correction | 3 | $0.05003650 |
| Nine additional bugs | 7 verified in S10, N10 in S11, N09 in S12 | 16 | $0.24250050 |
| **These ten selected tasks** | **Verified locally after disclosed iteration** | **19** | **$0.29253700** |

All earlier failed attempts remain in the published evidence. These are known
issues with prior proposed fixes. This is a small application evaluation, not
new bug discovery, a blind/first-pass benchmark or upstream-accepted fixes.
The older dateutil offset pilot is documented separately and is outside this
demo's ten-case total. Costs are local token-rate estimates, not invoices.

The same engine also supports simulated chemical-process experiments. Final
chemistry campaigns used Muse Spark Open via Fireworks; software repairs use
direct Muse Spark 1.3. The chemistry dashboard is an evidence viewer; physical
lab results and general optimizer superiority are not established.

## Demo

The **subtitled 2:45.7 video** uses the builder's real voice and recorded evidence.
The builder has reviewed and approved it. The video is uploaded separately;
its public URL will be added after upload. Raw recordings, transcripts and
video-editing assets are deliberately excluded from this source repository.

## Run offline — no key or dependency installation

Python 3.9+; run from this repository root:

```sh
python3 -B -m labloop run --benchmark snar --planner compass-search \
  --scenario recovery --run-dir runs/local-demo --budget 12 --steps 12 --fixed-budget
python3 -B -m labloop dashboard --run-dir runs/local-demo --port 8000
```

Open the printed localhost URL. Measurements in this example are simulated;
budget exhaustion is a stopping condition rather than success.

```sh
python3 -B -m unittest discover -s tests -v
node --test web/tests/model.test.js
```

Tests use no paid API calls. Tests that require explicitly installed optional
repair sources/tools skip in a clean checkout; see PUBLICATION.md for the
verified source snapshot and what remains outside this repository.

## Inspect and reproduce the software evidence

- [Nine-case results and disclosures](docs/NINE_REPAIRS_RESULTS.md)
- [Pinned sources, optional tools and offline replay commands](docs/NINE_REPAIRS_RUNBOOK.md)
- [Earlier PDF spacing task](docs/PDF_SPACE_REPAIR_RESULTS.md)
- [Scientific model and limitations](docs/SCIENCE.md)
- [Chemistry comparison results](docs/FINAL_RESULTS.md)

For example, once the optional pinned sources/tools are installed as documented:

```sh
python3 -B scripts/public_repairs_replay.py --output runs/replay-s10 --html
python3 -B scripts/public_repairs_s11.py replay --output runs/replay-s11
python3 -B scripts/public_repairs_s12.py replay --output runs/replay-s12
```

These replay saved model proposals without keys or model requests. Candidate
execution uses the tested macOS sandbox and Python 3.11; the base application
remains standard-library Python 3.9. Third-party source trees, test packages
and issue PDF samples are not redistributed in this repository.

## Optional paid model use

Provider adapters are retained as working application features. Paid execution
requires explicit opt-in and enforced request/token/spend limits. Existing
results need no new paid calls. Keys belong in environment variables or private,
ignored `.local/keys/`, never in Git or a shared transcript.

| Provider | Environment variable | Recorded role |
|---|---|---|
| Direct Meta | `MODEL_API_KEY` | Muse Spark 1.3 software-repair proposals |
| Fireworks | `FIREWORKS_API_KEY` | Muse Spark Open chemistry planner |
| Baseten | `BASETEN_API_KEY` | Optional adapter; hackathon checks returned401, route disabled |

Environment variables override saved keys. Modal is not connected as an
execution adapter. See [provider setup](docs/PROVIDERS.md).

## Contributions and attribution

LabLoop's engine, persistent notebook, provider/budget controls, simulator port,
dashboard, repair harnesses and evaluation were developed for the hackathon.
Claude and Codex assisted with implementation, tests, reviews and documentation;
Claude-authored reference patches were feasibility controls and were not counted
as Muse repairs. Muse supplied the runtime proposals described in the evidence.
SnAr equations come from attributed MIT-licensed Summit; dateutil and pypdf
excerpts retain their upstream notices. See [THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md).

MIT license for original LabLoop code. No physical lab/customer-savings/global-
optimum claim, upstream PR or acceptance is implied by local verification.
