"""Private lab-only regression witness. No hardware; deliberately corrupted legacy rows."""

import json
import time
from types import SimpleNamespace

import pytest

from custom_components.daikin_cycle_ml.diagnostics import _features_db
from custom_components.daikin_cycle_ml.ml.features import FEATURE_NAMES
from custom_components.daikin_cycle_ml.storage.db import CycleDB


@pytest.fixture
async def db(tmp_path):
    d = CycleDB(tmp_path / "lab.db")
    await d.async_open()
    await d.async_initialize()
    yield d
    await d.async_close()


async def new_cycle(db, offset=0):
    t = time.time() - 3600 + offset
    return await db.async_insert_cycle(
        {"start_ts": t, "end_ts": t + 300, "duration_s": 300, "mode": "heating"}
    )


@pytest.mark.parametrize("bad", [float("nan"), float("inf"), -float("inf")])
async def test_feature_write_rejects_nonfinite_preserves_previous(db, bad):
    cid = await new_cycle(db)
    good = [1.0] * 12
    good[9] = 42.5
    await db.async_insert_features(cid, good)
    invalid = good.copy()
    invalid[9] = bad
    with pytest.raises(ValueError):
        await db.async_insert_features(cid, invalid)
    assert (await db.async_get_latest_feature_vector())["vector"] == good


@pytest.mark.parametrize("bad", [float("nan"), float("inf"), -float("inf")])
async def test_corrupt_legacy_feature_hidden_without_rewriting_measurements(db, bad):
    old = await new_cycle(db)
    valid = [0.0] * 12
    valid[9] = 37.5
    await db.async_insert_features(old, valid)
    cid = await new_cycle(db, 600)
    invalid = valid.copy()
    invalid[9] = bad
    raw = json.dumps(invalid)
    await db._require().execute(
        "INSERT INTO features(cycle_id,vector_json) VALUES(?,?)", (cid, raw)
    )
    await db._require().commit()
    assert await db.async_get_latest_feature_vector() is None
    d = await _features_db(SimpleNamespace(db=db))
    assert d == {"missing": True, "reason": "latest_cycle_features_unavailable"}
    assert json.dumps(d, allow_nan=False)
    history = await db.async_fetch_cycles_for_relearn(days=30)
    assert history[-1]["lwt_avg"] is None
    assert history[-2]["lwt_avg"] == 37.5
    async with db._require().execute(
        "SELECT vector_json FROM features WHERE cycle_id=?", (cid,)
    ) as cur:
        assert (await cur.fetchone())[0] == raw


async def test_valid_and_absent_legacy_vectors(db):
    cid = await new_cycle(db)
    valid = [0.0] * 12
    valid[9] = 35.5
    await db.async_insert_features(cid, valid)
    d = await _features_db(SimpleNamespace(db=db))
    assert d["vector"] == valid
    assert d["names"] == list(FEATURE_NAMES)
    # Legacy vector length 8 is not a new-format failure; LWT is absent.
    newer = await new_cycle(db, 600)
    legacy = [1.0] * 8
    await db.async_insert_features(newer, legacy)
    assert (await db.async_get_latest_feature_vector())["vector"] == legacy
    assert (await db.async_fetch_cycles_for_relearn(days=30))[-1]["lwt_avg"] is None
    await new_cycle(db, 1200)
    assert await db.async_get_latest_feature_vector() is None


@pytest.mark.parametrize("bad", [float("nan"), float("inf"), -float("inf"), 10**500])
def test_feature_extractor_nonfinite_is_missing_and_required_record_invalid(bad):
    from custom_components.daikin_cycle_ml.ml.features import (
        extract_feature_vector,
        is_valid_record,
    )

    base = {"duration_s": 100, "dT_max": 5, "rps_max": 35, "cop_avg": 4}
    assert is_valid_record(base)
    assert not is_valid_record({**base, "duration_s": bad})
    result = extract_feature_vector({**base, "duration_s": bad}, lwt_avg=bad)
    assert result[0] == 0 and result[9] == 0 and result[8] == 4 and result[1] == 5


async def test_migration_does_not_rewrite_corrupt_legacy_row(db):
    bad_cycle = await new_cycle(db)
    good_cycle = await new_cycle(db, 600)
    raw = json.dumps([float("inf")] + [1.0] * 7)
    await db._require().execute(
        "INSERT INTO features(cycle_id,vector_json) VALUES(?,?)", (bad_cycle, raw)
    )
    await db._require().commit()
    await db.async_insert_features(good_cycle, [1.0] * 8)
    assert await db.async_migrate_features_to_v11() == 1
    assert (await db.async_get_latest_feature_vector())["vector"] == [1.0] * 8 + [0.0] * 4
    async with db._require().execute(
        "SELECT vector_json FROM features WHERE cycle_id=?", (bad_cycle,)
    ) as cur:
        assert (await cur.fetchone())[0] == raw
