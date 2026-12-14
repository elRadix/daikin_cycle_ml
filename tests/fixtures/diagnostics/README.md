# Diagnostics corpus

Anonymised diagnostics of real installations. They are used for:
- analysis;
- simulations;
- tests (`tests/test_diagnostics_corpus.py`);
- coverage of real-world data (models, ESPAltherma versions, hybrid,
  installs without a DHW tank, basic profile).

## Adding a file (always the same way)

Every diagnostics file that is sent goes through the tool. That covers:
- the "Download diagnostics" file attached to an issue;
- a file pasted in chat;
- prod installs.

Steps:

1. Save the file outside the repository, e.g. `/tmp/diag.json`. A paste
   is fine: the tool repairs stray bracket lines and control characters.
2. Run the tool:

        python tools/ingest_diagnostics.py /tmp/diag.json --origin user --note "short technical note"

3. Check the result:

        pytest --no-cov tests/test_diagnostics_corpus.py

4. Commit the new file and `INDEX.json`.

Use `--origin maintainer` for the maintainer's own installs. The note
describes the installation or the problem, never the person.

## Minimal diagnostic replays

When a regression only needs a discrete control trace, keep a separate
minimal fixture in `replays/` rather than committing a full export. These
fixtures are consumed by the focused replay tests, not the general
full-export corpus index. `room_start_stop_shutdown_beta2.json` (#802) retains
only the stop/start/release sequence and its mode values, with synthetic
entity names and relative times. It excludes the original diagnostic,
location, equipment data, and household telemetry.

## What is kept

- **Installation:**
  - source attributes;
  - options and source resolution;
  - coordinator, detector and store state, including the last cycle;
  - daily summaries;
  - baseline, adaptive, k-means and the stored model states;
  - COP analysis and alert history;
  - period reports: last month, expectations of the last 14 days,
    building days and forecast models (files from #570 on);
  - entity states with their attributes.
- **Versions:** Home Assistant and integration versions.

## What is removed or replaced

- **Ids:**
  - entry and device ids become a stable 10-character `anon_id` (the
    same installation keeps the same id over time);
  - entity ids that are not the integration's own become
    `sensor.user_N`, consistently within a file.
- **Network and board:** IP, MAC and e-mail addresses; Wi-Fi and board
  data (IP, WifiRSSI, FreeMem, Uptime, M5*); friendly names.
- **Other:** paths, time-zone names, notify targets and setup times.
- **Private values:** floor area, calculated heat loss, the installer's
  value and its difference, location (`**REDACTED**` wherever they appear).

Reporter names or handles are never stored: not in a file, not in the
index, not in a commit message.

## Index

`INDEX.json` has one row per file. Each row holds:
- file, anon_id, origin, note;
- model, unit model, integration and HA version;
- source type and chosen source;
- hybrid / bivalent, DHW present, power meter;
- cycle and COP sample counts;
- generated_at.
