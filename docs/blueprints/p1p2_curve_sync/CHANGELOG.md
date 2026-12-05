# Changelog · P1/P2 heating curve sync (blueprint)

Re-import the blueprint to update (Settings → Automations & scenes →
Blueprints → ⋮ → Re-import blueprint); your automations keep their settings.

## [1.1.0] - 2026-12-05

### Added

- Reports every sync to Daikin Cycle ML, which keeps the date of the last
  sync (7-day rule) across a restart. The *last sync helper* is no longer
  needed (still honoured).

## [1.0.0] - 2026-12-05

### Added

- First version (#574): field settings 1-00..1-03, changed points only,
  at most every 7 days, write budget above 50, optional offset reset.
