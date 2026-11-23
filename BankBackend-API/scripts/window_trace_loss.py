"""Observed-window 5xx reference and paired Transfer call masks."""

from collections import Counter, defaultdict
from dataclasses import dataclass
from fractions import Fraction
from random import Random

from experiments.protocol import SERVICES
from scripts.evaluate_http_error_sources import GATEWAY, HTTP_CLIENT_SCOPE, http_status

MASK_SEEDS = tuple(range(10))
MIN_HTTP_OBSERVATIONS = 5
TRANSFER = "bank-transfer"
TARGETS = set(SERVICES) - {GATEWAY, TRANSFER}


@dataclass(frozen=True)
class TransferCall:
    client: tuple[str, str]
    server: tuple[str, str]
    target: str
    start_ns: int
    end_ns: int


def ends_in_window(span, start, end):
    return start < span["start_unix_ns"] + span["duration_ns"] <= end


def server_spans(spans, start, end, scope):
    return ((key, span) for key, span in spans.items()
            if span["kind"] == 2 and span["scope_name"] == scope and ends_in_window(span, start, end))


def http_5xx_rate(spans, start, end, scope):
    counts = {service: [0, 0, 0] for service in sorted(SERVICES)}
    for _, span in server_spans(spans, start, end, scope):
        if span["service"] in counts:
            seen = counts[span["service"]]
            code = http_status(span)
            seen[0] += 1
            seen[1] += 100 <= code < 600
            seen[2] += 500 <= code < 600
    rates = {service: Fraction(failures, known) for service, (_, known, failures) in counts.items()
             if known >= MIN_HTTP_OBSERVATIONS}
    detail = {service: {"server_spans": seen, "known_http": known, "server_errors": failures,
                        "rate": failures / known if known else None}
              for service, (seen, known, failures) in counts.items()}
    maximum = max(rates.values(), default=0)
    top = [service for service, rate in rates.items() if maximum > 0 and rate == maximum]
    if not rates:
        status = "insufficient_observations"
    elif not top:
        status = "no_5xx"
    else:
        status = "unique" if len(top) == 1 else "tied"
    return {"candidate": top[0] if len(top) == 1 else None, "status": status, "top": top, "services": detail}


def matching_calls(spans, start, end, scope):
    children = defaultdict(list)
    for server_key, server in server_spans(spans, start, end, scope):
        client_key = server_key[0], server["parent_span_id"]
        children[client_key].append((server_key, server))

    calls = []
    for client_key, candidates in children.items():
        client = spans.get(client_key)
        if (len(candidates) != 1 or not client or client["kind"] != 3 or client["service"] != TRANSFER
                or client["scope_name"] != HTTP_CLIENT_SCOPE or not ends_in_window(client, start, end)):
            continue
        server_key, server = candidates[0]
        if server["service"] in TARGETS:
            began = client["start_unix_ns"]
            calls.append(TransferCall(client_key, server_key, server["service"], began, began + client["duration_ns"]))
    return sorted(calls, key=lambda call: (call.start_ns, *call.client))


def has_alternative_block(calls, size, targets):
    quotas = Counter(call.target for call in calls[:size])
    for offset in range(len(calls) - size + 1):
        if any(0 < count < targets[service] for service, count in quotas.items()):
            return True
        if offset + size < len(calls):
            quotas[calls[offset].target] -= 1
            quotas[calls[offset + size].target] += 1
    return False


def paired_masks(calls, seeds=MASK_SEEDS):
    # Nearest integer to 20 percent, using exact arithmetic.
    size = (len(calls) + 2) // 5
    targets = Counter(call.target for call in calls)
    if size < 2:
        return "insufficient_pairs", size, []
    if not has_alternative_block(calls, size, targets):
        return "no_alternative_blocks", size, []
    by_target = defaultdict(list)
    for call in calls:
        by_target[call.target].append(call)
    masks = []
    for seed in seeds:
        rng = Random(seed)
        offset = rng.randrange(len(calls) - size + 1)
        contiguous = calls[offset:offset + size]
        quotas = Counter(call.target for call in contiguous)
        random = [call for target, count in sorted(quotas.items()) for call in rng.sample(by_target[target], count)]
        masks.append((seed, offset, contiguous, random))
    return "ready", size, masks


def dropped_spans(calls):
    return {key for call in calls for key in (call.client, call.server)}
