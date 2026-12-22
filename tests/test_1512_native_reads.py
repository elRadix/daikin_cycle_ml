"""Passive reviews of committed evidence must not contend with an unrelated writer."""
from contextlib import closing
import sqlite3

import pytest

from custom_components.daikin_cycle_ml import native_profiles as profiles, native_standalone as trim
from custom_components.daikin_cycle_ml.native_journal import Journal, digest, encode


@pytest.fixture
def journal(tmp_path):
    j = Journal(None, tmp_path / "wal.db", "entry")
    with closing(sqlite3.connect(j.path)) as db, db:
        db.execute("PRAGMA journal_mode=WAL")
        db.execute("CREATE TABLE model_state (key TEXT PRIMARY KEY, value_json TEXT, updated_ts REAL)")
        profile = {"scope": "identity", "binding": "bound", "current": {"mode": "ask"}}
        payload = encode({"entry": j.entry, "profiles": {profiles.TRIM: profile}, "revision": 4})
        db.execute("INSERT INTO model_state VALUES (?,?,?)", (profiles.KEY, encode([digest(payload), payload]), 90))
    return j


def settings(j):
    source = profiles.Source(j.entry, "sensor.cycle", "identity", None, binding="bound")
    return profiles.transact(j, {profiles.TRIM: source}, {})


def observation(j):
    return trim.observe(j, "identity", 100, 100, 1, .2, True)


def forecast(j):
    return profiles.score(j, "scope", 100, 100, 21, None, False)


@pytest.mark.parametrize("scan", [settings, observation, forecast])
def test_review_during_unrelated_writer(journal, scan):
    original = scan(journal)
    with closing(sqlite3.connect(journal.path)) as writer:
        before = writer.execute("SELECT * FROM model_state ORDER BY key").fetchall()
        writer.execute("BEGIN IMMEDIATE")
        writer.execute("INSERT INTO model_state VALUES ('other', 'pending', 101)")
        assert scan(journal) == original
        writer.rollback()
        assert writer.execute("SELECT * FROM model_state ORDER BY key").fetchall() == before


def test_mutations_and_enrolled_profiles_still_require_the_writer(journal):
    with closing(sqlite3.connect(journal.path)) as writer:
        profile = settings(journal)
        profile["profiles"][profiles.TRIM]["permit"] = {"mode": "ask"}
        payload = encode(profile)
        writer.execute("UPDATE model_state SET value_json=? WHERE key=?",
                       (encode([digest(payload), payload]), profiles.KEY))
        writer.commit()
        writer.execute("BEGIN IMMEDIATE")
        for scan in (settings, forecast, observation):
            with pytest.raises(sqlite3.OperationalError, match="locked"):
                scan(journal)
        writer.rollback()
    assert settings(journal) == profile


@pytest.mark.parametrize("scan", [observation, forecast])
def test_concurrent_commit_before_reserving_writer(journal, scan, monkeypatch):
    connect = sqlite3.connect
    writes = []

    class RacingConnection(sqlite3.Connection):
        def execute(self, sql, *args):
            if sql == "BEGIN IMMEDIATE":
                with monkeypatch.context() as patch:
                    patch.setattr(sqlite3, "connect", connect)
                    scan(journal)
            if sql.startswith("INSERT"):
                writes.append(sql)
            return super().execute(sql, *args)

    monkeypatch.setattr(sqlite3, "connect", lambda *a, **k: connect(*a, factory=RacingConnection, **k))
    scan(journal)
    assert not writes
