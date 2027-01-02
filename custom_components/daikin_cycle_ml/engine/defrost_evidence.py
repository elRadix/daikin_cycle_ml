"""Bounded evidence of observed reversals, not a second cycle detector."""
from __future__ import annotations

import math
from dataclasses import dataclass
from typing import Any

GAP_S = 120.0
BRIDGE_S = 210.0     # a lost reading this short cannot hide a reversal: those take at least four minutes
WINDOW_S = 1800.0
MAX_EVENTS = 512
MAX_WINDOWS = 4096
MAX_PARTIAL = 128


@dataclass(frozen=True)
class Observation:
    """One actual report from the selected heat pump source."""

    ts: float
    source: str
    compressor: bool
    mode: str
    defrost: bool
    oil: bool | None = None
    phase: bool | None = None
    coil_c: float | None = None
    outdoor_c: float | None = None
    rh_pct: float | None = None
    electric_w: float | None = None
    thermal_kw: float | None = None
    buh_w: float | None = None
    mode_ts: float | None = None
    phase_ts: float | None = None
    coil_ts: float | None = None

    @property
    def active(self) -> bool:
        return self.defrost or self.oil is True


def _sum_interval(total: float | None, a: float | None, b: float | None,
                  dt: float, scale: float) -> float | None:
    if total is None or a is None or b is None:
        return None
    return total + (a + b) * dt / (2 * scale)


def _running(row: Observation) -> bool:
    return row.compressor and not row.active and row.phase is not True


def _removed(power: float | None) -> float | None:
    return None if power is None else max(0.0, -power)


class DefrostEvidence:
    """Accumulate only contiguous, source-bound observed intervals."""

    def __init__(self) -> None:
        self.source: str | None = None
        self.previous: Observation | None = None
        self.held: tuple[Observation, float, float | None] | None = None
        self.events: list[dict[str, Any]] = []
        self.windows: list[dict[str, Any]] = []
        self.partial_receipts: list[dict[str, Any]] = []
        self.partial_open = False
        self.exposure_s: float | None = None
        self.heating_exposure_s: float | None = None
        self.active: dict[str, Any] | None = None
        self.pending: dict[str, Any] | None = None
        self.window: dict[str, Any] | None = None
        self.recent: list[Observation] = []
        self.dirty = False
        self.ts: float | None = None

    def break_continuity(self) -> None:
        """Discard unobservable transitions, not complete historical events."""
        p = self.previous
        if p is not None:                # a hold on every lost tick keeps the first one
            self.held = ((p, self.exposure_s, self.heating_exposure_s)
                         if self.exposure_s is not None and _running(p) else None)
        self.previous = None
        self.partial_open = False
        self.exposure_s = self.heating_exposure_s = None
        self.active = self.window = None
        self._finish_pending()
        self.recent.clear()

    def _bridge(self, sample: Observation) -> None:
        """The running time goes on over one short loss when both sides ran in the same mode."""
        held, self.held = self.held, None
        if held is None:
            return
        last, exposure, heating = held
        dt = sample.ts - last.ts
        if (last.source == sample.source and 0 < dt <= BRIDGE_S and _running(sample)
                and sample.mode == last.mode != "unknown"):
            self.exposure_s = exposure + dt
            if heating is not None:
                self.heating_exposure_s = heating + (dt if sample.mode == "heating" else 0.0)

    def hold(self, now: float, *, lost: bool) -> None:
        """Never bridge missing telemetry, including physical source change."""
        if lost or (self.previous is not None and now - self.previous.ts > GAP_S):
            self.ts = None
            self.break_continuity()

    def restore(self, source: str, payload: Any) -> None:
        """Restore closed history of every source; downtime cannot be counted as runtime."""
        self.source = source
        if not isinstance(payload, dict):
            return
        self.events = self._rows(payload.get("events"), MAX_EVENTS)
        self.windows = self._rows(payload.get("windows"), MAX_WINDOWS)
        partial = payload.get("partial_receipts")
        if isinstance(partial, list):
            self.partial_receipts = [r for r in partial[-MAX_PARTIAL:] if isinstance(r, dict) and isinstance(r.get("source"), str)
                                     and type(r.get("start")) in (int, float) and math.isfinite(r["start"])]

    @staticmethod
    def _rows(rows: Any, limit: int) -> list[dict[str, Any]]:
        if not isinstance(rows, list):
            return []
        return [r for r in rows[-limit:] if isinstance(r, dict) and isinstance(r.get("source"), str)
                and type(r.get("start")) in (int, float) and type(r.get("end")) in (int, float)
                and math.isfinite(r["start"]) and math.isfinite(r["end"]) and r["start"] < r["end"]]

    def snapshot(self) -> dict[str, Any]:
        """Return immutable-by-replacement published rows."""
        p = self.previous
        return {"source": self.source, "ts": self.ts, "events": list(self.events),
                "windows": list(self.windows), "partial_receipts": list(self.partial_receipts),
                "exposure_s": self.exposure_s,
                "heating_exposure_s": self.heating_exposure_s,
                "outdoor_c": p.outdoor_c if p is not None else None,
                "rh_pct": p.rh_pct if p is not None else None}

    def _start(self, prev: Observation, sample: Observation) -> None:
        coils = {p.coil_ts if p.coil_ts is not None else p.ts: p.coil_c
                 for p in self.recent if p.coil_c is not None and p.compressor and p.mode == "heating"
                 and sample.ts - p.ts <= 600}
        coil = list(coils.values()) if len(coils) >= 3 and max(coils) - min(coils) >= 60 and sample.ts - max(coils) <= GAP_S else []
        preheat = [p.thermal_kw for p in self.recent if p.thermal_kw is not None and p.thermal_kw > 0
                   and p.compressor and p.mode == "heating" and sample.ts - p.ts <= 600]
        self.active = {"source": sample.source, "start": sample.ts,
                       "exposure_s": self.exposure_s, "heating_exposure_s": self.heating_exposure_s,
                       "prior_mode": prev.mode, "coil_min_c": min(coil, default=None),
                       "outdoor_c": prev.outdoor_c, "rh_pct": prev.rh_pct, "dew_point_c": None,
                       "operation": "unknown", "mode_start": None, "mode_end": None,
                       "phase_start": None, "phase_end": None, "oil_seen": False, "overlap_seen": False, "_oil_open": False,
                       "_recovery_baseline_kw": sum(preheat) / len(preheat) if len(preheat) >= 3 else None,
                       "electric_kwh": 0.0, "heat_removed_kwh": 0.0, "buh_electric_kwh": 0.0,
                       "recovery_s": None, "recovery_electric_kwh": None}
        self.exposure_s = self.heating_exposure_s = None
        # A reversal ends this pre-event evidence window. A subsequent event
        # needs its own thermal/coil observations, not those before this one.
        self.recent.clear()

    def _event_tick(self, prev: Observation, sample: Observation, dt: float) -> None:
        row = self.active
        if row is None:
            return
        if sample.defrost:
            if row["mode_start"] is None:
                row["mode_start"] = sample.mode_ts or sample.ts
        elif prev.defrost:
            row["mode_end"] = sample.mode_ts or sample.ts
        if sample.oil is not None:
            row["_oil_open"] = sample.oil
        if sample.oil is True:
            row["oil_seen"] = True
            if sample.defrost:
                row["overlap_seen"] = True
        if sample.active and sample.phase is True and row["phase_start"] is None and prev.phase is False:
            row["phase_start"] = sample.phase_ts or sample.ts
        if sample.phase is False and prev.phase is True and row["phase_start"] is not None:
            row["phase_end"] = sample.phase_ts or sample.ts
        if prev.active:
            row["electric_kwh"] = _sum_interval(row["electric_kwh"], prev.electric_w, sample.electric_w, dt, 3_600_000)
            row["buh_electric_kwh"] = _sum_interval(row["buh_electric_kwh"], prev.buh_w, sample.buh_w, dt, 3_600_000)
            row["heat_removed_kwh"] = _sum_interval(row["heat_removed_kwh"], _removed(prev.thermal_kw), _removed(sample.thermal_kw), dt, 3600)
        if not sample.active:
            # Oil disappearance is not an observed end when oil was active.
            if row["_oil_open"]:
                self.break_continuity()
                return
            row["end"] = sample.ts
            row["operation"] = ("overlap" if row["overlap_seen"]
                                else "unknown" if row["oil_seen"] and row["mode_start"] is not None
                                else "oil" if row["oil_seen"] else "defrost")
            row.pop("oil_seen")
            row.pop("overlap_seen")
            self.pending = row
            self._publish_pending()
            self.active = None
            self.exposure_s = self.heating_exposure_s = 0.0

    def _publish_pending(self) -> None:
        row = self.pending
        if row is None:
            return
        closed = {k: v for k, v in row.items() if not k.startswith("_")}
        if (self.events and self.events[-1]["source"] == row["source"]
                and self.events[-1]["start"] == row["start"]):
            self.events = [*self.events[:-1], closed]
        else:
            self.events = [*self.events, closed][-MAX_EVENTS:]
        self.dirty = True

    def _finish_pending(self) -> None:
        self._publish_pending()
        self.pending = None

    def _recover(self, prev: Observation, sample: Observation, dt: float) -> None:
        row = self.pending
        if row is None:
            return
        if sample.active or sample.mode in ("dhw", "cooling") or sample.ts - row["end"] > WINDOW_S:
            self._finish_pending()
            return
        if row["phase_start"] is not None and sample.phase is False and prev.phase is True:
            row["phase_end"] = sample.phase_ts or sample.ts
        if prev.ts >= row["end"] and row["recovery_s"] is None:
            # Recovery is observed return to positive heat, not counterfactual loss.
            old = row.setdefault("_recovery_w", 0.0)
            row["_recovery_w"] = _sum_interval(old, prev.electric_w, sample.electric_w, dt, 3_600_000)
            baseline = row.get("_recovery_baseline_kw")
            if (sample.compressor and sample.mode == "heating" and sample.thermal_kw is not None
                    and baseline is not None and sample.thermal_kw >= 0.8 * baseline):
                since = row.setdefault("_recovery_since", sample.ts)
                if sample.ts - since >= 60:
                    row["recovery_s"] = sample.ts - row["end"]
                    row["recovery_electric_kwh"] = row["_recovery_w"]
            else:
                row.pop("_recovery_since", None)
        phase_open = row["phase_start"] is not None and row["phase_end"] is None and sample.phase is True
        if sample.ts - row["end"] >= GAP_S and row["recovery_s"] is not None and not phase_open:
            row.pop("_recovery_w", None)
            self._finish_pending()

    def _phase_receipt(self, sample: Observation) -> bool:
        """Keep discordant phase pulses separate and censor their exposure."""
        tail = self.pending is not None and self.pending["phase_start"] is not None and self.pending["phase_end"] is None
        orphan = sample.phase is True and not sample.active and not tail
        if orphan:
            if not self.partial_open:
                self.partial_receipts = [*self.partial_receipts, {"source": sample.source,
                    "start": sample.phase_ts or sample.ts, "end": None,
                    "status": "phase_without_wide"}][-MAX_PARTIAL:]
                self.partial_open = True
                self.dirty = True
            self.exposure_s = self.heating_exposure_s = None
            self.window = None
            self.recent.clear()
            return True
        if self.partial_open:
            if sample.phase is False:
                row = {**self.partial_receipts[-1], "end": sample.phase_ts or sample.ts}
                self.partial_receipts = [*self.partial_receipts[:-1], row]
                self.dirty = True
            self.partial_open = False
        return False

    def _window_tick(self, prev: Observation, sample: Observation, dt: float) -> None:
        onset = not prev.active and sample.active and prev.mode == "heating" and prev.compressor and prev.phase is not True
        continuous = (prev.compressor and sample.compressor and prev.mode == sample.mode == "heating"
                      and not prev.active and not sample.active and prev.phase is not True and sample.phase is not True)
        if not continuous and not onset:
            self.window = None
            return
        w = self.window
        if w is None:
            w = self.window = {"source": sample.source, "start": prev.ts, "exposure_s": 0.0,
                               "outdoor_c": prev.outdoor_c, "rh_pct": prev.rh_pct,
                               "coil_min_c": prev.coil_c, "event": False, "operation": None}
        w["exposure_s"] += dt
        if onset:
            w["event"] = True
            w["operation"] = "oil" if sample.oil is True and not sample.defrost else "defrost"
        if onset or w["exposure_s"] >= WINDOW_S:
            w["end"] = sample.ts
            self.windows = [*self.windows, dict(w)][-MAX_WINDOWS:]
            self.window = None
            self.dirty = True

    def observe(self, sample: Observation) -> None:
        """Accept only new coherent source reports; ignore duplicate coordinator ticks."""
        if self.source != sample.source:
            # Every row carries its source, so a temporary route change keeps
            # the learned history. Only the running interval ends here.
            self.break_continuity()
            self.source = sample.source
        p = self.previous
        if p is not None and sample.ts <= p.ts:
            return
        if p is not None and sample.ts - p.ts > GAP_S:
            self.break_continuity()
            p = None
        self.ts = sample.ts
        self.previous = sample
        if p is None:
            self._bridge(sample)
            if not self._phase_receipt(sample) and not sample.active:
                self.recent.append(sample)
            return
        dt = sample.ts - p.ts
        self._recover(p, sample, dt)
        if not p.active and sample.active and (sample.defrost or p.oil is False):
            self._start(p, sample)
        if self.active is not None:
            self._event_tick(p, sample, dt)
        elif not p.active and not sample.active and p.compressor and sample.compressor:
            if self.exposure_s is not None:
                self.exposure_s += dt
            if "unknown" in (p.mode, sample.mode):
                self.heating_exposure_s = None
            elif self.heating_exposure_s is not None and p.mode == sample.mode == "heating":
                self.heating_exposure_s += dt
        if self._phase_receipt(sample):
            return
        self._window_tick(p, sample, dt)
        if not sample.active and sample.phase is not True:
            self.recent = [x for x in self.recent if sample.ts - x.ts <= 600]
            self.recent.append(sample)
