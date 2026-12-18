"""Public exports are positive projections, even for an unexpected schema."""
import gzip
import sqlite3

import pytest

from tools import ingest_db as ingest


def test_private_payloads_never_reach_dump(tmp_path):
    path = tmp_path / "input.db"
    with sqlite3.connect(path) as db:
        db.executescript("""
        CREATE TABLE cop_samples(ts REAL, cop REAL, mode TEXT, private TEXT DEFAULT 'SECRET');
        INSERT INTO cop_samples VALUES (1, 3, 'heating', 'SECRET'), (200000, 'SECRET', 'SECRET', 'SECRET');
        CREATE TABLE model_state(key TEXT, value_json TEXT);
        INSERT INTO model_state VALUES ('public','SECRET'), ('private','SECRET');
        CREATE TABLE unrecognized(payload TEXT);
        INSERT INTO unrecognized VALUES ('SECRET');
        CREATE VIEW leaks AS SELECT 'SECRET';
        CREATE INDEX secret_index ON cop_samples(private);
        """)
    public, summary = ingest.build(path, 1)
    assert summary["rows"] == {"cop_samples": 1, "model_state": 0}
    out = tmp_path / "out.gz"
    ingest.dump_gz(public, out)
    assert b"secret" not in gzip.decompress(out.read_bytes()).lower()
    public.execute("UPDATE cop_samples SET cop='SECRET'")
    with pytest.raises(ValueError, match="value"):
        ingest.dump_gz(public, out)
    public.execute("ALTER TABLE cop_samples ADD COLUMN extra")
    with pytest.raises(ValueError, match="schema"):
        ingest.privacy_check(public)
    public.execute("DROP TABLE cop_samples")
    public.execute("CREATE TABLE secrets(data)")
    with pytest.raises(ValueError, match="object"):
        ingest.privacy_check(public)
    with pytest.raises(SystemExit):
        ingest.main([str(path), "--name", "sample", "--model", "model", "--note", "secret"])
