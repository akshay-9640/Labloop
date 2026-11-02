"""Local credit routing and project-wide reservations; never merges provider wallets."""

import copy
import json
import os
import sqlite3
import time
from datetime import datetime, timezone
from decimal import Decimal, InvalidOperation
from pathlib import Path
from urllib.parse import quote

from .baseten import build_request
from .budget import UsageLedger, estimated_cost
from .errors import AuthenticationRejected, InvalidToolDecision, ModelBudgetExceeded, TransientProviderFailure, recorded_auth_rejection, recorded_transient_failure
from .settings import PROJECT_ROOT, PROVIDERS, ensure_private, has_key, load_settings, private_root

UNCERTAIN = ("reserved", "unknown", "overrun", "access_denied")


class ProviderPool:
    def __init__(self, root=None, history_root=None, read_only=False):
        self.root = private_root(root)
        self.history_root = Path(history_root) if history_root else PROJECT_ROOT / "runs"
        self.config = load_settings(self.root)
        self.warnings = []
        database = self.root / "usage.sqlite3"
        if self.root.is_symlink() or database.is_symlink():
            raise ValueError("Private usage storage must not be a symlink.")
        if read_only:
            self.connection = sqlite3.connect(":memory:")
            if database.is_file():
                original = sqlite3.connect("file:" + quote(str(database.resolve()), safe="/") + "?mode=ro", uri=True)
                try:
                    original.backup(self.connection)
                finally:
                    original.close()
        else:
            ensure_private(self.root)
            self.connection = sqlite3.connect(str(database), timeout=10)
            os.chmod(str(database), 0o600)
        self.connection.execute("""CREATE TABLE IF NOT EXISTS usage (
            id TEXT PRIMARY KEY, provider TEXT NOT NULL, amount_usd TEXT NOT NULL,
            status TEXT NOT NULL, run_dir TEXT NOT NULL)""")
        self.connection.execute("""CREATE TABLE IF NOT EXISTS reconciliation (
            id TEXT PRIMARY KEY, charged_usd TEXT NOT NULL)""")
        self.connection.execute("""CREATE TABLE IF NOT EXISTS uncertainty_acceptance (
            id TEXT PRIMARY KEY, retained_usd TEXT NOT NULL, accepted_at_utc TEXT NOT NULL)""")
        self.connection.commit()

    def import_run(self, run_dir):
        path = Path(run_dir) / "memory.sqlite3"
        if not path.is_file() or path.is_symlink():
            return
        source = sqlite3.connect("file:" + quote(str(path.resolve()), safe="/") + "?mode=ro", uri=True, timeout=2)
        try:
            source.execute("BEGIN")
            if not source.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='model_requests'").fetchone():
                return
            row = source.execute("SELECT body FROM state WHERE id=1").fetchone()
            fallback = json.loads(row[0]).get("model_provider", {}).get("name") if row else None
            columns = {r[1] for r in source.execute("PRAGMA table_info(model_requests)")}
            provider_column = "provider" if "provider" in columns else "NULL"
            note_column = "note" if "note" in columns else "''"
            records = source.execute("SELECT id,status,committed_usd," + provider_column + "," + note_column + " FROM model_requests").fetchall()
        finally:
            source.close()
        with self.connection:
            for call_id, status, amount, provider, note in records:
                if recorded_auth_rejection(status, note):
                    status = "access_denied"  # Derived health only; original journal is untouched.
                provider = provider or fallback
                if provider not in PROVIDERS or not Decimal(amount).is_finite() or Decimal(amount) < 0:
                    raise ValueError("Unattributed or invalid historical usage requires review.")
                old = self.connection.execute("SELECT status FROM usage WHERE id=?", (call_id,)).fetchone()
                if old and old[0] not in UNCERTAIN and status in UNCERTAIN:
                    continue  # Do not downgrade known results from a stale reader.
                self.connection.execute("INSERT OR REPLACE INTO usage VALUES (?,?,?,?,?)",
                                        (call_id, provider, amount, status, str(Path(run_dir).resolve())))

    def sync_history(self):
        paths = set(p.parent for p in self.history_root.rglob("memory.sqlite3")) if self.history_root.exists() else set()
        paths.update(Path(row[0]) for row in self.connection.execute("SELECT DISTINCT run_dir FROM usage"))
        self.warnings = []
        for path in sorted(paths):
            try:
                self.import_run(path)
            except (ValueError, TypeError, KeyError, InvalidOperation, OSError, sqlite3.Error):
                self.warnings.append(path.name)

    def totals(self):
        result = {name: {"committed": Decimal(0), "uncertain": 0, "blocking_uncertain": 0, "accepted_uncertain": 0, "requests": 0, "successful": 0, "access_denied": 0, "unresolved_ids": []} for name in PROVIDERS}
        rows = self.connection.execute("""SELECT u.id,u.provider,u.amount_usd,u.status,r.charged_usd,a.retained_usd
            FROM usage u LEFT JOIN reconciliation r ON r.id=u.id
            LEFT JOIN uncertainty_acceptance a ON a.id=u.id""")
        for call_id, name, amount, status, reconciled, accepted in rows:
            result[name]["committed"] += Decimal(reconciled if reconciled is not None else amount)
            result[name]["requests"] += 1
            result[name]["successful"] += status == "succeeded"
            if status in UNCERTAIN and reconciled is None:
                result[name]["uncertain"] += 1
                reviewed = status == "unknown" and accepted is not None and Decimal(accepted) >= Decimal(amount)
                result[name]["accepted_uncertain"] += reviewed
                result[name]["blocking_uncertain"] += not reviewed
                result[name]["access_denied"] += status == "access_denied"
                result[name]["unresolved_ids"].append(call_id)
        return result

    def overview(self):
        totals = self.totals()
        rows = []
        for name in self.config["routing_order"]:
            item = self.config["providers"][name]
            allowance = Decimal(str(item["allowance_usd"]))
            amount = totals[name]["committed"]
            ready = has_key(name, self.root)
            state = ("disabled" if not item["enabled"] else "access_denied" if totals[name]["access_denied"]
                     else "needs_usage_review" if totals[name]["blocking_uncertain"] else "missing_key" if not ready
                     else "allowance_exhausted" if amount >= allowance else "eligible_reviewed_uncertainty" if totals[name]["accepted_uncertain"]
                     else "eligible" if totals[name]["successful"] else "eligible_unverified")
            rows.append({"provider": name, "allowance_usd": str(allowance), "estimated_committed_usd": str(amount),
                         "estimated_headroom_usd": str(max(Decimal(0), allowance - amount)),
                         "request_attempts": totals[name]["requests"], "uncertain_requests": totals[name]["uncertain"],
                         "accepted_uncertain_requests": totals[name]["accepted_uncertain"],
                         "unresolved_ids": totals[name]["unresolved_ids"], "key_configured": ready, "routing_status": state})
        return {"schema": "labloop.provider-usage/1", "providers": rows, "modal": self.config["modal"],
                "history_warnings": self.warnings,
                "balance_kind": "Local project estimates; excludes outside usage. Provider billing is authoritative."}

    def choose(self, estimates, excluded=()):
        if self.warnings:
            raise ModelBudgetExceeded("Some historical usage could not be read; inspect providers status before spending.")
        totals = self.totals()
        choices = []
        for order, name in enumerate(self.config["routing_order"]):
            allowance = Decimal(str(self.config["providers"][name]["allowance_usd"]))
            committed = totals[name]["committed"]
            if (name in estimates and name not in excluded and self.config["providers"][name]["enabled"] and has_key(name, self.root) and not totals[name]["blocking_uncertain"]
                    and allowance > 0 and committed + estimates[name] <= allowance):
                choices.append((0 if totals[name]["successful"] else 1, committed / allowance, order, name))
        if not choices:
            if not any(has_key(name, self.root) for name in PROVIDERS):
                raise ValueError("Configure private keys once with: python3 -m labloop providers setup")
            raise ModelBudgetExceeded("No eligible provider has verified local headroom; inspect providers status.")
        return min(choices)[3]

    def reserve(self, provider, request_id, amount, run_dir):
        self.config = load_settings(self.root)
        try:
            self.connection.execute("BEGIN IMMEDIATE")
            if self.warnings:
                raise ModelBudgetExceeded("Historical usage is incomplete; no request dispatched.")
            item = self.config["providers"][provider]
            total = self.totals()[provider]
            if not item["enabled"] or total["blocking_uncertain"] or total["committed"] + amount > Decimal(str(item["allowance_usd"])):
                raise ModelBudgetExceeded("The provider's shared project allowance is unavailable; no request dispatched.")
            self.connection.execute("INSERT INTO usage VALUES (?,?,?,?,?)",
                                    (request_id, provider, str(amount), "reserved", str(Path(run_dir).resolve())))
            self.connection.commit()
        except Exception:
            self.connection.rollback()
            raise

    def settle(self, request_id, status, amount):
        with self.connection:
            self.connection.execute("UPDATE usage SET status=?,amount_usd=? WHERE id=?", (status, str(amount), request_id))

    def reconcile(self, request_id, charged_usd):
        amount = Decimal(str(charged_usd))
        if not amount.is_finite() or amount < 0:
            raise ValueError("Confirmed provider charge must be finite and nonnegative.")
        with self.connection:
            if not self.connection.execute("SELECT 1 FROM usage WHERE id=?", (request_id,)).fetchone():
                raise ValueError("No recorded request matches this ID.")
            self.connection.execute("INSERT OR REPLACE INTO reconciliation VALUES (?,?)", (request_id, str(amount)))

    def accept_uncertainty(self, request_id, confirm_retained_reservation=False):
        """Explicit user decision to permit NEW runs, without inventing billing."""
        if confirm_retained_reservation is not True:
            raise ValueError("Explicit confirmation to retain the full reservation is required.")
        with self.connection:
            row = self.connection.execute("SELECT amount_usd,status FROM usage WHERE id=?", (request_id,)).fetchone()
            if not row or row[1] != "unknown" or Decimal(row[0]) <= 0:
                raise ValueError("Only an unknown request with a positive retained reservation can be accepted.")
            if self.connection.execute("SELECT 1 FROM reconciliation WHERE id=?", (request_id,)).fetchone():
                raise ValueError("This request already has provider-confirmed reconciliation.")
            self.connection.execute("INSERT OR IGNORE INTO uncertainty_acceptance VALUES (?,?,?)",
                                    (request_id, row[0], datetime.now(timezone.utc).isoformat()))

    def accepted_unknown_ids(self):
        return {row[0] for row in self.connection.execute("""SELECT u.id,u.amount_usd,a.retained_usd
            FROM usage u JOIN uncertainty_acceptance a ON a.id=u.id WHERE u.status='unknown'""")
            if Decimal(row[2]) >= Decimal(row[1])}

    def close(self):
        self.connection.close()


def provider_metadata(planner):
    return {"name": planner.name, "model": planner.model, "endpoint": planner.endpoint,
            "adapter_version": planner.adapter_version}


class AutoPlanner:
    name = "auto"
    model = "automatic Muse pool; actual models recorded per decision"
    endpoint = "local://provider-pool"
    adapter_version = "0.1.1"

    def __init__(self, store=None, allow_paid=False, root=None, history_root=None, planners=None):
        self.store, self.allow_paid = store, allow_paid
        self.root, self.history_root = root, history_root
        self.planners = planners
        self.last_call_id = None
        self.last_provider = None
        self.routing_events = []

    def propose(self, state):
        self.last_call_id, self.last_provider, self.routing_events = None, None, []
        if not self.allow_paid:
            raise ValueError("Automatic routing requires --allow-paid; no keys were read or request sent.")
        if self.store is None or state.get("model_provider") != provider_metadata(self):
            raise ValueError("Automatic provider metadata differs from this run.")
        from ..planners import get_planner
        planners = self.planners or {name: get_planner(name, "snar", store=self.store, allow_paid=True) for name in PROVIDERS}
        wallet = ProviderPool(self.root, self.history_root)
        try:
            wallet.sync_history()
            wallet.import_run(self.store.run_dir)
            ledger = UsageLedger(self.store.connection)
            next_attempt = state["attempts"] + 1
            cached = self.store.connection.execute("SELECT provider FROM model_requests WHERE COALESCE(experiment_attempt,attempt)=? AND status='succeeded'",
                                                   (next_attempt,)).fetchone()
            rejected = set()
            repair_provider = None
            while True:
                estimates = {}
                for name, candidate in planners.items():
                    routed = copy.deepcopy(state)
                    routed["config"]["planner"] = name
                    routed["model_provider"] = provider_metadata(candidate)
                    request, _, allowance, _ = build_request(routed, ledger, candidate.model, candidate.reasoning_effort, candidate.tool_choice)
                    estimates[name] = estimated_cost(allowance, request["max_tokens"])
                name = cached[0] if cached else repair_provider or wallet.choose(estimates, rejected)
                if name not in planners:
                    raise ValueError("Cached decision belongs to an unsupported provider.")
                planner = planners[name]
                routed = copy.deepcopy(state)
                routed["config"]["planner"] = name
                routed["model_provider"] = provider_metadata(planner)
                planner.account_budget = wallet
                self.last_provider = provider_metadata(planner)
                try:
                    return planner.propose(routed)
                except TransientProviderFailure:
                    limit = state["config"].get("transient_retry_limit", 0)
                    failures = self.store.connection.execute("SELECT status,note FROM model_requests WHERE COALESCE(experiment_attempt,attempt)=?", (next_attempt,)).fetchall()
                    count = sum(recorded_transient_failure(status, note) for status, note in failures)
                    if not limit or count > limit or cached:
                        raise
                    wallet.accept_uncertainty(planner.last_call_id, True)
                    self.routing_events.append({"type": "provider_recovery", "attempt": state["attempts"],
                        "planned_experiment_attempt": next_attempt, "model_provider": provider_metadata(planner),
                        "model_call_id": planner.last_call_id,
                        "reason": "Authorized bounded HTTP 429/503 retry; full prior reservation retained."})
                    repair_provider = name
                    time.sleep(count)
                except InvalidToolDecision as exc:
                    self.routing_events.append({"type": "model_response_rejected", "attempt": state["attempts"],
                        "planned_experiment_attempt": next_attempt,
                        "model_provider": provider_metadata(planner), "model_call_id": planner.last_call_id,
                        "reason": str(exc)})
                    if len(ledger.rejected_decisions(next_attempt)) != 1 or cached:
                        raise  # Only one correction per experiment, persistent across resumes.
                    repair_provider = name
                except AuthenticationRejected:
                    rejected.add(name)
                    repair_provider = None
                    self.routing_events.append({"type": "provider_access_rejected", "attempt": state["attempts"],
                        "planned_experiment_attempt": next_attempt,
                        "model_provider": provider_metadata(planner), "model_call_id": planner.last_call_id,
                        "reason": "HTTP 401 rejected authentication; estimate retained and provider excluded."})
                    if cached:
                        raise
                finally:
                    self.last_call_id = planner.last_call_id
        finally:
            wallet.close()
