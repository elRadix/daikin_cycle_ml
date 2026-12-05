# Changelog · Room temperature start / stop (blueprint)

Re-import the blueprint to update (Settings → Automations & scenes →
Blueprints → ⋮ → Re-import blueprint); your automations keep their settings.

## [1.1.0] - 2026-12-05

### Added

- Reports every stop and start to Daikin Cycle ML.
- Steps back while another blueprint has control; even then it starts
  heating it stopped itself, and starts in frost.

## [1.0.0] - 2026-12-05

### Added

- First version (#574): thermostat or switch, only above the turnover
  point, minimum on / off times, frost guard, never during a defrost,
  heating a person switched off stays off.
