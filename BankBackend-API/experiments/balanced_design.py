"""Recipe 3: complete traffic/mix coverage with role-isolated process blocks."""
import hashlib
import random
from collections import Counter, defaultdict

from experiments.collection_design import MIXES, PATTERNS
from experiments.protocol import digest

PROFILES = ("balanced-healthy", "balanced-pilot")


def design(profile, repeats, seed, collection_day=1):
    if profile not in PROFILES or type(repeats) is not int or not 1 <= repeats <= 5:
        raise ValueError("Unknown balanced profile/repeats")
    if type(seed) is not int or not 0 <= seed < 2**31 or type(collection_day) is not int or not 1 <= collection_day <= 30:
        raise ValueError("Invalid balanced seed or collection day (1..30)")
    if profile == "balanced-pilot" and repeats != 1:
        raise ValueError("Balanced pilot has exactly one four-session block design")
    entropy = int.from_bytes(hashlib.sha256(f"collection-v3:{profile}:{collection_day}:{seed}".encode()).digest(), "big")
    rng, rows, used = random.Random(entropy), [], set()
    for repetition in range(1, repeats+1):
        blocks = []
        for role_index, design_role in enumerate(("train_candidate", "validation")):
            cells = [(p, m) for p in PATTERNS for m in MIXES] if profile == "balanced-healthy" else [("1", "read-heavy"), ("10", "write-heavy")]
            by_state = {"fresh": [], "continuing": []}
            for pattern, mix in cells:
                parity = (PATTERNS.index(pattern)+list(MIXES).index(mix)+role_index+collection_day+repetition-2) % 2
                by_state["continuing" if parity else "fresh"].append((pattern, mix))
            for cells_of_state in by_state.values():
                rng.shuffle(cells_of_state)
            if len(by_state["fresh"]) != len(by_state["continuing"]):
                raise ValueError("Unbalanced process conditions")
            for index, (first, second) in enumerate(zip(by_state["fresh"], by_state["continuing"]), 1):
                block_id = f"day-{collection_day}:r{repetition}:{design_role}:block-{index:02d}"
                block = []
                for condition, (pattern, mix) in zip(("fresh", "continuing"), (first, second)):
                    while True:
                        session_seed = rng.randrange(2**31)
                        if session_seed not in used:
                            used.add(session_seed)
                            break
                    duration = 30 if profile == "balanced-pilot" else 300
                    levels = rng.choice(((1, 10, 4), (4, 10, 1, 4, 10, 1), (10, 1, 4, 10), (1, 4, 10, 4, 1))) if pattern == "variable" else (int(pattern),)
                    step = duration//len(levels)
                    block.append({"recipe_version": 3, "ordinal": 0, "repetition": repetition,
                        "collection_day": collection_day, "scenario": "healthy", "seed": session_seed,
                        "role": "development_only" if profile == "balanced-pilot" else design_role,
                        "design_role": design_role, "traffic_pattern": pattern, "mix_name": mix,
                        "condition": condition, "lifecycle_block": block_id,
                        "workload": {"duration_seconds": duration, "warmup_seconds": 90,
                            "mix": MIXES[mix], "arrival_process": "jittered",
                            "traffic": [{"start_seconds": i*step, "end_seconds": (i+1)*step, "rps": rate} for i, rate in enumerate(levels)]}})
                blocks.append(block)
        rng.shuffle(blocks)
        for block in blocks:
            for row in block:
                rows.append({**row, "ordinal": len(rows)+1})
    return rows


def config_for(row, name, profile):
    workload = row["workload"]
    config = {"schema": "bank-experiment/1.0", "name": f"balanced-{row['ordinal']:03d}-{row['condition']}",
        "seed": row["seed"], "warmup_seconds": workload["warmup_seconds"], "duration_seconds": workload["duration_seconds"],
        "max_in_flight": 32, "max_dispatch_lag_ms": 250, "mix": workload["mix"], "traffic": workload["traffic"],
        "arrival_process": "jittered", "fault": None, "partition": row["role"],
        "purpose": "collection_campaign_v3_"+profile, "lifecycle_group": name+":"+row["lifecycle_block"],
        "lifecycle_condition": row["condition"], "workload_family": row["traffic_pattern"], "workload_mix": row["mix_name"],
        "collection_day": row["collection_day"], "collection_design_role": row["design_role"],
        "comparison_group": None, "comparison_condition": row["condition"], "comparison_window": None}
    if "original_ordinal" in row:
        config["collection_original_ordinal"] = row["original_ordinal"]
    return config


def diversity_report(rows, configs, plans):
    groups = defaultdict(list)
    for row, config in zip(rows, configs):
        groups[config["lifecycle_group"]].append((row, config))
    for members in groups.values():
        if len(members) != 2 or [r[0]["condition"] for r in members] != ["fresh", "continuing"] or len({r[0]["role"] for r in members}) != 1:
            raise ValueError("A process block needs fresh then continuing captures in the same role")
        if members[1][0]["ordinal"] != members[0][0]["ordinal"]+1:
            raise ValueError("Process block captures must be consecutive")
    hashes = [digest(p) for p in plans]
    if len(set(hashes)) != len(hashes):
        raise ValueError("Every balanced capture must have a distinct request plan")
    return {"sessions": len(rows), "unique_request_plans": len(set(hashes)), "matched_pairs": 0,
        "roles": dict(Counter(r["role"] for r in rows)), "process_blocks": len(groups),
        "coverage": dict(Counter(f"{r['design_role']}|{r['traffic_pattern']}|{r['mix_name']}" for r in rows)),
        "runtime_coverage": dict(Counter(f"{r['design_role']}|{r['condition']}" for r in rows)),
        "condition_assignment": "Parity reverses each traffic/mix/role cell on the next collection-day index",
        "day_index_is_actual_calendar_evidence": False,
        "independence": "Two captures share one role-specific process lifecycle and preceding workload; fresh/continuing differences are descriptive, not paired causal effects",
        "continuing_means": "Applications have completed the preceding capture without restart; no hours-long uptime claim"}
