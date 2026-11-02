"""Recompute post-hoc E02 disclosures without changing frozen artifacts or calling models."""
import argparse
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from labloop.audit.review import write_review

if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--output", required=True)
    args = parser.parse_args()
    result = write_review(ROOT, ROOT / "docs/verification/e02-internal-results.json", ROOT / "docs/EVALUATION_PLAN.json", args.output)
    print(json.dumps({k: result[k] for k in ("original_campaigns", "original_artifacts_unchanged", "shared_product_noise_draws",
        "shared_product_noise_mean", "distinct_decision_paths_across_cases", "diagnostic_noiseless_simulator_calls_outside_original_study")}))
