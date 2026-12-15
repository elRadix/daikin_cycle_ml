# Changelog: Efficient Heating Timing

## [1.0.5] - 2026-12-15

### Changed

- Identify the automation and keep its blueprint notifications separate (#968, #969).

## [1.0.4] - 2026-12-15

### Fixed

- Restore an active preheat at the room ceiling using the recorded hold value (#972).

## [1.0.3] - 2026-12-14

- Keep fixed-rate efficiency advice advisory and unscored. Require a
  validated dynamic tariff for new Ask or Act actions; existing holds can
  still be released (#884).

## [1.0.2] - 2026-12-14

- Rename the blueprint and explain what fixed-tariff users can see in
  Advise. Existing automation paths, inputs and behavior are unchanged (#885).

## [1.0.1] - 2026-12-14

- Require affirmative readiness for new Act and Ask actions (#764).
  Missing or invalid control state leaves the automation in Advise;
  owned releases still work when their hold record is available.

## [1.0.0] - 2026-12-13

- First version (#643 PR 4): follows today's house plan (price / measured
  COP, spare solar at the export price, under the capacity limit).
  Pre-heat raises the leaving water offset or the room setpoint, coast
  lowers it, or only a message. Guards: comfort ceiling and floor, minimum
  shift time and pause, live demand limit, defrost; solar boost wins.
  Advise / Ask / Act with the #653 act gate; advice scored on the prices
  paid.
