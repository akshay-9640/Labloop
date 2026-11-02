"""S12 CLI: last N09 attempt. Only `run --allow-paid` can spend; everything else is offline.

  prepare --campaign DIR | run --campaign DIR --allow-paid | status --campaign DIR
  report --campaign DIR --out JSON | replay --evidence JSON --output DIR
All paths are resolved to absolute before use.
"""
import argparse
import fcntl
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from labloop import public_repairs as s10  # noqa: E402
from labloop import public_repairs_s12 as s12  # noqa: E402

ABS = lambda v: Path(v).resolve()  # noqa: E731


def lock():
    s10.PRIVATE.mkdir(parents=True, exist_ok=True, mode=0o700)
    handle = (s10.PRIVATE / 'driver.lock').open('a')
    try:
        fcntl.flock(handle, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except BlockingIOError:
        raise SystemExit('Another S10/S11/S12 driver holds the exclusive lock.')
    return handle


def money():
    budget = s10.CampaignBudget(s12.LEDGER)
    try:
        return {'investigation': budget.summary(), 'campaign': budget.campaign_summary()}
    finally:
        budget.db.close()


def phases():
    db = s10.case_journal(s12.CASE)
    try:
        return s12.by_phase(db)
    finally:
        db.close()


def report(campaign, out):
    plan = json.loads((campaign / 'plan.json').read_text())
    folder = campaign / s12.CASE
    outcome = json.loads((folder / 'outcome.json').read_text()) if (folder / 'outcome.json').exists() else {}
    attempts = []
    for path in sorted(folder.glob('attempt-*-proposal.json')):
        saved = json.loads(path.read_text())
        n = path.name[8:10]
        public, patch = folder / ('attempt-%s-public.json' % n), folder / ('attempt-%s.patch' % n)
        attempts.append({'lifetime_request': saved['lifetime_request'], 'reply': saved['status'], 'proposal': saved['proposal'],
                         'patch': patch.read_text() if patch.exists() else None,
                         'public_feedback': json.loads(public.read_text())['feedback'] if public.exists() else None})
    final = folder / 'final.json'
    evidence = {'kind': 's12_last_image_repair_evidence', 'phase': 'S12', 'case': s12.CASE, 'issue': 'https://github.com/py-pdf/pypdf/issues/4316',
                'plan_created_at_utc': plan['created_at_utc'], 'continuation_of': plan['continuation_of'], 'why': plan['why'],
                'success_rule': plan['success'], 'requirements': plan['requirements'], 'filter_rules': plan['filter_rules'],
                'known_prior_failures': s12.KNOWN_FAILURES, 'plan_controls': {k: plan[k] for k in (
                    'baseline', 'baseline_reproduces', 'controls_pass', 'reject_all', 'claude_reference_control',
                    'earlier_muse_patches_under_s12_criteria')},
                'scope_sha256': plan['scope_sha256'], 'checkout_commit': plan['checkout_commit'],
                's12_status': outcome.get('status', 'not_run'), 'selected_lifetime_request': outcome.get('selected_lifetime_request'),
                's12_attempts': attempts, 's12_final_and_upstream': json.loads(final.read_text()) if final.exists() else None,
                'n09_cumulative_by_phase': phases(), 'spending': money(), 'frozen_sources_at_plan': plan['frozen_sources'],
                'earlier_outcomes_unchanged': {'S10': 'upstream_regression', 'S11': 'validation_failed'},
                'scope_limits': 'Disclosed engineering iteration (third phase), not blind or first-pass; known public issue with '
                                'prior proposed fixes; local checks on a pinned commit; no-new-regression upstream rule.',
                'published': False}
    s10.save(out, evidence)
    print('Wrote', out, evidence['s12_status'])


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest='cmd', required=True)
    for name in ('prepare', 'run', 'status', 'report'):
        sub.add_parser(name).add_argument('--campaign', required=True, type=ABS)
    sub.choices['run'].add_argument('--allow-paid', action='store_true', help='Explicit opt-in to metered direct Meta requests.')
    sub.choices['report'].add_argument('--out', required=True, type=ABS)
    p = sub.add_parser('replay')
    p.add_argument('--evidence', default=str(ROOT / 'docs/verification/s12-n09-last-image-repair.json'), type=ABS)
    p.add_argument('--output', required=True, type=ABS)
    p.add_argument('--sources'); p.add_argument('--tools'); p.add_argument('--test-tools')
    args = ap.parse_args()
    if args.cmd == 'status':
        out = args.campaign / s12.CASE / 'outcome.json'
        print(json.dumps({'outcome': json.loads(out.read_text())['status'] if out.exists() else 'not_run',
                          'n09_by_phase': phases(), **money()}, indent=2))
        return
    if args.cmd == 'replay':
        for name, attr in (('sources', 'SOURCES'), ('tools', 'TOOLS'), ('test_tools', 'TEST_TOOLS')):
            if getattr(args, name):
                setattr(s10, attr, Path(getattr(args, name)).resolve())
        s12.replay(json.loads(args.evidence.read_text()), args.output)
        return
    handle = lock()
    try:
        if args.cmd == 'prepare':
            s12.prepare(args.campaign)
        elif args.cmd == 'run':
            s12.run(args.campaign, args.allow_paid is True)
        else:
            report(args.campaign, args.out)
    finally:
        handle.close()


if __name__ == '__main__':
    main()
