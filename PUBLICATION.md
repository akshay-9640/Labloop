# Public source boundary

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
