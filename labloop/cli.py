import argparse
import json
import sqlite3
import sys
from pathlib import Path

from .campaigns import campaign_summary, preset_names
from .context import build_packet
from .engine import RunConfig, advance, export_run, new_state
from .domains import objective
from .evaluation import evaluate
from .handoff import create_bundle
from .storage import RunStore


def existing_store(path):
    if not (Path(path) / "memory.sqlite3").is_file():
        raise ValueError("Run does not exist. Start it with the run command first.")
    return RunStore(path)


def show_state(state, events=()):
    print("Benchmark: " + state["benchmark"] + " (" + state["benchmark_kind"] + ")")
    name = state["config"]["planner"]
    print("Planner: " + name + (" (automatic Muse provider routing)" if name == "auto" else
          " (Muse via " + name.title() + ")" if name in ("baseten", "fireworks", "meta") else " (local; no LLM)"))
    print("Status: " + state["status"])
    print("Attempts: " + str(state["attempts"]) + "/" + str(state["config"]["experiment_budget"]))
    print("Measurements: " + str(len(state["observations"])))
    item = objective(state)
    print("Target: " + str(state["config"]["target"]) + " " + item["unit"])
    print("Model request attempts: " + str(state["model_calls"]) + "; estimated committed cost: $" + format(state["model_cost_usd"], ".6f"))
    summary = campaign_summary(state)
    print("Verified improvements: " + str(summary["verified_improvements"])
          + "; estimated cost per verified improvement: "
          + ("$" + format(summary["cost_per_verified_improvement_usd"], ".6f")
             if summary["cost_per_verified_improvement_usd"] is not None else "n/a"))
    if state["status"] in ("provider_error", "model_budget_exhausted"):
        termination = next((e for e in reversed(events) if e["type"] == "termination"), {})
        if termination.get("details"):
            print("Stop reason: " + termination["details"])
        if state["status"] == "provider_error" and termination.get("model_provider"):
            print("Provider: " + termination["model_provider"]["name"] + "; model: " + termination["model_provider"]["model"])


def main(argv=None):
    parser = argparse.ArgumentParser(description="LabLoop: bounded experiments and portable project memory")
    commands = parser.add_subparsers(dest="command", required=True)
    run = commands.add_parser("run", help="Start a bounded experimental campaign")
    run.add_argument("--run-dir", required=True)
    run.add_argument("--preset", choices=preset_names(),
                     help="Named campaign preset (see the campaigns command); explicit flags below override it")
    run.add_argument("--steps", type=int, help="Attempt at most this many additional experiments (default 8, or the preset's steps)")
    run.add_argument("--budget", type=int, help="Lifetime attempt limit, including failures and rejections (default 20)")
    run.add_argument("--seed", type=int)
    run.add_argument("--benchmark", choices=["synthetic", "snar"], default="synthetic")
    run.add_argument("--target", type=float, help="Native objective target; defaults: synthetic 0.82, SnAr 6000, unattainable 13000")
    run.add_argument("--max-waste", type=float)
    run.add_argument("--planner", choices=["local-adaptive", "random", "compass-search", "baseten", "fireworks", "meta", "auto"])
    run.add_argument("--scenario", choices=["clean", "recovery", "unattainable"])
    run.add_argument("--noise", type=float, help="SnAr concentration noise, in percent")
    run.add_argument("--max-e-factor", type=float, help="SnAr waste limit in kg/kg")
    run.add_argument("--fixed-budget", action="store_true", help="Do not stop after two target-reaching readings")
    run.add_argument("--allow-paid", action="store_true", help="Explicitly allow paid model requests on this invocation")
    run.add_argument("--model-budget-usd", type=float, help="Explicit per-run estimated model cost ceiling")
    run.add_argument("--max-model-calls", type=int)
    run.add_argument("--max-output-tokens", type=int, help="Includes reasoning tokens")
    run.add_argument("--max-prompt-bytes", type=int)
    run.add_argument("--transient-retries", type=int, help="Explicit auto-planner HTTP429/503 retries per experiment (0-2); full reservations retained")
    run.add_argument("--plateau-patience", type=int,
                     help="Stop after this many attempts without a new best feasible reading (default: off)")
    campaigns = commands.add_parser("campaigns", help="List named campaign presets, their budgets and the safety ceiling")
    curve = commands.add_parser("learning-curve", help="Render a best-so-far learning curve (SVG) from campaign logs; no model calls")
    curve.add_argument("--series", action="append", required=True,
                       help="LABEL=PATH for a run directory, state.json or dashboard snapshot; repeat per series")
    curve.add_argument("--output", required=True, help="New .svg file to write")
    curve.add_argument("--data-output", help="Also write the curve points and provenance as JSON")
    curve.add_argument("--title", default="LabLoop learning curve (simulated SnAr)")
    curve.add_argument("--caption", default="")
    resume = commands.add_parser("resume", help="Continue from the last committed experiment")
    resume.add_argument("--run-dir", required=True)
    resume.add_argument("--steps", type=int, default=20)
    resume.add_argument("--allow-paid", action="store_true", help="Required again to resume paid model planning")
    status = commands.add_parser("status", help="Show state and regenerate readable exports")
    status.add_argument("--run-dir", required=True)
    dashboard = commands.add_parser("export-dashboard", help="Export a read-only dashboard snapshot; no model calls")
    dashboard.add_argument("--run-dir", required=True)
    dashboard.add_argument("--output", required=True, help="New .json file; existing files are preserved")
    viewer = commands.add_parser("dashboard", help="View an existing campaign locally; no model calls or execution controls")
    viewer.add_argument("--run-dir", required=True)
    viewer.add_argument("--port", type=int, default=8000)
    context = commands.add_parser("context", help="Generate a handoff packet for another LLM")
    context.add_argument("--run-dir", help="Optionally include a selected campaign summary")
    context.add_argument("--output", help="Write a file instead of printing")
    handoff = commands.add_parser("handoff", help="Bundle source, context, and a task for another model")
    handoff.add_argument("--target", choices=["claude", "mistral"], required=True)
    handoff.add_argument("--output", required=True, help="New .zip file to create")
    handoff.add_argument("--run-dir", help="Optionally include a selected campaign summary")
    evaluation = commands.add_parser("evaluate", help="Compare local policies under equal budgets")
    evaluation.add_argument("--output", required=True)
    evaluation.add_argument("--seeds", type=int, default=5)
    evaluation.add_argument("--budget", type=int, default=20)
    evaluation.add_argument("--benchmark", choices=["synthetic", "snar"], default="synthetic")
    evaluation.add_argument("--seed-start", type=int, default=0)
    evaluation.add_argument("--noise", type=float, default=0.0)
    audit_plan = commands.add_parser("audit-plan", help="Freeze a local internal evaluation protocol before running it")
    audit_plan.add_argument("--output", required=True)
    audit_run = commands.add_parser("audit-run", help="Run a frozen protocol with separately budgeted candidate replication")
    audit_run.add_argument("--plan", required=True)
    audit_run.add_argument("--output", required=True)
    compare_plan = commands.add_parser("compare-plan", help="Freeze the final Muse/baseline simulator comparison; no model calls")
    compare_plan.add_argument("--output", required=True)
    compare_plan.add_argument("--seed-start", type=int, default=56000)
    compare_plan.add_argument("--seeds", type=int, default=3)
    compare_plan.add_argument("--max-total-usd", default="12.00")
    compare_plan.add_argument("--max-model-calls", type=int)
    compare_run = commands.add_parser("compare-run", help="Execute a frozen, explicitly budgeted Muse comparison")
    compare_run.add_argument("--plan", required=True)
    compare_run.add_argument("--output", required=True)
    compare_run.add_argument("--allow-paid", action="store_true")
    compare_run.add_argument("--max-total-usd", type=float)
    providers = commands.add_parser("providers", help="Private one-time key setup and local usage-aware routing")
    provider_commands = providers.add_subparsers(dest="provider_command", required=True)
    setup = provider_commands.add_parser("setup", help="Save keys privately once; no network requests")
    setup.add_argument("--provider", choices=["meta", "baseten", "fireworks"], action="append")
    setup.add_argument("--replace", action="store_true", help="Prompt even for already configured keys")
    usage = provider_commands.add_parser("status", help="Show local credit/usage estimates; no key values or network")
    usage.add_argument("--json", action="store_true")
    for command in ("enable", "disable"):
        toggle = provider_commands.add_parser(command)
        toggle.add_argument("provider", choices=["meta", "baseten", "fireworks"])
    budget = provider_commands.add_parser("budget", help="Set a total project allowance, not a live account balance")
    budget.add_argument("provider", choices=["meta", "baseten", "fireworks"])
    budget.add_argument("--usd", required=True, type=float)
    reconcile = provider_commands.add_parser("reconcile", help="Record a provider-confirmed charge; preserve original run evidence")
    reconcile.add_argument("--request-id", required=True)
    reconcile.add_argument("--charged-usd", required=True, type=float)
    reconcile.add_argument("--confirm-provider-usage", action="store_true", required=True)
    accept = provider_commands.add_parser("accept-uncertainty", help="Permit new runs after explicit review; keep the full unknown reservation")
    accept.add_argument("--request-id", required=True)
    accept.add_argument("--confirm-retain-reservation", action="store_true", required=True)
    args = parser.parse_args(argv)
    try:
        if args.command == "providers":
            from .providers.settings import PROVIDERS, load_settings, save_settings, setup as setup_keys
            from .providers.pool import ProviderPool
            if args.provider_command == "setup":
                if not sys.stdin.isatty():
                    raise ValueError("Run setup in an interactive terminal for hidden key entry.")
                setup_keys(args.provider or PROVIDERS, replace=args.replace)
            elif args.provider_command in ("enable", "disable", "budget"):
                config = load_settings()
                if args.provider_command == "budget":
                    from .domains import finite_number
                    if not finite_number(args.usd) or args.usd < 0:
                        raise ValueError("Allowance must be finite and nonnegative.")
                    config["providers"][args.provider]["allowance_usd"] = str(args.usd)
                else:
                    config["providers"][args.provider]["enabled"] = args.provider_command == "enable"
                save_settings(config)
                print("Saved local routing settings. Unknown prior requests still require usage review.")
            else:
                wallet = ProviderPool(read_only=args.provider_command == "status")
                try:
                    wallet.sync_history()
                    if args.provider_command == "reconcile":
                        wallet.reconcile(args.request_id, args.charged_usd)
                        print("Recorded provider-confirmed usage; original campaign evidence is unchanged.")
                    elif args.provider_command == "accept-uncertainty":
                        wallet.accept_uncertainty(args.request_id, args.confirm_retain_reservation)
                        print("Explicit uncertainty acceptance recorded. Full reservation and unknown status retained; new runs may proceed within existing caps.")
                    else:
                        overview = wallet.overview()
                        if args.json:
                            print(json.dumps(overview, indent=2))
                        else:
                            for row in overview["providers"]:
                                print(row["provider"] + ": allowance $" + row["allowance_usd"] + "; estimated committed $"
                                      + row["estimated_committed_usd"] + "; estimated headroom $" + row["estimated_headroom_usd"]
                                      + "; " + row["routing_status"])
                                if row["unresolved_ids"]:
                                    print("  Usage review needed for: " + ", ".join(row["unresolved_ids"]))
                            print("Modal: $30/month compute; execution adapter not connected; excluded from inference routing.")
                            print(overview["balance_kind"])
                            if overview["history_warnings"]:
                                print("Some history could not be read: " + ", ".join(overview["history_warnings"]))
                finally:
                    wallet.close()
        elif args.command == "dashboard":
            from .viewer import serve_dashboard
            serve_dashboard(args.run_dir, args.port)
        elif args.command == "export-dashboard":
            from .dashboard import write_dashboard
            payload = write_dashboard(args.run_dir, args.output)
            print("Dashboard snapshot written to " + args.output)
            print("Evidence: " + payload["evidence"]["label"])
        elif args.command == "compare-plan":
            from .audit.comparison import freeze_plan
            if not 1 <= args.seeds <= 20:
                raise ValueError("Use 1 to 20 fresh seed blocks.")
            plan = freeze_plan(args.output, range(args.seed_start, args.seed_start + args.seeds), args.max_total_usd, args.max_model_calls)
            print("Comparison frozen: " + plan["plan_sha256"])
            print("No experiments or model calls executed. Total local estimate ceiling: $" + plan["max_total_model_usd"])
        elif args.command == "compare-run":
            from .audit.comparison import run_study
            result = run_study(args.plan, args.output, args.allow_paid, args.max_total_usd)
            print("Comparison campaigns: " + str(result["campaign_count"]))
            print("Model requests: " + str(result["model_calls"]) + "; estimated cost: $" + result["estimated_model_cost_usd"])
            print("Report: " + str(Path(args.output) / "report.md"))
            print("Descriptive simulator evidence; no physical or statistical superiority claim.")
        elif args.command == "audit-plan":
            from .audit.protocol import freeze_plan
            plan = freeze_plan(args.output)
            print("Frozen internal evaluation plan: " + plan["plan_sha256"])
            print("No experiments were executed. Independent peer review remains pending.")
        elif args.command == "audit-run":
            from .audit.protocol import run_study
            plan = json.loads(Path(args.plan).read_text(encoding="utf-8"))
            result = run_study(plan, args.output)
            print("Campaigns: " + str(result["campaign_count"]))
            print("Attempts: " + str(result["attempts_used"]) + "/" + str(result["allocated_attempts"]))
            print("Simulator calls: " + str(result["simulator_calls"]))
            print("Campaign errors: " + str(result["campaign_errors"]))
            print("Internal evaluation only; no paid model calls or LLM advantage claim.")
            if result["campaign_errors"] or not result["runtime_sources_unchanged"]:
                return 2
        elif args.command == "context":
            packet = build_packet(args.run_dir)
            if args.output:
                path = Path(args.output)
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_text(packet, encoding="utf-8")
                print("Context packet written to " + str(path))
            else:
                print(packet)
        elif args.command == "handoff":
            count = create_bundle(args.target, args.output, args.run_dir)
            print("Created " + args.output + " with " + str(count) + " files.")
            print("Attach it in the other model's chat and ask it to read START_HERE.md, then NEXT_TASK.md.")
        elif args.command == "evaluate":
            result = evaluate(args.output, args.seeds, args.budget, args.benchmark, args.seed_start, args.noise)
            print(json.dumps(result["summary"], indent=2))
            print("Integration comparison saved. Independent held-out evaluation and LLM benefit remain unestablished.")
        elif args.command == "campaigns":
            from .campaigns import SAFETY_CEILING_USD, describe_preset
            print("Safety ceiling (never crossed by any campaign): $" + str(SAFETY_CEILING_USD))
            for name in preset_names():
                info = describe_preset(name)
                config = info["config"]
                print(name + ": " + info["description"])
                print("  steps per invocation: " + str(info["steps"])
                      + "; experiment budget: " + str(config["experiment_budget"])
                      + "; model budget: $" + str(config["model_budget_usd"])
                      + "; max model calls: " + str(config["max_model_calls"])
                      + "; plateau patience: " + str(config.get("plateau_patience")))
        elif args.command == "learning-curve":
            from .learning_curve import load_series, render_svg, series_payload
            series, payloads, item = [], [], None
            for spec in args.series:
                label, separator, path = spec.partition("=")
                if not separator or not label or not path:
                    raise ValueError("--series must be LABEL=PATH.")
                points, item = load_series(path)
                series.append((label, points))
                payloads.append(series_payload(label, points, path))
            svg = render_svg(series, args.title, "Experiments run (attempts)",
                             "Best feasible " + item["name"] + " (" + item["unit"] + ")", args.caption)
            Path(args.output).write_text(svg, encoding="utf-8")
            print("Learning curve written to " + args.output)
            if args.data_output:
                Path(args.data_output).write_text(json.dumps({"objective": item, "series": payloads}, indent=2) + "\n",
                                                  encoding="utf-8")
                print("Curve data written to " + args.data_output)
        elif args.command == "run":
            if args.steps is not None and args.steps < 1:
                raise ValueError("Steps must be positive.")
            steps = args.steps if args.steps is not None else 8
            if args.preset:
                from .campaigns import build_config
                overrides = {key: value for key, value in {
                    "seed": args.seed, "experiment_budget": args.budget, "target": args.target,
                    "max_waste": args.max_waste, "planner": args.planner, "scenario": args.scenario,
                    "noise_level_percent": args.noise, "max_e_factor": args.max_e_factor,
                    "model_budget_usd": args.model_budget_usd, "max_model_calls": args.max_model_calls,
                    "max_output_tokens": args.max_output_tokens, "max_prompt_bytes": args.max_prompt_bytes,
                    "transient_retry_limit": args.transient_retries,
                    "plateau_patience": args.plateau_patience}.items() if value is not None}
                if args.fixed_budget:
                    overrides["stop_on_target"] = False
                config, preset_steps = build_config(args.preset, **overrides)
                if args.steps is None:
                    steps = preset_steps
                planner = config.planner
            else:
                scenario = args.scenario or "recovery"
                planner = args.planner or ("compass-search" if args.benchmark == "snar" else "local-adaptive")
                target = args.target if args.target is not None else (13000.0 if scenario == "unattainable" else
                                                                     6000.0 if args.benchmark == "snar" else 0.82)
                config = RunConfig(seed=args.seed if args.seed is not None else 7,
                                   experiment_budget=args.budget if args.budget is not None else 20,
                                   target=target,
                                   max_waste=args.max_waste if args.max_waste is not None else 0.42,
                                   planner=planner, scenario=scenario, stop_on_target=not args.fixed_budget,
                                   benchmark=args.benchmark,
                                   noise_level_percent=args.noise if args.noise is not None else 0.0,
                                   max_e_factor=args.max_e_factor if args.max_e_factor is not None else 20.0,
                                   model_budget_usd=args.model_budget_usd if args.model_budget_usd is not None else 0.0,
                                   max_model_calls=args.max_model_calls if args.max_model_calls is not None else 3,
                                   max_output_tokens=args.max_output_tokens if args.max_output_tokens is not None else 2048,
                                   max_prompt_bytes=args.max_prompt_bytes if args.max_prompt_bytes is not None else 24000,
                                   transient_retry_limit=args.transient_retries if args.transient_retries is not None else 0,
                                   plateau_patience=args.plateau_patience)
            state = new_state(config)
            if planner in ("baseten", "fireworks", "meta", "auto") and not args.allow_paid:
                raise ValueError(planner.title() + " requires --allow-paid; the default remains offline.")
            with RunStore(args.run_dir) as store:
                store.initialize(state)
                advance(store, steps, allow_paid=args.allow_paid)
                show_state(export_run(store), store.events())
        else:
            with existing_store(args.run_dir) as store:
                if args.command == "resume":
                    advance(store, args.steps, allow_paid=args.allow_paid)
                show_state(export_run(store), store.events())
        return 0
    except (ValueError, OSError, sqlite3.Error) as exc:
        print("Error: " + str(exc), file=sys.stderr)
        return 2
