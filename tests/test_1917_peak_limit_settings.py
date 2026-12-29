"""Per-function peak settings must never strand a live, owned adjustment."""

from __future__ import annotations

import pytest

from custom_components.daikin_cycle_ml.native_profiles import HOT, KEY
from tests.test_1086_live_provider import blueprint, real_reload  # noqa: F401
from tests.test_1581_onecta_schedule import until
from tests.test_1581_tank_target import CURVE, unit  # noqa: F401
from tests.test_1823_p1p2_reserve import rows, state


def saved(s):
    return rows(s, KEY)["profiles"][HOT]


async def profile(s):
    view = await s.command("read_profiles")
    return view, view["profiles"][HOT]


async def save(s, mode, error=None, **changes):
    view, row = await profile(s)
    return await s.command(
        "save_profile",
        feature=HOT,
        scope=row["scope"],
        revision=view["revision"],
        mode=mode,
        values={**row["values"], **changes},
        error=error,
    )


@blueprint.HASS
@pytest.mark.usefixtures("real_reload")
async def test_peak_edit_requires_the_verified_return_then_advice(hass, unit):  # noqa: F811
    s, e = unit, unit.esp
    s.name = HOT
    await s.allow()
    await until(s, ("holding",))
    assert e.writes == [58] and e.held == 58
    before, held = saved(s), state(s)
    await save(s, "act", error="peak_limit_stop_first", peak_limit_kw=3.0)
    assert saved(s) == before and state(s) == held and e.restores == 0

    # An explicit Stop is the only action that may initiate return. A lost
    # restore request must not allow the edited profile to take its place.
    lost = []

    async def nothing(msg):
        lost.append(msg)

    hass.services.async_register("button", "press", nothing)
    view, _ = await profile(s)
    await s.command("stop_function", feature=HOT, revision=view["revision"])
    await until(s, ("returning",))
    assert lost and e.held == 58 and saved(s)["permit"]["stopping"]
    during, pending = saved(s), state(s)
    await save(s, "advise", error="peak_limit_stop_first", peak_limit_kw=3.0)
    assert saved(s) == during and state(s) == pending and e.restores == 0

    hass.services.async_register("button", "press", e.press)
    await until(s, ("returning",), tick=60)
    await until(s, ("confirmed", "idle", "stopped", "no_original"))
    for _ in range(6):
        await s.scan()
        _, row = await profile(s)
        if not row["enrolled"]:
            break
    assert not row["enrolled"] and row["mode"] == "advise"
    assert (e.restores, e.held, e.curve, e.writes) == (1, -1, CURVE, [58])
    await save(s, "advise", peak_limit_kw=3.0)
    assert saved(s)["current"]["values"]["peak_limit_kw"] == 3.0
    assert saved(s)["current"]["mode"] == "advise" and not saved(s).get("permit")
    await save(s, "act", error="peak_limit_advice_only")
    await save(s, "ask", error="peak_limit_advice_only")
    for _ in range(3):
        await s.scan(tick=120)
    assert e.writes == [58] and e.restores == 1
    # Clearing the unsupported limit can restore eligibility, but never the
    # previous permission. The operator must give a new authorization.
    await save(s, "act", peak_limit_kw=0)
    assert saved(s)["current"]["mode"] == "act" and not saved(s).get("permit")
    assert e.writes == [58] and e.restores == 1


@pytest.mark.parametrize(
    "values,configured",
    [
        ({}, False),
        ({"peak_limit_kw": 0, "peak_sensor": "", "month_peak_sensor": ""}, False),
        ({"peak_limit_kw": 2.5}, True),
        ({"peak_sensor": "sensor.fixture_peak"}, True),
        ({"month_peak_sensor": "sensor.fixture_month"}, True),
    ],
)
def test_per_feature_peak_configuration(values, configured):
    from custom_components.daikin_cycle_ml.native_live_settings import peak_changed, peak_configured

    assert peak_configured(values) is configured
    record = {"current": {"values": values}}
    assert not peak_changed(record, None)
    assert not peak_changed(record, {"values": []})
    assert not peak_changed(record, {"values": {**values, "boost_k": 2}})
    for key in ("peak_limit_kw", "peak_sensor", "month_peak_sensor"):
        assert peak_changed(record, {"values": {**values, key: "changed"}})


def test_default_peak_values_do_not_prevent_ordinary_edits():
    from custom_components.daikin_cycle_ml.native_live_settings import peak_changed, possible

    record = {"current": {"mode": "act", "values": {"boost_k": 5}}, "permit": {"stopping": False}}
    defaults = {"peak_limit_kw": 0, "peak_sensor": "", "month_peak_sensor": ""}
    setting = {"mode": "act", "values": {"boost_k": 6, **defaults}}
    assert not peak_changed(record, setting) and possible(HOT, record, setting)
    record["current"]["values"].update(defaults)
    setting["values"] = {"boost_k": 6}
    assert not peak_changed(record, setting) and possible(HOT, record, setting)
    setting["values"]["peak_limit_kw"] = 2.5
    assert peak_changed(record, setting) and not possible(HOT, record, setting)


@blueprint.HASS
@pytest.mark.usefixtures("real_reload")
@pytest.mark.parametrize(
    "feature,key,value",
    [
        ("solar_boost", "peak_limit_kw", 3.0),
        ("cheap_hours_preheat", "peak_limit_kw", 2.5),
        ("solar_boost", "month_peak_sensor", "sensor.fixture_month_peak"),
        ("cheap_hours_preheat", "peak_sensor", "sensor.fixture_peak"),
    ],
)
async def test_other_peak_profiles_cannot_request_control_with_unsupported_limit(
    unit,  # noqa: F811
    feature,
    key,
    value,
):
    from tests.test_1086_profiles import edit

    view = await unit.command("read_profiles")
    msg = edit(view, feature, **{key: value})
    # Legacy blueprint peak sensors are not editable native profile fields.
    # A direct client cannot reintroduce an arbitrary entity reference.
    if key not in view["profiles"][feature]["fields"]:
        for mode in ("act", "ask", "advise"):
            await unit.command("save_profile", **dict(msg, mode=mode), error="invalid_preferences")
        assert unit.sent() == 0
        return
    await unit.command("save_profile", **dict(msg, mode="act"), error="peak_limit_advice_only")
    await unit.command("save_profile", **dict(msg, mode="ask"), error="peak_limit_advice_only")
    saved_view = await unit.command("save_profile", **msg)
    row = saved_view["profiles"][feature]
    assert row["values"][key] == value and row["mode"] == row["effective"] == "advise"
    assert not row["enrolled"] and unit.sent() == 0
    await unit.command(
        "save_profile",
        **dict(edit(saved_view, feature, **{key: 0 if key == "peak_limit_kw" else ""}), mode="act"),
    )
    view = await unit.command("read_profiles")
    row = view["profiles"][feature]
    assert not row["enrolled"] and row["mode"] == "act" and row["effective"] == "advise"
    assert unit.sent() == 0
