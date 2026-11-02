"""Read-only, explicitly post-hoc interpretation of the archived E02 evidence."""

import hashlib
import json
import statistics
from datetime import datetime, timezone
from pathlib import Path

from ..science.snar import SnarBenchmark
from ..storage import RunStore
from .protocol import digest


def decision_path(state, search_budget):
    """Hash ordered actions/outcomes, excluding noisy readings and provenance."""
    entries = []
    for name in ("observations", "failures", "rejections"):
        entries.extend({"attempt": row["attempt"], "point": row["point"], "outcome": name}
                       for row in state[name] if row["attempt"] <= search_budget)
    return digest(sorted(entries, key=lambda row: row["attempt"]))


def review_study(project_root, results_file, plan_file):
    """No searches, planner calls or updates to original study artifacts."""
    root = Path(project_root).resolve()
    results_file, plan_file = Path(results_file), Path(plan_file)
    originals = {str(p): hashlib.sha256(p.read_bytes()).hexdigest() for p in (results_file, plan_file)}
    result = json.loads(results_file.read_text())
    plan = json.loads(plan_file.read_text())
    simulator = root / "labloop/science/snar.py"
    if hashlib.sha256(simulator.read_bytes()).hexdigest() != plan["source_sha256"]["labloop/science/snar.py"]:
        raise ValueError("Simulator differs from the archived study; do not silently recompute its reference values.")
    benchmark, truth_cache, rows, shared_noise = SnarBenchmark(0), {}, [], {}
    first_created = None
    for old in result["runs"]:
        folder = (root / old["run_directory"]).resolve()
        if root not in folder.parents:
            raise ValueError("A study run must be inside the project.")
        with RunStore(folder, read_only=True) as store:
            state = store.load()
        first_created = min(first_created or state["created_at"], state["created_at"])
        candidate = old["candidate"]
        key = digest(candidate)
        if key not in truth_cache:
            truth_cache[key] = benchmark.measure(candidate, 1, 0)["result"]["sty"]
        truth = truth_cache[key]
        row = {**old, "decision_only_path_sha256": decision_path(state, plan["search_attempt_budget"]),
               "noiseless_candidate_sty_posthoc": truth,
               "selected_minus_noiseless_posthoc": old["search_selected_observed_sty"] - truth,
               "validation_mean_minus_noiseless_posthoc": old["validation_mean_sty"] - truth}
        rows.append(row)
        if old["noise_level_percent"]:
            for observation in state["observations"]:
                if observation["attempt"] <= plan["search_attempt_budget"]:
                    continue
                noise_key = (old["seed"], observation["attempt"])
                factor = observation["result"]["sty"] / truth
                if noise_key in shared_noise and abs(shared_noise[noise_key] - factor) > 1e-10:
                    raise ValueError("Validation does not match the claimed common product-noise block.")
                shared_noise[noise_key] = factor
    summaries = []
    for case, policy in sorted({(r["case"], r["policy"]) for r in rows}):
        group = [r for r in rows if (r["case"], r["policy"]) == (case, policy)]
        summaries.append({"case": case, "policy": policy, "campaigns": len(group),
            "raw_validation_mean_sty": statistics.mean(r["validation_mean_sty"] for r in group),
            "penalized_mean_score": statistics.mean(r["penalized_validation_score"] for r in group),
            "penalized_campaigns": sum(not r["all_validation_readings_feasible"] or bool(r["error"]) for r in group),
            "distinct_decision_paths": len({r["decision_only_path_sha256"] for r in group}),
            "distinct_evidence_records": len({r["search_trajectory_sha256"] for r in group}),
            "mean_selected_minus_noiseless_posthoc": statistics.mean(r["selected_minus_noiseless_posthoc"] for r in group),
            "mean_validation_minus_noiseless_posthoc": statistics.mean(r["validation_mean_minus_noiseless_posthoc"] for r in group)})
    unchanged = all(hashlib.sha256(Path(p).read_bytes()).hexdigest() == value for p, value in originals.items())
    if not unchanged:
        raise ValueError("Original artifacts changed during the review.")
    return {"kind": "posthoc_review_integration_not_new_evaluation", "created_at_utc": datetime.now(timezone.utc).isoformat(),
        "original_artifact_sha256": originals, "original_artifacts_unchanged": unchanged,
        "original_campaigns": len(rows), "diagnostic_noiseless_simulator_calls_outside_original_study": len(truth_cache),
        "planner_or_paid_calls": 0, "shared_product_noise_draws": len(shared_noise),
        "shared_product_noise_mean": statistics.mean(shared_noise.values()) if shared_noise else None,
        "noiseless_identical_validation_campaigns": sum(not r["noise_level_percent"] and r["validation_stdev_sty"] == 0 for r in rows),
        "distinct_decision_paths_across_cases": {p: len({r["decision_only_path_sha256"] for r in rows if r["policy"] == p})
                                                 for p in sorted({r["policy"] for r in rows})},
        "plan_frozen_at_utc": plan["created_at_utc"], "first_campaign_created_at_utc": first_created,
        "summaries": summaries, "runs": rows,
        "limits": ["Post-hoc noiseless reference values are diagnostics, never planner evidence or independent replication.",
                   "The common noise block's realized positive mean is not proof of systematic estimator bias.",
                   "Historical timestamps cannot be reconstructed beyond the retained original records.",
                   "No LLM advantage, physical result, optimum or statistical significance established."]}


def write_review(project_root, results_file, plan_file, output):
    output = Path(output)
    if output.exists():
        raise ValueError("Use a new review directory; previous evidence is preserved.")
    reviewed = review_study(project_root, results_file, plan_file)
    output.mkdir(parents=True)
    (output / "results.json").write_text(json.dumps(reviewed, indent=2, allow_nan=False) + "\n")
    lines = ["# E02 post-hoc review integration", "", "This is an interpretation of historical artifacts, not a new search or performance study.", "",
             "| Case | Policy | Raw validation mean | Penalized score | Penalized campaigns | Decision paths | Evidence records |",
             "|---|---|---:|---:|---:|---:|---:|"]
    for row in reviewed["summaries"]:
        lines.append("| %s | %s | %.2f | %.2f | %d | %d | %d |" % (row["case"], row["policy"],
            row["raw_validation_mean_sty"], row["penalized_mean_score"], row["penalized_campaigns"],
            row["distinct_decision_paths"], row["distinct_evidence_records"]))
    lines.extend(["", "Distinct paths across cases: " + json.dumps(reviewed["distinct_decision_paths_across_cases"]),
                  "Shared product-noise draws: " + str(reviewed["shared_product_noise_draws"]),
                  "Original artifacts preserved: " + str(reviewed["original_artifacts_unchanged"]), "",
                  *reviewed["limits"], ""])
    (output / "report.md").write_text("\n".join(lines))
    return reviewed
