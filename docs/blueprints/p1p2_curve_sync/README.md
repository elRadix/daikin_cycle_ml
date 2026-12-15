# P1/P2 heating curve sync

[![Open your Home Assistant instance and show the blueprint import dialog with this blueprint pre-filled.](https://my.home-assistant.io/badges/blueprint_import.svg)](https://my.home-assistant.io/redirect/blueprint_import/?blueprint_url=https%3A%2F%2Fgithub.com%2FelRadix%2Fdaikin_cycle_ml%2Fblob%2Fbeta%2Fblueprints%2Fscript%2Fdaikin_cycle_ml%2Fp1p2_curve_sync.yaml)

A **script** you run by hand: writes a new heating curve (two points) into
the controller's field settings 1-00..1-03 through the P1/P2 bridge, and
can set the offset back to 0. At most every 7 days, only the points that
differ, only with a write budget above 50. All four settings must use
distinct bridge number entities. An already matching curve does not
restart the seven-day cooldown, even if the script resets the offset.
Full description:
[main guide](../../BLUEPRINTS.md#p1p2-heating-curve-sync).

**Only on hybrids** ([#603](https://github.com/elRadix/daikin_cycle_ml/issues/603)): split hybrids accept a change of 1-00..1-03,
possibly the EJHA monobloc hybrids; full-electric units ignore it while
Home Assistant shows the new value (the bridge does not report the real
value back). The script refuses on other unit types unless you turn on
*My unit accepts field-setting changes (override)* after checking on the
unit's controller. On a full-electric unit, change the curve on the unit's
controller or use the offset (comfort trim). A change may only take effect
after the unit restarts.

**[Settings examples](#settings-examples)** · **[Start and stop](#start-and-stop)** · **[Is it working?](#is-it-working)** · **[Alerts](#alerts)** · **[With other blueprints](#with-other-blueprints)** · [CHANGELOG](CHANGELOG.md) · [All blueprints](../../BLUEPRINTS.md)

## Settings examples

Starting points only: use the *Heating curve advice* and the Efficiency
card's Curve tab for your own values.

| Setting | Default | Underfloor | Radiators (low temperature) | Radiators (older) |
|---|---|---|---|---|
| 1-00 Cold outdoor point | -10 °C | -10 °C | -10 °C | -10 °C |
| 1-01 Mild outdoor point | 15 °C | 15 °C | 15 °C | 15 °C |
| 1-02 Water at the cold point | 35 °C | 33-35 °C | 40-45 °C | 50-55 °C |
| 1-03 Water at the mild point | 25 °C | 22-25 °C | 25-28 °C | 30 °C |
| Set the offset back to 0 | on | on | on | on |
| My unit accepts field-setting changes (override) | off | off | off | off |

With the comfort trim: let it run a few weeks, then move its average
offset into the curve with this script (offset back to 0).

## Start and stop

- **Run:** import it (button above), create a script from it with your
  curve points, then press **Run** (Settings → Automations & scenes →
  Scripts). Run it again whenever you change the curve, at most every 7
  days.
- **Stop:** it stops by itself after each run; delete the script to
  remove it.

## Propose first

Set **Mode** to **Propose only** and run the script: it writes nothing,
sends a message with the points it would change (old → new) and shows
them in the Efficiency card under **Control → Advice**. Check them, then
run it again with **Mode** on **Act** to write them. See
[Advice first](../../BLUEPRINTS.md#advice-first).

## Is it working?

The Control tab (and the `control` sensor) gives this blueprint a verdict
within a few minutes of its first change:

![Control tab](../../images/blueprints/control-tab.png)

- **Stabilizing** for the first 48 h: leave it alone and judge it later.
- **Good**: the last sync is shown; the script does not run on its own.
- **Watch** / **Act**: the reason says what to change (see
  [Monitoring and alerts](../../BLUEPRINTS.md#monitoring-and-alerts)).

## Alerts

- No alert of its own. It tells you in a message why it refused (a unit
  type that ignores field settings, not a writable number, low write budget, less than 7 days since the last
  sync, points that do not make a heating curve).

## With other blueprints

- **Runs together with:** every other blueprint (it runs only when you
  start it).

Daikin Cycle ML decides which of two exclusive blueprints may write (the
one on longest); see [Several blueprints at once](../../BLUEPRINTS.md#several-blueprints-at-once).
