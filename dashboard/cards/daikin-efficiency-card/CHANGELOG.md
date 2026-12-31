# Changelog · Efficiency card (native)

## [1.33.16] - Unreleased

### Fixed

- Clearly separate a fitted curve from live advice, label extrapolations and identify the water-temperature fit error (#1980).

## [1.33.15] - Unreleased

### Fixed

- Settings fields are locked until the previous save and readback settle, so an accepted edit cannot be silently overwritten (#1936).
- A brief Home Assistant disconnect preserves unsaved settings for the same administrator and installation; a different account or installation clears the draft (#1937).

## [1.33.14] - Unreleased

### Changed

- Times always show 24 hours, also in English (#1912).

### Fixed

- Compact tabs keep both the visible abbreviation and localized full accessible name, including COP.
- Settings restore saved checkbox values when cancelling and refresh translated settings after a language change. Control buttons, links, heat output and status badges have clearer contrast (#1911).
- Datasheet comparison: valid COP ratings stay independent from capacity-only measurements; invalid temperatures leave the reference unavailable, and ERGA08EVH7 uses its own ratings (#1910).
- Defrost details consistently use 24-hour time (#1912).

## [1.33.13] - Unreleased

### Fixed

- COP today is the heat divided by the electricity shown next to it, as in Reports (#1881).
- Settings: no "default null" for a setting without a default (#1881).

## [1.33.12] - Unreleased

### Fixed

- One consistent advice: water above its target with a comfortable room is a note ("a lower curve does not change this"),
  no longer a red "Act". With a DCM room function on Automatic a warm or cool room is a note as well, and the card says
  that you do not need to do anything (#1875).
- No "set it in the field settings" when the unit already has the advised curve; the cycles of today leave out pulses,
  as in Daily Summary; no internal codes in the Control tab (#1875).

## [1.33.11] - Unreleased

### Fixed

- Water above the trend line no longer says the setting is too high when the target is not; a known weather-dependent
  curve in the unit is not called a fixed setpoint; outdoor bands are compared with "the trend line", not "your curve";
  no "how to change" notes when the advice is to keep the curve (#1873).

## [1.33.10] - Unreleased

### Fixed

- Ignore future defrost timestamps and discard invalid compressed room-history timestamps before accepting attributes.

## [1.33.9] - Unreleased

### Fixed

- Carry unchanged compressed thermostat attributes until unavailable, withholding historical temperature until fresh data returns.

## [1.33.8] - Unreleased

### Fixed

- Recorder requests and running-phase evidence stop while disconnected; reconnect fetches fresh history. Water controls do not offer writes offline, curve and forecast edits are scoped to the current session, and timezone changes redraw the card immediately.

- Bind settings and diagnostics to the selected DCM installation; do not guess when device membership is ambiguous.

## [1.33.7] - Unreleased

### Fixed

- *Control*: a function on Automatic without a connection is shown as blocked, and the texts name the built-in functions
  first instead of blueprints (#1822).

## [1.33.6] - Unreleased

- Show learned reversal/icing evidence, measured event energy and recovery, validation status and advisory timing review where available without adding entities (#1523).

## [1.33.5] - Unreleased

### Fixed

- Mild-weather guard's historical estimate counts only possible avoidable excess heat loss; missing qualified measurements withhold the figure rather than reporting deferred heat as saved (#1725).

## [1.33.4] - Unreleased

### Fixed

- The Advice tab said *All good* while the badge showed *Watch · 1*, when the only point was a small one without its own diagnosis, such as the heat balance. That point is now listed (#1655).

## [1.33.3] - Unreleased

### Changed

- A tank disinfection run or a day with many showers no longer reads as heating far above expected: *Expected so far* on the Today tab is heating only, and says so (#1663).

## [1.33.2] - Unreleased

### Fixed

- The card could stay away with *Custom element doesn't exist* when one of its
  files was the last to load, for example just after an update (#1660).

## [1.33.1] - Unreleased

### Added

- Polish: all texts of this card are now available in Polish (#1466).

## [1.33.0] - Unreleased

### Added

- Live graphs: tap a line in the legend to hide or show it; the scale follows.
  The highest and lowest measured value of the main line are marked (#1590).
- Live graphs: the last reading is drawn up to now while the sensor works (#1590).

### Fixed

- Live graphs: a restart of Home Assistant no longer leaves a hole. Lines, fill,
  target band and background go on to the next reading, up to 30 minutes. One
  missing value between other measured values stays visible (#1590).

## [1.32.0] - Unreleased

### Changed

- Curve tab, measured water: one clear best-fit line through all measurements,
  with a band that holds 4 out of 5 of your days and the values in words. The
  old line was thin and hid behind the dots. The line from dot to dot is gone and
  the graph zooms in further (#1578).
- Texts speak of functions instead of blueprints where DCM itself is meant (#1578).

### Fixed

- Live tab, comfort graph: the expected recovery after hot water looks at how many
  degrees the room has to gain, so it is no longer far too short after a large
  drop (#1588).

## [1.31.0] - Unreleased

### Added

- Curve tab: a graph laid out like the Daikin controller with the curve in the
  unit, the advice and today's point, and a table with what to set (#1572).
- Fill in the curve from your controller when no P1/P2 bridge reads it (#1572).
- It says when the heat pump runs a fixed water temperature, when the points are
  the last ones read, and when a bridge still has to be confirmed (#1572).

### Changed

- The top graph shows your measurements only and zooms in on the water
  temperatures in use. The curves are in the new graph: the one in the unit is a
  solid purple line, the advice a dashed green one. Limits far away are named
  instead of drawn (#1572).
- The pop-up of the live dot opens when you tap it; it covered the curves (#1572).
- "Best measured water" is now "Average measured water", which it is (#1572).

## [1.30.0] - Unreleased

### Added

- The comfort graph shows what a hot-water run costs the room: the temperature
  before the run, the loss, when it should be back and when it was. The numbers
  and the earlier runs are below the graph (#1570).

### Changed

- The room axis of the comfort graph is finer, so a loss of 1 K is visible (#1570).

## [1.29.0] - Unreleased

### Changed

- The Live graphs have thicker, smoother lines and a soft fill under the main
  one. A line is averaged over at most 5 minutes. Numbers, minimum, maximum
  and the point you pick stay as measured (#1564).
- Every Live graph colours defrosts, hot water and the backup heater. The room
  graph did not (#1564).
- During a hot-water run the comments on the compressor, flow, room, COP and
  liquid graphs say so. A room that cools during the run is not judged until
  heating is back (#1564).

### Fixed

- A run that is still going is coloured up to now. Its band appeared only
  after the run had ended (#1564).

## [1.28.4] - Unreleased

### Fixed

- The Control tab says the same about DCM's own functions. It said "You (by hand)" (#1557).
- The badge shows whether DCM's own control is on, holds a confirmed change or
  waits for confirmation. It said "Manual control" (#1557).

## [1.28.3] - Unreleased

### Fixed

- The advice score says how many advice the planner withdrew and how many
  could not be scored and why (for example timing advice on a fixed
  tariff), instead of showing nothing (#1468).

## [1.28.2] - 2026-12-20

### Fixed

- Show recent instrument readings independently while DCM waits for a complete measurement.

## [1.28.1] - Unreleased

### Added

- German (de) texts for control, safety, advice, live history and settings; German entity names for control and savings are recognised. (#1416)

## [1.28.0] - Unreleased

- Open native control from Efficiency. Keep existing settings visible without importing files or overwriting automations.

## [1.27.5] - 2026-12-17

### Fixed

- Keep Efficiency tab labels readable on narrow cards. Use compact labels
  with full accessible names and unchanged keyboard navigation (#1050).

## [1.27.4] - 2026-12-17

### Fixed

- Honor Home Assistant duration units and distinguish missing defrost or backup
  heat data from measured zero in Today and Advice (#1048, #1049).

## [1.27.3] - 2026-12-17

### Fixed

- Hide the Advice shortcut when the Curve tab is disabled (#1018).
- Convert Fahrenheit room and target readings to Celsius before rendering or
  comparing them in Advice (#1019).

## [1.27.2] - 2026-12-17

### Fixed

- Separate ΔT observations from verified flow warnings. Account for assisted
  operation, transitions, stale measurements and gaps in recorded history (#1173).

## [1.27.1] - 2026-12-15

### Changed

- Match the Planner header and open the existing settings and diagnostics from
  the top-right button. Keep the advice status and count and the version in the
  footer. Opening Advice from there moves keyboard focus to its tab.

## [1.27.0] - 2026-12-15

### Added

- Synchronize the five Live plots across a zoomable, draggable 24-hour
  timeline. Inspect real samples and recorded events, then return to now.
- Select an hourly COP bar in Today or a point in Curve to see its measured
  detail. No control settings are changed (#1008).

## [1.26.1] - 2026-12-15

### Changed

- Make each tab start with a short summary. Group data and charts so the main
  answer appears first, with comparison and diagnostic details available below.
- Keep the existing Planner Control link prominent and show a readable short name
  for the Efficiency tab on narrow screens.

## [1.26.0] - 2026-12-15

### Changed

- Align all six Efficiency tabs with the Planner card. Keep Live measurements
  in Live, leave the advice count in the header, and let keyboard users move
  between tabs with the arrows, Home and End (#1007).

## [1.25.0] - 2026-12-15

### Changed

- Keep Control focused on diagnostics, held values, recent changes and
  advice decisions. Manage blueprints in Planner & Control, or open the
  previous controls when Planner is not on the same dashboard view (#1006).

## [1.24.6] - 2026-12-15

### Added

- Preview supported blueprints in Control before installation. Historical
  savings estimates, trial evidence and installed Act requirements are
  shown separately in English, Dutch, French and Italian (#1004).

## [1.24.5] - 2026-12-14

### Changed

- Label the existing blueprint Efficient Heating Timing in Control, with
  fixed-tariff Advise guidance in EN/NL/FR/IT (#885).

## [1.24.4] - 2026-12-14

### Added

- The Control tab shows a read-only estimate of heat reaching the room
  beside a recent, unambiguous LWT Comfort Trim target change seen in Home
  Assistant. This does not attribute the heat to that trim step or change
  when the blueprint acts (#818).

## [1.24.3] - 2026-12-14

### Fixed

- The Curve tab no longer warns about live water while the fitted curve is
  still learning or when the outdoor temperature is outside the fit's
  measured range. Dotted extensions show extrapolated estimates (#695).
- Verdict, advice, to-do and help texts format their numbers again (signed
  values such as +0.3 K); since 1.21.0 they used the plain fill of the
  two-point curve line.
- Curve tab: the advised two-point curve says how many days it was fitted
  from; days without usable heat output no longer count (#696).

Merged from main (1.17.1) into the beta card.

## [1.24.2] - 2026-12-13

### Changed

- Control tab, Log: the unit reporting a blueprint's write back (read
  back within 15 min) is no longer a row of its own; the blueprint's row
  says "confirmed by the unit". The label is no longer repeated in the
  text, names lose the "Daikin Cycle ML -" prefix and underscores, a
  climate's "heat/1.0" shows as 1 (or as the mode when only the mode
  changed), the blueprint's reason replaces "room rule", and the label
  sits on the title line so every row lines up.

## [1.24.1] - 2026-12-13

### Fixed

- Control tab: the blueprint import, manual and guide links point at the
  `beta` branch, the same place as the Update button and each
  blueprint's `source_url` (they pointed at `main`, which has no beta
  blueprints).

## [1.24.0] - 2026-12-13

### Added

- Control tab: the season (#646 §8). In summer (hot water only, until a
  day is colder than the heating limit) or while the heat pump cools, a
  ☀️ / ❄️ note on top; the space-heating blueprints read *Paused for the
  summer: hot water only* or *Paused while the heat pump cools*; values
  they held are put back and listed under **Last releases** as *summer or
  cooling started*. EN / NL / FR / IT.

## [1.23.0] - 2026-12-13

### Added

- Control tab, *Add a blueprint*: **Cheap hours pre-heat** (#643), with
  what it does, what it needs and its import link. It may run only once
  per heat pump (the conflict table knows it). EN / NL / FR / IT.

## [1.22.0] - 2026-12-13

### Added

- A green badge next to the savings badge in the header bar (#641): for
  example *☀ 42 % green this month*, the heat pump's electricity that came
  from your own solar (directly or through the battery). Shown when the
  `solar` sensor has a value. Tap it for the sensor; the Reports card's
  **Solar** tab has the details. EN / NL / FR / IT.
- Control tab, *Add a blueprint*: **Smart hot water** (#642) and **Solar
  boost** (#641) with what they do, what they need and the import link.
  Without the Solar boost blueprint, a note under it says what yesterday's
  spare solar could have done: *On 5 Dec 3 kWh of solar went to the grid
  while the heat pump took 10.8 kWh from the grid: a solar boost could have
  used 0.7 kWh of it* (capped at what the house or tank stores at 1 K).

## [1.21.1] - 2026-12-13

### Fixed

- Control tab: a second Solar boost automation (#641) counts as a conflict
  (only one copy may write), the same table as the integration.

## [1.21.0] - 2026-12-12

### Added

- Curve tab (#660): the advised two-point heating curve (teal line, flat
  outside its two points), the unit's own curve when the P1/P2 bridge
  reads it (grey dashed) and one square per finalised day coloured by the
  room (too cool, OK, too warm). Below the chart the two advised water
  temperatures in large type with their field settings ([1-00]..[1-03])
  and how sure each point is, and one line with both curves; until there
  are 14 heating days in 3 outdoor bands it says how many days it has.
  EN / NL / FR / IT.
- Control tab (#646 §1): the values blueprints hold away from their normal
  setting, at the top: which setting, the value and its normal one, which
  automation, since when and when it is put back at the latest. **Release
  all** (an administrator) calls `daikin_cycle_ml.release_control` and
  says what was and was not put back. **Last releases** lists the last
  restores with their reason (by hand, automation off or removed, maximum
  hold time, automation silent, data stale, Home Assistant stopped) and
  marks a failed one orange. EN / NL / FR / IT.
- Control tab (#646 §2 + §3): **Write budget**, per connection to the heat
  pump (Daikin Onecta, P1/P2) the writes used in 24 h, what is left, how
  many are kept for the fail-safe release and each blueprint's share
  (orange when spent), and when the oldest write leaves the window. A
  blueprint that may not write says why in its row: *Held back: Learning
  guard comes first (higher priority)*, its share used, or the reserve,
  and from when it writes again (with the weekday when that is not today).
  With Onecta's *Rate limit remaining day* sensor enabled, the budget
  shows the account's calls left today, and a blueprint held back because
  the account runs low says so.
- Control tab (#646 §4 + §5): under every blueprint what it still needs,
  with where to set it (*Ready 2 of 4. Missing: a room temperature sensor
  (Configure → Sensors)*), and its backtest on your last 30 days: *would
  have saved 11.66 kWh (2.1 %), 3.4 writes a day, room below target for
  200 h (estimate)*, or why there is none.
- Control tab (#653): under every blueprint that writes to the heat pump,
  whether it may act: *Act and Ask run as Advise until everything above
  is set, it has advised for 14 days (5 so far), one of its advices is
  scored*, or *Act and Ask: allowed* (green).
- Control tab (#659): a warning when the room temperature is an average of
  several rooms while the target is one room's setpoint, with what to
  change.

## [1.20.0] - 2026-12-12

### Added

- A savings badge next to *Controlled by* in the header bar (#639): for
  example *📉 −8 % energy this month · COP +0.3*, against your own
  frozen baseline at the same weather. Shown only when the month (or else
  the season) is measured with medium or high confidence; orange when the
  heat pump used more. Tap it for the `savings` sensor; the Reports card's
  Savings tab has the details. EN / NL / FR / IT.
- Control tab: under every blueprint what it gained since it started
  controlling (#639 PR3), from the control ledger of the `savings` sensor:
  *Since 28 Nov: 4.4 kWh saved (€1.32) over 7 days judged (low
  confidence)*, or *more used* when it cost energy; in its first 48 h
  *Gain: measured after the first 48 h of control*. EN / NL / FR / IT.

## [1.19.0] - 2026-12-12

### Added

- Control tab, Advice: **Apply** for a blueprint in Ask mode
  ([#645](https://github.com/elRadix/daikin_cycle_ml/issues/645),
  `daikin_cycle_ml.approve_advice`, an administrator); an approved advice
  shows *Approved: the blueprint applies it on its next run* instead of
  the buttons. *now* as the best time is shown in the card's language.

## [1.18.0] - 2026-12-12

### Added

- Control tab, **Advice** ([#645](https://github.com/elRadix/daikin_cycle_ml/issues/645)):
  what each blueprint in Advise mode would do, with the best time, the
  saving (kWh and money) or what is lost, the confidence and why, the
  expected effect on the room and until when it applies; *no advice now*
  with the reason for the others. A line with this week's score (advice,
  followed, dismissed, right of scored, saved, missed). **Dismiss** (an
  administrator, `daikin_cycle_ml.dismiss_advice`) and **Open the
  automation**. EN / NL / FR / IT, dark mode.

## [1.17.0] - 2026-12-12

### Fixed

- **Change the heating curve** works with a `number` entity, such as the
  leaving water offset of Daikin Onecta 6.2+, and with an `input_number`.
  It uses their state and min / max / step and calls `set_value`. The
  editor offers climate, number and input_number entities (#661).
- No low-ΔT or high-flow verdict when the flow for the target ΔT is at or
  below `min_flow`: the pump cannot go slower, so the unit cannot reach the
  target ΔT (#665).
- Control tab: room start / stop and the comfort trim no longer conflict
  (#663).
- Control tab: on room thermostat control ([C-07]=2) the comfort trim is
  marked *Less effect here* instead of *Not for this unit*, because the
  trim writes the offset there (#666). The Control log shows *kept off*
  when start / stop leaves heating off that a person turned off (#662).

## [1.16.0] - 2026-12-06

### Added

- Control tab: on a unit with room thermostat control ([C-07]=2, for
  example a Madoka as room thermostat) or a fixed water temperature (no
  heating curve), a warning says the comfort trim cannot work and what to
  change at the unit. **Add a blueprint** then recommends Room start/stop
  first and marks the comfort trim *Not for this unit* (#629).

## [1.15.0] - 2026-12-06

### Added

- Control tab: per blueprint row whether it uses the house settings
  (and how many steps wider after it kept reversing itself) or its own
  values, with **Sync house settings**: a confirmation lists each value
  (now → house) and **Write** saves them into the automation (#625).
  YAML automations show the difference without a button.
- **Blueprint updates**: the installed official blueprints against the
  versions of this release; **Update to X.Y.Z** imports the file of the
  release tag, checks its version and saves it over the old one. Only an
  administrator sees the list (#625).
- Control screenshot and thumbnail show the house settings badge,
  **Sync house settings** and **Blueprint updates** (same filenames).

## [1.14.0] - 2026-12-06

### Changed

- The water against its target is judged on the last hour of settled
  heating, never on one reading (#623). Settled leaves out the first 30
  minutes of a run, 20 minutes after a defrost, hot water and the backup
  heater; until 30 minutes are in, the card says *Collecting* with the
  minutes it has. Below its target at part speed reads *Holds back*
  (capacity left), only near the compressor's top speed *below its
  target*.
- The room is judged on its mean over the last hour (30 minutes at
  least) for comfort and the advice.
- Backup heater while the water warms up or the hour is collecting:
  *helps while warming up*, no longer *must take over*.
- A room sensor or thermostat set on the card (`room_entity`) is judged
  on its own last hour (its history is loaded with the card's).
- *Do not raise the curve* gives the reason that fits: the unit is short,
  the water is still on its way, or the water is already above its target.
- Water far above its target with a cold room no longer says *a lower
  curve helps*: the heat does not get from the water into the room.

### Added

- Advice *The heat does not reach the room*: a cold room while the water
  stays far above its target (valves, thermostatic heads, flow, air, the
  room sensor's place); never a warmer curve.
- Advice *Still warming up*: a cold room while the water is on its way;
  the Curve tab says to wait instead of *raise*.
- Texts for the new states in English, Dutch, French and Italian
  (`dcm-efficiency-dyntext.js`). The full catalogue:
  [docs/ADVICE.md](../../../docs/ADVICE.md).

## [1.13.0] - 2026-12-06

### Changed

- Shorter, summary first (#617). Sections other than the main graphs are
  rows that open and close, each with a one-line summary and a coloured
  dot; rows that need attention open by themselves, and the card
  remembers what you open (per browser). Help starts closed. The tabs sit
  on one row that scrolls on a phone.
- Live: every graph stays open. New time ranges 6 h and 12 h (30 m, 3 h,
  6 h, 12 h, 24 h). Under each graph a table gives now / min / avg / max
  of every line over the chosen range (time-weighted mean).
- Curve: the graph is unchanged; below it the advice, the four tiles, then
  rows for the last 24 hours, efficiency now (Carnot, heat balance,
  defrosts) and the datasheet with the fitted formula.
- Control: "Active now" first (each running blueprint with its verdict and
  last action), then the forecast trim with the advised offset in large
  figures and its reasons as bars, then the log, all blueprints, the
  settings, and "Add a blueprint" at the bottom.

### Added

- Control: a log of the last 10 actions, by a blueprint, by hand or from
  outside Home Assistant, with what changed and why.
- Control: every blueprint links to its manual, and a running automation
  opens in Home Assistant's editor to change its settings.
- New screenshots and tab tours (English, Italian) of the new layout, same
  filenames.

### Fixed

- Control: a forecast reason that rounds to 0.0 K is no longer listed
  ("Sun −0.0 K").

## [1.12.1] - 2026-12-06

### Fixed

- No room setpoint (#613): the Advice tab now says where to set it
  (Configure → Device → Sensors → Room setpoint: a thermostat's target, an
  input_number or a number) and that a room temperature sensor is not the
  setpoint. The hint about the card's `room_entity` shows only when the
  room temperature itself is missing. A setpoint taken from the home
  profile says so. Needs the integration's
  `thermal_power_live.room_setpoint_source`.

## [1.12.0] - 2026-12-06

### Added

- Control tab: **Add a blueprint** (#611). Each official blueprint with
  what it does, what it needs and an **Add to Home Assistant** button
  (Home Assistant's blueprint import link), the three steps to create an
  automation from it, and links to your blueprints and the guide. Without
  any blueprint, all five are shown first with *Start here* on the comfort
  trim; with blueprints in use, the ones not used yet follow under *More
  blueprints*. EN / NL / FR / IT.

### Changed

- Advice: while a blueprint steers the water temperature (comfort trim,
  curve sync), a warm or cool room is its job (#611). The main advice says
  *Room warm: <name> corrects it*, leaves the heating curve alone and links
  the Control tab, instead of *Lower the heating curve by 2 °C*; the curve
  change by hand comes back only when the trim has sat at its limit for a
  day. The integration's own "lower" / "raise" shows as *points the same
  way: the trim takes the water there step by step*.
- Advice: a room off its setpoint while the integration (with its own room
  sensor) keeps the curve says *wait: if the room stays this warm for a
  day, lower the curve by 1 °C* (*The room is warmer than its setpoint*)
  instead of a 2 °C step next to *Keep the curve* (#611).

## [1.11.1] - 2026-12-05

### Fixed

- The backup heater during a defrost and the 15 minutes the water needs
  to recover no longer gives *Backup heater in use* or a backup-heater
  warning (#596): the unit protects the water, nothing to act on. Today
  says *Good: N defrosts … The backup heater ran X min during them to keep
  the water warm: normal, nothing to do*; only backup-heater time outside
  the defrosts is flagged, and says so. Live shows *Defrost* while the
  water recovers. Needs the integration's `runtime_buh_today` attributes
  `defrost_s` / `outside_defrost_s` (older versions: all of it counts).
- Control tab: the forecast trim advice is a change from the water
  temperature now; *Following* says the trim steps the way it points,
  never against a room that is too cold or too warm (blueprint 1.2.1).

## [1.11.0] - 2026-12-05

### Added

- **Control** tab, **Forecast trim advice** (#596): **Let the trim follow
  it** sets the advice to *follow*: the comfort trim blueprint (1.2.0)
  steps towards it. The section then says so and counts over 7 days the
  trim steps that followed the advice; **Advice only** goes back to shadow
  mode. EN / NL / FR / IT.

## [1.10.0] - 2026-12-05

### Added

- **Control** tab: **Forecast trim advice** (#596), opt-in with **Turn on
  (advice only)** (`daikin_cycle_ml.set_card_settings`, an administrator;
  also in ⚙ Setup). Once on: the water offset that suits the coming hours
  (weather forecast, sun, measured heat loss), what drives it (*Sun*,
  *Colder ahead*, *Milder ahead*, *Room off target*), its confidence, why
  there is no advice yet, and over 7 days how many comfort-trim steps went
  the way of the advice. Shadow mode: nothing follows it yet. EN / NL / FR /
  IT.

## [1.9.0] - 2026-12-05

### Added

- **Control** tab (#574): who controls the heat pump (you, blueprints,
  another app or automation, or blueprints + changes by hand), every
  automation that uses a Daikin Cycle ML blueprint with its verdict
  (good / stabilizing / watch / act / paused / off) and the reason, its
  last change and an on / off switch (`daikin_cycle_ml.set_blueprint_active`).
  Turning on a blueprint that steers the same thing as others asks first,
  then turns those off; **Give it control** hands control to a paused one.
  Below: changes by hand or from outside in the last 24 h and the blueprint
  settings that suit your house. The tab's dot follows the blueprints'
  verdict. `default_tab` and `tabs` accept `control`. EN / NL / FR / IT.
- A badge next to **⚙ Setup** says who controls the heat pump once a
  blueprint is used; it opens the Control tab.

### Changed

- **Advice** tab: while a blueprint steers the water temperature (comfort
  trim or heating-curve sync), the − / + buttons make way for a note to
  change the blueprint's settings instead.

## [1.8.1] - 2026-12-05

### Fixed

- Diagnostics **Download** (#572): the file is named
  `daikin_cycle_ml_diagnostics_<date>_<time>.json` (for example
  `..._2026-12-05_1430.json`). In the Home Assistant Android app it was
  saved under a random name; the app now gets the file with this name.

## [1.8.0] - 2026-12-05

### Added

- **Setup** tab (#588): versions, the status of every input the card
  needs with what to do when one is missing, the rules and numbers it
  judges by, its own Configure settings (an administrator can save them),
  links to the docs, a prefilled bug report and the diagnostics buttons
  (moved here from the bottom of the card). EN / NL / FR / IT.

## [1.7.2] - 2026-12-05

### Added

- **Today** tab, below the expected tiles: a note when no weather forecast is set up (#585). Without one
  the rest of today and tomorrow are forecast from today's weather, which
  is 20-25 % off in a warming or cooling week. The note names a free source
  (Open-Meteo Enhanced: no account, no API key) and where to choose it
  (Configure → Home profile → Weather forecast). A weather entity that could
  not be read gets its own note. EN / NL / FR / IT.

## [1.7.1] - 2026-12-05

### Fixed

- **COP against the datasheet** (#569): a COP below the datasheet is shown
  but no longer judged "well below" when its electricity is ESPAltherma's
  estimate (no power meter: current × 230 V × power factor 1 + 100 W, often
  10-40 % above the real draw at low load) or when the unit runs below
  30 % of its rated output. The text says why and what helps.
- The datasheet reference drops by the defrost dip around 0-6 °C when the
  datasheet has no A2 point (9 % at +2 °C, tapering to 0 at -7 and +7 °C)
  and, above the highest published water temperature, is carried down with
  Carnot: the same reference as the integration's *COP vs datasheet* sensor.

## [1.7.0] - 2026-11-29

### Added

- **Today** tab (#547): *Expected so far* against the electricity used
  (the difference in %, orange above, green below), *Expected today* with
  the forecast's confidence and *Tomorrow* with its COP, from the Heat
  forecast sensor.

## [1.6.0] - 2026-11-29

### Added

- **Italian** (`language: it`, or Home Assistant in Italian), contributed
  by a user (#543). The visual editor offers *Italiano*; the card finds its
  entities when their IDs were created in Italian; the diagnostics
  download speaks Italian too.
- Italian verdict lines on every tab and the main advice on Advice (the
  first Italian texts left them blank or in English).

## [1.5.1] - 2026-11-29

### Fixed

- Home Assistant 2026.8+ device registry: the card finds its heat pump's
  configuration entry through the device's `config_entry_id` first, the old
  `config_entries` list only as a fallback. The list is removed in Home
  Assistant 2027.8 and child devices never have it; the diagnostics
  download and the services the card calls keep working.

## [1.5.0] - 2026-11-29

### Added

- **Main advice** on top of Advice: one diagnosis over all checks instead
  of a flat list. It names the cause and the one action, with the checks
  behind it under *Because* (each linked to its tab); other findings follow
  under *Also*. Rules: measurement doubt (COP above what the unit can
  deliver, Carnot share too high, heat balance far off) comes first and
  holds the COP checks; then too little flow, the heat pump cannot keep up,
  raise / lower the curve, too many starts, flow higher / lower than
  needed, defrosts, backup heater (and *the heat pump alone does not reach
  its target*), target higher than needed, efficiency below the datasheet,
  water above the target, curve settings. The badge count still matches
  the list: every check appears once.
- **Heating-curve advice** on the Curve tab: the shape of your curve (end
  at −10 °C against the backup-heater zone and the maximum, a fixed water
  temperature, a curve that rises with the outdoor temperature), outdoor
  bands that ran well away from the curve, which end to move in the
  current weather (mild end, cold end or the whole curve) in the direction
  of the main advice, and why a curve change does not show while the unit
  lags its target.

### Fixed

- No contradictions between the advice blocks: "raise" and "lower" never
  show together; under *The heat pump cannot keep up* the room check
  states the fact instead of "the curve is probably too low", and the
  integration's own curve advice is marked *on hold* (no apply button)
  while the main advice says a curve change will not help or the
  measurement is in doubt. The main advice uses the integration's step
  when it points the same way, so Advice and Curve give the same number.
- Backup heater earlier today no longer counts as "cannot keep up now".

## [1.4.0] - 2026-11-22

### Added

- **Diagnostics for a bug report** at the bottom of the card: *Download*
  saves `daikin_cycle_ml_diagnostics.json`, *Copy* puts it on the
  clipboard to paste into an issue. It is the same file as Home Assistant's
  "Download diagnostics" for the heat pump this card shows, without the list
  of every other custom integration Home Assistant adds. Needs an
  administrator account (as Home Assistant's own download).

## [1.3.1] - 2026-11-22

### Fixed

- With several heat pumps on one Home Assistant (one Daikin Cycle ML
  entry each) and no `device_id` in the card, each sensor was looked up on
  its own, so one card could mix two heat pumps. All sensors now come from
  one heat pump (the first one found); `device_id` picks another.
- The defrost / backup-heater verdict said "Good: no defrost and no backup
  heater today" when there was no data for today at all (sensors still
  unknown, or not found); it now says there is no data yet.

## [1.3.0] - 2026-11-22

### Added

- `climate_entity`: your Daikin climate entity of the leaving water or its
  offset. The Advice tab shows it with − / + one step and **Apply the
  advice**; without it the tab asks for it (#491).
- `room_entity`: a room sensor or room thermostat (temperature and
  setpoint) for the comfort check and the advice; the Advice tab asks for
  a room when there is none (#491).
- Curve tab: every dot has a pop-up in the chart, next to the dot, that
  explains it. The live dot's pop-up is open from the start (water, heat,
  COP and the distance to the fitted curve). The last 48 h are drawn as
  rings, one per hour, newest darkest, with a key line under the legend
  (#491).

### Fixed

- The page no longer jumps back to the top when a sensor updates: the
  card updates only what changed instead of drawing itself again from
  scratch, so the scroll position, the focus and the open view stay
  (#488).
- "Raise the curve: the room stays below its setpoint" next to
  "Comfortable: room 22.5 ° for 22 °": the advice never contradicts the
  comfort check any more, and its tiles show the advised value only when
  the advice is to change (#491).
- The target ΔT stayed at 5 K although the integration was set up with
  a good dT threshold of 4 K (underfloor heating): without the card option
  `target_dt` the card now uses the integration's setting (#492).
- Advanced: liquid − leaving water below −3 K fell off the chart; the
  axis follows the values with round steps, and a negative difference
  reads "below the leaving water" (#491).
- Curve legend: dots for the points, lines for the lines, and every point
  colour listed (COP ≥ 5, 3.5–5, below 3.5, no COP) (#491).

## [1.2.0] - 2026-11-21

### Added

- **What needs attention** at the top of Advice: every check of every tab
  that is ⚠️ or ⛔, worst first, each with its explanation and a link to
  the tab with the graph (#475).
- Dots on the tabs that have something needing attention.

### Fixed

- The header badge said "⛔ Act" while Advice only showed "Keep the
  curve": the badge took checks of other tabs that no tab listed. The
  badge, the tab dots and the list now come from one list; the badge
  shows the count and opens Advice (#475).
- Tiles in two columns on a phone-width card (no "EXPECTE D" breaks).
- Backup-heater text rewritten in EN / NL / FR: it gives 1 kWh of heat per
  kWh, the heat pump 3 to 5, and the usual causes (the Dutch text was not
  correct Dutch).

## [1.1.0] - 2026-11-21

### Added

- Card option **Target ΔT** (`target_dt`, 2-15 K, default 5): the ΔT your
  installer set. The flow graph's target line, the verdicts (low below
  60 % of it, high above it + 3 K) and the help use it. A 3 K
  installation was flagged against a fixed 5 K before (#466)
- Units above the graph axes (°C, rps / W, l/min / ΔT K) and a legend
  entry for every line of the flow graph, with the side of its axis

### Fixed

- On a wide desktop card the graphs were scaled up about 3x, with very
  thick lines and large text. They are now drawn at the card's own width
  and redraw when the card resizes (#466)
- When the history starts inside the chosen time range, the time axis
  starts there instead of squeezing the data against the right edge

## [1.0.1] - 2026-11-21

### Fixed

- COP against the datasheet outside the datasheet points (for example a
  model with A7 values only, at 3 °C outdoor): the nearest point is now
  scaled with the Carnot ratio instead of reused as is, which judged the
  COP too harshly in cold weather (#435 diagnostics)

## [1.0.0] - 2026-11-21

### Added

- First release of `custom:daikin-efficiency-card`, served by the
  integration (no HACS frontend cards needed). Merges the LWT
  fine-tuning, COP & energy and heating-curve YAML cards.
- Live hero: COP (10-min mean), electrical power, heat output and an
  overall status.
- Tabs: Live (setpoint tracker, water, compressor, flow / ΔT, comfort
  and advanced refrigerant graphs with a 30 min / 3 h / 24 h range),
  Today, Efficiency, Curve (heating curve, 24 h backup heater / defrost
  strip, Carnot efficiency, heat balance, defrost, specifications) and
  Advice.
- Every graph and tab has a verdict (good / watch / act / info) on the
  current state, within the datasheet limits of the configured model,
  and a help section that explains the graphs with those limits.
- English, Dutch and French; light and dark theme; visual editor.
