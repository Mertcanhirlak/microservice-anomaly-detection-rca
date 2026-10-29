"""Offline audit of observed process lifecycles, beyond planned group labels."""
from collections import defaultdict


def audit_contexts(items, services):
    previous, image_ids, groups = None, None, defaultdict(set)
    host_observations, reused_pairs = [], 0
    for row, before, after, document in items:
        starts = {}
        images = {}
        for name in services:
            a, b, measured = before["stack"][name], after["stack"][name], document["stack_before"][name]
            if any(item["status"] != "running" for item in (a, b, measured)):
                raise ValueError("A required application was not running")
            if len({item["started_at"] for item in (a, b, measured)}) != 1:
                raise ValueError("Process lifecycle changed around/during a measured session")
            if len({item["image_id"] for item in (a, b, measured)}) != 1:
                raise ValueError("Application image changed around a measured session")
            starts[name], images[name] = a["started_at"], a["image_id"]
        if image_ids is not None and images != image_ids:
            raise ValueError("Application images differ between sessions")
        image_ids = images
        role = document["config"]["partition"]
        group = document["config"]["lifecycle_group"]
        if previous is not None:
            if row["condition"] == "reused":
                if starts != previous["starts"] or group != previous["group"]:
                    raise ValueError("A reused session does not share the preceding process lifecycle")
                reused_pairs += 1
            elif group == previous["group"] or any(starts[name] == previous["starts"][name] for name in services):
                raise ValueError("A fresh group did not restart every application")
        elif row["condition"] != "fresh":
            raise ValueError("The first session must start a fresh lifecycle group")
        groups[group].add(role)
        if len(groups[group]) != 1:
            raise ValueError("An observed lifecycle group crosses model roles")
        previous = {"starts": starts, "group": group}
        host_observations.extend(context["host"] for context in (before, after))
    available = [row for row in host_observations if row.get("available", True) and row.get("cpu_load_percent") is not None]
    return {"passed": True, "observed_lifecycle_groups": len(groups), "verified_reused_pairs": reused_pairs,
        "training_lifecycle_groups": sum(roles == {"train_candidate"} for roles in groups.values()),
        "validation_lifecycle_groups": sum(roles == {"validation"} for roles in groups.values()),
        "test_lifecycle_groups": sum(roles == {"test"} for roles in groups.values()),
        "host_snapshots": len(host_observations), "available_host_cpu_snapshots": len(available),
        "snapshot_cpu_load_percent_range": [min(row["cpu_load_percent"] for row in available), max(row["cpu_load_percent"] for row in available)] if available else None,
        "interpretation": "Point snapshots and process identities; shared host/day/DB effects remain"}
