"""Local evaluation with frozen code/conditions and explicitly budgeted replication."""

import copy
import hashlib
import json
import platform
import statistics
import time
from datetime import datetime, timezone
from pathlib import Path

from ..domains import feasible, reaches_target
from ..engine import RunConfig, advance, best_observation, export_run, new_state
from ..planners import Proposal
from ..science.snar import SnarBenchmark
from ..storage import RunStore


PROJECT_ROOT = Path(__file__).resolve().parents[2]
POLICIES = ["random", "compass-search"]
CASES = [
    {"id": "clean-noise0", "scenario": "clean", "noise": 0.0, "target": 6000.0},
    {"id": "recovery-noise0", "scenario": "recovery", "noise": 0.0, "target": 6000.0},
    {"id": "unattainable-noise0", "scenario": "unattainable", "noise": 0.0, "target": 13000.0},
    {"id": "clean-noise2", "scenario": "clean", "noise": 2.0, "target": 6000.0},
    {"id": "recovery-noise2", "scenario": "recovery", "noise": 2.0, "target": 6000.0},
]


def digest(value):
    return hashlib.sha256(json.dumps(value, sort_keys=True, separators=(",", ":"), allow_nan=False).encode()).hexdigest()


def source_hashes():
    root = PROJECT_ROOT / "labloop"
    return {str(path.relative_to(PROJECT_ROOT)): hashlib.sha256(path.read_bytes()).hexdigest()
            for path in sorted(root.rglob("*.py")) if path.is_file() and not path.is_symlink()}


def make_plan(seeds=None, search_budget=30, validation_budget=5):
    seeds = list(range(41000, 41010)) if seeds is None else list(seeds)
    if not seeds or len(seeds) != len(set(seeds)) or any(type(seed) is not int for seed in seeds):
        raise ValueError("Evaluation seeds must be a nonempty list of unique integers.")
    used = set(range(12)) | set(range(1000, 1005)) | set(range(2000, 2005)) | {20261026}
    if any(seed in used for seed in seeds):
        raise ValueError("Choose evaluation seeds separate from known development cases.")
    if (type(search_budget) is not int or type(validation_budget) is not int
            or search_budget < 8 or validation_budget < 2 or search_budget + validation_budget > 10000):
        raise ValueError("Use >=8 search attempts and >=2 validation attempts, total <=10000.")
    body = {"schema": "labloop.internal-evaluation/1", "created_at_utc": datetime.now(timezone.utc).isoformat(),
            "review_status": "internal_validation; independent_peer_review_pending",
            "python": platform.python_version(), "seeds": seeds,
            "search_attempt_budget": search_budget, "validation_attempt_budget": validation_budget,
            "policies": list(POLICIES), "cases": copy.deepcopy(CASES), "max_e_factor": 20.0,
            "early_target_stopping": False,
            "selection": "Best currently feasible observed STY at the end of search; then lock that point.",
            "replication": "Use only the locked point on fresh attempt-index noise draws; no reselection.",
            "primary_metric": "Mean validation STY for an error-free campaign if every allocated validation attempt yields a feasible reading; otherwise score 0.",
            "score_note": "The zero is an explicit incomplete/infeasible-campaign penalty, never a fabricated measurement.",
            "secondary_metrics": ["raw validation means and standard deviation", "feasible validation fraction",
                                  "search observed target", "target reached in all validation readings",
                                  "failures/rejections", "attempts and actual simulator calls",
                                  "selected reading minus validation mean", "unique search trajectories"],
            "statistical_claim": "Descriptive results only; no p-value, superiority, LLM, or physical-process claim.",
            "pairing": "Policies use the same seed blocks and attempt-index noise draws; paired, not independent, comparisons.",
            "source_sha256": source_hashes()}
    return dict(body, plan_sha256=digest(body))


def validate_plan(plan):
    body = {key: value for key, value in plan.items() if key != "plan_sha256"}
    if digest(body) != plan.get("plan_sha256"):
        raise ValueError("Evaluation plan changed after freezing.")
    if plan.get("schema") != "labloop.internal-evaluation/1" or plan.get("policies") != POLICIES or plan.get("cases") != CASES:
        raise ValueError("Unsupported evaluation conditions or non-local policy.")
    # Validate structure independently of a newly generated timestamp/source digest.
    make_plan(plan["seeds"], plan["search_attempt_budget"], plan["validation_attempt_budget"])
    if plan.get("early_target_stopping") is not False or plan.get("max_e_factor") != 20.0:
        raise ValueError("Unsupported stopping/constraint settings.")
    if plan["source_sha256"] != source_hashes():
        raise ValueError("Runtime code differs from the frozen plan; do not silently reuse evaluation conditions.")
    if plan.get("python") != platform.python_version():
        raise ValueError("Python differs from the frozen evaluation environment.")


def freeze_plan(output):
    path = Path(output)
    plan = make_plan()
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("x", encoding="utf-8") as handle:
        handle.write(json.dumps(plan, indent=2, allow_nan=False) + "\n")
    return plan


class CountedBenchmark(SnarBenchmark):
    def __init__(self, noise_level_percent, max_e_factor):
        super().__init__(noise_level_percent, max_e_factor)
        self.calls = 0

    def measure(self, point, attempt, seed):
        self.calls += 1
        return super().measure(point, attempt, seed)


class LockedCandidate:
    name = "evaluation-locked-candidate-replication"

    def __init__(self, point):
        self.point = dict(point)

    def propose(self, state):
        return Proposal(dict(self.point), "Check a candidate on fresh readings.",
                        "Evaluation-only replication; the search candidate is locked and is never reselected.", "repeat")


def replication_metrics(observations, state, required):
    valid = [observation for observation in observations if feasible(observation, state)]
    complete = len(observations) == required
    all_feasible = complete and len(valid) == required
    sty = [observation["result"]["sty"] for observation in observations]
    waste = [observation["result"]["e_factor"] for observation in observations]
    mean_sty = statistics.mean(sty) if sty else None
    return {"validation_measurements": len(observations), "validation_complete": complete,
            "validation_feasible_fraction": len(valid) / required,
            "validation_mean_sty": mean_sty, "validation_mean_e_factor": statistics.mean(waste) if waste else None,
            "validation_stdev_sty": statistics.stdev(sty) if len(sty) > 1 else None,
            "all_validation_readings_feasible": all_feasible,
            "all_validation_readings_reach_target": all_feasible and all(reaches_target(o, state) for o in observations),
            "penalized_validation_score": mean_sty if all_feasible else 0.0}


def run_campaign(plan, case, policy, seed, run_dir, benchmark_factory=CountedBenchmark):
    search_budget, validation_budget = plan["search_attempt_budget"], plan["validation_attempt_budget"]
    row = {"case": case["id"], "policy": policy, "seed": seed, "target": case["target"],
           "noise_level_percent": case["noise"], "search_attempts": 0, "validation_attempts": 0,
           "attempts_used": 0, "simulator_calls": 0, "search_target_observed": False,
           "search_selected_observed_sty": None, "candidate": None, "search_trajectory_sha256": None,
           "status": "not_started", "error": None, "failures": 0, "rejections": 0,
           "validation_complete": False, "penalized_validation_score": 0.0,
           "validation_measurements": 0, "validation_feasible_fraction": 0.0,
           "validation_mean_sty": None, "validation_mean_e_factor": None, "validation_stdev_sty": None,
           "all_validation_readings_feasible": False, "all_validation_readings_reach_target": False,
           "selected_reading_minus_validation_mean": None, "run_directory": str(run_dir)}
    benchmark = None
    started = time.perf_counter()
    try:
        benchmark = benchmark_factory(case["noise"], plan["max_e_factor"])
        config = RunConfig(seed=seed, experiment_budget=search_budget + validation_budget, target=case["target"],
                           planner=policy, scenario=case["scenario"], stop_on_target=False, benchmark="snar",
                           noise_level_percent=case["noise"], max_e_factor=plan["max_e_factor"])
        with RunStore(run_dir) as store:
            store.initialize(new_state(config))
            state = advance(store, search_budget, benchmark=benchmark)
            search_attempts = state["attempts"]
            candidate = best_observation(state)
            row.update(search_attempts=search_attempts, search_target_observed=bool(candidate and reaches_target(candidate, state)),
                       search_trajectory_sha256=digest({"observations": state["observations"], "failures": state["failures"],
                                                        "rejections": state["rejections"]}))
            if candidate:
                row["candidate"] = dict(candidate["point"])
                row["search_selected_observed_sty"] = candidate["result"]["sty"]
                # This is the only post-search execution path: no direct simulator lookups.
                state = advance(store, validation_budget, LockedCandidate(candidate["point"]), benchmark)
            validation = [o for o in state["observations"] if o["attempt"] > search_attempts]
            row.update(replication_metrics(validation, state, validation_budget))
            row.update(validation_attempts=state["attempts"] - search_attempts, attempts_used=state["attempts"],
                       failures=len(state["failures"]), rejections=len(state["rejections"]),
                       status=state["status"] if candidate else "no_feasible_search_candidate")
            row["selected_reading_minus_validation_mean"] = (
                row["search_selected_observed_sty"] - row["validation_mean_sty"]
                if row["validation_mean_sty"] is not None and candidate else None)
            export_run(store)
    except Exception as exc:
        # Retain the row and partial SQLite evidence. One failed campaign is never dropped.
        row.update(status="evaluation_error", error=type(exc).__name__ + ": " + str(exc), penalized_validation_score=0.0)
        try:
            with RunStore(run_dir) as store:
                partial = store.load()
                row.update(attempts_used=partial["attempts"], failures=len(partial["failures"]),
                           rejections=len(partial["rejections"]))
        except Exception:
            pass
    row.update(simulator_calls=getattr(benchmark, "calls", 0), wall_seconds=time.perf_counter() - started)
    return row


def summarize(rows):
    summaries = []
    for case in CASES:
        for policy in POLICIES:
            group = [row for row in rows if row["case"] == case["id"] and row["policy"] == policy]
            if not group:
                continue
            scores = [row["penalized_validation_score"] for row in group]
            summaries.append({"case": case["id"], "policy": policy, "campaigns": len(group),
                              "mean_penalized_validation_score": statistics.mean(scores),
                              "all_replications_feasible_campaigns": sum(row.get("all_validation_readings_feasible", False) for row in group),
                              "all_replications_reach_target_campaigns": sum(row["all_validation_readings_reach_target"] for row in group),
                              "evaluation_errors": sum(row["error"] is not None for row in group),
                              "unique_search_trajectories": len({row["search_trajectory_sha256"] for row in group if row["search_trajectory_sha256"]}),
                              "attempts_used": sum(row["attempts_used"] for row in group),
                              "simulator_calls": sum(row["simulator_calls"] for row in group)})
    return summaries


def run_study(plan, output):
    validate_plan(plan)
    output = Path(output)
    if output.exists() and any(output.iterdir()):
        raise ValueError("Evaluation output must be new or empty; previous evidence is preserved.")
    output.mkdir(parents=True, exist_ok=True)
    (output / "frozen-plan.json").write_text(json.dumps(plan, indent=2) + "\n", encoding="utf-8")
    rows = []
    ledger = output / "campaigns.jsonl"
    with ledger.open("x", encoding="utf-8") as handle:
        for case in plan["cases"]:
            for policy in plan["policies"]:
                for seed in plan["seeds"]:
                    row = run_campaign(plan, case, policy, seed, output / (case["id"] + "-" + policy + "-" + str(seed)))
                    rows.append(row)
                    handle.write(json.dumps(row, allow_nan=False) + "\n")
                    handle.flush()
    unchanged = plan["source_sha256"] == source_hashes()
    result = {"kind": "internal_predeclared_evaluation", "plan_sha256": plan["plan_sha256"],
              "review_status": "Independent peer review pending; implemented by the engine integrator.",
              "runtime_sources_unchanged": unchanged, "campaign_count": len(rows),
              "allocated_attempts": len(rows) * (plan["search_attempt_budget"] + plan["validation_attempt_budget"]),
              "attempts_used": sum(row["attempts_used"] for row in rows),
              "simulator_calls": sum(row["simulator_calls"] for row in rows),
              "paid_model_calls": 0, "campaign_errors": sum(row["error"] is not None for row in rows),
              "primary_metric": plan["primary_metric"], "summary": summarize(rows), "runs": rows,
              "limitations": ["Only local random/compass policies are compared; no LLM benefit is tested.",
                              "Code, conditions and fresh seeds were frozen before these evaluation runs, but review is internal.",
                              "Strict all-replications feasibility is a predeclared scoring rule, not statistical proof.",
                              "Noiseless duplicate trajectories are not independent stochastic evidence.",
                              "The simulator is reference-checked at 38 points; clamping differences and global equivalence remain unresolved."]}
    (output / "results.json").write_text(json.dumps(result, indent=2, allow_nan=False) + "\n", encoding="utf-8")
    lines = ["# LabLoop internal evaluation", "", result["review_status"], "",
             "Plan SHA-256: " + plan["plan_sha256"], "",
             "Search/validation quotas per campaign: %d / %d attempts." % (plan["search_attempt_budget"], plan["validation_attempt_budget"]),
             "The primary score is a declared penalty score, not a replacement measurement.", "",
             "| Case | Policy | Campaigns | Mean score | Fully feasible replications | Unique search paths |",
             "|---|---|---:|---:|---:|---:|"]
    for item in result["summary"]:
        lines.append("| %s | %s | %d | %.2f | %d | %d |" % (item["case"], item["policy"], item["campaigns"],
                     item["mean_penalized_validation_score"], item["all_replications_feasible_campaigns"], item["unique_search_trajectories"]))
    lines.extend(["", "No statistical superiority, LLM advantage, physical result, or global optimum is established.", ""])
    (output / "report.md").write_text("\n".join(lines), encoding="utf-8")
    return result
