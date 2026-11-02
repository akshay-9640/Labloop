"""S11 follow-up for the two unfinished S10 cases (N09, N10). S10 code, plans and evidence stay unchanged.

Adds: a stricter patch filter (F1 fix), explicit filter rules in the prompt, new frozen
criteria and lifetime request caps that aggregate the S10 per-case journals. Money uses
the same $70 ledger and the same S10 $10 campaign / $1 per-case sublimits.
"""
import ast
import json
import os
import shutil
from collections import Counter
from datetime import datetime, timezone
from pathlib import Path
from urllib.error import HTTPError

from . import public_repairs as s10
from .code_repair import digest, transport
from .providers.budget import UsageLedger, usage_summary
from .providers.errors import ModelBudgetExceeded
from .providers.meta import ENDPOINT, MODEL
from .providers.settings import read_key

ROOT = s10.ROOT
PHASE = 'S11'
CASES = ('N09', 'N10')
# Lifetime caps across S10 + S11, enforced on the SAME per-case journals S10 used.
LIFETIME_CAPS = {'N09': 4, 'N10': 6}
S10_REQUESTS = {'N09': 1, 'N10': 3}
CHECKS = ROOT / 'scripts/public_repair_checks_s11.py'
LEDGER = ROOT / '.local/real-world-investigation.sqlite3'

REQUIREMENTS = {
    'N09': ('Low-bit (2- and 4-bit) /DeviceGray images must extract with correct gray levels: a 2-bit row 00 01 10 11 '
            'gives [0, 85, 170, 255]; 4-bit samples scale by 17. Known upstream contracts that must also hold: '
            '_handle_flate(size, data, "2bits"/"4bits", "/DeviceGray", 1, "") returns a palette ("P") image, so the '
            'fix must give such palette images a gray palette rather than changing their mode; low-bit /DeviceRGB '
            'stays mode "RGB"; 1-bit images stay mode "1" and 8-bit gray stays "L". This S11 follow-up exists because '
            'an S10 candidate that returned mode "L" broke the upstream test test_low_bit_devicergb_image_mode.'),
    'N10': ('Every page must keep all of its content after compress_identical_objects(...) then compress_content_streams() '
            'on each page. Do not release (replace with NullObject) a content-array element that another page\'s /Contents '
            'array still references. Unshared old content parts must still be released as before: after compressing, '
            'the written file must not keep orphaned old content streams.'),
}


# ------------------------------------------------------------------ F1: stricter filter
def forbidden_occurrences(text, qualname):
    """Exact forbidden constructs in a scoped body: imports, global/nonlocal, lambdas, nested defs/classes, async."""
    nodes, _ = s10._body_nodes(text, qualname)
    return Counter(ast.dump(n) for n in nodes if isinstance(n, s10.FORBIDDEN_NODES))


def check_no_new_forbidden(before, after, qualname):
    added = forbidden_occurrences(after, qualname) - forbidden_occurrences(before, qualname)
    if added:
        kind = next(iter(added)).split('(', 1)[0]
        raise ValueError('new_or_altered_forbidden_construct:' + kind)


def apply_patch(case, files, proposal):
    """S10 checks plus: forbidden constructs may only be the original, unchanged occurrences."""
    result = s10.apply_patch(case, files, proposal)
    for path, qualname in s10.CASES[case]['scope']:
        check_no_new_forbidden(files[path], result[path], qualname)
    return result


def filter_rules(case, files):
    """The real rules the filter enforces, stated per function so the model can comply."""
    rules = []
    for path, qualname in s10.CASES[case]['scope']:
        nodes, _ = s10._body_nodes(files[path], qualname)
        basic = {ast.Expr, ast.Assign, ast.AugAssign, ast.If, ast.Return, ast.Raise, ast.Pass}  # S10 BASIC_NODES statements
        old = {type(n) for n in nodes if isinstance(n, ast.stmt)}
        allowed = sorted(t.__name__ for t in basic | old if not issubclass(t, s10.FORBIDDEN_NODES))
        extra = sorted({type(n).__name__ for n in nodes if not isinstance(n, s10.BASIC_NODES + s10.FORBIDDEN_NODES + (ast.stmt,))})
        rules.append({'function': qualname, 'path': path, 'allowed_statement_types': allowed,
                      'non_basic_expression_types_allowed_because_already_used': extra,
                      'not_allowed_statement_types_here': sorted(t for t in ('Try', 'Break', 'Continue', 'While', 'For', 'With', 'Delete', 'Assert')
                                                                 if t not in allowed)})
    general = ('Edits must match current source exactly and stay inside these function bodies; signatures and all other code '
               'stay identical. Only the statement types listed per function may appear in it (anything else is rejected before '
               'running). Never add or change imports, global/nonlocal, lambda, nested def/class or async code; existing ones '
               'must stay exactly as they are. Names you load must be existing locals/arguments/module names, safe builtins '
               '(len,int,float,str,bytes,bool,isinstance,min,max,abs,range,list,tuple,dict,set,any,all,sorted,enumerate,zip,'
               'divmod,round,reversed,map,ValueError,TypeError,IndexError,KeyError) or new locals you assign; never eval, exec, '
               'open, getattr/setattr unless already used there, or os/sys-like modules. No dunder attributes. No literals over '
               '300 characters, no ** or << with a non-constant right side, no repetition of sequences by a non-constant.')
    return {'general': general, 'per_function': rules}


# ------------------------------------------------------------------ measurement
def measure(case, code_root, phase, workdir):
    spec = s10.CHECKOUTS[s10.CASES[case]['checkout']]
    code = (Path(code_root) / spec['import_root']).resolve()
    args = [CHECKS, '--case', case, '--phase', phase, '--code', code, '--tools', s10.TOOLS.resolve()]
    readable = [code_root, s10.TOOLS, CHECKS, s10.CHECKS, s10.checkout_dir(case)]
    wall = 60
    if phase == 'upstream':
        args += [s10.TEST_TOOLS.resolve(), '--tests'] + [Path(code_root).resolve() / t for t in s10.CASES[case]['tests']]
        readable.append(s10.TEST_TOOLS)
        wall = 300
    result = s10.sandboxed(args, readable, workdir, wall=wall, cpu=wall)
    if result['timeout'] or result['returncode']:
        return {'kind': 'evaluator_error', 'phase': phase, 'timeout': result['timeout'],
                'returncode': result['returncode'], 'message': result['stderr'][-800:]}
    try:
        value = json.loads(result['stdout'], parse_constant=lambda _: (_ for _ in ()).throw(ValueError()))
        assert value['case'] == case and value['kind'] in ('s10_checks', 's10_upstream')
        if value['kind'] == 's10_checks':
            assert value['phase'] == phase and value['checks'] == value['passed'] + value['failed'] == len(value['results'])
        return value
    except (ValueError, KeyError, TypeError, AssertionError):
        return {'kind': 'evaluator_error', 'phase': phase, 'message': 'invalid_measurement_output'}


def evaluate(case, files, folder, label, upstream_baseline=None, always_validate=False):
    cand = s10.materialize(case, Path(folder) / label, files)
    search = measure(case, cand, 'search', folder)
    validation = measure(case, cand, 'validation', folder) if (always_validate or search.get('failed') == 0) else None
    upstream = regressed = None
    if validation is not None and validation.get('failed') == 0 and upstream_baseline is not None:
        upstream = measure(case, cand, 'upstream', folder)
        regressed = s10.regressions(upstream_baseline, upstream)
    shutil.rmtree(cand, ignore_errors=True)
    return {'search': search, 'validation': validation, 'upstream': upstream, 'regressed': regressed,
            'status': s10.status_of(search, validation, regressed)}


# ------------------------------------------------------------------ planner
SYSTEM = s10.SYSTEM + (' This is the S11 follow-up. Obey the explicit filter_rules exactly; a patch that breaks them is '
                       'rejected before it runs and still costs a request.')


def build_payload(case, files, feedback, attempt):
    payload = s10.build_payload(case, files, feedback, attempt)
    state = json.loads(payload['messages'][1]['content'])
    state.update(phase=PHASE, requirements=REQUIREMENTS[case], filter_rules=filter_rules(case, files),
                 max_attempts=LIFETIME_CAPS[case] - S10_REQUESTS[case],
                 attempt=attempt - S10_REQUESTS[case])
    payload['messages'] = [{'role': 'system', 'content': SYSTEM}, {'role': 'user', 'content': json.dumps(state, sort_keys=True)}]
    return payload


def request_patch(case, db, budget, payload, allow_paid, request_transport=None, key_reader=None):
    """Metered direct-Meta request; S10 logic with the lifetime cap and an S11 note on every row."""
    if allow_paid is not True:
        raise ValueError('Explicit --allow-paid required; no key was read.')
    encoded = json.dumps(payload, ensure_ascii=False).encode()
    if len(encoded) > s10.PROMPT_CAP:
        raise ModelBudgetExceeded('Prompt byte cap reached.')
    ledger = UsageLedger(db)
    ordinal = usage_summary(db)['request_attempts'] + 1
    allowance = len(encoded) + s10.MAX_TOKENS
    call_id = ledger.reserve(ordinal, digest(encoded), allowance, s10.MAX_TOKENS, LIFETIME_CAPS[case], s10.CASE_CEILING,
                             provider='meta', model=MODEL, endpoint=ENDPOINT,
                             guard=lambda request_id, amount: budget.reserve_case(request_id, amount, case))

    def settle(status, counts=None, decision=None, note=''):
        amount = ledger.finish(call_id, status, counts, decision, PHASE + ': ' + note)
        budget.finish(call_id, amount, status)
    secret = None
    try:
        inherited = os.environ.pop('MODEL_API_KEY', None)
        try:
            secret = (key_reader or (lambda: read_key('meta')))()
        finally:
            if inherited is not None:
                os.environ['MODEL_API_KEY'] = inherited
        if not isinstance(secret, str) or not secret.strip() or '\n' in secret or '\r' in secret:
            raise ValueError('invalid_credential_shape')
        response = (request_transport or transport)(payload, secret)
    except Exception as error:
        label = 'HTTP%d' % error.code if isinstance(error, HTTPError) else type(error).__name__
        settle('unknown', note='Direct Meta ' + label + '; full reservation retained; no automatic retry.')
        raise RuntimeError('Provider failure (%s); reservation retained; stopped.' % label) from None
    usage = response.get('usage') if isinstance(response, dict) else None
    if not isinstance(usage, dict) or any(type(usage.get(k)) is not int or not 0 <= usage[k] <= 10 ** 9 for k in ('prompt_tokens', 'completion_tokens')):
        settle('unknown', note='Missing valid usage; full reservation retained.')
        raise RuntimeError('Unknown token usage; spending stopped.')
    counts = usage['prompt_tokens'], usage['completion_tokens']
    if counts[0] > allowance or counts[1] > s10.MAX_TOKENS:
        settle('overrun', counts, note='Token assumptions exceeded.')
        raise RuntimeError('Token assumptions exceeded; spending stopped.')
    try:
        args = s10.parse_reply(response, secret)
    except (KeyError, TypeError, ValueError, AttributeError, IndexError) as error:
        settle('response_rejected', counts, note='Rejected reply: ' + str(error)[:80])
        return None, 'response_rejected:' + str(error)[:80]
    settle('succeeded', counts, args, note='proposal')
    return s10.Proposal(**args), 'proposal'


# ------------------------------------------------------------------ plan, run, replay
def frozen_sources():
    names = ['labloop/public_repairs_s11.py', 'scripts/public_repairs_s11.py', 'scripts/public_repair_checks_s11.py',
             'tests/test_public_repairs_s11.py', 'labloop/public_repairs.py', 'scripts/public_repair_checks.py',
             'scripts/public_repair_references.json', 'labloop/code_repair.py', 'labloop/providers/budget.py',
             'labloop/providers/settings.py', 'labloop/providers/meta.py']
    return {n: digest((ROOT / n).read_bytes()) for n in names}


def now():
    return datetime.now(timezone.utc).isoformat()


def s10_candidate(case):
    """The original S10 Muse proposal for this case, as exported in the public S10 evidence."""
    evidence = json.loads((ROOT / 'docs/verification/s10-nine-public-repairs.json').read_text())
    attempts = [a for a in evidence['cases'][case]['attempts'] if a.get('proposal')]
    return [s10.Proposal(**a['proposal']) for a in attempts]


def prepare(folder):
    folder = Path(folder).resolve()
    if (folder / 'plan.json').exists():
        raise ValueError('Prepared S11 plan already exists; use a new folder.')
    folder.mkdir(parents=True, exist_ok=True)
    sources = s10.verify_sources()
    if not all(sources[k]['ok'] for k in s10.CHECKOUTS) or not sources['runtime']['ok']:
        raise RuntimeError('Pinned sources/runtime not ready.')
    refs = json.loads(s10.REFERENCES.read_text())['patches']
    plan = {'kind': 's11_two_repairs_followup_plan', 'created_at_utc': now(), 'phase': PHASE,
            'continuation_of': 'S10 campaign runs/s10-nine-repairs-02 (cases N09, N10); S10 outcomes stay terminal and unchanged.',
            'why': 'Original nine-fix objective; Codex review F1 (filter gap) fixed first; N09 failed an upstream mode contract '
                   'now stated publicly; N10 failed because the prompt omitted the statement-type rule, now stated.',
            'model': MODEL, 'provider': 'meta', 'lifetime_request_caps': LIFETIME_CAPS, 's10_requests': S10_REQUESTS,
            'money': 'Same $70 ledger; same S10 $10 campaign and $1 per-case sublimits (S10 spend included).',
            'success': 'All S11 public search checks pass; then all S11 validation checks (never fed back); then no upstream '
                       'test that passed on the pinned baseline fails.',
            'frozen_sources': frozen_sources(), 'cases': {}}
    for case in CASES:
        files = s10.read_scope(case)
        base = s10.materialize(case, folder / ('baseline-' + case))
        search, validation = measure(case, base, 'search', folder), measure(case, base, 'validation', folder)
        upstream = measure(case, base, 'upstream', folder)
        shutil.rmtree(base, ignore_errors=True)
        controls_ok = all(v.get('kind') == 's10_checks' for v in (search, validation)) and all(
            r['ok'] for v in (search, validation) for r in v['results'] if r['name'].startswith('control_'))
        reproduces = search.get('kind') == 's10_checks' and any(not r['ok'] and not r['name'].startswith('control_') for r in search['results'])
        reject_all = evaluate(case, s10.raise_all(case, files), folder, 'reject-all-' + case, always_validate=True)
        ref = refs[case]
        reference = evaluate(case, apply_patch(case, files, s10.Proposal(s10.scope_sha(files), ref['hypothesis'], ref['edits'])),
                             folder, 'reference-' + case, upstream_baseline=upstream, always_validate=True)
        originals = []
        for proposal in s10_candidate(case):
            try:
                patched = apply_patch(case, files, proposal)
            except ValueError as error:
                originals.append({'status': 'scope_rejected', 'reason': str(error)})
                continue
            r = evaluate(case, patched, folder, 'original-' + case, upstream_baseline=upstream, always_validate=True)
            originals.append({'status': r['status'], 'search': s10.summarize(r['search'])})
        s10.save(folder / ('baseline-%s.json' % case), {'search': search, 'validation': validation, 'upstream': upstream})
        plan['cases'][case] = {
            'scope_sha256': s10.scope_sha(files), 'checkout_commit': s10.git_head(case), 'requirements': REQUIREMENTS[case],
            'requirements_sha256': digest(REQUIREMENTS[case]), 'task_sha256': digest(s10.CASES[case]['task']),
            'filter_rules': filter_rules(case, files),
            'baseline': {'search': s10.summarize(search), 'validation': s10.summarize(validation), 'upstream': s10.upstream_summary(upstream)},
            'baseline_reproduces': reproduces, 'baseline_controls_pass': controls_ok,
            'reject_all_control': reject_all['status'],
            'claude_reference_control': {'label': 'Claude-written feasibility patch; never sent to the model; not counted.',
                                         'status': reference['status'], 'upstream_regressions': reference['regressed']},
            's10_muse_candidates_under_s11_criteria': originals,
            'eligible': reproduces and controls_ok and reference['status'] == 'verified_local_repair'}
        print('%s reproduces=%s controls=%s reject-all=%s reference=%s s10-candidates=%s' % (
            case, reproduces, controls_ok, reject_all['status'], reference['status'], [o['status'] for o in originals]))
    s10.save(folder / 'plan.json', plan)
    return plan


def check_frozen(folder):
    plan = json.loads((Path(folder) / 'plan.json').read_text())
    if frozen_sources() != plan['frozen_sources']:
        raise ValueError('Frozen S11 source changed: ' + ', '.join(k for k, v in frozen_sources().items() if plan['frozen_sources'].get(k) != v))
    for case, item in plan['cases'].items():
        if s10.scope_sha(s10.read_scope(case)) != item['scope_sha256'] or digest(REQUIREMENTS[case]) != item['requirements_sha256']:
            raise ValueError('Pinned scope or requirements changed for ' + case)
    return plan


def run_case(folder, case, budget, allow_paid, request_transport=None, key_reader=None, private=None):
    out = Path(folder).resolve() / case
    out.mkdir(exist_ok=True)
    if (out / 'outcome.json').exists():
        return json.loads((out / 'outcome.json').read_text())
    files = s10.read_scope(case)
    baseline = json.loads((Path(folder) / ('baseline-%s.json' % case)).read_text())
    db = s10.case_journal(case, private)  # the SAME journal as S10: lifetime counts cannot reset
    feedback = s10.summarize(baseline['search'])
    previous = sorted(out.glob('attempt-*-search.json'))
    if previous:
        feedback = json.loads(previous[-1].read_text()).get('feedback', feedback)
    status, selected = 'lifetime_request_limit_reached', None
    try:
        while usage_summary(db)['request_attempts'] < LIFETIME_CAPS[case]:
            attempt = usage_summary(db)['request_attempts'] + 1
            proposal, note = request_patch(case, db, budget, build_payload(case, files, feedback, attempt), allow_paid,
                                           request_transport, key_reader)
            s10.save(out / ('attempt-%02d-proposal.json' % attempt), {'status': note, 'proposal': proposal and proposal.__dict__,
                                                                     'phase': PHASE, 'lifetime_request': attempt, 'created_at_utc': now()})
            if proposal is None:
                feedback = {'error': note}
                continue
            try:
                patched = apply_patch(case, files, proposal)
            except ValueError as error:
                feedback = {'error': 'scope_rejected', 'reason': str(error)}
                s10.save(out / ('attempt-%02d-search.json' % attempt), {'feedback': feedback})
                continue
            (out / ('attempt-%02d.patch' % attempt)).write_text(s10.diff(files, patched))
            cand = s10.materialize(case, out / ('candidate-%02d' % attempt), patched)
            search = measure(case, cand, 'search', out)
            feedback = s10.summarize(search)
            s10.save(out / ('attempt-%02d-search.json' % attempt), {'feedback': feedback})
            if search.get('kind') != 's10_checks':
                status = 'evaluator_error'
                shutil.rmtree(cand, ignore_errors=True)
                break
            if search['failed'] == 0:
                validation = measure(case, cand, 'validation', out)
                upstream = measure(case, cand, 'upstream', out) if validation.get('failed') == 0 else None
                regressed = s10.regressions(baseline['upstream'], upstream) if upstream else None
                s10.save(out / 'validation.json', {'validation': s10.summarize(validation), 'upstream': s10.upstream_summary(upstream),
                                                   'upstream_regressions': regressed})
                status, selected = s10.status_of(search, validation, regressed), attempt
                shutil.rmtree(cand, ignore_errors=True)
                break
            shutil.rmtree(cand, ignore_errors=True)
    except ModelBudgetExceeded as error:
        status = 'budget_stopped:' + str(error)[:120]
    except RuntimeError as error:
        status = 'provider_stopped:' + str(error)[:120]
    finally:
        result = {'case': case, 'phase': PHASE, 'status': status, 'selected_lifetime_request': selected,
                  'lifetime_usage': usage_summary(db), 'lifetime_cap': LIFETIME_CAPS[case],
                  'validation_feedback_to_model': False, 'completed_at_utc': now()}
        db.close()
    stopped = status.startswith(('budget_stopped', 'provider_stopped'))
    s10.save(out / (('stopped-%s.json' % datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%SZ')) if stopped else 'outcome.json'), result)
    return result


def run(folder, allow_paid, cases=None, request_transport=None, key_reader=None, private=None, ledger_path=None):
    if allow_paid is not True:
        raise ValueError('Explicit --allow-paid required; no key was read.')
    plan = check_frozen(folder)
    budget = s10.CampaignBudget(ledger_path or LEDGER)
    results = {}
    try:
        for case in cases or CASES:
            if not plan['cases'][case]['eligible']:
                results[case] = {'status': 'not_eligible'}
                continue
            results[case] = run_case(folder, case, budget, allow_paid, request_transport, key_reader, private)
            print(case, results[case]['status'], results[case].get('lifetime_usage', {}).get('estimated_committed_usd'))
            if results[case]['status'].startswith(('budget_stopped', 'provider_stopped')):
                break
    finally:
        summary = {'investigation': budget.summary(), 'campaign': budget.campaign_summary()}
        budget.db.close()
    s10.save(Path(folder) / ('run-summary-%s.json' % datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%SZ')), {'results': results, **summary})
    return results, summary


def replay(evidence, output):
    """Offline: re-apply the selected S11 proposals to pristine pinned source; measure now under S11 criteria."""
    output = Path(output).resolve()
    if output.exists():
        raise ValueError('Use a new replay output folder.')
    changed = sorted(k for k, v in evidence['frozen_sources_at_plan'].items() if frozen_sources().get(k) != v)
    if changed:
        raise ValueError('S11 code/criteria differ from the frozen plan: ' + ', '.join(changed))
    output.mkdir(parents=True)
    rows = {}
    for case, item in sorted(evidence['cases'].items()):
        files = s10.read_scope(case)
        if s10.scope_sha(files) != item['scope_sha256']:
            raise ValueError('Pinned source differs for ' + case)
        base = s10.materialize(case, output / ('baseline-' + case))
        search0, upstream0 = measure(case, base, 'search', output), measure(case, base, 'upstream', output)
        shutil.rmtree(base, ignore_errors=True)
        usable = [a for a in item['attempts'] if a.get('proposal')]
        pick = next((a for a in usable if a['lifetime_request'] == item.get('selected_lifetime_request')), usable[-1] if usable else None)
        row = {'baseline_search_now': s10.summarize(search0), 'new_paid_calls': 0}
        if pick is None:
            row['status'] = 'no_saved_proposal'
        else:
            row.update(lifetime_request=pick['lifetime_request'], hypothesis=pick['proposal']['hypothesis'])
            try:
                patched = apply_patch(case, files, s10.Proposal(**pick['proposal']))
            except ValueError as error:
                row.update(status='scope_rejected', reason=str(error))
            else:
                r = evaluate(case, patched, output, 'replay-' + case, upstream_baseline=upstream0)
                row.update(status=r['status'], patch=s10.diff(files, patched), search=s10.summarize(r['search']),
                           validation=r['validation'] and s10.summarize(r['validation']),
                           upstream=s10.upstream_summary(r['upstream']), upstream_regressions=r['regressed'])
        rows[case] = row
        print('%s %-24s search %s validation %s regressions %s' % (case, row['status'], (row.get('search') or {}).get('passed'),
                                                                   (row.get('validation') or {}).get('passed'), row.get('upstream_regressions')))
    result = {'kind': 's11_offline_replay', 'created_at_utc': now(), 'new_paid_calls': 0, 'cases': rows}
    s10.save(output / 'replay.json', result)
    return result
