"""Balanced, healthy-only collection under the accepted normal CPU quotas."""
from datetime import datetime, timedelta, timezone
import random

ISTANBUL = timezone(timedelta(hours=3))
QUOTAS = {"bank-account": 38000, "bank-transfer": 20000}
ROLES = {1: "calibration", 2: "validation"}
PROFILES = ("steady", "stepped")
WARMUPS = (72, 102)
REFERENCE = "20261104T120209Z-cpu-continuation-525d1680"


def local_date(unix_ns=None):
    if unix_ns is None:
        return datetime.now(ISTANBUL).date()
    return datetime.fromtimestamp(unix_ns / 1e9, ISTANBUL).date()


def specification(base, day):
    cases = [{**c, "dose": "nominal", "nominal_quota_us": QUOTAS[c["target"]]}
             for c in base["cases"] if c["dose"] == "strong"]
    return {**base, "cases": cases, "healthy_quota_day": day, "counter_pilot": True, "max_minutes": 125,
            "nominal_control_p95_ms": {"bank-account": 250, "bank-transfer": 600}}


def design(spec, seed):
    day = spec["healthy_quota_day"]
    rng = random.Random(seed)
    rows = []
    seeds = rng.sample(range((day - 1) * 2**30, day * 2**30), 12)
    for block in (1, 2):
        members = [(case, profile, warmup) for case in spec["cases"]
                   for i, (profile, warmup) in enumerate((p, w) for p in PROFILES for w in WARMUPS)
                   if case["target"] == "bank-account" or i % 2 == (block + day) % 2]
        rng.shuffle(members)
        for case, profile, warmup in members:
            ordinal = len(rows) + 1
            rows.append({"ordinal": ordinal, "case": case, "condition": "control", "profile": profile,
                         "warmup_seconds": warmup, "analysis_role": ROLES[day], "collection_day": day,
                         "pair_id": f"healthy-quota-day-{day}-{ordinal:02d}", "block": block,
                         "seed": seeds[ordinal - 1], "repetition": block})
    return rows


def configure(config, row, rate):
    config.update(warmup_seconds=row["warmup_seconds"], comparison_group=None,
                  workload_family=f"{row['profile']}-{rate}", quota_analysis_role=row["analysis_role"])
    if row["profile"] == "stepped":
        rates = (6, rate, 6, rate, rate, 6, rate)
        config["traffic"] = [{"start_seconds": 30 * i, "end_seconds": 30 * (i + 1), "rps": r}
                             for i, r in enumerate(rates)]
    return config
