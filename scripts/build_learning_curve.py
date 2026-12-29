"""Build docs/assets/learning-curve.svg and learning-curve-data.json.

The Muse series is the recorded final-study recovery campaign, read from
docs/dashboard-fixtures/muse-final-recovery.json (seed 56000, 12 attempts,
11 measurements, best feasible STY 11429.2, 12 model requests, estimated
$0.07914400). The compass-search and random series are produced by running
this repository's own local planners on the SnAr simulator at the identical
settings (seed 56000, recovery scenario, 2% noise, 12-attempt budget), so all
three curves share one budget and one noise stream design. Baseline runs are
simulator-only: no model calls, no cost. Their run directories live under
runs/ (git-ignored run journals); only the derived curve points and this
provenance are committed.

Run from the repository root:

    python3 -B scripts/build_learning_curve.py
"""

import json
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from labloop.learning_curve import load_series, render_svg, series_payload  # noqa: E402

SEED, BUDGET = 56000, 12
BASELINES = (("Compass search", "compass-search"), ("Random search", "random"))
CAPTION = ("Best feasible STY vs experiments run, simulated SnAr recovery scenario, seed 56000, "
           "2% noise, 12-attempt budget for every series. Muse: recorded final-study campaign "
           "(12 model requests, estimated $0.07914400), best 11,429.2. Compass and random: this "
           "repository's local planners run on the same simulator settings, no model calls. "
           "All values are simulated, not physical measurements.")


def ensure_baseline(planner):
    run_dir = ROOT / "runs" / "learning-curve" / (planner + "-56000")
    if not (run_dir / "state.json").is_file():
        subprocess.run([sys.executable, "-B", "-m", "labloop", "run", "--benchmark", "snar",
                        "--planner", planner, "--scenario", "recovery", "--run-dir", str(run_dir),
                        "--budget", str(BUDGET), "--steps", str(BUDGET), "--fixed-budget",
                        "--seed", str(SEED), "--noise", "2", "--target", "6000"],
                       cwd=str(ROOT), check=True, capture_output=True, text=True)
    return run_dir


def main():
    fixture = ROOT / "docs" / "dashboard-fixtures" / "muse-final-recovery.json"
    sources = [("Muse (LabLoop agent)", fixture,
                "Recorded final-study campaign snapshot, docs/dashboard-fixtures/muse-final-recovery.json; "
                "seed 56000, recovery scenario, 2% noise, 12 attempts, 12 model requests, "
                "estimated model cost $0.07914400 (public-rate estimate, not an invoice).")]
    for label, planner in BASELINES:
        run_dir = ensure_baseline(planner)
        sources.append((label, run_dir / "state.json",
                        "Local planner run by scripts/build_learning_curve.py on the repository's SnAr "
                        "simulator: planner %s, seed 56000, recovery scenario, 2%% noise, 12-attempt "
                        "budget, no model calls. Run journal under runs/learning-curve/ (not committed)." % planner))
    series, payloads, item = [], [], None
    for label, path, provenance in sources:
        points, item = load_series(path)
        series.append((label, points))
        payload = series_payload(label, points, str(path.relative_to(ROOT)))
        payload["provenance"] = provenance
        payloads.append(payload)
    assets = ROOT / "docs" / "assets"
    assets.mkdir(parents=True, exist_ok=True)
    svg = render_svg(series, "LabLoop learning curve: simulated SnAr, recovery scenario, seed 56000",
                     "Experiments run (attempts)", "Best feasible " + item["name"] + " (" + item["unit"] + ")",
                     CAPTION)
    (assets / "learning-curve.svg").write_text(svg, encoding="utf-8")
    data = {"objective": item, "kind": "simulated", "scenario": "recovery", "seed": SEED,
            "noise_level_percent": 2.0, "experiment_budget": BUDGET, "series": payloads}
    (assets / "learning-curve-data.json").write_text(json.dumps(data, indent=2) + "\n", encoding="utf-8")
    for payload in payloads:
        print(payload["label"] + ": final best " + format(payload["final_best"], ",.1f")
              + " after " + str(payload["experiments"]) + " attempts")
    print("Wrote docs/assets/learning-curve.svg and docs/assets/learning-curve-data.json")


if __name__ == "__main__":
    main()
