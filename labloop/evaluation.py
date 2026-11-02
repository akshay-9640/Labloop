"""Integration comparisons, separate from Mistral's independent E02 evaluation.

Both local policies receive identical experiment budgets and scenario rules.
Target stopping is disabled for a fixed-budget comparison.
SnAr compares the named compass-search baseline with uniform random search.
Single noisy readings can bias selection; this does not establish LLM benefit.
"""

import json
import statistics
from pathlib import Path

from .engine import RunConfig, advance, best_observation, export_run, new_state
from .domains import objective
from .storage import RunStore


def evaluate(output_dir, seeds=5, budget=20, benchmark="synthetic", seed_start=0, noise=0.0):
    if seeds < 1 or seeds > 1000:
        raise ValueError("Seed count must be between 1 and 1000.")
    policies = ("random", "compass-search") if benchmark == "snar" else ("random", "local-adaptive")
    scenarios = ("clean", "recovery", "unattainable") if benchmark == "snar" and noise == 0 else ("clean", "recovery")
    RunConfig(experiment_budget=budget, benchmark=benchmark, planner=policies[-1], noise_level_percent=noise).validate()
    output = Path(output_dir)
    if output.exists() and any(output.iterdir()):
        raise ValueError("Evaluation directory must be new or empty; previous results are preserved.")
    output.mkdir(parents=True, exist_ok=True)
    rows = []
    for scenario in scenarios:
        for policy in policies:
            for seed in range(seed_start, seed_start + seeds):
                config = RunConfig(seed=seed, experiment_budget=budget, planner=policy,
                                   scenario=scenario, stop_on_target=False, benchmark=benchmark,
                                   target=13000.0 if scenario == "unattainable" else 6000.0 if benchmark == "snar" else 0.82,
                                   noise_level_percent=noise)
                with RunStore(output / (scenario + "-" + policy + "-" + str(seed))) as store:
                    store.initialize(new_state(config))
                    state = advance(store, budget)
                    export_run(store)
                    best = best_observation(state)
                    item = objective(state)
                    events = store.events()
                    rows.append({"scenario": scenario, "planner": policy, "seed": seed,
                                 "attempts": state["attempts"], "measurements": len(state["observations"]),
                                 "experiment_errors": sum(e["type"] == "experiment_error" for e in events),
                                 "rejections": sum(e["type"] == "proposal_rejected" for e in events),
                                 "status": state["status"], "target": state["config"]["target"],
                                 "objective": item,
                                 "best_feasible_objective": best["result"][item["name"]] if best else None})
                    if benchmark == "synthetic":
                        rows[-1]["best_feasible_productivity"] = rows[-1]["best_feasible_objective"]
    summary = []
    for scenario in scenarios:
        for policy in policies:
            group = [r for r in rows if r["scenario"] == scenario and r["planner"] == policy]
            scores = [r["best_feasible_objective"] for r in group if r["best_feasible_objective"] is not None]
            summary.append({"scenario": scenario, "planner": policy, "runs": len(group),
                            "runs_without_feasible_measurement": len(group) - len(scores),
                            "objective": group[0]["objective"],
                            "mean_best_feasible_objective": statistics.mean(scores) if scores else None,
                            "stdev_best_feasible_objective": statistics.stdev(scores) if len(scores) > 1 else None})
            if benchmark == "synthetic":
                summary[-1]["mean_best_feasible_productivity"] = summary[-1]["mean_best_feasible_objective"]
                summary[-1]["stdev_best_feasible_productivity"] = summary[-1]["stdev_best_feasible_objective"]
    result = {"benchmark": "summit.snar" if benchmark == "snar" else "synthetic-process-v1",
              "experiment_budget_per_run": budget, "seed_start": seed_start, "noise_level_percent": noise,
              "paid_model_calls": 0, "scope": "Engineering integration comparison; independent E02 evaluation is pending.",
              "limitations": ["Only the explicitly named local policies are compared; no LLM is connected.",
                              "Compass search uses single readings and can chase noise; reported maxima are observed values.",
                              "Scientific solver agreement was checked at 38 points, not proven over the entire domain.",
                              "No conclusions about physical chemistry or LLM advantage can be drawn."],
              "summary": summary, "runs": rows}
    (output / "summary.json").write_text(json.dumps(result, indent=2, allow_nan=False) + "\n", encoding="utf-8")
    return result
