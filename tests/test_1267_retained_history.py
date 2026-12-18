"""#1267: ESP report gaps must not erase measured history or model details."""
import time
from unittest.mock import AsyncMock

import pytest

from custom_components.daikin_cycle_ml.const import (
    ATTR_COP,
    ATTR_INV_FREQUENCY_RPS,
    SOURCE_TYPE_AUTO,
    SOURCE_TYPE_INDIVIDUAL,
)
from custom_components.daikin_cycle_ml.coordinator import DaikinCycleMLCoordinator
from custom_components.daikin_cycle_ml.sensor import SENSOR_DEFS
from tests.test_990_local_hybrid_cop import _samples
from tests.test_v2_cop_daily_e2e import _mk_fresh_db
from tests.test_v2_flap_recovery_e2e import _full_attrs
from tests.test_v2_ha_lifecycle_e2e import (
    _make_entry,
    _patch_platforms,
    _set_v2_entities,
    _teardown,
)


@pytest.mark.parametrize("mode", [SOURCE_TYPE_AUTO, SOURCE_TYPE_INDIVIDUAL])
async def test_retained_history_across_midnight(hass, freezer, tmp_path, mode):
    await hass.config.async_set_time_zone("Europe/Brussels")
    freezer.move_to("2026-12-18 22:52:00+00:00")
    _patch_platforms(hass)
    entry = _make_entry(hass, "history", mode)
    c = DaikinCycleMLCoordinator(hass, entry)
    c.db = db = await _mk_fresh_db(tmp_path)
    c._maybe_collect_cop_sample = AsyncMock()
    c._maybe_refresh_stooklijn = AsyncMock()
    try:
        now = time.time()
        await _samples(db, [(now - 4200, 5, "heating", 0, 0), (now - 3900, 3, "dhw", 0, 0)])
        assert await db.async_rollup_cop_hourly(window_hours=3) == 2
        _set_v2_entities(hass, {**_full_attrs(), ATTR_INV_FREQUENCY_RPS: 25})
        freezer.tick(450)
        _set_v2_entities(hass, {ATTR_COP: 7.25})
        values = {s["key"]: s["value_fn"] for s in SENSOR_DEFS}
        for _ in range(2):
            c.data = snap = await c._async_update_data()
            assert snap.retained_individual and not snap.errors
            assert snap.cop is None and snap.cop_normalized_a7w35 is None
            assert values["cop_today"](snap, c) == 5
            assert values["cop_combined_today"](snap, c) == 4
            assert values["spf_season"](snap, c) == 4
            assert values["cop_mean_week"](snap, c) == 5
            assert values["cop_dhw_month"](snap, c) == 3
            assert values["cop_cooling_month"](snap, c) is None
            assert snap.datasheet["model"] == "epra12eav3"
            freezer.tick(10)

        freezer.tick(20)
        c.data = snap = await c._async_update_data()
        assert snap.retained_individual and not snap.errors
        assert not snap.cop_today and not snap.cop_combined_today
        assert values["spf_season"](snap, c) == 4
        c._maybe_collect_cop_sample.assert_not_awaited()
        c._maybe_refresh_stooklijn.assert_not_awaited()
    finally:
        await db.async_close()
        await _teardown(hass, entry)
