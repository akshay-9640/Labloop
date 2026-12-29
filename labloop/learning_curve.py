"""Learning curves from campaign logs: best feasible result vs experiments run.

A loop is a curve. This module turns recorded campaign evidence into the
best-so-far curve the rework document asks for, using only the standard
library so the chart can be regenerated anywhere the CLI runs.

Inputs, all recorded evidence (never model claims):
- an engine run directory containing state.json, or a state.json file;
- a dashboard snapshot JSON (docs/dashboard-fixtures/*.json shape), whose
  observations carry feasible_now flags computed at export time.

Feasibility for run states is recomputed with labloop.domains.feasible under
the run's final constraints, the same rule the dashboard summary uses.
"""

import json
import textwrap
from pathlib import Path
from xml.sax.saxutils import escape

from .domains import feasible, objective

_COLORS = ("#2563eb", "#d97706", "#6b7280", "#059669", "#dc2626", "#7c3aed")


def best_series_from_state(state):
    """[(attempt, best feasible primary objective)] from an engine run state."""
    item = objective(state)
    sign = 1 if item["direction"] == "maximize" else -1
    by_attempt = {o["attempt"]: o for o in state["observations"]}
    best, points = None, []
    for attempt in range(1, state["attempts"] + 1):
        observation = by_attempt.get(attempt)
        if observation is not None and feasible(observation, state):
            value = sign * observation["result"][item["name"]]
            if best is None or value > best:
                best = value
        if best is not None:
            points.append((attempt, best))
    return points


def best_series_from_snapshot(payload):
    """[(attempt, best feasible primary objective)] from a dashboard snapshot."""
    item = payload["summary"]["objective"]
    sign = 1 if item["direction"] == "maximize" else -1
    by_attempt = {o["attempt"]: o for o in payload["observations"]}
    best, points = None, []
    for attempt in range(1, payload["campaign"]["attempts"] + 1):
        observation = by_attempt.get(attempt)
        if observation is not None and observation.get("feasible_now"):
            value = sign * observation["result"][item["name"]]
            if best is None or value > best:
                best = value
        if best is not None:
            points.append((attempt, best))
    return points


def load_series(path):
    """Load one campaign log (run directory, state.json or dashboard snapshot)."""
    path = Path(path)
    if path.is_dir():
        path = path / "state.json"
    payload = json.loads(path.read_text(encoding="utf-8"))
    if "campaign" in payload and "observations" in payload:
        return best_series_from_snapshot(payload), payload["summary"]["objective"]
    if "config" in payload and "observations" in payload:
        return best_series_from_state(payload), objective(payload)
    raise ValueError("Unrecognized campaign log: " + str(path))


def series_payload(label, points, source):
    """JSON-able curve record with provenance, for the committed data file."""
    return {"label": label, "source": source,
            "points": [{"attempt": attempt, "best": value} for attempt, value in points],
            "final_best": points[-1][1] if points else None,
            "experiments": points[-1][0] if points else 0}


def render_svg(series, title, x_label, y_label, caption=""):
    """Render labelled best-so-far series as a standalone SVG string.

    series: list of (label, [(attempt, best), ...]) in draw order.
    """
    width, height = 920, 560
    left, right, top, bottom = 92, 196, 58, 116
    plot_w, plot_h = width - left - right, height - top - bottom
    all_points = [point for _, points in series for point in points]
    if not all_points:
        raise ValueError("No feasible measurements to plot.")
    x_max = max(attempt for attempt, _ in all_points)
    y_max = max(value for _, value in all_points) * 1.08

    def x(attempt):
        return left + (attempt - 1) / max(1, x_max - 1) * plot_w if x_max > 1 else left + plot_w / 2

    def y(value):
        return top + plot_h - value / y_max * plot_h

    out = ['<svg xmlns="http://www.w3.org/2000/svg" width="%d" height="%d" viewBox="0 0 %d %d" '
           'role="img" font-family="Helvetica, Arial, sans-serif">' % (width, height, width, height),
           '<rect width="%d" height="%d" fill="#ffffff"/>' % (width, height),
           '<text x="%d" y="30" font-size="17" font-weight="bold" fill="#111827">%s</text>'
           % (left, escape(title))]
    for i in range(6):
        value = y_max * i / 5
        out.append('<line x1="%d" y1="%.1f" x2="%d" y2="%.1f" stroke="#e5e7eb"/>'
                   % (left, y(value), left + plot_w, y(value)))
        out.append('<text x="%d" y="%.1f" font-size="11" fill="#374151" text-anchor="end">%s</text>'
                   % (left - 8, y(value) + 4, format(value, ",.0f")))
    for attempt in range(1, x_max + 1):
        if x_max <= 20 or attempt % 5 == 0 or attempt == x_max:
            out.append('<text x="%.1f" y="%d" font-size="11" fill="#374151" text-anchor="middle">%d</text>'
                       % (x(attempt), top + plot_h + 18, attempt))
    out.append('<rect x="%d" y="%d" width="%d" height="%d" fill="none" stroke="#9ca3af"/>'
               % (left, top, plot_w, plot_h))
    out.append('<text x="%d" y="%d" font-size="12" fill="#111827" text-anchor="middle">%s</text>'
               % (left + plot_w // 2, top + plot_h + 40, escape(x_label)))
    out.append('<text x="20" y="%d" font-size="12" fill="#111827" text-anchor="middle" '
               'transform="rotate(-90 20 %d)">%s</text>'
               % (top + plot_h // 2, top + plot_h // 2, escape(y_label)))
    legend_y = top + 6
    for index, (label, points) in enumerate(series):
        color = _COLORS[index % len(_COLORS)]
        coords = " ".join("%.1f,%.1f" % (x(attempt), y(value)) for attempt, value in points)
        out.append('<polyline points="%s" fill="none" stroke="%s" stroke-width="2.5"/>' % (coords, color))
        for attempt, value in points:
            out.append('<circle cx="%.1f" cy="%.1f" r="3" fill="%s"/>' % (x(attempt), y(value), color))
        final_attempt, final_value = points[-1]
        out.append('<line x1="%d" y1="%d" x2="%d" y2="%d" stroke="%s" stroke-width="3"/>'
                   % (left + plot_w + 16, legend_y - 4, left + plot_w + 40, legend_y - 4, color))
        out.append('<text x="%d" y="%d" font-size="12" fill="#111827">%s</text>'
                   % (left + plot_w + 46, legend_y, escape(label)))
        out.append('<text x="%d" y="%d" font-size="12" font-weight="bold" fill="%s">%s</text>'
                   % (left + plot_w + 46, legend_y + 16, color, format(final_value, ",.1f")))
        legend_y += 40
    if caption:
        lines = textwrap.wrap(caption, 118)
        for i, line in enumerate(lines):
            out.append('<text x="%d" y="%d" font-size="11" fill="#4b5563">%s</text>'
                       % (left, height - 13 * (len(lines) - i) - 4, escape(line)))
    out.append("</svg>")
    return "\n".join(out) + "\n"
