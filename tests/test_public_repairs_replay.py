"""Offline S10 replay helpers: proposal choice and escaped read-only view. No sandbox or provider use."""
import importlib.util
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location('public_repairs_replay', ROOT / 'scripts/public_repairs_replay.py')
replay = importlib.util.module_from_spec(spec)
spec.loader.exec_module(replay)


class Choice(unittest.TestCase):
    def test_selected_attempt_wins_else_last_usable(self):
        attempts = [{'attempt': 1, 'proposal': {'a': 1}}, {'attempt': 2, 'proposal': None}, {'attempt': 3, 'proposal': {'b': 2}}]
        self.assertEqual(replay.chosen({'attempts': attempts, 'live_selected_attempt': 1})['attempt'], 1)
        self.assertEqual(replay.chosen({'attempts': attempts, 'live_selected_attempt': None})['attempt'], 3)
        self.assertIsNone(replay.chosen({'attempts': [{'attempt': 1, 'proposal': None}], 'live_selected_attempt': None}))


class View(unittest.TestCase):
    def test_page_escapes_model_text_and_shows_failures(self):
        row = {'issue': 'https://example.invalid/1', 'prior_proposed_fixes': [{'url': 'https://example.invalid/pull/2', 'state': 'open'}],
               'baseline_search_now': {'results': [{'name': 'x', 'ok': False}]}, 'status': 'upstream_regression',
               'hypothesis': '<script>alert(1)</script>', 'patch': '+ <img src=x onerror=1>', 'attempt': 1,
               'live_requests': 1, 'live_usage_usd': '0.01', 'search': {'passed': 1, 'checks': 1},
               'validation': {'passed': 1, 'checks': 1}, 'upstream_regressions': ['tests/t.py::t']}
        text = replay.page({'created_at_utc': 'now', 'measured_counts': {'upstream_regression': 1}, 'cases': {'N09': row}}, {})
        self.assertNotIn('<script>', text)
        self.assertNotIn('<img', text)
        self.assertIn('upstream_regression', text)
        self.assertIn('tests/t.py::t', text)


if __name__ == '__main__':
    unittest.main()
