"""S12 (N09 only): independent oracle, lifetime ordinals 3-4, S12 notes, money, prompt and final gate. No paid calls."""
import importlib.util
import json
import shutil
import tempfile
import unittest
import uuid
from pathlib import Path
from unittest import mock

from labloop import public_repairs as s10
from labloop import public_repairs_s11 as s11
from labloop import public_repairs_s12 as s12
from labloop.providers.errors import ModelBudgetExceeded

ROOT = Path(__file__).resolve().parents[1]
FAKE_KEY = 'fake-key-' + 'z' * 24
HAVE_SOURCES = (s10.SOURCES / s10.CHECKOUTS['pypdf']['dir']).is_dir()
_spec = importlib.util.spec_from_file_location('s12_checks', str(ROOT / 'scripts/public_repair_checks_s12.py'))
checks = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(checks)


def reply(args):
    return {'usage': {'prompt_tokens': 1000, 'completion_tokens': 200},
            'choices': [{'finish_reason': 'tool_calls', 'message': {'tool_calls': [
                {'function': {'name': 'propose_patch', 'arguments': json.dumps(args)}}]}}]}


class Oracle(unittest.TestCase):
    def test_pack_unpack_and_levels(self):
        self.assertEqual(checks.pack([[0, 1, 2, 3]], 2), bytes([0b00011011]))
        self.assertEqual(checks.pack([[1, 2, 3], [3, 0, 1]], 2), bytes([0b01101100, 0b11000100]))  # row padding
        self.assertEqual(checks.pack([[15, 0, 5]], 4), bytes([0xF0, 0x50]))
        for bits in (1, 2, 4, 8):
            for width in (1, 3, 7, 9):
                rows = [checks.samples(5 + y, width, bits) for y in range(3)]
                self.assertEqual(checks.unpack(checks.pack(rows, bits), width, 3, bits), rows)
        self.assertEqual(checks.gray([[0, 1, 2, 3]], 2), [0, 85, 170, 255])
        self.assertEqual(checks.gray([[15, 1]], 4), [255, 17])
        self.assertEqual(checks.lookup([[1, 0]], ['a', 'b']), ['b', 'a'])


class Temp(unittest.TestCase):
    def setUp(self):
        self.dir = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.dir, True)
        self.budget = s10.CampaignBudget(self.dir / 'ledger' / 'investigation.sqlite3')
        self.addCleanup(self.budget.db.close)

    def seed(self, rows=2, usd='0.01'):
        db = s10.case_journal('N09', self.dir / 'private')
        for i in range(rows):
            db.execute("INSERT INTO model_requests(id,attempt,created_at,request_hash,input_allowance,output_cap,reserved_usd,committed_usd,status,provider,note) "
                       "VALUES (?,?,?,?,?,?,?,?,?,?,?)", (uuid.uuid4().hex, i + 1, 'x', 'h%d' % i, 1, 1, usd, usd, 'succeeded', 'meta',
                                                          '' if i == 0 else 'S11: proposal'))
            call = uuid.uuid4().hex
            self.budget.db.execute('INSERT INTO requests VALUES(?,?,?,?)', (call, 's10-nine/N09', usd, 'succeeded'))
            self.budget.db.execute('INSERT INTO stages VALUES(?,?)', (call, 'general'))
        db.commit()
        self.budget.db.commit()
        return db


@unittest.skipUnless(HAVE_SOURCES, 'pinned pypdf source not prepared')
class LimitsAndPrompt(Temp):
    def args(self):
        files = s10.read_scope('N09')
        return files, {'source_sha256': s10.scope_sha(files), 'hypothesis': 'h',
                       'edits': [{'path': s10.scope_files('N09')[0], 'old': 'a', 'new': 'b'}]}

    def test_only_lifetime_requests_3_and_4_with_s12_notes(self):
        db = self.seed()
        files, args = self.args()
        for n in (3, 4):
            s12.request_patch(db, self.budget, s12.build_payload(files, {}, n), True, lambda p, k: reply(args), lambda: FAKE_KEY)
        with self.assertRaisesRegex(ModelBudgetExceeded, 'request limit'):
            s12.request_patch(db, self.budget, s12.build_payload(files, {}, 5), True, lambda p, k: reply(args), lambda: FAKE_KEY)
        phases = s12.by_phase(db)
        self.assertEqual({k: v['requests'] for k, v in phases.items()}, {'S10': 1, 'S11': 1, 'S12': 2})
        self.assertEqual(s11.PHASE, 'S11')  # restored after each S12 request

    def test_same_n09_money_sublimit(self):
        db = self.seed(rows=2, usd='0.49')
        files, args = self.args()
        # $0.98 already spent: either the per-case journal or the shared ledger refuses; nothing is reserved.
        with self.assertRaisesRegex(ModelBudgetExceeded, 'per-case|estimated model budget'):
            s12.request_patch(db, self.budget, s12.build_payload(files, {}, 3), True, lambda p, k: reply(args), lambda: FAKE_KEY)
        self.assertEqual(s10.usage_summary(db)['request_attempts'], 2)
        self.assertEqual(self.budget.campaign_summary()['campaign_requests'], 2)

    def test_no_key_read_without_literal_opt_in(self):
        db = self.seed()
        files, _ = self.args()
        reader = mock.Mock(side_effect=AssertionError('key read'))
        for flag in (False, 'yes', 1):
            with self.assertRaisesRegex(ValueError, 'allow-paid'):
                s12.request_patch(db, self.budget, s12.build_payload(files, {}, 3), flag, key_reader=reader)
        reader.assert_not_called()

    def test_prompt_states_requirements_and_prior_failures_but_not_final_checks(self):
        files, _ = self.args()
        text = s12.build_payload(files, {'checks': 1}, 3)['messages'][1]['content']
        state = json.loads(text)
        self.assertEqual(state['requirements'], s12.REQUIREMENTS)
        self.assertEqual((state['attempt'], state['max_attempts']), (1, 2))
        self.assertEqual([f['phase'] for f in state['known_prior_failures']], ['S10', 'S11'])
        self.assertTrue(all(f['patch'].startswith('--- a/pypdf') for f in state['known_prior_failures']))
        self.assertIn('allowed_statement_types', json.dumps(state['filter_rules']))
        self.assertNotIn('final_', text)
        self.assertNotIn(FAKE_KEY, text)
        for edit in json.loads(s10.REFERENCES.read_text())['patches']['N09']['edits']:
            self.assertNotIn(json.dumps(edit['new'])[1:-1], text)


@unittest.skipUnless(HAVE_SOURCES, 'pinned pypdf source not prepared')
class FinalGate(Temp):
    def prepare_folder(self):
        folder = self.dir / 's12'
        folder.mkdir()
        s10.save(folder / 'baseline.json', {'search': {'kind': 's10_checks', 'checks': 1, 'passed': 0, 'failed': 1,
                                                        'results': [{'name': 'public_x', 'ok': False, 'detail': ''}]},
                                             'validation': {}, 'upstream': {'kind': 's10_upstream', 'outcomes': {'t': 'passed'}}})
        return folder

    def fake_measure(self, final_ok, public_results):
        def measure(root, phase, work):
            if phase == 'upstream':
                return {'kind': 's10_upstream', 'case': 'N09', 'outcomes': {'t': 'passed'}, 'tests': 1, 'passed': 1, 'pytest_exit': 0}
            if phase == 'validation':
                return {'kind': 's10_checks', 'case': 'N09', 'phase': phase, 'checks': 1, 'passed': int(final_ok), 'failed': int(not final_ok),
                        'results': [{'name': 'final_secret_check', 'ok': final_ok, 'detail': 'hidden'}]}
            ok = public_results.pop(0)
            return {'kind': 's10_checks', 'case': 'N09', 'phase': phase, 'checks': 1, 'passed': int(ok), 'failed': int(not ok),
                    'results': [{'name': 'public_x', 'ok': ok, 'detail': 'public detail'}]}
        return measure

    def go(self, final_ok, public_results):
        self.seed().close()
        folder = self.prepare_folder()
        ref = json.loads(s10.REFERENCES.read_text())['patches']['N09']
        files = s10.read_scope('N09')
        good = {'source_sha256': s10.scope_sha(files), 'hypothesis': 'h', 'edits': ref['edits']}  # stands in for a model reply
        prompts = []
        with mock.patch.object(s12, 'check_frozen', return_value={'eligible': True}), \
                mock.patch.object(s12, 'measure', self.fake_measure(final_ok, public_results)):
            result = s12.run(folder, True, lambda p, k: prompts.append(p) or reply(good), lambda: FAKE_KEY,
                             self.dir / 'private', self.dir / 'ledger' / 'investigation.sqlite3')
        return result, prompts

    def test_public_failure_fed_back_then_final_once(self):
        result, prompts = self.go(True, [False, True])
        self.assertEqual(result['status'], 'verified_local_repair')
        self.assertEqual(len(prompts), 2)
        self.assertIn('public detail', json.dumps(prompts[1]))
        self.assertNotIn('final_secret_check', json.dumps(prompts))

    def test_final_failure_stops_even_with_request_left(self):
        result, prompts = self.go(False, [True])
        self.assertEqual(result['status'], 'validation_failed')
        self.assertEqual(len(prompts), 1)
        self.assertEqual(result['lifetime_usage']['request_attempts'], 3)


if __name__ == '__main__':
    unittest.main()
