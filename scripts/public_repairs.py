"""S10 nine-public-repair campaign CLI. Only `run --allow-paid` can spend; everything else is offline.

  sources | list | inspect CASE | prepare | run --allow-paid | status | replay | report
"""
import argparse
import fcntl
import json
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from labloop import public_repairs as pr  # noqa: E402


def lock():
    pr.PRIVATE.mkdir(parents=True, exist_ok=True, mode=0o700)
    handle = (pr.PRIVATE / 'driver.lock').open('a')
    try:
        fcntl.flock(handle, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except BlockingIOError:
        raise SystemExit('Another S10 driver holds the exclusive lock; refusing to run concurrently.')
    return handle


def outcome(folder, case):
    path = Path(folder) / case / 'outcome.json'
    return json.loads(path.read_text()) if path.exists() else None


def cmd_list(args):
    for case, spec in sorted(pr.CASES.items()):
        state = ''
        if args.campaign:
            o = outcome(args.campaign, case)
            state = o['status'] if o else 'not_run'
        print('%s  %-18s #%-5d %-22s %s' % (case, spec['repo'], spec['issue'], state,
                                            ', '.join('%s:%s' % s for s in spec['scope'])))
    for item in pr.REJECTED:
        print('%s  rejected: %s' % (item['id'], item['issue']))


def cmd_inspect(args):
    spec = pr.CASES[args.case]
    files = pr.read_scope(args.case)
    print(json.dumps({'case': args.case, 'issue': pr._I % (spec['repo'], spec['issue']), 'task_given_to_model': spec['task'],
                      'prior_proposed_fixes': [pr._P % (spec['repo'], n) + ' (' + s + ')' for n, s in spec['prior']],
                      'checkout': pr.CHECKOUTS[spec['checkout']], 'scope_sha256': pr.scope_sha(files),
                      'editable': [{k: v for k, v in s.items() if k != 'source'} | {'lines': s['source'].count('\n') + 1}
                                   for s in pr.segments(args.case, files)],
                      'upstream_tests': spec['tests']}, indent=2))


def cmd_status(args):
    folder = Path(args.campaign)
    budget = pr.CampaignBudget(pr.ROOT / '.local/real-world-investigation.sqlite3')
    try:
        print(json.dumps({'investigation': budget.summary(), 'campaign': budget.campaign_summary()}, indent=2))
    finally:
        budget.db.close()
    for case in sorted(pr.CASES):
        o = outcome(folder, case)
        attempts = len(list((folder / case).glob('attempt-*-proposal.json'))) if (folder / case).exists() else 0
        print('%s %-26s attempts=%d cost=%s' % (case, o['status'] if o else 'not_run', attempts,
                                                o and o['usage']['estimated_committed_usd']))


def cmd_replay(args):
    result = pr.replay(args.campaign, args.output, args.case)
    if args.with_c33:
        out = Path(args.output) / 'c33'
        proc = subprocess.run([sys.executable, '-B', str(ROOT / 'scripts/pdf_space_recheck.py'),
                               '--vendor', str(ROOT / '.local/pypdf-3978-reference'),
                               '--samples', str(ROOT / 'runs/internet-pypdf-3978-01'),
                               '--proposal', str(ROOT / 'docs/verification/c33-pypdf-space-repair.json'),
                               '--output', str(out)], cwd=str(ROOT / 'scripts'), capture_output=True, text=True)
        c33 = json.loads((out / 'outcome.json').read_text()) if (out / 'outcome.json').exists() else {'status': 'replay_error', 'stderr': proc.stderr[-500:]}
        result['c33'] = {'issue': 'https://github.com/py-pdf/pypdf/issues/3978', 'measured': c33, 'new_paid_calls': 0,
                         'caveat': 'Earlier C33 task: its paid run ended at the request cap after scope rejections; Codex corrected '
                                   'a missing IfExp grammar case, then replayed saved proposal 3 offline. Integration-assisted, '
                                   'not unattended end to end. Not one of the nine new cases.'}
        pr.save(Path(args.output) / 'replay.json', result)
        print('C33 (separate, integration-assisted):', c33.get('status'))
    print(json.dumps(result['measured_counts']))


def cmd_report(args):
    """Sanitized public evidence from a frozen plan, live outcomes and an offline replay (no key, no call)."""
    folder = Path(args.campaign)
    plan = json.loads((folder / 'plan.json').read_text())
    replay = json.loads(Path(args.replay).read_text())
    budget = pr.CampaignBudget(pr.ROOT / '.local/real-world-investigation.sqlite3')
    try:
        money = {'investigation': budget.summary(), 'campaign': budget.campaign_summary()}
    finally:
        budget.db.close()
    cases = {}
    for case, item in sorted(plan['cases'].items()):
        o = outcome(folder, case) or {}
        attempts = []
        for path in sorted((folder / case).glob('attempt-*-proposal.json')):
            saved = json.loads(path.read_text())
            n = path.name[8:10]
            search = folder / case / ('attempt-%s-search.json' % n)
            attempts.append({'attempt': int(n), 'reply': saved['status'], 'proposal': saved.get('proposal'),
                             'search_feedback': json.loads(search.read_text())['feedback'] if search.exists() else None})
        validation = folder / case / 'validation.json'
        cases[case] = {k: item[k] for k in ('issue', 'prior_proposed_fixes', 'checkout_commit', 'scope', 'scope_sha256',
                                            'upstream_tests', 'baseline', 'reject_all_control', 'claude_reference_control')}
        cases[case].update(task_given_to_model=pr.CASES[case]['task'], live_status=o.get('status', 'not_run'),
                           live_selected_attempt=o.get('selected_attempt'), live_usage=o.get('usage'), attempts=attempts,
                           live_validation=json.loads(validation.read_text()) if validation.exists() else None,
                           replay=replay['cases'].get(case))
    counts = {}
    for c in cases.values():
        counts[c['live_status']] = counts.get(c['live_status'], 0) + 1
    evidence = {'kind': 's10_nine_public_repairs_evidence', 'generated_from': {'plan_created_at_utc': plan['created_at_utc'],
                'replay_created_at_utc': replay['created_at_utc']},
                'model': plan['model'], 'provider': plan['provider'], 'limits': {k: plan[k] for k in (
                    'max_requests_per_case', 'max_output_tokens', 'prompt_cap_bytes', 'hard_ceiling_usd',
                    'campaign_ceiling_usd', 'case_ceiling_usd', 'stage')},
                'checkouts': {k: {'url': v['url'], 'commit': v['commit']} for k, v in plan['checkouts'].items()},
                'frozen_sources_at_plan': plan['frozen_sources'], 'success_rule': plan['success'],
                'rejected_candidates': plan['rejected_candidates'], 'live_status_counts': counts,
                'replay_measured_counts': replay['measured_counts'], 'c33_separate': replay.get('c33'),
                'spending': money, 'cases': cases,
                'scope_limits': 'Known public issues with disclosed prior proposed fixes; local verification on pinned '
                                'commits only; not upstream-accepted, not new discoveries, not a general secure executor.',
                'published': False}
    pr.save(args.out, evidence)
    print('Wrote', args.out, json.dumps(counts))


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest='cmd', required=True)
    sub.add_parser('sources')
    p = sub.add_parser('list'); p.add_argument('--campaign')
    p = sub.add_parser('inspect'); p.add_argument('case', choices=sorted(pr.CASES))
    for name in ('prepare', 'run', 'status'):
        p = sub.add_parser(name); p.add_argument('--campaign', required=True)
        if name != 'status':
            p.add_argument('--case', nargs='*', choices=sorted(pr.CASES))
    sub.choices['run'].add_argument('--allow-paid', action='store_true', help='Explicit opt-in to metered direct Meta requests.')
    p = sub.add_parser('replay'); p.add_argument('--campaign', required=True); p.add_argument('--output', required=True)
    p.add_argument('--case', nargs='*', choices=sorted(pr.CASES)); p.add_argument('--with-c33', action='store_true')
    p = sub.add_parser('report'); p.add_argument('--campaign', required=True); p.add_argument('--replay', required=True)
    p.add_argument('--out', required=True)
    args = ap.parse_args()
    if args.cmd == 'sources':
        print(json.dumps(pr.verify_sources(), indent=2))
    elif args.cmd == 'list':
        cmd_list(args)
    elif args.cmd == 'inspect':
        cmd_inspect(args)
    elif args.cmd == 'status':
        cmd_status(args)
    else:
        handle = lock()
        try:
            if args.cmd == 'prepare':
                pr.prepare(args.campaign, args.case)
            elif args.cmd == 'run':
                pr.run(args.campaign, args.allow_paid is True, args.case)
            elif args.cmd == 'replay':
                cmd_replay(args)
            elif args.cmd == 'report':
                cmd_report(args)
        finally:
            handle.close()


if __name__ == '__main__':
    main()
