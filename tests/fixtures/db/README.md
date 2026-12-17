# Database fixtures

Anonymised copies of real Daikin Cycle ML databases
(`/config/.storage/daikin_cycle_ml_*.db`). They are the test base for the
storage, roll-up, report and building code: real cycles, COP samples,
hourly roll-ups, day rows, period reports, alerts and model state.

## Adding a database

1. Copy the database off the HA host (never open the live file):

        sqlite3 /config/.storage/daikin_cycle_ml_<entry>.db ".backup /config/dcml_copy.db"

2. Run the tool in the local time zone of the install:

        TZ=<zone> python tools/ingest_db.py dcml_copy.db --name <model>_<yyyymmdd> --model <MODEL> --note "short technical note"

   `--days N` keeps the last N local days only; the default keeps all.

3. Run the tests and commit the `.sql.gz` file and `INDEX.json`:

        pytest --no-cov tests/test_605_prod1_db.py

## What the tool does

- Entity ids in alert texts and model state become placeholders
  (`sensor.user_1`), the same id the same placeholder.
- No time-zone name is stored, only the UTC offset of the newest row.
- The file is a gzipped SQL dump with stable bytes; load it with
  `tools.ingest_db.load(path)` into memory or a file.

Never store a reporter's name; `--note` describes the install or the
problem only.

## Files

- `epra12eav3_20261206.sql.gz`: maintainer install, 2026-09-26 to
  2026-12-06 (72 days, 350 cycles, 13 237 COP samples). Used by
  `tests/test_605_prod1_db.py`.
- `prod1_beta_measurement_replay.sql.gz`: synthetic database derived from
  patterns seen in a private Prod 1 beta audit. It covers an older partial
  COP hour, a flagged sample, mixed measurement bases and a recent unrolled
  DHW bucket. It retains four original UTC sample timestamps and their
  heating/DHW and transition categories. Measurements and the partial roll-up
  are invented. The raw export, identifiers,
  free-form text, settings and alert history are excluded. The legacy
  ingestion tool is not a privacy check for arbitrary beta exports.
