"""Bounded propose -> validate -> measure -> record -> reconsider loop."""

import copy
import json
from dataclasses import asdict, dataclass
from datetime import datetime, timezone

from .benchmarks import ExperimentFailure, SyntheticProcess
from .domains import action_error, check_constraints, envelope_error, feasible, finite_number, objective, reaches_target, result_error, scientific
from .planners import PlannerExhausted, Proposal, get_planner
from .providers.errors import InvestigationStopped, ModelBudgetExceeded, ProviderFailure

OUTAGE_ATTEMPT, CONSTRAINT_ATTEMPT = 3, 6
TEMPERATURE_LIMIT = {"name": "temperature", "op": "<=", "value": 90.0, "unit": "degC",
                     "source": "scenario (injected: heater limited to 90 degC)"}


@dataclass(frozen=True)
class RunConfig:
    seed: int = 7
    experiment_budget: int = 20
    target: float = 0.82
    max_waste: float = 0.42
    planner: str = "local-adaptive"
    scenario: str = "recovery"
    stop_on_target: bool = True
    benchmark: str = "synthetic"
    noise_level_percent: float = 0.0
    max_e_factor: float = 20.0
    model_budget_usd: float = 0.0
    max_model_calls: int = 3
    max_output_tokens: int = 2048
    max_prompt_bytes: int = 24000
    transient_retry_limit: int = 0
    plateau_patience: int = None

    def validate(self):
        if self.plateau_patience is not None and (type(self.plateau_patience) is not int or self.plateau_patience < 1):
            raise ValueError("Plateau patience must be a positive integer or None.")
        if type(self.transient_retry_limit) is not int or not 0 <= self.transient_retry_limit <= 2:
            raise ValueError("Transient retry limit must be 0, 1 or 2.")
        if self.transient_retry_limit and self.planner != "auto":
            raise ValueError("Bounded transient recovery requires the auto planner.")
        if type(self.experiment_budget) is not int or not 1 <= self.experiment_budget <= 10000:
            raise ValueError("Experiment budget must be between 1 and 10000.")
        if type(self.seed) is not int:
            raise ValueError("Seed must be an integer.")
        if self.benchmark not in ("synthetic", "snar"):
            raise ValueError("Unknown benchmark.")
        if not finite_number(self.target) or self.target < 0:
            raise ValueError("Target must be a finite nonnegative native value.")
        if self.benchmark == "synthetic" and (not 0 <= self.target <= 1 or not finite_number(self.max_waste) or not 0 <= self.max_waste <= 1):
            raise ValueError("Target and waste limit must be finite values in [0, 1].")
        if (not finite_number(self.noise_level_percent) or self.noise_level_percent < 0
                or not finite_number(self.max_e_factor) or self.max_e_factor < 0):
            raise ValueError("Noise and E-factor limit must be finite nonnegative values.")
        if self.benchmark == "synthetic" and self.noise_level_percent != 0:
            raise ValueError("Configurable concentration noise is available only for SnAr.")
        if self.scenario not in ("clean", "recovery", "unattainable"):
            raise ValueError("Unknown scenario.")
        if self.scenario == "unattainable" and (self.benchmark != "snar" or self.target <= 12612.6 or self.noise_level_percent != 0):
            raise ValueError("The unattainable scenario requires noiseless SnAr and target > 12612.6.")
        get_planner(self.planner, self.benchmark)
        if self.planner in ("baseten", "fireworks", "meta", "auto"):
            from .providers.baseten import validate_settings
            validate_settings(asdict(self), self.planner.title())


def new_state(config):
    config.validate()
    state = {"schema_version": 1, "created_at": datetime.now(timezone.utc).isoformat(),
            "benchmark": SyntheticProcess.name, "benchmark_kind": "synthetic_smoke_test",
            "config": asdict(config), "attempts": 0, "status": "ready",
            "constraints": {"max_control_a": 1.0, "max_waste": config.max_waste},
            "observations": [], "failures": [], "rejections": [],
            "last_outcome": None, "model_calls": 0, "model_cost_usd": 0.0}
    if config.benchmark == "snar":
        from .science.snar import SnarBenchmark
        domain = SnarBenchmark(config.noise_level_percent, config.max_e_factor).domain()
        state.update(schema_version=2, domain=domain, benchmark=domain["benchmark"]["id"],
                     benchmark_kind=domain["benchmark"]["kind"], constraints=copy.deepcopy(domain["constraints"]))
    if config.planner in ("baseten", "fireworks", "meta", "auto"):
        planner = get_planner(config.planner, config.benchmark)
        state["model_provider"] = {"name": planner.name, "model": planner.model, "endpoint": planner.endpoint,
                                   "adapter_version": planner.adapter_version}
    return state


def best_observation(state):
    eligible = [o for o in state["observations"] if feasible(o, state)]
    item = objective(state)
    sign = 1 if item["direction"] == "maximize" else -1
    return max(eligible, key=lambda o: sign * o["result"][item["name"]]) if eligible else None


def verified_improvements(state):
    """Count observations that set a new best feasible value when they were recorded.

    Feasibility is judged under the state's current constraints, matching
    best_observation. An improvement is verified because the measurement came
    from the independent executor/simulator, never from the proposer.
    """
    item = objective(state)
    sign = 1 if item["direction"] == "maximize" else -1
    best, count = None, 0
    for observation in sorted(state["observations"], key=lambda o: o["attempt"]):
        if not feasible(observation, state):
            continue
        value = sign * observation["result"][item["name"]]
        if best is None or value > best:
            best, count = value, count + 1
    return count


def attempts_since_improvement(state):
    """Attempts since the attempt that produced the current best feasible value."""
    best = best_observation(state)
    if best is None:
        return state["attempts"]
    return state["attempts"] - best["attempt"]


def observed_target_twice(state):
    if len(state["observations"]) < 2:
        return False
    first, second = state["observations"][-2:]
    return (first["point"] == second["point"] and first["regime"] == second["regime"]
            and all(reaches_target(o, state) for o in (first, second)))


def resumable_auth_rejection(store, state):
    """Recognize a recorded 401 without erasing its cost, request or evidence."""
    if state["status"] != "provider_error" or state["config"]["planner"] != "auto":
        return False
    from .providers.errors import recorded_auth_rejection
    termination = next((e for e in reversed(store.events()) if e["type"] == "termination"), {})
    request_id = termination.get("model_call_id")
    if not request_id:
        return False
    row = store.connection.execute("SELECT status,note FROM model_requests WHERE id=?", (request_id,)).fetchone()
    if not row or not recorded_auth_rejection(*row):
        return False
    columns = {r[1] for r in store.connection.execute("PRAGMA table_info(model_requests)")}
    attempt_column = "COALESCE(experiment_attempt,attempt)" if "experiment_attempt" in columns else "attempt"
    cached = store.connection.execute("SELECT 1 FROM model_requests WHERE " + attempt_column + "=? AND status='succeeded'",
                                      (state["attempts"] + 1,)).fetchone()
    return bool(cached) or state["model_calls"] < state["config"]["max_model_calls"]


def resumable_response_rejection(store, state):
    """Allow one correction of a completed, metered invalid decision, not an unknown outcome."""
    if state["status"] != "provider_error" or state["config"]["planner"] != "auto":
        return False
    termination = next((e for e in reversed(store.events()) if e["type"] == "termination"), {})
    columns = {r[1] for r in store.connection.execute("PRAGMA table_info(model_requests)")}
    attempt_column = "COALESCE(experiment_attempt,attempt)" if "experiment_attempt" in columns else "attempt"
    rows = store.connection.execute("SELECT id,status,prompt_tokens,completion_tokens FROM model_requests WHERE "
                                    + attempt_column + "=?", (state["attempts"] + 1,)).fetchall()
    rejected = [r for r in rows if r[1] == "response_rejected"]
    if (len(rejected) != 1 or rejected[0][0] != termination.get("model_call_id")
            or rejected[0][2] is None or rejected[0][3] is None):
        return False
    return any(r[1] == "succeeded" for r in rows) or state["model_calls"] < state["config"]["max_model_calls"]


def advance(store, steps, planner=None, benchmark=None, allow_paid=False):
    if steps < 1:
        raise ValueError("Steps must be positive.")
    state = store.load()
    config = state["config"]
    recovering_auth = resumable_auth_rejection(store, state)
    recovering_response = resumable_response_rejection(store, state)
    recovering = recovering_auth or recovering_response
    if recovering and not (allow_paid or getattr(planner, "allow_paid", False)):
        raise ValueError("Continuing after a rejected provider request requires --allow-paid; no request was sent.")
    if state["status"] in ("budget_exhausted", "target_observed_twice", "planner_exhausted", "plateau_reached",
                           "model_budget_exhausted", "provider_error", "model_stopped") and not recovering:
        return state
    native = scientific(state)
    planner = planner or get_planner(config["planner"], config.get("benchmark", "synthetic"), store=store, allow_paid=allow_paid)
    if benchmark is None:
        if native:
            from .science.snar import SnarBenchmark
            benchmark = SnarBenchmark(config["noise_level_percent"], config["max_e_factor"])
            if benchmark.domain() != state["domain"]:
                raise ValueError("The installed scientific domain differs from this run; use its original adapter version.")
        else:
            benchmark = SyntheticProcess(fail_on_attempt=OUTAGE_ATTEMPT if config["scenario"] == "recovery" else 0)
    if native:
        check_constraints(state["domain"], state["constraints"])
    for _ in range(steps):
        expected = state["attempts"]
        attempt = expected + 1
        if attempt > config["experiment_budget"]:
            break
        events = []
        if recovering:
            events.append({"type": "provider_recovery", "attempt": expected,
                           "reason": ("Continuing after recorded HTTP 401; denied provider excluded and its cost reservation retained."
                                      if recovering_auth else "One format correction after a metered invalid tool decision; original usage and limits retained.")})
            recovering = False
        constraint_applied = (TEMPERATURE_LIMIT in state["constraints"] if native else state["constraints"].get("max_control_a") == 0.6)
        if config["scenario"] == "recovery" and attempt == CONSTRAINT_ATTEMPT and not constraint_applied:
            if native:
                state["constraints"].append(copy.deepcopy(TEMPERATURE_LIMIT))
                check_constraints(state["domain"], state["constraints"])
            else:
                state["constraints"]["max_control_a"] = 0.6
            events.append({"type": "constraint_changed", "attempt": attempt,
                           "constraints": copy.deepcopy(state["constraints"]),
                           "reason": "Injected scenario: heater limited to 90 degC." if native else
                                     "Injected scenario: control_a availability is now limited to 0.6."})
        # Give planners a copy: they cannot mutate persisted evidence or budget.
        confirm = (native and config["stop_on_target"] and state["last_outcome"]
                   and state["last_outcome"]["status"] == "measurement"
                   and reaches_target(state["observations"][-1], state))
        if confirm:
            proposal = Proposal(dict(state["observations"][-1]["point"]),
                                "The target-reaching observation may be reproducible.",
                                "Engine requests a second reading; this is not a statistical significance test.", "repeat")
        else:
            try:
                proposal = planner.propose(copy.deepcopy(state))
            except (ModelBudgetExceeded, ProviderFailure, InvestigationStopped) as exc:
                events.extend(copy.deepcopy(getattr(planner, "routing_events", [])))
                store.refresh_model_usage(state)
                state["status"] = ("model_budget_exhausted" if isinstance(exc, ModelBudgetExceeded) else
                                   "model_stopped" if isinstance(exc, InvestigationStopped) else "provider_error")
                events.append({"type": "termination", "attempt": expected, "reason": state["status"],
                               "planner": planner.name, "details": str(exc),
                               "model_call_id": getattr(planner, "last_call_id", None)})
                if getattr(planner, "last_provider", None):
                    events[-1]["model_provider"] = copy.deepcopy(planner.last_provider)
                store.checkpoint(state, events, expected)
                return state
            except PlannerExhausted as exc:
                state["status"] = "planner_exhausted"
                events.append({"type": "termination", "attempt": expected, "reason": "planner_exhausted",
                               "planner": planner.name, "details": str(exc)})
                store.checkpoint(state, events, expected)
                return state
            store.refresh_model_usage(state)
            events.extend(copy.deepcopy(getattr(planner, "routing_events", [])))
        events.append({"type": "decision", "attempt": attempt,
                       "planner": "engine-target-confirmation" if confirm else planner.name,
                       "proposal": asdict(proposal), "constraints": copy.deepcopy(state["constraints"])})
        if not confirm and getattr(planner, "last_provider", None):
            events[-1]["model_provider"] = copy.deepcopy(planner.last_provider)
        if not confirm and getattr(planner, "last_call_id", None):
            events[-1]["model_call_id"] = planner.last_call_id
        error = action_error(proposal.point, state)
        if error:
            outcome = {"status": "proposal_rejected", "point": proposal.point, "reason": error}
            state["rejections"].append({"attempt": attempt, **outcome})
        else:
            measured = False
            try:
                if native and config["scenario"] == "recovery" and attempt == OUTAGE_ATTEMPT:
                    raise ExperimentFailure("Injected measurement outage; no measurement was produced.")
                result = benchmark.measure(proposal.point, attempt, config["seed"])
                measured = True
                invalid = envelope_error(result, state) if native else result_error(result, state)
                if invalid:
                    raise ExperimentFailure(invalid)
                payload = copy.deepcopy(result) if native else {"result": result}
                observation = {"attempt": attempt, "point": dict(proposal.point), **payload,
                               "regime": copy.deepcopy(state["constraints"]), "planner_kind": proposal.kind}
                state["observations"].append(observation)
                outcome = {"status": "measurement", **observation,
                           "feasible": feasible(observation, state)}
            except ExperimentFailure as exc:
                outcome = {"status": "experiment_error", "point": proposal.point, "reason": str(exc)}
                if measured:
                    outcome["invalid_raw_measurement"] = result
                state["failures"].append({"attempt": attempt, **outcome})
        events.append({"type": outcome["status"], "attempt": attempt, **outcome})
        state["last_outcome"] = outcome
        state["attempts"] = attempt
        state["status"] = "paused"
        if config["stop_on_target"] and observed_target_twice(state):
            state["status"] = "target_observed_twice"
        elif attempt == config["experiment_budget"]:
            state["status"] = "budget_exhausted"
        elif (config.get("plateau_patience") and best_observation(state) is not None
              and attempts_since_improvement(state) >= config["plateau_patience"]):
            state["status"] = "plateau_reached"
        if state["status"] in ("target_observed_twice", "budget_exhausted", "plateau_reached"):
            events.append({"type": "termination", "attempt": attempt, "reason": state["status"]})
        store.checkpoint(state, events, expected)
        if state["status"] != "paused":
            break
    return state


def report(state):
    best = best_observation(state)
    best_text = json.dumps(best, indent=2) if best else "No feasible measurement exists."
    description = ("This run uses a mechanistic SnAr simulator port with native units. "
                   "Results are simulated, not physical measurements." if scientific(state) else
                   "This run uses an invented synthetic smoke-test function, not a validated chemistry simulator.")
    item = objective(state)
    name = state["config"]["planner"]
    planner_kind = ("Automatic Muse provider routing; see decision provider/model records" if name == "auto" else
                    "Muse Spark via Meta Model API" if name == "meta" else
                    "Muse Spark Open via " + name.title() if name in ("baseten", "fireworks") else "local algorithm; no LLM")
    lines = ["# LabLoop experiment report", "", description, "",
             "- Status: " + state["status"],
             "- Attempts (including failures/rejections): " + str(state["attempts"]),
             "- Experiment budget: " + str(state["config"]["experiment_budget"]),
             "- Successful measurements: " + str(len(state["observations"])),
             "- Planner: " + state["config"]["planner"] + " (" + planner_kind + ")",
             "- Objective: " + item["name"] + " [" + item["unit"] + "]",
             "- Target: " + str(state["config"]["target"]),
             "- Model request attempts: " + str(state["model_calls"])
             + "; estimated committed cost: $" + format(state["model_cost_usd"], ".6f"),
             "- Verified improvements (new best feasible readings): " + str(verified_improvements(state)),
             "- Estimated model cost per verified improvement: " + (
                 "$" + format(state["model_cost_usd"] / verified_improvements(state), ".6f")
                 if verified_improvements(state) and state["model_cost_usd"] > 0 else "n/a"), "",
             "## Best measurement feasible under current constraints", "", "```json", best_text, "```", "",
             "Two target-reaching readings are a smoke-test stopping rule, not statistical confirmation, "
             "proof of an optimum, or evidence of physical-process performance. "
             "Historical results remain in memory when operating bounds change."]
    if scientific(state):
        lines.extend(["", "Scientific limits: solver agreement was tested at 38 points; domain-wide equivalence is unproven. "
                      "Upstream mid-run concentration clamping is not reproduced and its isolated effect is unmeasured. "
                      "The compass-search baseline uses single readings and can chase noise. This run establishes no LLM advantage."])
    if state["config"]["planner"] in ("baseten", "fireworks", "meta", "auto"):
        lines.extend(["", "Model costs use public base-model rate estimates, not confirmed provider invoices. "
                      "Uncertain requests retain their reservation. Limits are per run and are not a provider-enforced billing cap."])
    return "\n".join(lines) + "\n"


def export_run(store):
    state = store.load()
    files = {"state.json": json.dumps(state, indent=2, allow_nan=False) + "\n",
             "events.jsonl": "".join(json.dumps(e, allow_nan=False) + "\n" for e in store.events()),
             "report.md": report(state)}
    for name, body in files.items():
        target = store.run_dir / name
        temporary = target.with_suffix(target.suffix + ".tmp")
        temporary.write_text(body, encoding="utf-8")
        temporary.replace(target)
    return state
