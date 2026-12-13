# Changelog · Learning phase guard (blueprint)

Re-import the blueprint to update (Settings → Automations & scenes →
Blueprints → ⋮ → Re-import blueprint); your automations keep their settings.

## [1.1.1] - 2026-12-13

### Fixed

- Only turns on automations recorded as paused by this guard. If the
  optional pause helper is on but the individual pause record is missing,
  it leaves all automations off and posts a Home Assistant notification
  asking you to review them (#702).

## [1.1.0] - 2026-12-05

### Added

- Reports every pause and resume to Daikin Cycle ML, which remembers what
  it paused, also across a restart. The *paused helper* is no longer
  needed (still honoured).

## [1.0.0] - 2026-12-05

### Added

- First version (#574): pauses the picked automations while the
  heating-curve advice is learning and turns back on only what it turned
  off itself.
