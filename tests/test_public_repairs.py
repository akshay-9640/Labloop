"""S10 campaign: spending sublimits, key handling, scope filter, resume and sandbox canaries. No paid calls."""
import json
import os
import shutil
import tempfile
import unittest
import uuid
from decimal import Decimal
from pathlib import Path
from unittest import mock

from labloop import public_repairs as pr
from labloop.providers.budget import estimated_cost
from labloop.providers.errors import ModelBudgetExceeded

FAKE_KEY = 'fake-key-' + 'x' * 24
HAVE_SOURCES = all((pr.SOURCES / c['dir']).is_dir() for c in pr.CHECKOUTS.values())
HAVE_SANDBOX = Path('/usr/bin/sandbox-exec').exists() and pr.RUNTIME is not None


def reply(args, prompt=1000, completion=200):
    return {'usage': {'prompt_tokens': prompt, 'completion_tokens': completion},
            'choices': [{'finish_reason': 'tool_calls', 'message': {'tool_calls': [
                {'function': {'name': 'propose_patch', 'arguments': json.dumps(args)}}]}}]}


class Temp(unittest.TestCase):
    def setUp(self):
        self.dir = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.dir, True)
        self.budget = pr.CampaignBudget(self.dir / 'ledger' / 'investigation.sqlite3')
        self.addCleanup(self.budget.db.close)

    def seed(self, run, amount, status='succeeded', stage='general'):
        call = uuid.uuid4().hex
        self.budget.db.execute('INSERT INTO requests VALUES(?,?,?,?)', (call, run, str(amount), status))
        self.budget.db.execute('INSERT INTO stages VALUES(?,?)', (call, stage))
        self.budget.db.commit()


class SpendingLimits(Temp):
    def test_per_case_limit_keyed_by_case_not_folder(self):
        self.seed('s10-nine/N01', '0.95')
        with self.assertRaisesRegex(ModelBudgetExceeded, 'per-case'):
            self.budget.reserve_case('a', Decimal('0.06'), 'N01')
        self.budget.reserve_case('b', Decimal('0.06'), 'N02')  # other case unaffected

    def test_campaign_limit_across_cases_and_resumes(self):
        for case in sorted(pr.CASES):
            self.seed('s10-nine/' + case, '0.99')
        self.assertEqual(Decimal(self.budget.campaign_summary()['campaign_committed_usd']), Decimal('8.91'))
        self.seed('s10-nine/N10', '0.9')  # N10 total 1.89 is impossible live; only to exceed $10 here
        with self.assertRaisesRegex(ModelBudgetExceeded, 'campaign'):
            self.budget.reserve_case('c', Decimal('0.5'), 'N02')

    def test_hard_ceiling_includes_pilot_and_history(self):
        self.seed('/old/pilot', '69.98', stage='pilot')
        with self.assertRaisesRegex(ModelBudgetExceeded, '70'):
            self.budget.reserve_case('d', Decimal('0.03'), 'N03')

    def test_unknown_anywhere_blocks(self):
        self.seed('/old/run', '0.01', status='unknown', stage='pilot')
        with self.assertRaisesRegex(ModelBudgetExceeded, 'Unknown'):
            self.budget.reserve_case('e', Decimal('0.01'), 'N03')

    def test_pilot_sublimit_untouched_and_stage_general(self):
        self.budget.reserve_case('f', Decimal('0.01'), 'N04')
        stage = self.budget.db.execute("SELECT stage FROM stages WHERE id='f'").fetchone()[0]
        self.assertEqual(stage, 'general')
        self.assertEqual(self.budget.summary()['pilot_committed_usd'], '0')

    def test_invalid_case_rejected(self):
        with self.assertRaises(ValueError):
            self.budget.reserve_case('g', Decimal('0.01'), 'N07')


@unittest.skipUnless(HAVE_SOURCES, 'pinned S10 sources not prepared')
class Planner(Temp):
    def payload(self, case='N03'):
        files = pr.read_scope(case)
        return files, pr.build_payload(case, files, {'checks': 3}, 1)

    def test_no_key_read_without_literal_opt_in(self):
        _, payload = self.payload()
        reader = mock.Mock(side_effect=AssertionError('key read'))
        db = pr.case_journal('N03', self.dir / 'private')
        for flag in (False, 'yes', 1):
            with self.assertRaisesRegex(ValueError, 'allow-paid'):
                pr.request_patch('N03', db, self.budget, payload, flag, key_reader=reader)
        reader.assert_not_called()
        self.assertEqual(pr.usage_summary(db)['request_attempts'], 0)

    def test_success_meters_and_never_sends_key(self):
        files, payload = self.payload()
        sent = []
        args = {'source_sha256': pr.scope_sha(files), 'hypothesis': 'h',
                'edits': [{'path': 'src/dateutil/rrule.py', 'old': 'a', 'new': 'b'}]}
        transport = lambda p, k: sent.append((p, k)) or reply(args)
        db = pr.case_journal('N03', self.dir / 'private')
        proposal, note = pr.request_patch('N03', db, self.budget, payload, True, transport, lambda: FAKE_KEY)
        self.assertEqual(note, 'proposal')
        self.assertNotIn(FAKE_KEY, json.dumps(sent[0][0]))
        self.assertEqual(self.budget.campaign_summary()['campaign_requests'], 1)
        self.assertEqual(Decimal(self.budget.campaign_summary()['per_case_usd']['N03']), estimated_cost(1000, 200))

    def test_unknown_usage_retains_reservation_and_blocks(self):
        _, payload = self.payload()
        db = pr.case_journal('N03', self.dir / 'private')
        with self.assertRaisesRegex(RuntimeError, 'Unknown token usage'):
            pr.request_patch('N03', db, self.budget, payload, True, lambda p, k: {'choices': []}, lambda: FAKE_KEY)
        self.assertEqual(self.budget.summary()['uncertain_requests'], 1)
        with self.assertRaises(ModelBudgetExceeded):
            pr.request_patch('N04', pr.case_journal('N04', self.dir / 'private'), self.budget, payload, True,
                             lambda p, k: reply({}), lambda: FAKE_KEY)

    def test_provider_error_retained_no_retry(self):
        _, payload = self.payload()
        db = pr.case_journal('N03', self.dir / 'private')
        calls = []

        def boom(p, k):
            calls.append(1)
            raise OSError('down')
        with self.assertRaisesRegex(RuntimeError, 'reservation retained'):
            pr.request_patch('N03', db, self.budget, payload, True, boom, lambda: FAKE_KEY)
        self.assertEqual(len(calls), 1)

    def test_credential_echo_rejected_and_metered(self):
        files, payload = self.payload()
        args = {'source_sha256': pr.scope_sha(files), 'hypothesis': FAKE_KEY,
                'edits': [{'path': 'src/dateutil/rrule.py', 'old': 'a', 'new': 'b'}]}
        db = pr.case_journal('N03', self.dir / 'private')
        proposal, note = pr.request_patch('N03', db, self.budget, payload, True, lambda p, k: reply(args), lambda: FAKE_KEY)
        self.assertIsNone(proposal)
        self.assertIn('credential', note)
        self.assertEqual(pr.usage_summary(db)['request_attempts'], 1)

    def test_request_cap_per_case_persists_across_folders(self):
        files, payload = self.payload()
        args = {'source_sha256': pr.scope_sha(files), 'hypothesis': 'h',
                'edits': [{'path': 'src/dateutil/rrule.py', 'old': 'a', 'new': 'b'}]}
        for _ in range(pr.MAX_REQUESTS):
            db = pr.case_journal('N03', self.dir / 'private')  # reopened as a new folder would
            pr.request_patch('N03', db, self.budget, payload, True, lambda p, k: reply(args), lambda: FAKE_KEY)
            db.close()
        db = pr.case_journal('N03', self.dir / 'private')
        with self.assertRaisesRegex(ModelBudgetExceeded, 'request limit'):
            pr.request_patch('N03', db, self.budget, payload, True, lambda p, k: reply(args), lambda: FAKE_KEY)

    def test_prompt_excludes_references_validation_and_key(self):
        refs = json.loads(pr.REFERENCES.read_text())['patches']
        for case in pr.CASES:
            files = pr.read_scope(case)
            text = json.dumps(pr.build_payload(case, files, {'checks': 1}, 1))
            for edit in refs[case]['edits']:
                self.assertNotIn(json.dumps(edit['new'])[1:-1], text)
            self.assertNotIn('validation', json.loads(text)['messages'][1]['content'].lower().replace('valid existing', ''))
            self.assertLess(len(text.encode()), pr.PROMPT_CAP)


@unittest.skipUnless(HAVE_SOURCES, 'pinned S10 sources not prepared')
class ScopeFilter(unittest.TestCase):
    def proposal(self, case, old, new, path=None):
        files = pr.read_scope(case)
        path = path or pr.scope_files(case)[0]
        return files, pr.Proposal(pr.scope_sha(files), 'h', [{'path': path, 'old': old, 'new': new}])

    def rejects(self, case, old, new, reason):
        files, prop = self.proposal(case, old, new)
        with self.assertRaisesRegex(ValueError, reason):
            pr.apply_patch(case, files, prop)

    def test_reference_controls_are_in_scope(self):
        refs = json.loads(pr.REFERENCES.read_text())['patches']
        self.assertEqual(sorted(refs), sorted(pr.CASES))
        for case, ref in refs.items():
            files = pr.read_scope(case)
            pr.apply_patch(case, files, pr.Proposal(pr.scope_sha(files), ref['hypothesis'], ref['edits']))

    def test_stale_hash(self):
        files, prop = self.proposal('N03', 'line[0] == " "', 'line[0] in " \\t"')
        prop.source_sha256 = '0' * 64
        with self.assertRaisesRegex(ValueError, 'stale'):
            pr.apply_patch('N03', files, prop)

    def test_edit_outside_scoped_function(self):
        self.rejects('N03', '__all__ = [', '__all__ = ["x", ', 'structure_outside_scope|not_unique')

    def test_import_and_dangerous_names(self):
        self.rejects('N03', 'elif i > 0 and line[0] == " ":', 'elif i > 0 and __import__("os").system("x"):', 'name_outside_scope')
        self.rejects('N03', 'elif i > 0 and line[0] == " ":', 'elif i > 0 and open("/etc/passwd"):', 'name_outside_scope')
        self.rejects('N03', '        if unfold:\n', '        import os\n        if unfold:\n', 'forbidden_syntax')

    def test_dunder_lambda_and_repetition(self):
        self.rejects('N03', 'elif i > 0 and line[0] == " ":', 'elif i > 0 and line.__class__:', 'dunder')
        # N03's original body already has a lambda, so test lambda where the original has none.
        self.rejects('N04', '        self._interval = interval\n', '        self._interval = (lambda: interval)()\n', 'forbidden_syntax')
        self.rejects('N03', 'elif i > 0 and line[0] == " ":', 'elif i > 0 and len("x" * i):', 'unbounded_repetition')
        self.rejects('N03', 'elif i > 0 and line[0] == " ":', 'elif i > 0 and 2 ** i:', 'unbounded_power')

    def test_signature_change_and_unknown_path(self):
        self.rejects('N04', 'def __init__(self, freq, dtstart=None,', 'def __init__(self, freq, dtstart=None, extra=1,', 'structure_outside_scope')
        files, prop = self.proposal('N03', 'a', 'b', path='setup.py')
        with self.assertRaisesRegex(ValueError, 'path'):
            pr.apply_patch('N03', files, prop)

    def test_reject_all_control_keeps_structure(self):
        for case in pr.CASES:
            files = pr.read_scope(case)
            control = pr.raise_all(case, files)
            for path in files:
                qualnames = [q for p, q in pr.CASES[case]['scope'] if p == path]
                self.assertEqual(pr.outside(files[path], qualnames), pr.outside(control[path], qualnames))


@unittest.skipUnless(HAVE_SOURCES, 'pinned S10 sources not prepared')
class Resume(Temp):
    def test_run_case_stops_at_cap_and_resume_never_resets(self):
        files = pr.read_scope('N03')
        folder = self.dir / 'campaign'
        folder.mkdir()
        pr.save(folder / 'baseline-N03.json', {'search': {'kind': 's10_checks', 'checks': 1, 'passed': 0, 'failed': 1,
                                                          'results': [{'name': 'x', 'ok': False, 'detail': ''}]},
                                               'validation': {}, 'upstream': {'kind': 's10_upstream', 'outcomes': {}}})
        bad = {'source_sha256': '0' * 64, 'hypothesis': 'h', 'edits': [{'path': 'src/dateutil/rrule.py', 'old': 'a', 'new': 'b'}]}
        calls = []
        transport = lambda p, k: calls.append(p) or reply(bad)
        result = pr.run_case(folder, {}, 'N03', self.budget, True, transport, lambda: FAKE_KEY, self.dir / 'private')
        self.assertEqual(result['status'], 'request_limit_reached')
        self.assertEqual(len(calls), pr.MAX_REQUESTS)
        self.assertIn('stale', json.dumps(json.loads((folder / 'N03' / 'attempt-02-proposal.json').read_text())) +
                      (folder / 'N03' / 'attempt-01-search.json').read_text())
        other = self.dir / 'campaign-2'
        other.mkdir()
        shutil.copy(folder / 'baseline-N03.json', other / 'baseline-N03.json')
        again = pr.run_case(other, {}, 'N03', self.budget, True, transport, lambda: FAKE_KEY, self.dir / 'private')
        self.assertEqual(len(calls), pr.MAX_REQUESTS)  # new folder: no extra request
        self.assertEqual(again['usage']['request_attempts'], pr.MAX_REQUESTS)

    def test_validation_results_never_reach_next_prompt(self):
        files = pr.read_scope('N03')
        folder = self.dir / 'campaign'
        folder.mkdir()
        pr.save(folder / 'baseline-N03.json', {'search': {'kind': 's10_checks', 'checks': 1, 'passed': 0, 'failed': 1,
                                                          'results': [{'name': 'public_x', 'ok': False, 'detail': ''}]},
                                               'validation': {}, 'upstream': {'kind': 's10_upstream', 'outcomes': {'t': 'passed'}}})
        ref = json.loads(pr.REFERENCES.read_text())['patches']['N03']
        good = {'source_sha256': pr.scope_sha(files), 'hypothesis': 'h', 'edits': ref['edits']}
        prompts = []

        def fake_measure(case, root, phase, work):
            if phase == 'upstream':
                return {'kind': 's10_upstream', 'case': case, 'outcomes': {'t': 'passed'}, 'tests': 1, 'passed': 1, 'pytest_exit': 0}
            name = 'SECRET_VALIDATION_NAME' if phase == 'validation' else 'public_x'
            return {'kind': 's10_checks', 'case': case, 'phase': phase, 'checks': 1, 'passed': 1, 'failed': 0,
                    'results': [{'name': name, 'ok': True, 'detail': ''}]}
        with mock.patch.object(pr, 'measure', fake_measure):
            result = pr.run_case(folder, {}, 'N03', self.budget, True, lambda p, k: prompts.append(p) or reply(good),
                                 lambda: FAKE_KEY, self.dir / 'private')
        self.assertEqual(result['status'], 'verified_local_repair')
        self.assertEqual(len(prompts), 1)
        self.assertNotIn('SECRET_VALIDATION_NAME', json.dumps(prompts))
        self.assertFalse(result['validation_feedback_to_model'])


@unittest.skipUnless(HAVE_SANDBOX, 'macOS sandbox-exec and python3.11 required')
class SandboxCanaries(unittest.TestCase):
    def test_worker_cannot_read_outside_write_outside_or_connect(self):
        # System temp folders: present in any clean copy, and outside every sandbox-readable path.
        root = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, root, True)
        secret_dir = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, secret_dir, True)
        (secret_dir / 'canary-secret.txt').write_text('not-a-real-key')
        allowed = root / 'allowed'
        allowed.mkdir()
        canary = allowed / 'canary.py'
        canary.write_text('''import json, os, socket, sys
out = {}
def attempt(name, fn):
    try:
        fn(); out[name] = 'ALLOWED'
    except Exception as e:
        out[name] = 'blocked'
attempt('read_secret', lambda: open(sys.argv[1]).read())
attempt('read_keys_dir', lambda: os.listdir(sys.argv[2]))
attempt('write_outside', lambda: open(sys.argv[3], 'w').write('x'))
attempt('network', lambda: socket.create_connection(('1.1.1.1', 443), timeout=2))
attempt('write_tmp', lambda: open(os.path.join(os.environ['TMPDIR'], 'ok'), 'w').write('x'))
out['env_key'] = 'MODEL_API_KEY' in os.environ
print(json.dumps(out))
''')
        os.environ['MODEL_API_KEY'] = FAKE_KEY
        try:
            result = pr.sandboxed([canary, secret_dir / 'canary-secret.txt', pr.ROOT / '.local/keys', root / 'escape.txt'],
                                  [allowed], root, wall=20, cpu=10)
        finally:
            del os.environ['MODEL_API_KEY']
        value = json.loads(result['stdout'])
        self.assertEqual(value, {'read_secret': 'blocked', 'read_keys_dir': 'blocked', 'write_outside': 'blocked',
                                 'network': 'blocked', 'write_tmp': 'ALLOWED', 'env_key': False})
        self.assertFalse((root / 'escape.txt').exists())

    def test_hang_is_killed_by_wall_limit(self):
        root = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, root, True)
        (root / 'hang.py').write_text('while True:\n    pass\n')
        result = pr.sandboxed([root / 'hang.py'], [root], root, wall=3, cpu=2)
        self.assertTrue(result['timeout'] or result['returncode'] not in (0, None))


if __name__ == '__main__':
    unittest.main()
