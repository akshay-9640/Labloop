"""Planner boundary: proposed actions are always validated by the engine.

Default policies are local algorithms; Baseten requires explicit paid opt-in.
Planners cannot call the simulator to score hidden candidate experiments.
"""

import random
from dataclasses import dataclass
from typing import Dict, Protocol

from .benchmarks import feasible, validate_point


class PlannerExhausted(RuntimeError):
    """The configured search policy cannot propose another untried setting."""


@dataclass
class Proposal:
    point: Dict[str, float]
    hypothesis: str
    rationale: str
    kind: str = "explore"


class Planner(Protocol):
    name: str

    def propose(self, state: dict) -> Proposal:
        ...


class RandomPlanner:
    name = "random"

    def propose(self, state: dict) -> Proposal:
        rng = random.Random(state["config"]["seed"] * 99991 + state["attempts"] + 71)
        if "domain" in state:
            from .science.domain import control_bounds
            bounds = control_bounds(state["domain"], state["constraints"])
            point = {name: min(hi, max(lo, round(lo + rng.random() * (hi - lo), 6)))
                     for name, (lo, hi) in bounds.items()}
            return Proposal(point, "An unexplored native setting may improve the observed objective.",
                            "Uniform random-search baseline within the current allowed bounds.")
        point = {"control_a": round(rng.random() * state["constraints"]["max_control_a"], 6),
                 "control_b": round(rng.random(), 6)}
        return Proposal(point, "An unexplored setting may improve the measured objective.",
                        "Random-search baseline; no inferred process knowledge.")


class AdaptivePlanner:
    name = "local-adaptive"
    initial_points = [(0.15, 0.15), (0.85, 0.85), (0.35, 0.65), (0.75, 0.35), (0.5, 0.5)]

    def propose(self, state: dict) -> Proposal:
        constraints = state["constraints"]
        last = state.get("last_outcome")
        failures = state.get("failures", [])
        failed_count = lambda point: sum(f["point"] == point for f in failures)
        if (last and last["status"] == "experiment_error" and failed_count(last["point"]) < 2
                and not validate_point(last["point"], constraints)):
            return Proposal(dict(last["point"]),
                            "The missing reading may be a transient measurement outage.",
                            "Repeat once to distinguish missing evidence from a poor setting.", "repeat")

        observations = state["observations"]
        eligible = [o for o in observations if feasible(o, constraints)]
        if eligible:
            latest = eligible[-1]
            confirmed = (len(observations) >= 2
                         and observations[-2]["point"] == latest["point"]
                         and observations[-2]["regime"] == latest["regime"]
                         and feasible(observations[-2], constraints)
                         and observations[-2]["result"]["productivity"] >= state["config"]["target"])
            if latest["result"]["productivity"] >= state["config"]["target"] and not confirmed:
                return Proposal(dict(latest["point"]),
                                "The target-reaching measurement may be reproducible.",
                                "Obtain a second reading before recording an observed target.", "repeat")

        tried = {(round(o["point"]["control_a"], 6), round(o["point"]["control_b"], 6)) for o in observations}
        for a, b in self.initial_points:
            point = {"control_a": min(a, constraints["max_control_a"]), "control_b": b}
            if (point["control_a"], point["control_b"]) not in tried and failed_count(point) < 2:
                return Proposal(point, "A broad initial survey can reveal promising settings.",
                                "Sample an unmeasured initial setting within current bounds.")

        if not eligible:
            return RandomPlanner().propose(state)

        best = max(eligible, key=lambda o: o["result"]["productivity"])
        a, b = best["point"]["control_a"], best["point"]["control_b"]
        for radius in (0.2, 0.1, 0.05, 0.025):
            for da, db in ((radius, 0), (0, radius), (-radius, 0), (0, -radius),
                           (radius, radius), (-radius, -radius), (radius, -radius), (-radius, radius)):
                candidate = (round(max(0, min(constraints["max_control_a"], a + da)), 6),
                             round(max(0, min(1.0, b + db)), 6))
                point = {"control_a": candidate[0], "control_b": candidate[1]}
                if candidate not in tried and failed_count(point) < 2:
                    return Proposal({"control_a": candidate[0], "control_b": candidate[1]},
                                    "A nearby setting may improve the best currently feasible observation.",
                                    "Explore an unmeasured neighbor; no simulator lookahead was used.", "refine")
        return RandomPlanner().propose(state)


def get_planner(name: str, benchmark: str = "synthetic", store=None, allow_paid=False) -> Planner:
    if name == "auto" and benchmark == "snar":
        from .providers.pool import AutoPlanner
        return AutoPlanner(store=store, allow_paid=allow_paid)
    if name == "meta" and benchmark == "snar":
        from .providers.meta import MetaPlanner
        return MetaPlanner(store=store, allow_paid=allow_paid)
    if name == "baseten" and benchmark == "snar":
        from .providers.baseten import BasetenPlanner
        return BasetenPlanner(store=store, allow_paid=allow_paid)
    if name == "fireworks" and benchmark == "snar":
        from .providers.fireworks import FireworksPlanner
        return FireworksPlanner(store=store, allow_paid=allow_paid)
    if name == "compass-search" and benchmark == "snar":
        from .science.optimizer import CompassSearchPlanner
        return CompassSearchPlanner()
    if name == "local-adaptive":
        if benchmark != "synthetic":
            raise ValueError("local-adaptive supports only the synthetic benchmark; use compass-search or random for SnAr.")
        return AdaptivePlanner()
    if name == "random":
        return RandomPlanner()
    raise ValueError("Unsupported planner/benchmark combination. Muse providers require the SnAr benchmark.")
