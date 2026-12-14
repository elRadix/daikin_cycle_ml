# Smart hot water (boost)

[![Open your Home Assistant instance and show the blueprint import dialog with this blueprint pre-filled.](https://my.home-assistant.io/badges/blueprint_import.svg)](https://my.home-assistant.io/redirect/blueprint_import/?blueprint_url=https%3A%2F%2Fgithub.com%2FelRadix%2Fdaikin_cycle_ml%2Fblob%2Fbeta%2Fblueprints%2Fautomation%2Fdaikin_cycle_ml%2Fsmart_hot_water.yaml)

Heats the hot-water tank in a warmer hour. By default it **moves the
reheat of your Daikin Onecta schedule** to that hour (same length, still
one hot-water run) and writes your own schedule back once the original
block has ended; the next day it plans again, and when no hour is better
your schedule runs as set. Option **Extra reheat**: your schedule stays
and a boost comes on top (that can be a second run). Full description:
[main guide](../../BLUEPRINTS.md#smart-hot-water-boost).

**[Settings examples](#settings-examples)** · **[Start and stop](#start-and-stop)** · **[Is it working?](#is-it-working)** · **[Alerts](#alerts)** · **[With other blueprints](#with-other-blueprints)** · [CHANGELOG](CHANGELOG.md) · [All blueprints](../../BLUEPRINTS.md)

## Settings examples

**Move (default)** needs the Daikin Onecta integration (it reads and writes
the hot-water schedule):

| Your setup | What it writes |
|---|---|
| Daikin Onecta | The hot-water schedule (`daikin_onecta.set_schedule_data`): only the day of the move changes, its hot block starts at the planned hour with the same length; the original is written back after the original block |
| Onecta water heater whose setpoint can be set | During the moved reheat its temperature goes to the plan's temperature, then back |
| Onecta setpoint not settable (*schedule only*), ESPAltherma v2 with *Hot water target from Home Assistant* | `number.espaltherma_hot_water_target` to the plan's temperature (at most its maximum), re-sent every 2 minutes, then back |
| Onecta offline | Nothing moves; your schedule runs as set. A schedule that is moved is written back as soon as Onecta answers |

The plan's temperature is your setpoint plus the standing loss of the
tank between the new and the original time (heating at 09:00 for an 11:00
reheat at 0.5 K/h: +1 K), never above 60 °C or the highest temperature the
heat pump reached in the tank. A move to a later hour keeps the setpoint.

**Extra reheat** (input *How to use the better hour*):

| Your setup | Boost with | What it writes |
|---|---|---|
| Daikin Onecta (water heater with a *performance* mode) | Auto | The water heater's operation mode: *performance* during the boost, then the mode it had |
| P1/P2 MQTT bridge | Auto | The DHW boost switch (`switch.*_dhw_dhw_boost`): on, then off; the P1/P2 write budget is checked |
| ESPAltherma v2 with *Hot water target from Home Assistant* on (its web page, Experimental) | Auto | `number.espaltherma_hot_water_target`: to the plan's temperature, else raised by 5 K (at most its maximum), re-sent every 2 minutes, then back to the value it had |
| ESPAltherma v2 with a *powerful* switch | Switch | The switch: on, then off |
| None of these | Notify only | Nothing: a message at the right time |

ESPAltherma: the hot-water target is written into the unit's hot-water
curve, so the hot-water setpoint mode must be *weather dependent* on the
unit. Keep **Release a held target after** (minutes) above 2: the boost
re-sends the target every 2 minutes, and ESPAltherma brings the unit's own
curve back by itself when Home Assistant stops. With **Keep the targets in
the unit's working memory only** the boost never reaches the unit's
permanent memory.

Guards (collapsed section): the P1 meter's quarter-hour demand and a limit
in kW for a capacity tariff (0 = no limit).

## Start and stop

- **Start:** import it (button above), create an automation from it, save.
  It starts in **Advise**: it shows when it would boost and what that
  saves. **Act** and **Ask** open once the readiness checks pass and it has
  given advice with a score for 14 days.
- **Stop for a while:** the Efficiency card's **Control** tab → **Turn
  off**, or toggle the automation off. A running boost is put back (the
  fail-safe release).
- **Stop for good:** delete the automation; a running boost is put back.
- A moved schedule is written back the same way (turned off, deleted,
  after 30 hours at most). If you change the moved day in the Onecta app
  yourself, your change stays and nothing is written back.

## Advise first

The advice names the boost slot and the reheat it replaces
(*Boost the hot water at 13:30 before the 05:00 reheat*), the kWh it saves
and why. After the reheat Daikin Cycle ML scores it: right when the boost
slot was at least 1 K warmer outside than the reheat. See
[Advice first](../../BLUEPRINTS.md#advice-first).

## Is it working?

- The `dhw_usage` sensor's `schedule.boost_plan` holds the next boost
  (start, end, the reheat, outdoor temperatures, COP, kWh saved) or why
  there is none (`few_runs`, `no_reheats`, `no_gain`).
- The cycle-state sensor's `automation.dhw_boost` says live whether the
  boost is due (`want`) and why not (`not_yet`, `done`, `tank_hot`,
  `defrost`, `no_plan`).
- The Control tab shows each boost (start, release) and the value that is
  held.

## Alerts

- No alert of its own. A boost that cannot be put back shows under
  **Held values** in the Control tab.

## Request extra hot water once

In **Planner → Hot water → Extra hot water**, **Find the best time** is a
preview and never starts the tank. **Request extra hot water** is available
to administrators only when the current Smart Hot Water blueprint (1.1.4 or
newer), set to **Extra** and **Act**, has a supported available control.
This beta can queue against a supported boost switch or a supported numeric
tank target; if the device cannot support the required action, the card
remains a preview.

A request uses one estimated deadline. Repeated taps do not create another
request, and the Planner can revise the choice only within that deadline.
**Cancel request** cancels only the extra reheat. A normal reheat that
satisfies the reserve, manual takeover, and equipment protections are not
overridden. The blueprint keeps the normal schedule and disinfection intact.

## With other blueprints

**Using both hot-water blueprints in beta?** Re-import this blueprint and
[Solar Boost](../solar_boost/README.md) before running them together in Act
or Ask. Updated copies coordinate before a shared tank write. Older copies
can issue direct commands, so leave one in Advise until both are updated.

- **Runs together with:** every other blueprint: it writes only the
  hot-water control.
- Priority: hot water ranks last, so a safety, comfort or peak blueprint
  on the same backend comes first when the write budget is short.
