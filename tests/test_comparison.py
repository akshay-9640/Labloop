"""Final-comparison gates and accounting use fake providers/development seeds only."""

import copy
import json
import os
import tempfile
import unittest
from decimal import Decimal
from pathlib import Path
from unittest.mock import Mock, patch

from labloop.audit.comparison import (CASES, StreamBenchmark, make_plan, run_campaign, run_study, stream_seed, validate_plan)
from labloop.providers.fireworks import FireworksPlanner
from labloop.providers.pool import AutoPlanner
from labloop.providers.settings import DEFAULTS, key_path, private_write, save_settings
from labloop.storage import RunStore


def reply():
    args = {"point": {"tau": 0.5, "equiv_pldn": 2.0, "conc_dfnb": 0.5, "temperature": 90},
            "hypothesis": "Test this native point.", "rationale": "Use observed simulator evidence.", "evidence_attempts": []}
    return {"choices": [{"finish_reason": "tool_calls", "message": {"reasoning_content": "never store private reasoning",
        "tool_calls": [{"type": "function", "function": {"name": "propose_experiment", "arguments": json.dumps(args)}}]}}],
        "usage": {"prompt_tokens": 200, "completion_tokens": 100}}


class FinalComparisonTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        self.private = self.root / ".local"
        self.plan = make_plan([99010], search_budget=8)
        self.env = patch.dict(os.environ, {}, clear=True)
        self.env.start()
        self.addCleanup(self.env.stop)

    def factory(self, transport):
        config = copy.deepcopy(DEFAULTS)
        save_settings(config, self.private)
        for name in ("fireworks", "meta"):
            private_write(key_path(name, self.private), "fake-" + name + "-key")
        def make(policy, store):
            if policy != "fireworks":
                from labloop.planners import get_planner
                return get_planner(policy, "snar")
            return AutoPlanner(store, True, self.private, self.root,
                               {"fireworks": FireworksPlanner(store, True, transport)})
        return make

    def test_validation_noise_is_purpose_and_case_separated_but_paired_by_seed(self):
        self.assertNotEqual(stream_seed(99010, "recovery-noise2", "search"), stream_seed(99010, "recovery-noise2", "validation"))
        self.assertNotEqual(stream_seed(99010, "clean-noise2", "validation"), stream_seed(99010, "recovery-noise2", "validation"))
        point = {"tau": 0.5, "equiv_pldn": 2, "conc_dfnb": 0.5, "temperature": 90}
        first = StreamBenchmark(2, 99010, "clean-noise2", "validation").measure(point, 1, 0)
        paired = StreamBenchmark(2, 99010, "clean-noise2", "validation").measure(point, 1, 123)
        other = StreamBenchmark(2, 99010, "clean-noise2", "search").measure(point, 1, 0)
        self.assertEqual(first, paired)
        self.assertNotEqual(first["provenance"]["noise_seed"], other["provenance"]["noise_seed"])

    def test_changed_plan_or_runtime_rejected_before_any_dispatch(self):
        validate_plan(self.plan)
        changed = copy.deepcopy(self.plan)
        changed["max_total_model_usd"] = "100"
        with self.assertRaises(ValueError):
            validate_plan(changed)
        with patch("labloop.audit.comparison.source_hashes", return_value={}):
            with self.assertRaisesRegex(ValueError, "Runtime changed"):
                validate_plan(self.plan)

    def test_execution_without_explicit_cost_optin_reads_no_keys_and_creates_no_output(self):
        plan_file = self.root / "plan.json"
        plan_file.write_text(json.dumps(self.plan))
        with patch("labloop.providers.settings.read_key", side_effect=AssertionError("Key read")):
            for allow, ceiling in ((False, 12), (True, None), (True, 100)):
                with self.assertRaises(ValueError):
                    run_study(plan_file, self.root / "output", allow, ceiling)
        self.assertFalse((self.root / "output").exists())

    def test_recovery_quota_and_locked_validation_remain_separate(self):
        row = run_campaign(self.plan, CASES[1], "compass-search", 99010, self.root / "local", 12)
        self.assertIsNone(row["error"])
        self.assertEqual((row["search_attempts"], row["validation_attempts"]), (8, 5))
        self.assertEqual((row["search_simulator_calls"], row["validation_simulator_calls"], row["diagnostic_simulator_calls"]), (7, 5, 1))
        self.assertEqual(row["failures"], 1)
        with RunStore(row["validation_run"], read_only=True) as store:
            state = store.load()
        self.assertTrue(all(o["point"] == row["candidate"] for o in state["observations"]))
        self.assertTrue(all(o["provenance"]["evaluation_noise_stream"] == "validation" for o in state["observations"]))
        self.assertEqual(row["model_calls"], 0)

    def test_pinned_model_counts_repair_and_never_routes_to_other_configured_provider(self):
        bad = reply()
        bad["choices"][0]["finish_reason"] = "length"
        transport = Mock(side_effect=[bad] + [reply() for _ in range(8)])
        with patch("socket.socket", side_effect=AssertionError("Real network")):
            row = run_campaign(self.plan, CASES[1], "fireworks", 99010, self.root / "model", 12, self.factory(transport))
        self.assertIsNone(row["error"])
        self.assertEqual((row["search_attempts"], row["model_calls"], transport.call_count), (8, 9, 9))
        self.assertTrue(row["search_complete"])
        with RunStore(row["search_run"], read_only=True) as store:
            providers = store.connection.execute("SELECT DISTINCT provider FROM model_requests").fetchall()
            dump = "\n".join(store.connection.iterdump())
        self.assertEqual(providers, [("fireworks",)])
        self.assertNotIn("fake-fireworks-key", dump)
        self.assertNotIn("never store private reasoning", dump)

    def test_remaining_study_ceiling_blocks_request_before_transport(self):
        transport = Mock(return_value=reply())
        row = run_campaign(self.plan, CASES[0], "fireworks", 99010, self.root / "capped", Decimal("0.000001"), self.factory(transport))
        transport.assert_not_called()
        self.assertEqual(row["model_calls"], 0)
        self.assertFalse(row["search_complete"])
        self.assertEqual(row["penalized_score"], 0)

    def test_full_mock_study_keeps_unknown_campaigns_in_denominator_and_records_times(self):
        transport = Mock(side_effect=TimeoutError("private raw error"))
        factory = self.factory(transport)
        path = self.root / "plan.json"
        path.write_text(json.dumps(self.plan))
        with patch("socket.socket", side_effect=AssertionError("Real network")):
            result = run_study(path, self.root / "study", True, 12, factory)
        self.assertEqual(result["campaign_count"], 9)
        self.assertEqual(result["model_calls"], 1)
        self.assertEqual(transport.call_count, 1)
        self.assertEqual(len([r for r in result["runs"] if r["policy"] == "fireworks"]), 3)
        self.assertTrue(result["started_at_utc"] and result["finished_at_utc"] and result["plan_file_sha256"])
        self.assertNotIn("private raw error", json.dumps(result))
        self.assertTrue(all(r["penalized_score"] == 0 for r in result["runs"] if r["policy"] == "fireworks"))
        self.assertTrue(result["runtime_sources_unchanged"])
        with self.assertRaises(ValueError):
            run_study(path, self.root / "study", True, 12, factory)

    def test_smaller_remaining_cost_and_global_request_capacity_are_enforced(self):
        plan = make_plan([99010], 8, "0.10", 3)
        path = self.root / "smaller-plan.json"
        path.write_text(json.dumps(plan))
        transport = Mock(return_value=reply())
        result = run_study(path, self.root / "smaller-study", True, "0.10", self.factory(transport))
        self.assertEqual(result['model_calls'], 3)
        self.assertEqual(transport.call_count, 3)
        self.assertLessEqual(Decimal(result['estimated_model_cost_usd']), Decimal('0.10'))
        self.assertEqual(result['study_request_ceiling'], 3)
        model_rows = [r for r in result['runs'] if r['policy'] == 'fireworks']
        self.assertEqual([r['model_calls'] for r in model_rows], [3, 0, 0])
        self.assertTrue(all(not r['search_complete'] for r in model_rows))

    def test_examined_seed_blocks_and_invalid_new_caps_are_rejected(self):
        with self.assertRaises(ValueError):
            make_plan([53000])
        for cost in ('nan', 'Infinity', 'bad', '0', '12.01'):
            with self.subTest(cost=cost), self.assertRaises(ValueError):
                make_plan([99010], max_total_usd=cost)
        for calls in (0, True, 100000):
            with self.subTest(calls=calls), self.assertRaises(ValueError):
                make_plan([99010], max_total_model_calls=calls)
