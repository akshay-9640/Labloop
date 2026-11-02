"""S12: last N09 (pypdf 4316) attempt within its existing lifetime cap of 4 requests.

Disclosed engineering iteration, not a blind evaluation: every previously known N09 check is
public, prior failures are stated openly, and only fresh final checks (frozen before any S12
request) stay hidden. Reuses the S11 hardened patch filter and S10 sandbox; S10/S11 code,
plans and evidence stay unchanged.
"""
import json
import shutil
from datetime import datetime, timezone
from decimal import Decimal
from pathlib import Path

from . import public_repairs as s10
from . import public_repairs_s11 as s11
from .code_repair import digest
from .providers.budget import usage_summary
from .providers.errors import ModelBudgetExceeded

ROOT = s10.ROOT
PHASE = 'S12'
CASE = 'N09'
LIFETIME_CAP = 4   # unchanged from S11; S12 may use lifetime requests 3 and 4 only
PRIOR_REQUESTS = 2
CHECKS = ROOT / 'scripts/public_repair_checks_s12.py'
LEDGER = ROOT / '.local/real-world-investigation.sqlite3'
REQUIREMENTS = (
    'All of these are public and checked: (1) 2- and 4-bit /DeviceGray images extract with correct gray levels '
    '(sample s of b bits -> s*255//(2**b-1)), filtered and unfiltered, including odd widths with row padding; '
    '(2) the upstream contract: _handle_flate(size, data, "2bits"/"4bits", "/DeviceGray", 1, "") returns a palette '
    '("P") image, so give such images a gray palette instead of changing their mode; (3) /Indexed images keep their '
    'samples as palette INDICES: never rescale indexed samples; their lookup table must still map each index to its '
    'color; (4) low-bit /DeviceRGB stays mode "RGB" with scaled components; (5) 1-bit stays mode "1" and 8-bit gray '
    'stays "L", unchanged. Known previous failures of your own earlier patches are listed in known_prior_failures.')
KNOWN_FAILURES = [
    {'phase': 'S10', 'lifetime_request': 1,
     'result': 'Passed its public and validation checks but broke upstream test test_low_bit_devicergb_image_mode: '
               'it returned mode "L" from _handle_flate for /DeviceGray instead of the required palette mode "P".'},
    {'phase': 'S11', 'lifetime_request': 2,
     'result': 'Passed public checks but failed control_indexed_two_bit_flate: it scaled samples in '
               '_expand_low_bit_samples for every non-RGB color space, which also rescaled /Indexed palette indices '
               '(a 2-bit indexed image showed red, black, black, black instead of red, green, blue, gray).'},
]


def now():
    return datetime.now(timezone.utc).isoformat()


def prior_patches():
    """Muse's own earlier N09 patches (from public S10/S11 evidence), as diffs for the prompt."""
    files = s10.read_scope(CASE)
    s10e = json.loads((ROOT / 'docs/verification/s10-nine-public-repairs.json').read_text())['cases'][CASE]
    s11e = json.loads((ROOT / 'docs/verification/s11-two-repairs.json').read_text())['cases'][CASE]
    out = []
    for item, attempts in zip(KNOWN_FAILURES, ([a for a in s10e['attempts'] if a.get('proposal')],
                                               [a for a in s11e['s11_attempts'] if a.get('proposal')])):
        patched = s11.apply_patch(CASE, files, s10.Proposal(**attempts[0]['proposal']))
        out.append(dict(item, patch=s10.diff(files, patched)))
    return out


# ------------------------------------------------------------------ measurement
def measure(code_root, phase, workdir):
    code = (Path(code_root) / s10.CHECKOUTS['pypdf']['import_root']).resolve()
    args = [CHECKS, '--case', CASE, '--phase', phase, '--code', code, '--tools', s10.TOOLS.resolve()]
    readable = [code_root, s10.TOOLS, CHECKS, s11.CHECKS, s10.CHECKS, s10.checkout_dir(CASE)]
    wall = 90
    if phase == 'upstream':
        args += [s10.TEST_TOOLS.resolve(), '--tests'] + [Path(code_root).resolve() / t for t in s10.CASES[CASE]['tests']]
        readable.append(s10.TEST_TOOLS)
        wall = 300
    result = s10.sandboxed(args, readable, workdir, wall=wall, cpu=wall)
    if result['timeout'] or result['returncode']:
        return {'kind': 'evaluator_error', 'phase': phase, 'timeout': result['timeout'], 'message': result['stderr'][-800:]}
    try:
        value = json.loads(result['stdout'], parse_constant=lambda _: (_ for _ in ()).throw(ValueError()))
        assert value['case'] == CASE and value['kind'] in ('s10_checks', 's10_upstream')
        if value['kind'] == 's10_checks':
            assert value['phase'] == phase and value['checks'] == value['passed'] + value['failed'] == len(value['results'])
        return value
    except (ValueError, KeyError, TypeError, AssertionError):
        return {'kind': 'evaluator_error', 'phase': phase, 'message': 'invalid_measurement_output'}


def evaluate(files, folder, label, upstream_baseline=None, always_final=False):
    cand = s10.materialize(CASE, Path(folder) / label, files)
    public = measure(cand, 'search', folder)
    final = measure(cand, 'validation', folder) if (always_final or public.get('failed') == 0) else None
    upstream = regressed = None
    if final is not None and final.get('failed') == 0 and upstream_baseline is not None:
        upstream = measure(cand, 'upstream', folder)
        regressed = s10.regressions(upstream_baseline, upstream)
    shutil.rmtree(cand, ignore_errors=True)
    return {'public': public, 'final': final, 'upstream': upstream, 'regressed': regressed,
            'status': s10.status_of(public, final, regressed)}


# ------------------------------------------------------------------ planner
SYSTEM = s10.SYSTEM + (' This is S12, a disclosed engineering iteration on your earlier attempts. Obey filter_rules '
                       'exactly and satisfy every listed requirement; a rejected patch still costs a request.')


def build_payload(files, feedback, lifetime_request):
    payload = s10.build_payload(CASE, files, feedback, lifetime_request)
    state = json.loads(payload['messages'][1]['content'])
    state.update(phase=PHASE, requirements=REQUIREMENTS, filter_rules=s11.filter_rules(CASE, files),
                 known_prior_failures=prior_patches(), attempt=lifetime_request - PRIOR_REQUESTS,
                 max_attempts=LIFETIME_CAP - PRIOR_REQUESTS)
    payload['messages'] = [{'role': 'system', 'content': SYSTEM}, {'role': 'user', 'content': json.dumps(state, sort_keys=True)}]
    return payload


def request_patch(db, budget, payload, allow_paid, request_transport=None, key_reader=None):
    """S11's metered request (lifetime cap 4 for N09, same $1/$10/$70 limits), with S12 metering notes."""
    saved = s11.PHASE
    s11.PHASE = PHASE  # only changes the note prefix written by s11.request_patch
    try:
        return s11.request_patch(CASE, db, budget, payload, allow_paid, request_transport, key_reader)
    finally:
        s11.PHASE = saved


# ------------------------------------------------------------------ plan, run, replay
def frozen_sources():
    names = ['labloop/public_repairs_s12.py', 'scripts/public_repairs_s12.py', 'scripts/public_repair_checks_s12.py',
             'tests/test_public_repairs_s12.py', 'labloop/public_repairs_s11.py', 'scripts/public_repair_checks_s11.py',
             'labloop/public_repairs.py', 'scripts/public_repair_checks.py', 'scripts/public_repair_references.json',
             'labloop/code_repair.py', 'labloop/providers/budget.py', 'labloop/providers/settings.py',
             'labloop/providers/meta.py', 'docs/verification/s10-nine-public-repairs.json', 'docs/verification/s11-two-repairs.json']
    return {n: digest((ROOT / n).read_bytes()) for n in names}


def by_phase(db):
    """Phase-aware totals from the shared N09 journal (S10 rows have no note)."""
    phases = {}
    for status, pt, ct, usd, note in db.execute('SELECT status,prompt_tokens,completion_tokens,committed_usd,note FROM model_requests ORDER BY attempt'):
        phase = (note or '').split(':', 1)[0] if (note or '').startswith(('S11:', 'S12:')) else 'S10'
        p = phases.setdefault(phase, {'requests': 0, 'prompt_tokens': 0, 'completion_tokens': 0, 'estimated_usd': '0', 'statuses': []})
        p['requests'] += 1
        p['prompt_tokens'] += pt or 0
        p['completion_tokens'] += ct or 0
        p['estimated_usd'] = str(Decimal(p['estimated_usd']) + Decimal(usd))
        p['statuses'].append(status)
    return phases


def summarize_eval(r):
    return {'status': r['status'], 'public': s10.summarize(r['public']), 'final': r['final'] and s10.summarize(r['final']),
            'upstream_regressions': r['regressed']}


def prepare(folder):
    folder = Path(folder).resolve()
    if (folder / 'plan.json').exists():
        raise ValueError('Prepared S12 plan already exists; use a new folder.')
    folder.mkdir(parents=True, exist_ok=True)
    sources = s10.verify_sources()
    if not sources['pypdf']['ok'] or not sources['runtime']['ok']:
        raise RuntimeError('Pinned pypdf source/runtime not ready.')
    files = s10.read_scope(CASE)
    base = s10.materialize(CASE, folder / 'baseline')
    public, final, upstream = (measure(base, p, folder) for p in ('search', 'validation', 'upstream'))
    shutil.rmtree(base, ignore_errors=True)
    names_ok = all(v.get('kind') == 's10_checks' for v in (public, final))
    controls_ok = names_ok and all(r['ok'] for v in (public, final) for r in v['results'] if 'control_' in r['name'])
    reproduces = names_ok and any(not r['ok'] and 'control_' not in r['name'] for r in public['results']) and \
        any(not r['ok'] and 'control_' not in r['name'] for r in final['results'])
    ref = json.loads(s10.REFERENCES.read_text())['patches'][CASE]
    reference = evaluate(s11.apply_patch(CASE, files, s10.Proposal(s10.scope_sha(files), ref['hypothesis'], ref['edits'])),
                         folder, 'reference', upstream_baseline=upstream, always_final=True)
    reject_all = evaluate(s10.raise_all(CASE, files), folder, 'reject-all', always_final=True)
    earlier = [summarize_eval(evaluate(s11.apply_patch(CASE, files, s10.Proposal(**p)), folder, 'earlier-%d' % i, always_final=True))
               for i, p in enumerate(_earlier_proposals())]
    s10.save(folder / 'baseline.json', {'search': public, 'validation': final, 'upstream': upstream})
    plan = {'kind': 's12_last_image_repair_plan', 'created_at_utc': now(), 'phase': PHASE, 'case': CASE,
            'continuation_of': 'S10 runs/s10-nine-repairs-02 (N09 upstream_regression) and S11 runs/s11-two-repairs-01 '
                               '(N09 validation_failed); both terminal outcomes stay unchanged.',
            'why': 'User-assigned completion of the nine-fix goal within N09\'s existing lifetime cap (S12 prompt). '
                   'Disclosed engineering iteration: all known N09 checks are public; not a blind or fresh benchmark.',
            'model': s10.MODEL, 'provider': 'meta', 'lifetime_cap': LIFETIME_CAP, 'prior_requests': PRIOR_REQUESTS,
            'allowed_lifetime_requests': [3, 4], 'money': 'Same $70 ledger; same $10 campaign and $1 N09 sublimits (prior spend included).',
            'success': 'All public checks pass; then all fresh final checks (frozen now, never shown or fed back) pass; then no '
                       'upstream test that passed on the pinned baseline fails. Final checks run once; stop if they fail.',
            'requirements': REQUIREMENTS, 'requirements_sha256': digest(REQUIREMENTS), 'scope_sha256': s10.scope_sha(files),
            'checkout_commit': s10.git_head(CASE), 'filter_rules': s11.filter_rules(CASE, files),
            'baseline': {'public': s10.summarize(public), 'final': s10.summarize(final), 'upstream': s10.upstream_summary(upstream)},
            'baseline_reproduces': reproduces, 'controls_pass': controls_ok, 'reject_all': summarize_eval(reject_all),
            'claude_reference_control': dict(summarize_eval(reference), label='Claude-written feasibility patch; never sent; not counted.'),
            'earlier_muse_patches_under_s12_criteria': earlier,
            'eligible': reproduces and controls_ok and reference['status'] == 'verified_local_repair',
            'frozen_sources': frozen_sources()}
    s10.save(folder / 'plan.json', plan)
    print('N09 reproduces=%s controls=%s public %s/%s fail, final %s/%s fail; reject-all=%s; reference=%s; earlier=%s' % (
        reproduces, controls_ok, public.get('failed'), public.get('checks'), final.get('failed'), final.get('checks'),
        reject_all['status'], reference['status'], [e['status'] for e in earlier]))
    return plan


def _earlier_proposals():
    s10e = json.loads((ROOT / 'docs/verification/s10-nine-public-repairs.json').read_text())['cases'][CASE]
    s11e = json.loads((ROOT / 'docs/verification/s11-two-repairs.json').read_text())['cases'][CASE]
    return [a['proposal'] for a in s10e['attempts'] + s11e['s11_attempts'] if a.get('proposal')]


def check_frozen(folder):
    plan = json.loads((Path(folder) / 'plan.json').read_text())
    if frozen_sources() != plan['frozen_sources']:
        raise ValueError('Frozen S12 source changed: ' + ', '.join(k for k, v in frozen_sources().items() if plan['frozen_sources'].get(k) != v))
    if s10.scope_sha(s10.read_scope(CASE)) != plan['scope_sha256'] or digest(REQUIREMENTS) != plan['requirements_sha256']:
        raise ValueError('Pinned scope or requirements changed.')
    return plan


def run(folder, allow_paid, request_transport=None, key_reader=None, private=None, ledger_path=None):
    if allow_paid is not True:
        raise ValueError('Explicit --allow-paid required; no key was read.')
    folder = Path(folder).resolve()
    plan = check_frozen(folder)
    if not plan['eligible']:
        raise ValueError('S12 plan is not eligible.')
    out = folder / CASE
    out.mkdir(exist_ok=True)
    if (out / 'outcome.json').exists():
        return json.loads((out / 'outcome.json').read_text())
    budget = s10.CampaignBudget(ledger_path or LEDGER)
    db = s10.case_journal(CASE, private)  # the SAME N09 journal as S10/S11
    files = s10.read_scope(CASE)
    baseline = json.loads((folder / 'baseline.json').read_text())
    feedback = s10.summarize(baseline['search'])
    previous = sorted(out.glob('attempt-*-public.json'))
    if previous:
        feedback = json.loads(previous[-1].read_text()).get('feedback', feedback)
    status, selected = 'lifetime_request_limit_reached', None
    try:
        while usage_summary(db)['request_attempts'] < LIFETIME_CAP:
            n = usage_summary(db)['request_attempts'] + 1
            proposal, note = request_patch(db, budget, build_payload(files, feedback, n), allow_paid, request_transport, key_reader)
            s10.save(out / ('attempt-%02d-proposal.json' % n), {'status': note, 'proposal': proposal and proposal.__dict__,
                                                               'phase': PHASE, 'lifetime_request': n, 'created_at_utc': now()})
            if proposal is None:
                feedback = {'error': note}
                continue
            try:
                patched = s11.apply_patch(CASE, files, proposal)
            except ValueError as error:
                feedback = {'error': 'scope_rejected', 'reason': str(error)}
                s10.save(out / ('attempt-%02d-public.json' % n), {'feedback': feedback})
                continue
            (out / ('attempt-%02d.patch' % n)).write_text(s10.diff(files, patched))
            cand = s10.materialize(CASE, out / ('candidate-%02d' % n), patched)
            public = measure(cand, 'search', out)
            feedback = s10.summarize(public)
            s10.save(out / ('attempt-%02d-public.json' % n), {'feedback': feedback})
            if public.get('kind') != 's10_checks':
                status = 'evaluator_error'
                shutil.rmtree(cand, ignore_errors=True)
                break
            if public['failed'] == 0:
                final = measure(cand, 'validation', out)
                upstream = measure(cand, 'upstream', out) if final.get('failed') == 0 else None
                regressed = s10.regressions(baseline['upstream'], upstream) if upstream else None
                s10.save(out / 'final.json', {'final': s10.summarize(final), 'upstream': s10.upstream_summary(upstream),
                                              'upstream_regressions': regressed})
                status, selected = s10.status_of(public, final, regressed), n
                shutil.rmtree(cand, ignore_errors=True)
                break
            shutil.rmtree(cand, ignore_errors=True)
    except ModelBudgetExceeded as error:
        status = 'budget_stopped:' + str(error)[:120]
    except RuntimeError as error:
        status = 'provider_stopped:' + str(error)[:120]
    finally:
        result = {'case': CASE, 'phase': PHASE, 'status': status, 'selected_lifetime_request': selected,
                  'lifetime_usage': usage_summary(db), 'by_phase': by_phase(db), 'lifetime_cap': LIFETIME_CAP,
                  'final_checks_fed_back_to_model': False, 'investigation': budget.summary(),
                  'campaign': budget.campaign_summary(), 'completed_at_utc': now()}
        db.close()
        budget.db.close()
    stopped = status.startswith(('budget_stopped', 'provider_stopped'))
    s10.save(out / (('stopped-%s.json' % datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%SZ')) if stopped else 'outcome.json'), result)
    print(CASE, status, result['by_phase'])
    return result


def replay(evidence, output):
    """Offline: re-apply the selected S12 proposal to pristine pinned source and measure now."""
    output = Path(output).resolve()
    if output.exists():
        raise ValueError('Use a new replay output folder.')
    changed = sorted(k for k, v in evidence['frozen_sources_at_plan'].items() if frozen_sources().get(k) != v)
    if changed:
        raise ValueError('S12 code/criteria differ from the frozen plan: ' + ', '.join(changed))
    files = s10.read_scope(CASE)
    if s10.scope_sha(files) != evidence['scope_sha256']:
        raise ValueError('Pinned source differs.')
    output.mkdir(parents=True)
    base = s10.materialize(CASE, output / 'baseline')
    public0, upstream0 = measure(base, 'search', output), measure(base, 'upstream', output)
    shutil.rmtree(base, ignore_errors=True)
    usable = [a for a in evidence['s12_attempts'] if a.get('proposal')]
    pick = next((a for a in usable if a['lifetime_request'] == evidence.get('selected_lifetime_request')), usable[-1] if usable else None)
    row = {'baseline_public_now': s10.summarize(public0), 'new_paid_calls': 0}
    if pick is None:
        row['status'] = 'no_saved_proposal'
    else:
        row['lifetime_request'] = pick['lifetime_request']
        try:
            patched = s11.apply_patch(CASE, files, s10.Proposal(**pick['proposal']))
        except ValueError as error:
            row.update(status='scope_rejected', reason=str(error))
        else:
            r = evaluate(patched, output, 'replay', upstream_baseline=upstream0)
            row.update(summarize_eval(r), patch=s10.diff(files, patched), upstream=s10.upstream_summary(r['upstream']))
    result = {'kind': 's12_offline_replay', 'created_at_utc': now(), 'case': CASE, **row}
    s10.save(output / 'replay.json', result)
    print('N09', row['status'], (row.get('public') or {}).get('passed'), (row.get('final') or {}).get('passed'), row.get('upstream_regressions'))
    return result
