"""Source and context bundles for a model in another tool or browser chat."""

import hashlib
import json
import zipfile
from pathlib import Path

from .context import PROJECT_ROOT, build_packet


TARGET_PROMPTS = {"claude": "docs/prompts/CLAUDE_TASK.md", "mistral": "docs/prompts/MISTRAL_TASK.md"}


def create_bundle(target, output, run_dir=None):
    if target not in TARGET_PROMPTS:
        raise ValueError("Handoff target must be claude or mistral.")
    destination = Path(output)
    if destination.suffix.lower() != ".zip":
        raise ValueError("Handoff output must have a .zip extension.")
    if destination.exists():
        raise ValueError("Bundle already exists. Use a new filename to preserve the previous handoff.")
    root = PROJECT_ROOT
    files = [root / name for name in ("README.md", "LICENSE", "START_HERE.md", "AGENTS.md", "CLAUDE.md",
                                      "pyproject.toml", ".gitignore", "THIRD_PARTY_NOTICES.md", "docs/EVALUATION_PLAN.json", "docs/COMPARISON_PLAN.json")]
    for directory, pattern in (("labloop", "*.py"), ("tests", "*.py"), ("scripts", "*.py"), ("docs", "*.md")):
        files.extend(sorted((root / directory).rglob(pattern)))
    files.extend(sorted((root / "docs" / "verification").glob("*.json")))
    # Only these declared offline fixtures are public handoff inputs. Do not
    # recursively include arbitrary JSON files or run directories.
    files.extend(root / "docs" / "dashboard-fixtures" / name for name in
                 ("snar-empty.json", "snar-recovery.json", "snar-unattainable.json"))
    # Explicit public dashboard files only; no arbitrary web JSON, packages or secrets.
    files.extend(root / "web" / name for name in ("index.html", "styles.css", "app.js", "model.js", "README.md", "package.json",
                 "fixtures/snar-empty.json", "fixtures/snar-recovery.json", "fixtures/snar-unattainable.json",
                 "fixtures/synthetic-recovery.json", "tests/model.test.js", "tests/fixtures/hostile-strings.json",
                 "tests/fixtures/model-usage.json", "tests/fixtures/malformed.json", "tests/fixtures/unsupported-schema.json"))
    files.append(root / "scripts" / "check_dashboard_browser.mjs")
    # S10: Claude-written reference controls, needed to re-prepare the nine-case campaign.
    files.append(root / "scripts" / "public_repair_references.json")
    contents = {}
    for path in files:
        if path.is_file() and not path.is_symlink() and root.resolve() in path.resolve().parents:
            contents["labloop/" + str(path.relative_to(root))] = path.read_bytes()
    contents["labloop/CONTEXT_PACKET.md"] = build_packet(run_dir).encode("utf-8")
    contents["labloop/NEXT_TASK.md"] = (root / TARGET_PROMPTS[target]).read_bytes()
    manifest = {"target": target, "includes_selected_run_summary": bool(run_dir),
                "excluded": ["credentials", ".env files", "run databases", "git history", "dependency caches"],
                "files": {name: hashlib.sha256(data).hexdigest() for name, data in sorted(contents.items())}}
    contents["labloop/BUNDLE_MANIFEST.json"] = (json.dumps(manifest, indent=2) + "\n").encode("utf-8")
    destination.parent.mkdir(parents=True, exist_ok=True)
    # Exclusive creation prevents replacing an existing handoff even across processes.
    with destination.open("xb") as handle:
        with zipfile.ZipFile(handle, "w", compression=zipfile.ZIP_DEFLATED) as bundle:
            for name, data in sorted(contents.items()):
                bundle.writestr(name, data)
    return len(contents)
