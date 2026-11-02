"""Scientific benchmarks and numerical baselines (standard library only).

Not yet wired into the engine or CLI; see docs/handoffs/CLAUDE.md.
"""

from .optimizer import CompassSearchPlanner
from .snar import SnarBenchmark

__all__ = ["CompassSearchPlanner", "SnarBenchmark"]
