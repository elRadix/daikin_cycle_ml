"""P0 clustering correctness without changing the v2 k=3 solver policy."""
from __future__ import annotations

import time

import pytest

from custom_components.daikin_cycle_ml.ml import kmeans_v2 as km
from custom_components.daikin_cycle_ml.ml.behaviour_baseline import behaviour_values
from tests.test_443_ml_v2_wiring import _coord, _rec, db  # noqa: F401 - pytest fixture


def _rows(mode, n=12, *, constant=False):
    return [{"mode": mode, "duration_s": 1800 if constant else (600, 2400, 9600)[i % 3],
             "dT_avg": 5.0, "rps_avg": 40, "cop_avg": 4.0, "thermal_kw_avg": 6.0}
            for i in range(n)]


def test_sparse_mode_does_not_shift_heating_ids():
    heating = _rows("heating")
    first = km.train(heating)
    second = km.train(heating + _rows("cooling", 3))
    assert set(first["modes"]) == set(second["modes"]) == {"heating"}
    assert km.assign(first, "heating", behaviour_values(heating[0])) == km.assign(
        second, "heating", behaviour_values(heating[0]))
    assert first["modes"]["heating"] == second["modes"]["heating"]


def test_legacy_mode_reservation_survives_a_window_without_that_mode():
    legacy = {"version": 2, "modes": {"heating": {"id_base": 0}}}
    dhw = _rows("dhw")
    first = km.train(dhw, previous=legacy)
    assert set(first["modes"]) == {"dhw"}
    assert first["mode_id_bases"]["heating"] == 0
    second = km.train(_rows("heating") + dhw + _rows("cooling"), previous=first)
    assert second["modes"]["heating"]["id_base"] == 0
    assert second["modes"]["dhw"]["id_base"] == first["modes"]["dhw"]["id_base"]
    assert second["modes"]["cooling"]["id_base"] not in (0, second["modes"]["dhw"]["id_base"])
    assert km.train(_rows("custom"))["modes"]["custom"]["id_base"] >= 50


def test_identical_data_does_not_publish_or_label_empty_centers():
    rows = _rows("heating", constant=True)
    state = km.train(rows)
    result = state["modes"]["heating"]
    assert result["sizes"] == [len(rows)]
    assert len(result["centroids"]) == len(result["labels"]) == state["k"] == 1
    assert set(km.labels(state)) == {km.assign(state, "heating", behaviour_values(rows[0]))}
    full = km.train(_rows("heating"))
    assert full["k"] == 3 and sorted(full["modes"]["heating"]["sizes"]) == [4, 4, 4]


def test_unassignable_serialized_geometry_is_not_published(monkeypatch):
    monkeypatch.setattr(km, "nearest_centroid", lambda *_: None)
    assert km.train(_rows("heating"))["modes"] == {}


@pytest.mark.parametrize("old", [
    {"modes": {"heating": {"id_base": 0}, "dhw": {"id_base": 0}}},
    {"modes": {"heating": {"id_base": 0}}, "mode_id_bases": {"heating": 10}},
    {"modes": {"heating": {"id_base": 7}}},
    {"modes": {"heating": {"id_base": False}}},
    {"modes": {"heating": 0}},
    {"modes": {"heating": {"id_base": 0, "centroids": [[0.0]] * 11}}},
    {"modes": []},
    {"mode_id_bases": 1},
    {"mode_id_bases": {"": 0}},
    {"mode_id_bases": {"heating": -10}},
])
def test_invalid_mode_identity_fails_closed(old):
    with pytest.raises(km.AmbiguousClusterIdentity):
        km.train(_rows("heating"), previous={"version": 2, **old})


async def test_production_restart_and_recompute_preserve_legacy_mode_identity(db):  # noqa: F811 — imported pytest fixture
    now = time.time()
    for i in range(12):
        await db.async_insert_cycle(_rec(now - 3600 * (i + 1), dur_min=(10, 40, 160)[i % 3]))
    legacy = km.train(_rows("heating"))
    legacy.pop("mode_id_bases")
    # Earlier releases assigned heating to base 0 when it was the only mode.
    legacy["modes"]["heating"]["id_base"] = 0
    await db.async_set_model_state("kmeans_state", legacy)
    c = _coord(db)
    assert await c._load_kmeans_state()
    assert c._kmeans_v2 == legacy
    for i in range(3):
        await db.async_insert_cycle(_rec(now - 86400 * (i + 1), mode="cooling"))
    result = await c.async_run_kmeans(days=28)
    assert result["ok"] and result["k"] == 3
    saved = await db.async_get_model_state("kmeans_state")
    assert saved["mode_id_bases"] == {"heating": 0}
    assert set(saved["modes"]) == {"heating"}
    restarted = _coord(db)
    assert await restarted._load_kmeans_state()
    assert await restarted._heal_ml_state() == {"action": "ok", "fixed": 0}
    rows = await db.async_fetch_cycles_for_relearn()
    assert all(r["cluster_id"] in (0, 1, 2) for r in rows if r["mode"] == "heating")
    assert all(r["cluster_id"] is None for r in rows if r["mode"] == "cooling")


async def test_production_ambiguous_generation_never_rewrites_existing_ids(db):  # noqa: F811 — imported pytest fixture
    now = time.time()
    for i in range(12):
        await db.async_insert_cycle(_rec(now - 3600 * (i + 1), dur_min=40))
    legacy = km.train(_rows("heating") + _rows("dhw"))
    legacy.pop("mode_id_bases")
    legacy["modes"]["heating"]["id_base"] = legacy["modes"]["dhw"]["id_base"]
    await db.async_set_model_state("kmeans_state", legacy)
    conn = db._require()
    await conn.execute("UPDATE cycles SET cluster_id = 1")
    await conn.commit()

    restarted = _coord(db)
    assert not await restarted._load_kmeans_state()
    healing = await restarted._heal_ml_state()
    assert healing["ok"] is False and healing["reason"] == "ambiguous_identity"
    assert (await db.async_get_model_state("kmeans_state"))["modes"] == legacy["modes"]
    assert all(r["cluster_id"] == 1 for r in await db.async_fetch_cycles_for_relearn())
