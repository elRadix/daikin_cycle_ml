"""Prospective duration accounting, not an eligibility or energy estimate."""

from typing import Any

KEY = "heating_duration_evidence"
EL = ("meter", "inferred", "unverified")
TH = ("flow_dt", "inferred", "unverified")


def add(payload: dict[str, Any] | None, seconds: float, day_seconds: float,
        daily_offset: float, electrical: str, thermal: str) -> dict[str, Any]:
    """Record disjoint observed intervals. No coverage is imputed on gaps."""
    if payload is None or payload.get("day_s") != day_seconds:
        payload = {"v": 1, "day_s": day_seconds, "el_s": {}, "th_s": {}}
    payload["through_s"] = daily_offset
    for key, source in (("el_s", electrical), ("th_s", thermal)):
        tally = payload[key]
        tally[source] = tally.get(source, 0.0) + seconds
    return payload


def load(raw: Any) -> dict[str, Any] | None:
    """Reject unknown versions, impossible durations, and malformed payloads."""
    if not isinstance(raw, dict) or type(raw.get("v")) is not int or raw["v"] != 1:
        return None
    day = raw.get("day_s")
    if not isinstance(day, (int, float)) or isinstance(day, bool) or not 0 < day <= 172800:
        return None
    through = raw.get("through_s")
    if not isinstance(through, (int, float)) or isinstance(through, bool) or not 0 < through <= day:
        return None
    result: dict[str, Any] = {"v": 1, "day_s": day, "through_s": through}
    for key, choices in (("el_s", EL), ("th_s", TH)):
        tally = raw.get(key)
        if not isinstance(tally, dict) or any(
            k not in choices or not isinstance(v, (int, float)) or isinstance(v, bool) or not 0 < v <= day
            for k, v in tally.items()
        ) or sum(tally.values()) > through + 1e-6:
            return None
        result[key] = dict(tally)
    if abs(sum(result["el_s"].values()) - sum(result["th_s"].values())) > 1e-6:
        return None
    return result
