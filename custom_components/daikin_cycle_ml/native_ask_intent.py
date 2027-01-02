"""Ephemeral notification consent. Never persist or recover executable tickets."""
from __future__ import annotations

import time
from collections.abc import Container
from copy import deepcopy
from dataclasses import dataclass, replace
from uuid import uuid4

from .engine.dhw_move import WRITE_BEFORE_S
from .native_actions import Change, Conditions
from .native_journal import CONSENT_S
from .native_profiles import PRICE, SUN

LEAD_S = 300.0      # a planned command leaves this long before the start: the compressor needs about 5 min
REACT_S = 2700.0    # left of a plan after an answer: about 5 min to start and 40 min to warm the water

APPROVED = "approved_waiting"
# In charge, with a reason not to change anything at this moment. It is not back on advice.
WAITS = frozenset({"protect_tank_reserve", "scheduled_reheat_overlap", "predicted_comfort_recovery", "hot_water_priority",
                   "heating_schedule", "defrost_rescheduled", "forecast_conflict", "unverified_prediction",
                   "dhw_reserve_required", "dhw_competing_plan", "dhw_absent", "dhw_off", "peak_limit", "waiting_for_sun", APPROVED})
# An approval given before the start survives only these results: DCM waits, or a reading is briefly missing (#1847).
# The exact request and every check are compared again before the command.
KEEPS = WAITS | {"idle", "protected", "readiness_required", "incomplete_evidence", "fresh_reports_required",
                 "waiting_for_independent_report", "cycle_changed", "cloud_check"}


def starts(c: Conditions, name: str) -> float:
    """When the command of a planned window may leave. 0: at once."""
    return c.slot.start - LEAD_S if c.slot and name in (SUN, PRICE) else 0.0


def ask_until(c: Conditions, returning: bool, now: float) -> float:
    """#1845: a plan can be answered while it is still useful, every other request for CONSENT_S."""
    boost = c.move.get("boost")
    if not returning and boost:
        # An original run that already passed no longer sets the limit.
        own = boost["reheat_ts"] if boost["reheat_ts"] - WRITE_BEFORE_S > now else boost["start_ts"]
        return float(min(boost["start_ts"], own)) - WRITE_BEFORE_S
    if not returning and c.slot and not c.tank_request.startswith("tank:learned:"):
        return c.slot.end - min(REACT_S, (c.slot.end - c.slot.start) / 2)
    return now + CONSENT_S


@dataclass(frozen=True)
class NoticeIntent:
    feature: str
    ticket: str
    created: float
    expires: float
    returning: bool
    change: Change
    basis: str
    route: str
    deadline: float
    status: str = "pending"
    reason: str = ""

    def expired(self, now: float) -> bool:
        return not self.created <= now < self.expires or time.monotonic() >= self.deadline


class NoticeIntents:
    """One current proposal per function, with a bounded set of recent outcomes."""

    def __init__(self) -> None:
        self.enabled = False
        self.current: dict[str, NoticeIntent] = {}
        self.history: dict[str, NoticeIntent] = {}
        self.answers: dict[str, tuple[str, float]] = {}

    def record(self, intent: NoticeIntent, status: str, reason: str = "") -> NoticeIntent:
        item = replace(intent, status=status, reason=reason)
        self.history[item.ticket] = item
        if len(self.history) > 128:
            del self.history[next(iter(self.history))]
        return item

    def configure(self, enabled: bool) -> None:
        if self.enabled and not enabled:
            self.finish({})
        self.enabled = enabled

    def offer(self, feature: str, basis: str, route: str, change: Change, returning: bool,
              now: float, until: float | None = None) -> None:
        if not self.enabled or not route or not basis:
            return
        previous = self.current.get(feature)
        if previous is not None and previous.basis == basis:
            self.expire(previous, now)
            # Do not silently renew a declined, expired or accepted request.
            return
        if previous is not None and previous.status == "pending":
            self.record(previous, "superseded", "proposal_changed")
        elif previous is not None and previous.status == "approved":
            self.record(previous, "blocked", "proposal_changed")
        until = now + CONSENT_S if until is None else until
        self.current[feature] = NoticeIntent(feature, uuid4().hex, now, until,
                                             returning, deepcopy(change), basis, route, time.monotonic()+until-now)

    def expire(self, intent: NoticeIntent, now: float) -> NoticeIntent:
        if intent.status != "pending" or not intent.expired(now):
            return intent
        item = self.record(intent, "expired")
        self.current[item.feature] = item
        return item

    def declined(self, feature: str, basis: str) -> bool:
        item = self.current.get(feature)
        return bool(item and item.basis == basis and item.status == "declined" and not item.expired(time.time()))

    def pending(self) -> tuple[NoticeIntent, ...]:
        now = time.time()
        return tuple(v for v in (self.expire(i, now) for i in list(self.current.values())) if v.status == "pending")

    def decide(self, feature: str, ticket: str, approve: bool, route: str) -> dict[str, str]:
        now = time.time()
        item = self.current.get(feature)
        if item is None or item.ticket != ticket:
            previous = self.history.get(ticket)
            if previous is not None and previous.feature == feature:
                if previous.status in ("expired", "superseded", "blocked"):
                    return {"status": previous.status, "reason": previous.reason}
                return {"status": "already_handled", "reason": ""}
            return {"status": "superseded", "reason": "no_current_proposal"}
        item = self.expire(item, now)
        if item.status == "expired":
            return {"status": "expired", "reason": ""}
        if item.status != "pending":
            return {"status": "already_handled", "reason": ""}
        if not self.enabled or not route or item.route != route:
            updated = self.record(item, "blocked", "route_changed")
        elif approve:
            self.answers[feature] = (item.basis, now)
            updated = self.record(item, "approved")
        else:
            updated = self.record(item, "declined")
        self.current[feature] = updated
        return {"status": updated.status, "reason": updated.reason}

    def local_decision(self, feature: str, approve: bool) -> None:
        """A simultaneous authenticated dashboard answer closes the notification too."""
        item = self.current.get(feature)
        if item is not None and item.status == "pending":
            self.current[feature] = self.record(item, "approved" if approve else "declined")

    def finish(self, results: dict[str, str], held: Container[str] = ()) -> None:
        now = time.time()
        for feature, raw in list(self.current.items()):
            item = self.expire(raw, now)
            result = results.get(feature, "readiness_required")
            if (result.startswith("ask:") and item.status != "approved"
                    or result == "declined" and item.status == "declined" and not item.expired(now)):
                continue
            if item.status == "approved" and feature in held:
                continue                    # approved before the start of the plan: nothing has happened yet
            if item.status == "pending":
                self.record(item, "superseded", result)
            elif item.status == "approved":
                if result.startswith("ask:"):
                    self.record(item, "blocked", "proposal_changed")
                elif result in ("sending", "returning"):
                    self.record(item, result)
                else:
                    self.record(item, "blocked", result)
            del self.current[feature]
        self.answers.clear()
