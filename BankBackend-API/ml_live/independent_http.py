"""Balanced independent Account/Risk HTTP study design and host identity."""

from collections import Counter
import platform
import re

from experiments.engine import command


SCOPE = "independent_http_503_trace_loss_validation"
CELLS = (
    ("account-balanced", "bank-account", 8, "balanced"),
    ("risk-write-heavy", "bank-risk", 10, "write-heavy"),
    ("account-write-heavy", "bank-account", 10, "write-heavy"),
    ("risk-balanced", "bank-risk", 8, "balanced"),
)
ROUND_ORDER = ((0, 1, 2, 3), (1, 3, 0, 2), (2, 3, 1, 0))


def pairs():
    for index, order in enumerate(ROUND_ORDER):
        for cell in order:
            label, target, rate, mix = CELLS[cell]
            treatment_first = (index + cell) % 2 == 1
            conditions = ("treatment", "control") if treatment_first else ("control", "treatment")
            yield {
                "round": index + 1,
                "cell": label,
                "pair_id": f"round-{index + 1}-{label}",
                "case": {"target": target, "kind": "error", "scope": "transfer", "rate": rate, "mix": mix},
                "conditions": conditions,
            }


def verify_rows(rows):
    expected = [dict(round=pair["round"], cell=pair["cell"], pair_id=pair["pair_id"],
                     case=pair["case"], condition=condition)
                for pair in pairs() for condition in pair["conditions"]]
    if len(rows) != len(expected):
        return False
    if any(row.get("ordinal") != index or any(row.get(k) != value for k, value in slot.items())
           for index, (row, slot) in enumerate(zip(rows, expected, strict=True), 1)):
        return False
    seeds = Counter(row["seed"] for row in rows)
    return len(seeds) == 12 and all(type(seed) is int and count == 2 for seed, count in seeds.items())


def host_profile():
    # Emit only the scheme ID from the localized Windows powercfg output.
    scheme = command("powershell", "-NoProfile", "-NonInteractive", "-Command",
                     r"[regex]::Match((powercfg /getactivescheme | Out-String),'[0-9a-fA-F-]{36}').Value")
    if not re.fullmatch(r"[0-9a-fA-F]{8}(?:-[0-9a-fA-F]{4}){3}-[0-9a-fA-F]{12}", scheme):
        raise ValueError("Could not identify the active Windows power scheme")
    cpus, memory, cgroup, version = command(
        "docker", "info", "--format", "{{.NCPU}}|{{.MemTotal}}|{{.CgroupVersion}}|{{.ServerVersion}}").split("|")
    if int(cpus) <= 0 or int(memory) <= 0 or cgroup != "2" or not version:
        raise ValueError("Could not identify effective Docker resources")
    return {"windows_version": platform.version(), "power_scheme": scheme.lower(), "docker_cpus": int(cpus),
            "docker_memory_bytes": int(memory), "docker_cgroup_version": cgroup, "docker_version": version}
