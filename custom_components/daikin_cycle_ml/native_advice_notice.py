"""#1617: an advice, a question or a plan names the proposal and the readings behind it."""
from __future__ import annotations

from collections.abc import Mapping
from typing import TYPE_CHECKING, Any

from .engine.native_action_facts import TRIM
from .engine.native_advice_words import advised, asked
from .native_action_log import code_of, facts_of
from .native_profiles import HOT

if TYPE_CHECKING:
    from .native_ask_intent import NoticeIntent

REPEAT_S = 12 * 3600          # the same advice within this time gives no second message
_LIKE = {"review_schedule_move": "schedule_moved", "consider_start": "heating_on"}


def details(feature: str, decision: str, advice: Mapping[str, Any], auto: Mapping[str, Any], coordinator: Any) -> dict[str, Any]:
    """The proposal of an advice and its readings."""
    trim = (advice.get("trim") or {}) if feature == TRIM else {}
    tank = (auto.get("dhw_boost") or {}).get("target_c") if decision == "review_boost" else None
    facts = facts_of(feature, _LIKE.get(decision, "setting_changed"), auto, coordinator, None, tank, trim)
    return {"proposal": advised(decision, trim, auto), "facts": facts}


def question(intent: NoticeIntent, auto: Mapping[str, Any], coordinator: Any) -> dict[str, Any]:
    """The proposal of a question. A schedule is not a reading: it counts as moved."""
    old, new = (value if isinstance(value, (str, int, float)) else None for value in (intent.change.before, intent.change.after))
    code = code_of(intent.feature, new, old, intent.returning)
    if intent.returning:
        old, new = new, old
    return {"proposal": asked(intent.feature, code, auto, intent.returning) or None,
            "facts": facts_of(intent.feature, code, auto, coordinator, old, new)}


def planned(kind: str, feature: str, auto: Mapping[str, Any], coordinator: Any) -> dict[str, Any]:
    """The proposal of a planned window. The window itself has its own line."""
    facts = facts_of(feature, "planned", auto, coordinator, None, None)
    return {"proposal": f"plan_{kind}", "facts": {key: value for key, value in facts.items() if key not in ("ran_min", "window")}}


def history(log: list[dict[str, Any]], feature: str, new: Mapping[str, Any]) -> tuple[str, dict[str, Any]]:
    """Whether this advice is new, the same as the last one or another one, and what came before."""
    last = max((row for row in log if row.get("mode") == "advise" and row.get("feature") == feature),
               key=lambda row: row["ts"], default=None)
    if last is None:
        return "new", {}
    said = last.get("proposal") or last.get("reason")
    same = said == new["proposal"] and (
        feature != HOT or (last.get("facts") or {}).get("moved") == new["facts"].get("moved"))
    first = last["prior_at"] if same and last.get("status") == "repeated" and "prior_at" in last else last["ts"]
    return ("repeated" if same else "revised"), {"prior_proposal": said, "prior_at": first}


def trim_question(trim: Mapping[str, Any]) -> str | None:
    old, new = trim.get("baseline"), trim.get("requested")
    if not isinstance(old, (int, float)) or not isinstance(new, (int, float)) or old == new:
        return None
    return "room_cold" if new > old else "room_warm"
