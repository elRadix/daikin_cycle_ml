"""Actual learned capacity refresh uses the exact inclusive 90% gate."""
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest

from tests.test_473_hmax_learning import _coord, _rows, mp


@pytest.mark.parametrize(("top", "sample", "display", "accepted"), [
    (66.04, 59.4, 59.4, False),
    (66.06, 59.47, 59.5, True),
    (66.04, 59.436, 59.4, True),
    (66.06, 59.454, 59.5, True),
    (66.06, 59.45399999999999, 59.5, False),
    (66.04, 60.0, 59.4, True),
    (66.06, 58.0, 59.5, False),
])
async def test_hmax_refresh_applies_exact_speed_gate(top, sample, display, accepted):
    profile = mp.edit({}, "epra12eav3", fields={"rps_max": top})
    c = _coord(profile=profile, learned={"rps_max": 90.0})
    c._datasheet_merged = {"epra12eav3": {"nom_cop": 4.0, "rps_max": 95.0}}
    db = SimpleNamespace(async_hmax_samples=AsyncMock(return_value=_rows(30, -7, 35, 9.4, sample)),
                         async_set_model_state=AsyncMock())
    await c._refresh_hmax_learned(db)
    res = c.hmax_learned
    assert res["rps_max_source"] == "manual"
    assert res["rps_threshold"] == display
    assert res["full_speed_samples"] == (30 if accepted else 0)
    assert bool(res["bands"]) is accepted
    assert db.async_set_model_state.await_args.args[1]["bands"] == res["bands"]
