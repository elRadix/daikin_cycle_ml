# Changelog · Room temperature start / stop (blueprint)

Re-import the blueprint to update (Settings → Automations & scenes →
Blueprints → ⋮ → Re-import blueprint); your automations keep their settings.
With Daikin Cycle ML after 1.38.0 the Efficiency card can also update it
(Control → Blueprint updates).

## [1.5.5] - 2026-12-15

### Changed

- Identify the automation and keep its blueprint notifications separate (#968, #969).

## [1.5.4] - 2026-12-15

### Fixed

- Compare room temperature and setpoint in the same unit, including
  explicitly selected Fahrenheit sensors (#975).

## [1.5.3] - 2026-12-15

### Changed

- Name the blueprint in start and stop notifications and show room,
  target and outdoor temperatures with a plain-language reason (#966).

## [1.5.2] - 2026-12-14

### Fixed

- Report the commanded Heat mode for climate targets so a completed
  stop/start cannot leave a stale fail-safe hold (#802). Switch targets
  still report On.

## [1.5.1] - 2026-12-13

### Fixed

- The heating stop rule only turns off a climate target in `heat`
  mode. Cooling, dry, fan-only and combined heat/cool modes are left
  alone (#676).
  Also in 1.2.2 for v1.40.x.

## [1.5.0] - 2026-12-12

### Changed

- **Act and Ask wait for Daikin Cycle ML's go** (#653). The blueprint
  writes (or asks) only when everything it needs is set (Efficiency card,
  Control tab: *ready N of M*), its backtest on your last 30 days is
  shown and it ran in Advise for 14 days with at least one scored advice.
  Until then it advises, also when *Mode* is Act or Ask; the Control tab
  says what is still missing. Once allowed it stays allowed while the
  checklist and the backtest hold. With an older Daikin Cycle ML (no
  gate published) it behaves as before.

## [1.4.0] - 2026-12-12

### Added

- **Ask mode** (#645): set *Mode* to *Ask (apply on a tap)*. The advice
  comes as a notification with **Apply** and **Dismiss** (mobile app;
  other targets get the text) and in the Efficiency card. After Apply the
  automation runs at once and does exactly that step; a different step
  waits for a new Apply. Quiet hours hold the question back.

## [1.3.0] - 2026-12-12

### Added

- **Advise mode** (#645): set *Mode* to *Advise only* and the blueprint
  switches nothing. It reports *Stop the heating* or *Start the heating*,
  now, why and the effect to expect (Efficiency card, Control → Advice);
  once per change, and "no advice" when the room is back between the
  limits.

## [1.2.1] - 2026-12-12

### Fixed

- Below the turnover point it starts only when the outdoor temperature is
  0.5 K under it and after the minimum off time: no stop / start at the
  boundary (#662).
- The log shows the state **before** the change (it showed the new state
  as old, #662).
- Heating that a person turned off stays off as before, and the Control
  log now says so once (*kept off*) instead of nothing (#662).
- Runs together with the **comfort trim** (no more conflict warning, the
  trim waits while heating is stopped, #663).

## [1.2.0] - 2026-12-06

### Added

- **Use the house settings** (on by default, #625): the hysteresis, minimum on / off time, frost guard and turnover fallback come from
  Daikin Cycle ML at every run: your home profile, and wider after this
  automation kept reversing itself (one step per episode, back after two
  quiet weeks). Turn it off to keep the values set in the automation; the
  Efficiency card then offers **Sync** when they differ from the house.
  After the update an existing automation uses the house settings too:
  turn the option off in the automation if you want your own values.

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
