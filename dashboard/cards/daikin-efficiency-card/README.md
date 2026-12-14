# Efficiency — native card

A native card of **Daikin Cycle ML**:
`type: custom:daikin-efficiency-card`. It merges the
[LWT fine-tuning](../lwt-fine-tuning/README.md),
[COP & energy](../cop-energy/README.md) and
[heating curve](../heating-curve/README.md) YAML cards into one card with
a live hero and six tabs (the sixth, **Control**, shows who controls the heat
pump and how the [blueprints](../../../docs/BLUEPRINTS.md) are doing). **Every graph and every tab tells you whether
the current state is good, worth watching or needs action**, judged
within the datasheet limits of your model. The integration serves the
card itself: nothing to install, no YAML to paste.

**[Installation](#installation)** · **[Options](#options)** · **[Tabs](#tabs)** · **[How the verdicts work](#how-the-verdicts-work)** · **[Data](#where-the-data-comes-from)** · **[Troubleshooting](#troubleshooting)**

[CHANGELOG](CHANGELOG.md) · [All cards](../../README.md)

| English | Italiano |
|---|---|
| ![Tab tour](tabs.gif) | ![Giro delle schede](tabs-it.gif) |

| Live | Today | Efficiency | Curve | Advice | Control | Dark |
|---|---|---|---|---|---|---|
| [![Live](preview.png)](screenshot-live.png) | [![Today](thumb-today.png)](screenshot-today.png) | [![Efficiency](thumb-eff.png)](screenshot-eff.png) | [![Curve](thumb-curve.png)](screenshot-curve.png) | [![Advice](thumb-advice.png)](screenshot-advice.png) | [![Control](thumb-control.png)](screenshot-control.png) | [![Dark](thumb-dark-live.png)](screenshot-dark-live.png) |

Full tabs:

![Live tab](screenshot-live.png)
![Today tab](screenshot-today.png)
![Efficiency tab](screenshot-eff.png)
![Curve tab](screenshot-curve.png)
![Advice tab](screenshot-advice.png)
![Control tab showing the LWT Comfort Trim read-only heat estimate](screenshot-control.png)

**LWT Comfort Trim heat estimate (beta)** · In **Control → Active now**, a
recent trim target change observed by Home Assistant can show an estimated
range of heat reaching the room. The screenshot uses demo data. The range is
modeled, not a room heat measurement or proof that the trim caused the heat.
If the evidence is missing, stale or ambiguous, the line is hidden. It does
not change trim settings, approve an action, or trigger a write
([#825](https://github.com/elRadix/daikin_cycle_ml/pull/825)).

---

## Requirements

- **daikin_cycle_ml** with this card (next release after v1.26.1).
- No frontend cards from the Marketplace (no button-card, card-mod, apexcharts).
- The recorder (on by default) for the graph history. Without it the
  graphs start empty and fill while the page is open.

---

## Installation

1. Update Daikin Cycle ML (Settings → Marketplace) and restart Home Assistant.
2. Refresh the browser once (`Ctrl`+`Shift`+`R`; in the app: pull down).
3. **Edit dashboard → + Add card**, search **Daikin Cycle ML · Efficiency**.
4. Pick the options in the visual editor (all optional) and **Save**.

Or in YAML:

    type: custom:daikin-efficiency-card

The graphs show history from the moment the integration is updated: the
live temperatures are new attributes, so the first day fills up as data
arrives.

---

## Options

| Option | Default | Values | Effect |
|---|---|---|---|
| `device_id` | first found | a Daikin Cycle ML device | Which heat pump, when you have more than one |
| `title` | Efficiency | text | Header title (the model is added) |
| `default_tab` | `live` | `live`, `today`, `eff`, `curve`, `advice`, `control` | Tab shown first |
| `range` | `3h` | `30m`, `3h`, `6h`, `12h`, `24h` | Time range of the Live graphs (switch in the card too) |
| `tabs` | all | list of tabs | Tabs to show, in this order |
| `language` | auto | `en`, `nl`, `fr`, `it` | Card language; auto = Home Assistant language, then the integration language |
| `show_help` | `true` | `true`, `false` | Help section at the bottom of each tab |
| `min_flow` | none | l/min | Minimum water flow of your unit, from its installation manual. Shown as a line in the flow graph; a flow below it is flagged |
| `target_dt` | the integration's **Good dT threshold**, else 5 | K | Target ΔT of your installation (leaving minus return water), as your installer set it; 2 to 15. The flow graph's target line and the verdicts use it: below 60 % of it is "much water for little heat", above it + 3 K "too little flow" |
| `climate_entity` | none | a `climate`, `number` or `input_number` entity | Your Daikin entity of the leaving water temperature or its offset (for example from the Daikin Onecta integration; Onecta 6.2+ has a `number` entity for the offset, [#661](https://github.com/elRadix/daikin_cycle_ml/issues/661)). The Advice tab then shows its value with − / + one step and, when the advice says so, **Apply the advice** (for example +2 °C). Without it the Advice tab asks for it (#491) |
| `room_entity` | none | a `sensor` or `climate` entity | Your room sensor or room thermostat. A sensor gives the room temperature; a thermostat also gives the room setpoint. The comfort check and the advice then follow your room; without a room the Advice tab asks for it (#491) |

Example with both:

    type: custom:daikin-efficiency-card
    climate_entity: climate.altherma_leaving_water_offset
    room_entity: climate.living_room

### Language and theme

English, Dutch, French and Italian; numbers follow the language (`5,3`). Colours
come from the Home Assistant theme, dark included:

| Dark · Live | Dark · Curve | Dutch | French |
|---|---|---|---|
| ![Dark, Live](screenshot-dark-live.png) | ![Dark, Curve](screenshot-dark-curve.png) | ![Nederlands](screenshot-nl-live.png) | ![Français](screenshot-fr-curve.png) |

---

## Tabs

**Layout** (1.13.0, [#617](https://github.com/elRadix/daikin_cycle_ml/issues/617)): each tab starts with its status and graphs; the
details sit in rows that open and close, each with a one-line summary and
a coloured dot. Rows that need attention open by themselves; what you open
or close is remembered in this browser. Help starts closed.

**Time frames** (1.14.0, [#623](https://github.com/elRadix/daikin_cycle_ml/issues/623)): the water against its target is judged on
the last hour of settled heating (30 minutes at least), the room on its
mean over the last hour. Until then the card says *Collecting*. Every
situation and its advice: [advice catalogue](../../../docs/ADVICE.md).

**Hero** (always on top): running state and mode, COP as a 10-minute
mean, electrical power → heat output, and the overall status (the worst
verdict of the live graphs and today).

| Tab | Content |
|---|---|
| **Live** | Setpoint tracker (target, 10-min water mean, difference, compressor speed); graphs with a 30 min / 3 h / 6 h / 12 h / 24 h switch, each with a table of **now / min / avg / max** per line over that range (the mean is time-weighted): **water temperatures** (leaving, return, target with ±1 K band; defrost, hot water and backup-heater bands), **compressor** (rps, power, start ▲ / stop ▲ markers), **flow and ΔT** (design 5 K, your minimum flow), **comfort · 24 h** (room, room setpoint, outdoor); advanced: refrigerant liquid (R3T) − leaving water |
| **Today** | COP, electricity, heat, run time, starts, cycles, defrosts, backup heater, duty cycle; **expected so far** against the electricity used, **expected today** (with the forecast's confidence) and **tomorrow** with its COP (Heat forecast sensor). Without a weather forecast the tab asks for one (free: [Open-Meteo Enhanced](https://github.com/sayurin/open_meteo_local)); per mode; COP per hour (24 h) |
| **Efficiency** | COP over 24 h / week / month against the nominal COP; per mode; COP at A7/W35 against the datasheet; season SPF against the datasheet SCOP at 35 °C and 55 °C; COP drop at the same weather and the 30-day trend |
| **Curve** | The heating curve: best measured water temperature per outdoor band (colour = COP: dark green ≥ 5, light green 3.5–5, amber below 3.5, grey without COP), the fitted curve, the last 48 h (rings, one per hour of heating, newest darkest), now. The live dot's pop-up is open in the chart (water, heat, COP and how far it is from the fitted curve); tap any dot, rings included, for its own pop-up next to it, ✕ closes; defrost zone, backup-heater, maximum and minimum lines; **heating-curve advice** (curve shape, bands away from the curve, which end to move now, in the direction of the main advice); the **advised two-point curve** (1.21.0, [#660](https://github.com/elRadix/daikin_cycle_ml/issues/660): advised line, the unit's own curve when the P1/P2 bridge reads it, one square per day coloured by the room, the two water temperatures in large type with their field settings [1-00]..[1-03] and confidence); 24 h backup-heater and defrost strip; Carnot efficiency, heat balance, defrost today; specifications of your model; tiles |
| **Advice** | **Main advice**: one diagnosis with its cause, the one action and the checks behind it (*Because*, each with a link to its tab), then *Also* for the rest; then the heating-curve advice in plain words, target now → advised, expected COP gain, confidence; **Change the heating curve** with your `climate_entity` (− / +, apply the advice); comfort guard, tracker, when the advice changes and how to change the curve. The advice never contradicts the comfort check: no warmer curve for a room that is warm enough, no cooler curve for a room that is cold. The comfort guard compares the room with the room setpoint: the integration's *Room setpoint* option (Configure → Device → Sensors), else the Daikin RT setpoint, else the home profile's indoor temperature; without one the tab says where to set it ([#613](https://github.com/elRadix/daikin_cycle_ml/issues/613)) |
| **Control** | Who controls the heat pump (**you**, **blueprints**, **another app or automation** or **blueprints + changes by hand**) and the overall verdict of the blueprints. **Held values** (1.21.0, [#646](https://github.com/elRadix/daikin_cycle_ml/issues/646)): every value a blueprint holds away from its normal setting, with since when and when it is put back at the latest, a **Release all** button (an administrator) and the **Last releases** with their reason; **Write budget**: per connection (Daikin Onecta, P1/P2) the writes used in 24 h, what is left, the reserve for the fail-safe release and each blueprint's share, and in a blueprint's row why it is held back (a higher-priority blueprint, its share used, the reserve) and from when it writes again; **Season** (1.24.0, [#646](https://github.com/elRadix/daikin_cycle_ml/issues/646) §8): in summer (*hot water only*, until a day is colder than the heating limit) or while the heat pump cools, a ☀️ / ❄️ note on top, the space-heating blueprints read *Paused for the summer* or *Paused while the heat pump cools*, and the values they held show under **Last releases** as *summer or cooling started*; under every blueprint what it still needs (readiness, with where to set it) and its **backtest** on your last 30 days (kWh and % it would have saved, writes a day, hours below the room target; an estimate), and whether it may act yet (Act and Ask run as Advise until the checklist is complete, the backtest has a figure and it advised 14 days with a scored advice, [#653](https://github.com/elRadix/daikin_cycle_ml/issues/653)); a warning when the room temperature averages several rooms while the target is one room's setpoint ([#659](https://github.com/elRadix/daikin_cycle_ml/issues/659)). Every automation that uses a Daikin Cycle ML blueprint, with its verdict (*Good*, *Stabilizing*, *Watch*, *Act*, *Paused*, *Off*) and why (for example *The offset went up and down 3 times in 48 h: raise the cooldown*), its last change, what it gained since it started controlling (1.20.0, [#639](https://github.com/elRadix/daikin_cycle_ml/issues/639): *Since 28 Nov: 4.4 kWh saved (€1.32) over 7 days judged*, from the control ledger; *measured after the first 48 h* while it stabilizes), and a switch: **Turn on** / **Turn off**, and **Give it control** for one that is paused because another blueprint steers the same thing. Turning one on that would fight others first asks, then turns those off. **Active now** comes first: only the blueprints that steer something, each with **Change its settings** (opens its automation in Home Assistant; YAML automations say where to change them) and its **Manual**. **Advice** (1.18.0, [#645](https://github.com/elRadix/daikin_cycle_ml/issues/645)): what each blueprint in Advise mode would do (it writes nothing), with the best time, the saving or what is lost, the confidence and why, and this week's score (advice, followed, dismissed, right, saved, missed); **Dismiss** (an administrator) and **Open the automation**; for a blueprint in Ask mode also **Apply** (1.19.0): it then does exactly that step, and the advice reads *Approved* until it has. Then the forecast trim advice in one big number with a bar per reason. Below, as rows that open and close: the **Log** of the last 10 changes, newest first (what a blueprint did, or a change by hand or from outside, orange when a blueprint controls that setting), **All blueprints**, and the settings that suit your house (cooldown, deadband, offset and water range, hysteresis, minimum on / off time, frost guard, turnover). The tab's dot turns orange or red with the blueprints' verdict. While a blueprint steers the water temperature, the Advice tab says so instead of offering − / +, and a warm or cool room in the main advice reads *Room warm: <blueprint> corrects it* (no curve change by hand until the trim sits at its limit for a day). **Add a blueprint** sits at the bottom, just above Help ([#611](https://github.com/elRadix/daikin_cycle_ml/issues/611)): every official blueprint with what it does, what it needs and an **Add to Home Assistant** button (the import link), then the steps to create an automation from it; new users see all seven first (*Start here*: comfort trim; Smart hot water and Solar boost since 1.22.0), others the ones they do not use yet. Without the Solar boost blueprint a ☀ note under it says what yesterday's exported solar could have done ([#641](https://github.com/elRadix/daikin_cycle_ml/issues/641): the export, the grid import of the heat pump and the kWh a boost could have stored, at most what the house or tank holds at 1 K). **Forecast trim advice** (opt-in, **Turn on (advice only)**, [#596](https://github.com/elRadix/daikin_cycle_ml/issues/596)): the water offset that suits the coming hours (weather forecast, sun, measured heat loss) with what drives it and its confidence, and how many comfort-trim steps went its way over 7 days (shadow mode); **Let the trim follow it** makes the comfort trim blueprint (1.2.0) step towards it, **Advice only** goes back. **House settings** (1.15.0, [#625](https://github.com/elRadix/daikin_cycle_ml/issues/625)): each blueprint row says 🏠 *Uses the house settings* (and how many steps wider after it hunted) or *Own settings: N differ*, with **Sync house settings** (confirm the listed changes; an administrator). **Blueprint updates** compares the installed official blueprints with this release and offers **Update to X.Y.Z** (imports the release file, checks its version, saves it; the automations keep their settings). **Unit check** (1.16.0, [#629](https://github.com/elRadix/daikin_cycle_ml/issues/629)): on room thermostat control or a fixed water temperature (read from Onecta or the P1/P2 bridge) a warning says the comfort trim cannot work and what to change at the unit, and **Add a blueprint** recommends Room start/stop |

---

## How the verdicts work

Each graph has a line under it: ✅ good, ⚠️ watch, ⛔ act, ℹ️ info (not
judged now, with the reason). The help section repeats the current
verdicts of the tab and explains the graphs with the numbers of **your**
model (datasheet in `sensor.daikin_cycle_ml_hp_specs`).

**One list of actions, one main advice.** The badge in the header (for
example "⛔ Act · 2"), the dots on the tabs and the list at the top of
Advice come from the same checks: every check that needs attention on any
tab, each once. Tap the badge to open that list; tap "See …" next to an
item to open the tab with its graph. When nothing needs attention, the
list says so and the badge shows ✅ Good or ℹ️ Info.

The list is headed by the **main advice** (1.5.0): rules combine the
checks into one cause and one action, for example *COP low + water hotter
than needed + room above its setpoint* = **lower the curve**. The checks
behind it are listed under *Because*; the other findings under *Also*.
The order: a measurement doubt first (fix the data before acting on it),
then the worst level, then comfort before efficiency. Rules that would
contradict each other never fire together: no warmer curve for a warm
room, no cooler curve for a cold room, and when the heat pump cannot keep
up a warmer curve is not advised at all.

| Graph | Good | Watch / act |
|---|---|---|
| Tracker | 10-min water mean within ±1 K of the target | 1–2 K off: watch; more than 2 K: act. Not judged during defrost, hot water, the first 10 min of a run, or when heating is off above the "heating off" temperature |
| Water | ΔT 3–8 K (Daikin design about 5 K), water within the unit limits | ΔT below 3 K or above 8 K; water above the backup-heater temperature; above the maximum: act |
| Compressor | Running without frequent starts | 3 starts in the last hour: watch; 4 or more, or the short-cycling sensors: act |
| Flow | Flow fits the heat (ΔT between 60 % of your `target_dt` and target + 3 K; 3–8 K at the default 5 K) | No flow while running, or below your `min_flow`: act |
| Comfort | Room within ±0.5 K of its setpoint | 0.5–1 K below: watch; 1 K or more below: act; more than 1 K above: watch (the curve can go down) |
| COP | At least 90 % of the datasheet at the current outdoor and water temperature | 75–90 %: watch; below 75 %: act; above 140 %: check the meter. Not judged (info) without a power meter (ESPAltherma's estimate) or below 30 % of the rated output (#569) |
| Refrigerant (advanced) | Liquid up to 6 K above the leaving water | More: watch (low flow or air) |
| Today | COP at least 90 % of the datasheet at today's mean | Defrost above 10 % of the run time: watch, above 20 %: act; any backup-heater minutes: watch; runs averaging under 30 min: watch |
| Efficiency | On spec at A7/W35; SPF at least 90 % of SCOP 35 °C | Below spec by up to 20 %: watch, more: act; SPF between SCOP 55 °C and 35 °C: watch, below: act; COP drop warning / critical |
| Curve | Falling curve that stays below the backup-heater temperature at −10 °C; water now within 1.5 K of the fitted curve | Flat or rising curve; curve above the backup-heater or maximum temperature at −10 °C |
| Carnot | 40–80 % of the physical maximum (typical 40–70 %) (condensing = water + 2 K, evaporating = outdoor − 6 K) | 30–40 %: watch; below 30 %: act; above 80 %: check the meter |
| Heat balance | Heat in the water (flow × ΔT) within 15 % of power × COP | 15–30 %: watch; more: act (a sensor is off) |

The live curve comparison needs measured outdoor bands spanning at least
4 K. It only grades readings between the centres of the coldest and warmest
bands used in the fit. Dotted extensions outside that range are extrapolations,
not live verdicts.

These limits are general rules for Daikin air-to-water heat pumps, not
a service diagnosis. When a verdict says *act*, check the measurement
first (power meter, flow sensor), then the installation.

---

## Where the data comes from

The card reads only Daikin Cycle ML entities. The integration reads
ESPAltherma (v1 monolithic or v2 entities, any names).

- **Graphs:** the recorder history of
  `sensor.daikin_cycle_ml_thermal_power_live`. Its attributes carry power,
  COP, flow, ΔT, rps and the live temperatures `lwt_c`, `return_c`,
  `outdoor_c`, `lw_setpoint_c`, `room_c` (your indoor sensor when set in
  the integration options), `room_setpoint_c`, `refrigerant_liquid_c`.
  Bands and markers: `binary_sensor.daikin_cycle_ml_defrost_active`,
  `dhw_active`, `buh_active`, `compressor_running`.
- **Other tabs:** heating-curve advice, hp_specs (datasheet), COP mean,
  SPF, COP vs datasheet, COP degradation and trend, energy today, run
  time, starts, defrosts, backup heater and duty cycle sensors.

---

## Setup tab

**⚙ Setup** under the card (next to the card version) opens the card's
Setup tab; **← Back to the card** closes it. The button shows how many
inputs need a look (for example *2 to check*). Next to it, once an
automation uses a Daikin Cycle ML blueprint, a badge says who controls the
heat pump (🤖 *Controlled by 2 blueprint(s)*, ✋ *Manual control*, orange
when a blueprint needs a look or a controlled setting was changed by hand).
On this card it opens the Control tab; the other native cards show the same
badge and open the Control sensor. A second badge shows the saving once it is measured (#639): for example
*📉 −8 % energy this month · COP +0.3*, against your own frozen baseline at
the same weather; only at medium or high confidence, orange when the heat
pump used more. Tap it for the `savings` sensor; the Reports card's
**Savings** tab has the details ([Reports §9](../../../docs/REPORTS.md#9-savings)).

A third badge shows the green share once there is solar (#641): for example
*☀ 42 % green this month*, the heat pump's electricity from your own
panels, directly or through the battery. Tap it for the `solar` sensor;
the Reports card's **Solar** tab has the details.

The Setup tab has:

- **Versions**: this card, the integration and the heat pump model.
- **Data the card uses**: source, water temperatures, flow, outdoor temperature, power meter, backup-heater meter, room temperature, weather forecast, model; each OK, optional, to check or
  missing, with what to do when it is not OK (for example *No room sensor:
  comfort and heat loss need one*).
- **Rules and numbers**: the thresholds the card judges by and what it has
  learned or stored so far.
- **Settings**: good ΔT, comfort band (minimum and maximum), room temperature sensor, power, backup-heater power and COP sensors. Same labels, help and ranges as
  Settings → Devices & services → Daikin Cycle ML → Configure. An
  administrator can change them here; *Save* reloads the integration. An
  emptied field goes back to the default.
- **Documentation**: this guide and the related docs.
- **Help and bug reports**: *Report an issue* opens a GitHub bug report with
  the card, the versions and the model filled in; **Download** saves the
  diagnostics file as `daikin_cycle_ml_diagnostics_<date>_<time>.json` and **Copy** puts it on the clipboard (Home Assistant's
  diagnostics file for this heat pump, without the list of every other
  custom integration). An administrator account is needed.

## Troubleshooting

| Symptom | Check |
|---|---|
| "Entities not found" | Integration set up and updated; refresh the browser |
| Graphs empty, note "history is not available" | The recorder must record `sensor.daikin_cycle_ml_thermal_power_live` (not excluded in `recorder:`) |
| Graphs empty right after the update | Normal: the temperatures are new attributes; the graphs fill over the next hours |
| Comfort graph without room line | Set an indoor sensor in the integration options, or enable the room sensor in ESPAltherma |
| "Raise the curve" while the room is comfortable | Fixed in 1.3.0 (#491): the advice now uses the room setpoint; set `room_entity` when the controller has no room sensor |
| Advanced: liquid − leaving water below 0 | Normal: the liquid leaves the heat exchanger next to the colder return water. The axis follows the values (1.3.0) |
| COP far above the datasheet | Check the power meter (a missing phase, kW read as W) |
| COP below the datasheet, "not judged" | No power meter: the electricity is ESPAltherma's estimate (current × 230 V × power factor 1 + 100 W), often 10–40 % above the real draw. Set a power meter (Configure → Device → Sensors), or ESPAltherma's power factor (Stats). Around 0–6 °C the reference already includes the defrost dip |
| Curve tab says "learning" | The curve needs steady heating in at least two outdoor bands 4 K apart |
