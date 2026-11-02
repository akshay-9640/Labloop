"""S11: F1 filter fix (AST-only, never executed), lifetime caps, same money ledger, prompt rules. No paid calls."""
import json
import shutil
import tempfile
import unittest
import uuid
from decimal import Decimal
from pathlib import Path
from unittest import mock

from labloop import public_repairs as s10
from labloop import public_repairs_s11 as s11
from labloop.providers.errors import ModelBudgetExceeded

ROOT = Path(__file__).resolve().parents[1]
FAKE_KEY = 'fake-key-' + 'y' * 24
HAVE_SOURCES = all((s10.SOURCES / c['dir']).is_dir() for c in s10.CHECKOUTS.values())


def reply(args, prompt=1000, completion=200):
    return {'usage': {'prompt_tokens': prompt, 'completion_tokens': completion},
            'choices': [{'finish_reason': 'tool_calls', 'message': {'tool_calls': [
                {'function': {'name': 'propose_patch', 'arguments': json.dumps(args)}}]}}]}


@unittest.skipUnless(HAVE_SOURCES, 'pinned S10 sources not prepared')
class ForbiddenConstructs(unittest.TestCase):
    """Static only: these patches are applied to text and parsed, never written to disk or run."""

    def proposal(self, case, old, new, path=None):
        files = s10.read_scope(case)
        return files, s10.Proposal(s10.scope_sha(files), 'h', [{'path': path or s10.scope_files(case)[0], 'old': old, 'new': new}])

    def rejected_by_s11(self, case, old, new, path=None):
        files, prop = self.proposal(case, old, new, path)
        with self.assertRaisesRegex(ValueError, 'new_or_altered_forbidden|forbidden_syntax'):
            s11.apply_patch(case, files, prop)
        return files, prop

    def test_codex_probe_new_import_alias_call_and_later_assignment(self):
        old = '        if unfold:\n'
        new = "        from os import system as runner\n        runner('true')\n        runner = None\n        if unfold:\n"
        files, prop = self.rejected_by_s11('N03', old, new)
        s10.apply_patch('N03', files, prop)  # documents the S10 gap: accepted statically there

    def test_altered_existing_import(self):
        self.rejected_by_s11('N03', '                    from dateutil import parser\n',
                             '                    from dateutil import parser, tz\n')

    def test_new_global(self):
        self.rejected_by_s11('N03', '        if unfold:\n', '        global TZID_NAMES\n        if unfold:\n')

    def test_new_lambda(self):
        self.rejected_by_s11('N03', '        if unfold:\n', '        f = lambda: 1\n        if unfold:\n')

    def test_new_and_altered_nested_function(self):
        path = 'pypdf/_writer.py'
        self.rejected_by_s11('N10', '        def replace_in_obj(\n', '        def helper():\n            return 1\n\n        def replace_in_obj(\n', path)
        self.rejected_by_s11('N10', '            if isinstance(obj, DictionaryObject):\n                key_val = obj.items()\n',
                             '            if isinstance(obj, DictionaryObject):\n                key_val = list(obj.items())\n', path)

    def test_original_code_and_ordinary_edits_still_accepted(self):
        for case in s10.CASES:
            files = s10.read_scope(case)
            for path, q in s10.CASES[case]['scope']:
                s11.check_no_new_forbidden(files[path], files[path], q)
        refs = json.loads(s10.REFERENCES.read_text())['patches']
        for case, ref in refs.items():
            files = s10.read_scope(case)
            s11.apply_patch(case, files, s10.Proposal(s10.scope_sha(files), '', ref['edits']))

    def test_seven_verified_s10_patches_still_accepted(self):
        evidence = json.loads((ROOT / 'docs/verification/s10-nine-public-repairs.json').read_text())
        accepted = []
        for case, item in evidence['cases'].items():
            if item['live_status'] != 'verified_local_repair':
                continue
            pick = next(a for a in item['attempts'] if a['attempt'] == item['live_selected_attempt'])
            files = s10.read_scope(case)
            s11.apply_patch(case, files, s10.Proposal(**pick['proposal']))
            accepted.append(case)
        self.assertEqual(accepted, ['N01', 'N02', 'N03', 'N04', 'N05', 'N06', 'N08'])

    def test_s10_n10_proposals_still_rejected(self):
        for proposal in s11.s10_candidate('N10'):
            with self.assertRaises(ValueError):
                s11.apply_patch('N10', s10.read_scope('N10'), proposal)


class Temp(unittest.TestCase):
    def setUp(self):
        self.dir = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.dir, True)
        self.budget = s10.CampaignBudget(self.dir / 'ledger' / 'investigation.sqlite3')
        self.addCleanup(self.budget.db.close)

    def seed_journal(self, case, n):
        """Simulate the S10 rows already in the shared per-case journal."""
        db = s10.case_journal(case, self.dir / 'private')
        for i in range(n):
            db.execute("INSERT INTO model_requests(id,attempt,created_at,request_hash,input_allowance,output_cap,reserved_usd,committed_usd,status,provider) "
                       "VALUES (?,?,?,?,?,?,?,?,?,?)", (uuid.uuid4().hex, i + 1, 'x', 'h%d' % i, 1, 1, '0.01', '0.01', 'succeeded', 'meta'))
            call = uuid.uuid4().hex
            self.budget.db.execute('INSERT INTO requests VALUES(?,?,?,?)', (call, 's10-nine/' + case, '0.01', 'succeeded'))
            self.budget.db.execute('INSERT INTO stages VALUES(?,?)', (call, 'general'))
        db.commit()
        self.budget.db.commit()
        return db


@unittest.skipUnless(HAVE_SOURCES, 'pinned S10 sources not prepared')
class LifetimeCapsAndMoney(Temp):
    def args(self, case):
        files = s10.read_scope(case)
        return files, {'source_sha256': s10.scope_sha(files), 'hypothesis': 'h',
                       'edits': [{'path': s10.scope_files(case)[0], 'old': 'a', 'new': 'b'}]}

    def test_caps_aggregate_s10_requests(self):
        for case, prior in (('N09', 1), ('N10', 3)):
            db = self.seed_journal(case, prior)
            files, args = self.args(case)
            payload = s11.build_payload(case, files, {'checks': 1}, prior + 1)
            for _ in range(s11.LIFETIME_CAPS[case] - prior):
                s11.request_patch(case, db, self.budget, payload, True, lambda p, k: reply(args), lambda: FAKE_KEY)
            with self.assertRaisesRegex(ModelBudgetExceeded, 'request limit'):
                s11.request_patch(case, db, self.budget, payload, True, lambda p, k: reply(args), lambda: FAKE_KEY)
            self.assertEqual(s10.usage_summary(db)['request_attempts'], s11.LIFETIME_CAPS[case])
            notes = [r[0] for r in db.execute("SELECT note FROM model_requests WHERE note IS NOT NULL")]
            self.assertTrue(notes and all(n.startswith('S11') for n in notes))

    def test_same_per_case_money_sublimit_includes_s10_spend(self):
        call = uuid.uuid4().hex
        self.budget.db.execute('INSERT INTO requests VALUES(?,?,?,?)', (call, 's10-nine/N10', '0.98', 'succeeded'))
        self.budget.db.execute('INSERT INTO stages VALUES(?,?)', (call, 'general'))
        self.budget.db.commit()
        files, args = self.args('N10')
        db = s10.case_journal('N10', self.dir / 'private')
        with self.assertRaisesRegex(ModelBudgetExceeded, 'per-case'):
            s11.request_patch('N10', db, self.budget, s11.build_payload('N10', files, {}, 1), True,
                              lambda p, k: reply(args), lambda: FAKE_KEY)

    def test_no_key_read_without_literal_opt_in(self):
        files, _ = self.args('N09')
        reader = mock.Mock(side_effect=AssertionError('key read'))
        for flag in (False, 'yes', 1):
            with self.assertRaisesRegex(ValueError, 'allow-paid'):
                s11.request_patch('N09', s10.case_journal('N09', self.dir / 'private'), self.budget,
                                  s11.build_payload('N09', files, {}, 2), flag, key_reader=reader)
        reader.assert_not_called()

    def test_prompt_states_rules_and_requirements_without_hidden_material(self):
        refs = json.loads(s10.REFERENCES.read_text())['patches']
        for case in s11.CASES:
            files = s10.read_scope(case)
            text = s11.build_payload(case, files, {'checks': 1}, s11.S10_REQUESTS[case] + 1)['messages'][1]['content']
            state = json.loads(text)
            self.assertEqual(state['requirements'], s11.REQUIREMENTS[case])
            self.assertIn('allowed_statement_types', json.dumps(state['filter_rules']))
            self.assertEqual(state['attempt'], 1)
            for edit in refs[case]['edits']:
                self.assertNotIn(json.dumps(edit['new'])[1:-1], text)
            for hidden in ('shared_part_released_after_last_user', 'flate_four_bit_padding', 's10_'):
                self.assertNotIn(hidden, text)
            self.assertNotIn(FAKE_KEY, text)

    def test_run_case_continues_lifetime_count_in_new_folder(self):
        db = self.seed_journal('N10', 3)
        db.close()
        folder = self.dir / 's11'
        folder.mkdir()
        s10.save(folder / 'baseline-N10.json', {'search': {'kind': 's10_checks', 'checks': 1, 'passed': 0, 'failed': 1,
                                                            'results': [{'name': 'x', 'ok': False, 'detail': ''}]},
                                                 'validation': {}, 'upstream': {'kind': 's10_upstream', 'outcomes': {}}})
        files, args = self.args('N10')
        args['source_sha256'] = '0' * 64  # stale: scope-rejected, never executed
        calls = []
        result = s11.run_case(folder, 'N10', self.budget, True, lambda p, k: calls.append(p) or reply(args),
                              lambda: FAKE_KEY, self.dir / 'private')
        self.assertEqual(len(calls), 3)
        self.assertEqual(result['status'], 'lifetime_request_limit_reached')
        self.assertEqual(result['lifetime_usage']['request_attempts'], 6)
        other = self.dir / 's11-again'
        other.mkdir()
        shutil.copy(folder / 'baseline-N10.json', other / 'baseline-N10.json')
        s11.run_case(other, 'N10', self.budget, True, lambda p, k: calls.append(p) or reply(args), lambda: FAKE_KEY, self.dir / 'private')
        self.assertEqual(len(calls), 3)


if __name__ == '__main__':
    unittest.main()
