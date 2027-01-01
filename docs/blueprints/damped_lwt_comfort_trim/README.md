# Damped LWT comfort trim

Historical blueprint settings and screens for existing installations only. In v2 use [native control](../../CONTROL.md); retain legacy YAML and review ownership before any change, rather than installing or enabling an old writer.

**Legacy reference for existing installations.** For beta and v2, use
[native control](../../CONTROL.md). Check ownership before changing an automation.

Moves the water temperature (LWT) one degree at a time when the room is
outside *target ± deadband*, then waits the cooldown so the floor or the
radiators can react. Writes the P1/P2 or Onecta offset, or the ESPAltherma
v2 water target. From 1.5.0 the target is the room setpoint Daikin Cycle
ML knows (Room setpoint option or Daikin thermostat), unless you set a
target entity or turn off *Follow the room setpoint* (#634). Full description: [main guide](../../BLUEPRINTS.md#damped-lwt-comfort-trim).

**Needs** a unit that controls on the leaving water with a heating curve
(weather-dependent setpoint): only then does Daikin offer an offset. On
room thermostat control ([C-07]=2, for example a Madoka as room
thermostat) or with a fixed water temperature, 1.4.0 writes nothing and
says what to change at the unit; use
[Room start/stop](../room_temp_climate_start_stop/README.md) there instead
([#629](https://github.com/elRadix/daikin_cycle_ml/issues/629)).

**[Settings examples](#settings-examples)** · **[Start and stop](#start-and-stop)** · **[Is it working?](#is-it-working)** · **[Alerts](#alerts)** · **[With other blueprints](#with-other-blueprints)** · [CHANGELOG](CHANGELOG.md) · [All blueprints](../../BLUEPRINTS.md)

## Settings examples

From 1.3.0 you do not need to copy these: **Use the house settings** (on
by default) takes the values for your house from Daikin Cycle ML at
every run, one step wider each time the automation keeps reversing
itself ([the house settings](../../BLUEPRINTS.md#the-house-settings),
[#625](https://github.com/elRadix/daikin_cycle_ml/issues/625)). Turn it off to use your own values; the
Efficiency card can sync them later.

| Setting | Default | Underfloor, thick screed (≥ 7 cm) | Underfloor, thin screed (≤ 4 cm) | Radiators | Fan coils |
|---|---|---|---|---|---|
| Cooldown between steps | 3 h | 4.5 h | 2.5 h | 1.5 h | 1 h |
| Deadband | 0.3 K | 0.3 K | 0.3 K | 0.3 K | 0.3 K |
| Lowest / highest offset | -3 / +3 K | -3 / +3 K | -3 / +3 K | -3 / +3 K | -3 / +3 K |
| Minimum / maximum water | 25 / 50 °C | 25 / 40 °C | 25 / 40 °C | 30 / 55 °C | 30 / 50 °C |
| Pause while learning | off | on (first weeks) | on (first weeks) | on (first weeks) | on (first weeks) |

Underfloor without a known screed thickness: 3.5 h. Mixed systems (floor +
radiators): 2.5 h, water 28 / 45 °C. These are the values the Control tab
suggests. Calmer: a wider deadband (0.5 K). Tighter: never below 0.2 K.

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

- **Stabilizing** for the first 48 h, and 2 × the cooldown after each step: leave it alone and judge it later.
- **Good**: the room stays within 0.5 K of the target (24 h).
- **Watch** / **Act**: the reason says what to change (see
  [Monitoring and alerts](../../BLUEPRINTS.md#monitoring-and-alerts)).

### Forecast advice (shadow mode, then follow)

Turn on the forecast trim advice in the Control tab (**Turn on (advice
only)**, [#596](https://github.com/elRadix/daikin_cycle_ml/issues/596)). Daikin Cycle ML then looks ahead over the time your floor
needs to react (weather forecast, sun, measured heat loss) and shows the
offset that suits what is coming, with its reasons (*Sun*, *Colder ahead*,
*Milder ahead*, *Room off target*). This blueprint does not follow it yet:
it keeps its own room rule, and the tab counts over 7 days how many of its
steps went the way of the advice. After a few weeks of heating that shows
whether following the forecast would give fewer steps and less overshoot.
It needs a weather entity (⚙ Setup) and a learned heat loss (about 14
heating days).

When the comparison looks good, press **Let the trim follow it**
(blueprint 1.2.1). The advice is a change from the
water temperature now (−2 = 2 K lower, 0 = keep it). The trim then steps
the way it points instead of reacting to the room: still 1 K per cooldown,
within your limits and minimum / maximum water, never against a room that
is off its target by more than the deadband (then the room rule decides),
and with its room rule while the advice is unknown. The setting *Follow the forecast trim advice* (on by
default) lets one automation keep the room rule. Each step in the Control
tab says *forecast* or *room*; **Advice only** goes back to shadow mode.

## Alerts

- `blueprint_hunting`: the offset went up and down 3 times in 48 h. From
  1.6.0 the trim waits for the house's measured response time and damps
  itself after 2 reversals (#659); if it still hunts, raise the cooldown
  (one step of the table above) or widen the deadband.
- `blueprint_manual_change`: someone changed the offset by hand. The trim
  undoes it at its next step: change the target or the limits instead.
- *Watch · at its limit*: the offset sat at its lowest or highest value
  for a day. The curve itself is off: move it (curve sync or the
  controller) and let the trim work around 0 again.

## With other blueprints

- **Runs together with:** the turnover guard (the trim waits while the
  guard holds the heat pump back), room start / stop (the trim waits while
  it holds the heating off, #663), the learning phase guard, the curve sync.
- **Exclusive with:** a second copy of the trim.

Daikin Cycle ML decides which of two exclusive blueprints may write (the
one on longest); see [Several blueprints at once](../../BLUEPRINTS.md#several-blueprints-at-once).
