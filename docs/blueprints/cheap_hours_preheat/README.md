# Cheap hours pre-heat

[![Open your Home Assistant instance and show the blueprint import dialog with this blueprint pre-filled.](https://my.home-assistant.io/badges/blueprint_import.svg)](https://my.home-assistant.io/redirect/blueprint_import/?blueprint_url=https%3A%2F%2Fgithub.com%2FelRadix%2Fdaikin_cycle_ml%2Fblob%2Fbeta%2Fblueprints%2Fautomation%2Fdaikin_cycle_ml%2Fcheap_hours_preheat.yaml)

Moves the heating to the hours where heat is cheapest: a little warmer
before the price peak, a little cooler during it, the room always inside
your comfort band. Full description:
[main guide](../../BLUEPRINTS.md#cheap-hours-pre-heat).

**[Settings examples](#settings-examples)** · **[Start and stop](#start-and-stop)** · **[Is it working?](#is-it-working)** · **[Alerts](#alerts)** · **[With other blueprints](#with-other-blueprints)** · [CHANGELOG](CHANGELOG.md) · [All blueprints](../../BLUEPRINTS.md)

It needs an import price that changes during the day on Home Assistant's
Energy dashboard (Nord Pool, ENTSO-E, Tibber, Frank Energie, ...), the
measured heat loss of your house (Building card) and a leaving water
offset or a room thermostat Daikin Cycle ML can write. With a fixed
tariff there is nothing to shift.

## Settings examples

| Your setup | Shift with | What it writes |
|---|---|---|
| P1/P2 MQTT bridge or Daikin Onecta with water control | Auto | The leaving water offset: +2 K to pre-heat, -2 K to coast, then back; the P1/P2 write budget is checked |
| Daikin Onecta room thermostat control | Auto | The room setpoint: +1 °C to pre-heat (never above the comfort ceiling), -0.5 °C to coast (never below the floor), then back |
| None of these | Notify only | Nothing: a message when a pre-heat window opens |

Guards (collapsed section):

- **Comfort ceiling** (22.5 °C) for a pre-heat, **comfort floor**
  (19.5 °C) for a coast: none starts there, and a running one stops at once.
- **Minimum shift time** (30 min) and **minimum pause** (30 min).
- **Capacity tariff**: the plan already keeps the heat pump under
  Configure -> Energy *Capacity limit* (or the month's P1 peak); a live
  quarter-hour demand above the blueprint's own limit stops a pre-heat.
- A **defrost** holds a pre-heat back; the **Solar boost** wins whenever
  its window is open.

## Start and stop

- **Start:** import it (button above), create an automation from it, save.
  It starts in **Advise**: it shows when it would pre-heat or coast. **Act**
  and **Ask** open once the readiness checks pass (import prices, heat
  loss, a control entity, 14 days of history, a feasible plan on measured
  COP) and it has given advice with a score for 14 days.
- **Stop for a while:** the Efficiency card's **Control** tab → **Turn
  off**, or toggle the automation off. A running shift is put back (the
  fail-safe release).
- **Stop for good:** delete the automation; a running shift is put back.

## Advise first

The advice names the window (*Pre-heat 03:00-06:00* or *Coast
17:00-20:00*), today's modelled saving and how far the room may move.
After the window Daikin Cycle ML scores it on the prices you really paid:
a pre-heat is right when its hours cost less than the 12 hours around
them, a coast when they cost more.

## Is it working?

- The plan sensor's `actions` hold today's `preheat` and `coast` windows;
  `house` says which COP the plan used (`measured` or `carnot`), the cap
  (`hp_max_kw`, `cap`) and the hours priced with solar.
- The cycle-state sensor's `automation.price_shift` says live which window
  is open (`want`: `preheat` or `coast`) and why not (`not_yet`, `done`,
  `no_action`, `no_plan`, `solar`, `defrost`).
- `heat_cost_total` → `tariff` shows each finished day's cost against the
  same kWh at your usual hours; days with a shift are left out of that
  usual shape.
- The Control tab shows each shift (hold, release) and the value held.

## Alerts

- No alert of its own. A shift that cannot be put back shows under
  **Held values** in the Control tab.

## With other blueprints

- While it holds, the **comfort trim** pauses, the **mild-weather
  turnover guard** yields and **room start / stop** leaves the heating as
  it is; they carry on when the shift is put back.
- The **Solar boost** wins: during its window this one waits.
- One Cheap hours pre-heat automation per heat pump.
- Priority: price ranks below safety, comfort, peak and solar, above the
  efficiency blueprints when the write budget is short.
