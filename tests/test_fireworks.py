"""Fireworks transport is always mocked; no account, network or real key needed."""

import copy
import io
import json
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path
from unittest.mock import Mock, patch
from urllib.error import HTTPError, URLError

from labloop.cli import main
from labloop.dashboard import build_dashboard
from labloop.engine import RunConfig, advance, export_run, new_state
from labloop.providers.baseten import NoRedirect
from labloop.providers.budget import estimated_cost, usage_summary
from labloop.providers.errors import ModelBudgetExceeded
from labloop.providers.fireworks import ENDPOINT, MODEL, REQUEST_TIMEOUT_SECONDS, FireworksPlanner, http_transport
from labloop.storage import RunStore

KEY = "fake-fireworks-test-key"


def response():
    arguments = {"point": {"tau": 0.5, "equiv_pldn": 2.0, "conc_dfnb": 0.5, "temperature": 120.0},
                 "hypothesis": "Test a short residence time.", "rationale": "Measure before drawing conclusions.",
                 "evidence_attempts": []}
    return {"choices": [{"finish_reason": "tool_calls", "message": {"reasoning_content": "private reasoning",
            "tool_calls": [{"type": "function", "function": {"name": "propose_experiment", "arguments": json.dumps(arguments)}}]}}],
            "usage": {"prompt_tokens": 200, "completion_tokens": 100}}


class FireworksTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.path = Path(self.temp.name) / "run"

    def create(self, **changes):
        values = dict(benchmark="snar", planner="fireworks", target=13000, scenario="clean", stop_on_target=False,
                      experiment_budget=3, model_budget_usd=1, max_model_calls=1)
        values.update(changes)
        store = RunStore(self.path)
        self.addCleanup(store.close)
        store.initialize(new_state(RunConfig(**values)))
        return store

    def test_disabled_requires_opt_in_without_credentials_or_network(self):
        store = self.create()
        transport = Mock()
        with patch("os.environ.get", side_effect=AssertionError("No credentials")):
            with self.assertRaisesRegex(ValueError, "Fireworks requires --allow-paid"):
                advance(store, 1, planner=FireworksPlanner(store, transport=transport))
        transport.assert_not_called()
        self.assertEqual(store.load()["model_calls"], 0)

    def test_exact_model_provider_key_and_usage_survive_export(self):
        store = self.create(experiment_budget=1)
        transport = Mock(return_value=response())
        with patch.dict("os.environ", {"FIREWORKS_API_KEY": KEY, "BASETEN_API_KEY": "unrelated-key"}), \
                patch("socket.socket", side_effect=AssertionError("No external network")):
            state = advance(store, 1, planner=FireworksPlanner(store, True, transport))
            export_run(store)
        payload, key = transport.call_args.args
        self.assertEqual(key, KEY)
        self.assertEqual(payload["model"], "accounts/fireworks/models/muse-spark-open")
        self.assertEqual(payload["tool_choice"], "required")
        self.assertFalse(payload["parallel_tool_calls"])
        self.assertEqual(payload["reasoning_effort"], "low")
        self.assertEqual(payload["max_tokens"], 2048)
        self.assertEqual(state["model_provider"]["endpoint"], ENDPOINT)
        self.assertEqual(state["model_calls"], 1)
        self.assertEqual(state["attempts"], 1)
        self.assertEqual(state["model_cost_usd"], float(estimated_cost(200, 100)))
        dashboard = build_dashboard(self.path)
        self.assertEqual(dashboard["campaign"]["model_provider"]["name"], "fireworks")
        self.assertIn("fireworks.ai", dashboard["model_usage"]["pricing_source"])
        self.assertEqual(dashboard["model_usage"]["pricing_checked"], "2026-10-28")
        dump = "\n".join(store.connection.iterdump())
        self.assertNotIn(KEY, dump)
        self.assertNotIn("private reasoning", dump)
        self.assertIn("Muse Spark Open via Fireworks", (self.path / "report.md").read_text())

    def test_cannot_route_a_run_through_another_provider_or_model(self):
        store = self.create()
        state = store.load()
        for field, value in (("name", "baseten"), ("model", "another-model"), ("endpoint", "https://example.com")):
            altered = copy.deepcopy(state)
            altered["model_provider"][field] = value
            transport = Mock()
            with self.assertRaisesRegex(ValueError, "recorded provider"):
                FireworksPlanner(store, True, transport, KEY).propose(altered)
            transport.assert_not_called()
        self.assertEqual(usage_summary(store.connection)["request_attempts"], 0)

    def test_unknown_http_outcome_keeps_reservation_and_never_retries(self):
        store = self.create()
        transport = Mock(side_effect=HTTPError(ENDPOINT, 403, "raw response " + KEY, {}, io.BytesIO(b'private body')))
        planner = FireworksPlanner(store, True, transport, KEY)
        state = advance(store, 1, planner=planner)
        self.assertEqual(state["status"], "provider_error")
        self.assertEqual(state["attempts"], 0)
        self.assertEqual(usage_summary(store.connection)["uncertain_requests"], 1)
        self.assertIn("Fireworks HTTP 403", store.events()[-1]["details"])
        self.assertEqual(advance(store, 2, planner=planner), state)
        self.assertEqual(transport.call_count, 1)
        self.assertNotIn(KEY, "\n".join(store.connection.iterdump()))

    def test_call_limit_persists_on_resume(self):
        store = self.create()
        transport = Mock(return_value=response())
        advance(store, 1, planner=FireworksPlanner(store, True, transport, KEY))
        state = advance(store, 2, planner=FireworksPlanner(store, True, transport, KEY))
        self.assertEqual(state["status"], "model_budget_exhausted")
        self.assertEqual(transport.call_count, 1)
        self.assertEqual(state["attempts"], 1)

    def test_cached_decision_reused_without_key_or_duplicate_dispatch(self):
        store = self.create()
        transport = Mock(return_value=response())
        FireworksPlanner(store, True, transport, KEY).propose(store.load())
        self.assertEqual(store.load()["attempts"], 0)
        blocked = Mock(side_effect=AssertionError("Duplicate dispatch"))
        with patch("os.environ.get", side_effect=AssertionError("Unexpected key read")):
            state = advance(store, 1, planner=FireworksPlanner(store, True, blocked))
        self.assertEqual(state["attempts"], 1)
        self.assertEqual(state["model_calls"], 1)
        blocked.assert_not_called()

    def test_missing_usage_and_truncated_decisions_are_not_measurements(self):
        for variant in ("missing_usage", "truncated"):
            with self.subTest(variant=variant), tempfile.TemporaryDirectory() as tmp:
                with RunStore(tmp) as store:
                    store.initialize(new_state(RunConfig(benchmark="snar", planner="fireworks", model_budget_usd=1)))
                    data = response()
                    if variant == "missing_usage":
                        del data["usage"]
                    else:
                        data["choices"][0]["finish_reason"] = "length"
                    state = advance(store, 1, planner=FireworksPlanner(store, True, Mock(return_value=data), KEY))
                    self.assertEqual(state["status"], "provider_error")
                    self.assertEqual(state["observations"], [])
                    self.assertEqual(state["model_calls"], 1)

    def test_cli_opt_in_and_provider_report(self):
        args = ["run", "--benchmark", "snar", "--planner", "fireworks", "--run-dir", str(self.path),
                "--model-budget-usd", "1", "--max-model-calls", "1", "--steps", "1", "--budget", "1"]
        with redirect_stderr(io.StringIO()), patch("labloop.providers.fireworks.http_transport") as transport:
            self.assertEqual(main(args), 2)
            self.assertFalse(self.path.exists())
            transport.assert_not_called()
        output = io.StringIO()
        with patch.dict("os.environ", {"FIREWORKS_API_KEY": KEY}), \
                patch("labloop.providers.fireworks.http_transport", return_value=response()), redirect_stdout(output):
            self.assertEqual(main(args + ["--allow-paid"]), 0)
        self.assertIn("Muse via Fireworks", output.getvalue())

    def test_transport_fixes_endpoint_and_refuses_redirects(self):
        payload = {"model": MODEL, "messages": []}
        reply = Mock()
        reply.read.return_value = json.dumps(response()).encode()
        opener = Mock()
        opener.open.return_value.__enter__ = Mock(return_value=reply)
        opener.open.return_value.__exit__ = Mock(return_value=False)
        with patch("labloop.providers.fireworks.build_opener", return_value=opener) as factory:
            http_transport(payload, KEY)
        self.assertIsInstance(factory.call_args.args[0], NoRedirect)
        request = opener.open.call_args.args[0]
        self.assertEqual(request.full_url, ENDPOINT)
        self.assertEqual(request.get_header("Authorization"), "Bearer " + KEY)
        self.assertEqual(opener.open.call_count, 1)
        self.assertEqual(REQUEST_TIMEOUT_SECONDS, 180)
        self.assertEqual(opener.open.call_args.kwargs["timeout"], REQUEST_TIMEOUT_SECONDS)

    def test_timeouts_are_classified_without_releasing_reservation_or_retrying(self):
        for failure in (TimeoutError(KEY), URLError(TimeoutError(KEY))):
            with self.subTest(failure=type(failure).__name__), tempfile.TemporaryDirectory() as tmp:
                with RunStore(tmp) as store:
                    store.initialize(new_state(RunConfig(benchmark="snar", planner="fireworks", model_budget_usd=1)))
                    transport = Mock(side_effect=failure)
                    planner = FireworksPlanner(store, True, transport, KEY)
                    state = advance(store, 1, planner=planner)
                    self.assertEqual(state["status"], "provider_error")
                    self.assertEqual(state["observations"], [])
                    row = store.connection.execute("SELECT status,reserved_usd,committed_usd,note FROM model_requests").fetchone()
                    self.assertEqual(row[0], "unknown")
                    self.assertEqual(row[1], row[2])
                    self.assertEqual(row[3], "Fireworks request timed out; outcome unknown; no automatic retry.")
                    with self.assertRaisesRegex(ModelBudgetExceeded, "uncertain outcome"):
                        planner.propose(state)
                    self.assertEqual(transport.call_count, 1)
                    self.assertNotIn(KEY, "\n".join(store.connection.iterdump()))

    def test_connection_error_details_remain_private_and_are_not_called_timeout(self):
        store = self.create()
        transport = Mock(side_effect=URLError("private connection detail: " + KEY))
        state = advance(store, 1, planner=FireworksPlanner(store, True, transport, KEY))
        self.assertEqual(state["status"], "provider_error")
        row = store.connection.execute("SELECT status,note FROM model_requests").fetchone()
        self.assertEqual(row, ("unknown", "Fireworks connection failed; outcome unknown; no automatic retry."))
        self.assertEqual(transport.call_count, 1)
        self.assertNotIn(KEY, "\n".join(store.connection.iterdump()))

    def test_requires_native_domain_and_positive_budget(self):
        for config in (RunConfig(planner="fireworks", model_budget_usd=1),
                       RunConfig(planner="fireworks", benchmark="snar", model_budget_usd=0)):
            with self.assertRaises(ValueError):
                new_state(config)
