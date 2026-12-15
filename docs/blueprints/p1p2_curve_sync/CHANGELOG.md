# Changelog · P1/P2 heating curve sync (blueprint)

Re-import the blueprint to update (Settings → Automations & scenes →
Blueprints → ⋮ → Re-import blueprint); your automations keep their settings.

## [1.3.2] - 2026-12-15

### Changed

- Identify the automation and keep its blueprint notifications separate (#968, #969).

## [1.3.1] - 2026-12-15

### Fixed

- Refuse a curve when two points use the same bridge number, before
  proposing or writing any settings (#970).
- Report an already-matching curve without updating the sync history or
  seven-day cooldown, including when only the optional offset is reset (#971).

## [1.3.0] - 2026-12-12

### Added

- **Propose first** (#645): set *Mode* to *Propose only* and the script
  writes nothing. It lists the points it would change, old → new (for
  example `1-02 35 → 33`), in a message and in the Efficiency card
  (Control → Advice), and says when it cannot write them now (write
  budget, 7 days since the last sync). Run it again in *Act* mode to
  write them.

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
