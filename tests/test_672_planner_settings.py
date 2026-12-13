"""#672 Phase 0: the house plan's comfort band is a setting (Planner card v2.0)."""
from __future__ import annotations

from typing import Any

from custom_components.daikin_cycle_ml import card_setup as cs
from custom_components.daikin_cycle_ml import plan_builder as pb
from custom_components.daikin_cycle_ml.engine import day_plan as dp

from tests.test_652_day_plan import COOL, FIT, HOURS, _price


def _base(**over: Any) -> dict[str, Any]:
    now = HOURS[9]
    base: dict[str, Any] = {
        "hours": HOURS, "now": now, "price": dp.price_row(HOURS, [(h, _price(i)) for i, h in enumerate(HOURS)]),
        "t_out": dp.t_out_row(HOURS, now, {}, lambda ts: 4.0), "fit": FIT, "cooldown": COOL,
        "room_c": 20.3, "target_c": 20.5, "supply_c": lambda o: 35.0, "cop_at": None, "hp_max_kw": 3.0,
        "max_heat_kw": None}
    base.update(over)
    return base


def test_default_band_is_unchanged() -> None:
    """No setting: the same plan as before #672 (0.5 K below, 1.0 K above)."""
    old = dp.house_plan(**_base())
    new = dp.house_plan(**_base(band_k=(dp.BAND_LO_K, dp.BAND_HI_K)))
    assert old == new and old is not None
    assert old["band_k"] == [0.5, 1.0] and old["target_c"] == 20.5


def test_band_moves_the_plan() -> None:
    """A wider band never costs more; a zero band is the flat plan (no saving)."""
    base = dp.house_plan(**_base())
    wide = dp.house_plan(**_base(band_k=(1.0, 2.0)))
    flat = dp.house_plan(**_base(band_k=(0.0, 0.0)))
    assert base is not None and wide is not None and flat is not None
    assert wide["plan_cost"] <= base["plan_cost"] <= flat["plan_cost"]
    assert flat["saving_cost"] == 0.0 and flat["actions"] == []
    assert max(r["v"] for r in wide["room_plan"]) <= 20.5 + 2.0 + 1e-6
    assert min(r["v"] for r in wide["room_plan"]) >= 20.5 - 1.0 - 1e-6


def test_build_passes_the_band() -> None:
    from tests.test_652_day_plan import DAY, TZ, _inp
    inp = _inp()
    r = dp.build(day=DAY, tz=TZ, now=HOURS[9], inp={**inp, "house": {**inp["house"], "band_k": (0.0, 2.0)}})
    assert r["house"]["band_k"] == [0.0, 2.0] and r["house"]["target_c"] == 20.5 and r["house"]["room_c"] == 20.3


def test_band_from_options() -> None:
    assert pb.band_k({}) == (dp.BAND_LO_K, dp.BAND_HI_K)
    assert pb.band_k({"plan_coast_k": 1.0, "plan_preheat_k": "2"}) == (1.0, 2.0)
    assert pb.band_k({"plan_coast_k": -1, "plan_preheat_k": 9}) == (0.0, 3.0)        # clamped to Configure's range
    assert pb.band_k({"plan_coast_k": "x", "plan_preheat_k": None}) == (dp.BAND_LO_K, dp.BAND_HI_K)


def test_planner_card_can_edit_the_band() -> None:
    """The Settings tab gets both fields from get_card_setup, with Configure's
    range and the engine's default (so 'reset' restores today's plan)."""
    fields = cs.CARDS["planner"]["fields"]
    assert "plan_preheat_k" in fields and "plan_coast_k" in fields
    assert cs.FIELDS["plan_preheat_k"]["default"] == dp.BAND_HI_K
    assert cs.FIELDS["plan_coast_k"]["default"] == dp.BAND_LO_K
    assert cs.FIELDS["plan_preheat_k"]["num"] == (0, 3, 0.5) and cs.FIELDS["plan_coast_k"]["num"] == (0, 2, 0.5)
