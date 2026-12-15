"""#615: a P1/P2 bridge without a compressor frequency can be set up.

Tweakers feedback: an Altherma R hybrid (EVLQ) on the P1/P2 MQTT bridge
publishes no ``…_mode_compressor_rpm`` (no rpm / Hz entity at all), and the
setup refused to continue without it. The hybrid dump of #309 shows the same
on its main bridge ``hc_``: only the on/off ``binary_sensor.hc_mode_compressor``
(the frequency came from a second prefix). Replay: that dump with the ``hc_``
bridge only.
"""
from __future__ import annotations

import json
from pathlib import Path
from unittest.mock import patch

import pytest

from custom_components.daikin_cycle_ml import config_flow_p1p2 as p1
from custom_components.daikin_cycle_ml.const import (
    ATTR_COMPRESSOR_ON_P1P2,
    ATTR_INV_FREQUENCY_RPS,
    CONF_P1P2_MAP,
    CONF_SOURCE_TYPE,
    DOMAIN,
    SOURCE_TYPE_P1P2,
)
from custom_components.daikin_cycle_ml.coordinator import _detection_blocked
from custom_components.daikin_cycle_ml.engine import p1p2
from custom_components.daikin_cycle_ml.engine.cycle_detector import CycleDetector, detect_compressor_on
from homeassistant import config_entries
from homeassistant.data_entry_flow import FlowResultType

FIX = Path(__file__).parent / "fixtures" / "p1p2"
ALL = json.loads((FIX / "evlq08cv3_hybrid_hc.json").read_text(encoding="utf-8"))["states"]
HC = {eid: s for eid, s in ALL.items() if eid.split(".", 1)[1].startswith("hc_")}


def _state(dump: dict, **over: str):
    def get(eid: str):
        for sfx, val in over.items():
            if eid.endswith(sfx):
                return val
        return (dump.get(eid) or {}).get("state")
    return get


def test_the_reported_bridge_has_no_frequency() -> None:
    assert not any("rpm" in e or "frequency" in e for e in HC)
    assert HC["binary_sensor.hc_mode_compressor"]["state"] == "on"


def test_detection_and_attributes_without_frequency() -> None:
    det = p1p2.detect(HC)
    assert det.prefix == "hc_" and "compressor_hz" not in det.mapping
    assert det.mapping["compressor_on"] == "binary_sensor.hc_mode_compressor"
    assert det.missing_required == []                                   # was ["compressor_hz"]
    res = p1p2.resolve(det.mapping, _state(HC))
    assert res.attrs[ATTR_COMPRESSOR_ON_P1P2] == "ON" and ATTR_INV_FREQUENCY_RPS not in res.attrs
    assert ATTR_INV_FREQUENCY_RPS not in res.missing_required and res.unmapped == []
    assert not _detection_blocked(res.missing_required, res.attrs)     # detection not frozen
    # neither the frequency nor the on/off: still required
    bare = {k: v for k, v in det.mapping.items() if k != "compressor_on"}
    assert "compressor_hz" in p1p2.resolve(bare, _state(HC)).unmapped


def test_detector_follows_the_on_off() -> None:
    on = p1p2.resolve(p1p2.detect(HC).mapping, _state(HC)).attrs
    off = p1p2.resolve(p1p2.detect(HC).mapping, _state(HC, mode_compressor="off")).attrs
    assert detect_compressor_on(on) and not detect_compressor_on(off)
    # the frequency wins when both are there (0 Hz with the flag still on)
    assert not detect_compressor_on({**on, ATTR_INV_FREQUENCY_RPS: 0.0})
    det = CycleDetector({})
    t0 = 1_000_000.0
    for i in range(41):                    # 20 min on, then off
        assert det.update(on, now=t0 + i * 30) is None
    rec = None
    for i in range(41, 45):
        rec = rec or det.update(off, now=t0 + i * 30)
    assert rec is not None and 19 * 60 <= rec["duration_s"] <= 21 * 60


def _suggested(result, key):
    for k in result["data_schema"].schema:
        if str(k) == key:
            return (k.description or {}).get("suggested_value")
    return None


@pytest.mark.asyncio
async def test_setup_continues_with_the_on_off(hass) -> None:
    for eid, s in HC.items():
        hass.states.async_set(eid, s["state"], {"unit_of_measurement": s["unit"]} if s.get("unit") else {})
    with patch("custom_components.daikin_cycle_ml.async_setup_entry", return_value=True):
        r = await hass.config_entries.flow.async_init(DOMAIN, context={"source": config_entries.SOURCE_USER})
        r = await hass.config_entries.flow.async_configure(
            r["flow_id"], {"family": "evlq", CONF_SOURCE_TYPE: SOURCE_TYPE_P1P2})
        assert r["step_id"] == "p1p2_map"
        data = {k: _suggested(r, k) for k in p1.FORM_ROLES if _suggested(r, k)}
        assert "compressor_hz" not in data and data["compressor_on"] == "binary_sensor.hc_mode_compressor"
        # without the on/off either, the compressor is still asked for
        _, errors = p1.validate(hass, {k: v for k, v in data.items() if k != "compressor_on"})
        assert errors.get("compressor_hz") == "p1p2_role_required"
        r = await hass.config_entries.flow.async_configure(r["flow_id"], data)
        assert not r.get("errors") and r["step_id"] == "model_p1p2"      # was errors={"compressor_hz": ...}
        r = await hass.config_entries.flow.async_configure(r["flow_id"], {"model": "evlq08cv3"})
        for _ in range(8):
            if r["type"] != FlowResultType.FORM:
                break
            r = await hass.config_entries.flow.async_configure(r["flow_id"], {})
        assert r["type"] == FlowResultType.CREATE_ENTRY
        assert r["data"][CONF_P1P2_MAP]["compressor_on"] == "binary_sensor.hc_mode_compressor"


def test_indoor_code_from_the_label_resolves() -> None:
    """Tweakers follow-up: EHYHBH08AA (label, without V3) with EVLQ08CAV3 was unknown."""
    from custom_components.daikin_cycle_ml.engine.model_catalog import resolve_model_text
    for text in ("EHYHBH08AA", "ehyhbh08aa", "EHYHBH08AA / EVLQ08CAV3", "EVLQ08CAV3"):
        assert resolve_model_text(text).key == "evlq08cv3", text      # was None for the indoor code
    assert resolve_model_text("EHYHBH05AA").key == "evlq05cv3"
    assert resolve_model_text("EHYHBH0").key is None                   # too short to be one unit


@pytest.mark.asyncio
@pytest.mark.parametrize("stop_from_hz", (False, True), ids=("observed-off", "observed-zero-hz"))
async def test_mapped_on_off_outage_does_not_close_a_hybrid_cycle(
    hass, freezer, tmp_path, monkeypatch, stop_from_hz,
):
    import asyncio

    from freezegun import api as freeze_api

    from custom_components.daikin_cycle_ml import async_setup_entry
    from tests.test_512_p1p2_e2e import _entry, _teardown

    monkeypatch.setattr(asyncio.get_running_loop(), "time", freeze_api.real_monotonic)
    freezer.move_to("2026-02-18 10:00:00")
    (tmp_path / ".storage").mkdir()
    hass.config.config_dir = str(tmp_path)
    for eid, row in HC.items():
        hass.states.async_set(eid, row["state"], {"unit_of_measurement": row["unit"]} if row.get("unit") else {})
    mapping = p1p2.detect(HC).mapping
    assert "compressor_hz" not in mapping
    entity = mapping["compressor_on"]
    frequency = "sensor.hc_sensors_compressor_frequency"
    if stop_from_hz:
        mapping["compressor_hz"] = frequency
        hass.states.async_set(frequency, "unavailable", {"unit_of_measurement": "Hz"})
    entry = _entry(hass, "p1p2_no_hz_outage", "evlq08cv3", {CONF_P1P2_MAP: mapping})
    try:
        assert await async_setup_entry(hass, entry)
        coord = entry.runtime_data

        async def sample(state):
            freezer.tick(30)
            hass.states.async_set(entity, state)
            snap = await coord._async_update_data()
            coord.async_set_updated_data(snap)
            assert snap.errors_total == 0
            return snap

        on = await sample("on")
        assert on.state == "running" and on.cycle_start_ts > 0
        for _ in range(40):
            assert (await sample("on")).last_record is None
        with patch.object(coord, "_read_power_w", return_value=2000):
            fallback = await sample("unavailable")
            assert fallback.state == "running" and fallback.power_w == 2000
            assert fallback.last_record is None
        if stop_from_hz:
            hass.states.async_set(frequency, "nan", {"unit_of_measurement": "Hz"})
        for unqualified_power in (None, 50, float("inf")):
            with patch.object(coord, "_read_power_w", return_value=unqualified_power):
                outage = await sample("unavailable")
            assert outage.state == "running" and outage.cycle_start_ts == on.cycle_start_ts
            assert outage.last_record is None
            assert outage.power_w == (50 if unqualified_power == 50 else None)
        if stop_from_hz:
            hass.states.async_set(frequency, "0", {"unit_of_measurement": "Hz"})
        stop_flag = "unavailable" if stop_from_hz else "off"
        off = await sample(stop_flag)
        assert off.state == "idle" and off.last_record["end_ts"] == off.last_sample_ts
        assert off.last_record["start_ts"] == on.cycle_start_ts
        assert (await sample(stop_flag)).last_record is None
    finally:
        await _teardown(hass, entry)
