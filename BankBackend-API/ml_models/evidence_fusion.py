"""Combine fixed diagnostic channels without labels or intervention metadata."""

from math import isclose, isfinite

SCHEMA = "bank-evidence-fusion/1.0"


def decision(value):
    if value is not None and type(value) is not bool:
        raise ValueError("A decision must be True, False or None")
    return value


def conjunction(a, b):
    decision(a)
    decision(b)
    if a is False or b is False:
        return False
    return True if a is True and b is True else None


def fuse_window(*, ml_alarm, application_alarm, cpu_rows, expected_services):
    """Return independent alarms and conservative CPU-supported source candidates.

    cpu_rows contains only service, alarm and throttled_seconds_per_second.
    Missing decisions remain unknown. A source requires every service decision
    and a unique largest observed throttling rate among positive services.
    An application alarm is preserved even when CPU evidence is unavailable.
    """
    decision(ml_alarm)
    decision(application_alarm)
    services = list(expected_services)
    if not services or len(set(services)) != len(services) or any(not isinstance(s, str) or not s for s in services):
        raise ValueError("Expected services must be nonempty and unique")
    observed = {}
    for row in cpu_rows:
        service = row["service"]
        if service not in services or service in observed:
            raise ValueError("Unknown or duplicate CPU service")
        alarm = decision(row["alarm"])
        rate = row["throttled_seconds_per_second"]
        if rate is not None and (type(rate) not in (int, float) or not isfinite(rate) or rate < 0):
            raise ValueError("Invalid CPU throttling rate")
        if alarm is True and rate is None:
            raise ValueError("Positive CPU evidence needs an observed rate")
        observed[service] = {"alarm": alarm, "rate": rate}
    missing = sorted(s for s in services if s not in observed or observed[s]["alarm"] is None)
    positive = {s: r["rate"] for s, r in observed.items() if r["alarm"] is True}
    cpu_alarm = True if positive else None if missing else False
    candidate = None
    source_status = "incomplete" if missing else "no_pressure"
    if not missing and positive:
        best = max(positive.values())
        tied = sorted(s for s, value in positive.items() if isclose(value, best, rel_tol=1e-12, abs_tol=1e-12))
        source_status = "unique" if len(tied) == 1 else "tied"
        candidate = tied[0] if len(tied) == 1 else None
    application_supported = conjunction(application_alarm, cpu_alarm)
    ml_supported = conjunction(ml_alarm, cpu_alarm)
    return {"schema": SCHEMA,
        "signals": {"r2": ml_alarm, "application": application_alarm, "calibrated_pressure": cpu_alarm,
                    "cpu_supported_application": application_supported, "cpu_supported_r2": ml_supported},
        "cpu_source_candidate": candidate,
        "application_source_candidate": candidate if application_supported is True else None,
        "ml_source_candidate": candidate if ml_supported is True else None,
        "source_status": source_status, "missing_cpu_decisions": missing,
        "source_basis": "unique largest observed throttling rate among calibrated-positive services",
        "causal_proof": False}
