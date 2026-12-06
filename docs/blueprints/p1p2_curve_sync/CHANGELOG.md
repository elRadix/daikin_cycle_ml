# Changelog · P1/P2 heating curve sync (blueprint)

Re-import the blueprint to update (Settings → Automations & scenes →
Blueprints → ⋮ → Re-import blueprint); your automations keep their settings.

## [1.2.0] - 2026-12-06

### Changed

- Refuses on unit types that ignore field-setting changes ([#603](https://github.com/elRadix/daikin_cycle_ml/issues/603)): only
  split hybrids accept them (possibly the EJHA monobloc hybrids). New
  setting *My unit accepts field-setting changes (override)*, off by
  default.
- The message after a sync says the change was sent but not confirmed by
  the unit (the P1/P2 bridge does not report it back) and that it may only
  take effect after the unit restarts.

## [1.1.0] - 2026-12-05

### Added

- Reports every sync to Daikin Cycle ML, which keeps the date of the last
  sync (7-day rule) across a restart. The *last sync helper* is no longer
  needed (still honoured).

## [1.0.0] - 2026-12-05

### Added

- First version (#574): field settings 1-00..1-03, changed points only,
  at most every 7 days, write budget above 50, optional offset reset.
