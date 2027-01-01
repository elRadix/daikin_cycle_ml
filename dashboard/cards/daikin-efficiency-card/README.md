# Efficiency — native card

Polish follows the Home Assistant language automatically. Set `language: pl` to select it explicitly.

A native card of **Daikin Cycle ML**:
`type: custom:daikin-efficiency-card`. It merges the
[LWT fine-tuning](../lwt-fine-tuning/README.md),
[COP & energy](../cop-energy/README.md) and
[heating curve](../heating-curve/README.md) YAML cards into one card with
a live hero and six tabs (the sixth, **Control**, shows who controls the heat
pump and links to [native control](../../../docs/CONTROL.md)). **Every graph and every tab tells you whether
the current state is good, worth watching or needs action**, judged
within the datasheet limits of your model. The integration serves the
card itself: nothing to install, no YAML to paste.

**[Installation](#installation)** · **[Options](#options)** · **[Tabs](#tabs)** · **[How the verdicts work](#how-the-verdicts-work)** · **[Data](#where-the-data-comes-from)** · **[Troubleshooting](#troubleshooting)**

[CHANGELOG](CHANGELOG.md) · [All cards](../../README.md)

[All six tabs on a phone](screenshot-aligned-tabs.png) ·
[Curve in dark mode](screenshot-aligned-curve-dark.png)

| Live | Room during hot water | Today | Curve | Curve as on the controller |
|---|---|---|---|---|
| [<img src="screenshot-live.png" width="200" alt="Live tab over 12 hours with a hot-water run">](screenshot-live.png) | [<img src="screenshot-room-recovery.png" width="200" alt="Comfort graph with the temperature loss and recovery after hot water">](screenshot-room-recovery.png) | [<img src="screenshot-today.png" width="200" alt="Today tab with the COP per hour">](screenshot-today.png) | [<img src="screenshot-curve.png" width="200" alt="Current curve tab with fit error and extrapolation warnings">](screenshot-curve.png) | [<img src="screenshot-curve-controller.png" width="200" alt="Earlier controller-style example of the curve and advice per point">](screenshot-curve-controller.png) |

[Live on a phone](preview.png). The table and this image come from a real installation (EPRA12EAV3).

The two linked phone overviews use synthetic data. Live keeps its existing charts.
The Curve tab distinguishes a fitted model estimate from a live recommendation. Extrapolated or conflicting advice is not an instruction to change the unit. The displayed RMS fit error describes water, not room temperature.

The Curve tab keeps measured COP points, fitted and suggested curves, the
24-hour defrost and backup-heat strip, readings and unit specifications.
The six tabs share the same header, navigation and visual hierarchy as
Planner & Control.

## Earlier control example

[Control tab showing the LWT Comfort Trim read-only heat estimate](screenshot-control.png).

**LWT Comfort Trim heat estimate (beta)** · In the previous controls under **Control → Active now**, a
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
| `range` | `3h` | `30m`, `1h`, `3h`, `6h`, `12h`, `24h` | Time range of the Live graphs (switch in the card too) |
| `tabs` | all | list of tabs | Tabs to show, in this order |
| `language` | auto | `en`, `nl`, `fr`, `it`, `de`, `pl` | Card language; auto = Home Assistant language, then the integration language |
| `show_help` | `true` | `true`, `false` | Help section at the bottom of each tab |
| `min_flow` | none | l/min | Optional comparison for space heating. Use a documented limit that applies during space heating. A defrost or backup-heater limit may apply only in that mode. |
| `target_dt` | the integration's **ΔT scoring reference**, else 5 | K | Comparison reference for leaving minus return temperature in the card, 2 to 15 K. The chart marks a band from 60% of the reference to 3 K above it. This setting does not change the heat pump or establish a minimum flow. |
| `climate_entity` | none | a `climate`, `number` or `input_number` entity | Your Daikin entity of the leaving water temperature or its offset (for example from the Daikin Onecta integration; Onecta 6.2+ has a `number` entity for the offset, [#661](https://github.com/elRadix/daikin_cycle_ml/issues/661)). The Advice tab then shows its value with − / + one step and, when the advice says so, **Apply the advice** (for example +2 °C). Without it the Advice tab asks for it (#491) |
| `room_entity` | none | a `sensor` or `climate` entity | Your room sensor or room thermostat. A sensor gives the room temperature; a thermostat also gives the room setpoint. The comfort check and the advice then follow your room; without a room the Advice tab asks for it (#491) |

Example with both:

    type: custom:daikin-efficiency-card
    climate_entity: climate.altherma_leaving_water_offset
    room_entity: climate.living_room

### Language and theme

English, Dutch, French, Italian, German and Polish; numbers follow the language (`5,3`). Colours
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

**Hero** (on Live): running state and mode, COP as a 10-minute
mean, electrical power → heat output, and the overall status (the worst
verdict of the live graphs and today).

| Tab | Content |
|---|---|
| **Live** | Setpoint tracker (target, 10-min water mean, difference, compressor speed); five graphs on one zoomable timeline, each with a table of **latest / min / avg / max** per line (the mean is time-weighted over recorded intervals): **water temperatures** (leaving, return, target with ±1 K band; defrost, hot water and backup-heater bands), **compressor** (rps, power, start ▲ / stop ▲ markers), **flow and ΔT** (design 5 K, your minimum flow), **comfort** (room, room setpoint, outdoor, and for a hot-water run: the room before it, the loss, the expected and the real recovery); **refrigerant liquid (R3T) − leaving water** when measured. Tap a line in a legend to hide or show it; the highest and lowest value are marked, and a restart of Home Assistant leaves no hole (1.33.0, [#1590](https://github.com/elRadix/daikin_cycle_ml/issues/1590)) |
| **Today** | COP, electricity, heat, run time, starts, cycles, defrosts, backup heater, duty cycle; **expected so far** against the electricity used, **expected today** (with the forecast's confidence) and **tomorrow** with its COP (Heat forecast sensor). Without a weather forecast the tab asks for one (free: [Open-Meteo Enhanced](https://github.com/sayurin/open_meteo_local)); per mode; COP per hour (24 h) |
| **Efficiency** | COP over 24 h / week / month against the nominal COP; per mode; COP at A7/W35 against the datasheet; season SPF against the datasheet SCOP at 35 °C and 55 °C; COP drop at the same weather and the 30-day trend |
| **Curve** | The heating curve: average measured water temperature per outdoor band (colour = COP: dark green ≥ 5, light green 3.5–5, amber below 3.5, grey without COP), the best-fit line through all measurements with a band that holds 4 out of 5 days (1.32.0), the last 48 h (rings, one per hour of heating, newest darkest), now. Tap any dot, rings and the live dot included, for its pop-up (water, heat, COP and how far it is from the best-fit line), ✕ closes; defrost zone, backup-heater, maximum and minimum temperature (named above the graph when far away); **Your curve on the Daikin** (1.31.0, [#1572](https://github.com/elRadix/daikin_cycle_ml/issues/1572)): laid out like the controller, with the curve in the unit (read through a P1/P2 bridge, or filled in by you from the controller), the advice, today's point and a table with what to set; **heating-curve advice** (curve shape, bands away from the curve, which end to move now, in the direction of the main advice); the **advised two-point curve** (1.21.0, [#660](https://github.com/elRadix/daikin_cycle_ml/issues/660): advised line, the unit's own curve when a P1/P2 bridge reads it, one square per day coloured by the room); 24 h backup-heater and defrost strip; Carnot efficiency, heat balance, defrost today; specifications of your model; tiles |
| **Advice** | **Main advice**: one diagnosis with its cause, the one action and the checks behind it (*Because*, each with a link to its tab), then *Also* for the rest; then the heating-curve advice in plain words, target now → advised, expected COP gain, confidence; **Change the heating curve** with your `climate_entity` (− / +, apply the advice); comfort guard, tracker, when the advice changes and how to change the curve. The advice never contradicts the comfort check: no warmer curve for a room that is warm enough, no cooler curve for a room that is cold. The comfort guard compares the room with the room setpoint: the integration's *Room setpoint* option (Configure → Device → Sensors), else the Daikin RT setpoint, else the home profile's indoor temperature; without one the tab says where to set it ([#613](https://github.com/elRadix/daikin_cycle_ml/issues/613)) |
| **Control** | See who controls the heat pump and the overall blueprint verdict. Inspect **Held values**, **Last releases**, the write budget, seasonal pauses, and the ten most recent changes. Admins can release held values and still review or approve pending advice here. **Open Planner & Control** opens the matching heat pump’s [Planner](../daikin-planner-card/README.md). Existing settings remain visible for troubleshooting. |

### Inspect a moment in Live

Choose **30 min, 1 h, 3 h, 6 h, 12 h, or 24 h**. All five plots use the
same times. Drag the overview or a plot, or use **Earlier / Later**.
Open **Jump to event** to zoom to a recorded defrost, hot-water run, or
backup-heater start. If Recorder did not observe the start, there is no
event to jump to.

Click a plot to select the closest recorded sample. The same cursor is
shown on every plot, and the values appear under the timeline. With a
keyboard, focus a plot and use the left and right arrows. **Back to now**
resumes the moving live window. The card does not invent data for gaps
or change the heat pump. In Today you can inspect individual COP hour
bars; Curve points keep their own measurement pop-ups.

[Native mobile Live event zoom](screenshot-live-event-zoom.png) ·
[Native mobile Curve point detail](screenshot-curve-point-detail.png).
Both screenshots use synthetic data.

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
| Water | ΔT relative to the card’s comparison band is informational, even inside the band. It does not confirm adequate flow. | Water above the backup-heater temperature: watch; above the maximum: act. |
| Compressor | Positive speed without frequent starts. An open cycle alone cannot confirm modulation. | 3 starts in the last hour: watch; 4 or more, or the short-cycling sensors: act |
| Flow | Reported flow is shown separately, without a second verdict based on ΔT. | Zero flow reported while running, or space-heating flow below your configured `min_flow`: verify the reading and investigate. |
| Comfort | Room within ±0.5 K of its setpoint | 0.5–1 K below: watch; 1 K or more below: act; more than 1 K above: watch (the curve can go down) |
| COP | At least 90 % of the datasheet at the current outdoor and water temperature | 75–90 %: watch; below 75 %: act; above 140 %: check the meter. Not judged (info) without a power meter (ESPAltherma's estimate) or below 30 % of the rated output (#569) |
| Refrigerant (advanced) | Liquid up to 6 K above the leaving water | More: watch (low flow or air) |
| Today | COP at least 90 % of the datasheet at today's mean | Defrost above 10 % of the run time: watch, above 20 %: act; any backup-heater minutes: watch; runs averaging under 30 min: watch |
| Efficiency | On spec at A7/W35; SPF at least 90 % of SCOP 35 °C | Below spec by up to 20 %: watch, more: act; SPF between SCOP 55 °C and 35 °C: watch, below: act; COP drop warning / critical |
| Curve | Falling curve that stays below the backup-heater temperature at −10 °C; water now within 1.5 K of the fitted curve | Flat or rising curve; curve above the backup-heater or maximum temperature at −10 °C |
| Carnot | 40–80 % of the physical maximum (typical 40–70 %) (condensing = water + 2 K, evaporating = outdoor − 6 K) | 30–40 %: watch; below 30 %: act; above 80 %: check the meter |
| Heat balance | Heat in the water (flow × ΔT) within 15 % of power × COP | 15–30 %: watch; more: act (a sensor is off) |

The tracker needs recorded compressor-on and transition-off coverage to
judge a sustained target gap. Missing or unavailable phase history
does not count as settled operation.

Flow warnings use the unrounded reading. A graph may round close values
to the same number without changing whether the warning applies.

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

### Timed heating observations

Most sources only support a snapshot. The card can describe the measured
gap and compare a calculated target flow with your optional heating
reference. It cannot infer an adjustable pump speed or certify the
manufacturer’s required flow. A limit for backup heat or defrost does
not automatically apply during ordinary heating.

A selected composite with acquisition times and a separate heat meter
can also show when ΔT stays outside the chart band at comparable load.
The card calls low output possible when the entire interval remains
below 30% of the model rating. It keeps both low and high ΔT observations
informational. A direct zero or low flow reading has its own warning.
A stale flow reading is ineligible for that warning. Expiry of a water
temperature alone leaves an independent flow reading usable.

**Optional source format for bridge developers.** No new setup is required.
Stock fixtures do not supply this metadata. The integration reads
`hydraulic_observations_v1` from the exact selected composite entity,
including when Auto selects it. Individual entities, P1/P2 and recorder
history cannot supply this comparison. The source must provide all readings
for the same unit in the same update. Do not generate times from Home
Assistant delivery, coordinator polls or a template clock.

| Field | Source meaning |
|---|---|
| `source`, `epoch` | Exact composite entity ID and a nonempty string that changes on remapping, device replacement or acquisition restart |
| `flow_ts`, `supply_ts`, `return_ts` | Unix acquisition seconds for the reported L/min, supply °C and R4T return °C |
| `supply_key`, `dt_error_k` | Exact normalized supply attribute used for signed ΔT and positive uncertainty in K for the difference |
| `operation_ts` | Unix acquisition seconds for the compressor speed, mode, pump, diverter, defrost, backup and boiler states together |
| `origin`, `meter`, `meter_ts`, `meter_kw` | Literal `independent_heat_meter`, stable meter identifier, Unix acquisition seconds and positive measured space-heating output in thermal kW |

The bridge is responsible for physical pairing and timestamp accuracy.
Do not label flow × ΔT or a COP estimate as a separate meter.
Each role expires after 90 seconds. Samples must be within 10 seconds
of each other. Only forward acquisitions count. A change of source,
epoch, meter, supply input or cycle starts a new interval. The integration
requires explicit heating and circulation with auxiliaries off. Hybrid
and bivalent installations cannot qualify for this comparison.

After 20 uninterrupted minutes, the card needs another 10 minutes with
heat and compressor speed each varying by at most 15% above their
respective minima. Water-side heat must agree with the meter within 30%.
The whole ΔT range must clear the band by the declared uncertainty or
0.6 K, whichever is larger. These are comparison criteria, not equipment
settings. The integration keeps at most 64 readings in memory and exposes
only expiry times and a short summary on `thermal_power_live`.
Reloading starts a new interval. No pump settings are written.

## Setup tab

While saving, settings fields stay locked until readback settles. If the
connection briefly drops, unsaved edits are restored for the same administrator
and installation only.

Use the top-right **Settings** button to open setup and diagnostics.
**Back** returns to the card. The footer keeps status shortcuts and the
card version. The advice count is a footer shortcut to **Advice**. [See Settings on a phone](screenshot-header-settings.png). Next to it, once an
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
