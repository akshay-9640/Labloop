"""Codex integration checks supplement S06; no real key or model calls."""
from decimal import Decimal
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
import fcntl

from labloop.code_repair import InvestigationBudget
from labloop.providers.errors import ModelBudgetExceeded
from scripts import repair_pilot


class PilotStageBudgetTests(unittest.TestCase):
    def test_pilot_cap_is_shared_across_new_run_folders_and_reopen(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / 'private/budget.sqlite3'
            b = InvestigationBudget(path)
            b.reserve('one', Decimal('3'), 'run-one', stage='pilot')
            b.finish('one', Decimal('3'), 'succeeded'); b.db.close()
            b = InvestigationBudget(path)
            b.reserve('two', Decimal('2'), 'a-new-run', stage='pilot')
            b.finish('two', Decimal('2'), 'succeeded')
            with self.assertRaises(ModelBudgetExceeded):
                b.reserve('three', Decimal('.00000001'), 'another-new-run', stage='pilot')
            self.assertEqual(b.summary()['pilot_committed_usd'], '5')
            self.assertEqual(b.summary()['pilot_ceiling_usd'], '5')
            b.db.close()


class DriverOwnershipTests(unittest.TestCase):
    def test_paid_opt_out_does_not_enter_executor(self):
        with tempfile.TemporaryDirectory() as tmp, patch.object(repair_pilot, '_execute_locked') as worker:
            with self.assertRaises(ValueError):
                repair_pilot.execute(Path(tmp), False, 1, Path(tmp) / 'budget')
            worker.assert_not_called()
            self.assertFalse((Path(tmp) / 'executor.lock').exists())

    def test_concurrent_executor_is_refused_before_dispatch(self):
        with tempfile.TemporaryDirectory() as tmp, patch.object(repair_pilot, '_execute_locked') as worker:
            root = Path(tmp)
            with (root / 'executor.lock').open('a') as lock:
                fcntl.flock(lock.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
                with self.assertRaises(RuntimeError):
                    repair_pilot.execute(root, True, 1, root / 'budget')
            worker.assert_not_called()

    def test_rejected_calls_count_against_shared_pilot_and_overall(self):
        with tempfile.TemporaryDirectory() as tmp:
            b = InvestigationBudget(Path(tmp) / 'private/budget.sqlite3')
            b.reserve('one', Decimal('5'), 'run-one', stage='pilot')
            b.finish('one', Decimal('5'), 'response_rejected')
            self.assertEqual(b.summary()['estimated_committed_usd'], '5')
            with self.assertRaises(ModelBudgetExceeded):
                b.reserve('two', Decimal('.01'), 'run-two', stage='pilot')
            b.db.close()

    def test_stage_allocation_does_not_raise_overall_ceiling(self):
        with tempfile.TemporaryDirectory() as tmp:
            b = InvestigationBudget(Path(tmp) / 'private/budget.sqlite3')
            b.reserve('general', Decimal('67'), 'general', run_ceiling=Decimal('70'))
            b.finish('general', Decimal('67'), 'succeeded')
            with self.assertRaises(ModelBudgetExceeded):
                b.reserve('pilot', Decimal('4'), 'pilot', stage='pilot')
            b.reserve('pilot', Decimal('3'), 'pilot', stage='pilot')
            b.finish('pilot', Decimal('3'), 'succeeded')
            self.assertEqual(b.summary()['estimated_committed_usd'], '70')
            b.db.close()

    def test_invalid_stage_or_settlement_cannot_hide_usage(self):
        with tempfile.TemporaryDirectory() as tmp:
            b = InvestigationBudget(Path(tmp) / 'private/budget.sqlite3')
            with self.assertRaises(ValueError):
                b.reserve('bad', Decimal('1'), 'run', stage='bypass')
            b.reserve('one', Decimal('1'), 'run', stage='pilot')
            with self.assertRaises(ValueError):
                b.finish('one', Decimal('0'), 'free')
            self.assertEqual(b.summary()['uncertain_requests'], 1)
            b.db.close()
