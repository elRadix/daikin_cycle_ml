"""Night cooling requires independent nights and fully off hourly buckets."""
import datetime as dt
from zoneinfo import ZoneInfo
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest

from custom_components.daikin_cycle_ml import cooldown_learner as cl
from custom_components.daikin_cycle_ml.engine import cooldown as cd
from tests.test_655_cooldown import H, _cool

ZONE = ZoneInfo("Europe/Brussels")
EVENING = dt.datetime(2026, 12, 4, 21, tzinfo=ZONE).timestamp()


def test_nested_unsorted_runs_do_not_create_off_time():
    runs = [(EVENING, EVENING + H), (EVENING - H, EVENING + 9 * H),
            (EVENING + 7 * H, EVENING + 8 * H), (EVENING + 12 * H, EVENING + 13 * H)]
    assert cd.off_spans(runs) == [(EVENING + 9 * H, EVENING + 12 * H)]


def test_last_partial_hour_does_not_contribute_or_disqualify_good_window():
    room = _cool(EVENING, 6, 45, t_out=5)
    room[EVENING + 4 * H] = 28
    span = (EVENING - H, EVENING + 4.5 * H)
    result = cd.window(span, room, lambda _: 5, ZONE)
    assert result is not None
    assert [t for t, _ in result["points"]] == [EVENING + i * H for i in range(4)]
    assert cd.fit_tau(result["points"], 5) == pytest.approx(45)


@pytest.mark.parametrize(("night_offsets", "published", "nights"), [
    ((0, 0, 0), False, 1),
    ((0, 1, 2), True, 3),
])
async def test_production_learner_counts_whole_local_nights(monkeypatch, night_offsets, published, nights):
    room, runs = {}, []
    if len(set(night_offsets)) == 1:
        room = _cool(EVENING, 10, 45, t_out=5)
        runs = [(EVENING - 2*H, EVENING - H), (EVENING + 3*H + 300, EVENING + 3*H + 720),
                (EVENING + 6*H + 1020, EVENING + 6*H + 1500),
                (EVENING + 9*H + 3300, EVENING + 10*H)]
    else:
        for d in night_offsets:
            start = EVENING + d * 86400
            room.update(_cool(start, 3, 45, t_out=5))
            runs += [(start - 0.75 * H, start - 0.5 * H), (start + 3 * H, start + 3.25 * H)]

    async def hourly(_, ent):
        return room if ent == "room" else {t: 5 for t in room}

    monkeypatch.setattr(cl, "_hourly", hourly)
    monkeypatch.setattr(cl, "_runs", AsyncMock(return_value=sorted(runs)))
    c = SimpleNamespace(indoor_temp_entity="room", options={"outdoor_sensor_entity": "outside"},
                        _heat_loss={"published": True, "ua_w_k": 200},
                        db=SimpleNamespace(async_get_model_state=AsyncMock(return_value=None),
                                           async_set_model_state=AsyncMock()))
    result = await cl.async_update(None, c, None, by_day={}, tz=ZONE, now=EVENING+10*86400)
    assert result["nights"] == nights and result["published"] is published
    assert result["capacity_kwh_k"] == (9 if published else None)
    assert c.db.async_set_model_state.await_args.args[1] == result


def test_across_midnight_uses_evening_date_and_balances_nights():
    starts = [EVENING, EVENING + 4 * H, EVENING + 24 * H, EVENING + 48 * H]
    rows = [{"points": list(_cool(t, 3, tau).items()), "t_out": 4}
            for t, tau in zip(starts, (20, 40, 45, 50), strict=True)]
    assert cd.learn(rows[:2], 200, ZONE)["nights"] == 1
    model = cd.learn(rows, 200, ZONE)
    assert model["nights"] == 3 and model["tau_h"] == 45


def test_one_long_compressor_off_span_is_split_at_local_night_boundaries():
    room = {t: v for d in range(3) for t, v in _cool(EVENING + d * 86400, 4, 45).items()}
    assert len(cd.night_windows((EVENING - H, EVENING + 3 * 86400), room, lambda _: 4, ZONE)) == 3


def test_unphysical_cooldown_is_not_an_independent_night():
    room = {t: v for day, tau in enumerate((40, 45, 3))
            for t, v in _cool(EVENING + day * 86400, 4, tau).items()}
    windows = cd.night_windows((EVENING - H, EVENING + 3 * 86400), room, lambda _: 4, ZONE)
    assert len(windows) == 3  # all pass the room/coverage gate
    model = cd.learn(windows, 200, ZONE)
    assert model["nights"] == 2  # the 3 h fit is outside the physical range
    assert not model["published"] and model["capacity_kwh_k"] is None
