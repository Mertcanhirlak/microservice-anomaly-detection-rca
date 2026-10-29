"""Pure event-time aggregation. No labels, fitted state, or future samples."""
import json
import math
from collections import defaultdict

NS = 1_000_000_000


def quantile(values, fraction):
    if not values:
        return None
    ordered = sorted(values)
    return ordered[max(0, math.ceil(len(ordered)*fraction)-1)]


def histogram_quantile(bounds, buckets, fraction, minimum):
    total = sum(buckets)
    if total < minimum:
        return None
    target, cumulative, lower = total*fraction, 0, 0.
    for index, count in enumerate(buckets):
        if cumulative+count >= target and count:
            if index >= len(bounds):
                return None  # Upper infinity bucket cannot give a finite estimate.
            return lower+(bounds[index]-lower)*(target-cumulative)/count
        cumulative += count
        if index < len(bounds):
            lower = bounds[index]
    return None


def counter_delta(previous, current, maximum_gap_ns):
    if previous is None:
        return None, "first_observation"
    elapsed = current[0]-previous[0]
    if elapsed <= 0:
        return None, "non_increasing_time"
    if elapsed > maximum_gap_ns:
        return None, "observation_gap"
    difference = current[1]-previous[1]
    if difference < 0:
        return None, "counter_reset"
    return (difference, elapsed), None


class EventBins:
    def __init__(self, origin, source, policy):
        self.origin, self.source, self.policy = origin, source, policy
        self.width = policy["window_seconds"]*NS
        self.gap = policy["max_metric_gap_seconds"]*NS
        self.bins = defaultdict(lambda: {"values": defaultdict(list), "rates": defaultdict(list),
            "latencies": [], "status": [], "untyped_latencies": [], "histograms": {},
            "issues": defaultdict(int), "instances": set(), "last": {}, "counts": defaultdict(int)})
        self.previous = {}

    def index(self, time):
        # (start, end], preserving an exactly-on-boundary observation at its end.
        return (time-self.origin-1)//self.width

    def touch(self, service, timestamp, name, instance=None):
        bucket = self.bins[service, self.index(timestamp)]
        if instance:
            bucket["instances"].add(instance)
        return bucket

    @staticmethod
    def mark(bucket, name, timestamp):
        bucket["last"][name] = max(timestamp, bucket["last"].get(name, timestamp))

    def metric(self, row):
        timestamp, service = row["timestamp_unix_ns"], row["service"]
        if self.source != "bank":
            if row["metric"] not in self.policy["rcaeval_native_metrics"]:
                return
            name = "native."+row["metric"]
            bucket = self.touch(service, timestamp, name)
            if row["observed"]:
                value = row["value_int"] if row["value_int"] is not None else row["value_float"]
                if value is not None:
                    bucket["values"][name].append(value)
                    self.mark(bucket, name, timestamp)
            else:
                bucket["issues"]["explicit_missing_native"] += 1
            return
        names = {"bank.process.cpu.time": "cpu_cores", "bank.process.memory": "memory_bytes",
            "bank.requests": "request_rate", "bank.request.duration": "histogram_latency_p95_seconds"}
        if row["metric"] not in names:
            return
        name = names[row["metric"]]
        bucket = self.touch(service, timestamp, name, row.get("instance"))
        if not row["observed"]:
            bucket["issues"]["explicit_missing_metric"] += 1
            return
        expected_unit = {"cpu_cores": "s", "memory_bytes": "By", "request_rate": "{request}", "histogram_latency_p95_seconds": "s"}[name]
        if row["unit"] != expected_unit:
            bucket["issues"]["unit_mismatch"] += 1
            return
        value = row["value_int"] if row["value_int"] is not None else row["value_float"]
        if name == "memory_bytes":
            if value is not None:
                bucket["values"][name].append(value)
                self.mark(bucket, name, timestamp)
            return
        key = tuple(row.get(field) for field in ("service", "instance", "metric", "unit", "scope_name", "scope_version", "start_unix_ns", "attributes_json"))
        previous = self.previous.get(key)
        current = (timestamp, row)
        self.previous[key] = current
        if name != "histogram_latency_p95_seconds":
            if row["temporality_raw"] != "2" or row["monotonic"] is not True or value is None:
                bucket["issues"]["unsupported_counter_semantics"] += 1
                return
            prior = None if previous is None else (previous[0], previous[1]["value_int"] if previous[1]["value_int"] is not None else previous[1]["value_float"])
            delta, issue = counter_delta(prior, (timestamp, value), self.gap)
            if issue:
                bucket["issues"][issue] += 1
                return
            bucket["rates"][name].append((key, delta[0], delta[1]))
            self.mark(bucket, name, timestamp)
            return
        distribution = json.loads(row["distribution_json"])
        bounds, counts = distribution["explicitBounds"], [int(v) for v in distribution["bucketCounts"]]
        if len(counts) != len(bounds)+1 or sum(counts) != int(distribution["count"]):
            bucket["issues"]["invalid_histogram"] += 1
            return
        if row["temporality_raw"] == "2":
            if previous is None:
                bucket["issues"]["first_histogram_observation"] += 1
                return
            before = json.loads(previous[1]["distribution_json"])
            if bounds != before["explicitBounds"]:
                bucket["issues"]["histogram_boundary_change"] += 1
                return
            interval = timestamp-previous[0]
            counts = [value-int(prior) for value, prior in zip(counts, before["bucketCounts"])]
        elif row["temporality_raw"] == "1":
            interval = timestamp-row["start_unix_ns"]
        else:
            bucket["issues"]["unsupported_histogram_temporality"] += 1
            return
        if interval <= 0 or interval > self.gap or any(count < 0 for count in counts):
            bucket["issues"]["histogram_reset_or_gap"] += 1
            return
        identity = (row.get("scope_name"), row.get("scope_version"), tuple(bounds))
        target = bucket["histograms"].setdefault(identity, [0]*len(counts))
        for index, count in enumerate(counts):
            target[index] += count
        self.mark(bucket, name, timestamp)

    def span(self, row):
        if row["duration_ns"] is None:
            return
        ended = row["start_unix_ns"]+row["duration_ns"]
        if row["duration_ns"] < 0:
            raise ValueError("Negative span duration")
        bucket = self.touch(row["service"], ended, "trace", row.get("instance"))
        if self.source == "bank":
            if row["kind"] != 2 or row.get("scope_name") != self.policy["bank_server_scope"]:
                return
            bucket["latencies"].append(row["duration_ns"]/NS)
            bucket["status"].append(row["error_observed"])
            self.mark(bucket, "trace", ended)
            if row["error_observed"] is not None:
                self.mark(bucket, "trace_error_fraction", ended)
        else:
            # Unknown kind and sampling: no inferred server request/error rate.
            bucket["untyped_latencies"].append(row["duration_ns"]/NS)
            self.mark(bucket, "untyped_span", ended)

    def summarize(self, service, index):
        bucket = self.bins.get((service, index))
        if bucket is None:
            return {}, {"issues": {}, "instances": [], "last": {}, "counts": {}}
        issues = dict(bucket["issues"])
        values = {name: sum(samples)/len(samples) for name, samples in bucket["values"].items() if samples}
        counts = {name: len(samples) for name, samples in bucket["values"].items()}
        for name, entries in bucket["rates"].items():
            grouped = defaultdict(lambda: [0, 0])
            generations = defaultdict(set)
            for key, difference, elapsed in entries:
                grouped[key][0] += difference
                grouped[key][1] += elapsed
                generations[(key[0], key[2], key[-1])].add(key)
            if any(len(items) > 1 for items in generations.values()):
                values[name] = None
                issues["mixed_counter_generations"] = issues.get("mixed_counter_generations", 0)+1
                continue
            rates = [difference/(elapsed/NS) for difference, elapsed in grouped.values() if elapsed]
            values[name] = sum(rates) if name == "request_rate" else sum(difference for _, difference, _ in entries)/(sum(elapsed for _, _, elapsed in entries)/NS)
            counts[name] = len(entries)
        latencies, untyped = bucket["latencies"], bucket["untyped_latencies"]
        minimum = self.policy["minimum_quantile_observations"]
        if self.source == "bank":
            values["trace_latency_p50_seconds"] = quantile(latencies, .5)
            values["trace_latency_p95_seconds"] = quantile(latencies, .95) if len(latencies) >= minimum else None
            values["trace_server_rate"] = len(latencies)/self.policy["window_seconds"] if latencies else None
            known = [value for value in bucket["status"] if value is not None]
            values["trace_error_fraction"] = sum(known)/len(known) if known else None
            values["trace_status_coverage"] = len(known)/len(latencies) if latencies else None
            for name in ("trace_latency_p50_seconds", "trace_latency_p95_seconds", "trace_server_rate"):
                counts[name] = len(latencies)
            counts["trace_error_fraction"] = len(known)
            counts["trace_status_coverage"] = len(latencies)
            if len(bucket["histograms"]) == 1:
                identity, buckets = next(iter(bucket["histograms"].items()))
                values["histogram_latency_p95_seconds"] = histogram_quantile(identity[2], buckets, .95, minimum)
                counts["histogram_latency_p95_seconds"] = sum(buckets)
            elif bucket["histograms"]:
                values["histogram_latency_p95_seconds"] = None
        else:
            values["untyped_span_latency_p50_seconds"] = quantile(untyped, .5)
            values["untyped_span_latency_p95_seconds"] = quantile(untyped, .95) if len(untyped) >= minimum else None
            counts["untyped_span_latency_p50_seconds"] = len(untyped)
            counts["untyped_span_latency_p95_seconds"] = len(untyped)
        return values, {"issues": issues, "instances": sorted(bucket["instances"]), "last": dict(bucket["last"]), "counts": counts}


def session_windows(info, bins, services, capture_start_ns, policy):
    width = policy["window_seconds"]*NS
    history_count = policy["history_seconds"]//policy["window_seconds"]
    for index in range((info["end_unix_ns"]-info["start_unix_ns"])//width):
        asof = info["start_unix_ns"]+(index+1)*width
        for service in sorted(services):
            values, quality = bins.summarize(service, index)
            history = [bins.summarize(service, past) for past in range(index-history_count, index)]
            ready = capture_start_ns <= asof-width-policy["history_seconds"]*NS
            history_names = ("cpu_cores", "trace_latency_p50_seconds") if info["source"] == "bank" else tuple("native."+name for name in policy["rcaeval_native_metrics"])
            for name in history_names:
                samples = [entry[name] for entry, _ in history if entry.get(name) is not None]
                values["history_"+name] = sum(samples)/len(samples) if ready and len(samples) == history_count else None
                quality["counts"]["history_"+name] = len(samples)
                quality["last"]["history_"+name] = max((data["last"].get("trace" if name.startswith("trace_") else name, 0) for _, data in history), default=0) or None
            complete = all(values.get(name) is not None for name in policy["bank_candidate_features"])
            issues = quality["issues"]
            invalid = any(issues.get(name, 0) for name in ("observation_gap", "counter_reset", "non_increasing_time", "unit_mismatch", "unsupported_counter_semantics", "mixed_counter_generations"))
            eligible = info["source"] == "bank" and ready and complete and not invalid and len(quality["instances"]) <= 1 and values.get("trace_status_coverage") == 1
            yield {"session_id": info["session_id"], "service": service, "window_index": index,
                "window_start_unix_ns": asof-width, "asof_unix_ns": asof, "history_ready": ready,
                "eligible_for_bank_scoring": eligible, "values": values, "quality": quality}
