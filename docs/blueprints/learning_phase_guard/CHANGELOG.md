# Changelog · Learning phase guard (blueprint)

Re-import the blueprint to update (Settings → Automations & scenes →
Blueprints → ⋮ → Re-import blueprint); your automations keep their settings.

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
