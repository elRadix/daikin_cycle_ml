# Changelog · Mild-weather turnover guard (blueprint)

Re-import the blueprint to update (Settings → Automations & scenes →
Blueprints → ⋮ → Re-import blueprint); your automations keep their settings.

## [1.1.0] - 2026-12-05

### Added

- Reports every hold and release to Daikin Cycle ML.
- Steps back while another blueprint has control (it still releases its
  own hold).

## [1.0.0] - 2026-12-05

### Added

- First version (#574): above the turnover point, P1/P2 quiet mode,
  thermostat, switch, ESPAltherma v2 power limit (working memory only) or
  only a message; minimum time between hold and release; a state set by
  hand is left alone.
