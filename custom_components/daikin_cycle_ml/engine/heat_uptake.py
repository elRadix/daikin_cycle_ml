"""#1632: the water stays far above its target while heating.

An inverter unit has a lowest output. With few fans or valves open the rooms
may take less than that: the water runs well above its target, the COP drops
and the unit often stops soon after. That is one possible cause, so this is a
hint and no proof. Pure functions, no Home Assistant.
"""
from __future__ import annotations

from collections import deque
from dataclasses import dataclass, field
from math import isfinite

START_K = 5.0            # above the target: more than the unit's own overshoot band (1-4 K)
END_K = 3.0
HOLD_S = 600.0
MAX_GAP_S = 120.0        # like the "source stale" sensor: an older reading proves nothing
TARGET_SPAN_S = 1800.0   # the water needs time to follow a target that was just lowered


@dataclass
class HeatUptake:
    """Fed once per tick; ``over_k`` is None while heating is not judged."""

    on: bool = False
    known: bool = False               # a fresh reading supports ``on``
    over_k: float | None = None
    water_c: float | None = None
    target_c: float | None = None
    since: float | None = None        # when the water went above the limit
    _last: float | None = None
    _targets: deque[tuple[float, float]] = field(default_factory=deque)

    def update(self, now: float, water_c: float | None, target_c: float | None, *, heating: bool) -> bool:
        """Whether the water has stayed far above its target. ``heating``: the
        heat pump alone heats the rooms now (no tank, defrost or other heater)."""
        self.known = True
        gap = self._last is None or not 0 <= now - self._last <= MAX_GAP_S
        self._last = now
        if gap:
            self._targets.clear()
        if gap or not heating:
            self.on, self.since = False, None
        self.over_k = self.water_c = self.target_c = None
        if (not heating or water_c is None or target_c is None or not isfinite(water_c) or not isfinite(target_c)
                or target_c < 15 or water_c < 15):
            self.on, self.since = False, None
            # A confirmed non-heating state is off; missing temperatures during
            # heating cannot distinguish absence of surplus from missing evidence.
            self.known = not heating
            return False
        while self._targets and self._targets[0][0] < now - TARGET_SPAN_S:
            self._targets.popleft()
        self._targets.append((now, target_c))
        self.water_c, self.target_c = round(water_c, 1), round(target_c, 1)
        self.over_k = round(water_c - target_c, 1)
        over = round(water_c - max(t for _, t in self._targets), 1)
        if over < (END_K if self.on else START_K):
            self.on, self.since = False, None
        elif self.since is None:
            self.since = now
        self.on = self.on or (self.since is not None and now - self.since >= HOLD_S)
        return self.on

    def hold(self, now: float, *, lost: bool) -> None:
        """No usable reading this tick. ``lost``: the source is gone or partial;
        otherwise the last reading counts until it is ``MAX_GAP_S`` old."""
        if lost or self._last is None or not 0 <= now - self._last <= MAX_GAP_S:
            self.on = self.known = False
            self.over_k = self.water_c = self.target_c = self.since = self._last = None
            self._targets.clear()
