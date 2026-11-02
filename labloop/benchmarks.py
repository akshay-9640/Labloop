"""Offline smoke-test environment. This is NOT a chemistry model."""

import math
import random
from typing import Dict, Protocol


class ExperimentFailure(RuntimeError):
    """An experiment failed to produce a measurement."""


class Benchmark(Protocol):
    name: str

    def measure(self, point: Dict[str, float], attempt: int, seed: int) -> Dict[str, float]:
        ...


class SyntheticProcess:
    """Two dimensionless controls, synthetic productivity and waste.

    This smooth, invented function exists to test execution and recovery.
    Its outputs cannot support claims about an actual chemical process.
    Measurement noise is reproducible by run seed and attempt number.
    """

    name = "synthetic-process-v1"

    def __init__(self, fail_on_attempt: int = 0):
        self.fail_on_attempt = fail_on_attempt

    def measure(self, point: Dict[str, float], attempt: int, seed: int) -> Dict[str, float]:
        if attempt == self.fail_on_attempt:
            raise ExperimentFailure("Injected measurement outage; no measurement was produced.")
        a, b = point["control_a"], point["control_b"]
        productivity = 0.15 + 0.75 * math.exp(-((a - 0.65) ** 2 / 0.04 + (b - 0.55) ** 2 / 0.08))
        waste = 0.08 + 0.45 * a * a + 0.18 * b
        noise = random.Random(seed * 100003 + attempt).gauss(0.0, 0.004)
        return {"productivity": round(max(0.0, min(1.0, productivity + noise)), 6),
                "waste": round(waste, 6)}


def validate_point(point, constraints) -> str:
    if not isinstance(point, dict) or set(point) != {"control_a", "control_b"}:
        return "Expected exactly control_a and control_b."
    for name in ("control_a", "control_b"):
        value = point[name]
        if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value):
            return name + " must be a finite number."
        upper = constraints["max_control_a"] if name == "control_a" else 1.0
        if not 0.0 <= value <= upper:
            return name + " is outside the current allowed range."
    return ""


def validate_measurement(result) -> str:
    if not isinstance(result, dict) or set(result) != {"productivity", "waste"}:
        return "Measurement must contain exactly productivity and waste."
    for value in result.values():
        if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value):
            return "Measurement values must be finite numbers."
        if not 0.0 <= value <= 1.0:
            return "Synthetic measurements must lie in [0, 1]."
    return ""


def feasible(observation, constraints) -> bool:
    return (not validate_point(observation["point"], constraints)
            and not validate_measurement(observation["result"])
            and observation["result"]["waste"] <= constraints["max_waste"])
