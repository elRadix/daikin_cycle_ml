"""An inert Comfort Trim backup cannot rely on a corrupted handoff record."""
import sqlite3
from contextlib import closing

from custom_components.daikin_cycle_ml import native_trim_shadow as shadow
from custom_components.daikin_cycle_ml.native_journal import KEY, digest, encode


def test_backup_toggle_needs_an_intact_handoff_record(tmp_path):
    path = tmp_path / "snapshot.db"
    automation = "automation.trim"
    body = {"automation": automation, "enabled": True, "schema": 1}

    def snapshot(row):
        return shadow._encode({"sha256": digest(shadow._encode(row)), "record": row})

    stored, current = snapshot(body), snapshot({**body, "enabled": False})
    raw = encode({"phase": "disabled", "original": encode({"entity": automation})})
    with closing(sqlite3.connect(path)) as db, db:
        db.execute("CREATE TABLE model_state(key TEXT PRIMARY KEY, value_json TEXT, updated_ts REAL)")
        db.execute("INSERT INTO model_state VALUES(?,?,?)", (shadow.SHADOW_KEY, stored, 1))
        db.execute("INSERT INTO model_state VALUES(?,?,?)", (KEY, encode([digest(raw), raw]), 1))
    assert shadow._compare(path, current, False, automation) == "saved"
    with closing(sqlite3.connect(path)) as db, db:
        db.execute("UPDATE model_state SET value_json=? WHERE key=?", (encode(["damaged-checksum", raw]), KEY))
    assert shadow._compare(path, current, False, automation) == "changed"
    with closing(sqlite3.connect(path)) as db, db:
        db.execute("UPDATE model_state SET value_json=? WHERE key=?", (encode(["invalid", 7]), KEY))
    assert shadow._compare(path, current, False, automation) == "changed"
