"""Temperature support, out-of-time calibration and fallback for defrost advice."""
import aiosqlite

from custom_components.daikin_cycle_ml.engine.defrost_outlook import estimate, read
from custom_components.daikin_cycle_ml.native_profiles import SUN
from tests.test_1086_profiles import decide, native


async def test_history_and_forecast():
    forecast = [dict(ts=1, src="forecast", v=-.1), dict(ts=2, src="forecast", v=8.5),
                dict(ts=3, src="forecast", v=4), dict(ts=4, src="measured", v=8)]
    day = {"t_out": forecast}
    async with aiosqlite.connect(":memory:") as conn:
        assert await read(conn, day, 0) == []
        await conn.execute("CREATE TABLE cycles (start_ts, end_ts, mode, outdoor_temp, defrost_used, "
                           "defrost_s, is_reconstructed, is_transient, is_run_segment, parent_cycle_id, "
                           "buh_used, boiler_heat_samples)")
        for i in range(80):
            event = i % 2
            await conn.execute("INSERT INTO cycles VALUES (?,?, 'heating', ?, ?, ?, 0,0,0,NULL,0,0)",
                               (i*3600, i*3600+2400, -1 if event else 8, event, 180*event))
        now = 80*3600
        assert await read(conn, dict(day, input_freshness={"weather": {"status": "cached"}}), now) == []
        assert await read(conn, day, now-3600) == []
        result = await read(conn, day, now)
        assert [(r["ts"], r["cycle_fraction"]) for r in result] == [(1, 1), (2, 0)]
        assert result[0]["holdout"] == 10 and result[1]["brier_gain"] == .25
        assert decide(native(SUN), day={"defrost_outlook": result})["defrost_outlook"] == result
        await conn.execute("UPDATE cycles SET defrost_s=NULL WHERE start_ts=0")
        assert await read(conn, day, now) == []
    shifted = [(-1, 0), (8, 1)]*10 + [(-1, 1), (8, 0)]*30
    assert not estimate(shifted, forecast)
