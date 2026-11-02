"""Bounded direct-Muse experiment for pypdf 3978; preserves prior releases.

Optional Python 3.11 runtime for upstream pypdf; LabLoop's base stays Python 3.9.
prepare is offline. execute needs --allow-paid and a frozen prepared folder.
"""
import argparse
import ast
from dataclasses import asdict
from datetime import datetime, timezone
from decimal import Decimal
import difflib
import fcntl
import json
import os
from pathlib import Path
import resource
import shutil
import sqlite3
import subprocess
import sys
import tempfile

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from labloop.code_repair import InvestigationBudget, PatchProposal, digest, transport, sync_project_usage
from labloop.providers.baseten import _pairs
from labloop.providers.budget import UsageLedger, usage_summary
from labloop.providers.errors import ModelBudgetExceeded
from labloop.providers.meta import MODEL, ENDPOINT
from labloop.providers.settings import read_key

TARGET = Path('pypdf/generic/_font.py')
START = '        space_char = cls._get_space_char(encoding, character_map)\n'
END = '\n        return cls(\n'
EVALUATOR = ROOT / 'scripts/pdf_space_evaluator.py'
_runtime = shutil.which('python3.11')
RUNTIME = Path(_runtime).resolve() if _runtime else None


def save(path, value):
    Path(path).write_text(json.dumps(value, indent=2, allow_nan=False) + '\n')


def region(source):
    start = source.index(START)
    return start, source.index(END, start)


def outer_ast(source):
    tree = ast.parse(source)
    start, end = region(source)
    first, last = source[:start].count('\n') + 1, source[:end].count('\n')
    methods = [n for n in ast.walk(tree) if isinstance(n, ast.FunctionDef) and n.name == 'from_font_resource']
    if len(methods) != 1:
        raise ValueError('method_not_unique')
    method = methods[0]
    method.body = [n for n in method.body if not first <= n.lineno <= last]
    return ast.dump(tree)


def apply(source, proposal):
    if proposal.source_sha256 != digest(source) or not 1 <= len(proposal.edits) <= 3:
        raise ValueError('stale_or_invalid_patch')
    start, end = region(source)
    editable = source[start:end]
    for edit in proposal.edits:
        if set(edit) != {'old', 'new'} or not all(isinstance(v, str) and len(v) <= 4000 for v in edit.values()):
            raise ValueError('invalid_edit')
        if not edit['old'] or editable.count(edit['old']) != 1:
            raise ValueError('edit_not_unique_in_allowed_region')
        editable = editable.replace(edit['old'], edit['new'], 1)
    result = source[:start] + editable + source[end:]
    if result == source or outer_ast(source) != outer_ast(result):
        raise ValueError('structure_outside_font_width_region_changed')
    # A narrow expression/control grammar; OS sandbox remains the execution boundary.
    tree = ast.parse('def check():\n' + editable)
    stores = {'space_char', 'space_width', 'space_known', 'has_space', 'space_mapped',
              'glyph_id', 'char_str', 'char_code', 'value', 'v', 'key', 'k'}
    loads = stores | {'cls', 'encoding', 'character_map', 'character_widths', 'font_descriptor',
                     'sub_type', 'isinstance', 'str', 'dict', 'len', 'any', 'all', 'int', 'float'}
    nodes = list(ast.walk(tree))
    if len(nodes) > 250:
        raise ValueError('patch_ast_limit')
    allowed = (ast.Module, ast.FunctionDef, ast.arguments, ast.If, ast.Assign, ast.Expr,
               ast.Return, ast.IfExp, ast.Name, ast.Constant, ast.Attribute, ast.Call, ast.Compare,
               ast.BoolOp, ast.UnaryOp, ast.BinOp, ast.Subscript, ast.Tuple,
               ast.GeneratorExp, ast.comprehension, ast.Load, ast.Store, ast.keyword,
               ast.And, ast.Or, ast.Not, ast.Eq, ast.NotEq, ast.In, ast.NotIn,
               ast.Is, ast.IsNot, ast.Gt, ast.Lt, ast.GtE, ast.LtE, ast.FloorDiv, ast.Div)
    for n in nodes:
        if not isinstance(n, allowed):
            raise ValueError('unsupported_patch_syntax')
        if isinstance(n, ast.FunctionDef) and n.name != 'check':
            raise ValueError('new_function')
        if isinstance(n, ast.Name) and (n.id not in loads or isinstance(n.ctx, ast.Store) and n.id not in stores):
            raise ValueError('name_outside_scope')
        if isinstance(n, ast.Attribute):
            if isinstance(n.ctx, ast.Store) or n.attr not in ('_get_space_char', '_add_default_width', '_add_space_width', 'flags', 'get', 'items', 'values'):
                raise ValueError('attribute_outside_scope')
        if isinstance(n, ast.Subscript) and isinstance(n.ctx, ast.Store):
            raise ValueError('width_mapping_mutation')
        if isinstance(n, ast.Call):
            if isinstance(n.func, ast.Name) and n.func.id not in ('isinstance', 'str', 'len', 'any', 'all', 'int', 'float'):
                raise ValueError('call_outside_scope')
            if not isinstance(n.func, (ast.Name, ast.Attribute)):
                raise ValueError('dynamic_call')
        if isinstance(n, ast.Constant) and (isinstance(n.value, str) and len(n.value) > 200 or isinstance(n.value, (int, float)) and abs(n.value) > 1000000):
            raise ValueError('literal_limit')
    return result


def measure(run, vendor, phase):
    if RUNTIME is None:
        raise ValueError('This optional pypdf experiment requires an explicitly installed Python 3.11 runtime.')
    profile = run / 'pdf-sandbox.sb'
    runtime = RUNTIME.resolve()
    q = lambda p: json.dumps(str(p))
    paths = ['/System', '/usr', '/Library/Developer/CommandLineTools',
             str(runtime.parents[1]), str(vendor.resolve()), str(run.resolve())]
    # run contains only public PDFs/results/candidate code; no credentials or usage DBs.
    rules = '(version 1)\n(deny default)\n(allow process-exec (literal ' + q(runtime) + '))\n'
    rules += '(allow sysctl-read)\n(allow file-read-metadata)\n(allow file-read* (literal "/"))\n'
    rules += '(allow file-read* ' + ' '.join('(subpath ' + q(p) + ')' for p in paths)
    rules += ' (literal ' + q(EVALUATOR) + ') (literal "/dev/null") (literal "/dev/urandom"))\n(deny network*)\n'
    profile.write_text(rules)
    def limits():
        resource.setrlimit(resource.RLIMIT_CPU, (15, 15))
        resource.setrlimit(resource.RLIMIT_FSIZE, (1048576, 1048576))
        resource.setrlimit(resource.RLIMIT_CORE, (0, 0))
    with tempfile.TemporaryDirectory(dir=run, prefix='capture-') as temp:
        out, err = Path(temp) / 'out', Path(temp) / 'err'
        with out.open('wb') as stdout, err.open('wb') as stderr:
            try:
                proc = subprocess.run(['/usr/bin/sandbox-exec', '-f', str(profile), str(runtime), '-I', '-B',
                    str(EVALUATOR), '--vendor', str(vendor.resolve()), '--samples', str(run.resolve()), '--phase', phase],
                    cwd='/private/tmp', env={'PATH': '/usr/bin:/bin', 'TZ': 'UTC'}, stdin=subprocess.DEVNULL,
                    stdout=stdout, stderr=stderr, timeout=30, preexec_fn=limits)
            except subprocess.TimeoutExpired:
                return {'kind': 'evaluator_error', 'phase': phase, 'message': 'wall_timeout'}
        if proc.returncode or out.stat().st_size > 1048576:
            return {'kind': 'evaluator_error', 'phase': phase, 'returncode': proc.returncode,
                    'message': err.read_text(errors='replace')[-1000:]}
        try:
            value = json.loads(out.read_text(), parse_constant=lambda _: (_ for _ in ()).throw(ValueError()))
            assert value['kind'] == 'pdf_space_measurements' and value['phase'] == phase
            assert all(type(value[k]) is int and value[k] >= 0 for k in ('checks', 'passed', 'failed'))
            assert value['checks'] == value['passed'] + value['failed']
            return value
        except (ValueError, KeyError, TypeError, AssertionError):
            return {'kind': 'evaluator_error', 'phase': phase, 'message': 'invalid_measurement_output'}


def request_patch(db, budget, run, state):
    payload = {'model': MODEL, 'stream': False, 'max_tokens': 4096, 'reasoning_effort': 'low',
        'parallel_tool_calls': False, 'tool_choice': 'auto', 'messages': [
        {'role': 'system', 'content': 'You are LabLoop experimental code-repair planner. Propose exactly one minimal patch using propose_patch. '
         'Only edit the displayed font-width initialization region in Font.from_font_resource. Preserve the rest of the file and valid fonts. '
         'The evaluator supplies observations; never invent success. No imports, new functions, I/O, dynamic calls, mutation of mappings, loops, '
         'or callable rebinding. Allowed existing locals and optional locals space_known,has_space,space_mapped,value,v,key,k. '
         'Use existing helper calls, dict get/items/values, isinstance, str, dict, any, all, len, int, float and bounded comparisons. '
         'Generator expressions over the existing maps are permitted. Arithmetic only division. No external lookup or upstream patches.'},
        {'role': 'user', 'content': json.dumps(state, sort_keys=True)}],
        'tools': [{'type': 'function', 'function': {'name': 'propose_patch', 'description': 'One minimal scoped patch.',
        'parameters': {'type': 'object', 'additionalProperties': False, 'properties': {
        'source_sha256': {'type': 'string'}, 'hypothesis': {'type': 'string', 'maxLength': 400},
        'edits': {'type': 'array', 'minItems': 1, 'maxItems': 3, 'items': {'type': 'object', 'additionalProperties': False,
        'properties': {'old': {'type': 'string'}, 'new': {'type': 'string'}}, 'required': ['old', 'new']}}},
        'required': ['source_sha256', 'hypothesis', 'edits']}}}]}
    encoded = json.dumps(payload, ensure_ascii=False).encode()
    if len(encoded) > 48000:
        raise ModelBudgetExceeded('Prompt cap reached.')
    ledger = UsageLedger(db)
    ordinal = usage_summary(db)['request_attempts'] + 1
    allowance = len(encoded) + 4096
    call_id = ledger.reserve(ordinal, digest(encoded), allowance, 4096, 3, 1,
        provider='meta', model=MODEL, endpoint=ENDPOINT,
        guard=lambda key, amount: budget.reserve(key, amount, str(run.resolve()), run_ceiling=Decimal('1'), stage='pilot'))
    def settle(status, counts=None, decision=None):
        cost = ledger.finish(call_id, status, counts, decision)
        budget.finish(call_id, cost, status)
    try:
        inherited = os.environ.pop('MODEL_API_KEY', None)
        try:
            secret = read_key('meta')
        finally:
            if inherited is not None:
                os.environ['MODEL_API_KEY'] = inherited
        if not isinstance(secret, str) or not secret.strip() or '\n' in secret or '\r' in secret:
            raise ValueError('invalid_credential_shape')
        response = transport(payload, secret)
    except Exception as error:
        settle('unknown')
        raise RuntimeError('Provider failure (%s); reservation retained; no retry.' % type(error).__name__) from None
    usage = response.get('usage') if isinstance(response, dict) else None
    if not isinstance(usage, dict) or any(type(usage.get(k)) is not int or not 0 <= usage[k] <= 1000000000 for k in ('prompt_tokens', 'completion_tokens')):
        settle('unknown'); raise RuntimeError('Unknown token usage; stop.')
    counts = usage['prompt_tokens'], usage['completion_tokens']
    if counts[0] > allowance or counts[1] > 4096:
        settle('overrun', counts); raise RuntimeError('Token assumptions exceeded; stop.')
    try:
        choices = response['choices']
        if len(choices) != 1 or choices[0].get('finish_reason') == 'length':
            raise ValueError('invalid_choice')
        calls = choices[0]['message']['tool_calls']
        if len(calls) != 1 or calls[0]['function']['name'] != 'propose_patch':
            raise ValueError('invalid_tool')
        args = json.loads(calls[0]['function']['arguments'], object_pairs_hook=_pairs,
            parse_constant=lambda _: (_ for _ in ()).throw(ValueError()))
        if set(args) != {'source_sha256', 'hypothesis', 'edits'} or not isinstance(args['hypothesis'], str) or len(args['hypothesis']) > 400:
            raise ValueError('invalid_arguments')
        if not isinstance(args['source_sha256'], str) or len(args['source_sha256']) != 64 or any(c not in '0123456789abcdef' for c in args['source_sha256']):
            raise ValueError('invalid_source_hash')
        if not isinstance(args['edits'], list) or not 1 <= len(args['edits']) <= 3:
            raise ValueError('invalid_edits')
        if not all(isinstance(e, dict) and set(e) == {'old', 'new'} and all(isinstance(v, str) and len(v) <= 4000 for v in e.values()) for e in args['edits']):
            raise ValueError('invalid_edit_shape')
        if secret in json.dumps(args):
            raise ValueError('credential_in_decision')
    except (KeyError, TypeError, ValueError, AttributeError, IndexError):
        settle('response_rejected', counts)
        return None
    settle('succeeded', counts, args)
    return PatchProposal(**args)


def prepare(run, vendor):
    if (run / 'plan.json').exists():
        raise ValueError('Prepared plan already exists.')
    source = (vendor / TARGET).read_text()
    search = measure(run, vendor, 'search')
    save(run / 'baseline-search.json', search)
    validation = measure(run, vendor, 'validation')
    save(run / 'baseline-validation.json', validation)
    if search.get('failed') != 2 or search.get('checks') != 3:
        raise RuntimeError('Public baseline did not reproduce expected two failing checks.')
    sources = [Path(__file__).resolve(), EVALUATOR, ROOT / 'scripts/pdf_space_recheck.py', ROOT / 'tests/test_pdf_space_pilot.py', ROOT / 'labloop/code_repair.py',
               ROOT / 'labloop/providers/budget.py', ROOT / 'labloop/providers/settings.py']
    save(run / 'plan.json', {'created_at_utc': datetime.now(timezone.utc).isoformat(),
        'issue': 'https://github.com/py-pdf/pypdf/issues/3978', 'model': MODEL, 'provider': 'meta',
        'hard_ceiling_usd': '70', 'shared_pilot_ceiling_usd': '5', 'run_ceiling_usd': '1', 'max_requests': 3,
        'source_files': {str(p.relative_to(ROOT)): digest(p.read_bytes()) for p in sources},
        'reference_files': {str(p.relative_to(vendor)): digest(p.read_bytes()) for p in vendor.rglob('*') if p.is_file() and '__pycache__' not in p.parts},
        'sample_files': {p.name: digest(p.read_bytes()) for p in run.glob('*.pdf')},
        'target_sha256': digest(source), 'success': 'All 3 search checks then all frozen validation checks; validation not fed back.',
        'validation_checks': validation.get('checks'), 'baseline_validation_failed': validation.get('failed'),
        'prior_work': 'Public issue and comments read, including mention of author fork proposal; no proposed patch source read. Not a novel or blind study.'})
    print('Prepared: %s/3 public search failures; validation %s/%s failures. No API calls.' %
          (search['failed'], validation.get('failed'), validation.get('checks')))


def execute(run, vendor, allow_paid):
    if allow_paid is not True:
        raise ValueError('Explicit --allow-paid required.')
    if (run / 'outcome.json').exists():
        raise ValueError('Run already terminated; preserve it.')
    plan = json.loads((run / 'plan.json').read_text())
    for base, key in ((ROOT, 'source_files'), (vendor, 'reference_files'), (run, 'sample_files')):
        for name, expected in plan[key].items():
            if digest((base / name).read_bytes()) != expected:
                raise ValueError('Frozen input changed: ' + name)
    # Usage journals are outside the sandbox-readable public sample/candidate folder.
    private = ROOT / '.local/pdf-space-pilot' / run.name
    private.mkdir(parents=True, exist_ok=True, mode=0o700)
    os.chmod(private.parent, 0o700)
    os.chmod(private, 0o700)
    db = sqlite3.connect(str(private / 'memory.sqlite3'))
    db.execute('CREATE TABLE IF NOT EXISTS state(id INTEGER PRIMARY KEY,body TEXT NOT NULL)')
    db.execute('INSERT OR REPLACE INTO state VALUES(1,?)', (json.dumps({'model_provider': {'name': 'meta'}}),))
    db.commit()
    os.chmod(private / 'memory.sqlite3', 0o600)
    budget = InvestigationBudget(ROOT / '.local/real-world-investigation.sqlite3')
    source = (vendor / TARGET).read_text()
    a, b = region(source)
    feedback = json.loads((run / 'baseline-search.json').read_text())
    status = 'request_limit_reached'
    try:
        for attempt in range(1, 4):
            state = {'task': 'pypdf issue3978: unused CID32 width must not stand in for an unresolved space glyph.',
                'source_sha256': digest(source), 'editable_region': source[a:b],
                'context': 'Font.from_font_resource computes a space character and width. Type0/CID character_map maps decoded CID strings to Unicode; encoding is either a codec name or a dict. '
                'Other locals: sub_type (e.g. Type0), encoding, character_map, character_widths with default, font_descriptor.flags. '
                '_get_space_char returns a mapped space CID if found, else the literal space. '
                '_add_space_width uses widths.get(space_char,0), then default for fixed-pitch or default//2 otherwise. '
                'Keep normal mapped spaces and simple fonts working. Font.space_char must remain a string; it is used by layout extraction and text appearance generation.',
                'last_observed_search': feedback}
            proposal = request_patch(db, budget, run, state)
            save(run / ('attempt-%02d-proposal.json' % attempt), asdict(proposal) if proposal else {'status': 'response_rejected'})
            if proposal is None:
                feedback = {'error': 'model_response_rejected'}; continue
            try:
                candidate_source = apply(source, proposal)
            except (ValueError, SyntaxError) as error:
                feedback = {'error': 'scope_rejected', 'reason': str(error)}
                save(run / ('attempt-%02d-search.json' % attempt), feedback)
                continue
            candidate = run / ('candidate-%02d' % attempt)
            shutil.copytree(vendor / 'pypdf', candidate / 'pypdf', ignore=shutil.ignore_patterns('__pycache__', '*.pyc'))
            (candidate / TARGET).write_text(candidate_source)
            feedback = measure(run, candidate, 'search')
            save(run / ('attempt-%02d-search.json' % attempt), feedback)
            if feedback.get('kind') == 'evaluator_error':
                status = 'evaluator_error'; break
            if feedback.get('failed') == 0:
                (run / 'candidate.patch').write_text(''.join(difflib.unified_diff(source.splitlines(True), candidate_source.splitlines(True), fromfile='a/'+str(TARGET), tofile='b/'+str(TARGET))))
                validation = measure(run, candidate, 'validation')
                save(run / 'validation.json', validation)
                status = 'verified_local_repair' if validation.get('failed') == 0 else 'validation_failed'
                break
    except ModelBudgetExceeded:
        status = 'model_budget_exhausted'
    except RuntimeError:
        status = 'provider_error'
    finally:
        save(run / 'outcome.json', {'status': status, 'usage': usage_summary(db), 'investigation': budget.summary(),
             'scope': 'Local bounded PDF samples and mapping regressions; not full upstream correctness or accepted contribution.',
             'validation_feedback_to_model': False, 'published': False})
        db.close(); budget.db.close()
        sync_project_usage(private)
    print((run / 'outcome.json').read_text())


if __name__ == '__main__':
    parser = argparse.ArgumentParser()
    parser.add_argument('command', choices=('prepare', 'execute'))
    parser.add_argument('--run-dir', required=True)
    parser.add_argument('--vendor', required=True)
    parser.add_argument('--allow-paid', action='store_true')
    args = parser.parse_args()
    run, vendor = Path(args.run_dir).resolve(), Path(args.vendor).resolve()
    with (run / 'driver.lock').open('a') as lock:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        if args.command == 'prepare': prepare(run, vendor)
        else: execute(run, vendor, args.allow_paid)
