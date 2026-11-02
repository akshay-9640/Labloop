"""Build a curated public source tree, separate from private workspace/media history.

Never initializes Git, reads keys, makes API calls or publishes anything.
Experiment code, criteria and selected evidence are copied byte-for-byte.
Compact public context summaries replace internal conversation/task histories.
"""
import argparse
import hashlib
import json
import re
from pathlib import Path, PurePosixPath

ROOT=Path(__file__).resolve().parents[1]
DOCS=('SCIENCE.md','SCIENCE_REVIEW.md','DASHBOARD_CONTRACT.md','EVALUATION.md',
      'COMPARISON.md','REVIEW_INTEGRATION.md','FINAL_RESULTS.md','FINAL_DEMO_CASE.md',
      'COMPARISON_RESULTS.md','CODE_REPAIR_RESULTS.md','PDF_SPACE_REPAIR_RESULTS.md',
      'NINE_REPAIRS_RESULTS.md','NINE_REPAIRS_RUNBOOK.md','PROVIDERS.md','FIREWORKS.md',
      'BASETEN.md','REASONING_TUNING.md','PROJECT_OVERVIEW.md')
DATA=('EVALUATION_PLAN.json','COMPARISON_PLAN.json','COMPARISON_PLAN_V2.json',
      'COMPARISON_PLAN_V3.json','COMPARISON_PLAN_V4.json','NINE_PUBLIC_PROBLEMS.json')
EVIDENCE=('s10-nine-public-repairs.json','s11-two-repairs.json','s12-n09-last-image-repair.json',
      'c33-pypdf-space-repair.json','c29-direct-muse-code-repair.json','c29-code-repair-plan.json',
      'c29-code-repair-regression.json','e03-final-v4-results.json','e02-internal-results.json',
      'snar-source-crosscheck.json','c22-final-comparison-verification.json','c22-frozen-plan.json')
BAD_PARTS={'.local','.git','runs','handoff-bundles','__pycache__','node_modules','transcripts'}
BAD_SUFFIXES={'.key','.sqlite3','.sqlite','.db','.m4a','.mp4','.wav','.mp3','.zip','.pyc','.pyo'}
LINK=re.compile(r'\[[^\]]*\]\(([^)]+)\)')


def sha(data):return hashlib.sha256(data).hexdigest()


def safe_name(name):
    p=PurePosixPath(name)
    if p.is_absolute() or '..' in p.parts or not p.parts or any(x in BAD_PARTS for x in p.parts):raise ValueError('Unsafe public path: '+name)
    if p.suffix.lower() in BAD_SUFFIXES or p.name.startswith('.env') or p.name=='.DS_Store':raise ValueError('Private/generated file: '+name)
    if 'transcript' in p.name.lower():raise ValueError('Transcript excluded: '+name)
    return p


def scan(name,data):
    safe_name(name)
    if re.search(rb'https://share\.1password\.com/s#[A-Za-z0-9_-]{16,}',data):raise ValueError('One-time credential URL in '+name)
    if re.search(rb'-----BEGIN (?:RSA |EC |OPENSSH )?PRIVATE KEY-----',data):raise ValueError('Private-key material in '+name)
    if re.search(rb'sk-[A-Za-z0-9]{28,}',data):raise ValueError('Possible API credential in '+name)
    # Local account paths do not belong in the portable public snapshot.
    if re.search(rb'/(?:Users|home)/[A-Za-z0-9_.-]+/',data):raise ValueError('Local user path in '+name)


README='''# LabLoop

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
python3 -B -m labloop run --benchmark snar --planner compass-search \\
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
'''


def public_summaries():
    context='''# Public project context

LabLoop is a Meta-powered propose/measure/record/revise experiment agent.
Ten selected public bugs were locally verified: earlier C33 PDF spacing + nine
S10/S11/S12 cases,19 requests/$0.29253700 estimated. Nine-case phase1 was7/9;
S11 verified N10 and failed N09; S12 verified N09 using disclosed prior failures
and fresh checks. These outcomes are immutable known-task evidence, not a blind
benchmark or upstream-accepted contribution. A separate earlier C29 pilot and
simulated chemistry campaigns are also documented. The subtitled165.733s demo
has been reviewed and approved by the builder; public upload/link handled by them.
Private recordings, transcripts, keys, databases, tooling and internal handoff
history are excluded from this public snapshot. No new paid runs are needed.
'''
    return {
      'README.md':README,
      '.gitignore':'__pycache__/\n*.py[cod]\n.DS_Store\n.venv/\n.env\n.env.*\n/.local/\n/runs/\n/handoff-bundles/\n/context-packet.md\n*.sqlite3\n*.sqlite3-shm\n*.sqlite3-wal\n*.m4a\n*.wav\n*.mp4\n*.mp3\n',
      'START_HERE.md':'''# Start here

This is the curated public LabLoop source snapshot, not the author's full local
workspace. Read README.md and docs/CONTEXT.md, docs/DECISIONS.md, docs/TASKS.md,
docs/handoffs/LATEST.md before changes. Run the offline CLI/tests from the root.
Frozen source hashes and recorded evidence must remain distinct from new work.
No paid calls or public claims may be inferred from a proposed task.
''',
      'AGENTS.md':'''# Contributor instructions

Keep Python3.9 standard-library support for the base CLI. Read START_HERE.md and
its context sources. Preserve exact recorded results and experiment-source hashes;
new changes are separate work. Distinguish simulated and real-code measurements.
Never commit keys, run journals, audio, transcripts or dependency caches.
Paid calls require explicit user authorization, bounded usage and accounting;
tests must use fake transports/keys. Run relevant offline tests. Keep upstream
licenses and disclose AI assistance. Do not claim blind or universal superiority.
''',
      'CLAUDE.md':'# Claude entry point\n\nRead AGENTS.md, START_HERE.md and PUBLICATION.md. Keep public source boundaries and recorded evidence intact.\n',
      'docs/CONTEXT.md':context,
      'docs/DECISIONS.md':'''# Public design decisions

- SQLite is authoritative experiment memory; exports are read-only views.
- Models propose; independent executors measure and enforce constraints.
- Count every paid attempt, including rejections and uncertain reservations.
- Frozen validation and upstream regression rules stay separate from feedback.
- S10/S11/S12 are disclosed separate phases; never rewrite earlier failures.
- Optional repair tooling is explicit and excluded from the base install.
- Recordings/private operational history stay out of the public source tree.
''',
      'docs/TASKS.md':'''# Public status

Application, software adapters, recorded experiments and local tests completed.
The builder reviewed and approved the subtitled demo. Repository/video public
URLs and final hackathon submission are handled separately from this snapshot.
No new paid experiment or upstream patch submission is required for this release.
''',
      'docs/handoffs/LATEST.md':context,
      'docs/prompts/CLAUDE_TASK.md':'# Portable review task\n\nRead START_HERE.md. Review the implementation and recorded evidence. Keep testing offline and report actual findings; never infer that a proposed run happened.\n',
      'docs/prompts/MISTRAL_TASK.md':'# Portable review task\n\nRead START_HERE.md. Independently review controls, measurements and evidence. No paid calls. This compatibility prompt does not imply Mistral contributed to the recorded results.\n',
      'docs/handoffs/CLAUDE.md':'''# Scientific implementation context

The native SnAr simulator/optimizer is integrated through Planner/Benchmark and
the CLI. Historical comments saying it is not wired predate integration. The
independent model check covers38 points, not global equivalence; upstream tiny-
concentration zeroing was not copied or separately measured. See docs/SCIENCE.md.
''',
      'docs/handoffs/CLAUDE_CODE_REPAIR_REVIEW.md':'''# Public summary of independent repair review

Claude authored an independent pre-patch invalid-offset regression suite and
offline fake-transport review tests. Codex integrated fixes for sandbox root
read permissions, billing non-finite usage, evaluator output handling, strict
paid opt-in and patch boundaries. The historical model run and later hardening
are distinguished in CODE_REPAIR_RESULTS.md. Full raw development handoffs stay
private; the public code, tests and exact repair evidence are included here.
''',
      'docs/ARCHIVED_FILES.md':'''# Local-only historical artifacts

Raw campaigns, original audio, editing projects, development handoffs, support
drafts and previous release copies are retained privately by the author. They
are not needed for the offline base application and are excluded from this
repository. Historical reports may name local-only paths as provenance; public
receipts include the selected proposals, criteria and outcomes. No keys or raw
model reasoning are published. Use the saved-proposal replay runbook for
reproduction after installing the documented optional third-party dependencies.
''',
      'docs/DEMO.md':'''# Approved hackathon demo

The builder reviewed and approved the subtitled165.733-second,1080p30fps demo
on November2,2026. It uses their real voice at1x and recorded experiment evidence.
It shows ten selected repairs: C33 plus nine S10/S11/S12 tasks. A complete short
calendar-rule description with uncertain wording was removed; the tested rule
is shown accurately on screen. No generated replacement speech was used.
Video upload and the public link are handled by the builder. Raw audio,
transcripts, video files and editing assets are not public source files.
''',
      'web/README.md':'''# Static evidence dashboard

From the repository root, run `python3 -m http.server 8000 --bind 127.0.0.1 --directory web`
and open the printed localhost address. The example buttons load labeled local
simulations/synthetic fixtures; Import JSON can show a recorded exported campaign.
The actual final chemistry snapshot is docs/dashboard-fixtures/muse-final-recovery.json.
No example button executes a model request. For a real local campaign, use
`python3 -m labloop dashboard --run-dir runs/local-demo --port 8000`.

The browser is read-only and renders imported strings as text. It never receives
provider keys or serves a run database. There is no frontend build/dependency step.
Run `node --test web/tests/model.test.js` (22 tests). Optional Chrome checks:
`node scripts/check_dashboard_browser.mjs runs/my-browser-checks`.
''',
      'PUBLICATION.md':'''# Public source boundary

This folder contains application modules, CLI/replay/evaluator scripts, tests,
static dashboard assets, licenses, essential instructions, selected sanitized
experiment evidence and compact public AI context summaries. All experiment
implementation/criteria and selected receipts are copied byte-for-byte; only
public-facing documentation/context is curated. RELEASE_MANIFEST.json records
every file and the generated-summary paths.

Excluded: parent portfolio/Git history, .local/keys or installed tools, account
settings, private databases/run journals, provider authentication diagnostics,
recordings/video files, ASR transcripts, media renderer projects, old task bundles,
cleanup lists, internal conversation history and obsolete narration drafts.

The code still supports context/handoff commands; small public context files and
two target prompts remain because those commands read them. All repair phases
remain because S12 depends on S11/S10. Optional provider adapters remain working
features. Their presence does not imply every provider was used in the demo.

Do not initialize or push the parent portfolio repository. Publish only this
curated tree as its own Git repository. The builder handles video upload and final
submission. Do not publish the private media editing ZIP or original voice.

Run `python3 -B scripts/prepare_submission.py --check .` to verify this snapshot.
Keep new local tests/CLI output outside the public tree while verifying a release.
Tests requiring omitted optional third-party sources/tools skip in a clean copy;
the offline base CLI/dashboard and JavaScript tests need no paid API.
'''
    }


def assemble(root):
    root=Path(root).resolve();entries={};generated=public_summaries()
    names={'LICENSE','THIRD_PARTY_NOTICES.md','pyproject.toml'}
    names.update('docs/'+n for n in DOCS+DATA)
    names.update('docs/verification/'+n for n in EVIDENCE)
    for directory,pattern in [('labloop','*.py'),('scripts','*.py'),('tests','*.py')]:
        names.update(str(p.relative_to(root)) for p in (root/directory).rglob(pattern))
    names.add('scripts/public_repair_references.json');names.add('scripts/check_dashboard_browser.mjs')
    for directory in ['web','docs/dashboard-fixtures']:
        names.update(str(p.relative_to(root)) for p in (root/directory).rglob('*')
                     if p.is_file() and p.suffix in ('.html','.css','.js','.json','.md'))
    for name in sorted(names):
        safe_name(name);p=root/name
        if not p.is_file() or p.is_symlink() or not p.resolve().is_relative_to(root):raise ValueError('Missing or symlinked public input: '+name)
        entries[name]=p.read_bytes()
    entries.update({name:text.encode() for name,text in generated.items()})
    # Close only actual documentation links; never recursively publish internal
    # handoffs, private runs or arbitrary files just because they are referenced.
    for _ in range(6):
        missing=[]
        for name,data in list(entries.items()):
            if not name.endswith('.md'):continue
            for target in LINK.findall(data.decode('utf-8')):
                if target.startswith(('https:','http:','mailto:','#')):continue
                clean=target.split('#')[0].strip('<>');p=(root/PurePosixPath(name).parent/clean).resolve()
                if not p.is_relative_to(root):raise ValueError('Escaping documentation link in '+name)
                rel=str(p.relative_to(root))
                if rel in entries:continue
                if not rel.startswith('docs/verification/') or p.suffix!='.json' or not p.is_file():raise ValueError('Uncurated/broken documentation link: '+name+' -> '+target)
                missing.append((rel,p))
        if not missing:break
        for name,p in missing:
            if p.is_symlink():raise ValueError('Symlinked evidence: '+name)
            entries[name]=p.read_bytes()
    for name,data in entries.items():scan(name,data)
    return entries,sorted(generated)


def check(folder):
    folder=Path(folder).resolve();manifest=json.loads((folder/'RELEASE_MANIFEST.json').read_text());expected=manifest['files']
    actual=set()
    for p in folder.rglob('*'):
        rel=p.relative_to(folder)
        if '.git' in rel.parts or '__pycache__' in rel.parts or p.name=='.DS_Store':continue
        if p.is_file():actual.add(str(rel))
    if actual!=set(expected)|{'RELEASE_MANIFEST.json'}:raise ValueError('Public folder contains missing or extra files.')
    for name,h in expected.items():
        safe_name(name)
        p=folder/name
        if p.is_symlink() or not p.resolve().is_relative_to(folder):raise ValueError('Symlink/escape in public snapshot: '+name)
        data=p.read_bytes();scan(name,data)
        if sha(data)!=h:raise ValueError('Manifest mismatch: '+name)
    return len(expected)


def prepare(output,root=ROOT):
    destination=Path(output)
    if destination.exists():raise ValueError('Use a new public source folder; never overwrite a prior release.')
    entries,generated=assemble(root)
    # No output tree is created until every selected input has passed inspection.
    destination.mkdir(parents=True)
    for name,data in entries.items():
        p=destination/name;p.parent.mkdir(parents=True,exist_ok=True);p.write_bytes(data)
    manifest={'kind':'curated_hackathon_public_source_not_yet_published',
      'files':{name:sha(data) for name,data in sorted(entries.items())},'generated_public_summaries':generated,
      'excluded':['private credentials/storage','run journals','recordings/transcripts/media projects','internal history','portfolio/Git history'],
      'demo':'Builder approved subtitled165.733-second recording; uploads/submission handled separately.'}
    (destination/'RELEASE_MANIFEST.json').write_text(json.dumps(manifest,indent=2)+'\n')
    check(destination)
    return manifest


if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__);group=parser.add_mutually_exclusive_group(required=True)
    group.add_argument('--output');group.add_argument('--check');args=parser.parse_args()
    if args.check:print('Verified public manifest and boundaries:',check(args.check),'files.')
    else:
        m=prepare(args.output);print('Curated public source:',args.output,'files:',len(m['files']),'No Git operation, key read or API request.')
