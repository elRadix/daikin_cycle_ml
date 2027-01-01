# Room temperature start / stop

Historical blueprint settings and screens for existing installations only. In v2 use [native control](../../CONTROL.md); retain legacy YAML and review ownership before any change, rather than installing or enabling an old writer.

**Legacy reference for existing installations.** For beta and v2, use
[native control](../../CONTROL.md). Check ownership before changing an automation.

Stops space heating when the room is above *setpoint + hysteresis* and
starts it again below *setpoint - hysteresis*, only above the turnover point
by default, with minimum on / off times and a frost guard. Writes a
thermostat (hvac mode) or a switch. Full description:
[main guide](../../BLUEPRINTS.md#room-temperature-start--stop).

**[Settings examples](#settings-examples)** · **[Start and stop](#start-and-stop)** · **[Is it working?](#is-it-working)** · **[Alerts](#alerts)** · **[With other blueprints](#with-other-blueprints)** · [CHANGELOG](CHANGELOG.md) · [All blueprints](../../BLUEPRINTS.md)

## Settings examples

From 1.2.0 you do not need to copy these: **Use the house settings** (on
by default) takes the values for your house from Daikin Cycle ML at
every run, one step wider each time the automation keeps reversing
itself ([the house settings](../../BLUEPRINTS.md#the-house-settings),
[#625](https://github.com/elRadix/daikin_cycle_ml/issues/625)). Turn it off to use your own values; the
Efficiency card can sync them later.

| Setting | Default | Underfloor | Radiators | Fan coils |
|---|---|---|---|---|
| Hysteresis | 0.3 K | 0.3 K | 0.3 K | 0.3 K |
| Minimum time on | 60 min | 60 min | 60 min | 60 min |
| Minimum time off | 45 min | 45 min | 45 min | 45 min |
| Only stop above the turnover point | on | on | on | on |
| Turnover point (until learned) | 6 °C | 6 °C | 6 °C | 6 °C |
| Frost guard | 2 °C | 2 °C | 2 °C | 2 °C |

These are the values the Control tab suggests. Still too many stops and
starts? Raise the minimum times (underfloor with thick screed: 90 / 60 min)
or the hysteresis (0.5 K). Never go below 30 minutes.

**Your own values:** the Efficiency card's Control tab lists the
settings that suit your house (from **Configure → Home profile**:
heating system and screed thickness; the turnover point once learned):

![Settings that suit your house](../../images/blueprints/control-changes-settings.png)

## Start and stop

- **Existing automation:** verify its current mode and owner in **Planner & Control**.
  Check the detected room sensor and actuator before changing settings.
- **Stop for a while:** the Efficiency card's **Control** tab → **Turn
  off**, or **Settings → Automations & scenes** → the automation → toggle
  off. The heat pump keeps the last value written.
- **Before switching controllers**, verify the original setting and check
  [ownership and recovery](../../CONTROL.md#existing-installations). Keep the source available.
- **Switch to another blueprint that steers the same thing:** **Turn on**
  on the other one in the Control tab; it asks first and then turns this
  one off. See [Start, stop and switch](../../BLUEPRINTS.md#start-stop-and-switch).

## Advise first

Set **Mode** to **Advise only** to try the blueprint without letting it
change anything. It reports what it would do, now, why and the effect to
expect; the Efficiency card shows it under **Control → Advice**, and after
it expires Daikin Cycle ML scores whether it was right. With **Ask (apply on a tap)** the
advice comes as a notification with **Apply** and **Dismiss** (and an
Apply button in the card); after Apply it does exactly that step. Switch
**Mode** to **Act** when you trust it. Act and Ask take effect only once
Daikin Cycle ML allows it: everything on its checklist is set, its
backtest is shown and it advised for 14 days with a scored advice (the
Control tab shows what is missing); until then it keeps advising. See
[Advice first](../../BLUEPRINTS.md#advice-first).

## Is it working?

The Control tab (and the `control` sensor) gives this blueprint a verdict
within a few minutes of its first change:

![Control tab](../../images/blueprints/control-tab.png)

- **Stabilizing** for the first 48 h: leave it alone and judge it later.
- **Good**: the room stays within 0.5 K of the setpoint and there are fewer than 8 stops and starts a day.
- **Watch** / **Act**: the reason says what to change (see
  [Monitoring and alerts](../../BLUEPRINTS.md#monitoring-and-alerts)).

## Alerts

- `blueprint_hunting` (*flapping*): 8 or more stops and starts in 24 h.
  Raise the minimum on / off times or the hysteresis.
- `blueprint_manual_change`: someone switched the thermostat by hand.
  Heating a person switched off stays off (except for the frost guard).

## With other blueprints

- **Runs together with:** the comfort trim (it waits while the heating is
  stopped, #663), the learning phase guard, the curve sync.
- **Exclusive with:** the turnover guard and a second
  copy of itself. A blocked start / stop still starts heating it stopped
  itself, and the frost guard always works.

Daikin Cycle ML decides which of two exclusive blueprints may write (the
one on longest); see [Several blueprints at once](../../BLUEPRINTS.md#several-blueprints-at-once).
