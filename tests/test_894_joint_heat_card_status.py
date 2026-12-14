"""The native Plan tab names a missing input without claiming a solar action."""
from typing import Any

from tests.test_652_planner_card import _node, _text


def _case(report: dict[str, Any] | None, *, lang: str = "en", stale: bool = False) -> dict[str, Any]:
    entity = "sensor.daikin_cycle_ml_plan"
    now = 1_797_246_000
    return {
        "states": {entity: {"state": "ok", "attributes": {
            "start": now - 3600, "end": now + 82800, "hours": 24, "ts": now, "now": now,
            "price": [], "actions": [], "joint_heat_advice": report,
        }}},
        "entities": {entity: {"platform": "daikin_cycle_ml", "translation_key": "plan", "device_id": "test"}},
        "config": {"currency": "EUR", "time_zone": "Europe/Brussels"},
        "lang": lang, "clock": now + (7200 if stale else 0),
    }


def test_joint_solar_explains_why_existing_schedules_are_unchanged() -> None:
    report = {"status": "withheld", "reason": "joint_model_unverified", "mode": "advice",
              "native_schedule_unchanged": True, "next": None}
    out = _node({
        "waiting": _case(report),
        "active": _case({**report, "reason": "reheat_in_progress"}),
        "no_capability": _case(None),
        "stale": _case(report, stale=True),
        "bad": _case({**report, "mode": "act"}),
        "unsupported_reason": _case({**report, "reason": "unrecognized"}),
        "nl": _case(report, lang="nl"),
        "fr": _case(report, lang="fr"),
        "it": _case(report, lang="it"),
    })["cases"]
    html = {k: v["html"]["plan"] for k, v in out.items()}
    assert "Solar for rooms and hot water" in _text(html["waiting"])
    assert "The normal schedule stays in place." in _text(html["waiting"])
    assert "The tank is already reheating." in _text(html["active"])
    for k in ("no_capability", "stale", "bad", "unsupported_reason"):
        assert "data-joint-solar-status" not in html[k]
    assert "Het normale schema blijft gelden." in _text(html["nl"])
    assert "La programmation habituelle reste en place." in _text(html["fr"])
    assert "Il programma abituale rimane invariato." in _text(html["it"])
