# Learning phase guard

Historical blueprint settings and screens for existing installations only. In v2 use [native control](../../CONTROL.md); retain legacy YAML and review ownership before any change, rather than installing or enabling an old writer.

**Legacy reference for existing installations.** For beta and v2, use
[native control](../../CONTROL.md). Check ownership before changing an automation.

While the heating-curve advice has no data yet, automations that move the
water temperature teach Daikin Cycle ML your automation instead of your
house. The guard turns the automations you pick off while the advice is
learning and back on when it is ready. Full description:
[main guide](../../BLUEPRINTS.md#learning-phase-guard).

**[Settings examples](#settings-examples)** · **[Start and stop](#start-and-stop)** · **[Is it working?](#is-it-working)** · **[Alerts](#alerts)** · **[With other blueprints](#with-other-blueprints)** · [CHANGELOG](CHANGELOG.md) · [All blueprints](../../BLUEPRINTS.md)

## Settings examples

| Your setup | Automations to pick |
|---|---|
| Comfort trim | The comfort trim (or use its own *pause while learning*) |
| Your own water-temperature automations | Each of them |
| Room start / stop, turnover guard | Not needed: they do not move the water temperature |

Nothing else to set. It checks every 15 minutes and at start-up.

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
**Mode** to **Act** when you trust it. See
[Advice first](../../BLUEPRINTS.md#advice-first).

## Is it working?

The Control tab (and the `control` sensor) gives this blueprint a verdict
within a few minutes of its first change:

![Control tab](../../images/blueprints/control-tab.png)

- **Stabilizing** for the first 48 h: leave it alone and judge it later.
- **Good**: it paused and resumed what you picked; it has nothing to judge otherwise.
- **Watch** / **Act**: the reason says what to change (see
  [Monitoring and alerts](../../BLUEPRINTS.md#monitoring-and-alerts)).

## Alerts

- If a pause helper is on but the individual pause record is missing, a Home
  Assistant notification asks you to review which automations to turn on. The
  guard leaves them unchanged. The Control tab shows the automations it paused
  (*Paused by Learning phase guard during the learning phase*).

## With other blueprints

- **Runs together with:** every other blueprint.

Daikin Cycle ML decides which of two exclusive blueprints may write (the
one on longest); see [Several blueprints at once](../../BLUEPRINTS.md#several-blueprints-at-once).
