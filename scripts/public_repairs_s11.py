"""S11 follow-up CLI for N09/N10. Only `run --allow-paid` can spend; all other commands are offline.

  prepare --campaign DIR | run --campaign DIR --allow-paid | status --campaign DIR
  report --campaign DIR --out JSON | replay --evidence JSON --output DIR
All paths are resolved to absolute before use.
"""
import argparse
import fcntl
import json
import sys
from decimal import Decimal
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from labloop import public_repairs as s10  # noqa: E402
from labloop import public_repairs_s11 as s11  # noqa: E402


def lock():
    s10.PRIVATE.mkdir(parents=True, exist_ok=True, mode=0o700)
    handle = (s10.PRIVATE / 'driver.lock').open('a')
    try:
        fcntl.flock(handle, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except BlockingIOError:
        raise SystemExit('Another S10/S11 driver holds the exclusive lock.')
    return handle


def money():
    budget = s10.CampaignBudget(s11.LEDGER)
    try:
        return {'investigation': budget.summary(), 'campaign': budget.campaign_summary()}
    finally:
        budget.db.close()


def journal_rows(case):
    """Read-only view of the shared per-case journal, split into S10 and S11 rows."""
    db = s10.case_journal(case)
    try:
        rows = db.execute('SELECT attempt,status,prompt_tokens,completion_tokens,committed_usd,note FROM model_requests ORDER BY attempt').fetchall()
    finally:
        db.close()
    phases = {}
    for _, status, pt, ct, usd, note in rows:
        phase = 'S11' if (note or '').startswith('S11') else 'S10'
        p = phases.setdefault(phase, {'requests': 0, 'prompt_tokens': 0, 'completion_tokens': 0, 'estimated_usd': '0', 'statuses': []})
        p['requests'] += 1
        p['prompt_tokens'] += pt or 0
        p['completion_tokens'] += ct or 0
        p['estimated_usd'] = str(Decimal(p['estimated_usd']) + Decimal(usd))
        p['statuses'].append(status)
    return phases


def cmd_status(args):
    print(json.dumps(money(), indent=2))
    for case in s11.CASES:
        out = args.campaign / case / 'outcome.json'
        print(case, json.loads(out.read_text())['status'] if out.exists() else 'not_run', json.dumps(journal_rows(case)))


def cmd_report(args):
    plan = json.loads((args.campaign / 'plan.json').read_text())
    s10_evidence = json.loads((ROOT / 'docs/verification/s10-nine-public-repairs.json').read_text())
    cases = {}
    for case in s11.CASES:
        folder = args.campaign / case
        outcome = json.loads((folder / 'outcome.json').read_text()) if (folder / 'outcome.json').exists() else {}
        attempts = []
        for path in sorted(folder.glob('attempt-*-proposal.json')):
            saved = json.loads(path.read_text())
            n = path.name[8:10]
            search = folder / ('attempt-%s-search.json' % n)
            patch = folder / ('attempt-%s.patch' % n)
            attempts.append({'lifetime_request': saved['lifetime_request'], 'reply': saved['status'], 'proposal': saved['proposal'],
                             'patch': patch.read_text() if patch.exists() else None,
                             'search_feedback': json.loads(search.read_text())['feedback'] if search.exists() else None})
        validation = folder / 'validation.json'
        old = s10_evidence['cases'][case]
        cases[case] = {'issue': old['issue'], 'prior_proposed_fixes': old['prior_proposed_fixes'],
                       's10_terminal_status_unchanged': old['live_status'], 's10_attempts': old['attempts'],
                       's11_plan': plan['cases'][case], 's11_status': outcome.get('status', 'not_run'),
                       'selected_lifetime_request': outcome.get('selected_lifetime_request'), 's11_attempts': attempts,
                       's11_validation_and_upstream': json.loads(validation.read_text()) if validation.exists() else None,
                       'cumulative_by_phase': journal_rows(case), 'lifetime_cap': s11.LIFETIME_CAPS[case],
                       # For the evidence replay: selected/last S11 proposal and scope hash.
                       'scope_sha256': plan['cases'][case]['scope_sha256'],
                       'attempts': [{'lifetime_request': a['lifetime_request'], 'proposal': a['proposal']} for a in attempts]}
    evidence = {'kind': 's11_two_repairs_evidence', 'phase': 'S11', 'plan_created_at_utc': plan['created_at_utc'],
                'continuation_of': plan['continuation_of'], 'why': plan['why'], 'success_rule': plan['success'],
                'model': plan['model'], 'provider': plan['provider'], 'lifetime_request_caps': plan['lifetime_request_caps'],
                'frozen_sources_at_plan': plan['frozen_sources'], 'spending': money(), 'cases': cases,
                's10_counts_unchanged': s10_evidence['live_status_counts'],
                'scope_limits': 'Disclosed follow-up after S10, not first-pass or blind; known issues with prior proposed fixes; '
                                'local checks on pinned commits; no new-regression rule, not all-upstream-pass.',
                'published': False}
    s10.save(args.out, evidence)
    print('Wrote', args.out, {c: v['s11_status'] for c, v in cases.items()})


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest='cmd', required=True)
    for name in ('prepare', 'run', 'status', 'report'):
        p = sub.add_parser(name)
        p.add_argument('--campaign', required=True, type=lambda v: Path(v).resolve())
    sub.choices['run'].add_argument('--allow-paid', action='store_true', help='Explicit opt-in to metered direct Meta requests.')
    sub.choices['run'].add_argument('--case', nargs='*', choices=s11.CASES)
    sub.choices['report'].add_argument('--out', required=True, type=lambda v: Path(v).resolve())
    p = sub.add_parser('replay')
    p.add_argument('--evidence', default=str(ROOT / 'docs/verification/s11-two-repairs.json'), type=lambda v: Path(v).resolve())
    p.add_argument('--output', required=True, type=lambda v: Path(v).resolve())
    p.add_argument('--sources'); p.add_argument('--tools'); p.add_argument('--test-tools')
    args = ap.parse_args()
    if args.cmd == 'status':
        return cmd_status(args)
    if args.cmd == 'replay':
        for name, attr in (('sources', 'SOURCES'), ('tools', 'TOOLS'), ('test_tools', 'TEST_TOOLS')):
            if getattr(args, name):
                setattr(s10, attr, Path(getattr(args, name)).resolve())
        result = s11.replay(json.loads(args.evidence.read_text()), args.output)
        print(json.dumps({c: r['status'] for c, r in result['cases'].items()}))
        return
    handle = lock()
    try:
        if args.cmd == 'prepare':
            s11.prepare(args.campaign)
        elif args.cmd == 'run':
            s11.run(args.campaign, args.allow_paid is True, args.case)
        elif args.cmd == 'report':
            cmd_report(args)
    finally:
        handle.close()


if __name__ == '__main__':
    main()
