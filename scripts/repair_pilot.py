"""Explicit narrow direct-Muse pilot; prepare offline before --allow-paid execute.

New investigation hard ceiling70 USD, shared pilot stage ceiling5 USD. Preserves
all reservations and original source. Does not publish/modify upstream dateutil.
"""
import argparse
from dataclasses import asdict
from datetime import datetime, timezone
import difflib
import fcntl
import json
import os
from pathlib import Path
import shutil
import sqlite3
import subprocess
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from labloop.code_repair import (CodeRepairBenchmark, CodeRepairPlanner, InvestigationBudget,
                                TARGET, apply_proposal, digest, sync_project_usage, window)
from labloop.providers.budget import usage_summary
from labloop.providers.errors import ModelBudgetExceeded
from labloop.providers.meta import MODEL, ENDPOINT

FROZEN = ['labloop/code_repair.py', 'scripts/repair_pilot.py', 'scripts/repair_evaluator.py',
          'scripts/repair_regression_suite.py', 'tests/test_code_repair_review.py',
          'tests/test_code_repair_integration.py',
          'labloop/providers/budget.py', 'labloop/providers/meta.py', 'labloop/providers/settings.py']


def save(path, value):
    path = Path(path)
    tmp = path.with_name(path.name + '.tmp')
    tmp.write_text(json.dumps(value, indent=2, allow_nan=False) + '\n')
    tmp.replace(path)


def connect(run):
    connection = sqlite3.connect(str(run / 'memory.sqlite3'), timeout=10)
    connection.execute('CREATE TABLE IF NOT EXISTS state(id INTEGER PRIMARY KEY,body TEXT NOT NULL)')
    connection.execute('CREATE TABLE IF NOT EXISTS repair_events(id INTEGER PRIMARY KEY,type TEXT NOT NULL,body TEXT NOT NULL)')
    connection.execute("CREATE TRIGGER IF NOT EXISTS repair_events_no_update BEFORE UPDATE ON repair_events BEGIN SELECT RAISE(ABORT,'append-only evidence'); END")
    connection.execute("CREATE TRIGGER IF NOT EXISTS repair_events_no_delete BEFORE DELETE ON repair_events BEGIN SELECT RAISE(ABORT,'append-only evidence'); END")
    connection.commit()
    return connection


def checkpoint(db, state, kind, evidence):
    with db:
        db.execute('INSERT INTO repair_events(type,body) VALUES(?,?)',
                   (kind, json.dumps(evidence, allow_nan=False)))
        db.execute('INSERT OR REPLACE INTO state VALUES(1,?)', (json.dumps(state, allow_nan=False),))


def run_independent(run, vendor, output):
    command = [sys.executable, '-B', str(ROOT / 'scripts/repair_regression_suite.py'),
               '--vendor', str(vendor), '--reference-vendor', str(run / 'reference'), '--output', str(output)]
    result = subprocess.run(command, capture_output=True, text=True, timeout=180,
                            env={'PATH': '/usr/bin:/bin', 'TZ': 'UTC', 'LC_ALL': 'C'})
    (run / (output.stem + '.log')).write_text(result.stdout + result.stderr)
    if result.returncode not in (0, 1) or not output.is_file():
        raise RuntimeError('Independent regression harness failed; inspect local report log.')
    return json.loads(output.read_text())


def prepare(run, tools):
    if run.exists(): raise ValueError('Use a new run folder; old evidence is preserved.')
    if not (tools / TARGET).is_file() or not (tools / 'six.py').is_file():
        raise ValueError('Explicitly install python-dateutil2.9.0.post0 and six1.17.0 into optional tools first.')
    version = (tools / 'dateutil/_version.py').read_text()
    if '2.9.0.post0' not in version:
        raise ValueError('Reference dependency is not pinned2.9.0.post0.')
    run.mkdir(parents=True)
    ref = run / 'reference'; ref.mkdir()
    shutil.copytree(tools / 'dateutil', ref / 'dateutil', ignore=shutil.ignore_patterns('__pycache__', '*.pyc'))
    shutil.copy2(tools / 'six.py', ref / 'six.py')
    for folder in tools.glob('*.dist-info'):
        for name in ('LICENSE', 'LICENSE.txt', 'LICENSE.md', 'METADATA'):
            file = folder / name
            if file.is_file():
                to = ref / 'licenses' / folder.name / name; to.parent.mkdir(parents=True, exist_ok=True)
                shutil.copy2(file, to)
    source = (ref / TARGET).read_text()
    save(run / 'plan.json', {'schema': 'labloop.code_repair_plan/1',
        'created_at_utc': datetime.now(timezone.utc).isoformat(), 'task': 'dateutil issue1508, pinned2.9.0.post0',
        'issue': 'https://github.com/dateutil/dateutil/issues/1508',
        'provenance': 'Known public defect. Upstream proposed fix was inspected during development; not a blinded study or novel discovery. No upstream patch is sent to runtime model.',
        'provider': 'meta', 'model': MODEL, 'endpoint': ENDPOINT,
        'investigation_ceiling_usd': '70', 'shared_pilot_stage_ceiling_usd': '5',
        'request_limit_per_run': 12, 'output_token_cap': 4096,
        'source_sha256': {name: digest((ROOT / name).read_bytes()) for name in FROZEN},
        'reference_files': {str(p.relative_to(ref)): digest(p.read_bytes()) for p in ref.rglob('*') if p.is_file()},
        'success': 'Pass14 search checks, then175 locked validation checks and87 independent required regression checks with harness controls valid. No broad or upstream-accepted correctness claim.',
        'held_out_feedback_to_planner': False, 'automatic_http_retries': 0})
    benchmark = CodeRepairBenchmark(run, ref)
    measured = benchmark.measure({'source': source, 'phase': 'search'}, 0)
    save(run / 'baseline-search.json', measured)
    if measured.get('kind') != 'independent_software_tests' or (measured['checks'], measured['failed']) != (14, 5):
        raise RuntimeError('Pinned baseline failed reproduction; stop before any paid call.')
    regression = run_independent(run, ref, run / 'baseline-independent.json')
    if regression['verdict'] != 'fail' or regression['counts']['failed'] != 31 or not regression['controls']['harness_valid']:
        raise RuntimeError('Independent baseline/controls did not match expected reproduced defect.')
    state = {'schema': 'labloop.code_repair/1', 'status': 'prepared', 'attempts': 0,
             'model_provider': {'name': 'meta', 'model': MODEL, 'endpoint': ENDPOINT},
             'current_source_sha256': digest(source), 'baseline': measured,
             'history': [], 'last_feedback': measured}
    (run / 'current-source.py').write_text(source)
    db = connect(run)
    try: checkpoint(db, state, 'baseline_reproduced', {'search': measured, 'independent_counts': regression['counts']})
    finally: db.close()
    print('Prepared offline: baseline5/14 defects and31/87 independent checks fail as expected; zero model calls.')


def check_frozen(run):
    plan = json.loads((run / 'plan.json').read_text())
    if plan['investigation_ceiling_usd'] != '70' or plan['shared_pilot_stage_ceiling_usd'] != '5' or plan['model'] != MODEL:
        raise ValueError('Frozen model/budget differs.')
    for name, expected in plan['source_sha256'].items():
        if digest((ROOT / name).read_bytes()) != expected:
            raise ValueError('Source changed after freeze: ' + name)
    for name, expected in plan['reference_files'].items():
        if digest((run / 'reference' / name).read_bytes()) != expected:
            raise ValueError('Pinned reference changed.')
    return plan


def execute(run, allow_paid, steps, budget_path):
    if allow_paid is not True: raise ValueError('Explicit --allow-paid required; no key read.')
    with (run / 'executor.lock').open('a') as lock:
        try: fcntl.flock(lock.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            raise RuntimeError('Another executor owns this run; no request sent.') from None
        return _execute_locked(run, allow_paid, steps, budget_path)


def _execute_locked(run, allow_paid, steps, budget_path):
    if allow_paid is not True: raise ValueError('Explicit --allow-paid required; no key read.')
    check_frozen(run)
    db = connect(run); budget = InvestigationBudget(budget_path)
    planner = CodeRepairPlanner(db, budget, run, allow_paid=True)
    state = json.loads(db.execute('SELECT body FROM state WHERE id=1').fetchone()[0])
    if state['status'] not in ('prepared', 'paused'):
        raise ValueError('Run is complete or blocked; preserve it and inspect status.')
    benchmark = CodeRepairBenchmark(run, run / 'reference')
    # Use the saved Meta credential selected in the user's private setup, not an
    # accidentally inherited older shell override. The sandbox gets neither.
    os.environ.pop('MODEL_API_KEY', None)
    try:
        for _ in range(steps):
            source = (run / 'current-source.py').read_text()
            if digest(source) != state['current_source_sha256']:
                raise ValueError('Current candidate changed outside checkpoint.')
            prompt = {'task': 'Reject out-of-range numeric timezone hours/minutes during parse with ParserError; preserve valid offsets and unrelated dates.',
                      'source_sha256': digest(source), 'source_file': str(TARGET), 'window': window(source),
                      'public_test_feedback': state['last_feedback'], 'prior_evidence': state['history'][-2:]}
            try: proposal = planner.propose(prompt)
            except ModelBudgetExceeded as error:
                state['status'] = 'budget_stopped'; checkpoint(db, state, 'budget_stopped', {'reason': str(error)}); break
            except RuntimeError as error:
                state['status'] = 'provider_error'; checkpoint(db, state, 'provider_error', {'reason': str(error)}); break
            finally: sync_project_usage(run)
            state['attempts'] += 1
            if proposal is None:
                state['last_feedback'] = {'kind': 'rejected_tool_output', 'instruction': 'Use one complete propose_patch tool call matching the schema.'}
                checkpoint(db, state, 'tool_rejected', state['last_feedback']); continue
            try: candidate = apply_proposal(source, proposal)
            except (ValueError, TypeError, SyntaxError) as error:
                state['last_feedback'] = {'kind': 'scope_rejected', 'code': str(error)[:180]}
                checkpoint(db, state, 'patch_rejected', {'proposal': asdict(proposal), 'feedback': state['last_feedback']}); continue
            result = benchmark.measure({'source': candidate, 'phase': 'search'}, state['attempts'])
            state['history'].append({'attempt': state['attempts'], 'hypothesis': proposal.hypothesis,
                                     'source_sha256': digest(candidate), 'measurement': result})
            state['last_feedback'] = result
            (run / 'current-source.py').write_text(candidate)
            state['current_source_sha256'] = digest(candidate)
            checkpoint(db, state, 'candidate_measured', {'proposal': asdict(proposal), 'measurement': result})
            if result.get('kind') != 'independent_software_tests':
                state['status'] = 'evaluator_error'; break
            if result['failed']:
                continue
            # Lock once. Held-out outcomes never go back to the planner.
            (run / 'locked-source.py').write_text(candidate)
            validation = benchmark.measure({'source': candidate, 'phase': 'validation'}, 100 + state['attempts'])
            independent = run_independent(run, run / ('candidate-%02d' % state['attempts']), run / 'independent-regression.json')
            save(run / 'validation.json', validation)
            passed = (validation.get('kind') == 'independent_software_tests' and validation['failed'] == 0
                      and independent['verdict'] == 'pass' and independent['controls']['harness_valid'])
            state['status'] = 'verified_local_repair' if passed else 'validation_failed'
            state['validation'] = {'sandboxed': validation, 'independent_counts': independent['counts'],
                                   'independent_controls_valid': independent['controls']['harness_valid']}
            original = (run / 'reference' / TARGET).read_text()
            (run / 'candidate.patch').write_text(''.join(difflib.unified_diff(original.splitlines(True), candidate.splitlines(True),
                                                   fromfile='a/' + str(TARGET), tofile='b/' + str(TARGET))))
            checkpoint(db, state, 'locked_validation', state['validation'])
            break
        if state['status'] in ('prepared', 'paused'): state['status'] = 'paused'
        state['usage'] = usage_summary(db)
        state['investigation_budget'] = budget.summary()
        checkpoint(db, state, 'execution_checkpoint', {'status': state['status'], 'usage': state['usage']})
        save(run / 'state.json', state)
        print(json.dumps({'status': state['status'], 'attempts': state['attempts'], 'usage': state['usage'],
                          'budget': state['investigation_budget']}, indent=2))
    finally:
        db.close(); budget.db.close()


if __name__ == '__main__':
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('command', choices=['prepare', 'execute'])
    p.add_argument('--run-dir', required=True, type=Path)
    p.add_argument('--tools', type=Path, default=ROOT / '.local/repair-tools')
    p.add_argument('--allow-paid', action='store_true')
    p.add_argument('--steps', type=int, default=6)
    args = p.parse_args()
    if not 1 <= args.steps <= 12: p.error('--steps must be1–12')
    if args.command == 'prepare': prepare(args.run_dir.resolve(), args.tools.resolve())
    else: execute(args.run_dir.resolve(), args.allow_paid, args.steps, ROOT / '.local/real-world-investigation.sqlite3')
