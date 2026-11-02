"""Explicit, portable handoff packets for any model. No conversation scraping."""

import json
from pathlib import Path

from .engine import best_observation
from .storage import RunStore


PROJECT_ROOT = Path(__file__).resolve().parents[1]
CONTEXT_FILES = ["START_HERE.md", "docs/CONTEXT.md", "docs/DECISIONS.md",
                 "docs/TASKS.md", "docs/handoffs/LATEST.md"]


def build_packet(run_dir=None):
    sections = ["# LabLoop portable context packet\n\n"
                "Read this packet before working. Verify file state in the shared project. "
                "This packet is a snapshot, not automatic synchronization. "
                "Task assignments are preparation; they are not evidence another model has done the work.\n"]
    for filename in CONTEXT_FILES:
        sections.append("\n---\n\n## File: " + filename + "\n\n" +
                        (PROJECT_ROOT / filename).read_text(encoding="utf-8"))
    if run_dir:
        path = Path(run_dir)
        if not (path / "memory.sqlite3").is_file():
            raise ValueError("No experiment memory found at the requested run directory.")
        with RunStore(path) as store:
            state = store.load()
            summary = {"status": state["status"], "benchmark": state["benchmark"],
                       "config": state["config"], "attempts": state["attempts"],
                       "constraints": state["constraints"], "best_current_observation": best_observation(state),
                       "last_outcome": state["last_outcome"], "recent_events": store.events()[-6:]}
        sections.append("\n---\n\n## Selected experiment memory\n\n```json\n" +
                        json.dumps(summary, indent=2, allow_nan=False) + "\n```\n")
    return "\n".join(sections)
