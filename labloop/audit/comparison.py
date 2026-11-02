"""Frozen, budgeted Muse comparison with separate locked-candidate validation."""

import copy
import hashlib
import json
import platform
import statistics
import time
from datetime import datetime, timezone
from decimal import Decimal, InvalidOperation
from pathlib import Path

from ..dashboard import write_dashboard
from ..engine import RunConfig, advance, best_observation, export_run, new_state
from ..planners import get_planner
from ..providers.fireworks import FireworksPlanner
from ..providers.pool import AutoPlanner, provider_metadata
from ..science.snar import SnarBenchmark
from ..storage import RunStore
from .protocol import LockedCandidate, digest, replication_metrics, source_hashes
from .review import decision_path

POLICIES = ["random", "compass-search", "fireworks"]
CASES = [
    {"id": "clean-noise2", "scenario": "clean", "noise": 2.0, "target": 6000.0, "validation_attempts": 5, "performance_case": True},
    {"id": "recovery-noise2", "scenario": "recovery", "noise": 2.0, "target": 6000.0, "validation_attempts": 5, "performance_case": True},
    {"id": "unattainable-noise0", "scenario": "unattainable", "noise": 0.0, "target": 13000.0, "validation_attempts": 1, "performance_case": False},
]


def utc_now():
    return datetime.now(timezone.utc).isoformat()


def stream_seed(seed, case_id, purpose):
    # Keep the simulator's derived noise_seed exactly representable in JSON/JS.
    return int(hashlib.sha256(("labloop.e03:" + purpose + ":" + case_id + ":" + str(seed)).encode()).hexdigest()[:8], 16)


class StreamBenchmark(SnarBenchmark):
    def __init__(self, noise, seed, case_id, purpose):
        super().__init__(noise, 20.0)
        self.seed = stream_seed(seed, case_id, purpose)
        self.base_seed = seed
        self.purpose, self.calls = purpose, 0

    def measure(self, point, attempt, seed):
        self.calls += 1
        result = super().measure(point, attempt, self.seed)
        result["provenance"]["evaluation_noise_stream"] = self.purpose
        result["provenance"]["evaluation_stream_seed"] = self.seed
        result["provenance"]["evaluation_base_seed"] = self.base_seed
        return result


def make_plan(seeds=None, search_budget=12, max_total_usd="12.00", max_total_model_calls=None):
    seeds = list(range(56000, 56003)) if seeds is None else list(seeds)
    if (not seeds or len(seeds) != len(set(seeds)) or any(type(s) is not int for s in seeds)
            or any(0 <= s <= 11 or 1000 <= s <= 1004 or 2000 <= s <= 2004 or 41000 <= s <= 41009
                   or 43000 <= s <= 44000 or 53000 <= s <= 53002 or 54000 <= s <= 54002 or 55000 <= s <= 55002 for s in seeds)):
        raise ValueError("Choose distinct fresh seed blocks, separate from known development/E02 cases.")
    if type(search_budget) is not int or not 8 <= search_budget <= 30:
        raise ValueError("Use 8 to 30 search attempts per policy.")
    try:
        ceiling = Decimal(str(max_total_usd))
    except InvalidOperation:
        raise ValueError("Invalid comparison estimate ceiling.") from None
    if not ceiling.is_finite() or not 0 < ceiling <= 12:
        raise ValueError("Comparison estimate ceiling must be positive and at most $12.")
    maximum_calls = 2 * search_budget * len(CASES) * len(seeds)
    total_calls = maximum_calls if max_total_model_calls is None else max_total_model_calls
    if type(total_calls) is not int or not 1 <= total_calls <= maximum_calls:
        raise ValueError("Invalid total study request cap.")
    streams = [stream_seed(s, case["id"], purpose) for s in seeds for case in CASES for purpose in ("search", "validation")]
    if len(streams) != len(set(streams)):
        raise ValueError("Noise stream seed collision; choose new seed blocks before execution.")
    body = {"schema": "labloop.model-comparison/2", "created_at_utc": utc_now(), "python": platform.python_version(),
        "source_sha256": source_hashes(), "policies": list(POLICIES), "cases": copy.deepcopy(CASES), "seeds": seeds,
        "search_attempt_budget": search_budget, "max_e_factor": 20.0, "early_target_stopping": False,
        "model_provider": provider_metadata(FireworksPlanner()), "max_output_tokens": 4096,
        "model_reasoning_effort": FireworksPlanner.reasoning_effort,
        "transient_retry_limit": 2,
        "max_prompt_bytes": 24000, "max_model_calls_per_campaign": 2 * search_budget,
        "model_budget_usd_per_campaign": "1.50", "max_total_model_usd": str(ceiling),
        "max_total_model_calls": total_calls,
        "selection": "Select best currently feasible observed STY after search; lock point before validation.",
        "validation": "Separate local validation journal; inherited final constraints, no model decisions. Search/validation use SHA256 purpose/case/seed-separated noise streams, paired across policies.",
        "noise_stream_seed_rule": "First 8 hex digits of SHA256(labloop.e03:purpose:case_id:base_seed); stream and base seeds retained in provenance.",
        "primary_metric": "Mean locked-candidate validation STY if search is complete and all allocated validation readings are feasible; otherwise explicit score zero. Raw readings/means retained.",
        "interpretation": "Three paired seed blocks by default; descriptive development-scale comparison, no statistical superiority claim. Noiseless validation is a determinism check; unattainable case checks honest stopping only.",
        "request_accounting": "Failed/repaired requests count; maximum one format correction and two explicitly authorized HTTP429/503 retries per experiment. Every unknown retains its full reservation. Other unknown outcomes stop. All call/cost caps apply.",
        "diagnostics": "One noiseless reference lookup after validation per selected candidate, outside search/validation quotas and never exposed to planners."}
    return {**body, "plan_sha256": digest(body)}


def validate_plan(plan):
    if digest({k: v for k, v in plan.items() if k != "plan_sha256"}) != plan.get("plan_sha256"):
        raise ValueError("Comparison plan changed after freezing.")
    if plan.get("schema") != "labloop.model-comparison/2" or plan.get("policies") != POLICIES or plan.get("cases") != CASES:
        raise ValueError("Unsupported comparison conditions.")
    expected = make_plan(plan["seeds"], plan["search_attempt_budget"], plan["max_total_model_usd"], plan["max_total_model_calls"])
    if any(plan.get(k) != v for k, v in expected.items() if k not in ("created_at_utc", "plan_sha256", "source_sha256")):
        raise ValueError("Comparison settings differ from the supported frozen protocol.")
    if plan["source_sha256"] != source_hashes():
        raise ValueError("Runtime changed since comparison freeze; prepare a new plan before examining outcomes.")


def freeze_plan(output, seeds=None, max_total_usd="12.00", max_total_model_calls=None):
    plan = make_plan(seeds, max_total_usd=max_total_usd, max_total_model_calls=max_total_model_calls)
    path = Path(output)
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("x") as handle:
        handle.write(json.dumps(plan, indent=2, allow_nan=False) + "\n")
    return plan


def run_campaign(plan, case, policy, seed, folder, remaining_usd, planner_factory=None, remaining_calls=None):
    folder = Path(folder)
    row = {"case": case["id"], "policy": policy, "seed": seed, "performance_case": case["performance_case"],
        "started_at_utc": utc_now(), "search_budget": plan["search_attempt_budget"],
        "validation_budget": case["validation_attempts"], "search_attempts": 0, "validation_attempts": 0,
        "search_complete": False, "status": "not_started", "error": None, "candidate": None,
        "measurements": 0, "failures": 0, "rejections": 0, "search_simulator_calls": 0,
        "validation_simulator_calls": 0, "diagnostic_simulator_calls": 0,
        "model_calls": 0, "model_cost_usd": "0", "uncertain_requests": 0,
        "decision_path_sha256": None, "evidence_sha256": None, "penalized_score": 0.0,
        "validation_mean_sty": None, "validation_mean_e_factor": None, "validation_stdev_sty": None,
        "selected_minus_noiseless": None, "validation_mean_minus_noiseless": None,
        "all_validation_feasible": False, "all_validation_reach_target": False,
        "search_run": str(folder / "search"), "validation_run": None}
    started = time.perf_counter()
    search = StreamBenchmark(case["noise"], seed, case["id"], "search")
    validation = StreamBenchmark(case["noise"], seed, case["id"], "validation")
    try:
        paid = policy == "fireworks"
        ceiling = min(Decimal(plan["model_budget_usd_per_campaign"]), Decimal(str(remaining_usd)))
        call_limit = plan["max_model_calls_per_campaign"] if remaining_calls is None else min(plan["max_model_calls_per_campaign"], remaining_calls)
        if paid and (ceiling <= 0 or call_limit <= 0):
            row["status"] = "study_budget_exhausted"
            return row
        config = RunConfig(benchmark="snar", planner="auto" if paid else policy, scenario=case["scenario"],
            seed=seed, target=case["target"], noise_level_percent=case["noise"], experiment_budget=plan["search_attempt_budget"],
            stop_on_target=False, max_e_factor=20, model_budget_usd=float(ceiling) if paid else 0,
            max_model_calls=call_limit if paid else plan["max_model_calls_per_campaign"], max_output_tokens=plan["max_output_tokens"],
            transient_retry_limit=plan["transient_retry_limit"] if paid else 0,
            max_prompt_bytes=plan["max_prompt_bytes"])
        with RunStore(folder / "search") as store:
            store.initialize(new_state(config))
            if planner_factory:
                planner = planner_factory(policy, store)
            elif paid:
                planner = AutoPlanner(store, True, planners={"fireworks": FireworksPlanner(store, True)})
            else:
                planner = get_planner(policy, "snar")
            state = advance(store, plan["search_attempt_budget"], planner=planner, benchmark=search, allow_paid=paid)
            export_run(store)
            write_dashboard(store.run_dir, store.run_dir / "dashboard.json")
            if paid:
                requests = store.connection.execute("SELECT provider,model,endpoint FROM model_requests").fetchall()
                expected = plan["model_provider"]
                if any(r != (expected["name"], expected["model"], expected["endpoint"]) for r in requests):
                    raise ValueError("A request differs from the pinned provider/model.")
            candidate = best_observation(state)
            usage = state.get("model_accounting", {})
            row.update(search_attempts=state["attempts"], search_complete=state["attempts"] == plan["search_attempt_budget"],
                status=state["status"], measurements=len(state["observations"]), failures=len(state["failures"]), rejections=len(state["rejections"]),
                model_calls=state["model_calls"], model_cost_usd=str(usage.get("estimated_committed_usd", "0")),
                uncertain_requests=usage.get("uncertain_requests", 0), decision_path_sha256=decision_path(state, plan["search_attempt_budget"]),
                evidence_sha256=digest({"observations": state["observations"], "failures": state["failures"], "rejections": state["rejections"]}))
            if candidate:
                row["candidate"] = copy.deepcopy(candidate["point"])
                row["selected_observed_sty"] = candidate["result"]["sty"]
                validation_config = RunConfig(benchmark="snar", planner="random", scenario="clean", seed=seed,
                    target=case["target"], noise_level_percent=case["noise"], experiment_budget=case["validation_attempts"], stop_on_target=False)
                validated = new_state(validation_config)
                validated["constraints"] = copy.deepcopy(state["constraints"])
                with RunStore(folder / "validation") as check:
                    check.initialize(validated)
                    validated = advance(check, case["validation_attempts"], LockedCandidate(candidate["point"]), validation)
                    export_run(check)
                metrics = replication_metrics(validated["observations"], validated, case["validation_attempts"])
                row.update(validation_run=str(folder / "validation"), validation_attempts=validated["attempts"],
                    validation_mean_sty=metrics["validation_mean_sty"], validation_mean_e_factor=metrics["validation_mean_e_factor"],
                    validation_stdev_sty=metrics["validation_stdev_sty"], all_validation_feasible=metrics["all_validation_readings_feasible"],
                    all_validation_reach_target=metrics["all_validation_readings_reach_target"])
                if row["search_complete"] and row["all_validation_feasible"]:
                    row["penalized_score"] = metrics["validation_mean_sty"]
                truth = SnarBenchmark(0).measure(candidate["point"], 1, 0)["result"]["sty"]
                row.update(diagnostic_simulator_calls=1, selected_minus_noiseless=candidate["result"]["sty"] - truth,
                           validation_mean_minus_noiseless=metrics["validation_mean_sty"] - truth)
    except Exception as exc:
        row.update(error=type(exc).__name__ + ": campaign incomplete; inspect its sanitized local evidence.", penalized_score=0.0)
        if (folder / "search/memory.sqlite3").is_file():
            with RunStore(folder / "search", read_only=True) as store:
                state = store.load()
            row.update(search_attempts=state["attempts"], model_calls=state["model_calls"],
                       model_cost_usd=state.get("model_accounting", {}).get("estimated_committed_usd", "0"),
                       uncertain_requests=state.get("model_accounting", {}).get("uncertain_requests", 0),
                       measurements=len(state["observations"]), failures=len(state["failures"]), rejections=len(state["rejections"]))
    finally:
        row.update(search_simulator_calls=search.calls, validation_simulator_calls=validation.calls,
                   finished_at_utc=utc_now(), wall_seconds=time.perf_counter() - started)
    return row


def summarize(rows):
    out = []
    for case, policy in sorted({(r["case"], r["policy"]) for r in rows}):
        group = [r for r in rows if (r["case"], r["policy"]) == (case, policy)]
        raw = [r["validation_mean_sty"] for r in group if r["validation_mean_sty"] is not None]
        out.append({"case": case, "policy": policy, "campaigns": len(group),
            "raw_mean_sty_available_campaigns": statistics.mean(raw) if raw else None,
            "raw_mean_denominator": len(raw), "penalized_mean_score_all_campaigns": statistics.mean(r["penalized_score"] for r in group),
            "incomplete_or_infeasible_campaigns": sum(not(r["search_complete"] and r["all_validation_feasible"] and not r["error"]) for r in group),
            "distinct_decision_paths": len({r["decision_path_sha256"] for r in group if r["decision_path_sha256"]}),
            "distinct_evidence_records": len({r["evidence_sha256"] for r in group if r["evidence_sha256"]}),
            "model_requests": sum(r["model_calls"] for r in group),
            "model_cost_usd": str(sum((Decimal(r["model_cost_usd"]) for r in group), Decimal(0)))})
    return out


def run_study(plan_file, output, allow_paid=False, max_total_usd=None, planner_factory=None):
    # Authorization, source and protocol gates precede output creation or key access.
    raw_plan = Path(plan_file).read_bytes()
    plan = json.loads(raw_plan)
    validate_plan(plan)
    if not allow_paid or max_total_usd is None or Decimal(str(max_total_usd)) != Decimal(plan["max_total_model_usd"]):
        raise ValueError("Comparison requires --allow-paid and explicit --max-total-usd " + plan["max_total_model_usd"] + "; no keys read or model calls sent.")
    output = Path(output)
    if output.exists():
        raise ValueError("Use a new study directory; original evidence is preserved.")
    output.mkdir(parents=True)
    (output / "frozen-plan.json").write_bytes(raw_plan)
    started, rows = utc_now(), []
    with (output / "campaigns.jsonl").open("x") as ledger:
        for case in plan["cases"]:
            for seed in plan["seeds"]:
                for policy in plan["policies"]:
                    committed = sum((Decimal(r["model_cost_usd"]) for r in rows), Decimal(0))
                    folder = output / (case["id"] + "-" + policy + "-" + str(seed))
                    remaining_calls = plan["max_total_model_calls"] - sum(r["model_calls"] for r in rows)
                    row = run_campaign(plan, case, policy, seed, folder, Decimal(plan["max_total_model_usd"]) - committed, planner_factory, remaining_calls)
                    rows.append(row)
                    ledger.write(json.dumps(row, allow_nan=False) + "\n")
                    ledger.flush()
    result = {"schema": "labloop.model-comparison-result/1", "kind": "descriptive_simulator_comparison",
        "started_at_utc": started, "finished_at_utc": utc_now(), "plan_file_sha256": hashlib.sha256(raw_plan).hexdigest(),
        "plan_sha256": plan["plan_sha256"], "runtime_sources_unchanged": source_hashes() == plan["source_sha256"],
        "python": platform.python_version(), "model_provider": plan["model_provider"], "campaign_count": len(rows),
        "model_calls": sum(r["model_calls"] for r in rows),
        "estimated_model_cost_usd": str(sum((Decimal(r["model_cost_usd"]) for r in rows), Decimal(0))),
        "study_cost_ceiling_usd": plan["max_total_model_usd"], "is_invoice": False,
        "study_request_ceiling": plan["max_total_model_calls"],
        "diagnostic_calls_outside_experiment_quotas": sum(r["diagnostic_simulator_calls"] for r in rows),
        "summary": summarize(rows), "runs": rows,
        "limits": [plan["interpretation"], "All scores include declared zero penalties for incomplete/infeasible campaigns; raw means retain their own denominators.",
            "Simulator reference checks at 38 points are not full-domain or physical validation.",
            "No statistical significance, global optimum, physical result or universal LLM superiority is established."]}
    (output / "results.json").write_text(json.dumps(result, indent=2, allow_nan=False) + "\n")
    lines = ["# Muse comparison", "", "Descriptive simulator results; cost estimates are not invoices.", "",
             "| Case | Policy | Campaigns | Raw mean | Raw n | Penalized score | Incomplete/infeasible | Paths | Requests | Cost estimate |",
             "|---|---|---:|---:|---:|---:|---:|---:|---:|---:|"]
    for r in result["summary"]:
        raw = "n/a" if r["raw_mean_sty_available_campaigns"] is None else "%.2f" % r["raw_mean_sty_available_campaigns"]
        lines.append("| %s | %s | %d | %s | %d | %.2f | %d | %d | %d | $%s |" % (r["case"], r["policy"], r["campaigns"], raw,
            r["raw_mean_denominator"], r["penalized_mean_score_all_campaigns"], r["incomplete_or_infeasible_campaigns"],
            r["distinct_decision_paths"], r["model_requests"], r["model_cost_usd"]))
    lines.extend(["", *result["limits"], ""])
    (output / "report.md").write_text("\n".join(lines))
    return result
