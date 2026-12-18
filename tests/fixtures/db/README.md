# Database fixtures

Anonymised copies of real Daikin Cycle ML databases
(`/config/.storage/daikin_cycle_ml_*.db`). They are the test base for the
storage, roll-up, report and building code: real cycles, COP samples,
hourly roll-ups, day rows, period reports, alerts and model state.

## Adding a database

1. Copy the database off the HA host (never open the live file):

        sqlite3 /config/.storage/daikin_cycle_ml_<entry>.db ".backup /config/dcml_copy.db"

2. Run the tool in the local time zone of the install:

        TZ=<zone> python tools/ingest_db.py dcml_copy.db --name <model>_<yyyymmdd> --model <MODEL>

   `--days N` keeps the last N local days only; the default keeps all.

3. Review the numeric measurements and timestamps for privacy and confirm
   permission before sharing. Run the fixture tests before committing.

## What the tool does

New exports project approved columns from cycles, COP samples and hourly
summaries. Only the literal public numeric marker is allowed from model state.
Alerts, free text, unknown tables, source SQL and private model data are
excluded. A second schema and value check runs before writing. Model codes
and filenames must be public. The older checked-in fixtures remain unchanged.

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
