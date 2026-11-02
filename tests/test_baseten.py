"""Provider integration tests use fake transport/keys; no paid calls are allowed."""

import copy
import json
import tempfile
import unittest
import io
from contextlib import redirect_stderr, redirect_stdout
from decimal import Decimal
from pathlib import Path
from unittest.mock import Mock, patch
from urllib.error import HTTPError

from labloop.cli import main
from labloop.engine import RunConfig, advance, export_run, new_state
from labloop.providers.baseten import BasetenPlanner, ENDPOINT, MODEL, NoRedirect
from labloop.providers.budget import UsageLedger, estimated_cost, usage_summary
from labloop.providers.errors import ModelBudgetExceeded, ProviderFailure
from labloop.storage import RunStore


POINT = dict(tau=0.5, equiv_pldn=2.0, conc_dfnb=0.5, temperature=120.0)
SECRET = "unit-test-secret-never-a-real-key"


def response(point=None, evidence=None):
    return {"choices": [{"finish_reason": "tool_calls", "message": {
        "reasoning_content": "hidden reasoning must not be saved",
        "tool_calls": [{"type": "function", "function": {"name": "propose_experiment", "arguments": json.dumps({
            "point": dict(POINT if point is None else point), "hypothesis": "A short residence time may retain useful product.",
            "rationale": "Test this setting and use the measured result.", "evidence_attempts": evidence or []})}}]}}],
            "usage": {"prompt_tokens": 200, "completion_tokens": 100,
                      "completion_tokens_details": {"reasoning_tokens": 70}}}


class BasetenIntegration(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)

    def tearDown(self):
        self.temp.cleanup()

    def create(self, **kwargs):
        values = dict(benchmark="snar", planner="baseten", target=13000, scenario="clean",
                      experiment_budget=10, stop_on_target=False, model_budget_usd=1.0, max_model_calls=2)
        values.update(kwargs)
        store = RunStore(self.root / "run")
        self.addCleanup(store.close)
        store.initialize(new_state(RunConfig(**values)))
        return store

    def planner(self, store, transport=None, allow_paid=True, api_key=SECRET):
        return BasetenPlanner(store, allow_paid, transport or Mock(return_value=response()), api_key)

    def test_disabled_mode_does_not_read_credentials_or_make_a_request(self):
        store = self.create()
        transport = Mock()
        planner = self.planner(store, transport, allow_paid=False, api_key=None)
        with patch("os.environ.get", side_effect=AssertionError("Credentials were read")):
            with self.assertRaises(ValueError):
                advance(store, 1, planner=planner)
        transport.assert_not_called()
        self.assertEqual(store.load()["model_calls"], 0)
        self.assertEqual(store.load()["attempts"], 0)

    def test_exact_hackathon_model_tool_calls_and_reasoning_cap(self):
        store = self.create()
        transport = Mock(return_value=response())
        with patch("socket.socket", side_effect=AssertionError("Real network forbidden")):
            state = advance(store, 1, planner=self.planner(store, transport))
        payload, key = transport.call_args.args
        self.assertEqual(key, SECRET)
        self.assertEqual(payload["model"], "meta-models/muse-spark-open-1026")
        self.assertEqual(MODEL, payload["model"])
        self.assertEqual(ENDPOINT, "https://inference.baseten.co/v1/chat/completions")
        self.assertEqual(payload["max_tokens"], 2048)
        self.assertEqual(payload["reasoning_effort"], "low")
        self.assertEqual(payload["tool_choice"], "required")
        self.assertFalse(payload["parallel_tool_calls"])
        self.assertNotIn("response_format", payload)
        self.assertNotIn(SECRET, json.dumps(payload))
        self.assertEqual(state["model_calls"], 1)
        self.assertEqual(state["model_cost_usd"], float(estimated_cost(200, 100)))
        self.assertEqual(len(state["observations"]), 1)
        self.assertIn("model_call_id", store.events()[0])

    def test_reasoning_usage_is_not_billed_twice_or_saved(self):
        store = self.create()
        advance(store, 1, planner=self.planner(store))
        summary = usage_summary(store.connection)
        self.assertEqual(summary["reported_completion_tokens"], 100)
        self.assertEqual(Decimal(summary["estimated_committed_usd"]), estimated_cost(200, 100))
        dump = "\n".join(store.connection.iterdump())
        self.assertNotIn("hidden reasoning", dump)
        self.assertNotIn(SECRET, dump)

    def test_request_limit_is_persistent_across_resume(self):
        store = self.create()
        transport = Mock(return_value=response())
        advance(store, 1, planner=self.planner(store, transport))
        store.close()
        with RunStore(self.root / "run") as reopened:
            state = advance(reopened, 10, planner=self.planner(reopened, transport))
            self.assertEqual(state["status"], "model_budget_exhausted")
            self.assertEqual(state["model_calls"], 2)
            self.assertEqual(state["attempts"], 2)
            self.assertIsNone(reopened.events()[-1]["model_call_id"])
            before = reopened.events()
            self.assertEqual(advance(reopened, 10, allow_paid=True), state)
            self.assertEqual(before, reopened.events())
        self.assertEqual(transport.call_count, 2)

    def test_insufficient_estimated_budget_stops_before_transport(self):
        store = self.create(model_budget_usd=0.000001)
        transport = Mock()
        state = advance(store, 1, planner=self.planner(store, transport))
        transport.assert_not_called()
        self.assertEqual(state["status"], "model_budget_exhausted")
        self.assertEqual(state["model_calls"], 0)

    def test_successful_response_cache_avoids_duplicate_paid_request_after_interruption(self):
        store = self.create()
        transport = Mock(return_value=response())
        first = self.planner(store, transport).propose(store.load())
        self.assertEqual(store.load()["attempts"], 0)  # crash window: proposal persisted, experiment not checkpointed
        store.close()
        with RunStore(self.root / "run") as reopened:
            no_request = Mock(side_effect=AssertionError("Cached request was repeated"))
            with patch.dict("os.environ", {}, clear=True):
                planner = self.planner(reopened, no_request, api_key=None)
                self.assertEqual(planner.propose(reopened.load()), first)
                state = advance(reopened, 1, planner=planner)
            no_request.assert_not_called()
            self.assertEqual(state["model_calls"], 1)
            self.assertEqual(state["attempts"], 1)
        self.assertEqual(transport.call_count, 1)

    def test_pending_reservation_prevents_another_request(self):
        store = self.create()
        ledger = UsageLedger(store.connection)
        ledger.reserve(1, "pending", 10000, 2048, 2, 1.0)
        transport = Mock()
        state = advance(store, 1, planner=self.planner(store, transport))
        transport.assert_not_called()
        self.assertEqual(state["status"], "model_budget_exhausted")
        self.assertEqual(state["model_accounting"]["uncertain_requests"], 1)

    def test_ambiguous_transport_failure_is_not_retried_and_secret_is_not_logged(self):
        store = self.create()
        transport = Mock(side_effect=TimeoutError("do not expose " + SECRET))
        state = advance(store, 10, planner=self.planner(store, transport))
        self.assertEqual(transport.call_count, 1)
        self.assertEqual(state["status"], "provider_error")
        self.assertEqual(state["attempts"], 0)
        self.assertEqual(state["model_accounting"]["uncertain_requests"], 1)
        self.assertGreater(state["model_cost_usd"], 0)
        dump = "\n".join(store.connection.iterdump())
        self.assertNotIn(SECRET, dump)
        self.assertNotIn("do not expose", dump)

    def test_missing_usage_stops_instead_of_treating_request_as_free(self):
        store = self.create()
        data = response()
        data.pop("usage")
        state = advance(store, 1, planner=self.planner(store, Mock(return_value=data)))
        self.assertEqual(state["status"], "provider_error")
        self.assertEqual(state["model_calls"], 1)
        self.assertGreater(state["model_cost_usd"], 0)
        self.assertEqual(state["observations"], [])

    def test_usage_overrun_is_recorded_and_fuses_future_requests(self):
        store = self.create()
        data = response()
        data["usage"]["completion_tokens"] = 2049
        state = advance(store, 1, planner=self.planner(store, Mock(return_value=data)))
        self.assertEqual(state["status"], "provider_error")
        self.assertEqual(state["model_accounting"]["reported_completion_tokens"], 2049)
        with self.assertRaises(ModelBudgetExceeded):
            UsageLedger(store.connection).reserve(2, "next", 10000, 2048, 2, 1.0)

    def test_unrecognized_tool_cannot_execute_code(self):
        store = self.create()
        data = response()
        data["choices"][0]["message"]["tool_calls"][0]["function"]["name"] = "run_python"
        state = advance(store, 1, planner=self.planner(store, Mock(return_value=data)))
        self.assertEqual(state["status"], "provider_error")
        self.assertEqual(state["observations"], [])
        self.assertEqual(state["model_cost_usd"], float(estimated_cost(200, 100)))

    def test_invented_evidence_references_are_rejected(self):
        store = self.create()
        state = advance(store, 1, planner=self.planner(store, Mock(return_value=response(evidence=[999]))))
        self.assertEqual(state["status"], "provider_error")
        self.assertEqual(state["observations"], [])

    def test_duplicate_argument_keys_are_rejected(self):
        store = self.create()
        data = response()
        function = data["choices"][0]["message"]["tool_calls"][0]["function"]
        function["arguments"] = '{"point": {}, "point": {}, "hypothesis": "h", "rationale": "r", "evidence_attempts": []}'
        state = advance(store, 1, planner=self.planner(store, Mock(return_value=data)))
        self.assertEqual(state["status"], "provider_error")

    def test_native_bounds_still_reject_a_model_action(self):
        store = self.create()
        state = advance(store, 1, planner=self.planner(store, Mock(return_value=response(dict(POINT, temperature=999)))))
        self.assertEqual(len(state["rejections"]), 1)
        self.assertEqual(state["attempts"], 1)
        self.assertEqual(state["observations"], [])
        self.assertEqual(state["model_calls"], 1)

    def test_explicit_model_stop_never_becomes_target_success(self):
        store = self.create()
        data = response()
        function = data["choices"][0]["message"]["tool_calls"][0]["function"]
        function.update(name="finish_investigation", arguments=json.dumps({"reason": "insufficient_evidence",
                        "summary": "A justified next test is unavailable.", "evidence_attempts": []}))
        state = advance(store, 1, planner=self.planner(store, Mock(return_value=data)))
        self.assertEqual(state["status"], "model_stopped")
        self.assertEqual(state["attempts"], 0)
        self.assertEqual(state["observations"], [])
        self.assertEqual(state["model_calls"], 1)

    def test_hidden_reasoning_and_secret_echo_do_not_enter_exports(self):
        store = self.create()
        data = response()
        function = data["choices"][0]["message"]["tool_calls"][0]["function"]
        args = json.loads(function["arguments"])
        args["rationale"] = "Never save " + SECRET
        function["arguments"] = json.dumps(args)
        advance(store, 1, planner=self.planner(store, Mock(return_value=data)))
        export_run(store)
        self.assertNotIn(SECRET, "\n".join(store.connection.iterdump()))
        self.assertNotIn("hidden reasoning", "\n".join(store.connection.iterdump()))
        self.assertIn("[REDACTED]", (store.run_dir / "events.jsonl").read_text())

    def test_context_size_blocks_requests_without_reserving_money(self):
        store = self.create(max_prompt_bytes=4096)
        state = store.load()
        state["domain"]["controls"][0]["description"] = "x" * 10000
        transport = Mock()
        with self.assertRaises(ModelBudgetExceeded):
            self.planner(store, transport).propose(state)
        transport.assert_not_called()
        self.assertEqual(store.load()["model_calls"], 0)

    def test_budget_and_cap_settings_are_required_and_validated(self):
        for changes in (dict(model_budget_usd=0), dict(max_model_calls=0), dict(max_output_tokens=100000),
                        dict(model_budget_usd=float("nan"))):
            with self.assertRaises(ValueError):
                new_state(RunConfig(benchmark="snar", planner="baseten", **changes))

    def test_redirect_handler_refuses_to_forward_authorization(self):
        self.assertIsNone(NoRedirect().redirect_request(None, None, 302, "Redirect", {}, "https://another-host.invalid"))

    def test_provider_model_mismatch_stops_before_request_or_credential_read(self):
        store = self.create()
        state = store.load()
        state["model_provider"]["model"] = "meta-models/muse-spark-open"
        transport = Mock()
        with patch("os.environ.get", side_effect=AssertionError("Credential read")):
            with self.assertRaises(ValueError):
                self.planner(store, transport, api_key=None).propose(state)
        transport.assert_not_called()
        self.assertEqual(store.load()["model_calls"], 0)

    def test_http_status_is_visible_but_secret_error_body_is_not_logged(self):
        store = self.create()
        transport = Mock(side_effect=HTTPError(ENDPOINT, 401, SECRET, {}, None))
        state = advance(store, 1, planner=self.planner(store, transport))
        self.assertEqual(state["status"], "provider_error")
        dump = "\n".join(store.connection.iterdump())
        self.assertIn("HTTP 401", dump)
        self.assertNotIn(SECRET, dump)

    def test_cli_requires_explicit_opt_in_before_creating_paid_run(self):
        path = self.root / "cli-disabled"
        with redirect_stderr(io.StringIO()), patch("labloop.providers.baseten.http_transport") as network:
            result = main(["run", "--benchmark", "snar", "--planner", "baseten", "--run-dir", str(path),
                           "--model-budget-usd", "1"])
        self.assertEqual(result, 2)
        self.assertFalse(path.exists())
        network.assert_not_called()

    def test_cli_paid_resume_requires_opt_in_again(self):
        store = self.create()
        with redirect_stderr(io.StringIO()), patch("labloop.providers.baseten.http_transport") as network:
            result = main(["resume", "--run-dir", str(store.run_dir), "--steps", "1"])
        self.assertEqual(result, 2)
        network.assert_not_called()
        self.assertEqual(store.load()["attempts"], 0)

    def test_cli_provider_path_works_with_mocked_http_and_usage(self):
        path = self.root / "cli-mocked"
        with patch.dict("os.environ", {"BASETEN_API_KEY": SECRET}), redirect_stdout(io.StringIO()):
            with patch("labloop.providers.baseten.http_transport", return_value=response()) as transport:
                result = main(["run", "--benchmark", "snar", "--planner", "baseten", "--run-dir", str(path),
                               "--model-budget-usd", "1", "--allow-paid", "--steps", "1"])
        self.assertEqual(result, 0)
        self.assertEqual(transport.call_count, 1)
        state = json.loads((path / "state.json").read_text())
        self.assertEqual(state["model_calls"], 1)
        self.assertEqual(state["attempts"], 1)
        self.assertNotIn(SECRET, (path / "state.json").read_text())


if __name__ == "__main__":
    unittest.main()
