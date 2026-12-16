"""Scoped legacy calls and one HA reload leave a sibling entry intact."""

import json
import time
from contextlib import AsyncExitStack
from copy import deepcopy
from pathlib import Path

import pytest
from pytest_homeassistant_custom_component.common import MockConfigEntry
from tests.test_645_ask import TRIM_ADVICE
from tests.test_1012_card_settings_persistence import FIX, real_reload  # noqa: F401
from tests.test_1087_nc0_ha_lifecycle import _BASELINE

from custom_components.daikin_cycle_ml import control
from custom_components.daikin_cycle_ml.const import DOMAIN
from custom_components.daikin_cycle_ml.diagnostics import async_get_config_entry_diagnostics
from custom_components.daikin_cycle_ml.storage.migration import _per_entry_db_path
from homeassistant.const import EVENT_CALL_SERVICE
from homeassistant.core import Event, HomeAssistant, callback
from tests.test_1087_nc0_previous_db_preservation import _rows, _seed


@pytest.mark.usefixtures("real_reload")
async def test_two_entries_preserve_legacy_scope_history_and_redaction(
    hass: HomeAssistant, tmp_path: Path,
) -> None:
    fixture = json.loads(await hass.async_add_executor_job(FIX.read_text))
    start = float(int(time.time()) - 3600)
    secrets = ("nc0-synthetic-api-a-do-not-export", "nc0-synthetic-api-b-do-not-export")
    equipment: list[tuple[str, str]] = []

    @callback
    def track_equipment(event: Event) -> None:
        domain = event.data["domain"]
        if domain in {
            "climate", "water_heater", "number", "input_number",
            "switch", "select", "mqtt", "daikin_onecta",
        }:
            equipment.append((domain, event.data["service"]))

    async def unload(entry_id: str) -> None:
        assert await hass.config_entries.async_unload(entry_id)
        await hass.async_block_till_done()

    async with AsyncExitStack() as stack:
        stack.callback(hass.bus.async_listen(EVENT_CALL_SERVICE, track_equipment))
        entries = []
        snapshots = []
        for i, secret in enumerate(secrets):
            source = f"sensor.altherma_nc0_coexist_{i}"
            hass.states.async_set(source, "Online", fixture["source"]["attributes"])
            entry = MockConfigEntry(
                domain=DOMAIN, title=f"nc0_coexist_{i}",
                data={"source_sensor": source, "model": "erga08evh7", "api_key": secret},
                options={"compressor_rps_threshold": 3, "ref_indoor_c": 20.5 + i},
            )
            entry.add_to_hass(hass)
            original = tmp_path / f"prior-{i}.sqlite"
            target = _per_entry_db_path(hass, entry.entry_id)
            ts = start + i * 120
            cycle = (42, ts, ts + 900, 900, "heating", 4.5 + i, 3.25)
            sample = (43, ts + 300, 3.5 + i, 34.0, 7.0, 12.0, "heating")
            original_bytes = await hass.async_add_executor_job(
                _seed, original, target, cycle, sample,
            )
            snapshots.append((
                dict(entry.data), dict(entry.options), entry.version, entry.minor_version,
                original, original_bytes, target, (cycle, sample),
            ))
            assert await hass.config_entries.async_setup(entry.entry_id)
            stack.push_async_callback(unload, entry.entry_id)
            await hass.async_block_till_done()
            entries.append(entry)

        a, b = entries
        prior_a, prior_b = a.runtime_data, b.runtime_data
        tracker_a = control.tracker_of(prior_a)
        tracker_b = control.tracker_of(prior_b)
        assert tracker_a is not None and tracker_b is not None
        assert frozenset(hass.services.async_services()[DOMAIN]) == _BASELINE

        # A scoped release must not reach this sibling obligation.
        target_b = "number.nc0_coexist_unresolved_b"
        result = await hass.services.async_call(
            DOMAIN, "report_action", {
                "entry_id": b.entry_id, "automation": "automation.nc0_hold_b",
                "blueprint": "damped_lwt_comfort_trim", "kind": "step",
                "entity": target_b, "old": 0, "new": 2,
            }, blocking=True, return_response=True,
        )
        assert result["recorded"]
        hold_b = dict(tracker_b.state["held"][target_b])

        automation_b = "automation.nc0_advise_b"
        advice_b = await hass.services.async_call(
            DOMAIN, "report_action", {
                **TRIM_ADVICE, "automation": automation_b, "entry_id": b.entry_id, "ask": False,
            }, blocking=True, return_response=True,
        )
        assert advice_b["recorded"] and advice_b["kind"] == "advice"
        b_live_advice = deepcopy(tracker_b.state["advice"])
        assert [(row["id"], row["automation"]) for row in b_live_advice] == [(advice_b["advice_id"], automation_b)]
        assert not tracker_a.state.get("advice")

        automation_a = "automation.nc0_advise_a"
        advice = await hass.services.async_call(
            DOMAIN, "report_action", {
                **TRIM_ADVICE, "automation": automation_a, "entry_id": a.entry_id, "ask": False,
            }, blocking=True, return_response=True,
        )
        assert advice["recorded"] and advice["kind"] == "advice"
        advice_id = advice["advice_id"]
        assert isinstance(advice_id, str) and advice_id and advice_id != advice_b["advice_id"]
        a_live_advice = deepcopy(tracker_a.state["advice"])
        assert [(row["id"], row["automation"]) for row in a_live_advice] == [(advice_id, automation_a)]
        assert tracker_b.state["advice"] == b_live_advice
        release = await hass.services.async_call(
            DOMAIN, "release_control", {"entry_id": a.entry_id},
            blocking=True, return_response=True,
        )
        assert release == {"released": [], "failed": [], "held": []}

        assert await hass.config_entries.async_reload(a.entry_id)
        await hass.async_block_till_done()
        assert a.runtime_data is not prior_a and b.runtime_data is prior_b
        current_a = control.tracker_of(a.runtime_data)
        assert current_a is not None and current_a is not tracker_a
        assert current_a.state["advice"] == a_live_advice
        assert tracker_b.state["advice"] == b_live_advice
        assert tracker_b.state["held"] == {target_b: hold_b}
        assert frozenset(hass.services.async_services()[DOMAIN]) == _BASELINE

        for entry, baseline in zip(entries, snapshots, strict=True):
            data, options, version, minor, original, original_bytes, target, rows = baseline
            assert (dict(entry.data), dict(entry.options), entry.version, entry.minor_version) == (
                data, options, version, minor,
            )
            assert await hass.async_add_executor_job(_rows, target) == rows
            assert await hass.async_add_executor_job(original.read_bytes) == original_bytes
            exported = await async_get_config_entry_diagnostics(hass, entry)
            assert exported["entry"]["entry_id"] == entry.entry_id
            assert exported["entry"]["options"]["ref_indoor_c"] == options["ref_indoor_c"]
            serialized = json.dumps(exported, default=str)
            assert not any(secret in serialized for secret in secrets)

    assert not equipment
