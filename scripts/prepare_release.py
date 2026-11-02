"""Prepare a separate source release for review; never creates/pushes a remote repo."""

import argparse
import hashlib
import json
import re
import sys
import tempfile
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from labloop.handoff import create_bundle


def prepare(output):
    destination = Path(output)
    if destination.exists():
        raise ValueError("Use a new release directory; previous releases are preserved.")
    with tempfile.TemporaryDirectory() as tmp:
        source = Path(tmp) / "source.zip"
        create_bundle("claude", source)
        with zipfile.ZipFile(source) as archive:
            entries = {}
            for name in archive.namelist():
                path = Path(name)
                if (path.parts[0] != "labloop" or ".." in path.parts or any(p in path.parts for p in (".local", ".git", "runs", "handoff-bundles"))
                        or path.suffix in (".key", ".sqlite3") or path.name.startswith(".env")):
                    raise ValueError("Unexpected private or unsafe release path.")
                relative = str(Path(*path.parts[1:]))
                if relative in ("NEXT_TASK.md", "CONTEXT_PACKET.md", "BUNDLE_MANIFEST.json"):
                    continue
                data = archive.read(name)
                if re.search(rb"https://share\.1password\.com/s#[A-Za-z0-9_-]{16,}", data):
                    raise ValueError("A one-time credential link must not enter a public release.")
                entries[relative] = data
    for name in ("LICENSE", "docs/PROJECT_OVERVIEW.md", "docs/COMPARISON.md", "docs/REVIEW_INTEGRATION.md", "docs/COMPARISON_PLAN_V2.json", "docs/COMPARISON_PLAN_V3.json", "docs/COMPARISON_PLAN_V4.json"):
        p = ROOT / name
        if p.is_file() and not p.is_symlink():
            entries[name] = p.read_bytes()
    # A public example has been deliberately exported from a known reviewed run.
    example = ROOT / "docs/dashboard-fixtures/muse-recorded-development.json"
    if example.is_file() and not example.is_symlink():
        entries["docs/dashboard-fixtures/muse-recorded-development.json"] = example.read_bytes()
    final_example = ROOT / "docs/dashboard-fixtures/muse-final-recovery.json"
    if final_example.is_file() and not final_example.is_symlink():
        entries["docs/dashboard-fixtures/muse-final-recovery.json"] = final_example.read_bytes()
    evidence_status = ("Final paid comparison completed; see docs/FINAL_RESULTS.md.\n"
                       if "docs/FINAL_RESULTS.md" in entries else "Final comparison evidence is not included.\n")
    entries["docs/RELEASE_STATUS.md"] = (
        "# Release status\n\nPrepared for review; not published or submitted.\n"
        + evidence_status + "Public repository publication and demo video remain pending.\n"
        "Keys, private provider storage and run databases are excluded.\n").encode()
    destination.mkdir(parents=True)
    for name, data in entries.items():
        p = destination / name
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_bytes(data)
    manifest = {"kind": "local_public_source_candidate_not_published", "files": {
        name: hashlib.sha256(data).hexdigest() for name, data in sorted(entries.items())},
        "excluded": ["private keys", ".local", ".env", "run databases", "portfolio source", "git history", "dependency caches"],
        "review_required": ["release contents", "public repository destination", "demo video", "submission links"]}
    (destination / "RELEASE_MANIFEST.json").write_text(json.dumps(manifest, indent=2) + "\n")
    return manifest


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--output", required=True)
    args = parser.parse_args()
    manifest = prepare(args.output)
    print("Local source candidate prepared: " + args.output)
    print("Files: " + str(len(manifest["files"])) + "; no remote repository, publication or submission created.")
