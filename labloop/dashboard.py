"""Offline evidence snapshots for the separately implemented research dashboard."""

import copy
import json
from datetime import datetime, timezone
from pathlib import Path

from .domains import feasible, objective, scientific
from .engine import best_observation
from .providers.budget import usage_summary
from .storage import RunStore


SCHEMA = "labloop.dashboard/1"


def build_dashboard(run_dir):
    """Read one consistent SQLite snapshot; never advance a run or call a model."""
    with RunStore(run_dir, read_only=True) as store:
        store.connection.execute("BEGIN")
        state = store.load()
        events = store.events()
        usage = usage_summary(store.connection)
    observations = []
    for raw in state["observations"]:
        historical = {**state, "constraints": raw["regime"]}
        observations.append({**copy.deepcopy(raw),
                             "feasible_at_measurement": feasible(raw, historical),
                             "feasible_now": feasible(raw, state)})
    best = best_observation(state)
    item = objective(state)
    limitations = [
        "Selected observations are not proof of an optimum or a physical result.",
        "Two target-reaching readings are a smoke-test rule, not statistical confirmation.",
        "This export establishes no LLM advantage over numerical baselines.",
        "Model costs are estimates, not invoices or provider-enforced account limits.",
    ]
    if scientific(state):
        limitations.extend([
            "Solver agreement is checked at 38 points, not proven across the domain.",
            "Upstream mid-run concentration clamping is not copied; its isolated effect is unmeasured.",
            "The compass-search baseline compares single readings and can chase noise.",
        ])
    return {
        "schema": SCHEMA,
        "exported_at": datetime.now(timezone.utc).isoformat(),
        "campaign": {
            "name": Path(run_dir).name,
            "created_at": state["created_at"],
            "benchmark": state["benchmark"],
            "benchmark_kind": state["benchmark_kind"],
            "planner": state["config"]["planner"],
            "scenario": state["config"]["scenario"],
            "status": state["status"],
            "attempts": state["attempts"],
            "experiment_budget": state["config"]["experiment_budget"],
            "config": state["config"],
            "domain": state.get("domain"),
            "current_constraints": state["constraints"],
            "model_provider": state.get("model_provider"),
        },
        "summary": {
            "measurements": len(observations),
            "failures": len(state["failures"]),
            "rejections": len(state["rejections"]),
            "objective": item,
            "target": state["config"]["target"],
            "best_feasible_attempt": best["attempt"] if best else None,
            "best_feasible_value": best["result"][item["name"]] if best else None,
        },
        "evidence": {
            "kind": state["benchmark_kind"],
            "label": ("Mechanistic SnAr simulation; no physical measurements" if scientific(state) else
                      "Invented synthetic smoke test; no physical measurements"),
            "physical_measurements": False,
            "limitations": limitations,
        },
        "model_usage": {**usage, "is_invoice": False},
        "observations": observations,
        "failures": state["failures"],
        "rejections": state["rejections"],
        "events": events,
    }


def write_dashboard(run_dir, output):
    """Create a new JSON snapshot; preserve existing exports and run evidence."""
    destination = Path(output)
    if destination.suffix.lower() != ".json":
        raise ValueError("Dashboard export must have a .json extension.")
    payload = build_dashboard(run_dir)
    body = json.dumps(payload, indent=2, allow_nan=False) + "\n"
    destination.parent.mkdir(parents=True, exist_ok=True)
    with destination.open("x", encoding="utf-8") as handle:
        handle.write(body)
    return payload
