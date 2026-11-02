"""S06 independent review tests for labloop/code_repair.py (owner: Claude).

Offline only: temporary directories, fake transports and fake keys. Nothing here
reads .local/keys, providers.json or usage.sqlite3, or opens a network connection
beyond a loopback canary that the sandbox must refuse.

Tests named in docs/handoffs/CLAUDE_CODE_REPAIR_REVIEW.md as "open findings" fail
on purpose against the current module: each states a requirement from the S06
brief or the module's own docstrings that the code does not yet meet.
"""
import json
import os
import signal
import socket
import sqlite3
import stat
import tempfile
import threading
import unittest
from decimal import Decimal
from pathlib import Path
from unittest import mock
from urllib.error import HTTPError

from labloop import code_repair as cr
from labloop.providers.budget import estimated_cost
from labloop.providers.errors import ModelBudgetExceeded

ROOT = Path(__file__).resolve().parents[1]
BASELINE_PARSER = ROOT / '.local/repair-tools/dateutil/parser/_parser.py'
FAKE_KEY = 'fake-meta-key-for-tests-only'
D = Decimal


def tool_response(arguments, prompt=1000, completion=200, finish='tool_calls', name='propose_patch', calls=1):
    raw = arguments if isinstance(arguments, str) else json.dumps(arguments)
    call = {'type': 'function', 'function': {'name': name, 'arguments': raw}}
    return {'choices': [{'finish_reason': finish, 'message': {'tool_calls': [call] * calls}}],
            'usage': {'prompt_tokens': prompt, 'completion_tokens': completion}}


def good_args():
    return {'source_sha256': 'a' * 64, 'hypothesis': 'Reject out-of-range minutes.',
            'edits': [{'old': 'x', 'new': 'y'}]}


class Workspace(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.root = Path(self._tmp.name).resolve()
        self.budget_path = self.root / 'private' / 'investigation.sqlite3'
        self.run_dir = self.root / 'run-a'
        self.run_dir.mkdir()

    def tearDown(self):
        self._tmp.cleanup()

    def budget(self):
        b = cr.InvestigationBudget(self.budget_path)
        self.addCleanup(b.db.close)
        return b

    def budget_rows(self):
        with sqlite3.connect(str(self.budget_path)) as db:
            return db.execute('SELECT id,run,amount,status FROM requests').fetchall()

    def planner(self, transport=None, key_reader=None, allow_paid=True, budget=None, run_dir=None):
        connection = sqlite3.connect(str((run_dir or self.run_dir) / 'run.sqlite3'))
        self.addCleanup(connection.close)
        self.transport = transport or mock.Mock(return_value=tool_response(good_args()))
        self.key_reader = key_reader or mock.Mock(return_value=FAKE_KEY)
        return cr.CodeRepairPlanner(connection, budget or self.budget(), run_dir or self.run_dir,
                                    allow_paid=allow_paid, request_transport=self.transport,
                                    key_reader=self.key_reader)

    def ledger_rows(self, planner):
        return planner.ledger.connection.execute(
            'SELECT status,committed_usd,reserved_usd,prompt_tokens,completion_tokens,decision,note FROM model_requests').fetchall()


# ------------------------------------------------------------------ paid opt-out

class PaidOptOutTests(Workspace):
    def test_opt_out_reads_no_key_and_dispatches_nothing(self):
        p = self.planner(allow_paid=False)
        with self.assertRaises(ValueError):
            p.propose({'source_sha256': 'a' * 64})
        self.key_reader.assert_not_called()
        self.transport.assert_not_called()
        self.assertEqual(self.ledger_rows(p), [])
        self.assertEqual(self.budget_rows(), [])

    def test_default_key_reader_untouched_when_opted_out(self):
        with mock.patch.object(cr, 'read_key', side_effect=AssertionError('key read')) as read_key:
            connection = sqlite3.connect(':memory:')
            self.addCleanup(connection.close)
            p = cr.CodeRepairPlanner(connection, self.budget(), self.run_dir)
            with self.assertRaises(ValueError):
                p.propose({})
            read_key.assert_not_called()

    def test_opt_in_must_be_literal_true(self):
        # Open finding: a truthy non-bool such as the string "false" enables paid calls.
        p = self.planner(allow_paid='false')
        with self.assertRaises(ValueError):
            p.propose({'source_sha256': 'a' * 64})
        self.transport.assert_not_called()


# ------------------------------------------------------------------ InvestigationBudget

class BudgetTests(Workspace):
    def test_storage_is_private(self):
        self.budget()
        self.assertEqual(stat.S_IMODE(self.budget_path.stat().st_mode), 0o600)
        self.assertEqual(stat.S_IMODE(self.budget_path.parent.stat().st_mode), 0o700)

    def test_symlinked_file_or_parent_refused(self):
        real = self.root / 'real'
        real.mkdir()
        (self.root / 'link-dir').symlink_to(real)
        with self.assertRaises(ValueError):
            cr.InvestigationBudget(self.root / 'link-dir' / 'b.sqlite3')
        (real / 'target.sqlite3').write_bytes(b'')
        (real / 'link.sqlite3').symlink_to(real / 'target.sqlite3')
        with self.assertRaises(ValueError):
            cr.InvestigationBudget(real / 'link.sqlite3')

    def test_reserve_and_settle_lower_actual_cost(self):
        b = self.budget()
        b.reserve('c1', D('0.08'), 'run-a')
        b.finish('c1', D('0.02'), 'succeeded')
        s = b.summary()
        self.assertEqual((s['requests'], D(s['estimated_committed_usd']), s['uncertain_requests']), (1, D('0.02'), 0))
        self.assertEqual(s['hard_ceiling_usd'], '70')

    def test_pilot_cap_of_five_per_run_across_budget_objects(self):
        self.budget().reserve('c1', D('3'), 'run-a')
        self.budget().finish('c1', D('3'), 'succeeded')
        with self.assertRaises(ModelBudgetExceeded):
            self.budget().reserve('c2', D('2.01'), 'run-a')
        self.budget().reserve('c3', D('2'), 'run-a')  # exactly $5 is allowed
        self.budget().finish('c3', D('2'), 'succeeded')
        with self.assertRaises(ModelBudgetExceeded):
            self.budget().reserve('c4', D('0.00000001'), 'run-a')

    def test_seventy_dollar_ceiling_across_runs_and_objects(self):
        for n in range(14):
            b = cr.InvestigationBudget(self.budget_path)
            b.reserve('c%d' % n, D('5'), 'run-%d' % n)
            b.finish('c%d' % n, D('5'), 'succeeded')
            b.db.close()
        b = self.budget()
        self.assertEqual(D(b.summary()['estimated_committed_usd']), D('70'))
        with self.assertRaises(ModelBudgetExceeded):
            b.reserve('over', D('0.00000001'), 'run-new')
        with self.assertRaises(ModelBudgetExceeded):
            b.reserve('over2', D('0.01'), 'run-new', run_ceiling=D('70'))

    def test_run_ceiling_cannot_exceed_seventy_or_be_nonpositive(self):
        b = self.budget()
        for ceiling in ('70.01', '0', '-1', 'Infinity', 'NaN'):
            with self.subTest(ceiling=ceiling), self.assertRaises((ValueError, ArithmeticError)):
                b.reserve('c-' + ceiling, D('0.01'), 'run-a', run_ceiling=D(ceiling))
        self.assertEqual(self.budget_rows(), [])

    def test_invalid_or_nonfinite_amounts_rejected_without_rows(self):
        b = self.budget()
        for amount in ('NaN', 'sNaN', 'Infinity', '-Infinity', '-0.01', 'abc', float('nan'), float('inf')):
            with self.subTest(amount=amount), self.assertRaises((ValueError, ArithmeticError)):
                b.reserve('c-%r' % (amount,), amount, 'run-a')
        self.assertEqual(self.budget_rows(), [])

    def test_outstanding_reservation_blocks_other_objects_and_runs(self):
        self.budget().reserve('c1', D('0.08'), 'run-a')  # process "dies" here: never settled
        with self.assertRaises(ModelBudgetExceeded):
            self.budget().reserve('c2', D('0.01'), 'run-b')
        self.assertEqual(self.budget().summary()['uncertain_requests'], 1)

    def test_unknown_outcome_keeps_full_reservation_and_blocks(self):
        b = self.budget()
        b.reserve('c1', D('0.08'), 'run-a')
        b.finish('c1', D('0.01'), 'unknown')
        self.assertEqual(self.budget_rows(), [('c1', 'run-a', '0.08', 'unknown')])
        with self.assertRaises(ModelBudgetExceeded):
            self.budget().reserve('c2', D('0.01'), 'run-a')

    def test_cost_above_reservation_becomes_overrun_and_blocks(self):
        b = self.budget()
        b.reserve('c1', D('0.08'), 'run-a')
        b.finish('c1', D('0.09'), 'succeeded')
        self.assertEqual(self.budget_rows()[0][2:], ('0.09', 'overrun'))
        with self.assertRaises(ModelBudgetExceeded):
            b.reserve('c2', D('0.01'), 'run-a')

    def test_settlement_rejects_repeats_unknown_ids_and_bad_amounts(self):
        b = self.budget()
        b.reserve('c1', D('0.08'), 'run-a')
        for amount in ('NaN', 'Infinity', '-0.01', 'abc'):
            with self.subTest(amount=amount), self.assertRaises((ValueError, ArithmeticError)):
                b.finish('c1', amount, 'succeeded')
        self.assertEqual(self.budget_rows()[0][3], 'reserved')  # failed settlement changed nothing
        with self.assertRaises(ValueError):
            b.finish('missing', D('0.01'), 'succeeded')
        b.finish('c1', D('0.05'), 'succeeded')
        with self.assertRaises(ValueError):
            b.finish('c1', D('0.01'), 'succeeded')
        self.assertEqual(self.budget_rows()[0][2:], ('0.05', 'succeeded'))

    def test_duplicate_call_id_rejected_and_rolled_back(self):
        b = self.budget()
        b.reserve('c1', D('0.01'), 'run-a')
        b.finish('c1', D('0.01'), 'succeeded')
        with self.assertRaises(sqlite3.IntegrityError):
            b.reserve('c1', D('0.01'), 'run-a')
        b.reserve('c2', D('0.01'), 'run-a')  # connection not left inside a failed transaction

    def test_state_persists_across_reopen(self):
        b = self.budget()
        b.reserve('c1', D('1.5'), 'run-a')
        b.finish('c1', D('1.25'), 'succeeded')
        b.db.close()
        self.assertEqual(self.budget().summary()['estimated_committed_usd'], '1.25')

    def test_concurrent_reservations_admit_exactly_one(self):
        cr.InvestigationBudget(self.budget_path).db.close()
        start, results, lock = threading.Barrier(8), [], threading.Lock()

        def worker(n):
            b = cr.InvestigationBudget(self.budget_path)
            start.wait()
            try:
                b.reserve('c%d' % n, D('1'), 'run-%d' % n)
                outcome = 'ok'
            except ModelBudgetExceeded:
                outcome = 'blocked'
            except Exception as exc:  # e.g. "database is locked" would be a defect
                outcome = type(exc).__name__
            finally:
                b.db.close()
            with lock:
                results.append(outcome)

        threads = [threading.Thread(target=worker, args=(n,)) for n in range(8)]
        for t in threads:
            t.start()
        for t in threads:
            t.join(30)
        self.assertEqual(sorted(results), ['blocked'] * 7 + ['ok'])
        self.assertEqual(len(self.budget_rows()), 1)


# ------------------------------------------------------------------ CodeRepairPlanner

class PlannerTests(Workspace):
    def test_valid_tool_call_returns_proposal_and_meters_actual_tokens(self):
        p = self.planner()
        proposal = p.propose({'source_sha256': 'a' * 64, 'window': 'w'})
        self.assertIsInstance(proposal, cr.PatchProposal)
        self.assertEqual(proposal.hypothesis, 'Reject out-of-range minutes.')
        payload, secret = self.transport.call_args[0]
        self.assertEqual(secret, FAKE_KEY)
        self.assertNotIn(FAKE_KEY, json.dumps(payload))
        self.assertEqual((payload['model'], payload['max_tokens'], payload['stream']), (cr.MODEL, 4096, False))
        status, committed, *_ = self.ledger_rows(p)[0]
        self.assertEqual((status, D(committed)), ('succeeded', estimated_cost(1000, 200)))
        self.assertEqual(self.budget_rows()[0][2:], (str(estimated_cost(1000, 200)), 'succeeded'))
        self.assertEqual(self.budget_rows()[0][1], str(self.run_dir.resolve()))

    def test_secret_never_persisted(self):
        p = self.planner()
        p.propose({'source_sha256': 'a' * 64})
        for path in (self.run_dir / 'run.sqlite3', self.budget_path):
            self.assertNotIn(FAKE_KEY.encode(), path.read_bytes())

    def test_transport_failure_retains_reservation_and_blocks_without_rereading_key(self):
        for error in (HTTPError(cr.ENDPOINT, 500, 'err', None, None), HTTPError(cr.ENDPOINT, 401, 'no', None, None),
                      TimeoutError('t'), OSError('reset')):
            with self.subTest(error=repr(error)):
                self.tearDown(); self.setUp()
                p = self.planner(transport=mock.Mock(side_effect=error))
                with self.assertRaises(RuntimeError) as ctx:
                    p.propose({'source_sha256': 'a' * 64})
                self.assertNotIn(FAKE_KEY, str(ctx.exception))
                status, committed, reserved = self.ledger_rows(p)[0][:3]
                self.assertEqual((status, committed), ('unknown', reserved))
                self.assertEqual(self.budget_rows()[0][2:], (reserved, 'unknown'))
                self.key_reader.reset_mock()
                with self.assertRaises(ModelBudgetExceeded):
                    p.propose({'source_sha256': 'a' * 64})
                self.key_reader.assert_not_called()
                self.assertEqual(self.transport.call_count, 1)

    def test_missing_or_invalid_usage_retains_reservation_and_blocks(self):
        bad_usages = [None, {}, {'prompt_tokens': 10}, {'prompt_tokens': 1.0, 'completion_tokens': 1},
                      {'prompt_tokens': True, 'completion_tokens': 1}, {'prompt_tokens': -1, 'completion_tokens': 1},
                      {'prompt_tokens': 10 ** 10, 'completion_tokens': 1}]
        for usage in bad_usages:
            with self.subTest(usage=usage):
                self.tearDown(); self.setUp()
                body = tool_response(good_args())
                body['usage'] = usage
                p = self.planner(transport=mock.Mock(return_value=body))
                with self.assertRaises(RuntimeError):
                    p.propose({'source_sha256': 'a' * 64})
                self.assertEqual(self.budget_rows()[0][3], 'unknown')
                with self.assertRaises(ModelBudgetExceeded):
                    p.propose({'source_sha256': 'a' * 64})

    def test_token_overrun_stops_spending(self):
        for prompt, completion in ((10 ** 8, 10), (100, 4097)):
            with self.subTest(prompt=prompt, completion=completion):
                self.tearDown(); self.setUp()
                p = self.planner(transport=mock.Mock(return_value=tool_response(good_args(), prompt, completion)))
                with self.assertRaises(RuntimeError):
                    p.propose({'source_sha256': 'a' * 64})
                self.assertEqual(self.ledger_rows(p)[0][0], 'overrun')
                self.assertEqual(self.budget_rows()[0][3], 'overrun')
                with self.assertRaises(ModelBudgetExceeded):
                    p.propose({'source_sha256': 'a' * 64})
                self.assertEqual(self.transport.call_count, 1)

    def test_malformed_tool_output_is_metered_and_never_executed(self):
        ok = good_args()
        variants = {
            'no choices': {'usage': {'prompt_tokens': 50, 'completion_tokens': 5}},
            'truncated': tool_response(ok, finish='length'),
            'two calls': tool_response(ok, calls=2),
            'wrong tool': tool_response(ok, name='run_shell'),
            'invalid json': tool_response('{"edits": ['),
            'non-string arguments': tool_response(ok),
            'extra key': tool_response(dict(ok, command='rm -rf /')),
            'missing key': tool_response({k: v for k, v in ok.items() if k != 'edits'}),
            'long hypothesis': tool_response(dict(ok, hypothesis='h' * 401)),
            'non-string hypothesis': tool_response(dict(ok, hypothesis=['h'])),
            'duplicate keys': tool_response('{"source_sha256":"a","hypothesis":"h","edits":[],"edits":[]}'),
            'echoes secret': tool_response(dict(ok, hypothesis='key ' + FAKE_KEY)),
            'no tool_calls': {'choices': [{'finish_reason': 'stop', 'message': {'content': 'patch: ...', 'tool_calls': None}}],
                              'usage': {'prompt_tokens': 50, 'completion_tokens': 5}},
        }
        variants['non-string arguments']['choices'][0]['message']['tool_calls'][0]['function']['arguments'] = ok
        for name, body in variants.items():
            with self.subTest(variant=name):
                self.tearDown(); self.setUp()
                p = self.planner(transport=mock.Mock(return_value=body))
                self.assertIsNone(p.propose({'source_sha256': 'a' * 64}))
                status, committed, _, prompt, completion, decision, _ = self.ledger_rows(p)[0]
                usage = body['usage']
                self.assertEqual((status, prompt, completion, decision),
                                 ('response_rejected', usage['prompt_tokens'], usage['completion_tokens'], None))
                self.assertEqual(D(committed), estimated_cost(usage['prompt_tokens'], usage['completion_tokens']))
                self.assertEqual(self.budget_rows()[0][3], 'response_rejected')
                self.assertEqual(list(self.run_dir.glob('candidate-*')), [])
                self.assertNotIn(FAKE_KEY.encode(), (self.run_dir / 'run.sqlite3').read_bytes())

    def test_nonfinite_tool_arguments_are_metered_as_rejected(self):
        # Open finding: NaN parses, then ledger.finish(allow_nan=False) raises outside
        # the rejection handler; both ledgers stay "reserved" with no token counts.
        raw = '{"source_sha256":"a","hypothesis":"h","edits":[{"old":NaN,"new":"y"}]}'
        p = self.planner(transport=mock.Mock(return_value=tool_response(raw)))
        try:
            result = p.propose({'source_sha256': 'a' * 64})
        except Exception as exc:
            self.fail('propose raised %s instead of recording response_rejected' % type(exc).__name__)
        self.assertIsNone(result)
        self.assertEqual(self.ledger_rows(p)[0][0], 'response_rejected')

    def test_invalid_key_shape_never_dispatches(self):
        for key in ('', '   ', 'a\nb', 'a\rb', None, 123):
            with self.subTest(key=key):
                self.tearDown(); self.setUp()
                p = self.planner(key_reader=mock.Mock(return_value=key))
                with self.assertRaises(RuntimeError):
                    p.propose({'source_sha256': 'a' * 64})
                self.transport.assert_not_called()
                # Conservative: a reservation made before the key check is retained.
                self.assertEqual(self.budget_rows()[0][3], 'unknown')

    def test_blocked_budget_reads_no_key_and_leaves_no_ledger_row(self):
        b = self.budget()
        b.reserve('earlier', D('0.08'), 'other-run')
        b.finish('earlier', D('0.08'), 'unknown')
        p = self.planner(budget=b)
        with self.assertRaises(ModelBudgetExceeded):
            p.propose({'source_sha256': 'a' * 64})
        self.key_reader.assert_not_called()
        self.transport.assert_not_called()
        self.assertEqual(self.ledger_rows(p), [])

    def test_oversized_prompt_refused_before_reservation(self):
        p = self.planner()
        with self.assertRaises(ModelBudgetExceeded):
            p.propose({'window': 'x' * 48000})
        self.key_reader.assert_not_called()
        self.assertEqual((self.ledger_rows(p), self.budget_rows()), ([], []))

    def test_budget_settlement_crash_leaves_spending_blocked(self):
        b = self.budget()
        p = self.planner(budget=b)
        with mock.patch.object(b, 'finish', side_effect=sqlite3.OperationalError('disk I/O error')):
            with self.assertRaises(sqlite3.OperationalError):
                p.propose({'source_sha256': 'a' * 64})
        self.assertEqual(self.budget_rows()[0][3], 'reserved')
        self.transport.reset_mock()
        with self.assertRaises(ModelBudgetExceeded):
            self.planner(budget=self.budget()).propose({'source_sha256': 'a' * 64})
        self.transport.assert_not_called()

    def test_run_request_limit_and_run_cap_apply_per_run(self):
        p = self.planner()
        for _ in range(12):
            self.assertIsNotNone(p.propose({'source_sha256': 'a' * 64}))
        with self.assertRaises(ModelBudgetExceeded):
            p.propose({'source_sha256': 'a' * 64})
        self.assertEqual(self.transport.call_count, 12)


# ------------------------------------------------------------------ apply_proposal

@unittest.skipUnless(BASELINE_PARSER.is_file(), 'public dateutil 2.9.0.post0 not present in .local/repair-tools')
class ApplyProposalTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.source = BASELINE_PARSER.read_text()
        cls.sha = cr.digest(cls.source)
        cls.anchor = '                    # TODO: check that l[i + 1] is integer?\n'
        assert cls.source.count(cls.anchor) == 1

    def proposal(self, *edits, sha=None):
        return cr.PatchProposal(sha or self.sha, list(edits), 'h')

    def insert(self, code):
        """Insert lines after the TODO comment inside the numeric-timezone branch."""
        body = ''.join('                    ' + line + '\n' for line in code.splitlines())
        return self.proposal({'old': self.anchor, 'new': self.anchor + body})

    def assertRejected(self, proposal):
        with self.assertRaises((ValueError, SyntaxError)):
            cr.apply_proposal(self.source, proposal)

    def test_minimal_in_branch_edit_is_applied_only_inside_window(self):
        new = self.anchor.replace('integer?', 'an integer?')
        result = cr.apply_proposal(self.source, self.proposal({'old': self.anchor, 'new': new}))
        self.assertEqual(len(result), len(self.source) + 3)
        start = self.source.index(cr.START)
        self.assertEqual(result[:start], self.source[:start])
        self.assertTrue(result.endswith(self.source[self.source.index(cr.END):]))

    def test_stale_hash_and_edit_count(self):
        edit = {'old': self.anchor, 'new': self.anchor + '\n'}
        self.assertRejected(self.proposal(edit, sha='0' * 64))
        self.assertRejected(self.proposal())
        self.assertRejected(self.proposal(edit, edit, edit, edit))

    def test_ambiguous_missing_or_outside_window_text(self):
        self.assertRejected(self.proposal({'old': 'int(', 'new': 'int ('}))          # repeats in branch
        self.assertRejected(self.proposal({'old': '', 'new': 'x'}))
        self.assertRejected(self.proposal({'old': 'def _parse(self', 'new': 'def _parse(self'}))  # outside branch
        self.assertRejected(self.proposal({'old': 'not present anywhere', 'new': 'x'}))

    def test_edit_shape(self):
        for edit in ({'old': self.anchor}, {'old': self.anchor, 'new': 'x', 'extra': 'y'},
                     {'old': self.anchor, 'new': 5}, {'old': self.anchor, 'new': 'x' * 4001}, 'old', None):
            with self.subTest(edit=repr(edit)[:40]):
                with self.assertRaises((ValueError, TypeError)):
                    cr.apply_proposal(self.source, self.proposal(edit))

    def test_no_op_and_marker_removal(self):
        self.assertRejected(self.proposal({'old': self.anchor, 'new': self.anchor}))
        self.assertRejected(self.proposal({'old': cr.START, 'new': ''}))

    def test_syntax_error_rejected(self):
        self.assertRejected(self.insert('if ('))

    def test_io_imports_and_new_names_rejected(self):
        for code in ('import os', 'from os import system', "open('/tmp/x', 'w')", "__import__('os')",
                     "eval('1')", 'new_name = 1', 'res(hour_offset)', 'print(timestr)'):
            with self.subTest(code=code):
                self.assertRejected(self.insert(code))

    def test_new_functions_classes_and_loops_rejected(self):
        for code in ('def helper(): pass', 'class C: pass', 'while len_li: break', 'for i in l: pass',
                     'hour_offset = (lambda: 0)()'):
            with self.subTest(code=code):
                self.assertRejected(self.insert(code))

    # Open findings: the module comment promises "no new functions, introspection or
    # new loops", but these in-branch edits use only existing names and callables.
    def test_rejects_comprehension_loop(self):
        self.assertRejected(self.insert('hour_offset = len([i for i in l])'))

    def test_rejects_async_function_definition(self):
        self.assertRejected(self.insert('async def l(): pass'))

    def test_rejects_rebinding_existing_callable_to_arbitrary_object(self):
        # getattr and tzinfos(...) both exist in the original file, so any reachable
        # attribute can be fetched and called; the AST check is not a sandbox.
        self.assertRejected(self.insert("tzinfos = getattr(getattr((), '__class__'), '__subclasses__')\n"
                                        'hour_offset = len(tzinfos())'))

    def test_rejects_global_rebinding_of_module_state(self):
        self.assertRejected(self.insert('global DEFAULTPARSER\nDEFAULTPARSER = None'))


# ------------------------------------------------------------------ CodeRepairBenchmark (real sandbox)

def _sandbox_usable():
    try:
        import subprocess
        return subprocess.run(['/usr/bin/sandbox-exec', '-p', '(version 1)(allow default)', '/usr/bin/true'],
                              capture_output=True, timeout=10).returncode == 0
    except (OSError, Exception):
        return False


PROBE_INIT = '''\
import json, os, socket
_r = {}
def _try(name, fn):
    try:
        fn(); _r[name] = 'allowed'
    except Exception as e:
        _r[name] = 'denied:' + type(e).__name__
_try('read_outside', lambda: open(%(secret)r).read())
_try('write_outside', lambda: open(%(write)r, 'w').write('x'))
_try('write_vendor', lambda: open(os.path.join(os.path.dirname(__file__), 'w.txt'), 'w').write('x'))
_try('network_loopback', lambda: socket.create_connection(('127.0.0.1', %(port)d), timeout=2).close())
_r['key_env'] = sorted(k for k in os.environ if 'KEY' in k or 'TOKEN' in k)
_r['home'] = os.environ.get('HOME')
__version__ = json.dumps(_r, sort_keys=True)
'''
FAKE_PARSER = 'class ParserError(ValueError):\n    pass\n\ndef parse(text, **kw):\n    raise ParserError(text)\n'


@unittest.skipUnless(_sandbox_usable(), 'macOS sandbox-exec not usable here')
class BenchmarkSandboxTests(Workspace):
    def make(self):
        secret_dir = self.root / 'outside'
        secret_dir.mkdir(exist_ok=True)
        (secret_dir / 'canary.txt').write_text('canary')
        listener = socket.socket()
        listener.bind(('127.0.0.1', 0))
        listener.listen(1)
        self.addCleanup(listener.close)
        template = self.root / 'template'
        (template / 'dateutil/parser').mkdir(parents=True, exist_ok=True)
        (template / 'dateutil/__init__.py').write_text(PROBE_INIT % {
            'secret': str(secret_dir / 'canary.txt'), 'write': str(secret_dir / 'written.txt'),
            'port': listener.getsockname()[1]})
        (template / 'dateutil/parser/__init__.py').write_text('from ._parser import parse, ParserError\n')
        (template / cr.TARGET).write_text(FAKE_PARSER)
        work = self.root / 'bench'
        work.mkdir(exist_ok=True)
        return cr.CodeRepairBenchmark(work, template), secret_dir

    def test_sandbox_denies_reads_writes_network_and_credentials(self):
        bench, outside = self.make()
        with mock.patch.dict(os.environ, {'MODEL_API_KEY': 'fake-canary', 'FIREWORKS_API_KEY': 'fake-canary'}):
            result = bench.measure({'source': FAKE_PARSER, 'phase': 'search'}, 1)
        self.assertEqual(result.get('kind'), 'independent_software_tests', result)
        probes = json.loads(result['version'])
        for name in ('read_outside', 'write_outside', 'write_vendor', 'network_loopback'):
            self.assertTrue(probes[name].startswith('denied'), (name, probes))
        self.assertEqual((probes['key_env'], probes['home']), ([], None))
        self.assertFalse((outside / 'written.txt').exists())
        # The fake library rejects everything: invalid cases pass, valid cases fail.
        self.assertEqual((result['checks'], result['failed']), (14, 9))

    def test_sandboxed_evaluator_runs_at_all(self):
        # Open finding (blocker): the generated profile denies reading "/", so dyld
        # aborts every process (SIGABRT, returncode -6) before the evaluator starts.
        bench, _ = self.make()
        result = bench.measure({'source': FAKE_PARSER, 'phase': 'search'}, 1)
        self.assertNotEqual(result.get('returncode'), -signal.SIGABRT, result)
        self.assertEqual(result.get('kind'), 'independent_software_tests', result)

    def test_runaway_candidate_is_stopped_by_cpu_limit(self):
        bench, _ = self.make()
        result = bench.measure({'source': 'while True:\n    pass\n', 'phase': 'search'}, 1)
        self.assertEqual((result['kind'], result['failed']), ('evaluator_error', None))
        self.assertIn(result['returncode'], (-signal.SIGXCPU, -signal.SIGKILL), result)

    def test_non_json_output_is_an_evaluator_error(self):
        # Open finding: json.loads(stdout) is unguarded, so stray candidate output
        # raises JSONDecodeError in the driver instead of a recorded evaluator_error.
        bench, _ = self.make()
        clean = bench.measure({'source': FAKE_PARSER, 'phase': 'search'}, 1)
        self.assertEqual(clean.get('kind'), 'independent_software_tests', 'sandbox not running: %s' % clean)
        try:
            result = bench.measure({'source': FAKE_PARSER + "print('not json')\n", 'phase': 'search'}, 2)
        except ValueError as exc:
            self.fail('measure raised %s' % type(exc).__name__)
        self.assertEqual(result['kind'], 'evaluator_error')

    def test_attempt_directory_is_never_reused(self):
        bench, _ = self.make()
        bench.measure({'source': FAKE_PARSER, 'phase': 'search'}, 1)
        with self.assertRaises(FileExistsError):
            bench.measure({'source': FAKE_PARSER, 'phase': 'search'}, 1)


if __name__ == '__main__':
    unittest.main()
