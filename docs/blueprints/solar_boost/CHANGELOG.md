# Changelog: Solar boost

## [1.0.4] - 2026-12-15

### Changed

- Identify the automation and keep its blueprint notifications separate (#968, #969).

## [1.0.3] - 2026-12-15

- Block a fresh boost while the grid is already importing above the configured
  limit; keep the sustained-import delay for an existing boost (#978).
- Require a known charge level when a battery-first threshold is set (#979).
- Apply the room setpoint boost and its ceiling in the thermostat’s reported
  temperature unit without lowering an already higher target (#975).

## [1.0.2] - 2026-12-14

- Coordinate hot-water actuator ownership before writing, including restore
  and target refresh. Re-import both hot-water blueprints before running
  them together in Act or Ask; older imports still write directly (#893).

## [1.0.1] - 2026-12-14

- Require affirmative readiness for new Act and Ask actions (#764).
  Missing or invalid control state leaves the automation in Advise;
  owned releases still work when their hold record is available.

## [1.0.0] - 2026-12-13

- First version (#641 PR 4): boosts the heat pump in today's spare-solar
  window (solar forecast learned against the solar meter, house, the heat
  pump's normal use and the battery first). Hot-water boost (P1/P2 switch,
  ESPAltherma hot-water target or powerful switch, Onecta *performance*),
  leaving water offset or room setpoint, or only a message. Guards:
  comfort ceiling, minimum boost time and pause, grid import for longer
  than a window, capacity tariff (fixed limit and the month's peak),
  battery first, defrost. Advise / Ask / Act with the #653 act gate; each
  boost scored afterwards and the size adapted.
