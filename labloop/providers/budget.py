"""Persistent, conservative per-run request accounting (not a provider billing cap)."""

import json
import uuid
from datetime import datetime, timezone
from decimal import Decimal, ROUND_CEILING

from .errors import ModelBudgetExceeded, recorded_auth_rejection, recorded_validation_code, recorded_transient_failure

# Public rates match for Muse Spark Open on Baseten (2026-10-27), Fireworks
# (2026-10-28) and direct Meta Muse Spark 1.3 Standard (2026-10-28).
# Special grant billing is unverified. No cache discount or Contributor mode.
INPUT_RATE = Decimal("1.25")
OUTPUT_RATE = Decimal("4.25")
PRICING_SOURCE = "https://www.baseten.co/pricing/"
FIREWORKS_PRICING_SOURCE = "https://fireworks.ai/models/fireworks/muse-spark-open"
META_PRICING_SOURCE = "https://dev.meta.ai/docs/pricing-rate-limits"


def recorded_provider(connection):
    if connection.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='state'").fetchone():
        row = connection.execute("SELECT body FROM state WHERE id=1").fetchone()
        if row:
            return json.loads(row[0]).get("model_provider", {}).get("name", "unattributed")
    return "unattributed"


def pricing_details(connection):
    """Attribute the shared Muse rates to the run's actual provider, not its wallet."""
    provider = recorded_provider(connection)
    if provider == "fireworks":
        return {"pricing_source": FIREWORKS_PRICING_SOURCE, "pricing_checked": "2026-10-28"}
    if provider == "meta":
        return {"pricing_source": META_PRICING_SOURCE, "pricing_checked": "2026-10-28"}
    if provider == "auto":
        return {"pricing_source": "Per-provider model records in by_provider", "pricing_checked": "2026-10-28"}
    return {"pricing_source": PRICING_SOURCE, "pricing_checked": "2026-10-27"}


def estimated_cost(prompt_tokens, completion_tokens):
    return ((Decimal(prompt_tokens) * INPUT_RATE + Decimal(completion_tokens) * OUTPUT_RATE)
            / Decimal(1000000)).quantize(Decimal("0.00000001"), rounding=ROUND_CEILING)


def usage_summary(connection):
    exists = connection.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='model_requests'").fetchone()
    if not exists:
        return {"request_attempts": 0, "estimated_committed_usd": "0", "uncertain_requests": 0,
                "reported_prompt_tokens": 0, "reported_completion_tokens": 0}
    columns = {row[1] for row in connection.execute("PRAGMA table_info(model_requests)")}
    provider_column = "provider" if "provider" in columns else "NULL"
    rows = connection.execute("SELECT status, committed_usd, prompt_tokens, completion_tokens," + provider_column
                              + " FROM model_requests ORDER BY attempt").fetchall()
    providers = [row[4] or recorded_provider(connection) for row in rows]
    by_provider = {}
    for name, row in zip(providers, rows):
        item = by_provider.setdefault(name, {"request_attempts": 0, "estimated_committed_usd": "0", "uncertain_requests": 0})
        item["request_attempts"] += 1
        item["estimated_committed_usd"] = str(Decimal(item["estimated_committed_usd"]) + Decimal(row[1]))
        item["uncertain_requests"] += row[0] in ("reserved", "unknown", "overrun")
    return {"request_attempts": len(rows),
            "estimated_committed_usd": str(sum((Decimal(row[1]) for row in rows), Decimal(0))),
            "uncertain_requests": sum(row[0] in ("reserved", "unknown", "overrun") for row in rows),
            "reported_prompt_tokens": sum(row[2] or 0 for row in rows),
            "reported_completion_tokens": sum(row[3] or 0 for row in rows),
            "cost_kind": "Public-rate estimate; unknown outcomes retain their full reservation.",
            "by_provider": by_provider,
            **pricing_details(connection)}


class UsageLedger:
    def __init__(self, connection):
        self.connection = connection
        self.connection.execute("""CREATE TABLE IF NOT EXISTS model_requests (
            id TEXT PRIMARY KEY, attempt INTEGER NOT NULL UNIQUE, created_at TEXT NOT NULL,
            request_hash TEXT NOT NULL, input_allowance INTEGER NOT NULL, output_cap INTEGER NOT NULL,
            reserved_usd TEXT NOT NULL, committed_usd TEXT NOT NULL, status TEXT NOT NULL,
            prompt_tokens INTEGER, completion_tokens INTEGER, decision TEXT, note TEXT
        )""")
        columns = {row[1] for row in self.connection.execute("PRAGMA table_info(model_requests)")}
        for name in ("provider", "model", "endpoint", "experiment_attempt"):
            if name not in columns:
                self.connection.execute("ALTER TABLE model_requests ADD COLUMN " + name + (" INTEGER" if name == "experiment_attempt" else " TEXT"))
        self.connection.commit()

    def cached(self, attempt, request_hash):
        row = self.connection.execute("SELECT id, decision FROM model_requests WHERE COALESCE(experiment_attempt,attempt)=? AND request_hash=? AND status='succeeded'",
                                      (attempt, request_hash)).fetchone()
        return (row[0], json.loads(row[1])) if row else None

    def past_decisions(self, completed_attempt, limit=4):
        rows = self.connection.execute("SELECT COALESCE(experiment_attempt,attempt), decision FROM model_requests WHERE COALESCE(experiment_attempt,attempt)<=? AND status='succeeded' ORDER BY attempt DESC LIMIT ?",
                                       (completed_attempt, limit)).fetchall()
        return [{"attempt": attempt, "decision": json.loads(decision)} for attempt, decision in reversed(rows)]

    def rejected_decisions(self, attempt):
        rows = self.connection.execute("""SELECT id,note FROM model_requests
            WHERE COALESCE(experiment_attempt,attempt)=? AND status='response_rejected'
            AND prompt_tokens IS NOT NULL AND completion_tokens IS NOT NULL ORDER BY attempt""", (attempt,)).fetchall()
        return [{"model_call_id": call_id, "validation_code": recorded_validation_code(note)} for call_id, note in rows]

    def reserve(self, attempt, request_hash, input_allowance, output_cap, max_calls, max_usd,
                provider=None, model=None, endpoint=None, guard=None, accepted_unknown_ids=(), transient_retry_limit=0):
        reserved = estimated_cost(input_allowance, output_cap)
        try:
            self.connection.execute("BEGIN IMMEDIATE")
            summary = usage_summary(self.connection)
            accepted = set(accepted_unknown_ids) if transient_retry_limit else set()
            unresolved = self.connection.execute("SELECT id,status,note FROM model_requests WHERE status IN ('reserved','unknown','overrun')").fetchall()
            if any(not (recorded_auth_rejection(status, note) or
                        (call_id in accepted and recorded_transient_failure(status, note)))
                   for call_id, status, note in unresolved):
                raise ModelBudgetExceeded("An earlier model request has an uncertain outcome; reconcile it before further spending.")
            if summary["request_attempts"] >= max_calls:
                raise ModelBudgetExceeded("The run's model request limit has been reached.")
            if Decimal(summary["estimated_committed_usd"]) + reserved > Decimal(str(max_usd)):
                raise ModelBudgetExceeded("The next conservative reservation would exceed the run's estimated model budget.")
            previous = self.connection.execute("SELECT status,note,provider,prompt_tokens,completion_tokens,id FROM model_requests WHERE COALESCE(experiment_attempt,attempt)=?", (attempt,)).fetchall()
            rejected = sum(row[0] == "response_rejected" for row in previous)
            transient_count = sum(recorded_transient_failure(row[0], row[1]) for row in previous)
            for status, note, prior_provider, prompt_tokens, completion_tokens, prior_id in previous:
                repairable = (status == "response_rejected" and rejected == 1
                              and prompt_tokens is not None and completion_tokens is not None)
                different_after_401 = (recorded_auth_rejection(status, note) and prior_provider and provider and prior_provider != provider)
                retryable = (prior_id in accepted and recorded_transient_failure(status, note)
                             and transient_count <= transient_retry_limit)
                if not (repairable or different_after_401 or retryable):
                    raise ModelBudgetExceeded("A different or unsuccessful model request already exists for this experiment attempt; at most one format correction is allowed.")
            request_id = uuid.uuid4().hex
            ordinal = self.connection.execute("SELECT COALESCE(MAX(attempt),0)+1 FROM model_requests").fetchone()[0]
            self.connection.execute("INSERT INTO model_requests(id,attempt,created_at,request_hash,input_allowance,output_cap,reserved_usd,committed_usd,status) VALUES (?,?,?,?,?,?,?,?,?)",
                                    (request_id, ordinal, datetime.now(timezone.utc).isoformat(), request_hash,
                                     input_allowance, output_cap, str(reserved), str(reserved), "reserved"))
            self.connection.execute("UPDATE model_requests SET provider=?,model=?,endpoint=?,experiment_attempt=? WHERE id=?",
                                    (provider, model, endpoint, attempt, request_id))
            if guard is not None:
                guard(request_id, reserved)
            self.connection.commit()
            return request_id
        except Exception:
            self.connection.rollback()
            raise

    def finish(self, request_id, status, usage=None, decision=None, note=""):
        with self.connection:
            row = self.connection.execute("SELECT reserved_usd FROM model_requests WHERE id=? AND status='reserved'", (request_id,)).fetchone()
            if not row:
                raise ValueError("Only a reserved model request can be settled.")
            committed = estimated_cost(*usage) if usage is not None else Decimal(row[0])
            self.connection.execute("UPDATE model_requests SET status=?, committed_usd=?, prompt_tokens=?, completion_tokens=?, decision=?, note=? WHERE id=?",
                                    (status, str(committed), usage[0] if usage else None, usage[1] if usage else None,
                                     json.dumps(decision, allow_nan=False) if decision else None, note, request_id))
        return committed
