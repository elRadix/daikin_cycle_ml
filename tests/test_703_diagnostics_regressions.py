"""Issue #703: export provenance, day boundaries, and source size."""
import datetime as dt
import json
from types import SimpleNamespace
from zoneinfo import ZoneInfo

from homeassistant.util import dt as dt_util

from custom_components.daikin_cycle_ml import diagnostics as diag


async def test_auto_diagnostics_describes_selected_individual_sources(hass):
    hass.states.async_set("sensor.old_mono", "unavailable", {"rps": 11})
    hass.states.async_set("sensor.active_rps", "55")
    coord = SimpleNamespace(
        source_type="auto", source_entity="sensor.old_mono",
        _source_resolution={"chosen": "individual", "supplemented_from_mono": 0},
        data=SimpleNamespace(
            attrs={"rps": 55}, source_entity_ids=("sensor.active_rps", "sensor.missing"),
        ),
    )
    out = diag._source_full(hass, coord)
    assert out["type"] == "individual" and out["available"]
    assert out["configured_monolithic_entity_id"] == "sensor.old_mono"
    assert out["supplemented_from_mono"] == 0
    assert out["attributes_full"] == {"rps": 55}
    assert [s["entity_id"] for s in out["selected_entities"]] == ["sensor.active_rps", "sensor.missing"]
    assert out["selected_entities"][0]["last_reported_ts"] is not None
    assert out["selected_entities"][1]["last_reported_ts"] is None
    coord.source_type = "individual"
    coord.source_entity = None
    coord.data = None
    unavailable = diag._source_full(hass, coord)
    assert unavailable["reason"] == "individual_sources_unavailable"
    assert unavailable["attributes_full"] == {}


async def test_source_attribute_size_is_bounded_even_for_one_large_unicode_value(hass):
    attrs = {"too_large": "🌡" * 20_000, "indoor": 20.5, "token": "redacted in export"}
    hass.states.async_set("sensor.large", "on", attrs)
    coord = SimpleNamespace(source_type="monolithic", source_entity="sensor.large")
    out = diag._source_full(hass, coord)
    assert out["attributes_truncated"] and out["attributes_omitted"] == 1
    assert out["attributes_full"]["indoor"] == 20.5
    assert "too_large" not in out["attributes_full"]
    assert len(json.dumps(out["attributes_full"], default=str).encode()) <= diag.SOURCE_ATTRS_MAX_BYTES


def test_runtime_period_uses_home_assistant_midnight_on_dst_day(monkeypatch):
    tz = ZoneInfo("Europe/Brussels")
    with monkeypatch.context() as patch:
        patch.setattr(dt_util, "DEFAULT_TIME_ZONE", tz)
        # At local 03:30 on the spring transition, only 150 real minutes elapsed.
        now = dt.datetime(2026, 3, 29, 3, 30, tzinfo=tz).timestamp()
        midnight = dt.datetime(2026, 3, 29, 0, 0, tzinfo=tz).timestamp()
        coord = SimpleNamespace(
            store=SimpleNamespace(cycles_intersecting=lambda start, end: [
                {"start_ts": midnight - 1800, "end_ts": now},
            ]),
            detector=SimpleNamespace(snapshot=lambda: {"state": "idle"}),
        )
        out = diag._runtime_check(coord, SimpleNamespace(attrs={}), now)
        assert out["elapsed_min"] == 150 and out["cycles_min"] == 150
        assert out["native_daily"] is None
        snap = SimpleNamespace(attrs={"Stats: Compressor run today (min)": 150})
        out = diag._runtime_check(coord, snap, now)
        assert out["native_daily"] is True and out["coverage_pct"] == 100


def test_p1p2_diagnostics_keeps_bridge_identity():
    mapping = {"flow": "sensor.bridge_flow"}
    coordinator = SimpleNamespace(
        source_type="p1p2", p1p2_prefix=None, p1p2_map=mapping,
        _source_resolution={"mode": "p1p2", "saved_map": True, "prefix": "bridge",
                            "mapping": mapping, "read": 1},
    )
    out = diag._source_full(SimpleNamespace(), coordinator)
    assert out["entity_id"] is None and out["type"] == "p1p2"
    assert out["available"] and out["mapped"] == out["configured_mapped"] == out["read"] == 1
    assert out["prefix"] == "bridge"
