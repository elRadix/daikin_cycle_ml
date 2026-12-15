# Changelog · Learning phase guard (blueprint)

Re-import the blueprint to update (Settings → Automations & scenes →
Blueprints → ⋮ → Re-import blueprint); your automations keep their settings.

## [1.3.3] - 2026-12-15

### Changed

- Identify the automation and keep its blueprint notifications separate (#968, #969).

## [1.3.2] - 2026-12-15

### Fixed

- Resume automations paused by the guard when learning ends, including in Ask mode (#973).

## [1.3.1] - 2026-12-14

### Fixed

- Only turns on automations recorded as paused by this guard. If the
  optional pause helper is on but the individual pause record is missing,
  it leaves all automations off and posts a Home Assistant notification
  asking you to review them (#702).

Merged from main (1.1.1) into the beta blueprint.

## [1.3.0] - 2026-12-12

### Added

- **Ask mode** (#645): set *Mode* to *Ask (apply on a tap)*. The advice
  comes as a notification with **Apply** and **Dismiss** (mobile app;
  other targets get the text) and in the Efficiency card. After Apply the
  automation runs at once and does exactly that step; a different step
  waits for a new Apply. Quiet hours hold the question back.

## [1.2.0] - 2026-12-12

### Added

- **Advise mode** (#645): set *Mode* to *Advise only* and the guard pauses
  nothing. It reports which automations it would pause while the
  heating-curve advice learns, and "no advice" once the advice is ready.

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
