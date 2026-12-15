# Changelog: Smart hot water (boost)

## [1.1.5] - 2026-12-15

### Changed

- Identify the automation and keep its blueprint notifications separate (#968, #969).

## [1.1.4] - 2026-12-14

- Consume a separate Planner one-off request only in a verified Extra/Act
  blueprint. The shared DHW ownership path claims the request once before
  starting; forecasts and the button alone cannot authorize a write (#894).

## [1.1.3] - 2026-12-14

- Coordinate hot-water actuator ownership before writing, including restore
  and target refresh. Re-import both hot-water blueprints before running
  them together in Act or Ask; older imports still write directly (#893).

## [1.1.2] - 2026-12-14

- Keep a raised target bound to its original provider until it is restored
  (#787). Watchdog refreshes repeat only the owned value, and do not write
  in Advise or while arbitration blocks changes (#786).
- Extra reheat applies the demand limit to both controls and honors the
  planned target and temperature ceiling (#791).

## [1.1.1] - 2026-12-14

- Require affirmative readiness for new Act and Ask actions (#764).
  Missing or invalid control state leaves the automation in Advise;
  owned releases still work when their hold record is available.

## [1.1.0] - 2026-12-13

- New default **Move the scheduled reheat** (input *How to use the better
  hour*): the hot block of the Daikin Onecta hot-water schedule moves to
  the better hour of that day (same length, so still one hot-water run)
  with `daikin_onecta.set_schedule_data`, and your own schedule is written
  back once the original block has ended. The next day it plans again;
  when no hour is better the schedule runs as you set it. A later hour is
  allowed too (a boost only looks before the reheat).
- While the moved reheat (or a boost) runs, the hot-water target goes to
  the plan's temperature: the setpoint plus the standing loss between the
  new and the original time, never above 60 °C or the highest tank
  temperature the heat pump reached. It is written to the Onecta water
  heater when its setpoint can be set and it is online, else to the
  ESPAltherma hot-water target (re-sent every 2 minutes), and put back
  afterwards. New input *Hot-water target to raise*.
- Safety: Daikin Cycle ML keeps the original schedule; it is written back
  when the automation is turned off or deleted (fail-safe), after 30 hours
  at most, and when the plan drops the move before it starts. Someone who
  changes the moved day in the Onecta app keeps their change: nothing is
  written back then. Onecta offline: nothing moves.
- **Extra reheat (boost on top)** is the former behaviour, as an option.
  The ESPAltherma target now goes to the plan's temperature when that is
  above the current target, else up by 5 K as before; with the Onecta
  *performance* mode or a boost switch the hot-water target goes to the
  plan's temperature as well.

## [1.0.0] - 2026-12-12

- First version (#642 PR 2): a boost in a warmer slot before the reheats
  of the next 24 h (Onecta schedule or learned pattern, forecast,
  hot-water COP of own runs). Onecta water heater *performance*, P1/P2 DHW
  boost switch, ESPAltherma hot-water target (+5 K, re-sent every 2
  minutes) or powerful switch, or only a message. Stops when the tank is
  near its setpoint, during a defrost and at the capacity limit. Advise /
  Ask / Act with the #653 act gate.
