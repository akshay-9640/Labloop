"""S08 hardening tests for apply_proposal (R1 structure, R2 memory amplification).

AST-only: every adversarial candidate is parsed and rejected; nothing is executed,
so no large string is ever allocated. A small self-authored fixture with the same
branch shape keeps these tests useful without the optional dateutil install.
"""
import json
import unittest
from pathlib import Path

from labloop import code_repair as cr

ROOT = Path(__file__).resolve().parents[1]
RECEIPT = json.loads((ROOT / 'docs/verification/c29-direct-muse-code-repair.json').read_text())
REAL_PARSER = ROOT / '.local/repair-tools/dateutil/parser/_parser.py'

# Representative shape: an if/elif chain whose numeric-offset clause is followed,
# after the end marker, by a timezone-name block and later sibling clauses.
FIXTURE = '''\
class parser(object):
    def _parse(self, timestr, l, res, len_l, i, info):
        while i < len_l:
            if True:
                if l[i].isdigit():
                    i += 1
''' + cr.START + '''\
                elif res.hour is not None and l[i] in ('+', '-'):
                    signal = (-1, 1)[l[i] == '+']
                    len_li = len(l[i + 1])

                    if len_li == 4:
                        hour_offset = int(l[i + 1][:2])
                        min_offset = int(l[i + 1][2:])
                    elif i + 2 < len_l and l[i + 2] == ':':
                        hour_offset = int(l[i + 1])
                        min_offset = int(l[i + 3])
                        i += 2
                    elif len_li <= 2:
                        hour_offset = int(l[i + 1][:2])
                        min_offset = 0
                    else:
                        raise ValueError(timestr)

                    res.tzoffset = signal * (hour_offset * 3600 + min_offset * 60)

''' + cr.END + '''\
                    if i + 5 < len_l and l[i + 3] == '(':
                        res.tzname = l[i + 4]
                        i += 4
                    i += 1
                elif info.jump(l[i]):
                    i += 1
                else:
                    break
        return res
'''
TZ_LINE = '                    res.tzoffset = signal * (hour_offset * 3600 + min_offset * 60)\n'


def propose(source, *edits):
    return cr.PatchProposal(cr.digest(source), list(edits), 'h')


def before_offset(code, source=FIXTURE):
    """Insert branch-level lines just before the offset is computed."""
    body = ''.join('                    ' + line + '\n' for line in code.splitlines())
    return propose(source, {'old': TZ_LINE, 'new': body + TZ_LINE})


class FixtureSanity(unittest.TestCase):
    def test_fixture_contains_the_recorded_c29_edit_context(self):
        for edit in RECEIPT['proposal']['edits']:
            self.assertEqual(cr.window(FIXTURE).count(edit['old']), 1)


class AcceptedRepairs(unittest.TestCase):
    def test_exact_recorded_c29_guard_is_still_accepted(self):
        edits = RECEIPT['proposal']['edits']
        result = cr.apply_proposal(FIXTURE, propose(FIXTURE, *edits))
        self.assertIn('if hour_offset > 23 or min_offset > 59:\n                        raise ValueError(timestr)', result)

    @unittest.skipUnless(REAL_PARSER.is_file(), 'optional python-dateutil 2.9.0.post0 not installed in .local/repair-tools')
    def test_recorded_c29_proposal_reproduces_the_recorded_patched_source(self):
        source = REAL_PARSER.read_text()
        p = RECEIPT['proposal']
        result = cr.apply_proposal(source, cr.PatchProposal(p['source_sha256'], p['edits'], p['hypothesis']))
        self.assertEqual(cr.digest(result), RECEIPT['patched_parser_sha256'])

    def test_reasonable_bounded_numeric_guards_are_accepted(self):
        for code in ('if hour_offset * 60 + min_offset >= 1440:\n    raise ValueError(timestr)',
                     'if not 0 <= min_offset < 60:\n    raise ValueError(timestr)',
                     'if hour_offset > 23:\n    raise ValueError(timestr)\nif min_offset > 59:\n    raise ValueError(timestr)',
                     'min_offset = int(min_offset)\nif len_li > 4 or hour_offset < 0:\n    raise ValueError(timestr)'):
            with self.subTest(code=code):
                cr.apply_proposal(FIXTURE, before_offset(code))


class R1StructureOutsideBranch(unittest.TestCase):
    def assertStructureRejected(self, proposal):
        with self.assertRaisesRegex(ValueError, 'structure_outside_offset_branch_changed|offset_branch_not_unique'):
            cr.apply_proposal(FIXTURE, proposal)

    def test_s07_reproduction_new_elif_reparents_following_code(self):
        win = cr.window(FIXTURE)
        self.assertStructureRejected(propose(FIXTURE, {'old': win, 'new': win + '                elif len_li:\n                    pass\n'}))

    def test_new_sibling_if_captures_later_clauses(self):
        win = cr.window(FIXTURE)
        self.assertStructureRejected(propose(FIXTURE, {'old': win, 'new': win + '                if len_li:\n                    pass\n'}))

    def test_changed_branch_condition_is_rejected(self):
        old = "                elif res.hour is not None and l[i] in ('+', '-'):\n"
        new = "                elif res.hour is not None and l[i] in ('+', '-') and len_l > 9:\n"
        self.assertStructureRejected(propose(FIXTURE, {'old': old, 'new': new}))

    def test_duplicate_branch_test_is_rejected(self):
        self.assertStructureRejected(before_offset("if res.hour is not None and l[i] in ('+', '-'):\n    pass"))


class R2MemoryAmplification(unittest.TestCase):
    """Never evaluated: each of these would request gigabytes if executed."""

    def assertRejected(self, proposal):
        with self.assertRaisesRegex(ValueError, 'non_numeric|arithmetic_outside|too_many_multiplications'):
            cr.apply_proposal(FIXTURE, proposal)

    def test_s07_reproduction_string_repetition(self):
        self.assertRejected(before_offset("hour_offset = len('x' * 86400 * 86400)"))

    def test_reversed_nested_and_tuple_repetition(self):
        for code in ("hour_offset = len(86400 * 86400 * 'x')", "hour_offset = len(('x' * 86400) * 86400)",
                     "hour_offset = len(86400 * (86400 * 'x'))", 'hour_offset = len((0,) * 86400 * 86400)',
                     'hour_offset = len(l[i] * 86400 * 86400)', 'hour_offset = len(l[i] + l[i])'):
            with self.subTest(code=code):
                self.assertRejected(before_offset(code))

    def test_rebinding_a_string_through_an_allowed_variable(self):
        for code in ("signal = 'x'\nhour_offset = len(signal * 86400 * 86400)",
                     'hour_offset = l[i]\nmin_offset = len(hour_offset * 86400 * 86400)',
                     "min_offset = l[i + 1] or 'x'", "len_li = 'x'\nlen_li *= 86400"):
            with self.subTest(code=code):
                self.assertRejected(before_offset(code))

    def test_repetition_inside_conditions_and_raise(self):
        for code in ("if len('x' * 86400 * 86400) > 0:\n    pass", 'raise ValueError(timestr * 86400 * 86400)'):
            with self.subTest(code=code):
                self.assertRejected(before_offset(code))

    def test_shift_power_and_repeated_squaring(self):
        squaring = '\n'.join(['hour_offset = hour_offset * hour_offset'] * 7)
        for code in ('hour_offset <<= 86400', 'hour_offset **= 86400', 'hour_offset = hour_offset ** 86400', squaring):
            with self.subTest(code=code[:40]):
                self.assertRejected(before_offset(code))


if __name__ == '__main__':
    unittest.main()
