# Changelog · Mild-weather turnover guard (blueprint)

Re-import the blueprint to update (Settings → Automations & scenes →
Blueprints → ⋮ → Re-import blueprint); your automations keep their settings.

## [1.3.0] - 2026-12-06

### Changed

- *Auto* uses P1/P2 quiet mode only on units that accept it ([#603](https://github.com/elRadix/daikin_cycle_ml/issues/603)): split
  hybrids, possibly the EJHA monobloc hybrids. Full-electric units ignore
  a quiet mode change while Home Assistant shows it as done, so *Auto*
  uses the room thermostat there (or only a message). Choosing quiet mode
  yourself still works; the message then warns that the unit may ignore it.

## [1.2.0] - 2026-12-05

### Added

- *Hold back early when the forecast stays mild* (opt-in, [#596](https://github.com/elRadix/daikin_cycle_ml/issues/596)): with a
  weather entity in Daikin Cycle ML, the guard holds back before a mild
  afternoon when the forecast stays above the turnover point over the time
  the floor needs to react (at least 3 h) and the room is already warm,
  and keeps holding until the forecast turns colder. The reason says so.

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
