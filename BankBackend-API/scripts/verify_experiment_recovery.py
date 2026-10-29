"""Crash only this script's own experiment child; exercise guarded recovery."""
import json
import subprocess
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from experiments.engine import command, recover, utc, validate
from experiments.protocol import CONTROL, LOCK, REPO, atomic_json

if LOCK.exists():
    raise SystemExit("An experiment is already active; crash probe refused")
evidence = REPO.parent / "validation/experiment-pipeline"
evidence.mkdir(parents=True, exist_ok=True)
with (evidence / "crash-probe-process.log").open("w", encoding="utf-8") as output:
    child = subprocess.Popen(["rtk", "proxy", sys.executable, "scripts/experiment.py", "run",
        "--config", "experiments/configs/probe-cancellation.json"], cwd=REPO,
        stdout=output, stderr=subprocess.STDOUT)
    deadline = time.monotonic()+50
    run = None
    while time.monotonic() < deadline:
        if child.poll() is not None:
            raise RuntimeError("Probe child ended unexpectedly; inspect its log")
        if LOCK.exists():
            try:
                owner = json.loads(LOCK.read_text())
                candidate = Path(owner["run_path"]).resolve()
                manifest = json.loads((candidate / "manifest.json").read_text())
                receipt = json.loads((REPO / "experiments/receipts/bank-account.json").read_text())
                if manifest["config"]["name"] == "probe-cancellation" and receipt.get("leaseId") == manifest["fault_lease_id"] and receipt.get("hitCount", 0) >= 1:
                    run = candidate
                    break
            except (FileNotFoundError, ValueError, KeyError):
                pass
        time.sleep(.2)
    if run is None:
        raise RuntimeError("Probe did not reach an applied fault; no unrelated process was stopped")
    alive_refused = False
    try:
        recover(run)
    except RuntimeError as error:
        alive_refused = "still alive" in str(error)
    if not alive_refused:
        raise RuntimeError("Recovery did not refuse a living owner")
    # Ownership has been observed from the child created above. Stop that Python
    # PID, never an application/container or a process selected by a name match.
    pid = int(owner["pid"])
    command("powershell", "-NoProfile", "-Command", f"Stop-Process -Id {pid} -Force -ErrorAction Stop")
    child.wait(timeout=20)
    # Explicitly inject a torn final row, retaining the original log in recovery.
    with (run / "requests.jsonl").open("ab") as log:
        log.write(b'{"seq":')
    _, result = recover(run)
document = json.loads((run / "manifest.json").read_text())
check = validate(run)
control = json.loads((CONTROL / "account-fault.json").read_text())
proof = {"recorded_at_utc": utc(), "run_path": str(run), "actual_child_process_terminated": True,
    "tail_corruption_injected_for_recovery_test": True, "living_owner_recovery_refused": alive_refused,
    "partial_tail_preserved": (run / "requests-before-recovery.bin").exists(),
    "status": document["status"], "cleanup": document["cleanup"], "offline_validation": check,
    "fault_cleared": control.get("delayMs") == 0 and control.get("fail") is False,
    "lock_removed": not LOCK.exists()}
proof["passed"] = all((alive_refused, proof["partial_tail_preserved"], document["status"] == "recovered_partial",
    document.get("request_tail_recovered"), document["cleanup"]["passed"], proof["fault_cleared"],
    proof["lock_removed"], check["integrity_passed"], not result["passed"]))
atomic_json(evidence / "crash-recovery.json", proof)
print(json.dumps(proof))
raise SystemExit(0 if proof["passed"] else 2)
