"""Named campaign presets: campaign budgets are goals, the ceiling is a wall.

The hackathon demo spent under $2 of a $100 credit because budgets, step
limits and spend caps were baked into the harness as small fixed values.
This module separates the two kinds of limit the rework document requires:

- SAFETY_CEILING_USD is the true ceiling a campaign may never cross. It is
  not a target and no preset may exceed it.
- Each preset's model_budget_usd / max_model_calls / experiment_budget are
  campaign budgets: what one run is deliberately trying to spend to learn.

Presets only build a RunConfig; paid planners still require the caller's
explicit --allow-paid opt-in, and the per-request UsageLedger accounting in
providers/budget.py still meters every model request. Nothing here spends
money by itself.
"""

import dataclasses
from decimal import Decimal

from .domains import objective
from .engine import RunConfig, attempts_since_improvement, best_observation, verified_improvements

# The hackathon credit ceiling. A campaign budget may approach it on purpose;
# it may never exceed it. This is a local planning constant, not a
# provider-enforced billing cap.
SAFETY_CEILING_USD = Decimal("100.00")

_PRESETS = {
    "demo-offline": {
        "description": "The README offline demo: local compass search, no model calls, 12 attempts.",
        "steps": 12,
        "config": {"benchmark": "snar", "planner": "compass-search", "scenario": "recovery",
                   "seed": 7, "experiment_budget": 12, "target": 6000.0, "stop_on_target": False,
                   "noise_level_percent": 0.0, "max_e_factor": 20.0,
                   "model_budget_usd": 0.0, "max_model_calls": 0},
    },
    "final-study": {
        "description": "The frozen final-comparison settings: Muse via auto routing, 12 attempts, "
                       "2% noise, bounded transient recovery, small per-campaign model budget.",
        "steps": 12,
        "config": {"benchmark": "snar", "planner": "auto", "scenario": "recovery",
                   "seed": 56000, "experiment_budget": 12, "target": 6000.0, "stop_on_target": False,
                   "noise_level_percent": 2.0, "max_e_factor": 20.0,
                   "model_budget_usd": 1.5, "max_model_calls": 24,
                   "max_output_tokens": 4096, "transient_retry_limit": 2},
    },
    "flagship-discovery": {
        "description": "Phase 2 discovery at scale: a long SnAr campaign on the clean scenario. "
                       "The planner is never handed an optimum; the target is only a floor to beat. "
                       "Runs the full experiment budget or stops on a 40-attempt plateau, and is "
                       "designed to spend a meaningful share of the credit ceiling. Paid: requires "
                       "--allow-paid and provider keys; run it in resumable steps.",
        "steps": 60,
        "config": {"benchmark": "snar", "planner": "auto", "scenario": "clean",
                   "seed": 97000, "experiment_budget": 300, "target": 6000.0, "stop_on_target": False,
                   "noise_level_percent": 2.0, "max_e_factor": 20.0,
                   "model_budget_usd": 60.0, "max_model_calls": 700,
                   "max_output_tokens": 4096, "transient_retry_limit": 2,
                   "plateau_patience": 40},
    },
}


def preset_names():
    return sorted(_PRESETS)


def describe_preset(name):
    preset = _get(name)
    return {"name": name, "description": preset["description"], "steps": preset["steps"],
            "config": dict(preset["config"])}


def build_config(name, **overrides):
    """Return (RunConfig, default_steps) for a preset, with explicit overrides applied."""
    preset = _get(name)
    values = dict(preset["config"])
    known = {field.name for field in dataclasses.fields(RunConfig)}
    unknown = sorted(set(overrides) - known)
    if unknown:
        raise ValueError("Not RunConfig setting(s): %s" % ", ".join(unknown))
    values.update(overrides)
    config = RunConfig(**values)
    config.validate()
    ceiling_check(config)
    return config, preset["steps"]


def ceiling_check(config):
    """Refuse any campaign whose model budget would cross the safety ceiling."""
    if Decimal(str(config.model_budget_usd)) > SAFETY_CEILING_USD:
        raise ValueError("Campaign model budget $%s exceeds the safety ceiling $%s. "
                         "Raise the ceiling deliberately in labloop/campaigns.py if that is intended."
                         % (config.model_budget_usd, SAFETY_CEILING_USD))


def _get(name):
    if name not in _PRESETS:
        raise ValueError("Unknown campaign preset %r. Available: %s" % (name, ", ".join(preset_names())))
    return _PRESETS[name]


def campaign_summary(state):
    """First-class budget accounting for one campaign state.

    Experiment count, measurements, model requests and estimated cost are
    reported together with verified improvements, so cost per verified
    improvement is visible instead of buried in run journals.
    """
    item = objective(state)
    best = best_observation(state)
    improvements = verified_improvements(state)
    cost = float(state.get("model_cost_usd", 0.0))
    return {
        "planner": state["config"]["planner"],
        "benchmark": state["benchmark"],
        "status": state["status"],
        "experiments_attempted": state["attempts"],
        "experiment_budget": state["config"]["experiment_budget"],
        "measurements": len(state["observations"]),
        "failures": len(state.get("failures", [])),
        "rejections": len(state.get("rejections", [])),
        "model_requests": state.get("model_calls", 0),
        "estimated_model_cost_usd": cost,
        "verified_improvements": improvements,
        "cost_per_verified_improvement_usd": (cost / improvements) if improvements and cost > 0 else None,
        "best_feasible_value": best["result"][item["name"]] if best else None,
        "best_feasible_attempt": best["attempt"] if best else None,
        "objective": item["name"],
        "objective_unit": item["unit"],
        "attempts_since_improvement": attempts_since_improvement(state),
    }
