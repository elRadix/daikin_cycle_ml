"""Parse bounded, correlated read-only EMHASS API responses."""

from collections.abc import Mapping
from datetime import datetime, timedelta
import re
from typing import Any

from .emhass_plan_compare import MAX_HORIZON_S, MAX_SLOT_S, MAX_SLOTS, Plan, Scope, Slot, _finite


def supported(run: Mapping[str, Any], packet: Mapping[str, Any] | None = None) -> bool:
    """The plan format decides, never the release: EMHASS only adds fields within format 1."""
    schema = run.get("schema_version")
    return (isinstance(schema, str) and re.fullmatch(r"1\.[1-9]\d{0,3}", schema) is not None
            and (packet is None or packet.get("emhass_schema_version") == schema))


def _utc_epoch(value: Any) -> float:
    if not isinstance(value, str) or not 1 <= len(value) <= 64:
        raise ValueError("missing UTC timestamp")
    parsed = datetime.fromisoformat(value)
    if parsed.utcoffset() != timedelta(0):
        raise ValueError("timestamp must specify UTC")
    return parsed.timestamp()


class PlanMappingError(ValueError):
    """The selected load or time grid does not match the EMHASS plan."""

    def __init__(self, field: str, message: str) -> None:
        super().__init__(message)
        self.field = field


def plan_slots(
    packet: Mapping[str, Any], *, load_index: int, step_seconds: int
) -> tuple[Slot, ...]:
    """Validate the selected plan column and time grid without scoring a run."""
    if type(step_seconds) is not int or not 0 < step_seconds <= MAX_SLOT_S:
        raise ValueError("invalid explicit timestep")
    rows = packet.get("plan")
    if not isinstance(rows, list) or not 0 < len(rows) <= MAX_SLOTS:
        raise ValueError("unbounded plan rows")
    column = f"P_deferrable{load_index}"
    slots: list[Slot] = []
    for row in rows:
        if not isinstance(row, dict) or len(row) > 1024:
            raise ValueError("invalid plan row")
        start = _utc_epoch(row.get("timestamp"))
        if slots and start != slots[-1].end:
            raise PlanMappingError("step_seconds", "plan grid differs from explicit timestep")
        # Format 1.2 can shorten the first step; its watts then cover only a part of the slot.
        if (
            row.get("step_duration_seconds", step_seconds) != step_seconds
            or ("step_effective_start" in row and _utc_epoch(row["step_effective_start"]) != start)
        ):
            raise ValueError("shortened timestep")
        power = row.get(column)
        if not _finite(power) or not 0 <= power <= 1_000_000:
            raise PlanMappingError("load_index", "missing or invalid configured load power")
        slots.append(Slot(start, start + step_seconds, power))
    return tuple(slots)


def plan_from_packets(
    packet: Mapping[str, Any], run: Mapping[str, Any], *, scope: Scope,
    capture_ts: float, step_seconds: int,
) -> Plan:
    """Parse two packets from the same configured authenticated server.

    The caller bounds response bytes before JSON decoding and provides local
    capture time (after both reads) and this run's independently known step.
    A race or stale retained plan must be retried by the reader, never stitched.
    """
    if packet.get("status") != "ok" or run.get("status") != "ok":
        raise ValueError("no successful current plan")
    if not supported(run, packet):
        raise ValueError("unsupported EMHASS plan schema")
    if (run.get("action") not in ("dayahead-optim", "naive-mpc-optim")
            or run.get("infeasible") is not False or run.get("error_message") is not None):
        raise ValueError("run is not a successful prospective optimization")
    generated = _utc_epoch(packet.get("generated_at"))
    if generated != _utc_epoch(run.get("timestamp")):
        raise ValueError("plan and last-run differ; retry read")
    if not _finite(capture_ts) or capture_ts < generated:
        raise ValueError("capture precedes generation")
    if (not scope.entry.strip() or not scope.revision.strip()
            or type(scope.load_index) is not int or not 0 <= scope.load_index < 1024):
        raise ValueError("unverified load mapping")
    slots = plan_slots(packet, load_index=scope.load_index, step_seconds=step_seconds)
    if (slots[-1].end - slots[0].start > MAX_HORIZON_S
            or slots[-1].end - generated > MAX_HORIZON_S
            or not any(capture_ts <= slot.start for slot in slots)):
        raise ValueError("no bounded prospective plan at capture")
    return Plan(scope, generated, capture_ts, True, slots)
