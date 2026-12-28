"""#1881: COP today is the day's heat divided by its electricity, as in reports."""
import pytest

from custom_components.daikin_cycle_ml.coordinator import DaikinCycleMLCoordinator, DataSnapshot, _forecast_day
from tests.test_v2_ha_lifecycle_e2e import _make_entry

NOW = 1_798_470_000.0


@pytest.mark.parametrize(("el", "change", "cop"), [
    (9.4, None, 5.46),           # 51.32 / 9.4: the value of Reports
    (0.05, None, 5.57),          # too little electricity for a ratio
    (9.4, "boiler", 5.57),       # a boiler's heat may be in the total
    (9.4, "yesterday", 5.57),    # energy of another day
    (9.4, "empty", None),        # no sample today
])
async def test_cop_today_matches_the_energy(hass, el, change, cop):
    c = DaikinCycleMLCoordinator(hass, _make_entry(hass, "cop"))
    c._maybe_reset_daily_accumulators(NOW)
    c._cop_today_cache_day_start = _forecast_day(hass, NOW).today
    c._cop_today_cache = {} if change == "empty" else {"cop": 5.57, "samples_today": 145}
    c._energy_hwm["heating"].update(th=42.56, el=el * 0.75)
    c._energy_hwm["dhw"].update(th=8.76, el=el * 0.25)
    if change == "boiler":
        c._unattributed_heat_modes().add("heating")
    if change == "yesterday":
        c._energy_day_key = "2026-01-01"
    snap = DataSnapshot()
    c._publish_cop_history(NOW, snap)
    assert snap.cop_combined_today.get("cop") == cop
    if cop:
        assert snap.cop_combined_today["samples_today"] == 145 and c._cop_today_cache["cop"] == 5.57
