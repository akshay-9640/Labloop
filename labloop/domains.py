"""Engine-side validation for native scientific evidence and legacy synthetic runs."""

import math

from . import benchmarks
from .science.domain import control_bounds, validate_point, violation


def scientific(state):
    return state.get("schema_version") == 2


def objective(state):
    if not scientific(state):
        return {"name": "productivity", "unit": "dimensionless", "direction": "maximize"}
    domain = state["domain"]
    return next(item for item in domain["objectives"] if item["name"] == domain["primary_objective"])


def finite_number(value):
    return isinstance(value, (int, float)) and not isinstance(value, bool) and math.isfinite(value)


def check_constraints(domain, constraints):
    definitions = {item["name"]: item for item in domain["controls"] + domain["objectives"]}
    if not isinstance(constraints, list):
        raise ValueError("Scientific constraints must be a list.")
    for item in constraints:
        if (not isinstance(item, dict) or item.get("name") not in definitions
                or item.get("op") not in ("<=", ">=") or not finite_number(item.get("value"))):
            raise ValueError("Invalid scientific constraint.")
        if item.get("unit") != definitions[item["name"]]["unit"]:
            raise ValueError("Constraint unit does not match its native domain quantity.")
    control_bounds(domain, constraints)


def action_error(point, state):
    if scientific(state):
        return validate_point(point, state["domain"], state["constraints"])
    return benchmarks.validate_point(point, state["constraints"])


def result_error(result, state):
    if not scientific(state):
        return benchmarks.validate_measurement(result)
    names = {item["name"] for item in state["domain"]["objectives"]}
    if not isinstance(result, dict) or set(result) != names:
        return "Measurement must contain exactly the native domain objectives."
    if any(not finite_number(value) or value < 0 for value in result.values()):
        return "SnAr objectives must be finite nonnegative native values."
    return ""


def envelope_error(envelope, state):
    if not isinstance(envelope, dict) or set(envelope) != {"result", "result_kind", "flags", "provenance"}:
        return "Scientific measurement must have result, result_kind, flags, and provenance."
    error = result_error(envelope["result"], state)
    if error:
        return error
    if envelope["result_kind"] != state["domain"]["benchmark"]["kind"]:
        return "Measurement evidence kind differs from the run domain."
    if not isinstance(envelope["flags"], list) or any(not isinstance(flag, str) for flag in envelope["flags"]):
        return "Measurement flags must be a list of strings."
    provenance = envelope["provenance"]
    if not isinstance(provenance, dict):
        return "Scientific measurements require provenance."
    for key in ("upstream_project", "source_commit", "adapter_version"):
        if provenance.get(key) != state["domain"]["benchmark"].get(key):
            return "Measurement provenance differs from the run domain: " + key
    if provenance.get("noise_level_percent") != state["config"]["noise_level_percent"]:
        return "Measurement noise setting differs from the run configuration."
    if not isinstance(provenance.get("solver"), str) or not provenance["solver"]:
        return "Scientific measurements require a solver identifier."
    return ""


def feasible(observation, state):
    if not scientific(state):
        return benchmarks.feasible(observation, state["constraints"])
    return (not action_error(observation["point"], state)
            and not result_error(observation["result"], state)
            and violation(observation["result"], state["domain"], state["constraints"]) == 0)


def reaches_target(observation, state):
    if not feasible(observation, state):
        return False
    item = objective(state)
    value = observation["result"][item["name"]]
    return value >= state["config"]["target"] if item["direction"] == "maximize" else value <= state["config"]["target"]
