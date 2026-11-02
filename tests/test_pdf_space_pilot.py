"""Offline guards for the separate optional PDF pilot; no real keys or calls."""
import importlib.util
import json
from pathlib import Path
import sqlite3
import tempfile
import unittest
from unittest import mock

from labloop.code_repair import InvestigationBudget, PatchProposal, digest
from labloop.providers.budget import usage_summary

PATH = Path(__file__).resolve().parents[1] / 'scripts/pdf_space_pilot.py'
SPEC = importlib.util.spec_from_file_location('pdf_space_pilot_tests', PATH)
pilot = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(pilot)

FIXTURE = '''class Font:
    @classmethod
    def from_font_resource(cls, pdf_font_dict):
        before = 1
        space_char = cls._get_space_char(encoding, character_map)
        if character_widths.get("default", 0) == 0:
            cls._add_default_width(character_widths, font_descriptor.flags, space_char)
        space_width = cls._add_space_width(character_widths, font_descriptor.flags, space_char)

        return cls(
            space_char=space_char, space_width=space_width
        )
'''


def proposal(new):
    a, b = pilot.region(FIXTURE)
    return PatchProposal(digest(FIXTURE), [{'old': FIXTURE[a:b], 'new': new}], 'offline test')


class ScopeTests(unittest.TestCase):
    def test_small_local_guard_preserves_outer_method(self):
        a, b = pilot.region(FIXTURE)
        edit = FIXTURE[a:b] + '        if space_width == 0:\n            space_width = 200\n'
        self.assertIn('space_width = 200', pilot.apply(FIXTURE, proposal(edit)))

    def test_capture_of_following_return_is_rejected(self):
        a, b = pilot.region(FIXTURE)
        edit = FIXTURE[a:b] + '    def outside():\n        pass\n'
        with self.assertRaises(ValueError):
            pilot.apply(FIXTURE, proposal(edit))

    def test_conditional_expression_guard_is_accepted(self):
        a, b = pilot.region(FIXTURE)
        edit = FIXTURE[a:b].replace('font_descriptor.flags, space_char)',
                                   'font_descriptor.flags, space_char if has_space else str())')
        pilot.apply(FIXTURE, proposal(edit))

    def test_unsafe_syntax_and_mapping_mutation_rejected_without_execution(self):
        a, b = pilot.region(FIXTURE)
        for injected in ('import os', 'space_char = str.__class__', 'character_widths[" "] = 0',
                         'space_width = "x" * 1000000', 'while True:\n            pass',
                         'space_width = __import__("os")', 'str = 1'):
            with self.subTest(injected=injected), self.assertRaises((ValueError, SyntaxError)):
                pilot.apply(FIXTURE, proposal(FIXTURE[a:b] + '        ' + injected + '\n'))

    def test_stale_hash_rejected(self):
        with self.assertRaises(ValueError):
            pilot.apply(FIXTURE, PatchProposal('0' * 64, [{'old': 'x', 'new': 'y'}], 'test'))

    def test_unpaid_execute_reads_no_keys(self):
        with mock.patch.object(pilot, 'read_key') as read:
            with self.assertRaises(ValueError):
                pilot.execute(Path('unused'), Path('unused'), 'false')
            read.assert_not_called()


class MeteringTests(unittest.TestCase):
    def test_nonfinite_model_argument_is_rejected_but_metered(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            budget = InvestigationBudget(root / 'private/budget.sqlite3')
            db = sqlite3.connect(':memory:')
            response = {'usage': {'prompt_tokens': 20, 'completion_tokens': 30}, 'choices': [
                {'finish_reason': 'tool_calls', 'message': {'tool_calls': [
                {'function': {'name': 'propose_patch', 'arguments': '{"source_sha256":NaN}'}}]}}]}
            try:
                with mock.patch.object(pilot, 'read_key', return_value='offline-fake-key'), mock.patch.object(pilot, 'transport', return_value=response):
                    self.assertIsNone(pilot.request_patch(db, budget, root, {}))
                self.assertEqual(usage_summary(db)['request_attempts'], 1)
                self.assertEqual(db.execute('SELECT status FROM model_requests').fetchone()[0], 'response_rejected')
                self.assertEqual(budget.summary()['uncertain_requests'], 0)
            finally:
                db.close(); budget.db.close()

    def test_transport_failure_retains_unknown_and_blocks_next_dispatch(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            budget = InvestigationBudget(root / 'private/budget.sqlite3')
            db = sqlite3.connect(':memory:')
            try:
                with mock.patch.object(pilot, 'read_key', return_value='offline-fake-key'), mock.patch.object(pilot, 'transport', side_effect=OSError('offline')):
                    with self.assertRaises(RuntimeError):
                        pilot.request_patch(db, budget, root, {})
                self.assertEqual(budget.summary()['uncertain_requests'], 1)
                from labloop.providers.errors import ModelBudgetExceeded
                with mock.patch.object(pilot, 'transport') as dispatch, self.assertRaises(ModelBudgetExceeded):
                    pilot.request_patch(db, budget, root, {})
                dispatch.assert_not_called()
            finally:
                db.close(); budget.db.close()
