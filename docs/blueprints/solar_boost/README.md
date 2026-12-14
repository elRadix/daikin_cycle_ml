# Solar boost

[![Open your Home Assistant instance and show the blueprint import dialog with this blueprint pre-filled.](https://my.home-assistant.io/badges/blueprint_import.svg)](https://my.home-assistant.io/redirect/blueprint_import/?blueprint_url=https%3A%2F%2Fgithub.com%2FelRadix%2Fdaikin_cycle_ml%2Fblob%2Fbeta%2Fblueprints%2Fautomation%2Fdaikin_cycle_ml%2Fsolar_boost.yaml)

Uses your own spare solar for the heat pump: while the panels make more
than the house and the home battery need, the heat pump stores heat in the
hot-water tank, the floor or the rooms, and everything is put back when
the window ends. Full description:
[main guide](../../BLUEPRINTS.md#solar-boost).

**[Settings examples](#settings-examples)** · **[Start and stop](#start-and-stop)** · **[Is it working?](#is-it-working)** · **[Alerts](#alerts)** · **[With other blueprints](#with-other-blueprints)** · [CHANGELOG](CHANGELOG.md) · [All blueprints](../../BLUEPRINTS.md)

It needs a solar meter and a solar forecast on Home Assistant's Energy
dashboard (Solcast, Forecast.Solar, Open-Meteo Solar Forecast); a grid
import meter and a home battery are used when they are there.

## Settings examples

| Your setup | Boost with | What it writes |
|---|---|---|
| P1/P2 MQTT bridge | Auto | The DHW boost switch (`switch.*_dhw_dhw_boost`): on, then off; the P1/P2 write budget is checked |
| ESPAltherma v2 with *Hot water target from Home Assistant* on | Auto | `number.espaltherma_hot_water_target` raised by 5 K (at most its maximum), re-sent every 2 minutes, then back |
| Daikin Onecta with a water heater (*performance* mode) | Auto | The water heater's operation mode: *performance*, then the mode it had |
| Daikin Onecta without a tank, or P1/P2 without the DHW switch | Auto | The leaving water offset raised by 2 K, then back |
| Daikin Onecta room thermostat control | Room setpoint up | The room setpoint raised by the plan's rise (steps of 0.5 °C, at most 1 °C), never above the comfort ceiling, then back |
| None of these | Notify only | Nothing: a message when the window opens |

Guards (collapsed section):

- **Comfort ceiling** (22.5 °C): no boost at or above it, and a running
  one stops at once.
- **Minimum boost time** (30 min) and **minimum pause** (60 min).
- **Grid power** (optional, + import / − export, W or kW): the boost stops
  when the grid delivers more than 0.5 kW for longer than 10 minutes (the
  surplus is gone).
- **Capacity tariff**: the P1 meter's quarter-hour demand with a fixed
  limit and / or the month's peak: the boost never pushes the demand above
  either.
- **Battery first** (0 = leave it to the plan, which already keeps the
  battery's charge apart): no boost while the battery is below it.

## Start and stop

- **Start:** import it (button above), create an automation from it, save.
  It starts in **Advise**: it shows when it would boost and how much solar
  it would use. **Act** and **Ask** open once the readiness checks pass
  (solar forecast, a control entity, 14 days of history, the forecast
  learning has a score) and it has given advice with a score for 14 days.
- **Stop for a while:** the Efficiency card's **Control** tab → **Turn
  off**, or toggle the automation off. A running boost is put back (the
  fail-safe release).
- **Stop for good:** delete the automation; a running boost is put back.

## Advise first

The advice names the window (*Solar boost 11:20-15:00*), the solar it
would use and how much the house may rise. After the window Daikin Cycle
ML scores it: right when at least half of that solar was really exported
in the window (the spare solar was there to use).

## Is it working?

- The `solar` sensor's `plan` attribute holds today's plan (spare solar
  per hour, the window, its size) and `next_boost` the window; `plan.reason`
  says why there is none (`no_forecast`, `no_spare`, `no_storage`,
  `too_small`).
- The cycle-state sensor's `automation.solar_boost` says live whether the
  boost is due (`want`) and why not (`not_yet`, `done`, `defrost`,
  `no_plan`), and the battery's charge (`soc`).
- Every boost is scored afterwards (`plan` → `boosts`: the heat pump's kWh
  and green share during the boost, its use in the 6 hours after against
  normal); when boosts ran on the grid, the next ones get smaller
  (`size_factor`).
- The Control tab shows each boost (hold, release) and the value held.

## Alerts

- No alert of its own. A boost that cannot be put back shows under
  **Held values** in the Control tab.

## With other blueprints

**Using both hot-water blueprints in beta?** Re-import this blueprint and
[Smart Hot Water](../smart_hot_water/README.md) before running them together in Act
or Ask. Updated copies coordinate before a shared tank write. Older copies
can issue direct commands, so leave one in Advise until both are updated.

- During a boost the **mild-weather turnover guard** yields, the
  **comfort trim** pauses, **room start / stop** leaves the heating as it
  is and **Smart hot water** waits; they carry on when the boost is put
  back. When start / stop already holds the heating off, a boost on the
  water offset or the room setpoint does little: use the hot-water boost.
- One Solar boost automation per heat pump.
- Priority: solar ranks above the efficiency blueprints and hot water when
  the write budget is short.
