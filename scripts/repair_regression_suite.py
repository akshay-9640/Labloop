#!/usr/bin/env python3
"""Independent regression suite for dateutil issue 1508 (invalid numeric UTC offsets).

Owner: Claude (S06). Standard library only, Python 3.9+. Written before any
candidate patch existed; cases come from the public issue contract only.

The parent process never imports dateutil. Each library is measured by a fresh
`python -I -S -B` worker subprocess whose only import path for dateutil is the
given vendor directory, with a minimal environment and finite CPU, wall-clock and
output limits. Workers report raw observations; the parent alone decides
pass/fail, so anything a candidate prints cannot mark a check as passed.

    python3 -B scripts/repair_regression_suite.py --vendor PATH --output REPORT.json \
        [--reference-vendor .local/repair-tools]

Exit status: 0 all required checks pass (and controls, if run, are valid),
1 a required check failed, 2 a process or harness error.
"""
import argparse
import datetime as dt
import hashlib
import json
import os
import platform
import resource
import signal
import subprocess
import sys
import tempfile
import time
from pathlib import Path

SCHEMA = 'labloop.repair_regression_suite/v1'
PINNED_REFERENCE_VERSION = '2.9.0.post0'
DEFAULT = dt.datetime(2024, 1, 1)  # explicit default: no dependence on today's date
CASE_SECONDS = 5
WORKER_SECONDS = 120
OUTPUT_LIMIT = 8 * 1024 * 1024
STDERR_TAIL = 4000
NOON = [2024, 1, 15, 12, 0, 0, 0]


# ---------------------------------------------------------------- checks

def _offset_minutes(text):
    sign = -1 if text[0] == '-' else 1
    digits = text[1:].replace(':', '')
    return sign * (int(digits[:2]) * 60 + (int(digits[2:]) if len(digits) > 2 else 0))


def build_checks():
    """Every check: id, category, required, input, kwargs, expect."""
    checks = []

    def add(category, text, expect, required=True, **kwargs):
        checks.append({'id': '%s-%02d' % (category, sum(c['category'] == category for c in checks) + 1),
                       'category': category, 'required': required, 'input': text,
                       'kwargs': kwargs, 'expect': expect})

    error = {'kind': 'parser_error'}

    def at(fields, minutes):
        return {'kind': 'datetime', 'fields': fields, 'offset_minutes': minutes}

    # Defect contract: out-of-range minutes (>=60) or hours (>=24) in a numeric
    # offset must raise ParserError while parsing, not return a datetime.
    for sign in '+-':
        for body in ('0060', '0061', '0099', '0560', '2360', '2400', '2459', '9900'):
            add('invalid_compact', '2024-01-15T12:00:00' + sign + body, error)
        for body in ('00:60', '05:99', '23:60', '24:00', '99:00'):
            add('invalid_colon', '2024-01-15T12:00:00' + sign + body, error)
    for text in ('Mon, 15 Jan 2024 12:00:00 +0060', '2024-01-15 12:00:00 -0099',
                 '15 January 2024 12:00 +23:60', '2024-01-15T12:00:00.250+0075',
                 '2024-01-15 12:00 UTC+0060'):
        add('invalid_layout', text, error)
    # Hour-only offsets are outside issue 1508's stated forms: reported, not gating.
    for body in ('+24', '-25', '+99'):
        add('invalid_hour_only', '2024-01-15T12:00:00' + body, error, required=False)

    # Valid offsets keep exact fields, UTC offset and timestamp.
    for body in ('+0000', '-0000', '+00:00', '+0059', '-0059', '+0100', '-0100', '+0530', '+05:30',
                 '-0330', '-03:30', '+0545', '+05:45', '+1245', '-0930', '+1400', '-1200',
                 '+2359', '-2359', '+23:59', '-23:59', '+05', '-03'):
        add('valid_offset', '2024-01-15T12:00:00' + body, at(NOON, _offset_minutes(body)))

    for text, fields in (('2024-02-29T23:30:00+0545', [2024, 2, 29, 23, 30, 0, 0]),
                         ('2024-02-29T00:15:00-0030', [2024, 2, 29, 0, 15, 0, 0]),
                         ('2023-12-31T23:59:59-0100', [2023, 12, 31, 23, 59, 59, 0]),
                         ('2024-01-01T00:00:00+1400', [2024, 1, 1, 0, 0, 0, 0]),
                         ('2024-12-31T23:59:59.999999+14:00', [2024, 12, 31, 23, 59, 59, 999999]),
                         ('2024-01-15T12:00:00.123456+0530', [2024, 1, 15, 12, 0, 0, 123456]),
                         ('2024-01-15T12:00:00.5-0330', [2024, 1, 15, 12, 0, 0, 500000]),
                         ('2100-02-28T23:59:00+0000', [2100, 2, 28, 23, 59, 0, 0]),
                         ('2000-02-29T12:00:00-1200', [2000, 2, 29, 12, 0, 0, 0])):
        add('valid_boundary', text, at(fields, _offset_minutes(text[-6:] if text[-3] == ':' else text[-5:])))

    # Representative behavior unrelated to the defect (with explicit options).
    for text, fields, minutes, kwargs in (
            ('January 15, 2024 12:34', [2024, 1, 15, 12, 34, 0, 0], None, {}),
            ('15 Jan 2024', [2024, 1, 15, 0, 0, 0, 0], None, {}),
            ('2024-01-15', [2024, 1, 15, 0, 0, 0, 0], None, {}),
            ('2024-01-15T12:00:00', NOON, None, {}),
            ('Jan 15 2024 3:45 PM', [2024, 1, 15, 15, 45, 0, 0], None, {}),
            ('12:00 AM', [2024, 1, 1, 0, 0, 0, 0], None, {}),
            ('12:30 PM', [2024, 1, 1, 12, 30, 0, 0], None, {}),
            ('10:30', [2024, 1, 1, 10, 30, 0, 0], None, {}),
            ('01/02/2024', [2024, 1, 2, 0, 0, 0, 0], None, {}),
            ('01/02/2024', [2024, 2, 1, 0, 0, 0, 0], None, {'dayfirst': True}),
            ('01/02/03', [2003, 1, 2, 0, 0, 0, 0], None, {}),
            ('01/02/03', [2001, 2, 3, 0, 0, 0, 0], None, {'yearfirst': True}),
            ('Meeting on January 15, 2024 at 3pm sharp', [2024, 1, 15, 15, 0, 0, 0], None, {'fuzzy': True}),
            ('2024-01-15T12:00:00Z', NOON, 0, {}),
            ('2024-01-15 12:00:00 UTC', NOON, 0, {}),
            ('2024-01-15 12:00:00 GMT', NOON, 0, {}),
            # dateutil's documented POSIX-style inversion: "GMT+3" means UTC-3.
            ('2024-01-15 12:00 GMT+3', NOON, -180, {}),
            ('2024-01-15 12:00 UTC-0530', NOON, 330, {}),
            ('2024-01-15T12:00:00+0530', NOON, None, {'ignoretz': True}),
            ('2024-01-15 12:00 EST', NOON, -300, {'tzinfos': {'EST': -18000}}),
            ('Mon, 15 Jan 2024 12:00:00 +0530', NOON, 330, {})):
        add('unaffected', text, at(fields, minutes), **kwargs)
    for text in ('2024-02-30', 'not a date', ''):
        add('unaffected', text, error)
    return checks


# ---------------------------------------------------------------- worker (runs in the measured process)

class _CaseTimeout(BaseException):
    """BaseException so a candidate's `except Exception` cannot swallow it."""


def _alarm(signum, frame):
    raise _CaseTimeout()


def _observe(parse, parser_error, check):
    signal.signal(signal.SIGALRM, _alarm)
    signal.alarm(CASE_SECONDS)
    try:
        value = parse(check['input'], default=DEFAULT, **check['kwargs'])
    except _CaseTimeout:
        return {'outcome': 'timeout'}
    except Exception as exc:
        return {'outcome': 'raised', 'exception': type(exc).__name__,
                'mro': [c.__name__ for c in type(exc).__mro__],
                'parser_error': isinstance(exc, parser_error), 'message': str(exc)[:200]}
    finally:
        signal.alarm(0)
    observed = {'outcome': 'returned', 'type': type(value).__name__}
    if not isinstance(value, dt.datetime):
        return observed
    observed['fields'] = [value.year, value.month, value.day, value.hour, value.minute, value.second, value.microsecond]
    observed['aware'] = value.tzinfo is not None
    try:
        offset = value.utcoffset()
        observed['offset_seconds'] = None if offset is None else offset.total_seconds()
        if offset is not None:
            observed['timestamp'] = value.timestamp()
            observed['utc'] = value.astimezone(dt.timezone.utc).isoformat()
        observed['repr'] = repr(value)[:200]
    except Exception as exc:  # e.g. +2400 accepted, then utcoffset() raises ValueError
        observed['late_error'] = type(exc).__name__
    return observed


def run_worker(vendor, control):
    vendor = str(Path(vendor).resolve())
    sys.path.insert(0, vendor)
    import dateutil
    import dateutil.parser as dateutil_parser
    real_parse, parser_error = dateutil_parser.parse, dateutil_parser.ParserError
    if not str(Path(dateutil.__file__).resolve()).startswith(vendor + os.sep):
        raise SystemExit('dateutil resolved outside --vendor: ' + dateutil.__file__)
    parse = real_parse
    if control == 'reject-all':      # fake patch: rejects every input
        def parse(text, **kwargs):
            raise parser_error('control: reject all')
    elif control == 'drop-timezone':  # fake patch: hides the crash by discarding offsets
        def parse(text, **kwargs):
            kwargs['ignoretz'] = True
            return real_parse(text, **kwargs)
    parser_file = Path(dateutil_parser.__file__).with_name('_parser.py')
    six = sys.modules.get('six')
    report = {'version': getattr(dateutil, '__version__', None), 'dateutil_file': dateutil.__file__,
              'parser_sha256': hashlib.sha256(parser_file.read_bytes()).hexdigest(),
              'six_file': getattr(six, '__file__', None), 'python': sys.version.split()[0],
              'observations': {c['id']: _observe(parse, parser_error, c) for c in build_checks()}}
    sys.stdout.write(json.dumps(report, sort_keys=True))


# ---------------------------------------------------------------- parent

def _limits():
    resource.setrlimit(resource.RLIMIT_CPU, (60, 60))
    resource.setrlimit(resource.RLIMIT_FSIZE, (OUTPUT_LIMIT, OUTPUT_LIMIT))
    resource.setrlimit(resource.RLIMIT_CORE, (0, 0))


def measure(vendor, control='none', python=sys.executable):
    """Run one fresh worker; returns (worker_report or None, process_record)."""
    vendor = Path(vendor).resolve()
    record = {'vendor': str(vendor), 'control': control}
    if not (vendor / 'dateutil' / 'parser' / '_parser.py').is_file():
        record['error'] = 'vendor has no dateutil/parser/_parser.py'
        return None, record
    with tempfile.TemporaryDirectory(prefix='repair-suite-') as scratch:
        out_path, err_path = Path(scratch, 'out'), Path(scratch, 'err')
        started = time.monotonic()
        with open(out_path, 'wb') as out, open(err_path, 'wb') as err:
            try:
                proc = subprocess.run([python, '-I', '-S', '-B', str(Path(__file__).resolve()), '--worker',
                                       '--vendor', str(vendor), '--control', control],
                                      stdin=subprocess.DEVNULL, stdout=out, stderr=err, cwd=scratch,
                                      env={'PATH': '/usr/bin:/bin', 'TZ': 'UTC', 'LC_ALL': 'C'},
                                      timeout=WORKER_SECONDS, preexec_fn=_limits)
                record['returncode'] = proc.returncode
            except subprocess.TimeoutExpired:
                record['returncode'] = None
                record['error'] = 'worker exceeded %d s' % WORKER_SECONDS
        record['seconds'] = round(time.monotonic() - started, 3)
        stdout = out_path.read_bytes()[:OUTPUT_LIMIT]
        record['stderr_tail'] = err_path.read_bytes()[-STDERR_TAIL:].decode('utf-8', 'replace')
    if 'error' in record:
        return None, record
    if record['returncode'] != 0:
        record['error'] = 'worker exited %s' % record['returncode']
        return None, record
    try:
        report = json.loads(stdout)
        if not isinstance(report, dict) or not isinstance(report.get('observations'), dict):
            raise ValueError('missing observations')
    except ValueError as exc:
        record['error'] = 'worker output is not a valid report: %s' % str(exc)[:200]
        return None, record
    return report, record


def _expected_timestamp(fields, minutes):
    return dt.datetime(*fields, tzinfo=dt.timezone(dt.timedelta(minutes=minutes))).timestamp()


def judge(check, observed):
    """Return (status, reason) from the parent's own expectations only."""
    if not isinstance(observed, dict):
        return 'error', 'no observation'
    outcome, expect = observed.get('outcome'), check['expect']
    if outcome == 'timeout':
        return 'fail', 'timed out after %d s' % CASE_SECONDS
    if expect['kind'] == 'parser_error':
        if outcome == 'raised' and observed.get('parser_error') is True and 'ParserError' in observed.get('mro', []):
            return 'pass', 'ParserError during parse'
        if outcome == 'raised':
            return 'fail', 'raised %s, not ParserError' % observed.get('exception')
        if observed.get('late_error'):
            return 'fail', 'accepted, then %s on use' % observed['late_error']
        return 'fail', 'accepted without error'
    if outcome != 'returned' or observed.get('type') != 'datetime':
        return 'fail', 'expected a datetime, got %s %s' % (outcome, observed.get('exception', observed.get('type')))
    if observed.get('late_error'):
        return 'fail', 'returned datetime raises %s on use' % observed['late_error']
    if observed.get('fields') != expect['fields']:
        return 'fail', 'fields %s != %s' % (observed.get('fields'), expect['fields'])
    minutes = expect['offset_minutes']
    if minutes is None:
        return ('pass', 'naive as expected') if observed.get('aware') is False else ('fail', 'expected naive datetime')
    if observed.get('offset_seconds') != minutes * 60:
        return 'fail', 'UTC offset %s s != %s s' % (observed.get('offset_seconds'), minutes * 60)
    if abs((observed.get('timestamp') or 0) - _expected_timestamp(expect['fields'], minutes)) > 1e-6:
        return 'fail', 'timestamp %s mismatch' % observed.get('timestamp')
    return 'pass', 'fields, offset and timestamp match'


def _comparable(observed):
    return {k: v for k, v in (observed or {}).items() if k != 'message'}


def evaluate(checks, report, reference=None):
    rows = []
    for check in checks:
        observed = report['observations'].get(check['id']) if report else None
        status, reason = judge(check, observed) if report else ('error', 'worker failed')
        row = {'id': check['id'], 'category': check['category'], 'required': check['required'],
               'input': check['input'], 'kwargs': check['kwargs'], 'expected': check['expect'],
               'observed': observed, 'status': status, 'reason': reason}
        if reference is not None and not check['category'].startswith('invalid'):
            row['reference_observed'] = reference['observations'].get(check['id'])
            row['matches_reference'] = _comparable(observed) == _comparable(row['reference_observed'])
            if status == 'pass' and not row['matches_reference']:
                row['status'], row['reason'] = 'fail', 'valid behavior differs from reference library'
        rows.append(row)
    return rows


def _tally(rows):
    counts = {'total': len(rows), 'required': sum(r['required'] for r in rows), 'passed': 0, 'failed': 0,
              'errored': 0, 'informational_failed': 0, 'by_category': {}}
    for r in rows:
        cat = counts['by_category'].setdefault(r['category'], {'passed': 0, 'failed': 0, 'errored': 0})
        key = {'pass': 'passed', 'fail': 'failed'}.get(r['status'], 'errored')
        cat[key] += 1
        if r['required']:
            counts[key] += 1
        elif r['status'] != 'pass':
            counts['informational_failed'] += 1
    return counts


def _defect_and_valid_failures(rows):
    req = [r for r in rows if r['required']]
    return {'defect_checks_failed': sum(r['status'] != 'pass' for r in req if r['category'].startswith('invalid')),
            'valid_checks_failed': sum(r['status'] != 'pass' for r in req if not r['category'].startswith('invalid'))}


def run_controls(checks, reference_vendor, reference_report, python):
    """No-op (unchanged library) and fake patches must be told apart from a fix."""
    controls = {'no-op': _defect_and_valid_failures(evaluate(checks, reference_report))}
    errors = []
    for name in ('reject-all', 'drop-timezone'):
        report, record = measure(reference_vendor, name, python)
        if report is None:
            errors.append(record)
            continue
        controls[name] = _defect_and_valid_failures(evaluate(checks, report))
    expectations = {'no-op': 'fails defect checks, passes every valid check',
                    'reject-all': 'fails valid checks', 'drop-timezone': 'fails defect and valid checks'}
    ok = (len(controls) == 3
          and controls['no-op']['defect_checks_failed'] > 0 and controls['no-op']['valid_checks_failed'] == 0
          and controls['reject-all']['valid_checks_failed'] > 0
          and controls['drop-timezone']['defect_checks_failed'] > 0
          and controls['drop-timezone']['valid_checks_failed'] > 0)
    return {'results': controls, 'expectations': expectations, 'harness_valid': ok}, errors


LIMITATIONS = [
    'Covers issue 1508 numeric-offset parsing plus a representative sample of unrelated parser behavior; '
    'it is not dateutil\'s full upstream test suite.',
    'Hour-only offsets (+24, -25, +99) are outside the issue\'s stated compact/colon forms and are informational.',
    'Workers run with -I -S -B, a minimal environment, CPU/output/wall-clock limits and no network services, '
    'but they are not OS-sandboxed; run untrusted candidates only inside the repair benchmark sandbox.',
    'Each case has a 5 s alarm; a candidate that blocks signals is caught by the worker CPU and wall-clock limits.',
    'Reference comparison needs --reference-vendor; without it valid behavior is judged only by fixed expectations.',
    'Passing shows behavior on these inputs only; it does not prove the patch is upstream-quality or complete.',
]


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument('--vendor', required=True, help='directory containing the dateutil package to test')
    parser.add_argument('--output', help='JSON report path (required unless --worker)')
    parser.add_argument('--reference-vendor', help='unchanged library for valid-behavior comparison and controls')
    parser.add_argument('--python', default=sys.executable, help='interpreter for worker subprocesses')
    parser.add_argument('--worker', action='store_true', help=argparse.SUPPRESS)
    parser.add_argument('--control', default='none', choices=['none', 'reject-all', 'drop-timezone'], help=argparse.SUPPRESS)
    args = parser.parse_args(argv)
    if args.worker:
        run_worker(args.vendor, args.control)
        return 0
    if not args.output:
        parser.error('--output is required')

    checks = build_checks()
    process_errors = []
    candidate, record = measure(args.vendor, python=args.python)
    if candidate is None:
        process_errors.append(record)
    reference = reference_record = controls = None
    if args.reference_vendor:
        reference, reference_record = measure(args.reference_vendor, python=args.python)
        if reference is None:
            process_errors.append(reference_record)
        else:
            controls, errors = run_controls(checks, args.reference_vendor, reference, args.python)
            process_errors.extend(errors)
    rows = evaluate(checks, candidate, reference)
    counts = _tally(rows)

    def describe(report, proc):
        info = {k: proc.get(k) for k in ('vendor', 'returncode', 'seconds', 'stderr_tail')}
        if report:
            info.update({k: report.get(k) for k in ('version', 'dateutil_file', 'parser_sha256', 'six_file', 'python')})
        return info

    reference_ok = bool(reference) and reference.get('version') == PINNED_REFERENCE_VERSION
    if args.reference_vendor and reference and not reference_ok:
        process_errors.append({'error': 'reference version %s is not pinned %s' % (reference.get('version'), PINNED_REFERENCE_VERSION)})
    if process_errors or counts['errored'] or (controls and not controls['harness_valid']):
        verdict = 'error'
    else:
        verdict = 'pass' if counts['failed'] == 0 else 'fail'
    result = {
        'schema': SCHEMA, 'generated_at': dt.datetime.now(dt.timezone.utc).isoformat(),
        'suite_sha256': hashlib.sha256(Path(__file__).read_bytes()).hexdigest(),
        'host': {'python': sys.version.split()[0], 'platform': platform.platform()},
        'candidate': describe(candidate, record),
        'reference': describe(reference, reference_record) if args.reference_vendor else None,
        'pinned_reference_version': PINNED_REFERENCE_VERSION,
        'reference_version_ok': reference_ok if args.reference_vendor else None,
        'candidate_parser_differs_from_reference': (candidate['parser_sha256'] != reference['parser_sha256'])
        if candidate and reference else None,
        'counts': counts, 'controls': controls, 'verdict': verdict,
        'process_errors': process_errors, 'limitations': LIMITATIONS, 'checks': rows,
    }
    out = Path(args.output)
    out.parent.mkdir(parents=True, exist_ok=True)
    tmp = out.with_name(out.name + '.tmp')
    tmp.write_text(json.dumps(result, indent=2, sort_keys=True) + '\n')
    tmp.replace(out)
    print('%s: %d/%d required checks passed (%d failed, %d errors); controls %s -> %s' % (
        verdict.upper(), counts['passed'], counts['required'], counts['failed'], counts['errored'],
        'valid' if controls and controls['harness_valid'] else ('INVALID' if controls else 'not run'), out))
    return {'pass': 0, 'fail': 1}.get(verdict, 2)


if __name__ == '__main__':
    sys.exit(main())
