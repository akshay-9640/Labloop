"""Transactional experiment memory. SQLite is the source of truth."""

import json
import math
import sqlite3
from pathlib import Path
from urllib.parse import quote


def evidence_json(value):
    """Keep rejected non-finite proposals auditable in standards-compliant JSON."""
    if isinstance(value, float) and not math.isfinite(value):
        return repr(value)
    if isinstance(value, dict):
        return {str(key): evidence_json(item) for key, item in value.items()}
    if isinstance(value, (tuple, list)):
        return [evidence_json(item) for item in value]
    return value


class RunStore:
    def __init__(self, run_dir, read_only=False):
        self.run_dir = Path(run_dir)
        if read_only:
            database = self.run_dir / "memory.sqlite3"
            if not database.is_file():
                raise ValueError("No experiment memory found at the requested run directory.")
            self.connection = sqlite3.connect("file:" + quote(str(database.resolve()), safe="/") + "?mode=ro",
                                              uri=True, timeout=10)
            return
        self.run_dir.mkdir(parents=True, exist_ok=True)
        self.connection = sqlite3.connect(str(self.run_dir / "memory.sqlite3"), timeout=10)
        self.connection.execute("CREATE TABLE IF NOT EXISTS state (id INTEGER PRIMARY KEY, body TEXT NOT NULL)")
        self.connection.execute("CREATE TABLE IF NOT EXISTS events (seq INTEGER PRIMARY KEY AUTOINCREMENT, body TEXT NOT NULL)")
        self.connection.commit()

    def initialize(self, state):
        with self.connection:
            if self.connection.execute("SELECT 1 FROM state WHERE id=1").fetchone():
                raise ValueError("This run already exists. Use resume or choose a new run directory.")
            self.connection.execute("INSERT INTO state VALUES (1, ?)", (json.dumps(state, allow_nan=False),))

    def load(self):
        row = self.connection.execute("SELECT body FROM state WHERE id=1").fetchone()
        if not row:
            raise ValueError("No initialized run exists in this directory.")
        state = json.loads(row[0])
        if state.get("schema_version") not in (1, 2):
            raise ValueError("Unsupported run schema version.")
        if state["schema_version"] == 2 and (not isinstance(state.get("domain"), dict)
                                            or state["domain"].get("schema") != "labloop.domain/0.1"):
            raise ValueError("Unsupported scientific domain schema.")
        return self.refresh_model_usage(state)

    def refresh_model_usage(self, state):
        from .providers.budget import usage_summary
        summary = usage_summary(self.connection)
        if summary["request_attempts"]:
            state["model_calls"] = summary["request_attempts"]
            state["model_cost_usd"] = float(summary["estimated_committed_usd"])
            state["model_accounting"] = summary
        return state

    def checkpoint(self, state, events, expected_attempts):
        try:
            self.connection.execute("BEGIN IMMEDIATE")
            current = self.load()
            if current["attempts"] != expected_attempts:
                raise ValueError("Run changed in another process; reload before resuming.")
            for event in events:
                self.connection.execute("INSERT INTO events(body) VALUES (?)", (json.dumps(evidence_json(event), allow_nan=False),))
            self.connection.execute("UPDATE state SET body=? WHERE id=1", (json.dumps(evidence_json(state), allow_nan=False),))
            self.connection.commit()
        except Exception:
            self.connection.rollback()
            raise

    def events(self):
        return [dict(seq=seq, **json.loads(body)) for seq, body in
                self.connection.execute("SELECT seq, body FROM events ORDER BY seq")]

    def close(self):
        self.connection.close()

    def __enter__(self):
        return self

    def __exit__(self, *_):
        self.close()
