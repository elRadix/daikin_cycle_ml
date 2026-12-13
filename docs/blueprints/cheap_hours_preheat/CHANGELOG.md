# Changelog: Cheap hours pre-heat

## [1.0.0] - 2026-12-13

- First version (#643 PR 4): follows today's house plan (price / measured
  COP, spare solar at the export price, under the capacity limit).
  Pre-heat raises the leaving water offset or the room setpoint, coast
  lowers it, or only a message. Guards: comfort ceiling and floor, minimum
  shift time and pause, live demand limit, defrost; solar boost wins.
  Advise / Ask / Act with the #653 act gate; advice scored on the prices
  paid.
