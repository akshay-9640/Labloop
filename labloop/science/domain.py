"""Helpers for `labloop.domain/0.1` descriptors (docs/SCIENCE.md section 10).

Constraint snapshots are lists of {"name", "op", "value", "unit", "source"}.
A constraint on a control name tightens that control's bounds; a constraint on an
objective name is an outcome limit. Only "<=" and ">=" are supported.
"""

import math

SCHEMA = "labloop.domain/0.1"
OPS = ("<=", ">=")


def control_bounds(domain, constraints=()):
    """Current {name: (lower, upper)} after applying control constraints."""
    bounds = {c["name"]: (float(c["lower"]), float(c["upper"])) for c in domain["controls"]}
    for c in constraints:
        if c["op"] not in OPS:
            raise ValueError("Unsupported constraint operator: " + repr(c["op"]))
        if c["name"] in bounds:
            lo, hi = bounds[c["name"]]
            bounds[c["name"]] = (lo, min(hi, c["value"])) if c["op"] == "<=" else (max(lo, c["value"]), hi)
            if bounds[c["name"]][0] > bounds[c["name"]][1]:
                raise ValueError("Constraint leaves no feasible range for " + c["name"])
    return bounds


def validate_point(point, domain, constraints=()):
    """Return "" if the point is valid native input, else the reason."""
    bounds = control_bounds(domain, constraints)
    if not isinstance(point, dict) or set(point) != set(bounds):
        return "Expected exactly these controls: " + ", ".join(sorted(bounds)) + "."
    for name, (lo, hi) in bounds.items():
        value = point[name]
        if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value):
            return name + " must be a finite number."
        if not lo <= value <= hi:
            return "%s=%r is outside the allowed range [%g, %g]." % (name, value, lo, hi)
    return ""


def violation(result, domain, constraints=()):
    """Relative amount by which a result breaks objective limits; 0.0 means feasible."""
    objectives = {o["name"] for o in domain["objectives"]}
    total = 0.0
    for c in constraints:
        if c["name"] in objectives:
            gap = result[c["name"]] - c["value"] if c["op"] == "<=" else c["value"] - result[c["name"]]
            total += max(0.0, gap) / max(abs(c["value"]), 1e-12)
    return total
