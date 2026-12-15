# Changelog · Damped LWT comfort trim (blueprint)

Re-import the blueprint to update (Settings → Automations & scenes →
Blueprints → ⋮ → Re-import blueprint); your automations keep their settings.
With Daikin Cycle ML after 1.38.0 the Efficiency card can also update it
(Control → Blueprint updates).

## [1.9.3] - 2026-12-15

### Changed

- Identify the automation and keep its blueprint notifications separate (#968, #969).

## [1.9.2] - 2026-12-14

### Fixed

- Out-of-range offsets move back toward the configured bounds only when
  that direction is allowed. Defrost, domestic hot water and learning
  pause prohibit changes even after the cooldown. The ESPAltherma
  watchdog still refreshes the same target without changing it (#702).

Merged from main (1.5.3) into the beta blueprint.

## [1.9.1] - 2026-12-13

### Fixed

- During the cooldown, an out-of-range or fractional offset is left
  unchanged. The ESPAltherma watchdog refreshes the existing target
  without changing it. Fractional offsets are preserved after cooldown
  when a step is permitted (#676).
  Also in 1.5.2 for v1.40.x.

## [1.9.0] - 2026-12-12

### Changed

- **Act and Ask wait for Daikin Cycle ML's go** (#653). The blueprint
  writes (or asks) only when everything it needs is set (Efficiency card,
  Control tab: *ready N of M*), its backtest on your last 30 days is
  shown and it ran in Advise for 14 days with at least one scored advice.
  Until then it advises, also when *Mode* is Act or Ask; the Control tab
  says what is still missing. Once allowed it stays allowed while the
  checklist and the backtest hold. With an older Daikin Cycle ML (no
  gate published) it behaves as before.

## [1.8.0] - 2026-12-12

### Added

- **Ask mode** (#645): set *Mode* to *Ask (apply on a tap)*. The advice
  comes as a notification with **Apply** and **Dismiss** (mobile app;
  other targets get the text) and in the Efficiency card. After Apply the
  automation runs at once and does exactly that step; a different step
  waits for a new Apply. Quiet hours hold the question back.

## [1.7.0] - 2026-12-12

### Added

- **Advise mode** (#645): set *Mode* to *Advise only* and the trim writes
  nothing. It tells Daikin Cycle ML the step it would take (for example
  `Water offset 0 → 1 K`), now, why (room, target, outdoor), the effect
  to expect (a warmer or cooler room within the time your house takes to
  answer a step) and how sure it is. The Efficiency card shows it under
  Control → Advice. The same advice is reported once; when the room is
  back on target it is replaced by "no advice" with the reason.

## [1.6.0] - 2026-12-12

### Changed

- **Waits for the house** (#659): the cooldown is the house's measured
  response time (from the steps it reported and the room); the cooldown
  setting is the minimum.
- **No early reversal**: a step against the last one waits until the last
  one has had that time and the room still moves its way, unless the room
  is more than 2 × the deadband off.
- **Holds after hot water and defrost** for the response time, so the
  dip they cause is not read as a curve error.
- **Damping**: after 2 reversals in 48 h the offset range shrinks by 1 K
  (after 4 by 2 K) until a day without a reversal.

## [1.5.1] - 2026-12-12

### Changed

- **Room thermostat control** ([C-07]=2): the trim now writes the water
  offset (the P1/P2 bridge and Onecta accept it on every unit) and warns
  once that the room thermostat decides when the heat pump heats, so the
  trim has less effect (#666). A fixed water temperature still writes
  nothing.
- Runs together with **Room start/stop**: it waits while start / stop has
  switched the heating off (#663).

## [1.5.0] - 2026-12-07

### Changed

- Aims at the **room setpoint** Daikin Cycle ML knows (its *Room setpoint*
  option or the Daikin room thermostat) instead of its own *Target room
  temperature* (#634). The integration's trim advice already aims there:
  two targets half a degree apart made the offset step back and forth.
  The home profile's reference temperature is not followed. A *Target
  entity* still wins; the new input **Follow the room setpoint** (on by
  default) turns it off.

## [1.4.0] - 2026-12-06

### Changed

- Writes nothing on a unit with **room thermostat control** ([C-07]=2, for
  example a Madoka as room thermostat) or a **fixed water temperature** (no
  heating curve, so no offset), as reported by Onecta or the P1/P2 bridge
  (#629). One notification says what to change at the unit, or to use
  Room start/stop instead (on the first run, then once a day). An offset
  entity you select yourself overrides the check.

## [1.3.0] - 2026-12-06

### Added

- **Use the house settings** (on by default, #625): the deadband, offset range, cooldown and water limits come from
  Daikin Cycle ML at every run: your home profile, and wider after this
  automation kept reversing itself (one step per episode, back after two
  quiet weeks). Turn it off to keep the values set in the automation; the
  Efficiency card then offers **Sync** when they differ from the house.
  After the update an existing automation uses the house settings too:
  turn the option off in the automation if you want your own values.

## [1.2.1] - 2026-12-05

### Fixed

- The forecast trim advice is a change from the water temperature now
  (−2 = 2 K lower), not the offset to reach. 1.2.0 read it as the offset
  and could step up in a warm room (offset −3, advice −2). It now steps
  the way the advice points and never against a room that is off its
  target by more than the deadband: then the room rule decides
  ([#596](https://github.com/elRadix/daikin_cycle_ml/issues/596)).

## [1.2.0] - 2026-12-05

### Added

- Follows the forecast trim advice when it is set to *follow* in Daikin
  Cycle ML (Efficiency card, Control tab, [#596](https://github.com/elRadix/daikin_cycle_ml/issues/596)): steps towards it,
  1 K per cooldown within the same limits, and keeps the room rule while
  the advice is unknown. New setting *Follow the forecast trim advice*
  (on by default) to keep one automation on the room rule.
- Every step reports its source (`advice` or `room`).

## [1.1.0] - 2026-12-05

### Added

- Reports every step and refused write to Daikin Cycle ML
  (`daikin_cycle_ml.report_action`): the Control tab shows who controls the
  heat pump and whether the trim works.
- The cooldown is kept by Daikin Cycle ML, for every backend, also across a
  restart. The *last step helper* is no longer needed (still honoured).
- Steps back while another blueprint has control (room start / stop) and
  waits while the turnover guard holds the heat pump back.

## [1.0.0] - 2026-12-05

### Added

- First version (#574): 1 K per cooldown towards the room target; P1/P2
  offset, Onecta offset or ESPAltherma v2 water target (working memory
  only); write budget, offset range, minimum / maximum water; refuses an
  absolute temperature as an offset.
