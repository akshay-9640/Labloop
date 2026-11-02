"""Offline replay of the nine saved S10 proposals from the public evidence JSON (no key, no API call).

Works from a clean release copy: point --sources/--tools/--test-tools at the pinned
local dependencies. Each row's status is measured now in the sandbox, never copied
from the stored label. Optionally writes a read-only HTML view of the measurements.
Separate from the frozen campaign driver, whose hashes stay unchanged.
"""
import argparse
import html
import json
import sys
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from labloop import public_repairs as pr  # noqa: E402


# The test module was frozen too, but it doesn't define what is measured. It received a
# documented post-run clean-copy fix (canary temp folders); every other frozen file must match.
NOT_CRITERIA = {'tests/test_public_repairs.py'}


def chosen(case):
    attempts = case['attempts']
    if case.get('live_selected_attempt'):
        return next(a for a in attempts if a['attempt'] == case['live_selected_attempt'])
    usable = [a for a in attempts if a.get('proposal')]
    return usable[-1] if usable else None


def replay(evidence, output):
    if output.exists():
        raise ValueError('Use a new output folder; previous evidence is preserved.')
    frozen = pr.frozen_sources()
    changed = sorted(k for k, v in evidence['frozen_sources_at_plan'].items() if frozen.get(k) != v)
    if set(changed) - NOT_CRITERIA:
        raise ValueError('Campaign code/criteria differ from the frozen plan: ' + ', '.join(changed))
    output.mkdir(parents=True)
    rows = {}
    for name, case in sorted(evidence['cases'].items()):
        files = pr.read_scope(name)
        if pr.scope_sha(files) != case['scope_sha256'] or pr.git_head(name) != case['checkout_commit']:
            raise ValueError('Pinned source differs for ' + name)
        base = pr.materialize(name, output / ('baseline-' + name))
        search0 = pr.measure(name, base, 'search', output)
        upstream0 = pr.measure(name, base, 'upstream', output)
        pr.shutil.rmtree(base, ignore_errors=True)
        attempt = chosen(case)
        row = {'issue': case['issue'], 'prior_proposed_fixes': case['prior_proposed_fixes'],
               'baseline_search_now': pr.summarize(search0), 'live_usage_usd': (case.get('live_usage') or {}).get('estimated_committed_usd'),
               'live_requests': (case.get('live_usage') or {}).get('request_attempts'), 'new_paid_calls': 0}
        if attempt is None:
            row['status'] = 'no_saved_proposal'
        else:
            proposal = pr.Proposal(**attempt['proposal'])
            row.update(attempt=attempt['attempt'], hypothesis=proposal.hypothesis)
            try:
                patched = pr.apply_patch(name, files, proposal)
            except ValueError as error:
                row.update(status='scope_rejected', reason=str(error))
            else:
                result = pr.evaluate(name, patched, output, 'replay-' + name, upstream_baseline=upstream0)
                row.update(status=result['status'], patch=pr.diff(files, patched), search=pr.summarize(result['search']),
                           validation=result['validation'] and pr.summarize(result['validation']),
                           upstream=pr.upstream_summary(result['upstream']), upstream_regressions=result['regressed'])
        rows[name] = row
        print('%s %-24s search %s/%s validation %s/%s regressions %s' % (
            name, row['status'], (row.get('search') or {}).get('passed'), (row.get('search') or {}).get('checks'),
            (row.get('validation') or {}).get('passed'), (row.get('validation') or {}).get('checks'),
            row.get('upstream_regressions')))
    counts = {}
    for row in rows.values():
        counts[row['status']] = counts.get(row['status'], 0) + 1
    return {'kind': 's10_offline_replay_from_evidence', 'created_at_utc': datetime.now(timezone.utc).isoformat(),
            'new_paid_calls': 0, 'measured_counts': counts, 'cases': rows,
            'frozen_files_changed_since_plan': changed}


def c33(result, output, vendor, samples):
    import subprocess
    out = output / 'c33'
    subprocess.run([sys.executable, '-B', str(ROOT / 'scripts/pdf_space_recheck.py'), '--vendor', str(vendor),
                    '--samples', str(samples), '--proposal', str(ROOT / 'docs/verification/c33-pypdf-space-repair.json'),
                    '--output', str(out)], cwd=str(ROOT / 'scripts'), capture_output=True, text=True)
    measured = json.loads((out / 'outcome.json').read_text()) if (out / 'outcome.json').exists() else {'status': 'replay_error'}
    result['c33'] = {'issue': 'https://github.com/py-pdf/pypdf/issues/3978', 'measured': measured, 'new_paid_calls': 0,
                     'caveat': 'Earlier separate task, integration-assisted: Codex corrected a missing IfExp grammar case, '
                               'then replayed saved proposal 3 offline. Not one of the nine new cases.'}
    print('C33 (separate, integration-assisted):', measured.get('status'))


def page(result, evidence):
    e = html.escape
    rows = []
    for name, row in sorted(result['cases'].items()):
        failing = [r['name'] for r in row['baseline_search_now'].get('results', []) if not r['ok']]
        verdict = row['status'] == 'verified_local_repair'
        rows.append(
            '<section class="case"><h2>%s <span class="%s">%s</span></h2>'
            '<p><a href="%s">%s</a> · prior proposed fixes: %s</p>'
            '<p><b>Before (pinned source, measured now):</b> failing public checks: %s</p>'
            '<p><b>Saved Muse proposal</b> (attempt %s of %s; recorded cost $%s): %s</p><pre>%s</pre>'
            '<p><b>After (measured now):</b> search %s/%s · validation %s/%s · upstream regressions: %s</p></section>' % (
                e(name), 'ok' if verdict else 'bad', e(row['status']), e(row['issue']), e(row['issue']),
                e(', '.join('%s (%s)' % (p['url'].rsplit('/', 1)[1], p['state']) for p in row['prior_proposed_fixes'])),
                e(', '.join(failing) or 'none'), e(str(row.get('attempt'))), e(str(row.get('live_requests'))),
                e(str(row.get('live_usage_usd'))), e(row.get('hypothesis', '')), e(row.get('patch', row.get('reason', ''))),
                e(str((row.get('search') or {}).get('passed'))), e(str((row.get('search') or {}).get('checks'))),
                e(str((row.get('validation') or {}).get('passed'))), e(str((row.get('validation') or {}).get('checks'))),
                e(', '.join(row.get('upstream_regressions') or []) or ('none' if row.get('upstream_regressions') == [] else 'not run'))))
    c = result.get('c33')
    extra = ('<section class="case"><h2>C33 (separate earlier task) <span>%s</span></h2><p>%s</p></section>'
             % (e(c['measured'].get('status', '')), e(c['caveat'])) if c else '')
    return ('<!doctype html><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">'
            '<title>LabLoop public repairs replay</title><style>:root{--bg:#fff;--fg:#1b1b1b;--muted:#5a5a5a;--ok:#1a7f37;--bad:#b42318;--code:#f4f4f4}'
            '@media (prefers-color-scheme:dark){:root{--bg:#141414;--fg:#ececec;--muted:#a8a8a8;--ok:#4ac26b;--bad:#ff7b72;--code:#222}}'
            'body{background:var(--bg);color:var(--fg);font:15px/1.5 system-ui,sans-serif;max-width:960px;margin:0 auto;padding:16px}'
            'a{color:inherit}pre{background:var(--code);padding:12px;overflow:auto;font-size:13px}.ok{color:var(--ok)}.bad{color:var(--bad)}'
            '.case{border-top:1px solid var(--muted);padding-top:8px}p.note{color:var(--muted)}</style>'
            '<h1>LabLoop: nine public repairs, offline replay</h1><p class="note">Recorded proposals re-applied to pinned public '
            'source and measured in a local sandbox at %s. No model request was made for this page. Local verification on '
            'pinned commits only; prior proposed fixes exist; not upstream-accepted. Measured: %s</p>%s%s'
            % (e(result['created_at_utc']), e(json.dumps(result['measured_counts'])), ''.join(rows), extra))


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument('--evidence', default=str(ROOT / 'docs/verification/s10-nine-public-repairs.json'))
    ap.add_argument('--output', required=True)
    ap.add_argument('--sources', help='folder with dateutil-head/ and pypdf-head/ (default .local/s10-sources)')
    ap.add_argument('--tools', help='pinned Pillow/freezegun/six folder (default .local/s10-tools)')
    ap.add_argument('--test-tools', help='pinned pytest folder (default .local/pypdf-test-tools)')
    ap.add_argument('--c33-vendor', help='pinned pypdf for the separate C33 replay')
    ap.add_argument('--c33-samples', help='local C33 sample PDFs folder')
    ap.add_argument('--html', action='store_true', help='also write a read-only replay.html')
    args = ap.parse_args()
    for name, attr in (('sources', 'SOURCES'), ('tools', 'TOOLS'), ('test_tools', 'TEST_TOOLS')):
        if getattr(args, name):
            setattr(pr, attr, Path(getattr(args, name)).resolve())
    evidence = json.loads(Path(args.evidence).read_text())
    output = Path(args.output).resolve()
    result = replay(evidence, output)
    if args.c33_vendor and args.c33_samples:
        c33(result, output, Path(args.c33_vendor).resolve(), Path(args.c33_samples).resolve())
    pr.save(output / 'replay.json', result)
    if args.html:
        (output / 'replay.html').write_text(page(result, evidence))
    print(json.dumps(result['measured_counts']))


if __name__ == '__main__':
    main()
