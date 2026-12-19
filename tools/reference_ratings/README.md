# Manufacturer reference records

Imported Daikin ratings for #1047. The bundled file
`custom_components/daikin_cycle_ml/data/reference_ratings.json` is built
from the files in this folder and is never edited by hand.

| File | Content |
|---|---|
| `sources.json` | Every document: title, number, URL, PDF date, sha256, retrieval date, extraction method |
| `transcriptions/<source>.csv` | One row per published cell, as printed (page, table, condition, values) |
| `catalogue_map.py` | Column map of the catalogue's "Max." tables |
| `transcribe_eeden17.py` | Visual transcription of EEDEN17 (no readable text layer) |
| `quarantine.json` | Cells kept but never used, with the reason |
| `model_map.json` | Profile key to rating models, with the evidence level; profiles deliberately not mapped |
| `extract.py` | PDFs to CSV (text layer; refuses rows whose cell count does not match) |
| `build.py` | CSV to the bundled file; `--check` for drift |
| `coverage.py` | `docs/REFERENCE_COVERAGE.md` and `docs/reference_coverage.json`; `--check` for drift |

## Rules

- Values are kept as published. COP is derived only from a positive
  input, input only from a published COP; both are marked `derived`.
- Regimes stay apart: EN 14511 certification points, UNI/TS 11300,
  EN 14825 seasonal (LWT only where printed), maximum and minimum output.
- A row printed with one value for every model is a shared row and is not
  used as a model rating.
- A model is linked to a profile only on evidence: `exact` (the label is
  the nameplate), `family_code` (catalogue code without the revision
  letter) or `row_label` (a row covering the family). DAW1 is not DAW17,
  ARW1 is not AW1, DV38 is not DAV3.
- A suspect cell goes to `quarantine.json` with its reason; it stays in the
  file and is never used until another source corroborates it.

## Updating

1. Put the PDFs in one folder, named `<source key>.pdf`.
2. `python3 tools/reference_ratings/extract.py --pdf-dir <folder>`
3. `python3 tools/reference_ratings/build.py`
4. `python3 tools/reference_ratings/coverage.py`
5. `pytest tests/test_1047_reference_ratings.py`

A new source gets an entry in `sources.json`, an extractor (or a visual
transcription script) and, where it rates an app profile, a line in
`model_map.json`.
