"""Revisions do not become missed opportunities and flat rates stay neutral."""
import json

import pytest

from custom_components.daikin_cycle_ml.engine import advice, day_plan, price_shift

H = 3600.0
T0 = 1_765_000_000.0


def test_revised_solar_opportunities_count_only_when_supported():
    state = {}

    def record(at, start, *, cancel=False):
        return advice.record(
            state, now=at, automation="automation.solar", blueprint="solar_boost", role="solar_boost",
            data={} if cancel else {"action": "Boost", "slot_ts": start, "check_ts": start + H,
                                    "expires_h": (start + H - at) / H, "expected_kwh": 2.0},
        )

    slot = T0 + 2 * H
    for at in (T0, T0 + 60, T0 + 120):
        record(at, slot)
    assert advice.score(state, T0 + 180, 7)["missed_kwh"] == 0
    state["solar_export"] = [[slot, 2.0]]
    advice.settle(state, slot + H + 1)
    assert advice.score(state, slot + H + 1, 7)["missed_kwh"] == 2.0
    second, third = slot + 3 * H, slot + 5 * H
    record(slot + 2 * H, second)
    record(slot + 2 * H + 60, second, cancel=True)
    record(second + H + 1, third)  # unrelated slot expires without supporting export
    advice.settle(state, third + H + 1)
    restored = {"advice": advice.normalize(json.loads(json.dumps(state["advice"])))}
    for days in (7, 30):
        score = advice.score(restored, third + H + 1, days)
        assert score["missed_kwh"] == 2.0
        assert score["scored"] == 1
        assert sum(r["status"] == "superseded" for r in restored["advice"]) == 3


@pytest.mark.parametrize("lang", ["en", "nl", "fr", "it"])
@pytest.mark.parametrize("kind", ["fixed", "dynamic", None])
def test_flat_quotes_do_not_claim_expensive_hours(lang, kind):
    hours = [T0 + k * H for k in range(6)]
    acts = [{"kind": "coast", "start": hours[3], "end": hours[5]}]

    def render(rates, source):
        rows = day_plan.price_row(hours, list(zip(hours, rates, strict=True)))
        view = price_shift.decide({"house": {"ok": True}, "actions": acts, "price": rows, "price_kind": source},
                                  now=hours[4], defrost=False, solar_want=False, lang=lang)
        assert view["want"] == "coast"
        return view["window"]["text"]

    flat = render([0.25] * 6, kind)
    dear = {"en": "dear hours", "nl": "dure uren", "fr": "heures chères", "it": "ore care"}[lang]
    assert dear not in flat
    assert dear in render([0.1, 0.1, 0.1, 0.4, 0.4, 0.1], "dynamic")
