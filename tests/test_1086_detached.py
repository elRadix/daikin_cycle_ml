"""Run the same behavioral assertions after removing the installed blueprint dependency."""
from __future__ import annotations

import inspect
from uuid import uuid4
import sqlite3
from contextlib import closing

import pytest

from custom_components.daikin_cycle_ml.native_archive import preserve, recover, offline_config, PREFIX
from tests import (test_574_blueprints as bp, test_641_solar_boost_bp as solar,
                   test_642_smart_hot_water_bp as water, test_643_preheat_bp as price,
                   test_beta2_dhw_move as move)


from tests import (
    test_1004_room_blueprint_parity,
    test_596_forecast_turnover,
    test_596_trim_follow,
    test_603_p1p2_writes,
    test_625_blueprint_settings,
    test_629_unit_control,
    test_634_trim_room_setpoint,
    test_645_ask,
    test_653_act_gate,
    test_659_trim_response,
    test_662_room_start_stop,
    test_702_blueprint_guard_safety,
    test_818_blueprint_trace,
    test_894_dhw_one_off,
    test_970_971_curve_sync,
    test_972_blueprint_restoration,
    test_975_room_temperature_units,
    test_978_solar_boost_guards,
)

manual_blueprint_time = move.manual_blueprint_time

def migrate(tmp_path, domain, name, inputs):
    original = {"use_blueprint": {"path": "daikin_cycle_ml/" + name, "input": inputs}}
    if domain == "automation":
        original.update(id="bp", alias="bp")
    path = tmp_path / ("policy.db" if not (tmp_path / "policy.db").exists() else f"{uuid4()}.db")
    with closing(sqlite3.connect(path)) as db, db:
        db.execute("CREATE TABLE model_state(key TEXT PRIMARY KEY,value_json TEXT,updated_ts REAL)")
        preserve(db, "E1", "scope", domain + ".bp", original,
                 (bp.BP_ROOT / domain / "daikin_cycle_ml" / name).read_bytes(), True)
    with closing(sqlite3.connect(path)) as db:
        return offline_config(db, "E1", "scope")


@pytest.fixture(autouse=True)
def detached(monkeypatch, request):
    from custom_components.daikin_cycle_ml import blueprint_support
    blueprint_support._cache.clear()
    # On the real clock a scheduled trigger can fire during setup; its cooldown delay then blocks the test.
    if (request.function.__module__ in (solar.__name__, water.__name__, price.__name__)
            or "freezer" in request.fixturenames):
        request.getfixturevalue("freezer").move_to("2026-01-15T12:01:15+00:00")
    monkeypatch.setattr(bp, "_offline_config", migrate)


# Reuse the complete service, trigger, guard and return assertions. Keep the
# original collected tests intact so both modes must pass independently.
for suite in (bp, solar, water, price, move,
              test_1004_room_blueprint_parity,
              test_596_forecast_turnover,
              test_596_trim_follow,
              test_603_p1p2_writes,
              test_625_blueprint_settings,
              test_629_unit_control,
              test_634_trim_room_setpoint,
              test_645_ask,
              test_653_act_gate,
              test_659_trim_response,
              test_662_room_start_stop,
              test_702_blueprint_guard_safety,
              test_818_blueprint_trace,
              test_894_dhw_one_off,
              test_970_971_curve_sync,
              test_972_blueprint_restoration,
              test_975_room_temperature_units,
              test_978_solar_boost_guards):
    for name, case in inspect.getmembers(suite, inspect.iscoroutinefunction):
        if (name.startswith("test_") and "tmp_path" in inspect.signature(case).parameters
                and case.__module__ == suite.__name__ and "_setup(" in inspect.getsource(case)):
            globals()[suite.__name__.split(".")[-1] + "_" + name] = case


def test_recover_exact_or_refuse(tmp_path):
    original = {"id": "bp", "alias": "bp", "use_blueprint": {"path": "daikin_cycle_ml/" + bp.TRIM, "input": {}}}
    artifact = (bp.BP_DIR / bp.TRIM).read_bytes()
    migrate(tmp_path, "automation", bp.TRIM, {})
    with closing(sqlite3.connect(tmp_path / "policy.db")) as db:
        def save(data, raw=artifact):
            preserve(db, "E1", "scope", "automation.bp", data, raw, False)
        save(original)
        assert recover(db, "E1", "scope")["enabled"] is True
        with pytest.raises(ValueError, match="Conflicting"):
            save(dict(original, alias="edited"))
        with pytest.raises(ValueError, match="Unverified"):
            save(original, artifact + b"\n")
        with pytest.raises(ValueError, match="Missing"):
            recover(db, "E1", "missing")
        with pytest.raises(ValueError, match="Invalid"):
            recover(db, "other", "scope")
        db.execute("UPDATE model_state SET value_json=replace(value_json,'alias','wrong') WHERE key=?", (PREFIX+"scope",))
        with pytest.raises(ValueError, match="Invalid"):
            recover(db, "E1", "scope")


def test_zero_dwell_is_not_imported(tmp_path):
    with pytest.raises(ValueError, match="Unverified"):
        migrate(tmp_path, "automation", bp.ROOM, {"min_on_minutes": 0})
