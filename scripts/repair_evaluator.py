"""Independent dateutil checks, run only inside the code-repair sandbox.

No proposed patch or LLM can supply the measurements reported by this evaluator.
This is bounded software validation, not a complete upstream test suite.
"""
import argparse
import datetime as dt
import json
import sys


def cases(phase):
    if phase == 'search':
        invalid = ['+0060', '+0099', '+0560', '+2400', '+9900']
        valid = ['+0000', '+2359', '+0545', '-0330', '+05:45', '-03:30']
    else:
        invalid = []
        valid = []
        for sign in ('+', '-'):
            for sep in ('', ':'):
                for h in (0, 7, 13, 23):
                    for m in (60, 61, 99):
                        invalid.append('%s%02d%s%02d' % (sign, h, sep, m))
                for h in (24, 25, 99):
                    for m in (0, 59):
                        invalid.append('%s%02d%s%02d' % (sign, h, sep, m))
                for h in (0, 1, 5, 12, 23):
                    for m in (0, 15, 30, 45, 59):
                        valid.append('%s%02d%s%02d' % (sign, h, sep, m))
    return invalid, valid


def evaluate(phase):
    import dateutil
    from dateutil.parser import parse, ParserError
    failures = []
    checks = 0
    invalid, valid = cases(phase)
    for offset in invalid:
        checks += 1
        try:
            parse('2024-01-15T12:00:00' + offset)
            failures.append({'case': offset, 'expected': 'ParserError during parse', 'actual': 'accepted'})
        except ParserError:
            pass
        except Exception as error:
            failures.append({'case': offset, 'expected': 'ParserError', 'actual': type(error).__name__})
    for offset in valid:
        checks += 1
        raw = offset[1:].replace(':', '')
        minutes = (int(raw[:2]) * 60 + int(raw[2:])) * (-1 if offset[0] == '-' else 1)
        expected = dt.datetime(2024, 1, 15, 12, tzinfo=dt.timezone(dt.timedelta(minutes=minutes)))
        try:
            result = parse('2024-01-15T12:00:00' + offset)
            assert result.utcoffset() == expected.utcoffset()
            assert result.timestamp() == expected.timestamp()
            assert result.isoformat() == expected.isoformat()
        except Exception as error:
            failures.append({'case': offset, 'expected': 'unchanged valid offset', 'actual': type(error).__name__})
    for text, expected in [('January 15, 2024 12:34', dt.datetime(2024, 1, 15, 12, 34)),
                           ('2024-02-29T23:59:59', dt.datetime(2024, 2, 29, 23, 59, 59)),
                           ('2024-01-15', dt.datetime(2024, 1, 15))]:
        checks += 1
        try:
            assert parse(text) == expected
        except Exception as error:
            failures.append({'case': text, 'expected': 'unchanged naive datetime', 'actual': type(error).__name__})
    return {'kind': 'independent_software_tests', 'phase': phase, 'version': dateutil.__version__,
            'checks': checks, 'passed': checks - len(failures), 'failed': len(failures), 'failures': failures}


if __name__ == '__main__':
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('--vendor', required=True)
    p.add_argument('--phase', choices=['search', 'validation'], required=True)
    args = p.parse_args()
    sys.path.insert(0, args.vendor)
    print(json.dumps(evaluate(args.phase), sort_keys=True))
