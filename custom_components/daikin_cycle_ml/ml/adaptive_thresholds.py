"""Adaptive thresholds: learn per-mode limits from cycle history.

Pure Python, no HA imports. Percentile-based, no supervised training.
Each threshold adapts to the actual behaviour of this heat pump.
"""
from __future__ import annotations

import logging
import math
from collections import defaultdict
from collections.abc import Mapping
from typing import Any

_LOGGER = logging.getLogger(__name__)

MIN_RUN_MIN = 2
MAX_RUN_MIN = 240
MIN_OFF_MIN = 0
MAX_OFF_MIN = 240
MIN_TARGET_CPD = 1
MAX_TARGET_CPD = 100
# #443: p5 of this install's run lengths (p20 learned 38 min on a healthy
# pump in the winter simulation: one run in five was "short" by design).
SHORT_RUN_PCT = 5.0
# #443: history bound per mode (~90 days at 16 runs a day) and in days
MAX_SAMPLES_PER_MODE = 1500
MAX_DAYS = 90


def _finite(value: Any) -> bool:
    if type(value) not in (int, float):
        return False
    try:
        return math.isfinite(value)
    except OverflowError:
        return False


def _percentile(values: list[float], pct: float) -> float:
    """Linear-interpolated percentile. pct in [0, 100]."""
    if not values:
        raise ValueError('empty')
    if pct <= 0:
        return float(min(values))
    if pct >= 100:
        return float(max(values))
    s = sorted(values)
    k = (len(s) - 1) * (pct / 100.0)
    lo = int(k)
    hi = min(lo + 1, len(s) - 1)
    frac = k - lo
    return float(s[lo] + (s[hi] - s[lo]) * frac)


def _clamp_int(value: float, lo: int, hi: int) -> int:
    return int(max(lo, min(hi, round(value))))


class AdaptiveThresholds:
    """Learn per-mode run/off/target thresholds from observed cycles.

    Thread-safety: single-threaded (called from coordinator event loop).
    Memory: O(modes * samples). Bounded by caller via periodic reset.
    """

    def __init__(self, min_samples: int = 20) -> None:
        self.min_samples = max(1, int(min_samples))
        self._run_min: dict[str, list[float]] = defaultdict(list)
        self._off_min: dict[str, list[float]] = defaultdict(list)
        self._daily_cycles: list[int] = []

    # --- observation ---

    def observe_cycle(
        self,
        mode: str | None,
        duration_s: float | None,
        off_s: float | None = None,
    ) -> bool:
        """Record one cycle. Returns True if stored."""
        m = (mode or 'unknown').strip() or 'unknown'
        stored = False
        if duration_s is not None and _finite(duration_s) and duration_s > 0:
            self._run_min[m].append(duration_s / 60.0)
            del self._run_min[m][:-MAX_SAMPLES_PER_MODE]
            stored = True
        if off_s is not None and _finite(off_s) and off_s >= 0:
            self._off_min[m].append(off_s / 60.0)
            del self._off_min[m][:-MAX_SAMPLES_PER_MODE]
            stored = True
        return stored

    def replace_off_samples(self, by_mode: Mapping[str, list[float]]) -> int:
        """Replace every mode's off-time samples (seconds in, minutes kept).

        #415: used once to drop the inflated pre-fix values. Invalid or
        negative entries are skipped. Returns the number of samples kept.
        """
        self._off_min.clear()
        kept = 0
        for mode, values in by_mode.items():
            mins = [
                float(v) / 60.0 for v in values
                if _finite(v)
                and v >= 0
            ]
            if mins:
                self._off_min[mode] = mins[-MAX_SAMPLES_PER_MODE:]
                kept += len(self._off_min[mode])
        return kept

    def replace_run_samples(self, by_mode: Mapping[str, list[float]]) -> int:
        """#443: replace every mode's run-length samples (seconds in).

        Used by the ML v2 relearn: the stored lists were never bounded
        and held split segments. Returns the number of samples kept.
        """
        self._run_min.clear()
        kept = 0
        for mode, values in by_mode.items():
            mins = [
                float(v) / 60.0 for v in values
                if _finite(v) and v > 0
            ][-MAX_SAMPLES_PER_MODE:]
            if mins:
                self._run_min[mode] = mins
                kept += len(mins)
        return kept

    def observe_day(self, cycles: int | None) -> bool:
        """Record end-of-day cycle count."""
        if type(cycles) is not int or cycles < 0:
            return False
        self._daily_cycles.append(cycles)
        del self._daily_cycles[:-MAX_DAYS]
        return True

    # --- learned thresholds ---

    def learn_short_run_min(self, mode: str | None) -> int | None:
        """p5 of run durations (minutes). None if not enough samples."""
        vals = self._run_min.get(mode or 'unknown', [])
        if len(vals) < self.min_samples:
            return None
        p5 = _percentile(vals, SHORT_RUN_PCT)
        return _clamp_int(p5, MIN_RUN_MIN, MAX_RUN_MIN)

    def learn_good_off_min(self, mode: str | None) -> int | None:
        """p50 of off durations (minutes). None if not enough samples."""
        vals = self._off_min.get(mode or 'unknown', [])
        if len(vals) < self.min_samples:
            return None
        p50 = _percentile(vals, 50.0)
        return _clamp_int(p50, MIN_OFF_MIN, MAX_OFF_MIN)

    def learn_target_cycles_per_day(self) -> int | None:
        """p50 of daily cycle counts. None if not enough days."""
        if len(self._daily_cycles) < max(3, self.min_samples // 4):
            return None
        p50 = _percentile([float(x) for x in self._daily_cycles], 50.0)
        return _clamp_int(p50, MIN_TARGET_CPD, MAX_TARGET_CPD)

    def suggest(self, mode: str | None = None) -> dict[str, int]:
        """Return all currently-learned values for a mode (may be empty)."""
        out: dict[str, int] = {}
        sr = self.learn_short_run_min(mode)
        if sr is not None:
            out['short_run_threshold_min'] = sr
        go = self.learn_good_off_min(mode)
        if go is not None:
            out['good_off_threshold_min'] = go
        tgt = self.learn_target_cycles_per_day()
        if tgt is not None:
            out['target_cycles_per_day'] = tgt
        return out

    # --- introspection ---

    def sample_count(self, mode: str | None = None) -> dict[str, int]:
        """Return per-kind sample counts."""
        m = mode or 'unknown'
        return {
            'run': len(self._run_min.get(m, [])),
            'off': len(self._off_min.get(m, [])),
            'days': len(self._daily_cycles),
        }

    def modes(self) -> list[str]:
        keys = set(self._run_min) | set(self._off_min)
        return sorted(keys)

    def dominant_mode(self) -> str | None:
        """Return the mode with the most recorded run samples, or None."""
        counts: dict[str, int] = {
            m: len(self._run_min.get(m, [])) for m in self.modes()
        }
        filtered: dict[str, int] = {m: n for m, n in counts.items() if n > 0}
        if not filtered:
            return None
        best: tuple[str, int] = max(filtered.items(), key=lambda kv: kv[1])
        return best[0]

    def total_samples(self) -> int:
        n = sum(len(v) for v in self._run_min.values())
        n += sum(len(v) for v in self._off_min.values())
        return n

    # --- persistence ---

    def to_dict(self) -> dict[str, Any]:
        return {
            'min_samples': self.min_samples,
            'run_min': {k: list(v) for k, v in self._run_min.items()},
            'off_min': {k: list(v) for k, v in self._off_min.items()},
            'daily_cycles': list(self._daily_cycles),
        }

    @classmethod
    def from_dict(cls, data: Mapping[str, Any] | None) -> AdaptiveThresholds:
        if not isinstance(data, Mapping) or not data:
            return cls()
        ms = data.get("min_samples")
        inst = cls(min_samples=ms if type(ms) is int and ms > 0 else 20)
        for key, target, allow_zero in (("run_min", inst._run_min, False), ("off_min", inst._off_min, True)):
            modes = data.get(key)
            if isinstance(modes, Mapping):
                for mode, samples in modes.items():
                    if isinstance(samples, list):
                        valid = [float(x) for x in samples if _finite(x) and (x > 0 or (allow_zero and x == 0))]
                        if valid:
                            target[mode] = valid[-MAX_SAMPLES_PER_MODE:]
        dc = data.get("daily_cycles")
        if isinstance(dc, list):
            inst._daily_cycles = [x for x in dc if type(x) is int and x >= 0][-MAX_DAYS:]
        return inst

    def reset(self, mode: str | None = None) -> None:
        """Clear data. If mode given, only that mode's run/off lists."""
        if mode is None:
            self._run_min.clear()
            self._off_min.clear()
            self._daily_cycles.clear()
        else:
            self._run_min.pop(mode, None)
            self._off_min.pop(mode, None)

    def __repr__(self) -> str:  # pragma: no cover
        return (
            f'AdaptiveThresholds(min_samples={self.min_samples}, '
            f'modes={len(self.modes())}, samples={self.total_samples()})'
        )
