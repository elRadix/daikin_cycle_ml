# Blueprints

Ready-made automations that let Daikin Cycle ML act on what it measures:
nudge the water temperature for comfort, stop heating when the house is
warm enough, hold the heat pump back in mild weather, protect the
heating-curve learning and write a new heating curve.

Import one with its button, pick nothing or only what you want to change,
save. The blueprint finds Daikin Cycle ML, your room temperature, the
control entities (Daikin Onecta, the P1/P2 MQTT bridge, ESPAltherma v2)
and the notify target you chose in Daikin Cycle ML's **Configure**.

> **These blueprints change how your heat pump runs.** Daikin Cycle ML
> itself only reads; a blueprint writes. Read [Risks](#risks) before you
> turn one on, start with notifications on, and watch the first days.

## Contents

- [The blueprints](#the-blueprints)
- [Before you start](#before-you-start)
- [Step by step: your first blueprint](#step-by-step-your-first-blueprint)
- [How the auto-detection works](#how-the-auto-detection-works)
- [Notifications](#notifications)
- [Damped LWT comfort trim](#damped-lwt-comfort-trim)
- [Room temperature start / stop](#room-temperature-start--stop)
- [Mild-weather turnover guard](#mild-weather-turnover-guard)
- [Learning phase guard](#learning-phase-guard)
- [P1/P2 heating curve sync](#p1p2-heating-curve-sync)
- [Which ones to combine](#which-ones-to-combine)
- [Who controls the heat pump](#who-controls-the-heat-pump)
- [Start, stop and switch](#start-stop-and-switch)
- [Monitoring and alerts](#monitoring-and-alerts)
- [Best practice](#best-practice)
- [Risks](#risks)
- [Fail-safe release](#fail-safe-release)
- [Advice first](#advice-first)
- [Write budget and priority](#write-budget-and-priority)
- [Ready and backtest](#ready-and-backtest)
- [Updating a blueprint](#updating-a-blueprint)
- [Troubleshooting](#troubleshooting)

## The blueprints

| Blueprint | What it does | Writes to | Import | Guide |
|---|---|---|---|---|
| [Damped LWT comfort trim](#damped-lwt-comfort-trim) | Moves the water temperature 1 K at a time when the room is too cold or too warm, then waits | P1/P2 or Onecta offset; ESPAltherma v2 water target | [![Open your Home Assistant instance and show the blueprint import dialog with this blueprint pre-filled.](https://my.home-assistant.io/badges/blueprint_import.svg)](https://my.home-assistant.io/redirect/blueprint_import/?blueprint_url=https%3A%2F%2Fgithub.com%2FelRadix%2Fdaikin_cycle_ml%2Fblob%2Fbeta%2Fblueprints%2Fautomation%2Fdaikin_cycle_ml%2Fdamped_lwt_comfort_trim.yaml) | [Settings, changelog](blueprints/damped_lwt_comfort_trim/README.md) |
| [Room temperature start / stop](#room-temperature-start--stop) | Stops heating when the room is warm (above the turnover point), starts it when the room cools down | Thermostat (climate) or heat pump / zone switch | [![Open your Home Assistant instance and show the blueprint import dialog with this blueprint pre-filled.](https://my.home-assistant.io/badges/blueprint_import.svg)](https://my.home-assistant.io/redirect/blueprint_import/?blueprint_url=https%3A%2F%2Fgithub.com%2FelRadix%2Fdaikin_cycle_ml%2Fblob%2Fbeta%2Fblueprints%2Fautomation%2Fdaikin_cycle_ml%2Froom_temp_climate_start_stop.yaml) | [Settings, changelog](blueprints/room_temp_climate_start_stop/README.md) |
| [Mild-weather turnover guard](#mild-weather-turnover-guard) | Above the turnover point, holds the heat pump back while the room is too warm | P1/P2 quiet mode, thermostat, switch, ESPAltherma v2 power limit, or nothing (only a message) | [![Open your Home Assistant instance and show the blueprint import dialog with this blueprint pre-filled.](https://my.home-assistant.io/badges/blueprint_import.svg)](https://my.home-assistant.io/redirect/blueprint_import/?blueprint_url=https%3A%2F%2Fgithub.com%2FelRadix%2Fdaikin_cycle_ml%2Fblob%2Fbeta%2Fblueprints%2Fautomation%2Fdaikin_cycle_ml%2Fmild_weather_turnover_guard.yaml) | [Settings, changelog](blueprints/mild_weather_turnover_guard/README.md) |
| [Learning phase guard](#learning-phase-guard) | Pauses your water-temperature automations while the heating-curve advice is still learning | Your automations (on / off) | [![Open your Home Assistant instance and show the blueprint import dialog with this blueprint pre-filled.](https://my.home-assistant.io/badges/blueprint_import.svg)](https://my.home-assistant.io/redirect/blueprint_import/?blueprint_url=https%3A%2F%2Fgithub.com%2FelRadix%2Fdaikin_cycle_ml%2Fblob%2Fbeta%2Fblueprints%2Fautomation%2Fdaikin_cycle_ml%2Flearning_phase_guard.yaml) | [Settings, changelog](blueprints/learning_phase_guard/README.md) |
| [Smart hot water (boost)](#smart-hot-water-boost) | Moves the scheduled hot-water reheat to a warmer hour (one run) and puts your schedule back after it; or a boost on top | Onecta water heater mode, P1/P2 DHW boost, ESPAltherma v2 hot-water target | [![Open your Home Assistant instance and show the blueprint import dialog with this blueprint pre-filled.](https://my.home-assistant.io/badges/blueprint_import.svg)](https://my.home-assistant.io/redirect/blueprint_import/?blueprint_url=https%3A%2F%2Fgithub.com%2FelRadix%2Fdaikin_cycle_ml%2Fblob%2Fbeta%2Fblueprints%2Fautomation%2Fdaikin_cycle_ml%2Fsmart_hot_water.yaml) | [Settings, changelog](blueprints/smart_hot_water/README.md) |
| [Solar boost](#solar-boost) | Uses your own spare solar: stores heat in the tank, the floor or the rooms while the panels make more than the house and the battery need | P1/P2 DHW boost, ESPAltherma v2 hot-water target, Onecta water heater, leaving water offset or room setpoint | [![Open your Home Assistant instance and show the blueprint import dialog with this blueprint pre-filled.](https://my.home-assistant.io/badges/blueprint_import.svg)](https://my.home-assistant.io/redirect/blueprint_import/?blueprint_url=https%3A%2F%2Fgithub.com%2FelRadix%2Fdaikin_cycle_ml%2Fblob%2Fbeta%2Fblueprints%2Fautomation%2Fdaikin_cycle_ml%2Fsolar_boost.yaml) | [Settings, changelog](blueprints/solar_boost/README.md) |
| [Efficient Heating Timing](#efficient-heating-timing) | Shows when heat could cost less based on the tariff, heat-pump efficiency and spare solar; fixed tariffs are Advise only | Leaving water offset or room setpoint | [![Open your Home Assistant instance and show the blueprint import dialog with this blueprint pre-filled.](https://my.home-assistant.io/badges/blueprint_import.svg)](https://my.home-assistant.io/redirect/blueprint_import/?blueprint_url=https%3A%2F%2Fgithub.com%2FelRadix%2Fdaikin_cycle_ml%2Fblob%2Fbeta%2Fblueprints%2Fautomation%2Fdaikin_cycle_ml%2Fcheap_hours_preheat.yaml) | [Settings, changelog](blueprints/cheap_hours_preheat/README.md) |
| [P1/P2 heating curve sync](#p1p2-heating-curve-sync) | A script you run by hand: writes a new heating curve into field settings 1-00..1-03 | P1/P2 field settings (permanent memory) | [![Open your Home Assistant instance and show the blueprint import dialog with this blueprint pre-filled.](https://my.home-assistant.io/badges/blueprint_import.svg)](https://my.home-assistant.io/redirect/blueprint_import/?blueprint_url=https%3A%2F%2Fgithub.com%2FelRadix%2Fdaikin_cycle_ml%2Fblob%2Fbeta%2Fblueprints%2Fscript%2Fdaikin_cycle_ml%2Fp1p2_curve_sync.yaml) | [Settings, changelog](blueprints/p1p2_curve_sync/README.md) |

No button? **Settings → Automations & scenes → Blueprints → Import
blueprint** and paste the link of the file under
[`blueprints/`](https://github.com/elRadix/daikin_cycle_ml/tree/main/blueprints).

## Before you start

- Home Assistant **2026.9** or newer and Daikin Cycle ML with this
  version or newer (the blueprints read three attributes added in it).
- Daikin Cycle ML has run for at least a day. The turnover point (the
  outdoor temperature above which the heat pump's lowest output is more
  than the house loses) is learned from your own data; see
  [Building](BUILDING.md). Until then the blueprints use the fallback you
  set (6 °C by default).
- A room temperature. Best is an indoor sensor set in Daikin Cycle ML's
  **Configure → Sensors** (an average of a few rooms, for example a
  `sensor.avg_home` min/max helper); otherwise the controller's own room
  temperature (ESPAltherma) is used. You can also pick a sensor in each
  blueprint.
- To control something: Daikin Onecta, the P1/P2 MQTT bridge, or
  ESPAltherma v2 with its experimental control. Without any of these, the
  guard can still tell you when the house overheats.
- For the **comfort trim**: the unit controls on the leaving water
  ([C-07]=0, or [C-07]=1 with an external on/off thermostat) and has a
  weather-dependent setpoint (a heating curve). Daikin only offers a water
  offset in that mode. On **room thermostat control** ([C-07]=2, for
  example a Madoka used as room thermostat) the unit accepts the offset,
  but the room thermostat decides when it heats: the trim (1.5.1) writes
  and warns once that it has less effect there
  ([#666](https://github.com/elRadix/daikin_cycle_ml/issues/666)). With a
  **fixed** water temperature there is no offset at all and the trim
  writes nothing. Daikin Cycle ML reads both from Onecta or the P1/P2
  bridge ([#629](https://github.com/elRadix/daikin_cycle_ml/issues/629)):
  the Control tab says so and recommends **Room start/stop**. Both settings
  are changed at the unit (installer menu), not from the cloud.
- A notify target in **Configure → Notifications** if you want the
  messages on your phone (else they appear as persistent notifications in
  Home Assistant).

## Step by step: your first blueprint

1. **Pick one.** New to this? Start with the
   [Mild-weather turnover guard](#mild-weather-turnover-guard) set to
   *Only notify me*: it changes nothing and tells you when it would have
   held the heat pump back. With underfloor heating and rooms that swing,
   the [Damped LWT comfort trim](#damped-lwt-comfort-trim) is the next step.
2. **Import it** with its button in [the table](#the-blueprints) and open
   **Create automation** on the blueprint.
3. **Leave the fields empty** unless you want to change something. The
   defaults are safe; the per-blueprint guide (*Settings, changelog* in the
   table) has examples for underfloor heating, radiators and fan coils.
4. **Save.** The automation is on at once.
5. **Watch it in the Efficiency card's Control tab** (add
   `type: custom:daikin-efficiency-card` to a dashboard if you have not).
   A badge next to **⚙ Setup** on every native card tells you who
   controls the heat pump:

   ![Who-controls badge](images/blueprints/control-badge.png)

6. **Give it 48 hours.** The verdict reads *Stabilizing* until then; do
   not change the blueprint's settings or the heat pump by hand meanwhile.
7. **Read the verdict** (see [Monitoring and alerts](#monitoring-and-alerts))
   and adjust one setting at a time if it asks for it.

## How the auto-detection works

Daikin Cycle ML's **Cycle state** sensor carries three attributes for the
blueprints (they are not stored in the recorder history except the small
`automation` one):

| Attribute | Contents |
|---|---|
| `entity_map` | Every Daikin Cycle ML entity by its key (`heating_curve_advice`, `defrost_active`, ...), so a blueprint finds it in any language and after you renamed it |
| `controls` | The control entities found on this Home Assistant, per backend (below), and `backends`: the ones found, your data source first |
| `automation` | Live values the guards use: `outdoor_c`, `room_c`, `room_setpoint_c`, `room_setpoint_source` (`entity`, `controller` or `profile`, #634), `lw_setpoint_c`, `turnover_c`, `above_turnover`, `running`, `mode`, `heating`, `defrost`, `run_min`, `safe_to_adjust`, `curve_advice`, `curve_learning`, `notify_configured`, and from the weather forecast ([#596](https://github.com/elRadix/daikin_cycle_ml/issues/596)) `mild_ahead` (true when the forecast stays above the turnover point over `mild_ahead_h` hours: the floor's window, at least 3), `outdoor_min_ahead_c` |

What is found, and how:

| Backend | Found by | Roles |
|---|---|---|
| Daikin Onecta | Its own entity keys (any name, any language) and verified Home Assistant device | `room_climate` (room temperature thermostat), `lwt_offset` (the *number* "Leaving water offset"), `lwt_offset_climate` (on/off only since Onecta 6.x), `lwt_absolute` (the *number* "Leaving water temperature" of a fixed setpoint, never used as an offset), `control_mode` and `setpoint_mode` (its sensors), `dhw` |
| P1/P2 MQTT bridge | The end of the entity id, any prefix (`hc_`, `bridge0_`, ...); with several bridges the one set in Configure, else the one with most roles | `lwt_offset` (`climate.*_lwt_deviation_heating`), `lwt_absolute` (`climate.*_lwt_abs_heating`, never used as an offset), `write_budget`, `quiet_mode`, `heat_pump_switch`, `room_climate`, `control_mode` (`select.*_fieldsettings_rt_lwt`), `setpoint_mode` (`select.*_mode_program_wd_abs`), `curve_1_00`..`curve_1_03` (only when the bridge exposes them as writable numbers); `controls.p1p2_writes`: which changes this unit type accepts |
| ESPAltherma v2 control | MQTT numbers named like `espaltherma ... leaving water target / setpoint` and `espaltherma ... power limit` | `lwt_target`, `power_limit` |

When a configured P1/P2 bridge is missing, its controls stay unresolved
instead of falling back to another bridge. Onecta fills roles from one
device only. If discovery cannot distinguish several heat pumps or verify
that several unlinked entities belong together, select the intended control
entities explicitly in the blueprint, along with the matching backend
or method when applicable.

`safe_to_adjust` is on only while the compressor runs for space heating,
for at least 15 minutes, without a defrost. `curve_learning` is on while
the heating-curve advice has no data yet (`no_data`); just after a restart
the advice is `unknown` and that does **not** count as learning.

`controls.unit_control` ([#629](https://github.com/elRadix/daikin_cycle_ml/issues/629))
says how the unit is controlled: `control_method` (`lwt`,
`external_thermostat`, `room_thermostat`), `setpoint_mode`
(`weather_dependent`, `fixed`), `source` (`onecta`, `p1p2`) and `trim`:
`ok`, `room_thermostat`, `fixed_setpoint` or `unknown` (ESPAltherma does
not report it). With Onecta the setpoints it exposes decide first (Onecta
notes its control mode value can disagree with them); its `controlmode`
and `setpointmode` sensors settle the rest.

Every entity field in a blueprint is optional: empty means "use what was
found". Fill one in to override. With two heat pumps, pick the right
**Cycle state** sensor in the first section of each blueprint. Leaving
that choice blank uses the first matching sensor. Control reads the
original selection even after Home Assistant expands the blueprint.
If the original inputs cannot be verified or the selected sensor has
disappeared, Control does not substitute another pump. An explicit
actuator shared by two automations can still cause a conflict. Check the
automation itself before enabling it. This check does not rewrite its YAML.

Check what was found: **Developer tools → States**, search *cycle state*,
and look at `controls` and `automation`.

## Notifications

Every blueprint sends its messages through the service
`daikin_cycle_ml.notify`, the same way the integration sends its alerts:

- to the notify target from **Configure → Notifications** (a notify
  entity such as `notify.telegram_...` or a legacy `notify.*` service),
  formatted for it (Telegram parse mode is escaped);
- not during the quiet hours from Configure (the curve sync script ignores
  quiet hours: you ran it yourself);
- as a persistent notification in Home Assistant when no target received
  it and **Persistent notifications** is on in Configure.

You can call it from your own automations too:

```yaml
action: daikin_cycle_ml.notify
data:
  title: Heat pump
  message: The boiler took over.
```

It returns `sent`, `target`, `persistent` and `reason` (`quiet_hours`,
`no_target`) when called with a response.

## Damped LWT comfort trim

[![Open your Home Assistant instance and show the blueprint import dialog with this blueprint pre-filled.](https://my.home-assistant.io/badges/blueprint_import.svg)](https://my.home-assistant.io/redirect/blueprint_import/?blueprint_url=https%3A%2F%2Fgithub.com%2FelRadix%2Fdaikin_cycle_ml%2Fblob%2Fbeta%2Fblueprints%2Fautomation%2Fdaikin_cycle_ml%2Fdamped_lwt_comfort_trim.yaml)

Settings examples, start / stop and changelog: [Damped LWT comfort trim guide](blueprints/damped_lwt_comfort_trim/README.md).

Changes the water temperature (LWT) by **one degree at a time** when the
room is outside *target ± deadband*, then waits the **cooldown** so the
floor or radiators can react before it judges again. It checks every 10
minutes.

**P1/P2 preview in beta.** Under **Configure → Comfort Trim preferences
(preview)** you can edit a separate copy of the room target, limits, waiting
time, write budget, adaptive settings and notifications. The legacy blueprint mode is shown separately from
**Native control: Off** and cannot be changed here. Revision 0 uses
your original inputs and that blueprint version’s defaults. Saving creates
a new revision in this entry’s local database. Removing the entry deletes
the copies. The original automation keeps its own settings and enabled
state. Native control stays Off. No learned value or hardware limit is
applied to the preview.

The preview requires one recognized automation (1.5.3 or 1.9.3), the
unchanged original and the same available P1/P2 channels. DCM checks on
startup and reload, and retries the backup when a selected P1/P2 channel
comes online. Use **Planner → Review settings** to check the original.
An unavailable climate entity cannot be replaced by a readable offset
sensor. If another editor saved first, reopen the preview to see the
current revision.

The Efficiency card's **Control** tab can show a read-only estimate of
heat reaching the room beside a recent, unambiguous offset change in Home
Assistant. The setting observation is not physical confirmation. The
heat estimate is independent of the trim step and does not change the
cooldown, advice approvals, or writes. It is omitted without fresh,
validated heat-arrival evidence and a matching observation for that same
entry and target. ESPAltherma v2's absolute target is not treated as an
offset readback.

| Backend | What it writes |
|---|---|
| Daikin Onecta | The *Leaving water offset* number (-10..+10 K) |
| P1/P2 bridge | `climate.*_lwt_deviation_heating` target (the curve offset); the write budget must be above your minimum |
| ESPAltherma v2 | The absolute water target: your curve (two points, in the ESPAltherma section) at the current outdoor temperature + the offset, between the minimum and maximum water temperature. Re-sent every 10 minutes as the watchdog keep-alive |

When it steps:

- **Up** only in steady space heating (`safe_to_adjust`): compressor on
  for heating at least 15 minutes, no defrost, no hot water.
- **Down** also while the heat pump is idle, never during a defrost or a
  hot-water run.
- Never more than 1 K, never outside *lowest / highest offset*
  (-3..+3 K by default), never so that the water would go below the
  **minimum water temperature** or above the maximum.
- When an offset was set outside your range by hand, it walks back 1 K
  per cooldown, but only when a step in that direction is allowed.
  Defrost, hot-water runs and the learning pause still prevent changes.
  A fractional offset stays fractional; an ESPAltherma watchdog refresh
  while trim is paused keeps the existing water target.
- Daikin Cycle ML can publish a forecast-aware `recommended_lwt_trim`
  sensor (opt-in, [#596](https://github.com/elRadix/daikin_cycle_ml/issues/596)):
  the Efficiency card's Control tab, **Turn on (advice only)**. In shadow
  mode the blueprint keeps its own room rule and the Control tab compares
  its steps with the advice. **Let the trim follow it** (from blueprint
  1.2.1) makes the trim step the way the advice points (the advice is a
  change from the water temperature now): still 1 K per cooldown, the
  same limits and blocks, never against a room that is off its target by
  more than the deadband, and the room rule while the advice is
  unknown. Each step reports whether it followed the advice or the room.

Settings:

| Section | Setting | Default | Notes |
|---|---|---|---|
| Room and comfort | Room temperature sensor | auto | An average of several rooms works best |
| | Target room temperature | 21 °C | Or from an `input_number` / thermostat target |
| | Follow the room setpoint | on | 1.5.0: without a target entity, aim at the room setpoint from the *Room setpoint* option or the Daikin thermostat (not the profile's reference) ([#634](https://github.com/elRadix/daikin_cycle_ml/issues/634)) |
| | Deadband | 0.3 K | Larger = calmer, smaller = tighter |
| Control backend | Backend | auto | Auto picks your data source first |
| | Offset entity | auto | P1/P2: the **deviation** climate, never `..._lwt_abs_heating` |
| | P1/P2 write budget / minimum | auto / 20 | No step while the budget is at or below the minimum |
| Limits and damping | Lowest / highest offset | -3 / +3 K | |
| | Cooldown | 3 h | 3-4 h underfloor heating, 1-2 h radiators |
| | Minimum / maximum water temperature | 25 / 50 °C | |
| | Pause while learning | off | Or use the [Learning phase guard](#learning-phase-guard) |
| | Last step helper | none | Not needed since 1.1.0: Daikin Cycle ML keeps the last step |
| ESPAltherma v2 | Water target number, working-memory confirmation, curve points | off | Nothing is written until you confirm working memory |
| Notifications | Every step / refused writes | on / on | |

The cooldown is kept by Daikin Cycle ML: every step is reported to it
(`daikin_cycle_ml.report_action`) and stored, so it also holds across a
restart, for every backend. The time the offset number last changed and
the optional helper are still honoured.

**The house's own pace (1.6.0, [#659](https://github.com/elRadix/daikin_cycle_ml/issues/659)).**
A house with fan coils or underfloor heating can take 3-5 h before a step
shows in the room. With a shorter cooldown the trim stepped again before
the last step had worked, overshot and reversed (prod-1: +3 K, then back,
4 reversals in 48 h). Daikin Cycle ML now measures the response from the
steps the trim reported and the room samples (a fit of the room's slope
on the offset some hours earlier: dead time plus time constant) and
publishes it per automation on the `control` sensor
(`controllers.<automation>.response`):

| Field | What the trim does with it |
|---|---|
| `lag_h` | the cooldown is the measured response time; your cooldown setting is the minimum. Unknown until 2 steps and 6 h of room samples fit |
| `reverse_ok` | a step against the last one waits until the last one had `lag_h` (3 h while unknown) and the room still moves its way. A room more than 2 × the deadband off may always reverse |
| `damping_k` | after 2 reversals in 48 h the offset range shrinks by 1 K (±3 → ±2), after 4 by 2 K (±1), until a day without a reversal |
| `hold_until` | no step during hot water or a defrost and for `lag_h` after it: the dip they cause is not a curve error |

The `control` sensor also shows `room_target_mismatch` when the room
input is an average of rooms (a group or min/max sensor) while the target
is one room's setpoint (the Daikin thermostat or the *Room setpoint*
option): the trim then compares two different things. Use the same room
for both, or an average target. The Efficiency card's Control tab and
Configure -> Device (under the sensors) say so too.

Refusals you may get:

- *... reads 43: that is not an offset*: the selected or found entity
  holds an absolute water temperature. On the P1/P2 bridge
  `..._lwt_abs_heating` is the **fixed water temperature** (used when the
  controller runs without a weather curve, field setting `rt_lwt` = LWT).
  Offsetting it would set the water to 1 °C. Pick the
  `..._lwt_deviation_heating` entity, or switch the controller to weather
  dependent.
- *P1/P2 write budget ... is not above 20*: the bridge limits writes per
  hour; the step waits.

## Room temperature start / stop

[![Open your Home Assistant instance and show the blueprint import dialog with this blueprint pre-filled.](https://my.home-assistant.io/badges/blueprint_import.svg)](https://my.home-assistant.io/redirect/blueprint_import/?blueprint_url=https%3A%2F%2Fgithub.com%2FelRadix%2Fdaikin_cycle_ml%2Fblob%2Fbeta%2Fblueprints%2Fautomation%2Fdaikin_cycle_ml%2Froom_temp_climate_start_stop.yaml)

Settings examples, start / stop and changelog: [Room temperature start / stop guide](blueprints/room_temp_climate_start_stop/README.md).

Stops space heating when the room is above *setpoint + hysteresis* and
starts it when it drops below *setpoint - hysteresis*. Checks every 5
minutes.

Guards:

- **Only above the turnover point** (on by default). Below it the heat
  pump runs as usual and is started again when it is off (unless a person
  switched it off). Above it the lowest compressor output is more than the house
  needs, so stopping saves short cycles.
- **Minimum time on / off** (60 / 45 min), counted from the last change of
  the thermostat or switch.
- **Frost guard** (2 °C): never stops at or below it, and starts at once
  when it gets that cold, even when you switched heating off yourself.
- Never stops during a defrost.
- **Only heating is stopped**: a climate target must be in `heat` mode.
  Cooling, dry, fan-only and combined heat/cool modes are left alone.
- **Heating a person switched off stays off** (only the frost guard
  overrides it). Home Assistant knows who changed a state: a change from
  the dashboard or app carries your user, a change from an automation or
  the Onecta cloud does not.

Control: a **thermostat** (`climate`: hvac mode off / heat; auto = the
Onecta room thermostat or the P1/P2 room climate) or a **switch** (auto =
the P1/P2 `..._mode_altherma_on`). Switching the whole heat pump off also
stops hot water on most units: prefer the thermostat or a zone switch.

## Mild-weather turnover guard

[![Open your Home Assistant instance and show the blueprint import dialog with this blueprint pre-filled.](https://my.home-assistant.io/badges/blueprint_import.svg)](https://my.home-assistant.io/redirect/blueprint_import/?blueprint_url=https%3A%2F%2Fgithub.com%2FelRadix%2Fdaikin_cycle_ml%2Fblob%2Fbeta%2Fblueprints%2Fautomation%2Fdaikin_cycle_ml%2Fmild_weather_turnover_guard.yaml)

Settings examples, start / stop and changelog: [Mild-weather turnover guard guide](blueprints/mild_weather_turnover_guard/README.md).

Above the turnover point the house overheats and the heat pump
short-cycles. When the outdoor temperature is above the turnover point
and the room is above *target + hysteresis*, the guard holds the heat
pump back; it releases when the room drops below *target - hysteresis*
or the outdoor temperature falls 1 K below the turnover point. Minimum
45 minutes between hold and release.

Every method is optional:

| Method | Holds back by | Released by |
|---|---|---|
| **Auto** (default) | P1/P2 quiet mode when the bridge has it and the unit accepts it (hybrids, see [Which unit accepts which change](#which-unit-accepts-which-change)), else the room thermostat, else only a message | |
| Only notify me | A message at most every 6 hours; nothing is switched | |
| P1/P2 quiet mode | Selecting *Always on* (lower compressor speed) | *Always off* (both options can be changed) |
| Thermostat off | `climate` off | heat |
| Switch off | heat pump / zone switch off | on |
| ESPAltherma v2 power limit | An explicitly configured cap, in the unit reported by the firmware | The configured normal cap, not switch-off |

The ESPAltherma power limit is never chosen by Auto. For a new hold,
explicitly confirm setup, use the live same-device number and configure
both values within its firmware-reported range (kW or A). The guard does
not replace an existing cap. It releases only a confirmed hold it owns;
its normal setting is still a cap. To restore installer settings, turn off
**Power limit on** in ESPAltherma. The temperature-target timeout does not
apply to the power cap. See [verified firmware capabilities](ESPALTHERMA_CONTROL_COMPATIBILITY.md).
P1/P2 writes wait while the write budget is at or below the minimum.

## Learning phase guard

[![Open your Home Assistant instance and show the blueprint import dialog with this blueprint pre-filled.](https://my.home-assistant.io/badges/blueprint_import.svg)](https://my.home-assistant.io/redirect/blueprint_import/?blueprint_url=https%3A%2F%2Fgithub.com%2FelRadix%2Fdaikin_cycle_ml%2Fblob%2Fbeta%2Fblueprints%2Fautomation%2Fdaikin_cycle_ml%2Flearning_phase_guard.yaml)

Settings examples, start / stop and changelog: [Learning phase guard guide](blueprints/learning_phase_guard/README.md).

While the heating-curve advice has no data yet, automations that move the
water temperature teach Daikin Cycle ML your automation instead of your
house. Pick those automations; while the advice is learning they are
turned off (their running actions stopped), and when the advice is ready
they are turned back on. Checks every 15 minutes and at start-up.

The guard only turns back on what it turned off itself: Daikin Cycle ML
remembers that (since 1.1.0, also across a restart), so no helper is
needed. If the optional helper shows a pause but the record is missing,
the guard leaves the automations off and asks you to review them in a
Home Assistant notification. While it pauses them, turning one on by
hand lasts until the next check.

## P1/P2 heating curve sync

[![Open your Home Assistant instance and show the blueprint import dialog with this blueprint pre-filled.](https://my.home-assistant.io/badges/blueprint_import.svg)](https://my.home-assistant.io/redirect/blueprint_import/?blueprint_url=https%3A%2F%2Fgithub.com%2FelRadix%2Fdaikin_cycle_ml%2Fblob%2Fbeta%2Fblueprints%2Fscript%2Fdaikin_cycle_ml%2Fp1p2_curve_sync.yaml)

Settings examples, start / stop and changelog: [P1/P2 heating curve sync guide](blueprints/p1p2_curve_sync/README.md).

A **script**, not an automation: it runs only when you press *Run*. It
writes your new heating curve, two points, into the controller's field
settings:

| Setting | Meaning | Default |
|---|---|---|
| 1-00 | Cold outdoor point | -10 °C |
| 1-01 | Mild outdoor point | 15 °C |
| 1-02 | Water temperature at the cold point | 35 °C |
| 1-03 | Water temperature at the mild point | 25 °C |

and can set the offset back to 0, so a trim you found with the comfort
trim becomes part of the curve. Use the *Heating curve advice* and the
Efficiency card's heating-curve tab to pick the values.

It refuses (and tells you why) when:

- the **unit type** ignores field-setting changes (only split hybrids,
  possibly the EJHA monobloc hybrids, accept them; see [Which unit accepts which change](#which-unit-accepts-which-change)),
  unless *My unit accepts field-setting changes (override)* is on;

- a setting is not a **writable number** on the bridge (many bridges show
  1-00..1-03 as read-only sensors; writing field settings must be enabled
  in the bridge);
- the bridge **write budget** is unknown or not above 50;
- the last sync was less than **7 days** ago;
- the points do not make a heating curve (cold point not below the mild
  point, or less water at the cold point than at the mild point).

Only the points that differ are written. The bridge does not report the
real value back, so the message says the change was sent, not that the unit
took it: check the curve on the unit's controller (it may only take effect
after the unit restarts).

### Which unit accepts which change

The P1/P2 bridge sends a value to Home Assistant only when it changes on
the Daikin side. After a change the controller ignores, Home Assistant
still shows the new value, so an ignored change cannot be seen afterwards.
Daikin Cycle ML therefore decides from the unit type (from the unit code
the unit reports, else the configured model), as reported by the bridge
developer ({I}):

| Change through the P1/P2 bridge | Split hybrid (EVLQ, EHYHB, EHYKOMB) | Monobloc hybrid (EJHA) | Full-electric (EBLA, EPRA, ERGA, ...) |
|---|---|---|---|
| Field settings (heating curve 1-00..1-03) | Yes | Probably | No (ignored) |
| Quiet mode (level, on / off) | Yes | Probably | No (ignored) |
| Leaving-water offset (comfort trim) | Yes | Yes | Yes |

Only what you can change on the bridge's dashboard (climate, number,
select, switch and button entities) reaches the unit; changing a sensor
in Home Assistant sends nothing. The blueprints read the result from the
`controls.p1p2_writes` attribute (`kind`, `field_settings`, `quiet_mode`:
`yes`, `maybe` or `no`).

## Smart hot water (boost)

Hot water is the worst COP of the day, and a Daikin schedule often reheats
the tank at night or early morning, when it is coldest outside
([#642](https://github.com/elRadix/daikin_cycle_ml/issues/642)).

- **Move (default, version 1.1.0):** the reheat itself moves. The hot
  block of the Daikin Onecta schedule starts at the better hour of that
  day, earlier or later, with the same length, so there is still one
  hot-water run; Daikin Cycle ML keeps your schedule and the blueprint
  writes it back once the original block has ended. The next day it plans
  again; when no hour is better your schedule runs as set. While the moved
  reheat runs the hot-water target goes to the plan's temperature (the
  setpoint plus the standing loss until the original time) on the Onecta
  water heater, or the ESPAltherma hot-water target when the Onecta
  setpoint cannot be set or Onecta is offline. Needs the Daikin Onecta
  integration; with Onecta offline nothing moves.
- **Extra reheat (option):** the schedule stays and a boost in a warmer
  hour before the reheat heats the tank, so the reheat finds it hot and
  does little or nothing. That can be a second hot-water run.

- **When:** Daikin Cycle ML plans it every 6 hours from the reheats of
  the next 24 hours (the Onecta schedule, else learned from four weeks of
  hot-water runs), the weather forecast and the hot-water COP of your own
  runs per outdoor temperature. A boost is planned only between 09:00 and
  20:00, before the reheat (and after the one before it), when it saves at
  least 0.2 kWh and raises the COP by 0.2 or more.
- **How:** the Onecta water heater's *performance* mode, the P1/P2 DHW
  boost switch, or the ESPAltherma v2 hot-water target raised by 5 K
  (re-sent every 2 minutes, because ESPAltherma releases a held target
  after the minutes set on its page). Everything is put back after the
  slot (60 minutes), as soon as the tank is within 3 K of its setpoint,
  and by the fail-safe release.
- **Guards:** no boost during a defrost, none at or above your
  quarter-hour demand limit (capacity tariff), none while the tank is
  already hot. The weekly disinfection is never touched: a boost only
  adds heat.
- **Advice:** right when the boost slot was at least 1 K warmer outside
  than the reheat it replaces.

Details: [the blueprint's guide](blueprints/smart_hot_water/README.md).

## Solar boost

Your own solar is the cheapest electricity there is. This blueprint lets
the heat pump store heat while the panels make more than the house and
the home battery need, so less of it goes to the grid and less heating is
needed in the evening ([#641](https://github.com/elRadix/daikin_cycle_ml/issues/641)).

- **When:** Daikin Cycle ML plans the window every hour: the solar
  forecast of the Energy dashboard, corrected per hour by what it learned
  against your solar meter (only while that beats the raw forecast), minus
  the house's own use (learned per hour), the heat pump's normal use and
  the battery's charge (the battery comes first). The window is the best
  block of hours with at least 0.5 kW spare.
- **How much:** the heat your house can store 1 °C above the setpoint
  (learned from night cooling, else the floor from the home profile) at
  this week's COP, and what the heat pump can still draw. It starts a
  little early (the heat pump's learned ramp-up).
- **How:** a hot-water boost (P1/P2, ESPAltherma, Onecta *performance*),
  else the leaving water offset up, else the room setpoint up. Everything
  is put back at the end of the window and by the fail-safe release.
- **Guards:** comfort ceiling, minimum boost time and pause, the grid
  delivering for longer than a window, the capacity tariff (a fixed limit
  and the month's peak), battery first, defrost.
- **Learning:** every boost is scored afterwards (green share during the
  boost, use in the evening against normal); boosts that ran on the grid
  make the next ones smaller.
- **With others:** during a boost the turnover guard yields, the comfort
  trim pauses, room start / stop leaves the heating as it is and Smart hot
  water waits.
- **Advice:** right when at least half of the advised solar was really
  exported in the window.

Details: [the blueprint's guide](blueprints/solar_boost/README.md).

## Efficient Heating Timing

With a dynamic tariff, heat is cheapest where the price is low **and** the
heat pump is efficient. This blueprint shifts the heating there: a little
warmer before the price peak, a little cooler during it, the room always
in your comfort band ([#643](https://github.com/elRadix/daikin_cycle_ml/issues/643)).

With a fixed tariff, there are no cheaper tariff hours. The Planner can
still compare hours using heat-pump efficiency and spare solar. Keep the
blueprint in **Advise**: paid-price scoring does not apply, and a modelled
timing suggestion does not prove savings.

- **When:** today's house plan (every 15 minutes, on the Planner card):
  each hour costs price ÷ COP per kWh of heat, with the price through your
  price formula and the COP measured at that hour's outdoor temperature;
  your house's heat loss and heat storage decide how far ahead it can
  store. An hour with spare solar costs the export price for the share the
  sun covers.
- **How:** the leaving water offset up (pre-heat) or down (coast), else
  the room setpoint up or down. Everything is put back at the end of the
  window and by the fail-safe release.
- **Guards:** comfort ceiling (pre-heat) and floor (coast), minimum shift
  time and pause, the capacity tariff (the plan already stays under
  Configure -> Energy *Capacity limit*; a live demand limit stops a
  pre-heat), defrost. Solar wins: while the Solar boost window is open it
  waits.
- **With others:** while it holds, the comfort trim pauses, the turnover
  guard yields and room start / stop leaves the heating as it is.
- **Dynamic-tariff advice:** a pre-heat is right when its hours cost less than the day
  around them at the prices you really paid, a coast when they cost more.
- **Money:** the Planner card shows yesterday's cost against the same kWh
  at your usual hours (#643 part 2); days with a shift are left out of
  that usual shape.

Details: [the blueprint's guide](blueprints/cheap_hours_preheat/README.md).

### Cheap hours pre-heat

This was the previous name of [Efficient Heating Timing](#efficient-heating-timing).
Existing automations keep the same blueprint path and inputs.

## Which ones to combine

| Your situation | Use |
|---|---|
| Underfloor heating, rooms swing a bit too warm or cold | Comfort trim (cooldown 3-4 h) + Learning phase guard |
| Overheating and short cycles in spring and autumn | Turnover guard (Auto), or Room start / stop |
| You know the right curve and want it in the controller | Curve sync, then let the comfort trim work around 0 |

Since 1.1.0 Daikin Cycle ML decides which blueprint may write when
several are on (next section), so a combination that would fight is held
back instead of undoing each other.

## Who controls the heat pump

Every official blueprint (1.1.0 and later) reports each write to Daikin
Cycle ML with `daikin_cycle_ml.report_action`. Daikin Cycle ML also
watches the control entities: a change a person makes in Home Assistant
(`context.user_id`) is a **manual** change, a change nobody reported and
no person made there comes from **outside** (the Daikin app, the
controller, another automation). The P1/P2 bridge reports a written
value only once the unit has it, often 20-50 min later and on a second
entity of the same role (the `number` offset next to the bridge
climate): a value written by a blueprint or a person in the last 90 min
coming back is a **readback** (`readbacks_24h`), not an outside change
([#605](https://github.com/elRadix/daikin_cycle_ml/issues/605)). A value
the other entity of the role already holds is a readback however late it
comes (Onecta's cloud can take longer), and a climate whose target was
unknown (the bridge reconnecting) getting it back is no change at all
([#636](https://github.com/elRadix/daikin_cycle_ml/issues/636)). The
`control` sensor shows it:

| State | Meaning |
|---|---|
| `manual` | No blueprint wrote in the last 7 days |
| `blueprint` | A blueprint controls the heat pump, no hand changes |
| `mixed` | A blueprint controls it and someone changed what it writes (24 h) |
| `external` | No blueprint; changes came from outside Home Assistant |

The Efficiency card's **Control** tab shows the same, per blueprint, with
what to do:

![Control tab](images/blueprints/control-tab.png)

A change by hand to an entity a blueprint writes raises the alert
`blueprint_manual_change`: the blueprint may undo it at its next step.
Change the blueprint's settings instead, or turn the automation off.

### Is it working?

The Planner card's **Advice log** shows what was recommended, whether it
was followed and whether later readings supported it. An estimated saving
is not a measured result. The Planner's **Savings** tab shows the control
ledger separately and labels any unused solar opportunity *Potential,
not measured*. Apply and Dismiss are still in Efficiency → Control.

Per blueprint the `control` sensor gives a verdict:

| Verdict | When |
|---|---|
| `stabilizing` | First 48 h after its first write; for the comfort trim also 2 × cooldown after a step; or fewer than 6 h of room samples |
| `good` | The room stays within 0.5 K of the target over the last 24 h |
| `watch` | 0.5-1 K off target; the offset sat at its limit for 24 h (move the curve, e.g. with the curve sync); 3 or more refused writes in 24 h |
| `act` | More than 1 K off target; hunting (the offset reversed 3 times in 48 h); flapping (8 stops / starts in 24 h) |
| `blocked` | Another blueprint has control (below) |
| `off` / `idle` | Turned off / no report for 7 days |

Hunting and flapping also raise the alert `blueprint_hunting`. The fix is
nearly always a longer cooldown or minimum on / off time, or a wider
deadband / hysteresis. The sensor's `suggestions` give values for your
house (Configure → Home profile: heating system and screed):

| Setting | Underfloor | Radiators | Fan coils | Mixed |
|---|---|---|---|---|
| Cooldown | 3.5 h (+1 h thick screed ≥ 7 cm, -1 h thin ≤ 4 cm) | 1.5 h | 1 h | 2.5 h |
| Minimum / maximum water | 25 / 40 °C | 30 / 55 °C | 30 / 50 °C | 28 / 45 °C |
| Deadband / hysteresis | 0.3 K | 0.3 K | 0.3 K | 0.3 K |
| Minimum on / off | 60 / 45 min | 60 / 45 min | 60 / 45 min | 60 / 45 min |
| Turnover point | learned, else 6 °C | | | |

### Several blueprints at once

Daikin Cycle ML finds every automation and script that uses an official
blueprint (imported from GitHub or copied) and decides who may write.
Independent heat pumps do not block each other. The rules below apply
to the same heat pump or a shared actuator, including known aliases.
The Control tab previews only the conflicts it can resolve; a target it
cannot identify will not cause another automation to be turned off.

| Combination | Rule |
|---|---|
| Learning phase guard, curve sync + anything | Run together |
| Comfort trim + turnover guard | Run together; the trim waits while the guard holds the heat pump back |
| Room start / stop + comfort trim | Run together; the trim waits while start / stop holds the heating off ([#663](https://github.com/elRadix/daikin_cycle_ml/issues/663)) |
| Room start / stop + turnover guard | Exclusive |
| Two copies of the trim, the start / stop or the guard | Exclusive when both use the same actuator |

Of two exclusive blueprints the one that has been **on longest** keeps
control; the other is `blocked` and writes nothing until the first is
turned off. A hold defers trim only if Home Assistant confirmed the
held state and the controller still owns that transition in its current
enable session. History does not hide manual card controls or trigger
manual-change alerts on its own. A blocked start / stop still starts heating it stopped
itself, a blocked guard still releases its own hold, and the frost guard
always works. The blueprints read the list in `cycle_state` →
`automation.blocked`.

To switch, use `daikin_cycle_ml.set_blueprint_active` (the Efficiency
card's Control tab calls it): turning one on also turns off the ones it
may not run with (`turn_off_conflicting`, on by default).

## Start, stop and switch

**In the Efficiency card's Control tab** every automation that uses one
of these blueprints has a switch:

| Button | What it does |
|---|---|
| **Turn on** | Turns the automation on. When it steers the same thing as one that is on, the tab asks first and then turns the other one off |
| **Turn off** | Turns the automation off. The heat pump keeps the last value written |
| **Give it control** | For a *Paused* blueprint: turns it on as the one in control and turns off the one that had control |

![Turning on asks first](images/blueprints/control-confirm.png)

**Without the card:** Settings → Automations & scenes → the automation
→ the toggle (or **⋮ → Disable**). Turning one on there does not turn the
other one off: the one that was on first keeps control and the new one
shows *Paused* until you turn the first one off.

**From an automation or a script:**

    action: daikin_cycle_ml.set_blueprint_active
    data:
      automation: automation.room_start_stop
      active: true
      turn_off_conflicting: true

**The curve sync** is a script: it runs only when you press **Run** and
has no on / off switch.

**Stop everything at once:** turn the automations off. Nothing keeps
writing, the heat pump keeps the last values, and Daikin Cycle ML keeps
reading. ESPAltherma v2 in working memory returns to its own curve after
the auto-release timeout.

## Monitoring and alerts

Three places tell you how the blueprints are doing:

1. **The badge** next to **⚙ Setup** on every native card: 🤖 *Controlled
   by N blueprint(s)*, ✋ *Manual control*, orange when a blueprint needs
   a look or a controlled setting was changed by hand. Tap it.
2. **The Control tab** of the Efficiency card: per blueprint the verdict,
   why, and its last change; below, the changes by hand or from outside in
   the last 24 h (orange when a blueprint controls that setting) and the
   settings that suit your house.
3. **The `control` sensor** (state `manual`, `blueprint`, `mixed`,
   `external`; attributes per blueprint), for your own automations and
   history.

What a verdict asks of you:

| Verdict | What you do |
|---|---|
| **Stabilizing** | Nothing. Wait until the time it names |
| **Good** | Nothing |
| **Watch** · near target | Wait a day; if it stays, change the target or the deadband by one step |
| **Watch** · at its limit | The heating curve itself is off: move it (curve sync, or the controller), the trim then works around 0 again |
| **Watch** · refused | Check the entity and the limits the message names (write budget, offset entity) |
| **Act** · hunting / flapping | Raise the cooldown or the minimum on / off time, or widen the deadband / hysteresis |
| **Act** · off target | The blueprint cannot reach the target: check the curve, the target and whether another blueprint or a person keeps changing the same setting |
| **Paused** | Another blueprint has control; *Give it control* if you want this one |

![A blueprint that needs a change (dark theme)](images/blueprints/control-act-dark.png)

Two alerts, sent through the notify setup in **Configure →
Notifications** and listed in [Alerts](ALERTS.md), link to the Control tab:

| Alert | When | What you do |
|---|---|---|
| `blueprint_manual_change` | Someone changed by hand what a blueprint writes (last 30 minutes) | Change the blueprint's settings instead, or turn it off while you change things by hand |
| `blueprint_hunting` | A blueprint reverses (3 times in 48 h) or switches too often (8 times in 24 h) | One step calmer: longer cooldown or minimum time, wider deadband or hysteresis |

## Best practice

- **One change at a time.** Change one setting, then wait two cooldowns or
  a day before the next.
- **Start calm.** Use the defaults or the values in the Control tab; a
  shorter cooldown or a smaller hysteresis is rarely better.
- **Set the home profile** (Configure → Home profile: heating system,
  screed thickness): the suggestions follow it.
- **Use a good room temperature.** An average of a few rooms, not the
  sensor next to the radiator or in the sun.
- **Keep the learning phase clean.** In the first weeks pause the trim
  (Learning phase guard or *pause while learning*).
- **Don't fight a blueprint by hand.** While one controls a setting,
  change the blueprint, not the setting. Turn it off first if you want to
  steer yourself.
- **One blueprint per job.** Room start / stop switches the heating on and
  off, the comfort trim sets the water temperature: they work together
  (the trim waits while heating is stopped). The start / stop and the
  turnover guard both switch the heating: use one of them. The tab keeps
  only one of two exclusive blueprints writing anyway.
- **Keep the safeguards.** Frost guard 2 °C or higher, minimum on / off
  times 45-60 min or more, write budget minimums.
- **Move a lasting offset into the curve.** When the trim sits at the same
  offset for weeks, write it into the curve (curve sync) and let it work
  around 0.
- **Re-import after an update** and read the blueprint's changelog (in its
  guide).

## Risks

| Risk | What can happen | What the blueprints do | What you do |
|---|---|---|---|
| Writing to the wrong entity | An absolute water temperature treated as an offset | Refuse any "offset" outside -10..+10 K and tell you | Check `controls` once; pick the deviation entity |
| Too cold rooms | Steps down too far | 1 K per cooldown, lowest offset, minimum water temperature | Start with -3..+3 K and a deadband of 0.3-0.5 K |
| Fighting the floor's inertia | Oscillating offsets | Cooldown (3 h), deadband, steady-state gate | Longer cooldown for thick screed |
| Short cycling from start / stop | Compressor wear, lower COP | Minimum on / off times, only above the turnover point, hysteresis | Keep the minimums at 45-60 min or more |
| Frozen pipes / cold house | Heating off in frost | Frost guard: never stops at or below it, starts again | Keep the frost guard at 2 °C or higher |
| Hot water stops | Heat pump switched off entirely | Thermostat is the default control | Prefer the thermostat or a zone switch over the main switch |
| P1/P2 bridge overload | Writes refused, bus errors | Write budget minimum (20, 50 for field settings) | Keep the minimums |
| Controller permanent memory (EEPROM) wear | Field settings 1-00..1-03 wear out | Manual script only, changed points only, at most every 7 days | Run it a few times per season at most |
| ESPAltherma v2 flash wear / stale targets | Writes stored in flash, target stays after Home Assistant stops | For temperature targets, confirm working memory; the target is refreshed every 10 min | In ESPAltherma, Settings → Experimental: tick *Keep the targets in the unit's working memory only* and set *Release a held target after* to 30 minutes (more than the 10-minute refresh) |
| Onecta cloud limits | Rate limiting, delays | At most one offset step per cooldown | Keep the cooldown at 2 h or more |
| Curve learning polluted | Wrong heating-curve advice | Learning phase guard, *pause while learning* | Use one of them in the first weeks |
| Warranty / installer settings | Changes to how the installer set up the unit | Only the curve sync touches field settings, by hand | Ask your installer before changing field settings |

The blueprints are provided as they are, without any warranty; you stay
responsible for your heat pump. Turn an automation off (or delete it) to
stop it at once: Daikin Cycle ML then puts back the value it changed (see
[Fail-safe release](#fail-safe-release)).

## Fail-safe release

Daikin Onecta keeps an offset or setpoint after Home Assistant stops. A
step left at +3 K by a crash would run for days. Since
[#646](https://github.com/elRadix/daikin_cycle_ml/issues/646), every value
a blueprint writes away from its normal setting is **held**: Daikin Cycle
ML remembers the value and the value to return to (the old value of the
first write, or the blueprint's `restore`).

It puts the value back:

| When | Reason in the log |
|---|---|
| The automation is turned off | `disabled` |
| The automation is deleted (after 3 minutes, so a reload of your automations does not count) | `removed` |
| Home Assistant stops | `shutdown` |
| The ESPAltherma / P1/P2 source has been stale for two checks in a row | `source_stale` |
| The blueprint's maximum hold time (`max_hold_h`, for a boost) has passed | `max_time` |
| The automation has not reported for 7 days | `silent` |
| You call `daikin_cycle_ml.release_control` | `service` |
| You remove the integration | `uninstall` |
| Summer or cooling starts and a space-heating blueprint holds the value ([season](#season-summer-and-cooling)) | `season` |

- Held values are checked every minute.
- A value a person changes in Home Assistant is theirs: it is no longer
  held and never put back.
- A curve sync (field settings 1-00..1-03) is a change you asked for and
  is never held.
- A restore that fails (the cloud or the bridge did not answer) is tried
  again at the next check; one that cannot work (an entity without a
  matching service) is logged and dropped.
- The `control` sensor lists every held value (`held`: entity, value,
  normal value, since when, maximum hold time) and the last releases
  (`released`). Each restore also shows in the control log as a
  *release* of the blueprint, so it is not counted as a change from
  outside.

Release everything now:

```yaml
action: daikin_cycle_ml.release_control
```

Add `automation:` or `entity:` to release only what one automation or
entity holds.

The Efficiency card's Control tab lists the held values at the top, with
a **Release all** button (an administrator) and the last releases with
their reason.

## Advice first

Since [#645](https://github.com/elRadix/daikin_cycle_ml/issues/645) a
blueprint can report what it **would** do instead of writing it. It calls
`report_action` with `kind: advice`:

| Field | Example |
|---|---|
| `action` | `Raise water +1 K`, `Heat the tank` (empty: no advice now) |
| `best_time` | `13:30-15:00` or `now` |
| `why` | `room 0.8 K below target, outdoor 2 °C` |
| `expected_kwh`, `expected_cost` | the saving when it is followed |
| `lost_kwh`, `lost_cost` | what was lost because the moment has passed |
| `confidence`, `confidence_reason` | `high` / `medium` / `low` and why |
| `comfort`, `comfort_k` | the effect on the room or tank in words, and in K for the room |
| `expires_h` | how long it applies (default 6 h) |
| `no_advice_reason` | with an empty `action`: why there is no advice |

- An advice writes nothing and does not make the blueprint a controller
  of the heat pump: the `control` sensor stays on *manual* while a
  blueprint only advises.
- **Mode.** Every official blueprint has a *Mode* input (comfort trim
  1.7.0, start / stop 1.3.0, turnover guard 1.5.0, learning guard 1.2.0,
  curve sync 1.3.0). *Act* (the default) works as before. *Advise only*
  changes nothing and reports what it would do, once per change: the
  step or switch, `best_time` `now`, why (the measured values), the effect
  on the room (`comfort`, `comfort_k`) and the confidence. When the reason
  is gone it reports "no advice" with the reason. The curve sync's
  *Propose only* lists the field settings it would change (old → new) in a
  message and as advice, and says when it cannot write them now.
- **Ask** (comfort trim 1.8.0, start / stop 1.4.0, turnover guard 1.6.0,
  learning guard 1.3.0): like *Advise only*, and the advice
  (`ask: true`) goes out as one notification with **Apply** and
  **Dismiss** (mobile app actions `DCM_ADVICE_APPLY|<id>` /
  `DCM_ADVICE_DISMISS|<id>`; a notify entity such as Telegram gets the
  text, and with no target a persistent notification). Apply, or the
  card's Apply button (`daikin_cycle_ml.approve_advice`), marks the
  advice **approved** and runs the automation at once; the blueprint
  applies exactly the approved step, which marks it followed. A different
  step needs a new Apply. Quiet hours hold the question back (the advice
  stays in the card).
- **Daily digest** (opt-in, Configure → Notifications → Quiet hours and
  status updates, *Daily advice digest*): at 18:00 the open advice and
  this week's score in one message, quiet hours respected.
- A new advice of the same automation replaces the open one.
- A write reported by the same automation while its advice is open marks
  the advice **followed**.
- **No advice** is recorded with its reason, so the score never counts
  silence as agreement.
- **Shadow score.** After it expires every advice is checked against
  what happened. For the room blueprints (comfort trim, start / stop,
  turnover guard) it is right when the advised direction (`comfort_k`)
  was what the room needed: warmer when the room was more than 0.5 K
  below target, cooler when above, nothing when on target. Advice of
  other kinds stays *unscored* until its measurement exists.
- The `control` sensor shows the open advice (`advice`) and the score over
  7 and 30 days (`advice_score`: advice, followed, dismissed, scored,
  right, saved and missed kWh / cost).
- **In the Efficiency card** the Control tab lists the open advice under
  *Advice*: the action, the best time, the saving (or what is lost), the
  confidence and why, with the automation it comes from, and a line with
  this week's score. An administrator can **dismiss** an advice
  (`daikin_cycle_ml.dismiss_advice`): it is not followed and not counted
  as missed, but still scored afterwards.

## Write budget and priority

Since [#646](https://github.com/elRadix/daikin_cycle_ml/issues/646) the
integration counts every write a blueprint reports, per backend, over the
last 24 hours.

| Backend | Writes per 24 h for blueprints | Why |
|---|---|---|
| Daikin Onecta | 40 | Daikin allows 200 calls a day per account (and 20 a minute); the Onecta integration's own polling uses about 55 % of them with its defaults, and a write is followed by a refresh |
| P1/P2 | 288 | one write every 5 min at most; the bridge's own write budget is checked by the blueprint as before |

ESPAltherma has no write budget: its firmware protects the unit itself. A
target goes into the unit's working memory at once and into its permanent
memory only after 30 s unchanged and at most every 5 minutes (never with
*Keep the targets in the unit's working memory only*); the ESP keeps only
the thermostat relay state in its own flash, once per switch.

- **Onecta account.** Enable the Onecta diagnostic sensor *Rate limit
  remaining day* (Settings → Devices & services → Daikin Onecta → the
  account device → Sensors; it is disabled by default). Daikin Cycle ML
  then reads the calls the account has left today and holds the
  blueprints back while 20 or fewer are left (plus the reserve), so the
  Onecta integration keeps polling and the Daikin app keeps working.
- **Reserve.** Every backend keeps at least 2 writes, or one per value a
  blueprint holds, for the [fail-safe release](#fail-safe-release). A
  release by the fail-safe counts as a write of the reserve.
- **Shares.** What is left is shared between the enabled blueprints that
  write to that backend, by priority (below). A blueprint that used its
  share waits until its oldest write is 24 h old.
- **Priority.** When blueprints disagree, a fixed order decides:

| Order | Class | Blueprints |
|---|---|---|
| 1 | safety | learning phase guard, frost and dew point guards |
| 2 | comfort | minimum / maximum room, hot water by a set time |
| 3 | capacity peak | capacity-tariff peak (BE) |
| 4 | solar | solar boost |
| 5 | price | cheap hours, hybrid price |
| 6 | efficiency | comfort trim, turnover guard, start / stop, curve sync |
| 7 | hot water | hot water slot |

  A blueprint that holds a value away from normal (see
  [fail-safe release](#fail-safe-release)) holds back every blueprint of a
  lower class that writes the same entity, until it releases it. Two
  blueprints of the same class follow the rules in
  [Who controls the heat pump](#who-controls-the-heat-pump).
- **Never a silent skip.** A held-back blueprint is listed in `blocked`
  (the blueprints read it and do not write) and gets one advice line per
  cause, for example *held back by Learning guard until 15:30* or *write
  budget used on Daikin Onecta*. The `control` sensor shows `budget` per
  backend and `held_back` per automation.

### Season: summer and cooling

The space-heating blueprints only work in the heating season
([#646](https://github.com/elRadix/daikin_cycle_ml/issues/646) §8). The
integration decides the season every minute:

| Season | When | What happens |
|---|---|---|
| heating | the default | every blueprint may act |
| summer | the last 2 complete days both had a mean outdoor temperature at or above the heating limit, and today is not more than 3 K colder | hot water only |
| cooling | the unit cools: its mode is cooling, or an Onecta climate entity is set to *cool* | hot water only, and no blueprint sets *heat* |

The heating limit is the house's learned turnover (the outdoor
temperature where it stops needing heat, Building card) when it lies
between 10 and 22 °C, else 16 °C. Only complete days decide summer, so the
season changes at most once a day; one cold day brings heating back.

In summer and while cooling, the comfort trim, turnover guard, start /
stop, solar boost, cheap hours and hybrid price blueprints are held back
(reason `season`, one advice line: *paused for the summer: hot water
only*), and every value they still hold is put back by the
[fail-safe release](#fail-safe-release) with reason `season`. The learning
phase guard, smart hot water and the curve sync keep running. The
`control` sensor shows `season` (`season`, `reason`: `warm_days`,
`cold_day`, `too_few_days` or `unit_cooling`, `limit_c`, `limit_source`,
`days`), and the blueprints read it under `automation.season` of the
cycle state sensor.

These season rules do not enable active cooling. Before adding cooling
control, each affected zone needs a trustworthy room temperature and
humidity source, an identified cooling actuator, and a fail-safe that
stops cooling control when sensor data or actuator ownership is uncertain.

## Ready and backtest

Before you enable a blueprint, the `control` sensor shows two things for
every blueprint ([#646](https://github.com/elRadix/daikin_cycle_ml/issues/646)).

**Readiness** (attribute `readiness`): *ready 3 of 4*, with what is
missing and where to set it.

| Item | Needed by | Where |
|---|---|---|
| `room_sensor` | comfort trim, room start / stop | Configure -> Sensors |
| `control_entity` | all | Daikin Onecta, P1/P2 or ESPAltherma v2 (found on its own) |
| `heat_loss` | comfort trim, turnover guard | published after 14 heating days (Building card); until then the home profile or the datasheet stands in (`fallback`) |
| `history` | comfort trim, turnover guard, room start / stop | 14 finalised days |

**Backtest** (attribute `backtest`, every 6 h): what the blueprint would
have done over your last 30 days, with the settings that suit your house.

| Field | Meaning |
|---|---|
| `kwh_saved`, `pct` | Electricity saved against the heating electricity of those hours (negative = it would have cost more) |
| `writes`, `writes_per_day` | Changes it would have sent |
| `cold_hours` | Hours with the room more than 0.5 K under the target while it acted |
| `room_effect_k` | Comfort trim only: the mean room change its offset would have caused (steady state) |
| `room_per_k`, `reversals` | Comfort trim only: how far one 1 K step moves your room, and how often the trim would have turned back. A room that moves much more than the deadband per step makes any trim alternate: widen the deadband or lengthen the cooldown |
| `reason` | Why there is no figure: `no_hours`, `no_room`, `no_target`, `no_heat_loss`, `no_saving_role` (Learning guard) |

Your recorded room and outdoor series are played back. The comfort trim
judges the room its own offset would have made (the steady-state shift,
without the floor's delay), waits two cooldowns before it turns back and
narrows its range after each reversal, like blueprint 1.6.0. The guards
act on the series as they were. The comfort figures are estimates. The
comfort trim saving uses the Carnot ratio (as the control ledger does),
the turnover guard counts the heating it would have switched off, room
start / stop only the overshoot heat (heat loss x overshoot / COP).

The Efficiency card's Control tab shows both under every blueprint:
*Ready 2 of 4. Missing: ...* with where to set it, and *Backtest, last 30
days: would have saved ...* or why there is no figure.

### Preview a blueprint before installing

In **Efficiency → Control → Add blueprints**, the read-only preview appears
on supported catalog entries even before you create an automation. The
historical potential is an open-loop estimate, not savings measured on your
heat pump. A negative estimate means the model predicts higher consumption;
if the data or model cannot produce a figure, the card says so.

The trial also shows days with suitable data and days scored, where available.
Neither figure counts days since installation. There is no equivalent
pre-install trial for some blueprints. When the card says *Preview only*, none
of this evidence transfers to the installed automation's Act checks. Install
in Advise and let that automation build its own evidence. The preview does
not install, enable, or run the blueprint.

**The act gate** ([#653](https://github.com/elRadix/daikin_cycle_ml/issues/653)).
A blueprint that writes to the heat pump (comfort trim 1.9.0, mild-weather
guard 1.7.0, room start / stop 1.5.0) acts, or asks, only when:

1. its checklist is complete;
2. its backtest has a figure;
3. it ran at least 14 days in Advise (counted from its first advice);
4. at least one of its advices has been scored.

Until then **Act** and **Ask** run as **Advise**: it writes nothing and
reports what it would do. The `control` sensor publishes the gate per
automation (attribute `act_gate`, and `act` on its `blueprints` row):
`allowed`, `reasons` (`readiness`, `backtest`, `advise_days`,
`shadow_score`, in that order) and `advise_days` / `need_days`. Once the
14 days and the score are done they stay done, because a blueprint that
acts no longer reports advice; the checklist and the backtest are checked
every time. An automation not heard from for 35 days starts over. The
learning phase guard only switches other automations off and is not
gated. An older Daikin Cycle ML without `act_gate` leaves the mode as
chosen.

**Upgrading from v1.40.x.** An automation that already wrote to the heat
pump before it ever reported an advice (a comfort trim, mild-weather guard
or room start / stop that ran on v1.40.x) is *grandfathered*: after you
update its blueprint it keeps acting, with `grandfathered: true` in its
gate; the season, write budget, priority and fail-safe release still
apply. A new automation, and every new solar boost, Efficient Heating Timing
or smart hot water, starts in Advise. Keep your blueprints and
automations: **Update** on the Efficiency card replaces the blueprint and
keeps your inputs. The days in Advise survive a restart. Beta testers:
see [BETA.md](BETA.md).

**Where the blueprints come from.** This beta serves its own blueprints
from the `beta` branch: the card's **Update** and import links, the
import buttons in this guide and the `source_url` in each file (Home
Assistant's *Re-import*) all point there, so a re-import never puts the
stable version back. Stable releases point at `main`.

## The house settings

The `control` sensor knows the settings that suit your house (home
profile: heating system, screed, learned turnover point). From comfort
trim 1.3.0, room start / stop 1.2.0 and mild-weather guard 1.4.0 the
blueprint reads them at every run: the input **Use the house settings**
is on by default, and the values you fill in are only used when it is
off or Daikin Cycle ML is not there ([#625](https://github.com/elRadix/daikin_cycle_ml/issues/625)).

Each automation gets its own copy. When it keeps reversing itself (a
trim that hunts, a start / stop that flaps), Daikin Cycle ML makes its
copy one step wider, at most once per two days and four steps in all:

| Blueprint | One step wider | Limit |
|---|---|---|
| Comfort trim | cooldown × 1.5, deadband + 0.1 K | 12 h, 0.8 K |
| Room start / stop | hysteresis + 0.1 K, minimum on / off time + 15 min | 1.0 K, 180 min |
| Mild-weather guard | hysteresis + 0.2 K, minimum hold + 15 min | 2.0 K, 180 min |

After two quiet weeks it goes one step back. The hunting alert names the
new values. The control sensor shows them under `tuned` (per automation)
and `blueprints.<automation>.level`.

With **Use the house settings** off, the Efficiency card (Control →
the blueprint's row) says how many of its values differ, and **Sync house
settings** writes them into the automation after you confirm (an
administrator; automations made in YAML say where to change them).

## Updating a blueprint

The Efficiency card (Control → **Blueprint updates**) compares the
installed official blueprints with the versions of this Daikin Cycle ML
release and offers **Update to X.Y.Z** (an administrator). It imports the
file of the release tag, checks its version and saves it over the old
one; Home Assistant then reloads the automations that use it, which keep
their settings. The card updates only a uniquely identified official
installation with a matching stored source and standard local path
(`elRadix/` or `daikin_cycle_ml/`). Other copies, missing source
metadata, and ambiguous installations are left untouched. To update a
specific copy, inspect its source in Home Assistant and re-import it
there if appropriate.

Each blueprint also carries its `source_url`. **Settings → Automations &
scenes → Blueprints → ⋮ → Re-import blueprint** fetches the newest
version; your automations keep their settings. Read the blueprint's own
changelog first (linked from its guide in [the table](#the-blueprints)): a
new setting gets a safe default.

## Troubleshooting

| Symptom | Check |
|---|---|
| *No Daikin Cycle ML sensor found* | The integration is loaded and its **Cycle state** sensor exists and is enabled; with two heat pumps select it in the blueprint |
| Nothing happens | The automation's **Traces** show each value (`room`, `backend`, `offset_entity`, `step`, `up_ok`, `down_ok`, `cooldown_ok`) and why a step was 0 |
| The backend is `none` | `controls.backends` is empty: no Onecta, P1/P2 or ESPAltherma control entity was found; select the entity in the blueprint |
| *LWT trim cannot work on this unit* / no offset entity (Madoka, room thermostat) | `controls.unit_control.trim` is `room_thermostat` (the unit steers on its own room sensor, [C-07]=2: the trim still writes since 1.5.1 and warns once, #666) or `fixed_setpoint` (no heating curve, so no offset). Set the control method to leaving water ([C-07]=0) and the setpoint mode to weather dependent at the unit, or use **Room start/stop**: it switches the Onecta room thermostat (the climate entity of the heating zone; leave *Thermostat* empty and it is found). Selecting an offset entity in the blueprint overrides the check |
| Steps never go up | `safe_to_adjust` is off: no heating run of 15 minutes yet, a defrost, or hot water |
| No message on the phone | Configure's notify target, quiet hours; test with `daikin_cycle_ml.send_test_notification` |
| Room start / stop does not start heating again | It was switched off by a person; switch it on yourself once |
