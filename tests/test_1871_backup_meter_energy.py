"""The daily energy counts the backup heater's own meter, like the live power and the COP."""
from __future__ import annotations

import pytest
from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.daikin_cycle_ml.const import ATTR_INV_FREQUENCY_RPS, DOMAIN
from tests import loop_clock
from tests.test_1269_entity_reporting import _full_attrs
from tests.test_1500_split_live_power import AT, BACKUP, COP, MAIN, POWER, SOURCE


@pytest.mark.parametrize(("backup", "external", "el_kw", "th_kw"), [
    ("2400", None, 3.3, 4.85),      # both meters; the heat was 0.9 kW x COP 1.47 = 1.3 kW
    ("-2", None, 0.9, 4.85),        # idle offset of the clamp: nothing added
    ("2400", "3.2", 3.3, 2.88),     # the user's own COP stays tied to the main meter
])
async def test_real_ticks_book_both_meters(hass, freezer, monkeypatch, backup, external, el_kw, th_kw) -> None:
    monkeypatch.setattr(hass.loop, "time", loop_clock.moving())     # a frozen loop clock can wait for ever
    freezer.move_to(AT)
    frame = {**_full_attrs(), ATTR_INV_FREQUENCY_RPS: 25, "Stats: Heat output (kW)": 4.85,
             "BUH Step1": "OFF", "BUH Step2": "OFF"}

    def report() -> None:
        hass.states.async_set(BACKUP, backup, POWER, force_update=True)
        hass.states.async_set(MAIN, "900", POWER, force_update=True)
        hass.states.async_set(SOURCE, "Online", frame, force_update=True)
        if external:
            hass.states.async_set(COP, external, {}, force_update=True)

    report()
    entry = MockConfigEntry(
        domain=DOMAIN, data={"model": "ETVX12S23EJ6V", "source_sensor": SOURCE, "source_type": "monolithic"},
        options={"power_sensor_entity": MAIN, "buh_power_sensor_entity": BACKUP, "cop_sensor_entity": COP})
    entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    try:
        await hass.async_block_till_done()
        c = entry.runtime_data

        async def tick() -> dict[str, float]:
            freezer.tick(30)
            report()
            await c.async_refresh()
            await hass.async_block_till_done()
            return {k: sum(m[k] for m in c.energy_snapshot.values()) for k in ("el", "th")}

        before = await tick()
        for _ in range(10):
            after = await tick()
        hours = 300 / 3600
        assert (after["el"] - before["el"]) / hours == pytest.approx(el_kw, abs=0.01)
        assert (after["th"] - before["th"]) / hours == pytest.approx(th_kw, abs=0.03)
    finally:
        await hass.config_entries.async_unload(entry.entry_id)
