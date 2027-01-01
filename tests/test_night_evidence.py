"""Deterministic counter, power, room and Recorder boundary cases."""
import math
from datetime import UTC, datetime
from types import SimpleNamespace as NS

from custom_components.daikin_cycle_ml.engine.night_evidence import analyse, reconcile
from custom_components.daikin_cycle_ml.night_report import report, trace


def test_disagreement_and_resets():
    rows = dict(unit=[(0, 40), (15, math.nan), (25, 40), (60, 41)],
                compressor_running=[(0, 0), (60, 1)],
                compressor_starts_today=[(0, 0), (60, 4)],
                buh_w=[(0, 0), (60, 3000), (300, 0)], buh_kwh=[(0, 0), (360, 0.1)])
    out = reconcile(rows, 0, 3600)
    assert out["confirmed_starts"] == 1 and out["native_excess"] == 3
    assert reconcile(dict(rows, defrost_active=[(0, 1)]), 0, 3600)["buh_steps_starting_in_defrost"] == 1
    assert out["buh_difference_kwh"] == 0.1 and out["unit_interrupted"]
    for bad in ([(0, 2), (60, 1)], [(0, 2), (1, math.nan), (90, 2)], [(0, 1), (1, math.nan)]):
        assert reconcile(dict(rows, unit=bad), 0, 3600)["confirmed_starts"] is None
    assert reconcile({}, 0, 3600)["buh_difference_kwh"] is None


def test_shared_and_local_demand():
    axis = list(range(0, 300 * 96, 300))
    def constant(v):
        return [(0, v)]
    rows = dict(heating_active=constant(1), dhw_active=constant(0), trim=constant(1),
                defrost_active=[(t, int(i in [15, 35, 55, 94])) for i, t in enumerate(axis)],
                offset=[(0, 1), (70 * 300, 2)],
                lwt=[(t, 32 if i < 6 else 28) for i, t in enumerate(axis)],
                rps=[(t, 32 if i < 3 else 18) for i, t in enumerate(axis)],
                r0=[(t, 19 if i%20 == 16 else 20, 22) for i,t in enumerate(axis)],
                f0=[(t, 90) for t in axis])
    rows["r1"] = rows["r2"] = [(t, 21, 21) for t in axis]
    result = analyse(rows, 0, 96 * 300)
    assert result["local_shortfall"] == [0] and not result["control_authority"]
    assert result["lead_minutes"]["median"] == 15
    assert result["offset_unchanged_during_drop"] == [True]
    assert result["rooms"][0]["events"]["defrost_active"]["predicted_loss_k"] == 1
    assert result["rooms"][0]["trim_error_reduction_k"]["n"] == 1
    assert result["rooms"][0]["high_fan_shortfall_minutes"] == 480
    assert result["recent_disturbances"] == ["defrost_active"]
    assert analyse({}, 0, 0)["rooms"] == []


def point(state, **attrs):
    return NS(state=state, attributes=attrs, last_updated=datetime(2026, 12, 1, tzinfo=UTC))


def test_units_and_missing_data():
    assert not trace("r1", [point("heat", temperature_unit="°F")])
    assert not trace("buh_w", [point("1", unit_of_measurement="kW")])
    assert not trace("unit", [point("nan")])
    assert not trace("unit", [point("x")])
    assert trace("defrost_active", [point("off")])[0][1] == 0
    assert trace("f0", [point("on", percentage=80)])[0][1] == 80
    lost = trace("unit", [point("unknown")])
    assert len(lost[0]) == 2 and reconcile({"unit": lost}, 0, 3600)["unit_delta"] is None
    assert math.isnan(trace("r0", [point("unavailable")])[0][1])
    assert trace("r0", [point("heat", temperature_unit="°C", current_temperature=20, temperature=21)])[0][1:] == (20, 21)


async def test_report(hass, monkeypatch):
    from homeassistant.components.recorder import history
    from homeassistant.helpers import entity_registry as er
    from homeassistant.helpers import label_registry as lr
    from homeassistant.helpers import recorder

    registry = er.async_get(hass)
    for name in ("dcm_abc_unit", "dcm_abc_buh_w", "other"):
        lr.async_get(hass).async_create(name)
    e = registry.async_get_or_create("sensor", "test", "one")
    assert (await report(hass, "abc"))["status"] == "unbound_or_no_recorder"
    registry.async_update_entity(e.entity_id, labels={"dcm_abc_unit", "dcm_abc_buh_w"})
    assert (await report(hass, "abc"))["status"] == "ambiguous_binding"
    registry.async_update_entity(e.entity_id, labels={"dcm_abc_unit", "other"})
    monkeypatch.setattr(hass.config, "components", hass.config.components | {"recorder"})
    monkeypatch.setattr(recorder, "get_instance", lambda _: hass)
    monkeypatch.setattr(history, "get_significant_states", lambda *a, **k: {})
    assert (await report(hass, "abc"))["missing"] == ["unit"]

    def fail(*args, **kwargs):
        raise RuntimeError("offline")

    monkeypatch.setattr(history, "get_significant_states", fail)
    assert (await report(hass, "abc"))["status"] == "history_unavailable"
