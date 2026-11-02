"""One explicitly enabled Muse request, with private terminal key entry.

Run from a real terminal: python3 scripts/muse_smoke.py
Credentials exist only in this process and are not written to disk.
"""

import argparse
import getpass
import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from labloop.cli import main as labloop_main
from labloop.storage import RunStore


def main(argv=None):
    parser = argparse.ArgumentParser(description="Run one paid Muse smoke decision with a hidden key prompt")
    parser.add_argument("--provider", choices=["baseten", "fireworks"], default="baseten")
    parser.add_argument("--run-dir")
    args = parser.parse_args(argv)
    provider = args.provider
    label = provider.title()
    key_env = provider.upper() + "_API_KEY"
    default_name = "muse-verification-01" if provider == "baseten" else "fireworks-verification-01"
    run_dir = Path(args.run_dir) if args.run_dir else ROOT / "runs" / default_name
    if not sys.stdin.isatty():
        print("Run this command in an interactive terminal so key entry stays hidden.", file=sys.stderr)
        return 2
    try:
        existing = (run_dir / "memory.sqlite3").is_file()
        if existing:
            with RunStore(run_dir, read_only=True) as store:
                state = store.load()
            config = state["config"]
            if (state["status"] not in ("ready", "paused") or state["attempts"] != 0 or state["model_calls"] != 0
                    or config["planner"] != provider or config["benchmark"] != "snar"
                    or config["experiment_budget"] != 1 or config["max_model_calls"] != 1
                    or not 0 < config["model_budget_usd"] <= 1 or config["max_output_tokens"] > 2048):
                raise ValueError("This run is not an untouched one-request smoke test. Inspect its saved status before continuing.")
        print("This will allow at most one paid Muse request through " + label + ", with a $1 estimated local budget.")
        print("The key stays hidden and is not saved. Automatic retries are disabled.")
        secret = getpass.getpass("Paste your " + label + " API key, then press Enter: ").strip()
        if (not secret or any(c.isspace() for c in secret) or secret.lower().startswith(("http://", "https://"))
                or secret.startswith(("\"", "'"))):
            raise ValueError("Enter only the key value, without a link, Authorization prefix, spaces or quotes; no request was sent.")
        previous = os.environ.get(key_env)
        try:
            os.environ[key_env] = secret
            if existing:
                return labloop_main(["resume", "--run-dir", str(run_dir), "--steps", "1", "--allow-paid"])
            return labloop_main(["run", "--benchmark", "snar", "--planner", provider, "--run-dir", str(run_dir),
                                 "--budget", "1", "--steps", "1", "--model-budget-usd", "1", "--max-model-calls", "1",
                                 "--max-output-tokens", "2048", "--allow-paid"])
        finally:
            if previous is None:
                os.environ.pop(key_env, None)
            else:
                os.environ[key_env] = previous
    except (ValueError, OSError, EOFError) as exc:
        print("Error: " + str(exc), file=sys.stderr)
        return 2
    except KeyboardInterrupt:
        print("\nCancelled. Inspect the saved run before retrying if a request had already started.", file=sys.stderr)
        return 130


if __name__ == "__main__":
    raise SystemExit(main())
