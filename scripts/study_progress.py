"""Read a running study's journals; never reads keys, sends calls or changes state."""

import argparse
import json
import sqlite3
from datetime import datetime, timezone
from decimal import Decimal
from pathlib import Path
from urllib.parse import quote


def snapshot(folder, prior_usd="0", prior_requests=0):
    root = Path(folder)
    plan = json.loads((root / "frozen-plan.json").read_text())
    # A trailing line can be incomplete while the study writer is appending.
    lines = (root / "campaigns.jsonl").read_text().splitlines(keepends=True)
    rows = [json.loads(line) for line in lines if line.endswith("\n")]
    done = {str(Path(r["search_run"]).resolve()) for r in rows}
    amount = Decimal(str(prior_usd))
    if not amount.is_finite() or amount < 0 or type(prior_requests) is not int or prior_requests < 0:
        raise ValueError("Prior cost/requests must be finite and nonnegative.")
    out = {"read_at_utc": datetime.now(timezone.utc).isoformat(),
           "campaigns_finished": len(rows),
           "campaigns_planned": len(plan["seeds"]) * len(plan["cases"]) * len(plan["policies"]),
           "completed_model_campaigns": sum(r["policy"] == "fireworks" and r["search_complete"] for r in rows),
           "active": [], "read_errors": [], "combined_model_requests": prior_requests,
           "provider_api_calls_made_by_monitor": 0}
    for path in sorted(root.glob("*/search/memory.sqlite3")):
        connection = None
        try:
            connection = sqlite3.connect("file:" + quote(str(path.resolve()), safe="/") + "?mode=ro", uri=True, timeout=2)
            connection.execute("BEGIN")
            state = json.loads(connection.execute("SELECT body FROM state WHERE id=1").fetchone()[0])
            records = []
            if connection.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='model_requests'").fetchone():
                records = connection.execute("SELECT status,committed_usd FROM model_requests").fetchall()
            out["combined_model_requests"] += len(records)
            amount += sum((Decimal(r[1]) for r in records), Decimal(0))
            if str(path.parent.resolve()) not in done:
                counts = {status: sum(r[0] == status for r in records) for status, _ in records}
                out["active"].append({"campaign": path.parent.parent.name, "attempts": state["attempts"],
                    "measurements": len(state["observations"]), "request_status_counts": counts})
        except (sqlite3.Error, ValueError, TypeError):
            out["read_errors"].append(path.parent.parent.name)
        finally:
            if connection is not None:
                connection.close()
    out["combined_estimated_commitment_usd"] = str(amount)
    out["cost_is_invoice"] = False
    out["consistency"] = "Read-only snapshots per journal; different campaigns can advance between reads."
    return out


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("study_dir")
    parser.add_argument("--prior-usd", default="0")
    parser.add_argument("--prior-requests", type=int, default=0)
    args = parser.parse_args()
    print(json.dumps(snapshot(args.study_dir, args.prior_usd, args.prior_requests), indent=2))
