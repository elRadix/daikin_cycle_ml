"""Entry-local, prospective next-sample COP comparison. Never used for control."""
from __future__ import annotations

import hashlib
import logging
import math
from collections import Counter
from typing import Any

from .const import COP_SAMPLE_INTERVAL_S
from .engine import cop_context as model
from .engine import cop_hourly_shadow as hourly
from .engine.timer_health import latest_source_report

KEY = "ml_v3.cop_shadow.1"
TRAIN, CALIBRATE, KEEP = 48, 16, 192
COP_TAGS = {"computed_power_meter", "computed_espaltherma_v2_stats", "computed_inverter_estimated_v1",
            "espaltherma_heat_output", "cop_sensor"}
MODES = ("heating", "dhw", "cooling")
_LOGGER = logging.getLogger(__name__)


def _positive(value: Any) -> bool:
    return type(value) in (float, int) and math.isfinite(value) and value > 0


def _quality(row: dict[str, Any], power: Any, fresh: bool) -> str:
    if row.get("is_transition_artifact") or row["buh_active"] or row["boiler_active"]:
        return "excluded_operation"
    if not _positive(row["flow_lmin"]) or not _positive(row["thermal_kw"]):
        return "unsupported_water_heat"
    if not _positive(power):
        return "cop_derived_power" if _positive(row["power_w"]) else "missing_power"
    if not fresh:
        return "unverified_reports"
    if not model.valid((row["outdoor"], row["lwt"], power / 1000), row["cop"]):
        return "outside_model"
    return "reported"


def _forecast(train: list[Any], x: model.Context) -> list[float | None]:
    pairs = [(tuple(a), y) for a, y in train]
    baseline = model.fit_weather([(a[0], y) for a, y in pairs])
    candidate = model.fit(pairs)
    return [baseline.predict(x[0]) if baseline else None, candidate.predict(x) if candidate else None]


def _advance(state: dict[str, Any], row: dict[str, Any], power: Any, report: float,
             quality: str) -> dict[str, Any]:
    now = row["ts"]
    previous = state.get("pending")
    if now <= state.get("at", -1):
        return state
    train, calibration = list(state.get("train", [])), list(state.get("calibration", []))
    record: dict[str, Any] = {"at": now, "reason": quality, "stability": "unknown"}
    record["electricity"] = ("sensor_report" if _positive(power) else
                              "from_cop" if _positive(row["power_w"]) else "unknown")
    record["heat"] = "water_calculation" if _positive(row["thermal_kw"]) else "unknown"
    if previous and quality == "reported":
        elapsed = now - previous["at"]
        if not COP_SAMPLE_INTERVAL_S <= elapsed <= COP_SAMPLE_INTERVAL_S + 60 or report <= previous["report"]:
            record["reason"] = "gap"
        elif abs(power - previous["power"]) > .1 * previous["power"]:
            record.update(reason="power_step", stability="step")
        else:
            record["stability"] = "similar_endpoints"
            y = row["cop"]
            base, trial = previous["predictions"]
            if len(train) < TRAIN:
                train.append([previous["x"], y])
                record["reason"] = "training"
            elif base is None:
                record["reason"] = "baseline_unavailable"
                # A steady first four hours cannot fit either predictor.
                # Never retrain on an abstention from a viable frozen model.
                if not calibration and model.fit_weather([(a[0], b) for a, b in train]) is None:
                    train = [*train[1:], [previous["x"], y]]
                    record["reason"] = "training"
            elif len(calibration) < CALIBRATE:
                record["reason"] = "calibration"
                if trial is not None:
                    calibration.append([base-y, trial-y])
            else:
                record.update(reason="fallback" if trial is None else "paired", baseline=base-y,
                              policy=(trial if trial is not None else base)-y)
    pending = None
    if quality == "reported":
        x = (row["outdoor"], row["lwt"], power / 1000)
        pending = {"at": now, "report": report, "power": power, "x": x,
                   "predictions": _forecast(train, x) if len(train) == TRAIN else [None, None]}
    return {"at": now, "train": train, "calibration": calibration, "pending": pending,
            "rows": [*state.get("rows", []), record][-KEEP:]}


def _endpoint_binding(coord: Any, snap: Any) -> tuple[object, ...]:
    external = getattr(coord, "cop_sensor_entity", None) if snap.cop_source == "cop_sensor" else None
    return (snap.source_entity_ids or (), getattr(coord, "power_sensor", None), snap.cop_source,
            external, getattr(coord, "buh_power_sensor", None))


def observe_endpoint_context(coord: Any, snap: Any, mode: str) -> None:
    """Break split-DHW continuity before queuing a differently bound sample."""
    owned = getattr(coord, "_ml_shadow_dhw_endpoint", None)
    if isinstance(owned, tuple) and (mode != "dhw" or owned[0] != _endpoint_binding(coord, snap)):
        coord._ml_shadow_dhw_endpoint = None


async def _crosses_dhw_meter_gap(coord: Any, previous: float, now: float) -> bool:
    """Reject a live or durable gap in the eligible endpoint interval."""
    backup = getattr(coord, "buh_power_sensor", None)
    elapsed = now - previous
    if not isinstance(backup, str) or not backup or not COP_SAMPLE_INTERVAL_S <= elapsed <= COP_SAMPLE_INTERVAL_S + 60:
        return False
    observed = getattr(coord, "_observed_dhw_meter_gap_ts", None)
    if isinstance(observed, (int, float)) and previous < observed <= now:
        return True
    async with coord.db._require().execute(
        "SELECT 1 FROM dhw_cop_meter_gaps WHERE ts > ? AND ts <= ? LIMIT 1", (previous, now),
    ) as cur:
        return await cur.fetchone() is not None


def _source(coord: Any, sources: tuple[str, ...]) -> tuple[object, ...]:
    """The configured source: one sensor without a reading does not make it another source."""
    if sources == (getattr(coord, "source_entity", None),):
        return sources
    data = getattr(coord.entry, "data", None) or {}
    return (getattr(coord, "source_type", None), data.get("individual_prefix"), data.get("p1p2_prefix"),
            sorted((data.get("p1p2_map") or {}).items()))


def _scoped(saved: Any, scope: str, old: str | None = None) -> dict[str, Any]:
    """The evidence of this source. One other source's is kept for its return (#1738)."""
    if not isinstance(saved, dict):
        return {"scope": scope}
    if saved.get("scope") == scope:
        return saved
    for known in (saved, saved.get("previous")):
        if isinstance(known, dict) and known.get("scope") == old:
            known["scope"] = scope                  # saved when the scope still held every answering sensor
            break
    if saved.get("scope") == scope:
        return saved
    other = saved.pop("previous", None)
    ledger: dict[str, Any] = other if isinstance(other, dict) and other.get("scope") == scope else {"scope": scope}
    for mode in MODES:
        if mode in ledger:
            ledger[mode]["pending"] = None
    if hourly.MODEL in ledger:
        hourly.break_continuity(ledger[hourly.MODEL])
    return {**ledger, "previous": saved}


async def collect(coord: Any, snap: Any, row: dict[str, Any]) -> None:
    """An accepted COP observation is a sampled proxy, never a meter interval."""
    try:
        mode = row["mode"]
        if mode not in MODES:
            return
        power_id = getattr(coord, "power_sensor", None)
        sources = snap.source_entity_ids or ()
        external = getattr(coord, "cop_sensor_entity", None) if snap.cop_source == "cop_sensor" else None
        scope, old = (hashlib.sha256(repr((coord.entry.entry_id, ids, power_id, snap.cop_source, external)).encode()
                                     ).hexdigest() for ids in (_source(coord, sources), sources))
        now = row["ts"]
        report = latest_source_report(coord.hass.states, (power_id,)) if power_id else 0
        required = (*sources, power_id, external) if snap.cop_source == "cop_sensor" else (*sources, power_id)
        fresh = bool(sources and len(sources) <= 64 and report > 0 and snap.cop_source in COP_TAGS and all(
            entity and getattr(coord.hass.states.get(entity), "state", None) not in (None, "unknown", "unavailable")
            and 0 <= now-latest_source_report(coord.hass.states, (entity,)) <= 90 for entity in required))
        quality = _quality(row, snap.power_w, fresh)
        saved = await coord.db.async_get_model_state(KEY)
        ledger = _scoped(saved, scope, old)
        ledger["cop_source"] = snap.cop_source if snap.cop_source in COP_TAGS else "unknown"
        current = ledger.get(mode, {})
        backup = getattr(coord, "buh_power_sensor", None)
        split_dhw = mode == "dhw" and isinstance(backup, str) and bool(backup)
        if split_dhw and (pending := current.get("pending")) and current.get("at", -1) < now:
            previous = pending["at"]
            owns_previous = (_endpoint_binding(coord, snap), previous) == getattr(coord, "_ml_shadow_dhw_endpoint", None)
            if not owns_previous or await _crosses_dhw_meter_gap(coord, previous, now):
                # A prior process may have seen a gap that never reached SQLite.
                # Reseed from this sample instead of trusting persisted continuity.
                current = {**current, "pending": None}
        updated = _advance(current, row, snap.power_w, report, quality)
        if current == updated:
            return
        # A mode switch breaks the pending comparison even on a quick return.
        for other in MODES:
            if other in ledger:
                ledger[other]["pending"] = None
        ledger[mode] = updated
        hourly.observe(ledger.setdefault(hourly.MODEL, {}), row, quality)
        await coord.db.async_set_model_state(KEY, ledger)
        if split_dhw:
            coord._ml_shadow_dhw_endpoint = (_endpoint_binding(coord, snap), now) if updated["pending"] else None
        coord._ml_shadow = summary(ledger)
    except Exception:  # noqa: BLE001 - optional diagnostics must not interrupt sampling
        _LOGGER.debug("COP shadow evidence unavailable", exc_info=True)


def _metrics(rows: list[Any], field: str, radius: float | None) -> dict[str, Any]:
    errors = [r[field] for r in rows]
    if not errors:
        return {"n": 0}
    n = len(errors)
    return {"n": n, "bias": sum(errors)/n, "mae": sum(map(abs, errors))/n,
            "width": None if radius is None else 2*radius,
            "coverage": None if radius is None else sum(abs(e) <= radius for e in errors)/n}


def summary(ledger: dict[str, Any]) -> dict[str, Any]:
    """Only aggregate scores and closed-vocabulary reasons leave the ledger."""
    out: dict[str, Any] = {"version": 1, "scope": "sampled_cop_only", "promotion": "withheld",
                           "blockers": ["meter_alignment", "backup_exclusion", "independent_labels"]}
    out["cop_source"] = ledger["cop_source"] if ledger.get("cop_source") in COP_TAGS else "unknown"
    out["hourly_heating"] = hourly.summary(ledger.get(hourly.MODEL, {}))
    for mode in MODES:
        if mode not in ledger:
            continue
        data = ledger[mode]
        rows = data["rows"]
        paired = [r for r in rows if r["reason"] == "paired"]
        tested = [r for r in rows if "policy" in r]
        base, trial = (model.interval_radius([r[i] for r in data["calibration"]]) for i in range(2))
        out[mode] = {"requests": len(rows), "unknown_duration": len(rows),
                     "reasons": dict(Counter(r["reason"] for r in rows)),
                     "electricity": dict(Counter(r["electricity"] for r in rows)),
                     "heat": dict(Counter(r["heat"] for r in rows)),
                     "power": dict(Counter(r["stability"] for r in rows)),
                     "training": len(data["train"]), "calibration": len(data["calibration"]),
                     "paired_weather": _metrics(paired, "baseline", base),
                     "paired_context": _metrics(paired, "policy", trial),
                     "baseline": _metrics(tested, "baseline", None),
                     "with_fallback": _metrics(tested, "policy", None)}
    return out
