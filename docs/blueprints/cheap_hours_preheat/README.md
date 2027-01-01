# Efficient Heating Timing

Historical blueprint settings and screens for existing installations only. In v2 use [native control](../../CONTROL.md); retain legacy YAML and review ownership before any change, rather than installing or enabling an old writer.

**Legacy reference for existing installations.** For beta and v2, use
[native control](../../CONTROL.md). Check ownership before changing an automation.

Shows when making heat could cost less without leaving your comfort band.
With a dynamic tariff this can mean pre-heating before a price peak and
coasting through it. Full description:
[main guide](../../BLUEPRINTS.md#efficient-heating-timing).

**[Settings examples](#settings-examples)** · **[Start and stop](#start-and-stop)** · **[Is it working?](#is-it-working)** · **[Alerts](#alerts)** · **[With other blueprints](#with-other-blueprints)** · [CHANGELOG](CHANGELOG.md) · [All blueprints](../../BLUEPRINTS.md)

Configure your import tariff on the Energy dashboard, and check the home’s
measured heat loss in the Building card. With a fixed tariff there are
no cheaper tariff hours, but heat-pump efficiency and spare solar can
still vary. Use **Advise** only on a fixed tariff: planned changes do not
prove savings, and the paid-price score does not apply.

With a dynamic tariff, a supported leaving water offset or room thermostat
is required for changes. Existing automations keep the same blueprint
path and inputs after updating; there is no need to recreate them.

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

- **Existing automation:** verify its current mode and owner in **Planner & Control**.
  It starts in **Advise**: it shows when it would pre-heat or coast. For a
  dynamic tariff, **Act** and **Ask** require readiness checks (import
  prices, heat loss, a control entity, enough history and a feasible plan
  on measured COP), 14 days in Advise, and at least one scored outcome.
- **Stop for a while:** the Efficiency card's **Control** tab → **Turn
  off**, or toggle the automation off. A running shift is put back (the
  fail-safe release).
- **Before switching controllers**, verify the original setting and check
  [ownership and recovery](../../CONTROL.md#existing-installations). Keep the source available.

## Advise first

The advice names the window (*Pre-heat 03:00-06:00* or *Coast
17:00-20:00*), today's modelled saving and how far the room may move.
With a dynamic tariff, after the window Daikin Cycle ML scores it on the
prices you really paid:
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
- One Efficient Heating Timing automation per heat pump.
- Priority: price ranks below safety, comfort, peak and solar, above the
  efficiency blueprints when the write budget is short.
