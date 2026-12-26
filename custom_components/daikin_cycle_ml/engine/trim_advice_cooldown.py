"""Per-load memory for discretionary Comfort Trim advice, never equipment authority."""
from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from math import isfinite
from typing import Any

from .native_advice_words import advised

TRIM = "damped_lwt_comfort_trim"
DIRECTIONS = ("room_cold", "room_warm")


@dataclass(frozen=True, slots=True)
class Advice:
    scope: str
    direction: str
    target: float
    issued: float
    observed: float


def _finite(*values: Any) -> bool:
    return all(type(v) in (int, float) and isfinite(v) for v in values)


def advice_scope(profile: dict[str, Any]) -> str | None:
    """Only explicit Advice, not an unqualified Ask/Act shown as advice."""
    scope = profile.get("scope")
    return scope if (profile.get("mode") == profile.get("effective") == "advise"
                     and isinstance(scope, str) and scope) else None


def _same_generation(previous: Advice | None, scope: str | None, now: float) -> Advice | None:
    if (previous is None or scope is None or previous.scope != scope
            or not _finite(previous.issued, previous.observed, now)
            or not 0 <= previous.observed <= previous.issued <= now):
        return None
    return previous


def prior_in_scope(previous: Advice | None, scope: str | None, now: float, observed: float) -> Advice | None:
    """Reject previous-generation, future and backwards-clock evidence."""
    prior = _same_generation(previous, scope, now)
    if prior is None or not _finite(observed) or prior.observed > observed:
        return None
    return prior


def wait_until(previous: Advice | None, scope: str | None, target: float, direction: str,
               cooldown_hours: float, now: float, observed: float) -> float | None:
    """Wait for two configured periods before advising an opposite adjustment."""
    prior = prior_in_scope(previous, scope, now, observed)
    if (prior is None or prior.target != round(target, 2) or prior.direction == direction
            or not _finite(cooldown_hours) or not .5 <= cooldown_hours <= 12):
        return None
    until = prior.issued + 2 * cooldown_hours * 3600
    return until if now < until else None


def remember(previous: Advice | None, scope: str | None, now: float, observed: float,
             result: dict[str, Any], auto: Mapping[str, Any]) -> Advice | None:
    """A competing/deferred proposal is not an issued Trim advice.

    Keep the initial timestamp through repeated advice, neutral/deadband scans
    and temporary protection. A real changed target starts a new response window.
    The caller stores this only when publishing the completed read-only scan.
    """
    # A missing/currently stale observation cannot newly qualify an advice,
    # but is not a reason to forget an otherwise valid earlier recommendation.
    if not _finite(now, observed) or not 0 <= now - observed <= 120:
        return _same_generation(previous, scope, now)
    prior = prior_in_scope(previous, scope, now, observed)
    trim = result.get("trim") or {}
    target = trim.get("target_c")
    if target is not None and _finite(target) and prior is not None and prior.target != round(target, 2):
        prior = None
    direction = (result.get("decisions") or {}).get(TRIM)
    if (scope is None or direction not in DIRECTIONS or result.get("priority") != TRIM
            or target is None or not _finite(target) or advised(direction, trim, auto) not in DIRECTIONS):
        return prior
    if prior is not None and prior.direction == direction:
        return prior
    return Advice(scope, direction, round(target, 2), now, observed)
