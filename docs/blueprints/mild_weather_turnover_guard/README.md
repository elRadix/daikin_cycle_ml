# Mild-weather turnover guard

Historical blueprint settings and screens for existing installations only. In v2 use [native control](../../CONTROL.md); retain legacy YAML and review ownership before any change, rather than installing or enabling an old writer.

**Legacy reference for existing installations.** For beta and v2, use
[native control](../../CONTROL.md). Check ownership before changing an automation.

Above the turnover point the house overheats and the heat pump
short-cycles. The guard holds the heat pump back while the room is above
*target + hysteresis* (P1/P2 quiet mode, thermostat, switch, ESPAltherma
v2 power limit, or only a message) and releases it when the room cools
down or it gets colder outside. Full description:
[main guide](../../BLUEPRINTS.md#mild-weather-turnover-guard).

**[Settings examples](#settings-examples)** · **[Start and stop](#start-and-stop)** · **[Is it working?](#is-it-working)** · **[Alerts](#alerts)** · **[With other blueprints](#with-other-blueprints)** · [CHANGELOG](CHANGELOG.md) · [All blueprints](../../BLUEPRINTS.md)

## Settings examples

From 1.4.0 you do not need to copy these: **Use the house settings** (on
by default) takes the values for your house from Daikin Cycle ML at
every run, one step wider each time the automation keeps reversing
itself ([the house settings](../../BLUEPRINTS.md#the-house-settings),
[#625](https://github.com/elRadix/daikin_cycle_ml/issues/625)). Turn it off to use your own values; the
Efficiency card can sync them later.

| Setting | Default | Underfloor | Radiators | Fan coils |
|---|---|---|---|---|
| Hysteresis | 0.4 K | 0.4 K | 0.4 K | 0.4 K |
| Minimum time between hold and release | 45 min | 45 min | 45 min | 45 min |
| Turnover point (until learned) | 6 °C | 6 °C | 6 °C | 6 °C |
| Method | Auto | Auto | Auto | Auto |

These are the values the Control tab suggests. Switching too often? Raise
the minimum time (underfloor with thick screed: 60-90 min) or the
hysteresis (0.6 K).

**Hold back early when the forecast stays mild** (off by default,
blueprint 1.2.0, [#596](https://github.com/elRadix/daikin_cycle_ml/issues/596)): a slow floor still releases heat for hours, so
holding back once it is mild outside is late. With a weather entity in
Daikin Cycle ML (⚙ Setup), this setting holds back as soon as the forecast
stays above the turnover point over the time your floor needs to react
(underfloor: the screed thickness in cm as hours; at least 3 h) and the
room is already warmer than target + hysteresis. It keeps holding while
the forecast stays mild and releases when the forecast turns colder or
the room cools below target − hysteresis.

**P1/P2 quiet mode works only on hybrids** (blueprint 1.3.0, [#603](https://github.com/elRadix/daikin_cycle_ml/issues/603)): split
hybrids accept a quiet mode change, possibly the EJHA monobloc hybrids;
full-electric units ignore it while Home Assistant shows it as done (the
bridge does not report the real value back). *Auto* therefore uses quiet
mode only on those units, and the room thermostat on others.

Start with **Only notify me** for a week if you are unsure: you get a
message each time it would have held back, nothing is switched.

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
- **Good**: the room stays within 0.5 K of the target and the guard switches fewer than 8 times a day.
- **Watch** / **Act**: the reason says what to change (see
  [Monitoring and alerts](../../BLUEPRINTS.md#monitoring-and-alerts)).

## Alerts

- `blueprint_hunting` (*flapping*): 8 or more holds and releases in 24 h.
  Raise the minimum time between hold and release or the hysteresis.
- `blueprint_manual_change`: someone changed quiet mode or the thermostat
  by hand. A state a person set is never released by the guard.
- Quiet mode chosen on a unit type that ignores it: the hold message says
  so; check that the compressor slows down, or choose the thermostat.

## With other blueprints

- **Runs together with:** the comfort trim (which waits while the guard
  holds), the learning phase guard, the curve sync.
- **Exclusive with:** room start / stop, and a second copy of itself. A
  blocked guard still releases its own hold.

Daikin Cycle ML decides which of two exclusive blueprints may write (the
one on longest); see [Several blueprints at once](../../BLUEPRINTS.md#several-blueprints-at-once).
