# Changelog · Mild-weather turnover guard (blueprint)

Re-import the blueprint to update (Settings → Automations & scenes →
Blueprints → ⋮ → Re-import blueprint); your automations keep their settings.
With Daikin Cycle ML after 1.38.0 the Efficiency card can also update it
(Control → Blueprint updates).

## [1.7.4] - 2026-12-15

### Changed

- Identify the automation and keep its blueprint notifications separate (#968, #969).

## [1.7.3] - 2026-12-15

### Fixed

- Restore verified owned holds without applying readiness or the minimum budget for new holds (#982).

## [1.7.2] - 2026-12-15

### Fixed

- Require same-device firmware readiness and valid units before starting a
  power-limit hold, without replacing an existing cap. Explain that RAM target
  timeout does not release the power cap (#931).

## [1.7.1] - 2026-12-13

### Fixed

- Releases only a hold that Home Assistant confirmed this automation
  created on the same target. Another automation's stop is left alone,
  including when this guard is blocked. Check the target after a restart
  or a readback without verifiable origin; an unverified hold will not
  be released automatically (#676).
  Also in 1.4.1 for v1.40.x.

## [1.7.0] - 2026-12-12

### Changed

- **Act and Ask wait for Daikin Cycle ML's go** (#653). The blueprint
  writes (or asks) only when everything it needs is set (Efficiency card,
  Control tab: *ready N of M*), its backtest on your last 30 days is
  shown and it ran in Advise for 14 days with at least one scored advice.
  Until then it advises, also when *Mode* is Act or Ask; the Control tab
  says what is still missing. Once allowed it stays allowed while the
  checklist and the backtest hold. With an older Daikin Cycle ML (no
  gate published) it behaves as before.

## [1.6.0] - 2026-12-12

### Added

- **Ask mode** (#645): set *Mode* to *Ask (apply on a tap)*. The advice
  comes as a notification with **Apply** and **Dismiss** (mobile app;
  other targets get the text) and in the Efficiency card. After Apply the
  automation runs at once and does exactly that step; a different step
  waits for a new Apply. Quiet hours hold the question back.

## [1.5.0] - 2026-12-12

### Added

- **Advise mode** (#645): set *Mode* to *Advise only* and the guard holds
  nothing back. It reports *Hold the heat pump back* or *Release the heat
  pump* with the method, why and the effect to expect (Efficiency card,
  Control → Advice); once per change.

## [1.4.0] - 2026-12-06

### Added

- **Use the house settings** (on by default, #625): the hysteresis, minimum hold time and turnover fallback come from
  Daikin Cycle ML at every run: your home profile, and wider after this
  automation kept reversing itself (one step per episode, back after two
  quiet weeks). Turn it off to keep the values set in the automation; the
  Efficiency card then offers **Sync** when they differ from the house.
  After the update an existing automation uses the house settings too:
  turn the option off in the automation if you want your own values.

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
