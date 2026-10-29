"""Enrich early pilot provenance outside its sealed directory, only on exact hash match."""
import hashlib
import json
import sys
import zipfile
from pathlib import Path

repo = Path(__file__).resolve().parents[1]
run = Path(sys.argv[1]).resolve()
if not run.is_relative_to((repo / "experiments/runs").resolve()):
    raise SystemExit("Expected a run inside this workspace")
manifest = json.loads((run / "manifest.json").read_text())
contents = {}
excluded_tests = {}
for name, expected in manifest["source"]["files_sha256"].items():
    if name.startswith(("experiments/tests/", "BankBackend.Tests/")):
        excluded_tests[name] = expected
        continue
    path = (repo / name).resolve()
    if not path.is_relative_to(repo):
        raise ValueError("Source path escaped repository")
    data = path.read_bytes()
    if hashlib.sha256(data).hexdigest() != expected:
        raise ValueError("Source has changed; cannot reconstruct original file: " + name)
    contents[name] = data
directory = repo.parent / "validation/experiment-pipeline/source-snapshots"
directory.mkdir(parents=True, exist_ok=True)
output = directory / (manifest["run_id"] + ".zip")
with zipfile.ZipFile(output, "w", zipfile.ZIP_DEFLATED) as archive:
    archive.writestr("provenance.json", json.dumps({"run_id": manifest["run_id"], "scope": "runtime sources; non-executed test sources excluded", "excluded_tests": excluded_tests}, indent=2))
    for name, data in contents.items():
        archive.writestr(name, data)
print(json.dumps({"run": manifest["run_id"], "files": len(contents), "source_bundle": str(output), "sha256": hashlib.sha256(output.read_bytes()).hexdigest()}))
