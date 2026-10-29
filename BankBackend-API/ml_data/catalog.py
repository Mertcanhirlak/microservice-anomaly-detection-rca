import hashlib
import json
from collections import Counter


def partition_catalog(cases):
    """Whole sessions first. Overlapping intervals in a system remain together."""
    result = []
    for system in sorted({case["system"] for case in cases}):
        groups = []
        for case in sorted((row for row in cases if row["system"] == system), key=lambda row: row["time_start"]):
            if not groups or case["time_start"] > groups[-1]["end"]:
                groups.append({"end": case["time_end"], "cases": []})
            group = groups[-1]
            group["cases"].append(case)
            group["end"] = max(group["end"], case["time_end"])
        for group in groups:
            names = sorted(case["case"] for case in group["cases"])
            group_id = system+"-"+hashlib.sha256("\n".join(names).encode()).hexdigest()[:16]
            roles = {({1: "train", 2: "validation", 3: "test"}[case["repetition"]]
                if case["dataset"] == "RE2-OB" else "external_pending" if case["dataset"] == "RE2-TT" else "development_only")
                for case in group["cases"]}
            role = next(iter(roles)) if len(roles) == 1 else "quarantined_overlap_role_conflict"
            for case in group["cases"]:
                result.append({"session_id": "rcaeval:"+case["case"], "dataset": case["dataset"], "case": case["case"],
                    "split_group": group_id, "role": role, "repetition": case["repetition"],
                    "start_unix_ns": case["time_start"]*1_000_000_000, "end_unix_ns": (case["time_end"]+1)*1_000_000_000,
                    "healthy_prefix_available": case["normal_timesteps"] > 0, "trace_declared_available": case["has_traces"]})
    return sorted(result, key=lambda row: row["session_id"])
