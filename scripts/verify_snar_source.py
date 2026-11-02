"""One-time, opt-in comparison of pinned Summit equations and Claude's RK4 cases.

Requires numpy and scipy in a separate review environment. Nothing is installed
or downloaded on import. --download-source explicitly fetches two fixed upstream
files; --source allows a previously downloaded source file instead.

This runs ONLY the two equation methods, not an installed Summit distribution.
"""

import argparse
import ast
import hashlib
import importlib.util
import json
import platform
from pathlib import Path
import time
from urllib.request import urlopen


COMMIT = "1de682d05e97adcfb96cd8376e876cef2d6160d3"
BASE = "https://raw.githubusercontent.com/sustainable-processes/summit/" + COMMIT
SOURCE_URL = BASE + "/summit/benchmarks/snar.py"
LICENSE_URL = BASE + "/LICENSE"
SOURCE_SHA256 = "b0afc0b6db89146ecf8ec51252c4e58c0b7e6ad5e1bdb1a8bb3958a0f2c1dd4e"


def load_equation_class(source, np, solve_ivp):
    tree = ast.parse(source)
    original = next(node for node in tree.body if isinstance(node, ast.ClassDef) and node.name == "SnarBenchmark")
    methods = [node for node in original.body if isinstance(node, ast.FunctionDef)
               and node.name in ("_integrate_equations", "_integrand")]
    if len(methods) != 2:
        raise ValueError("Pinned source does not contain the expected equation methods.")
    isolated = ast.ClassDef(name="UpstreamEquations", bases=[], keywords=[], body=methods, decorator_list=[])
    module = ast.fix_missing_locations(ast.Module(body=[isolated], type_ignores=[]))
    namespace = {"np": np, "solve_ivp": solve_ivp}
    exec(compile(module, SOURCE_URL, "exec"), namespace)
    return namespace["UpstreamEquations"]


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    sources = parser.add_mutually_exclusive_group(required=True)
    sources.add_argument("--download-source", action="store_true")
    sources.add_argument("--source", type=Path)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    # Optional dependencies are deliberately outside the core application.
    import numpy as np
    import scipy
    from scipy.integrate import solve_ivp

    if args.output.exists():
        parser.error("Output already exists; use a new filename to preserve review evidence.")
    if args.download_source:
        with urlopen(SOURCE_URL, timeout=30) as response:
            source_bytes = response.read()
        with urlopen(LICENSE_URL, timeout=30) as response:
            license_bytes = response.read()
    else:
        source_bytes = args.source.read_bytes()
        license_bytes = None
    if hashlib.sha256(source_bytes).hexdigest() != SOURCE_SHA256:
        raise ValueError("Source checksum differs from the reviewed pinned equation file.")
    equation_class = load_equation_class(source_bytes.decode("utf-8"), np, solve_ivp)
    root = Path(__file__).resolve().parents[1]
    spec = importlib.util.spec_from_file_location("snar_reference", root / "tests/test_science_reference.py")
    reference = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(reference)
    cases = []
    for name, (point, _) in reference.REFERENCE.items():
        benchmark = equation_class()
        benchmark.noise_level = 0
        benchmark.rng = np.random.default_rng(0)
        start = time.perf_counter()
        native_sty, native_waste, _ = benchmark._integrate_equations(*point)
        elapsed_ms = 1000 * (time.perf_counter() - start)
        rk_sty, rk_waste, _ = reference.snar(*point)
        errors = {"sty": abs(float(native_sty) - rk_sty) / max(abs(rk_sty), 1e-12),
                  "e_factor": abs(float(native_waste) - rk_waste) / max(abs(rk_waste), 1e-12)}
        cases.append({"name": name, "point": dict(zip(("tau", "equiv_pldn", "conc_dfnb", "temperature"), point)),
                      "upstream_equation_result": {"sty": float(native_sty), "e_factor": float(native_waste)},
                      "independent_rk4_result": {"sty": rk_sty, "e_factor": rk_waste},
                      "relative_error": errors, "upstream_wall_ms": elapsed_ms,
                      "within_one_percent": all(error <= 0.01 for error in errors.values())})
    result = {"kind": "pinned_source_equation_crosscheck", "source_url": SOURCE_URL,
              "source_commit": COMMIT, "source_sha256": hashlib.sha256(source_bytes).hexdigest(),
              "source_downloaded_from_pinned_url": bool(args.download_source),
              "python": platform.python_version(), "numpy": np.__version__, "scipy": scipy.__version__,
              "solver": "scipy.integrate.solve_ivp with upstream default tolerances",
              "scope": "Only upstream _integrate_equations/_integrand; full Summit package and PyPI equality unverified.",
              "all_cases_within_one_percent": all(case["within_one_percent"] for case in cases), "cases": cases}
    args.output.parent.mkdir(parents=True, exist_ok=True)
    source_dir = args.output.parent / "upstream"
    source_dir.mkdir(exist_ok=True)
    (source_dir / "snar.py").write_bytes(source_bytes)
    if license_bytes:
        (source_dir / "LICENSE").write_bytes(license_bytes)
    args.output.write_text(json.dumps(result, indent=2, allow_nan=False) + "\n", encoding="utf-8")
    print(json.dumps(result, indent=2))
    return 0 if result["all_cases_within_one_percent"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
