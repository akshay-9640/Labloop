"""Numerical optimizer-only baseline: bounded compass search (coordinate pattern search).

Method: Kolda, Lewis, Torczon, "Optimization by direct search", SIAM Review 45(3), 2003,
section 3 (compass search). Derivative-free; polls +/- step along each control around
the best observation, halves the step when every poll point has been tried.

Boundary rules (docs/SCIENCE_REVIEW.md, S03):
- Plans only from `state` evidence: observations, failures, rejections, constraints.
  It never imports or calls a simulator, so every evaluation is a metered engine attempt.
- `propose(state)` is a pure function of the state, so a resumed run makes the same choice.
- Works in the fixed normalized map (x - lower) / (upper - lower) of the domain's native
  bounds, but proposes native values clipped into the *current* constraint bounds.
- Ranking: feasible results first by primary objective, then infeasible by least violation
  (feasibility-first rule). Only observations inside the current bounds can be incumbents.
- A point that failed once is retried; after two failures it is skipped.
- When every step down to MIN_STEP is exhausted, restarts at a seeded random point.
Expected state shape is documented in docs/handoffs/CLAUDE.md.
"""

import random
import math

from ..planners import PlannerExhausted, Proposal
from .domain import control_bounds, violation

INITIAL_STEP, MAX_STEP, MIN_STEP = 0.25, 0.5, 1.0 / 1024


def _key(point, names):
    if (not isinstance(point, dict) or any(name not in point or isinstance(point[name], bool)
            or not isinstance(point[name], (int, float)) or not math.isfinite(point[name]) for name in names)):
        return None
    return tuple(round(float(point[n]), 6) for n in names)


class CompassSearchPlanner:
    name = "compass-search"

    def propose(self, state):
        domain, constraints = state["domain"], state["constraints"]
        names = [c["name"] for c in domain["controls"]]
        full = {c["name"]: (c["lower"], c["upper"]) for c in domain["controls"]}
        bounds = control_bounds(domain, constraints)
        primary = domain["primary_objective"]
        sign = 1 if next(o for o in domain["objectives"] if o["name"] == primary)["direction"] == "maximize" else -1

        def to_unit(p):
            return [(p[n] - full[n][0]) / (full[n][1] - full[n][0]) for n in names]

        def to_native(u):
            point = {}
            for n, x in zip(names, u):
                lo, hi = bounds[n]
                point[n] = round(min(hi, max(lo, full[n][0] + x * (full[n][1] - full[n][0]))), 6)
            return point

        def rank(o):
            v = violation(o["result"], domain, constraints)
            return (v == 0, sign * o["result"][primary] if v == 0 else -v)

        inside = lambda p: all(bounds[n][0] <= p[n] <= bounds[n][1] for n in names)
        failed = {}
        for f in state.get("failures", []):
            key = _key(f["point"], names)
            if key is not None:
                failed[key] = failed.get(key, 0) + 1
        done = {_key(o["point"], names) for o in state["observations"]}
        done |= {_key(r["point"], names) for r in state.get("rejections", []) if isinstance(r.get("point"), dict)}
        done |= {k for k, n in failed.items() if n >= 2}

        def offer(point, kind, hypothesis, rationale):
            key = _key(point, names)
            if key in done:
                return None
            if failed.get(key):
                return Proposal(point, "The previous failure at this setting may be transient.",
                                "Compass search retries a failed point once before skipping it.", "repeat")
            return Proposal(point, hypothesis, rationale, kind)

        # Replay incumbents in attempt order; on improvement the step becomes the move length.
        incumbent, step = None, INITIAL_STEP
        for o in sorted(state["observations"], key=lambda o: o["attempt"]):
            if inside(o["point"]) and (incumbent is None or rank(o) > rank(incumbent)):
                if incumbent is not None:
                    move = max(abs(a - b) for a, b in zip(to_unit(o["point"]), to_unit(incumbent["point"])))
                    step = min(MAX_STEP, max(MIN_STEP, move)) if move > 0 else step
                incumbent = o

        if incumbent is None:
            centre = to_native([((bounds[n][0] + bounds[n][1]) / 2 - full[n][0]) / (full[n][1] - full[n][0])
                                for n in names])
            p = offer(centre, "explore", "The centre of the current bounds is a neutral starting point.",
                      "Compass search start: no observation inside the current bounds yet.")
            if p:
                return p
        else:
            base = to_unit(incumbent["point"])
            while step >= MIN_STEP:
                for i, n in enumerate(names):
                    for direction in (1, -1):
                        u = list(base)
                        u[i] += direction * step
                        p = offer(to_native(u), "refine",
                                  "Moving %s by %+g (normalized) may improve the best observation." % (n, direction * step),
                                  "Compass poll around attempt %d at step %g; observed results only."
                                  % (incumbent["attempt"], step))
                        if p:
                            return p
                step /= 2

        rng = random.Random(state["config"]["seed"] * 7919 + state["attempts"])
        for _ in range(1000):
            p = offer(to_native([rng.random() for _ in names]), "explore",
                      "A new region may hold a better optimum than the converged one.",
                      "Compass search exhausted all steps; seeded random restart.")
            if p:
                return p
        raise PlannerExhausted("No untried point found after 1000 seeded draws.")
