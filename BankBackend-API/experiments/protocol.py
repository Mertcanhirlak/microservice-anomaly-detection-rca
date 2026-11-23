import hashlib
import json
import math
import random
import time
import uuid
from pathlib import Path

SCHEMA = "bank-experiment/1.0"
SERVICES = {"bank-gateway", "bank-transfer", "bank-account", "bank-customer", "bank-risk"}
REPO = Path(__file__).resolve().parents[1]
RUNS = REPO / "experiments/runs"
CONTROL = REPO / "experiments/control"
ARCHIVE = REPO / "experiments/archive"
LOCK = CONTROL / "experiment.lock"


def canonical(value):
    return json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=False, allow_nan=False)


def digest(value):
    return hashlib.sha256(canonical(value).encode()).hexdigest()


def atomic_json(path, document):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_name(path.name + "." + uuid.uuid4().hex + ".tmp")
    temporary.write_text(json.dumps(document, indent=2, ensure_ascii=False, allow_nan=False), encoding="utf-8")
    try:
        for attempt in range(7):
            try:
                temporary.replace(path)
                return
            except PermissionError:
                # Windows Docker bind mounts can briefly hold a reader without
                # delete sharing. Never expose a partially written control file.
                if attempt == 6:
                    raise
                time.sleep(min(.025 * 2**attempt, .4))
    finally:
        temporary.unlink(missing_ok=True)


def load_config(path):
    config = json.loads(Path(path).read_text(encoding="utf-8-sig"))
    if config.get("schema") != SCHEMA:
        raise ValueError("Unsupported configuration schema")
    duration = config.get("duration_seconds", 0)
    warmup = config.get("warmup_seconds", 10)
    if not isinstance(duration, int) or not 30 <= duration <= 900 or not isinstance(warmup, int) or not 5 <= warmup <= 120:
        raise ValueError("Duration must be 30..900 and warmup 5..120 seconds")
    lead_in = config.get("warmup_lead_in_seconds", 0)
    if type(lead_in) is not int or not 0 <= lead_in < warmup:
        raise ValueError("Warmup lead-in must fit within warmup")
    if not isinstance(config.get("seed"), int):
        raise ValueError("An integer random seed is required")
    if config.get("arrival_process", "regular") not in {"regular", "jittered"}:
        raise ValueError("arrival_process must be regular or jittered")
    workers = config.get("max_in_flight", 8)
    cpu_study = config.get("purpose") == "matched_cpu_quota_v1" and config.get("partition") == "development_only"
    worker_limit = 96 if cpu_study else 32
    if not isinstance(workers, int) or not 1 <= workers <= worker_limit:
        raise ValueError(f"max_in_flight must be 1..{worker_limit}")
    mix = config.get("mix", {})
    if set(mix) != {"transfer", "balance", "history"} or any(not isinstance(v, (int, float)) or not math.isfinite(v) or v < 0 for v in mix.values()) or abs(sum(mix.values()) - 1) > 1e-9 or mix["transfer"] <= 0:
        raise ValueError("mix must contain transfer/balance/history probabilities summing to one")
    cursor = 0
    segments = config.get("traffic", [])
    for segment in segments:
        if segment.get("start_seconds") != cursor or segment.get("end_seconds", 0) <= cursor or not 0.1 <= segment.get("rps", 0) <= 20:
            raise ValueError("Traffic segments must be contiguous, ordered, positive and 0.1..20 rps")
        cursor = segment["end_seconds"]
    if cursor != duration:
        raise ValueError("Traffic segments must cover the full measurement duration")
    fault = config.get("fault")
    if fault is not None:
        if fault.get("target") not in SERVICES or fault.get("kind") not in {"delay", "error", "cpu_quota"}:
            raise ValueError("Fault target/kind is not supported")
        if "scope" in fault and (fault["kind"] == "cpu_quota" or fault["scope"] not in ("business", "transfer")):
            raise ValueError("Unsupported application fault scope")
        if not 5 <= fault.get("start_seconds", 0) < duration or not 1 <= fault.get("duration_seconds", 0) <= 180 or fault["start_seconds"] + fault["duration_seconds"] > duration - 5:
            raise ValueError("Fault needs healthy prefix/recovery and a 1..180 second duration")
        if fault["kind"] == "delay" and not 1 <= fault.get("delay_ms", 0) <= 10000:
            raise ValueError("delay_ms must be 1..10000")
        if fault["kind"] == "cpu_quota" and (config.get("partition") != "development_only"
                or config.get("purpose") != "matched_cpu_quota_v1"
                or fault["target"] not in {"bank-account", "bank-transfer"}
                or type(fault.get("quota_us")) is not int or not 5000 <= fault["quota_us"] <= 40000):
            raise ValueError("CPU quota is restricted to the registered development runner")
    if "accept_zero_cpu_pressure" in config and not (config["accept_zero_cpu_pressure"] is True and cpu_study
            and fault and fault["kind"] == "cpu_quota" and fault["target"] == "bank-account"
            and 20_000 < fault["quota_us"] <= 40_000 and config.get("nominal_quota_us") == 60_000):
        raise ValueError("A no-pressure outcome requires a registered mild Account CPU configuration")
    config["warmup_seconds"] = warmup
    config["max_in_flight"] = workers
    config.setdefault("max_dispatch_lag_ms", 250)
    if not 1 <= config["max_dispatch_lag_ms"] <= 2000:
        raise ValueError("Dispatch lag bound must be 1..2000 ms")
    return config


def build_plan(config):
    rng = random.Random(config["seed"])
    timing_rng = random.Random(config["seed"] ^ 0x6A09E667)
    start = -config["warmup_seconds"]
    lead_in = config.get("warmup_lead_in_seconds", 0)
    segments = [{"start_seconds": start + lead_in, "end_seconds": 0, "rps": config["traffic"][0]["rps"]}, *config["traffic"]]
    if lead_in:
        segments.insert(0, {"start_seconds": start, "end_seconds": start + lead_in, "rps": 0.5})
    result = []
    actions, weights = zip(*sorted(config["mix"].items()))
    for segment in segments:
        for index in range(math.ceil((segment["end_seconds"] - segment["start_seconds"]) * segment["rps"])):
            offset = segment["start_seconds"] + index / segment["rps"]
            if config.get("arrival_process", "regular") == "jittered":
                offset += timing_rng.uniform(0, .8) / segment["rps"]
            if offset >= segment["end_seconds"]:
                continue
            result.append({"seq": len(result), "offset_ns": round(offset * 1e9),
                "action": rng.choices(actions, weights=weights)[0], "sender_ordinal": rng.randrange(2), "amount_cents": rng.randint(10, 500)})
    if len(result) > 10000:
        raise ValueError("This pilot runner caps a session at 10000 planned requests")
    if not any(row["action"] == "transfer" and row["offset_ns"] >= 0 for row in result):
        raise ValueError("Plan must include a measured transfer")
    return result


def request_identity(run_id, seq):
    namespace = uuid.UUID(run_id)
    trace_id = uuid.uuid5(namespace, "trace-" + str(seq)).hex
    parent_id = uuid.uuid5(namespace, "parent-" + str(seq)).hex[:16]
    return str(uuid.uuid5(namespace, "operation-" + str(seq))), trace_id, parent_id


def dispatch_allowed(now_ns, scheduled_ns, in_flight, maximum, lag_limit_ns):
    if now_ns - scheduled_ns > lag_limit_ns:
        return False, "dispatch_lag"
    if in_flight >= maximum:
        return False, "in_flight_limit"
    return True, None


def percentile(values, fraction):
    if not values:
        return None
    ordered = sorted(values)
    return ordered[max(0, math.ceil(len(ordered) * fraction) - 1)]
