"""Incremental event-time features with bounded history and immutable decisions."""

from collections import Counter, defaultdict
import heapq
import json

from experiments.cpu_counter_pilot import feature_rows
from experiments.protocol import REPO, SERVICES, canonical
from ml_api.inference import FEATURES, REQUEST_SCHEMA
from ml_data.windowing import EventBins, NS, session_windows
from ml_live.http_source import is_gateway_error, live_http_evidence
from ml_live.normalize import records

WIDTH = 10 * NS


class OffsetView:
    def __init__(self, bins, index):
        self.bins, self.index = bins, index

    def summarize(self, service, index):
        return self.bins.summarize(service, index + self.index)


class WindowStream:
    def __init__(self, origin, capture_start, generations=None, grace_seconds=15, max_pending=50000, *, retain_spans=False):
        if capture_start > origin or not 0 <= grace_seconds <= 30:
            raise ValueError("Invalid stream timing")
        self.origin, self.capture_start = origin, capture_start
        self.grace_ns, self.max_pending = grace_seconds * NS, max_pending
        self.policy = json.loads((REPO / "ml_data/feature_policy.json").read_text())
        self.bins = EventBins(origin, "bank", self.policy)
        self.generations = dict(generations or {})
        self.pending, self.sequence, self.closed = [], 0, -1
        self.seen, self.cpu, self.rates = {}, defaultdict(list), {}
        self.closed_spans = {} if retain_spans else None
        self.trace_conflicts, self.gateway_conflicts = {}, set()
        self.closed_conflicts = frozenset(), frozenset()
        self.http_status_conflicts = set()
        self.http_status_counts = None
        self.span_overflow_at = None
        self.invalid, self.notices = set(), []
        self.stats = Counter()

    @staticmethod
    def event_time(signal, row):
        return row["timestamp_unix_ns"] if signal == "metrics" else row["start_unix_ns"] + row["duration_ns"]

    @staticmethod
    def identity(signal, row):
        if signal == "traces":
            return signal, row["trace_id"], row["span_id"]
        return (signal, *(row.get(k) for k in ("service", "instance", "scope_name", "scope_version", "metric", "unit",
                                              "semantics", "timestamp_unix_ns", "attributes_json")))

    def feed(self, signal, row):
        at = self.event_time(signal, row)
        if at < self.capture_start:
            return
        if signal == "traces" and row["duration_ns"] < 0:
            raise ValueError("Negative span duration")
        key, value = self.identity(signal, row), canonical(row)
        previous = self.seen.get(key)
        if previous is not None:
            self.stats["duplicates"] += 1
            if previous[1] != value:
                wi = self.bins.index(at)
                self.invalid.add((row["service"], wi))
                self.notices.append({"kind": "conflicting_duplicate", "service": row["service"], "window_index": wi})
                if signal == "traces":
                    first_at, _, first_service = previous
                    first_index = self.bins.index(first_at)
                    if first_index > self.closed:
                        self.http_status_conflicts.add((first_service, first_index))
                    if self.closed_spans is not None:
                        self.record_http_conflict(row, first_at, at, wi)
            return
        self.seen[key] = at, value, row["service"]
        wi = self.bins.index(at)
        if self.closed >= 0 and wi <= self.closed:
            self.stats["late_records"] += 1
            self.invalid.add((row["service"], wi))
            if len(self.notices) < 100:
                self.notices.append({"kind": "late_after_close", "service": row["service"], "window_index": wi})
            return
        if len(self.pending) >= self.max_pending:
            raise ValueError("Live event buffer limit reached")
        heapq.heappush(self.pending, (at, self.sequence, signal, row))
        self.sequence += 1
        self.stats[signal + "_records"] += 1

    def record_http_conflict(self, row, first_at, conflicting_at, index):
        trace_id = row["trace_id"]
        self.trace_conflicts[trace_id] = max(first_at, conflicting_at, self.trace_conflicts.get(trace_id, first_at))
        if index > self.closed and is_gateway_error(row, self.policy["bank_server_scope"]):
            # A discarded copy can be the only Gateway 5xx observation in this trace.
            self.gateway_conflicts.add((index, trace_id))
        if max(len(self.trace_conflicts), len(self.gateway_conflicts)) > self.max_pending:
            raise ValueError("Live HTTP conflict buffer limit reached")

    def feed_document(self, signal, document):
        for row in records(document, signal):
            self.feed(signal, row)

    def feed_cpu(self, points):
        for row in points:
            wi = (row["observed_unix_ns"] - self.origin) // WIDTH
            if wi > self.closed:
                self.cpu[wi].append(row)
            elif wi >= 0:
                self.stats["late_cpu_points"] += 1

    def close(self, index):
        if index != self.closed + 1:
            raise ValueError("Windows must close once in order")
        start = self.origin + index * WIDTH
        asof = start + WIDTH
        lower = index - 6
        cutoff = self.origin + lower * WIDTH
        if self.closed_spans is not None:
            self.closed_spans = {key: row for key, row in self.closed_spans.items()
                                 if self.event_time("traces", row) >= cutoff}
        status_counts = {service: Counter() for service in SERVICES}
        while self.pending and self.pending[0][0] <= asof:
            at, _, signal, row = heapq.heappop(self.pending)
            (self.bins.metric if signal == "metrics" else self.bins.span)(row)
            if (signal == "traces" and at > start and row["service"] in status_counts
                    and row["kind"] == 2 and row.get("scope_name") == self.policy["bank_server_scope"]):
                counts = status_counts[row["service"]]
                counts["server_spans"] += 1
                status = int(row["status_raw"]) if row.get("status_protocol") == "http" else 0
                if 100 <= status < 600:
                    counts["known_status"] += 1
                    if 400 <= status < 500:
                        counts["client_errors"] += 1
                    elif status >= 500:
                        counts["server_errors"] += 1
            if signal == "traces" and self.closed_spans is not None and at >= cutoff:
                self.closed_spans[row["trace_id"], row["span_id"]] = row
                if len(self.closed_spans) > self.max_pending:
                    dropped = self.closed_spans.pop(next(iter(self.closed_spans)))
                    self.span_overflow_at = self.event_time("traces", dropped)
        current_cpu, cpu_issues = feature_rows(self.cpu.get(index, []), self.origin + index * WIDTH, 1)
        current_cpu = {r["service"]: r for r in current_cpu}
        info = {"start_unix_ns": self.origin + index * WIDTH, "end_unix_ns": asof,
                "source": "bank", "session_id": "live"}
        payload = {"schema": REQUEST_SCHEMA, "reference_start_unix_ns": str(self.origin),
                   "capture_start_unix_ns": str(self.capture_start), "window_index": index, "services": []}
        for window in session_windows(info, OffsetView(self.bins, index), sorted(SERVICES), self.capture_start, self.policy):
            service, values, q = window["service"], window["values"], window["quality"]
            if (service, index) in self.invalid:
                values = {n: None for n in values}
                q = {"counts": {}, "last": {}, "instances": [], "issues": {"observation_gap": 1}}
            elif any((service, wi) in self.invalid for wi in range(index - 6, index)):
                values["history_cpu_cores"] = values["history_trace_latency_p50_seconds"] = None
            rate = current_cpu[service]["throttled_seconds_per_second"] if not cpu_issues else None
            previous = self.rates.get((service, index - 1)) if index not in (0, 6) else None
            generation = self.generations.get(service)
            p95 = values.get("trace_latency_p95_seconds")
            payload["services"].append({"service": service, "features": {n: values.get(n) for n in FEATURES},
                "quality": {**q, "last": {k: str(v) if v is not None else None for k, v in q["last"].items()}},
                "trace_p95_seconds": p95,
                "trace_p95_last_unix_ns": str(q["last"]["trace"]) if p95 is not None and q["last"].get("trace") is not None else None,
                "cpu": {"rate": rate, "previous_rate": previous,
                        "previous_asof_unix_ns": str(self.origin + index * WIDTH) if index not in (0, 6) and (service, index - 1) in self.rates else None,
                        "generation": generation, "previous_generation": generation if index not in (0, 6) and (service, index - 1) in self.rates else None}})
            self.rates[service, index] = rate
        self.http_status_counts = {
            service: None if (service, index) in self.invalid or (service, index) in self.http_status_conflicts else
            {field: counts[field] for field in ("server_spans", "known_status", "client_errors", "server_errors")}
            for service, counts in sorted(status_counts.items())
        }
        self.http_status_conflicts = {(service, wi) for service, wi in self.http_status_conflicts if wi > index}
        self.closed = index
        self.bins.bins = defaultdict(self.bins.bins.default_factory, {k: v for k, v in self.bins.bins.items() if k[1] >= lower})
        self.bins.previous = {k: v for k, v in self.bins.previous.items() if v[0] >= cutoff}
        self.seen = {k: v for k, v in self.seen.items() if v[0] >= cutoff}
        if self.closed_spans is not None:
            self.trace_conflicts = {trace_id: at for trace_id, at in self.trace_conflicts.items() if at >= cutoff}
            self.closed_conflicts = (frozenset(self.trace_conflicts),
                                     frozenset(trace_id for wi, trace_id in self.gateway_conflicts if wi == index))
            self.gateway_conflicts = {(wi, trace_id) for wi, trace_id in self.gateway_conflicts if wi > index}
        self.cpu = defaultdict(list, {k: v for k, v in self.cpu.items() if k >= index})
        self.rates = {k: v for k, v in self.rates.items() if k[1] >= index - 1}
        self.invalid = {k for k in self.invalid if k[1] >= lower}
        if cpu_issues:
            self.notices.append({"kind": "cpu_window_invalid", "window_index": index, "issues": sorted(cpu_issues)})
        return payload

    def http_source_evidence(self, *, guard_transfer=True, exclude_conflicts=True):
        if self.closed_spans is None or self.closed < 0:
            raise ValueError("Close a trace-enabled window before reading HTTP source evidence")
        start = self.origin + self.closed * WIDTH
        if self.span_overflow_at is not None and self.span_overflow_at >= start - 6 * WIDTH:
            return {"candidate": None, "status": "trace_buffer_limit", "gateway_5xx_traces": None,
                    "support": {}, "trace_outcomes": {}}
        conflicts = self.closed_conflicts if exclude_conflicts else ((), ())
        return live_http_evidence(self.closed_spans, start, start + WIDTH, self.policy["bank_server_scope"],
                                  guard_transfer=guard_transfer, conflicts=conflicts)

    def ready(self, now_ns):
        return self.origin + (self.closed + 2) * WIDTH + self.grace_ns <= now_ns
