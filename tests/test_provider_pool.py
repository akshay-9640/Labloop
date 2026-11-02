"""Routing/accounting tests use isolated fake keys and transports; no paid calls."""
import copy
import io
import json
import os
import sqlite3
import tempfile
import unittest
import zipfile
from contextlib import redirect_stderr, redirect_stdout
from decimal import Decimal
from pathlib import Path
from unittest.mock import Mock, patch
from urllib.error import HTTPError

from labloop.cli import main
from labloop.dashboard import build_dashboard
from labloop.engine import RunConfig, advance, new_state
from labloop.handoff import create_bundle
from labloop.storage import RunStore
from labloop.providers.baseten import BasetenPlanner, build_request
from labloop.providers.budget import UsageLedger, usage_summary, estimated_cost
from labloop.providers.fireworks import FireworksPlanner
from labloop.providers.meta import MetaPlanner, MODEL as META_MODEL, ENDPOINT as META_ENDPOINT
from labloop.providers.pool import AutoPlanner, ProviderPool, provider_metadata
from labloop.providers.settings import DEFAULTS, has_key, key_path, load_settings, private_write, read_key, save_settings, setup
from labloop.providers.errors import ModelBudgetExceeded


def response():
    arguments = {'point': {'tau': 0.5, 'equiv_pldn': 2.0, 'conc_dfnb': 0.5, 'temperature': 120.0},
                 'hypothesis': 'Measure this candidate.', 'rationale': 'Use external measurements.', 'evidence_attempts': []}
    return {'choices': [{'finish_reason': 'tool_calls', 'message': {'reasoning_content': 'never save this reasoning',
            'tool_calls': [{'type': 'function', 'function': {'name': 'propose_experiment', 'arguments': json.dumps(arguments)}}]}}],
            'usage': {'prompt_tokens': 200, 'completion_tokens': 100}}


class ProviderPoolTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.project = Path(self.temp.name)
        self.private = self.project / '.local'
        self.history = self.project / 'runs'
        self.config = copy.deepcopy(DEFAULTS)
        self.env = patch.dict(os.environ, {}, clear=True)
        self.env.start()
        self.addCleanup(self.env.stop)

    def configure(self, names=('fireworks', 'meta')):
        save_settings(self.config, self.private)
        for name in names:
            private_write(key_path(name, self.private), 'fake-' + name + '-key')

    def mark_verified(self, names=('fireworks', 'meta')):
        # Isolated fake provider receipts, never real account access.
        wallet = self.pool()
        for name in names:
            wallet.reserve(name, 'verified-' + name, Decimal(0), self.history / ('verified-' + name))
            wallet.settle('verified-' + name, 'succeeded', Decimal(0))

    def pool(self, read_only=False):
        value = ProviderPool(self.private, self.history, read_only)
        self.addCleanup(value.close)
        return value

    def campaign(self, name='campaign', planner='auto', **changes):
        values = dict(benchmark='snar', planner=planner, model_budget_usd=1, max_model_calls=5,
                      experiment_budget=5, scenario='clean', target=13000, stop_on_target=False)
        values.update(changes)
        store = RunStore(self.history / name)
        self.addCleanup(store.close)
        store.initialize(new_state(RunConfig(**values)))
        return store

    def router(self, store, transports=None, allow_paid=True):
        transports = transports or {name: Mock(return_value=response()) for name in ('fireworks', 'meta', 'baseten')}
        planners = {'fireworks': FireworksPlanner(store, True, transports['fireworks']),
                    'meta': MetaPlanner(store, True, transports['meta']),
                    'baseten': BasetenPlanner(store, True, transports['baseten'])}
        return AutoPlanner(store, allow_paid, self.private, self.history, planners), transports

    def test_private_setup_saves_once_with_owner_only_permissions_and_no_network(self):
        output = io.StringIO()
        with patch('labloop.providers.settings.getpass.getpass', side_effect=['fake-fireworks-key', 'fake-meta-key', '']), \
                patch('socket.socket', side_effect=AssertionError('No network')), redirect_stdout(output):
            setup(root=self.private)
        self.assertEqual(read_key('meta', self.private), 'fake-meta-key')
        self.assertEqual(key_path('meta', self.private).stat().st_mode & 0o777, 0o600)
        self.assertEqual(self.private.stat().st_mode & 0o777, 0o700)
        self.assertNotIn('fake-meta-key', output.getvalue())
        with patch('labloop.providers.settings.getpass.getpass', side_effect=AssertionError('Prompted again')), redirect_stdout(output):
            setup(names=('meta', 'fireworks'), root=self.private)
        self.assertFalse(load_settings(self.private)['providers']['baseten']['enabled'])

    def test_key_permissions_and_symlinks_are_rejected(self):
        self.configure()
        path = key_path('meta', self.private)
        path.chmod(0o644)
        with self.assertRaisesRegex(ValueError, 'permissions'):
            read_key('meta', self.private)
        path.unlink()
        path.symlink_to(key_path('fireworks', self.private))
        with self.assertRaisesRegex(ValueError, 'symlink'):
            read_key('meta', self.private)

    def test_setup_persists_existing_environment_key_for_future_terminals(self):
        with patch.dict(os.environ, {'MODEL_API_KEY': 'fake-existing-env-key'}), \
                patch('labloop.providers.settings.getpass.getpass', side_effect=AssertionError('Unnecessary prompt')), \
                redirect_stdout(io.StringIO()):
            setup(names=('meta',), root=self.private)
        self.assertEqual(read_key('meta', self.private), 'fake-existing-env-key')
        self.assertEqual(key_path('meta', self.private).stat().st_mode & 0o777, 0o600)

    def test_status_reads_no_key_values_and_creates_no_private_directory(self):
        self.assertFalse(self.private.exists())
        wallet = self.pool(read_only=True)
        wallet.sync_history()
        with patch('labloop.providers.settings.read_key', side_effect=AssertionError('Key read')):
            overview = wallet.overview()
        self.assertEqual(len(overview['providers']), 3)
        self.assertEqual(overview['modal']['kind'], 'compute')
        self.assertFalse(overview['modal']['execution_connected'])
        self.assertFalse(self.private.exists())

    def test_least_used_fraction_routes_across_balances_with_separate_keys(self):
        self.configure()
        self.mark_verified()
        store = self.campaign()
        router, transports = self.router(store)
        with patch('socket.socket', side_effect=AssertionError('No real network')):
            state = advance(store, 3, planner=router)
        providers = [e['model_provider']['name'] for e in store.events() if e['type'] == 'decision']
        self.assertEqual(providers, ['fireworks', 'meta', 'meta'])
        self.assertEqual(transports['fireworks'].call_args.args[1], 'fake-fireworks-key')
        self.assertEqual(transports['meta'].call_args.args[1], 'fake-meta-key')
        transports['baseten'].assert_not_called()
        self.assertEqual(state['model_calls'], 3)
        usage = usage_summary(store.connection)
        self.assertEqual(usage['by_provider']['fireworks']['request_attempts'], 1)
        self.assertEqual(usage['by_provider']['meta']['request_attempts'], 2)
        self.assertEqual(build_dashboard(store.run_dir)['campaign']['planner'], 'auto')
        self.assertEqual(store.load()['config']['planner'], 'auto')
        dump = '\n'.join(store.connection.iterdump())
        self.assertNotIn('fake-meta-key', dump)
        self.assertNotIn('never save this reasoning', dump)

    def test_disabled_mode_never_reads_keys_or_creates_wallet(self):
        store = self.campaign()
        router, transports = self.router(store, allow_paid=False)
        with patch('labloop.providers.settings.read_key', side_effect=AssertionError('Key read')):
            with self.assertRaises(ValueError):
                advance(store, 1, planner=router)
        self.assertFalse(self.private.exists())
        self.assertTrue(all(t.call_count == 0 for t in transports.values()))

    def test_prior_unknown_provider_is_skipped_without_double_sending_current_attempt(self):
        self.configure()
        store = self.campaign('failed')
        failure = {name: Mock(return_value=response()) for name in ('fireworks', 'meta', 'baseten')}
        failure['fireworks'].side_effect = TimeoutError('unknown')
        router, transports = self.router(store, failure)
        state = advance(store, 1, planner=router)
        self.assertEqual(state['status'], 'provider_error')
        self.assertEqual(state['attempts'], 0)
        self.assertEqual(transports['fireworks'].call_count, 1)
        transports['meta'].assert_not_called()
        # A separately authorized campaign can use another provider; the first is intact.
        other = self.campaign('next-campaign')
        next_router, next_transports = self.router(other)
        advance(other, 1, planner=next_router)
        next_transports['fireworks'].assert_not_called()
        self.assertEqual(next_transports['meta'].call_count, 1)
        self.assertEqual(store.load()['model_calls'], 1)

    def test_call_limit_is_shared_across_providers_and_survives_resume(self):
        self.configure()
        store = self.campaign(max_model_calls=1)
        router, transports = self.router(store)
        state = advance(store, 5, planner=router)
        self.assertEqual(state['status'], 'model_budget_exhausted')
        self.assertEqual(state['model_calls'], 1)
        self.assertEqual(sum(t.call_count for t in transports.values()), 1)

    def test_cached_provider_is_pinned_after_crash_even_if_policy_prefers_another(self):
        self.configure()
        store = self.campaign()
        router, transports = self.router(store)
        router.propose(store.load())
        self.assertEqual(store.load()['attempts'], 0)
        self.config['routing_order'] = ['meta', 'fireworks', 'baseten']
        save_settings(self.config, self.private)
        # Credentials can be absent when replaying a successful decision.
        for name in ('meta', 'fireworks'):
            key_path(name, self.private).unlink()
        second, calls = self.router(store)
        with patch('labloop.providers.settings.read_key', side_effect=AssertionError('Key read during cached replay')):
            state = advance(store, 1, planner=second)
        self.assertEqual(state['attempts'], 1)
        self.assertEqual(state['model_calls'], 1)
        self.assertEqual(second.last_provider['name'], 'fireworks')
        self.assertTrue(all(call.call_count == 0 for call in calls.values()))

    def test_project_reservation_blocks_another_campaign_and_rolls_back_local_count(self):
        self.configure()
        self.config['providers']['fireworks']['allowance_usd'] = '0.03'
        self.config['providers']['meta']['enabled'] = False
        save_settings(self.config, self.private)
        first = self.pool()
        second = self.pool()
        first.reserve('fireworks', 'first', Decimal('0.02'), self.history / 'first')
        first.settle('first', 'succeeded', Decimal('0.02'))
        store = self.campaign()
        planner = FireworksPlanner(store, True, Mock(return_value=response()))
        planner.account_budget = second
        with self.assertRaises(ModelBudgetExceeded):
            planner.propose({**store.load(), 'config': {**store.load()['config'], 'planner': 'fireworks'},
                             'model_provider': provider_metadata(planner)})
        planner.transport.assert_not_called()
        self.assertEqual(store.load()['model_calls'], 0)
        self.assertEqual(second.totals()['fireworks']['committed'], Decimal('0.02'))

    def test_legacy_request_usage_is_imported_once_and_never_rewrites_run(self):
        store = self.campaign(planner='baseten')
        connection = store.connection
        # Simulate the old journal schema, without provider columns.
        connection.execute('CREATE TABLE model_requests (id TEXT PRIMARY KEY,status TEXT,committed_usd TEXT)')
        connection.execute("INSERT INTO model_requests VALUES ('legacy','unknown','0.018204')")
        connection.commit()
        database = store.run_dir / 'memory.sqlite3'
        original = database.read_bytes()
        wallet = self.pool(read_only=True)
        wallet.sync_history()
        wallet.sync_history()
        self.assertEqual(wallet.totals()['baseten']['requests'], 1)
        self.assertEqual(wallet.totals()['baseten']['committed'], Decimal('0.018204'))
        self.assertEqual(database.read_bytes(), original)

    def test_reconciliation_preserves_original_journal_and_can_restore_provider_eligibility(self):
        self.configure()
        wallet = self.pool()
        wallet.reserve('fireworks', 'uncertain', Decimal('0.02'), self.history / 'old')
        wallet.settle('uncertain', 'unknown', Decimal('0.02'))
        self.assertEqual(wallet.totals()['fireworks']['uncertain'], 1)
        wallet.reconcile('uncertain', '0')
        self.assertEqual(wallet.totals()['fireworks']['committed'], 0)
        self.assertEqual(wallet.totals()['fireworks']['uncertain'], 0)
        self.assertEqual(wallet.connection.execute("SELECT status FROM usage WHERE id='uncertain'").fetchone()[0], 'unknown')

    def test_missing_keys_does_not_dispatch_or_leave_a_charged_reservation(self):
        store = self.campaign()
        router, transports = self.router(store)
        with self.assertRaisesRegex(ValueError, 'providers setup'):
            advance(store, 1, planner=router)
        self.assertEqual(store.load()['model_calls'], 0)
        self.assertEqual(store.load()['status'], 'ready')
        self.assertTrue(all(t.call_count == 0 for t in transports.values()))

    def test_explicit_uncertainty_acceptance_keeps_cost_and_unknown_status(self):
        self.configure(names=('fireworks',))
        wallet = self.pool()
        wallet.reserve('fireworks', 'uncertain', Decimal('0.02'), self.history / 'old')
        wallet.settle('uncertain', 'unknown', Decimal('0.02'))
        with self.assertRaises(ModelBudgetExceeded):
            wallet.choose({'fireworks': Decimal('0.01')})
        with self.assertRaises(ValueError):
            wallet.accept_uncertainty('uncertain')
        wallet.accept_uncertainty('uncertain', True)
        wallet.accept_uncertainty('uncertain', True)
        self.assertEqual(wallet.choose({'fireworks': Decimal('0.01')}), 'fireworks')
        self.assertEqual(wallet.totals()['fireworks']['committed'], Decimal('0.02'))
        self.assertEqual(wallet.totals()['fireworks']['uncertain'], 1)
        self.assertEqual(wallet.totals()['fireworks']['blocking_uncertain'], 0)
        self.assertEqual(wallet.connection.execute('SELECT amount_usd,status FROM usage WHERE id=?', ('uncertain',)).fetchone(), ('0.02', 'unknown'))
        self.assertEqual(wallet.connection.execute('SELECT COUNT(*) FROM reconciliation').fetchone()[0], 0)
        self.assertEqual(wallet.connection.execute('SELECT COUNT(*) FROM uncertainty_acceptance').fetchone()[0], 1)
        with self.assertRaises(ModelBudgetExceeded):
            wallet.reserve('fireworks', 'too-expensive', Decimal('99.99'), self.history / 'new')
        wallet.reserve('fireworks', 'new', Decimal('0.01'), self.history / 'new')
        self.assertEqual(wallet.totals()['fireworks']['blocking_uncertain'], 1)
        with self.assertRaises(ValueError):
            wallet.accept_uncertainty('new', True)

    def test_acceptance_cannot_bypass_access_rejection_or_overrun(self):
        self.configure(names=('fireworks',))
        wallet = self.pool()
        for status in ('access_denied', 'overrun'):
            wallet.connection.execute('INSERT INTO usage VALUES (?,?,?,?,?)', (status, 'fireworks', '0.02', status, str(self.history)))
            wallet.connection.commit()
            with self.assertRaises(ValueError):
                wallet.accept_uncertainty(status, True)
        with self.assertRaises(ModelBudgetExceeded):
            wallet.choose({'fireworks': Decimal('0.01')})

    def test_opted_in_transient_retries_keep_full_cost_and_execute_measurement_once(self):
        self.configure(names=('fireworks',))
        store = self.campaign(transient_retry_limit=2, max_model_calls=10)
        failures = [HTTPError('https://private.invalid', code, 'private fake-fireworks-key', {}, None) for code in (503, 429)]
        router, transports = self.router(store)
        transports['fireworks'].side_effect = failures + [response()]
        with patch('labloop.providers.pool.time.sleep') as delay:
            state = advance(store, 1, planner=router)
        self.assertEqual((state['attempts'], state['model_calls'], len(state['observations'])), (1, 3, 1))
        self.assertEqual(transports['fireworks'].call_count, 3)
        self.assertEqual(delay.call_count, 2)
        rows = store.connection.execute('SELECT status,reserved_usd,committed_usd FROM model_requests ORDER BY attempt').fetchall()
        self.assertEqual([r[0] for r in rows], ['unknown', 'unknown', 'succeeded'])
        self.assertTrue(all(r[1] == r[2] for r in rows[:2]))
        self.assertEqual(usage_summary(store.connection)['uncertain_requests'], 2)
        self.assertEqual(sum(e['type'] == 'provider_recovery' for e in store.events()), 2)
        self.assertNotIn('fake-fireworks-key', '\n'.join(store.connection.iterdump()))

    def test_transient_retry_limit_persists_and_never_loops_indefinitely(self):
        self.configure(names=('fireworks',))
        store = self.campaign(transient_retry_limit=2, max_model_calls=10)
        router, transports = self.router(store)
        transports['fireworks'].side_effect = HTTPError('https://private.invalid', 503, 'busy', {}, None)
        with patch('labloop.providers.pool.time.sleep'):
            state = advance(store, 1, planner=router)
            self.assertEqual(state['status'], 'provider_error')
            self.assertEqual(state['model_calls'], 3)
            self.assertEqual(state['attempts'], 0)
            self.assertEqual(advance(store, 1, planner=router), state)
        self.assertEqual(transports['fireworks'].call_count, 3)

    def test_timeout_is_not_retried_even_with_transient_authorization(self):
        self.configure(names=('fireworks',))
        store = self.campaign(transient_retry_limit=2, max_model_calls=10)
        router, transports = self.router(store)
        transports['fireworks'].side_effect = TimeoutError('private details')
        with patch('labloop.providers.pool.time.sleep') as delay:
            state = advance(store, 1, planner=router)
        self.assertEqual(state['model_calls'], 1)
        self.assertEqual(state['status'], 'provider_error')
        self.assertEqual(transports['fireworks'].call_count, 1)
        delay.assert_not_called()

    def test_transient_recovery_cannot_exceed_request_or_dollar_cap(self):
        self.configure(names=('fireworks',))
        for name, changes in [('calls', {'max_model_calls': 1}),
                              ('dollars', {'max_model_calls': 10, 'model_budget_usd': 0.02})]:
            with self.subTest(name=name):
                store = self.campaign(name=name, transient_retry_limit=2, **changes)
                router, transports = self.router(store)
                transports['fireworks'].side_effect = HTTPError('https://private.invalid', 503, 'busy', {}, None)
                with patch('labloop.providers.pool.time.sleep'):
                    state = advance(store, 1, planner=router)
                self.assertEqual(state['status'], 'model_budget_exhausted')
                self.assertEqual(state['model_calls'], 1)
                self.assertEqual(len(state['observations']), 0)
                self.assertEqual(transports['fireworks'].call_count, 1)
                self.assertLessEqual(Decimal(state['model_accounting']['estimated_committed_usd']),
                                     Decimal(str(state['config']['model_budget_usd'])))

    def test_unreadable_paid_history_blocks_routing(self):
        self.configure()
        bad = self.history / 'broken'
        bad.mkdir(parents=True)
        (bad / 'memory.sqlite3').write_bytes(b'not sqlite')
        store = self.campaign()
        router, transports = self.router(store)
        state = advance(store, 1, planner=router)
        self.assertEqual(state['status'], 'model_budget_exhausted')
        self.assertTrue(all(t.call_count == 0 for t in transports.values()))

    def test_meta_direct_adapter_uses_standard_model_and_documented_auto_tool_choice(self):
        store = self.campaign(planner='meta')
        transport = Mock(return_value=response())
        state = advance(store, 1, planner=MetaPlanner(store, True, transport, 'fake-meta-key'))
        payload = transport.call_args.args[0]
        self.assertEqual(payload['model'], 'muse-spark-1.3')
        self.assertEqual(payload['tool_choice'], 'auto')
        self.assertEqual(state['model_provider']['endpoint'], META_ENDPOINT)
        self.assertIn('meta.ai', usage_summary(store.connection)['pricing_source'])

    def test_auto_cli_requires_explicit_paid_opt_in_before_creating_campaign(self):
        target = self.history / 'cli'
        with redirect_stderr(io.StringIO()):
            code = main(['run', '--benchmark', 'snar', '--planner', 'auto', '--run-dir', str(target), '--model-budget-usd', '1'])
        self.assertEqual(code, 2)
        self.assertFalse(target.exists())

    def test_modal_never_enters_inference_candidates(self):
        self.configure(names=())
        wallet = self.pool(read_only=True)
        self.assertEqual(wallet.overview()['modal']['allowance_usd'], '30')
        with self.assertRaises(ValueError):
            key_path('modal', self.private)

    def test_cli_status_is_read_only_and_exposes_no_credentials(self):
        wallet = self.pool(read_only=True)
        output = io.StringIO()
        with patch('labloop.providers.pool.ProviderPool', return_value=wallet), redirect_stdout(output):
            self.assertEqual(main(['providers', 'status', '--json']), 0)
        result = json.loads(output.getvalue())
        self.assertEqual({r['provider'] for r in result['providers']}, {'meta', 'fireworks', 'baseten'})
        self.assertFalse(self.private.exists())

    def test_invalid_or_unknown_settings_fail_before_routing(self):
        self.configure()
        for value in ([], {'schema': 'unknown'}, {**self.config, 'modal': {'kind': 'inference'}}):
            private_write(self.private / 'providers.json', json.dumps(value))
            with self.assertRaises(ValueError):
                load_settings(self.private)

    def test_real_cli_auto_flow_uses_saved_keys_and_records_routes(self):
        self.configure()
        self.mark_verified()
        target = self.history / 'cli-auto'
        output = io.StringIO()
        with patch('labloop.providers.settings.PROJECT_ROOT', self.project), \
                patch('labloop.providers.pool.PROJECT_ROOT', self.project), \
                patch('labloop.providers.fireworks.http_transport', return_value=response()) as fw, \
                patch('labloop.providers.meta.http_transport', return_value=response()) as meta, \
                patch('labloop.providers.baseten.http_transport', side_effect=AssertionError('Disabled provider')), \
                redirect_stdout(output):
            self.assertEqual(main(['run', '--benchmark', 'snar', '--planner', 'auto', '--run-dir', str(target),
                                   '--steps', '2', '--budget', '3', '--fixed-budget', '--allow-paid', '--model-budget-usd', '1']), 0)
        self.assertEqual(fw.call_count, 1)
        self.assertEqual(meta.call_count, 1)
        with RunStore(target, read_only=True) as store:
            self.assertEqual(store.load()['model_calls'], 2)
            self.assertEqual([e['model_provider']['name'] for e in store.events() if e['type'] == 'decision'], ['fireworks', 'meta'])
        self.assertNotIn('fake-fireworks-key', output.getvalue())

    def test_private_keys_settings_and_usage_are_excluded_from_handoffs(self):
        self.configure()
        wallet = self.pool()
        wallet.reserve('fireworks', 'example-request', Decimal('0.02'), self.history / 'example')
        prompt = self.project / 'docs/prompts/CLAUDE_TASK.md'
        prompt.parent.mkdir(parents=True)
        prompt.write_text('Public review instructions')
        destination = self.project / 'review.zip'
        with patch('labloop.handoff.PROJECT_ROOT', self.project), patch('labloop.handoff.build_packet', return_value='Public context'):
            create_bundle('claude', destination)
        with zipfile.ZipFile(destination) as archive:
            self.assertFalse(any('/.local/' in n or n.endswith('.key') for n in archive.namelist()))
            self.assertNotIn(b'fake-meta-key', b''.join(archive.read(n) for n in archive.namelist()))

    def test_recorded_success_is_preferred_over_an_unused_unverified_provider(self):
        self.configure()
        store = self.campaign()
        router, calls = self.router(store)
        advance(store, 3, planner=router)
        self.assertEqual(calls['fireworks'].call_count, 3)
        calls['meta'].assert_not_called()
        wallet = self.pool(read_only=True)
        wallet.sync_history()
        rows = {r['provider']: r for r in wallet.overview()['providers']}
        self.assertEqual(rows['fireworks']['routing_status'], 'eligible')
        self.assertEqual(rows['meta']['routing_status'], 'eligible_unverified')

    def test_explicit_401_falls_back_without_resetting_request_count_or_cost(self):
        self.configure()
        self.config['routing_order'] = ['meta', 'fireworks', 'baseten']
        save_settings(self.config, self.private)
        store = self.campaign()
        calls = {name: Mock(return_value=response()) for name in ('meta', 'fireworks', 'baseten')}
        calls['meta'].side_effect = HTTPError(META_ENDPOINT, 401, 'do not expose key', {}, None)
        router, calls = self.router(store, calls)
        state = advance(store, 1, planner=router)
        self.assertEqual(state['attempts'], 1)
        self.assertEqual(state['model_calls'], 2)
        self.assertEqual(state['status'], 'paused')
        self.assertEqual(calls['meta'].call_count, 1)
        self.assertEqual(calls['fireworks'].call_count, 1)
        rows = store.connection.execute('SELECT attempt,experiment_attempt,provider,status,committed_usd FROM model_requests ORDER BY attempt').fetchall()
        self.assertEqual([(r[0], r[1], r[2]) for r in rows], [(1, 1, 'meta'), (2, 1, 'fireworks')])
        self.assertEqual(rows[0][3], 'unknown')
        self.assertGreater(Decimal(rows[0][4]), 0)
        self.assertTrue(any(e['type'] == 'provider_access_rejected' for e in store.events()))
        wallet = self.pool(read_only=True)
        wallet.sync_history()
        meta = next(r for r in wallet.overview()['providers'] if r['provider'] == 'meta')
        self.assertEqual(meta['routing_status'], 'access_denied')
        self.assertEqual(meta['uncertain_requests'], 1)  # Billing estimate is retained.

    def test_401_fallback_still_obeys_the_original_one_request_cap(self):
        self.configure()
        self.config['routing_order'] = ['meta', 'fireworks', 'baseten']
        save_settings(self.config, self.private)
        store = self.campaign(max_model_calls=1)
        calls = {name: Mock(return_value=response()) for name in ('meta', 'fireworks', 'baseten')}
        calls['meta'].side_effect = HTTPError(META_ENDPOINT, 401, 'denied', {}, None)
        router, calls = self.router(store, calls)
        state = advance(store, 1, planner=router)
        self.assertEqual(state['status'], 'model_budget_exhausted')
        self.assertEqual(state['model_calls'], 1)
        self.assertEqual(state['observations'], [])
        rejection = next(e for e in store.events() if e['type'] == 'provider_access_rejected')
        self.assertEqual(rejection['attempt'], 0)  # A rejected API call is not an experiment.
        self.assertEqual(rejection['planned_experiment_attempt'], 1)
        calls['fireworks'].assert_not_called()

    def legacy_401_campaign(self):
        self.configure()
        store = self.campaign(max_model_calls=3)
        first, _ = self.router(store)
        advance(store, 1, planner=first)
        meta = MetaPlanner(store, True, Mock(side_effect=HTTPError(META_ENDPOINT, 401, 'denied', {}, None)), 'fake-meta-key')

        class PreviousRouter:
            name = 'auto'
            allow_paid = True
            last_call_id = None
            last_provider = provider_metadata(meta)
            def propose(inner, state):
                routed = copy.deepcopy(state)
                routed['config']['planner'] = 'meta'
                routed['model_provider'] = provider_metadata(meta)
                try:
                    return meta.propose(routed)
                finally:
                    inner.last_call_id = meta.last_call_id

        state = advance(store, 1, planner=PreviousRouter())
        self.assertEqual(state['status'], 'provider_error')
        with store.connection:
            store.connection.execute('UPDATE model_requests SET experiment_attempt=NULL')  # Legacy metadata absence.
        return store

    def test_legacy_401_campaign_can_resume_without_erasing_rows_or_measurements(self):
        store = self.legacy_401_campaign()
        before = store.connection.execute('SELECT id,attempt,status,committed_usd,note FROM model_requests ORDER BY attempt').fetchall()
        observation = copy.deepcopy(store.load()['observations'][0])
        router, calls = self.router(store)
        state = advance(store, 1, planner=router)
        self.assertEqual(state['attempts'], 2)
        self.assertEqual(state['model_calls'], 3)
        self.assertEqual(state['observations'][0], observation)
        calls['meta'].assert_not_called()
        self.assertEqual(calls['fireworks'].call_count, 1)
        after = store.connection.execute('SELECT id,attempt,status,committed_usd,note FROM model_requests ORDER BY attempt').fetchall()
        self.assertEqual(after[:2], before)
        self.assertEqual(store.connection.execute('SELECT attempt,experiment_attempt FROM model_requests ORDER BY attempt DESC LIMIT 1').fetchone(), (3, 2))
        self.assertTrue(any(e['type'] == 'provider_recovery' for e in store.events()))

    def test_resuming_legacy_auth_failure_still_requires_explicit_opt_in(self):
        store = self.legacy_401_campaign()
        original = store.events()
        with self.assertRaisesRegex(ValueError, '--allow-paid'):
            advance(store, 1)
        self.assertEqual(store.events(), original)
        self.assertEqual(store.load()['model_calls'], 2)

    def test_ambiguous_transport_failures_never_fall_back_or_reopen_on_resume(self):
        for index, failure in enumerate((TimeoutError('unknown'), HTTPError(META_ENDPOINT, 403, 'denied', {}, None),
                                         HTTPError(META_ENDPOINT, 503, 'upstream failure', {}, None))):
            with self.subTest(error=type(failure).__name__), tempfile.TemporaryDirectory() as tmp:
                self.private = self.project / ('private-' + str(index))
                self.history = self.project / ('history-' + str(index))
                with RunStore(tmp) as store:
                    store.initialize(new_state(RunConfig(benchmark='snar', planner='auto', model_budget_usd=1)))
                    self.configure()
                    calls = {name: Mock(return_value=response()) for name in ('meta', 'fireworks', 'baseten')}
                    calls['fireworks'].side_effect = failure
                    router, calls = self.router(store, calls)
                    state = advance(store, 1, planner=router)
                    self.assertEqual(state['status'], 'provider_error')
                    self.assertEqual(advance(store, 1, planner=router), state)
                    calls['meta'].assert_not_called()
                    self.assertEqual(calls['fireworks'].call_count, 1)

    def test_cached_recovery_at_request_cap_executes_without_another_key_read_or_call(self):
        store = self.legacy_401_campaign()
        router, calls = self.router(store)
        router.propose(store.load())  # Response persisted, then crash before the measurement checkpoint.
        self.assertEqual(store.load()['model_calls'], 3)
        self.assertEqual(store.load()['attempts'], 1)
        second, next_calls = self.router(store)
        with patch('labloop.providers.settings.read_key', side_effect=AssertionError('Cached call reread a key')):
            state = advance(store, 1, planner=second)
        self.assertEqual(state['attempts'], 2)
        self.assertEqual(state['model_calls'], 3)
        self.assertTrue(all(t.call_count == 0 for t in next_calls.values()))

    def test_invalid_tool_response_gets_one_metered_correction_with_feedback(self):
        self.configure()
        store = self.campaign()
        bad = response()
        bad['choices'][0]['finish_reason'] = 'length'
        router, calls = self.router(store)
        calls['fireworks'].side_effect = [bad, response()]
        state = advance(store, 1, planner=router)
        self.assertEqual((state['attempts'], state['model_calls']), (1, 2))
        self.assertEqual(len(state['observations']), 1)
        self.assertEqual(calls['fireworks'].call_count, 2)
        payload = calls['fireworks'].call_args.args[0]
        notebook = json.loads(payload['messages'][1]['content'])
        correction = notebook['decision_correction']['rejected_requests'][0]
        self.assertEqual(correction['validation_code'], 'missing_or_truncated_completion')
        self.assertEqual(store.connection.execute('SELECT status FROM model_requests ORDER BY attempt').fetchall(),
                         [('response_rejected',), ('succeeded',)])
        self.assertTrue(any(e['type'] == 'model_response_rejected' for e in store.events()))
        self.assertEqual(state['model_accounting']['uncertain_requests'], 0)
        calls['meta'].assert_not_called()

    def test_second_invalid_response_stops_and_cannot_reset_correction_on_resume(self):
        self.configure()
        store = self.campaign()
        bad = response()
        bad['choices'][0]['message']['tool_calls'] = []
        router, calls = self.router(store)
        calls['fireworks'].return_value = bad
        state = advance(store, 5, planner=router)
        self.assertEqual((state['status'], state['model_calls'], state['attempts']), ('provider_error', 2, 0))
        fresh, fresh_calls = self.router(store)
        self.assertEqual(advance(store, 5, planner=fresh), state)
        self.assertTrue(all(t.call_count == 0 for t in fresh_calls.values()))
        with self.assertRaises(ModelBudgetExceeded):
            fresh.propose(state)  # Even bypassing engine resume cannot reset the ledger fuse.
        self.assertTrue(all(t.call_count == 0 for t in fresh_calls.values()))

    def test_format_correction_obeys_original_request_cap(self):
        self.configure()
        store = self.campaign(max_model_calls=1)
        bad = response()
        bad['choices'][0]['message']['tool_calls'] = []
        router, calls = self.router(store)
        calls['fireworks'].return_value = bad
        state = advance(store, 5, planner=router)
        self.assertEqual((state['status'], state['model_calls']), ('model_budget_exhausted', 1))
        self.assertEqual(state['observations'], [])
        self.assertEqual(calls['fireworks'].call_count, 1)

    def test_format_correction_does_not_bypass_cost_ceiling(self):
        self.configure()
        store = self.campaign()
        state = store.load()
        provider = FireworksPlanner(store, True)
        state['config']['planner'] = 'fireworks'
        state['model_provider'] = provider_metadata(provider)
        payload, _, allowance, _ = build_request(state, UsageLedger(store.connection), provider.model,
                                                provider.reasoning_effort, provider.tool_choice)
        ceiling = estimated_cost(allowance, payload['max_tokens'])
        with store.connection:
            body = json.loads(store.connection.execute('SELECT body FROM state WHERE id=1').fetchone()[0])
            body['config']['model_budget_usd'] = float(ceiling)
            store.connection.execute('UPDATE state SET body=? WHERE id=1', (json.dumps(body),))
        bad = response()
        bad['choices'][0]['message']['tool_calls'] = []
        router, calls = self.router(store)
        calls['fireworks'].return_value = bad
        state = advance(store, 1, planner=router)
        self.assertEqual((state['status'], state['model_calls'], state['attempts']), ('model_budget_exhausted', 1, 0))
        self.assertEqual(calls['fireworks'].call_count, 1)
        self.assertLessEqual(Decimal(state['model_accounting']['estimated_committed_usd']), ceiling)

    def legacy_invalid_tool_campaign(self):
        self.configure()
        store = self.campaign(experiment_budget=10, max_model_calls=12, scenario='recovery')
        router, _ = self.router(store)
        advance(store, 5, planner=router)
        bad = response()
        bad['choices'][0]['message']['tool_calls'] = []
        provider = FireworksPlanner(store, True, Mock(return_value=bad), 'fake-fireworks-key')

        class PreviousRouter:
            name = 'auto'
            allow_paid = True
            last_call_id = None
            last_provider = provider_metadata(provider)
            def propose(inner, state):
                routed = copy.deepcopy(state)
                routed['config']['planner'] = 'fireworks'
                routed['model_provider'] = provider_metadata(provider)
                try:
                    return provider.propose(routed)
                finally:
                    inner.last_call_id = provider.last_call_id

        state = advance(store, 1, planner=PreviousRouter())
        self.assertEqual((state['attempts'], len(state['observations']), state['model_calls']), (5, 4, 6))
        with store.connection:
            store.connection.execute("UPDATE model_requests SET note='Malformed or unsupported tool decision.' WHERE status='response_rejected'")
        return store

    def test_saved_invalid_response_at_constraint_change_resumes_without_duplicate_constraint(self):
        store = self.legacy_invalid_tool_campaign()
        before = copy.deepcopy(store.load())
        events = store.events()
        rows = store.connection.execute('SELECT * FROM model_requests ORDER BY attempt').fetchall()
        good = response()
        function = good['choices'][0]['message']['tool_calls'][0]['function']
        args = json.loads(function['arguments'])
        args['point']['temperature'] = 90.0
        function['arguments'] = json.dumps(args)
        router, calls = self.router(store)
        calls['fireworks'].return_value = good
        state = advance(store, 1, planner=router)
        self.assertEqual((state['attempts'], state['model_calls'], len(state['observations'])), (6, 7, 5))
        self.assertEqual(state['observations'][:4], before['observations'])
        self.assertEqual(state['constraints'], before['constraints'])
        self.assertEqual(store.events()[:len(events)], events)
        self.assertEqual(sum(e['type']=='constraint_changed' for e in store.events()), 1)
        self.assertEqual(store.connection.execute('SELECT * FROM model_requests ORDER BY attempt').fetchall()[:6], rows)
        self.assertEqual(build_dashboard(store.run_dir)['summary']['measurements'], 5)
        self.assertEqual(calls['fireworks'].call_count, 1)

    def test_saved_invalid_response_requires_paid_opt_in(self):
        store = self.legacy_invalid_tool_campaign()
        events = store.events()
        with self.assertRaisesRegex(ValueError, '--allow-paid'):
            advance(store, 1)
        self.assertEqual(store.events(), events)
        self.assertEqual(store.load()['model_calls'], 6)

    def test_cached_corrected_response_at_cap_needs_no_new_call_or_key(self):
        store = self.legacy_invalid_tool_campaign()
        with store.connection:
            body = json.loads(store.connection.execute('SELECT body FROM state WHERE id=1').fetchone()[0])
            body['config']['max_model_calls'] = 7  # Isolated test fixture only.
            store.connection.execute('UPDATE state SET body=? WHERE id=1', (json.dumps(body),))
        router, _ = self.router(store)
        router.propose(store.load())  # Valid response is durable before experiment checkpoint.
        fresh, calls = self.router(store)
        with patch('labloop.providers.settings.read_key', side_effect=AssertionError('Cached key read')):
            state = advance(store, 1, planner=fresh)
        self.assertEqual((state['attempts'], state['model_calls']), (6, 7))
        self.assertTrue(all(t.call_count == 0 for t in calls.values()))

    def test_validation_diagnostics_do_not_store_secret_or_raw_response(self):
        self.configure()
        store = self.campaign()
        bad = response()
        bad['choices'][0]['message']['tool_calls'][0]['function']['arguments'] = 'fake-fireworks-key raw-invalid-private-text'
        router, calls = self.router(store)
        calls['fireworks'].side_effect = [bad, response()]
        advance(store, 1, planner=router)
        dump = '\n'.join(store.connection.iterdump())
        for private in ('fake-fireworks-key', 'raw-invalid-private-text', 'never save this reasoning'):
            self.assertNotIn(private, dump)
        self.assertIn('invalid_tool_structure', dump)

    def test_cli_prints_sanitized_validation_reason_and_actual_provider(self):
        self.configure(names=('fireworks',))
        bad = response()
        bad['choices'][0]['message']['tool_calls'] = []
        output = io.StringIO()
        with patch('labloop.providers.settings.PROJECT_ROOT', self.project), \
                patch('labloop.providers.pool.PROJECT_ROOT', self.project), \
                patch('labloop.providers.fireworks.http_transport', return_value=bad) as transport, \
                redirect_stdout(output):
            self.assertEqual(main(['run', '--benchmark', 'snar', '--planner', 'auto',
                '--run-dir', str(self.history/'cli-invalid'), '--steps', '1',
                '--model-budget-usd', '1', '--allow-paid']), 0)
        self.assertEqual(transport.call_count, 2)
        self.assertIn('Stop reason: Fireworks returned an invalid tool decision (expected_one_function_call)', output.getvalue())
        self.assertIn('Provider: fireworks; model: accounts/fireworks/models/muse-spark-open', output.getvalue())
        self.assertNotIn('fake-fireworks-key', output.getvalue())
