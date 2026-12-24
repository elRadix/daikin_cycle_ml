"""#1639: hostile values, what stays after removal, and limits."""
from __future__ import annotations

import copy
import json
import time
from pathlib import Path
from types import SimpleNamespace
from typing import Any
from unittest.mock import patch

import pytest

from custom_components.daikin_cycle_ml import control, entry_files, services
from custom_components.daikin_cycle_ml.const import ATTR_DHW_TANK_TEMP, ATTR_FLOW_SENSOR, ATTR_LEAVING_WATER_BEFORE_BUH, DOMAIN
from custom_components.daikin_cycle_ml.engine import dhw_schedule, energy_detect
from custom_components.daikin_cycle_ml.engine import model_datasheets as md
from custom_components.daikin_cycle_ml.engine.attribute_reader import _normalize, read
from custom_components.daikin_cycle_ml.engine.espaltherma_v2 import resolver
from homeassistant.core import HomeAssistant
from tests.test_574_blueprint_support import SRC, _setup

SCHEDULE = Path(__file__).parent / "fixtures/states/onecta_dhw_schedule_prod1.json"


# ---------- 1. a value no sensor can measure ----------

@pytest.mark.parametrize("glitch", [3276.7, -3276.8, 65535, "1e308", -1e308, 127, None])
async def test_one_broken_reading_leaves_the_day_alone(hass: HomeAssistant, freezer: Any, glitch: Any) -> None:
    entry = await _setup(hass)
    coord = entry.runtime_data
    attrs = dict(hass.states.get(SRC).attributes)
    for number in range(7):
        freezer.tick(30)
        broken = {"Leaving water temp. before BUH (R1T)": glitch} if number == 3 else {}
        hass.states.async_set(SRC, "Online", {**attrs, **broken, "n": number})
        await coord.async_refresh()
        assert coord.last_update_success
    assert 0 < sum(row["th"] for row in coord._energy_acc.values()) < 0.3
    assert sum(row["el"] for row in coord._energy_acc.values()) < 0.1


def test_the_limits_per_attribute(hass: HomeAssistant) -> None:
    assert _normalize("64.2", ATTR_DHW_TANK_TEMP) == 64.2 and _normalize(-40.7, ATTR_DHW_TANK_TEMP) == -40.7
    assert _normalize("127.0", ATTR_DHW_TANK_TEMP) is None and _normalize(65535, ATTR_FLOW_SENSOR) is None
    assert _normalize("1e300") is None and _normalize("65535", "Error code") == 65535.0
    assert read(SimpleNamespace(attributes={"Leaving water temp. (R1T)": 3276.7}))[ATTR_LEAVING_WATER_BEFORE_BUH] is None
    # shown in Fahrenheit: judged after the conversion
    for shown, expected in (("140", 60.0), ("5930", None)):
        hass.states.async_set("sensor.lwt", shown, {"unit_of_measurement": "°F"})
        assert resolver._read_entity_state(hass, "sensor.lwt", ATTR_LEAVING_WATER_BEFORE_BUH) == expected


# ---------- 2. data from a cloud ----------

def test_a_price_list_with_an_impossible_date() -> None:
    good = {"start": "2026-12-24T10:00:00+01:00", "value": 0.3}
    for start in ("0001-01-01T00:00:00", "x", 10**400, float("inf"), None):
        rows = energy_detect.hourly_prices("nordpool", {"raw_today": [{"start": start, "value": 0.2}, good]})
        assert [price for _, price in rows] == [0.3]


def test_a_schedule_with_a_damaged_meta() -> None:
    raw = json.loads(SCHEDULE.read_text(encoding="utf-8"))
    whole = dhw_schedule.parse_onecta(raw)

    def damaged(node: Any) -> Any:
        if isinstance(node, dict):
            return {key: "x" if key == "meta" else damaged(value) for key, value in node.items()}
        return node

    parsed = dhw_schedule.parse_onecta(damaged(copy.deepcopy(raw)))
    assert whole and parsed and parsed.keys() == whole.keys()


async def test_a_call_counter_without_a_number(hass: HomeAssistant) -> None:
    entry = await _setup(hass)
    tracker = control.tracker_of(entry.runtime_data)
    with patch("custom_components.daikin_cycle_ml.blueprint_support.controls_cached", return_value={"onecta_ratelimit": "sensor.left"}):
        for shown, expected in (("inf", {}), ("12", {"onecta": 12})):
            hass.states.async_set("sensor.left", shown)
            assert tracker._live() == expected


# ---------- 3. nothing stays after removal ----------

async def test_removal_takes_its_files_along(hass: HomeAssistant, hass_storage: dict[str, Any]) -> None:
    entry = await _setup(hass)
    await md.save_user(hass, entry.entry_id, {"MY08": {"family": "Split"}})
    await hass.config_entries.async_unload(entry.entry_id)
    assert [key for key in hass_storage if entry.entry_id in key]
    await hass.config_entries.async_remove(entry.entry_id)
    await hass.async_block_till_done()
    assert not [key for key in hass_storage if entry.entry_id in key]


async def test_removal_keeps_what_could_not_be_put_back(hass: HomeAssistant, caplog: pytest.LogCaptureFixture) -> None:
    assert not any("control" in key for key in entry_files.store_keys("e1", control=False))
    with patch.object(entry_files.Store, "async_remove", side_effect=OSError):
        await entry_files.async_remove_stores(hass, "e1", control=True)
    assert "failed to remove" in caplog.text and "e1" not in caplog.text


def test_the_database_goes_with_its_side_files(tmp_path: Path) -> None:
    path = tmp_path / "x.db"
    for name in ("x.db", "x.db-wal"):
        (tmp_path / name).write_text("x")
    entry_files.remove_database(path)
    assert not list(tmp_path.iterdir())


# ---------- 4. reports of a blueprint have limits ----------

async def test_a_report_is_cut_and_the_reporters_are_counted(hass: HomeAssistant) -> None:
    entry = await _setup(hass)
    tracker = control.tracker_of(entry.runtime_data)

    async def report(automation: str) -> Any:
        return await hass.services.async_call(DOMAIN, "report_action", {
            "entry_id": entry.entry_id, "automation": automation, "blueprint": "solar_boost", "reason": "r" * 50_000},
            blocking=True, return_response=True)

    assert (await report("automation.a"))["recorded"]
    assert "r" * 1001 not in json.dumps(tracker.state)
    assert len(control.SCHEMA_REPORT({"automation": "a.b", "blueprint": "x", "why": "w" * 9000})["why"]) == 1000
    with pytest.raises(control.vol.Invalid):
        control.SCHEMA_REPORT({"automation": "a" * 256, "blueprint": "x"})
    with patch.object(control, "MAX_REPORTERS", 1):
        assert await report("automation.b") == {"recorded": False}
        assert (await report("automation.a"))["recorded"]


# ---------- 5. maintenance cannot empty the history ----------

@pytest.mark.parametrize("days", [0, -5])
def test_maintenance_keeps_at_least_a_day(days: int) -> None:
    for key in ("cycle_retention_days", "alert_retention_days"):
        with pytest.raises(services.vol.Invalid):
            services.SCHEMA_RUN_MAINTENANCE({"entry_id": "e1", key: days})
        assert services.SCHEMA_RUN_MAINTENANCE({"entry_id": "e1", key: 1})[key] == 1
