"""Version-2 experimental recipes: varied workloads, matched controls and fixed roles."""
import hashlib
import random

MIXES = {
    "balanced": {"transfer": .6, "balance": .25, "history": .15},
    "read-heavy": {"transfer": .25, "balance": .5, "history": .25},
    "write-heavy": {"transfer": .8, "balance": .1, "history": .1},
}
SCENARIOS = ("account-delay-250", "account-delay-700", "transfer-delay-700", "transfer-error")
PATTERNS = ("1", "4", "10", "variable")
PROFILES = ("pilot", "development", "healthy-train", "healthy-validation", "fault-development")


def design(profile, repeats, seed):
    if profile not in PROFILES or type(repeats) is not int or not 1 <= repeats <= 5:
        raise ValueError("Unknown profile or repeats outside 1..5")
    if type(seed) is not int or not 0 <= seed < 2**31 or profile == "pilot" and repeats != 1:
        raise ValueError("Invalid seed/pilot repetition")
    # The same explicit master seed cannot accidentally clone train and validation workloads.
    entropy = int.from_bytes(hashlib.sha256(f"collection-v2:{profile}:{seed}".encode()).digest(), "big")
    rng, result, used_seeds = random.Random(entropy), [], set()

    def new_seed():
        while True:
            value = rng.randrange(2**31)
            if value not in used_seeds:
                used_seeds.add(value)
                return value

    for repetition in range(1, repeats+1):
        groups = []
        scenario_order = list(SCENARIOS)
        rng.shuffle(scenario_order)
        mix_offset = rng.randrange(3)
        for index, pattern in enumerate(PATTERNS if profile != "pilot" else ("variable", "4")):
            duration = 120 if profile == "pilot" else 300
            mix_name = list(MIXES)[(index+repetition-1+mix_offset) % 3]
            if pattern == "variable":
                levels = rng.choice(((1, 10, 4), (4, 10, 1, 4, 10, 1), (10, 1, 4, 10), (1, 4, 10, 4, 1)))
            else:
                levels = (int(pattern),)
            step = duration//len(levels)
            workload = {"duration_seconds": duration, "warmup_seconds": 90 if profile == "pilot" else rng.choice((90, 120)),
                "mix_name": mix_name, "mix": MIXES[mix_name], "arrival_process": "jittered",
                "traffic": [{"start_seconds": i*step, "end_seconds": (i+1)*step, "rps": rate} for i, rate in enumerate(levels)]}
            base = {"recipe_version": 2, "repetition": repetition, "traffic_pattern": pattern, "workload": workload}
            roles = []
            if profile == "development":
                roles = ["train_candidate", "validation"]
            elif profile.startswith("healthy-"):
                roles = ["train_candidate" if profile == "healthy-train" else "validation"]
            for role in roles:
                groups.append([{**base, "scenario": "healthy", "role": role, "seed": new_seed(), "pair_id": None,
                    "condition": role, "comparison_window": None}])
            scenarios = ()
            if profile == "development":
                scenarios = (scenario_order[index],)
            elif profile == "fault-development":
                scenarios = SCENARIOS
            elif profile == "pilot":
                scenarios = ("account-delay-250" if index == 0 else "transfer-error",)
            for scenario in scenarios:
                pair_id = f"r{repetition}-{pattern}-{scenario}"
                onset, length = (30, 30) if profile == "pilot" else (rng.choice((40, 60, 80)), rng.choice((30, 45, 60)))
                pair_seed = new_seed()
                pair = [{**base, "scenario": "healthy" if condition == "control" else scenario,
                    "paired_scenario": scenario, "role": "development_only", "seed": pair_seed,
                    "condition": condition, "pair_id": pair_id,
                    "comparison_window": {"start_seconds": onset, "duration_seconds": length}}
                    for condition in ("control", "treatment")]
                rng.shuffle(pair)
                groups.append(pair)
        rng.shuffle(groups)
        for group in groups:
            for row in group:
                result.append({**row, "ordinal": len(result)+1})
    return result


def config_for(row, campaign_name, profile):
    workload = row["workload"]
    fault = None
    if row["condition"] == "treatment":
        scenario = row["scenario"]
        kind = "error" if scenario == "transfer-error" else "delay"
        fault = {"target": "bank-account" if scenario.startswith("account") else "bank-transfer", "kind": kind,
            **row["comparison_window"]}
        if kind == "delay":
            fault["delay_ms"] = int(scenario.split("-")[-1])
    return {"schema": "bank-experiment/1.0", "name": f"collect-{row['ordinal']:03d}-{row['scenario']}",
        "seed": row["seed"], "warmup_seconds": workload["warmup_seconds"], "duration_seconds": workload["duration_seconds"],
        "max_in_flight": 32, "max_dispatch_lag_ms": 250, "mix": workload["mix"],
        "traffic": workload["traffic"], "arrival_process": workload["arrival_process"], "fault": fault,
        "partition": row["role"], "purpose": "collection_campaign_v2_"+profile,
        "lifecycle_group": campaign_name+f":session-{row['ordinal']:03d}", "lifecycle_condition": "fresh",
        "workload_family": row["traffic_pattern"], "workload_mix": workload["mix_name"],
        "comparison_group": campaign_name+":"+row["pair_id"] if row["pair_id"] else None,
        "comparison_condition": row["condition"], "comparison_window": row["comparison_window"]}


def diversity_report(rows, configs, plans):
    from collections import Counter, defaultdict
    from experiments.protocol import digest
    groups, by_hash = defaultdict(list), defaultdict(list)
    for row, config, plan in zip(rows, configs, plans):
        by_hash[digest(plan)].append(row)
        if row.get("pair_id"):
            groups[row["pair_id"]].append((row, config, digest(plan)))
    for pair in groups.values():
        if len(pair) != 2 or {r[0]["condition"] for r in pair} != {"control", "treatment"} or len({r[2] for r in pair}) != 1:
            raise ValueError("Matched control/treatment must use the identical request plan")
        if {r[0]["role"] for r in pair} != {"development_only"}:
            raise ValueError("A matched pair must stay in development_only")
    for group in by_hash.values():
        if len(group) > 1 and (len(group) != 2 or not group[0].get("pair_id") or len({r.get("pair_id") for r in group}) != 1):
            raise ValueError("Unintended duplicate request plan")
    return {"sessions": len(rows), "unique_request_plans": len(by_hash), "matched_pairs": len(groups),
        "intentional_control_treatment_duplicates": len(groups),
        "roles": dict(Counter(r["role"] for r in rows)),
        "mixes": dict(Counter(c["workload_mix"] for c in configs)),
        "traffic_families": dict(Counter(r["traffic_pattern"] for r in rows)),
        "warmup_seconds": sorted({c["warmup_seconds"] for c in configs}),
        "arrival_process": "bounded random jitter inside each request slot; not a production arrival model",
        "independence": "fresh application lifecycles; paired workloads and shared host/day remain dependent"}
