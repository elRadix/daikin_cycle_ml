# Entities

Every sensor, binary sensor, service and repair issue of Daikin Cycle ML.
Automations to copy: [Recipes](RECIPES.md).

## Contents

- [1. Overview](#1-overview)
- [2. Sensors](#2-sensors)
- [3. Binary sensors](#3-binary-sensors)
- [4. Entity ids and languages](#4-entity-ids-and-languages)
- [5. Services](#5-services)
- [6. Repair issues](#6-repair-issues)

## 1. Overview

| Kind | Count | Notes |
|---|---|---|
| Sensors | 60 | 3 only on hybrid installs |
| Binary sensors | 22 | 2 only on hybrid installs; 4 are off by default |
| Services | 19 | Developer tools → Actions, or in automations |
| Repair issues | 14 | Settings → System → Repairs |

- All entities belong to one device per heat pump (one config entry each).
  With several heat pumps, every service takes `entry_id`.
- Hybrid-only entities are created only when the source is an EVLQ hybrid.
- Off by default (diagnostic): `dhw_installed`, `boiler_operation_demand`,
  `boiler_dhw_demand`. Enable them on the device page.
- Attributes that grow with time (`daily_summary_recent`,
  `cop_curve_recent`, `alerts_today`, `hp_specs`, `heating_curve_advice`, `building_heat_loss`)
  are not written to the recorder; the cards read them live.
- `*_today` values cover the calendar day and survive a restart.

## 2. Sensors

Entity ids are shown for an English install
(`sensor.daikin_cycle_ml_<key>`), see [§4](#4-entity-ids-and-languages).

### 2.1 Cycles

| Key | Unit | Meaning |
|---|---|---|
| `cycle_state` | | `idle` or `running`. Its attributes `entity_map`, `controls` and `automation` feed the [blueprints](BLUEPRINTS.md#how-the-auto-detection-works) (the first two are not recorded). `automation.dhw_boost` (#642): is the planned hot-water boost due now (`want`) and why not (`reason`: `no_plan`, `not_yet`, `done`, `tank_hot`, `defrost`), with the plan's temperature `target_c`. `automation.dhw_move` (beta.2, Smart hot water 1.1.0): move the reheat in the Onecta schedule or put it back (`want`: `move`, `restore`, `drop` (changed in the Onecta app: kept, nothing written) or null; `reason`: `no_onecta`, `no_plan`, `no_block`, `read_only`, `overlap`, `too_late`, `stale_read`, `held`, `cancelled`, `ended`, `changed`), the water heater (`entity`) and held key (`key`, `<water heater>#schedule`), `active`, the move (`from`, `to`, `end`, `weekday`, `start_ts`, `until_ts`, `target_c`), `temp` (`want`, `reason`, `target_c`: the hot-water target while the moved reheat runs) and `plan`. The Daikin schedules themselves (moved, and the original to write back) are in the separate attribute `dhw_schedule_write` (not recorded). `automation.solar_boost` (#641): is today's solar boost window open now (`want`, `reason`: `no_plan` or the plan's reason, `not_yet`, `done`, `defrost`), the window (`boost`: start, end, `extra_k`, `boost_kwh` after the learned `size_factor`, text) and the battery's charge (`soc`). `automation.price_shift` (#643): which of today's pre-heat / coast windows of the house plan is open (`want`: `preheat`, `coast` or null, `reason`: `no_plan`, `no_action`, `not_yet`, `done`, `solar` (the solar boost wins), `defrost`) and the window (`kind`, start, end, `minutes`, `saving_cost`, text) |
| `control` | | Who controls the heat pump ([#574](https://github.com/elRadix/daikin_cycle_ml/issues/574)): `native`, `native_ready`, `native_wait` or `native_blocked` for the built-in functions, `manual` (no automatic control), and `blueprint`, `mixed` or `external` for older automations ([states](BLUEPRINTS.md#who-controls-the-heat-pump)). Attributes: `verdict` (worst of the active blueprints), `active`, `controllers` (per automation: blueprint, version, role, entities, `last` per kind, `paused`, `cooldown_h`, `target`, `recent`, `verdict`, `reason`, counts; for the comfort trim `response`: `lag_h`, `reverse_ok`, `last_sign`, `damping_k`, `hold_until`, `trend_kph`, [#659](https://github.com/elRadix/daikin_cycle_ml/issues/659)), `blueprints` (every automation / script using an official blueprint: `enabled`, `allowed`, `blocked_by`, `verdict`), `blocked`, `controlled_entities`, `manual_changes_24h`, `external_changes_24h`, `readbacks_24h` (P1/P2 reporting a recent write back), `changes`, `suggestions`, `tuned` (per automation: the house settings, wider after it hunted, [#625](https://github.com/elRadix/daikin_cycle_ml/issues/625)), `blueprints.<automation>.house` / `level` / `sync` (reads the house settings; tuning steps; inputs that differ), `blueprint_catalog` (version and import URL of every official blueprint in this release), `room_target_mismatch` (room input is an average, target one room's setpoint, #659), `unit_control` (control method, setpoint mode and whether the comfort trim can work on this unit, [#629](https://github.com/elRadix/daikin_cycle_ml/issues/629)), `held` (values a blueprint holds away from normal: entity, value, normal, since, `held_h`, `max_until`) and `released` (the last 10 restores with their reason, [#646](https://github.com/elRadix/daikin_cycle_ml/issues/646)), `advice` (the open advice per automation, and the latest *no advice* with its reason), `advice_log` (up to 30 recommendations within 35 days, latest first; outcomes score advice rather than measure savings, not recorded) and `advice_score` (`7d` / `30d`: advice (one per time window), no advice, `withdrawn` (windows the planner withdrew), followed, scored, right, `right_pct`, `unscorable` with `unscorable_reasons` such as `fixed_tariff` ([#1468](https://github.com/elRadix/daikin_cycle_ml/issues/1468)), saved and missed kWh / cost, [#645](https://github.com/elRadix/daikin_cycle_ml/issues/645)), `budget` (per backend: writes used in the last 24 h, `limit`, `reserve` for the fail-safe release, `left`, `account_left` (Onecta: the account's calls left today from its *Rate limit remaining day* sensor, else null), `by` automation, `shares`, `next_free_ts`) and `held_back` (per automation: `reason` season / priority / budget / reserve / account, `by`, `until`; a held-back blueprint is in `blocked` and its row in `blueprints` has `until`, [#646](https://github.com/elRadix/daikin_cycle_ml/issues/646)), `season` (heating / summer / cooling with `reason`, `limit_c`, `limit_source` and the complete `days` used; in summer and while cooling the space-heating blueprints are held back, [Blueprints](BLUEPRINTS.md#season-summer-and-cooling)), `readiness` (per blueprint: `ready` of `of`, `complete`, `missing`, the `items` with key, ok, where, fallback, and whether its `backtest` has a figure) and `backtest` (the last 30 days replayed per blueprint: kWh and % saved, writes, cold hours, reason; the `settings` used, `target`, `history_days`, [Blueprints](BLUEPRINTS.md#ready-and-backtest)), `act_gate` (per automation: `allowed`, `reasons` readiness / backtest / advise_days / shadow_score, `advise_days`, `need_days`, `gated`; Act and Ask run as Advise until `allowed`, also on its `blueprints` row as `act`, [#653](https://github.com/elRadix/daikin_cycle_ml/issues/653)) (`controllers`, `changes`, `controlled_entities`, `tuned`, `blueprint_catalog`, `readiness`, `backtest`, `act_gate` not recorded) |
| `current_cycle` | | The run in progress: mode, start, duration, live score |
| `last_cycle` | score | Quality (0-100) of the last closed cycle; attributes below |
| `cycles_today` | | Cycles started today, short transient runs included (`non_transient_cycles_today` without them). The daily summary's `runs` also counts a run carried over from yesterday; `compressor_starts_today` (native) counts every start the unit reports, restarts inside a run included |
| `quality_today` | score | Mean quality of today's cycles |
| `compressor_starts_today` | | The daily and hourly counts each prefer the unit's own counter. `starts_last_hour_source` identifies the source. Firmware can count restarts during defrost within one heating run. `computed_count`, `computed_starts_last_hour` and `per_mode` use detected runs, including the open run and excluding mode splits and pump pulses. |
| `learned_thresholds` | min | The short-run threshold in use (learned, never below half the configured value); attributes `short_run_learned_min`, `good_off_min`, `target_cycles_per_day` |
| `alerts_today` | | Alerts sent today; attributes per alert type with times, and per alert the text in every language (`texts`, #1579) |
| `daily_summary_recent` | | Days with data; attributes `days` (per day and mode), `totals_by_mode`, `events_by_day` (backup heater minutes, defrosts) |
| `source_health` | s | Seconds since the source last updated |

**`last_cycle` attributes:** `start_ts`, `end_ts`, `duration_min`, `mode`,
`dt_avg_k`, `dt_max_k`, `rps_avg`, `rps_max`, `outdoor_temp`,
`thermal_kw_avg`, `buh_used`, `buh_min`, `defrost_used`, `defrost_min`,
`quality_penalties` (points per reason, see [ML](ML.md)) and `cluster`.

### 2.2 Runtime and energy

| Key | Unit | Meaning |
|---|---|---|
| `runtime_compressor_today` | s | Compressor runtime. With the ESPAltherma firmware counter (`source: native`) the state is that counter and `heating_s` / `dhw_s` / `cooling_s` are scaled to it; `detected_s` is the total of the runs DCM detected. `cycle_count` and `avg_cycle_s` cover the closed runs that started today, without transient LWT-sampling pulses (those count in `cycles_today`) |
| `runtime_buh_today` | s | Backup-heater runtime. `buh_energy_kwh_est`: from the backup-heater meter when one is set (`buh_energy_source: power_meter`), else step time × the step powers in Configure (`computed`). The configured meter's estimate only adds time between sufficiently recent power reports (up to five minutes old); stale or missing readings hold the accumulated estimate rather than substituting zero or filling the gap when the meter returns. The backup-only `buh_meter_w` diagnostic is unknown until a valid report returns; a real zero is shown as zero. Combined electrical power and COP retain their existing calculation paths. `defrost_s` / `outside_defrost_s`: the part during a defrost and the 15 minutes after it (water protection, nothing to act on) and the rest; the cards, reports, the `buh_excessive` alert and the cycle score judge only the rest. With fresh, complete ESPAltherma composite readings from a matching ETVX12S23EJ6V, a confirmed stopped water loop after circulation does not add step runtime. This only changes the DCM-computed fallback and step split, not the equipment runtime total, raw heater status or safety checks. It does not infer that a heater is absent. |
| `defrost_count_today` | | Defrosts. The first valid equipment count or positive DCM count selects the source for the Home Assistant day. Missing equipment counts and same-day decreases are unknown, not resets. The attributes expose both observed counts when available; the Daily Summary explains a same-day decrease without displaying stale counts. |
| `defrost_duration_today` | s | Time in defrost |
| `duty_cycle_today` | % | Share of the day the compressor ran |
| `electrical_energy_heating_today` | kWh | Electricity for heating |
| `electrical_energy_dhw_today` | kWh | Electricity for hot water |
| `electrical_energy_cooling_today` | kWh | Electricity for cooling |
| `electrical_energy_total_today` | kWh | All electricity |
| `thermal_energy_heating_today` | kWh | Heat delivered for heating |
| `thermal_energy_cooling_today` | kWh | Cooling delivered |

For today's defrost count, compressor starts, compressor runtime and backup-heater runtime, the first valid equipment reading (including zero) or positive calculated reading selects the source for that Home Assistant day. A missing equipment reading or a decrease is unknown, not a reset. After an ordinary reload or a Home Assistant restart with saved restore data, the same source remains selected for the same day. Separately observed values may still be available as named attributes. This does not correct historical Recorder totals.

The energy sensors are `total_increasing` and reset at midnight: the
Energy dashboard reads them directly.

For a verified, unassisted space-heating interval with fresh, independently
reported electrical meter data but rejected legacy heat/COP accounting,
the electrical attributes and cards can show additional recorded electricity
once the new observation is committed. The numeric total-increasing states
used by Recorder and the Energy dashboard remain unchanged: withdrawing
a supplemental total after a calendar change must not be interpreted by
Recorder as a meter reset. This initial scope is limited to the supported
composite telemetry route; separate-meter, hybrid, backup-heater, unknown-mode,
and unverifiable intervals are not reconstructed. New attributes
`heating_unpaired_el_kwh`, `heating_unpaired_duration_s` and
`heating_observed_el_kwh` (also `total_` equivalents) distinguish the extra
electricity, its observed seconds, and the sum of legacy booked and additional
electricity. Their absence means no additional observation; a zero value with
positive duration is a real observation. Existing `*_el_kwh` and `*_th_kwh`
attributes and paired COP inputs retain their original semantics. Reports
show additional observations separately from their legacy historical metrics;
no past interval is inferred or rewritten. Uncommitted observations may be
lost on interruption; there is no attempt to book energy over downtime.

### 2.3 Live power

| Key | Unit | Meaning |
|---|---|---|
| `thermal_power_live` | kW | Heat output now: flow × 4.18 × ΔT / 60, else power × COP. Attributes: the inputs (`input_power_w`, `input_cop`, `input_flow_lmin`, `input_dt_k`, `input_rps`, `calculation_source`) and live temperatures (`lwt_c`, `lwt_after_buh_c`, `return_c`, `outdoor_c`, `lw_setpoint_c`, `room_c`, `room_setpoint_c`, `refrigerant_liquid_c`); `lwt_tracking` (#623): the last hour of settled heating (`hold`, `gap_k`, `collected_min`, `rps`), read by the Performance card |
| `electrical_power_estimated` | W | Electrical input now (diagnostic). `source`: `power_meter`, `espaltherma_v2_stats`, `inverter_estimated_v1` or `none`; see [Configuration](CONFIGURATION.md) for the priority |

With separate main and backup power meters, the live total is unknown whenever either reading is missing, invalid, or expired. The `split_power` attributes require explicit power units and report two individually fresh readings (up to 120 seconds old), not a simultaneous measurement. The separate `buh_meter_w` diagnostic reports the backup meter on its own with its 300-second freshness window and accepts a legacy unitless watt reading. A separately configured, fresh COP can still be displayed on its own; it does not turn a missing total into heat. DCM does not divide by the main reading alone when the total is unknown. Cards check expiry when they redraw; an idle screen does not guarantee its own expiry redraw without Home Assistant updates. The raw `input_power_w` and `input_cop` attributes are unchanged for legacy consumers. The live presentation does not recalculate stored energy or COP.

### 2.4 COP

| Key | Unit | Meaning |
|---|---|---|
| `cop_today` | COP | Heating COP today, from every COP sample since midnight |
| `cop_combined_today` | COP | Heating, hot water and cooling together today: the day's heat divided by its electricity (hybrid: mean of the samples without the boiler) |
| `cop_mean_day`, `cop_mean_week`, `cop_mean_month` | COP | Mean **heating** COP over 24 h, 7 and 30 days (hot water and cooling are left out of the state and have their own sensors), from the hourly table (incomplete and outlier hours left out, so the counts differ from `cop_today`); `by_mode` per mode |
| `cop_heating_day` / `_week` / `_month` | COP | Heating COP per period (own mode only) |
| `cop_dhw_day` / `_week` / `_month` | COP | Hot-water COP per period |
| `cop_cooling_day` / `_week` / `_month` | COP | Cooling COP per period |
| `cop_curve_recent` | | Hourly COP points of the last 48 h (attribute `points`) |
| `spf_season` | SPF | Seasonal performance factor since the season start month (option) |
| `spf_ytd` | SPF | Since 1 January |
| `scop_running_365d` | SPF | Rolling 365 days |
| `last_month_report` | COP | COP of the last finished month; attributes `period`, `el_kwh`, `th_kwh`, `el_per_dd`, `cop_vs_previous_pct`, `cop_vs_last_year_pct`, `verdict_vs_previous`, `verdict_vs_last_year`, `verdict_by_vs_previous` / `_last_year` (the metrics that are not *good*), `cop_matched_vs_previous_pct` / `_last_year_pct` (COP at the same outdoor temperature, what the verdict judges), `coverage_days` (share of the days with data, 1 = every day), `days_with_data`, `days_in_period` ([Reports](REPORTS.md)) |
| `degree_days_today` | DD | Degree days so far today in your scheme (Configure → Advanced → Season); attributes `today_all` (every scheme), `yesterday`, `season_dd`, `season_since`, `outdoor_mean_today` |
| `heat_per_degree_day` | kWh/DD | Space-heating heat per degree day over the last 7 complete days; attributes `week`, `month` (30 days), `season` and `last_season` (the same stretch one year earlier, with `dd_all`), each with `kwh`, `dd`, `days` |
| `building_heat_loss` | W/K | Heat-loss coefficient UA of the house, fitted from the day rows; unknown until 14 valid days with 6 K outdoor spread; attributes `ua_w_k_learning`, `sigma_w_k`, `gains_w`, `solar_w`, `r2`, `valid_days`, `rejected`, `balance_point_c`, `reason`, `ua_night_w_k` / `nights` (steady-night check), `turnover_c` and `pmin` (heat at minimum compressor speed), `points` (one per valid day, not recorded) |
| `building_peak_load` | kW | Heat needed at the design temperature (option `design_temp_c`, default -7 °C) and 20 °C indoor (`ref_indoor_c`); attributes `at_comfort_kw` at your measured room temperature, `installer_calc_w` / `installer_diff_pct` (Configure → Home profile) and `profile` |
| `building_specific_load` | W/m² | Peak load per m² (needs the option `floor_area_m2`); attribute `class` (passive / very_good / good / moderate / poor) once the fit is precise |
| `heat_forecast` | kWh | Today's expected electricity for heating and hot water ([#547](https://github.com/elRadix/daikin_cycle_ml/issues/547)): the hours so far at their measured outdoor temperature, the rest at the latest one. Attributes: `expected_so_far_kwh`, `actual_so_far_kwh`, `delta_kwh`, `delta_pct`, `heating_so_far_kwh`, `heating_expected_so_far_kwh`, `heating_delta_pct`, `dhw_so_far_kwh` (heating and hot water apart), `progress`, `today_heat_kwh`, `dhw_kwh`, `cop_expected`, `t_out_so_far`, `t_out_now`, `tomorrow_heat_kwh`, `tomorrow_el_kwh`, `tomorrow_cop`, `tomorrow_t_out`, `forecast_error_pct` / `forecast_bias_pct` / `forecast_hit_pct` / `forecast_days` (last 14 days), `yesterday`, `confidence` (learning / low / medium / high), `source` (`persistence`, or `forecast` with a weather entity: then also `rest_t_out`, `tomorrow_sun_h`, `tomorrow_cloud_pct`, `weather_entity`, `weather_error`), `reason`, `learning`, `hourly` (per hour: `t_out`, `heat_exp`, `el_exp`, `el`, `cum_exp`, `cum_el`; not recorded) |
| `building_heat_balance` | kW | Space heat of the heat pump now minus what the house loses now (needs the measured heat loss); attributes `mode` (charging / full / discharging / off / hot_water), `heat_pump_kw`, `house_loss_kw`, `stored_kwh`, `capacity_kwh`, `level_pct`, `keeps_warm_min`, `turnover_c`, `heating_limit_c`, `settled` (thermal battery: underfloor heating and floor area in Configure → Home profile) |

The building sensors, how they are measured and the home profile: [Building](BUILDING.md).

COP values leave out samples flagged by the physics checks, start-up
transients and boiler periods (hybrid / bivalent). Day, week and month
means and SPF include backup-heater time: that is what you pay for.

### 2.5 Against the datasheet

| Key | Unit | Meaning |
|---|---|---|
| `cop_vs_datasheet_pct` | % | Live COP against the datasheet COP at the same outdoor and water temperature; 0 = on spec. Attributes `cop_datasheet_live`, `reference_point`, `reference_distance_k`, `reference_lwt_c`, `defrost_dip`, `not_judged`, `power_estimated`, `band` (`on_spec`, `below_spec`, `critical`; `power_estimated` / `low_output` when it is not judged, #569) |
| `cop_normalized_a7w35` | COP | Your COP scaled to A7/W35 with the datasheet's own ratio |
| `hp_specs` | | Model data in use (diagnostic): datasheet values with their source, your model profile, learned compressor range and maximum heat, `target_dt_k`; with the [P1/P2 bridge](P1P2.md#5-field-settings) also `installer_settings` and `installer_target_dt_k` |
| `cop_degradation_status` | | `none`, `info`, `warning` or `critical` |
| `cop_degradation_week_pct` | % | This week against last week at matching outdoor temperatures; negative = worse. Hours with a defrost or the backup heater are left out (a run up to 3 h with one is left out whole) |
| `cop_trend_30d` | % | 30-day regression trend |

The `cop_vs_datasheet_low` alert fires when the mean of a steady hour of
heating is more than 10 % below spec ([Alerts](ALERTS.md)); never on an
estimated electricity or below 30 % of the rated output (#569).

### 2.6 Heating-curve advice

`heating_curve_advice` states: `keep`, `lower_lwt`, `raise_lwt`,
`no_data`.

| Attribute | Meaning |
|---|---|
| `state_label` | The advice in your language, with the step |
| `step_c`, `delta_c` | Suggested step (1-3 °C) and measured minus optimal water temperature |
| `huidige_lwt`, `optimale_lwt` | Measured and best-COP water temperature for the current outdoor band |
| `huidige_setpoint`, `doel_setpoint` | Setpoint now and suggested |
| `besparing_cop_pct` | Expected COP gain |
| `betrouwbaarheid` | Confidence 0-1 |
| `bucket`, `samples`, `buckets` | Current outdoor band, its samples, all bands |
| `tracking_error` | Setpoint minus the water temperature of the settled hour (see below) |
| `tracking_hold`, `tracking_window` | Why the tracking was not judged (`collecting`, `rising`, `target_raised`, `held_back`), and the time frame behind it (`collected_min`, `gap_k`, `rps`) |
| `room_window` | The room temperature the advice read (`room_c`) and over how many minutes (`collected_min`; none: one live reading, which only guards) |
| `comfort_cap`, `err_indoor` | Comfort guard and room error |
| `reason` | Why: `no_recent_heating`, `dhw_active`, `buh_active`, `within_deadband`, `room_warm_enough`, `room_too_warm`, `room_above_setpoint`, `room_below_setpoint`, `comfort_floor_reached`, `comfort_ceiling_reached`, `unit_tracking_behind`, `low_confidence`, `no_indoor_sensor` |
| `overheating` | Days of the last week whose mean room temperature stayed more than 0.3 K above `comfort_max_c` while the unit heated (`days`, `max_excess_k`) |
| `curve_flatness` | Water temperature spread over the outdoor bands with 20+ samples; `flat` when it changes 2 K or less over 10 K or more of outdoor temperature (a fixed flow temperature) |

Raising is only advised when the room is more than 0.5 K below its
setpoint (or below `comfort_min_c` without a room setpoint); lowering never
while the room is cold.

#623: the advice reads a time frame, never one reading. The water is
judged on the last hour of settled heating (steady heating, from 30 min
into a run, 20 min after a defrost, no backup heater), once it holds 30
minutes of it; below its target it is not judged while it still rises,
after a raised target, or with the compressor under 85 % of its top speed
(the unit holds back on purpose). The room is read over the last hour
(30 minutes at least). A settled room more than 1 K above its setpoint
gets `lower_lwt` (`room_above_setpoint`, 1 °C per 0.5 K, at most 3), also
on a curve equal to its history; more than 0.5 K below gets `raise_lwt`
(`room_below_setpoint`) only when the water was judged to reach its target.
See [Advice](ADVICE.md). A room whose day mean stayed above `comfort_max_c`
in the last 3 days gets `lower_lwt` with reason `room_too_warm`: one step
per 0.2 K above the maximum, 1 to 3 °C. The room comes from `indoor_temp_sensor`, else the
controller's room sensor. Samples taken with the backup heater on are left
out.

#### Two-point curve

Attribute `curve_2pt` of `heating_curve_advice`
([#660](https://github.com/elRadix/daikin_cycle_ml/issues/660), advice
only, every hour): the whole curve to set in the unit (field settings
[1-00]..[1-03]), from the finalised days with an indoor temperature.
Each day gives the outdoor and indoor mean and the mean water
temperature; an emitter law (heat = K × (water - room)^n, n from
`heating_system`: fan coils 1.0, underfloor 1.1, radiators 1.3, mixed
1.2, fitted within 0.15 after 30 days over 8 K) and the house's heat-loss
fit give the water temperature that holds the room target (the room
setpoint, else `comfort_min_c`) at every outdoor temperature. A straight
line through that table is read at -10 and +15 °C and rounded to whole
°C, never below the emitter floor (fan coils 25, underfloor 22,
radiators 28 °C) or outside the unit's water limits ([9-01], [9-00]).

Fan coils and rooms with valves do not follow the emitter law: they
deliver twice the heat at almost the same water temperature. When the law
misses the measured water by more than 1 K and a line through the days is
closer, the days lead (`basis: days`,
[#1572](https://github.com/elRadix/daikin_cycle_ml/issues/1572)): each
day's water, corrected for how far the room was from the target. Colder
than the coldest measured day, the extra heat demand is added at the
emission of those coldest days.

| Key | Meaning |
|---|---|
| `low_ambient_c`, `low_lwt_c`, `high_ambient_c`, `high_lwt_c` | The two points |
| `confidence` | Per point: `measured` (3 days within 3 K), `interpolated`, `extrapolated` |
| `table` | Required water temperature per °C of outdoor temperature |
| `curve_evidence` | `tracking` gives the number of qualified days and the optional setpoint correction (`gap_k`); `trim` gives the days and median logged relative steps (`offset_k`, informational only). See [Configuration §6.5](CONFIGURATION.md#65-which-heating-curve-to-set). |
| `delta_per_5k` | The curve's slope per 5 K |
| `days`, `days_by_band` | Days observed, per 2 K band |
| `fit_days` | Days that enter the fit (with usable heat output); confidence and the span gates count only these (#696) |
| `basis` | `heat_model` (the heat-loss fit), `measured` (the day's space heat) or `days` (the measured water leads) |
| `fit` | `k_kw`, `n`, `residual`, the ΔT against the load; `error_k` and `days_error_k`: how far the emitter law and the line through the days are from the measured water |
| `limited` | Point (`low`, `high`) held at the unit's lowest (`min`) or highest (`max`) water temperature |
| `delivered_gap_k` | How far the measured water stays below the unit's curve (last 14 days since `current_since`, only while the days agree); added to the advice |
| `reason_unknown` | `few_days` (fewer than 14 days, 3 bands or 6 K), `no_heat` |
| `current_curve` | The unit's curve, when a P1/P2 bridge reads [1-00]..[1-03], also next to another data source once the user confirmed that bridge for this heat pump; or typed in (`set_unit_curve`); its outdoor points then replace -10 / +15 |
| `current_state` | `active` (read, weather-dependent), `fixed` (read, but the unit runs a fixed water temperature), `last_read` (cannot be read now) or `manual`. Only `active` and `manual` count in the advice |
| `current_since` | First day of this curve and state; earlier days are not compared with it |
| `bridge_unconfirmed` | `true` when a P1/P2 bridge is there but not confirmed for this heat pump |
| `current_source` | `p1p2` (read from the unit) or `manual` (typed in; a curve that is read replaces it) |
| `delta_at` | Advised minus current, per point (`low`, `high`) |
| `target_c` | The room target the advice holds |
| `points` | Daily points: `day`, `t_out`, `t_in`, `lwt` and `room` (`cool` below the target - 0.5 K, `warm` above + 0.5 K, else `ok`) |

One notification per change (Configure → Notifications, like the
alerts): when the advised curve first becomes confident (at least one
point `measured`) and after that when either point moves 1 °C or more,
at most once a day, with the four field-setting values. The Efficiency
card's Curve tab draws the advised curve, the unit's curve and the daily
points.

#### Forecast trim advice

`recommended_lwt_trim` (K, opt-in: Configure → Home profile →
`lwt_trim_forecast`, or the Efficiency card's Control tab; [#596](https://github.com/elRadix/daikin_cycle_ml/issues/596)): how
many kelvin the leaving water should change from now (0 = keep it),
looking ahead over the floor's response time. Unknown while off or while an input is missing
(`reason_unknown`). *Advise* (shadow mode): nothing follows it, and the
blueprints find it under the key `recommended_lwt_trim_shadow`. *Follow*:
the key is `recommended_lwt_trim`. Older Comfort Trim blueprint releases
used that advice as an input; in v2 it never grants control permission.
Native Comfort Trim has separate [readiness and return checks](CONTROL.md).
How it is computed:
[ML §11](ML.md#11-forecast-trim-advice).

| Attribute | Meaning |
|---|---|
| `enabled`, `mode`, `shadow` | Option on; `advise` or `follow`; `shadow` true while nothing follows it |
| `reason_unknown` | `disabled`, `not_computed`, `heat_loss_not_learned`, `no_forecast`, `forecast_stale`, `curve_learning`, `cooling`, `source_stale`, `no_room`, `no_target`, `no_lwt`, `no_outdoor`, `no_heat_demand`, `dhw`, `defrost`, `collecting_room` (#623: the room error is the mean of the last hour, read once 15 min of readings are in) |
| `held_by` | Last value kept during hot water or defrost (45 min) or a short input gap (30 min) |
| `drivers` | Contribution in K of `sun`, `cold_ahead`, `mild_ahead` and `room_error` |
| `raw_k` | Advice before rounding, limits and the one-step rule |
| `window_h` | Hours looked ahead (radiators and fan coils 1, mixed 3, underfloor the screed in cm, 3-12) |
| `outdoor_now_c`, `outdoor_ahead_c`, `effective_outdoor_c` | Outdoor now, forecast mean over the window, and that mean with the sun as extra warmth |
| `forecast_shift_k`, `outdoor_source` | Shift that aligns the forecast to the outdoor sensor (sensor − forecast now, smoothed over an hour); `sensor`, or `forecast` when there is no outdoor reading (then no shift) |
| `curve_lwt_c`, `required_lwt_c` | Water setpoint now and the one the window needs |
| `room_error_k`, `comfort_override` | Target minus room; true when the room overruled the forecast |
| `cloud_pct`, `heating_system`, `confidence`, `since` | Forecast clouds, emitters used, 0-1, time of the last change |

#### Hot water usage

`dhw_usage` (kWh, [#651](https://github.com/elRadix/daikin_cycle_ml/issues/651)):
hot water drawn from the tank today, worked out from the tank temperature
(R5T) every minute. A draw is a fall of at least 1 K outside a reheat, or a
tank that stops rising for 12 minutes or more during one (#1658); its
energy uses the tank volume (Configure → Energy, else the model code, else
180 L). Unknown without a tank (R5T about -40 °C, `reason` `no_tank`). R5T
sits mid-height: a draw shows late and smaller than it was, so treat
today's values as estimates. A fall that levels off for 10 minutes and
then goes on counts as two draws. Each draw is
sized again by the measured heat of the next full reheat, minus the
standing loss, when the tank volume is known and the period is complete
(#1530, #1585). The sensor stays in hot water until about half the tank is
used, so the draws before that share the heat of that half, and the draws
after it the rest (#1668). Until then it is provisional: `draws_provisional` counts
those, and a measured draw has `measured: true`. `kwh_drawn` follows the
corrected sizes; the state is a meter for today and never goes down. The first start fills a week from the recorder
history of the tank temperature.

`room_recovery` on the same sensor holds the last four hot-water runs seen
from the room (#1570): `before_c`, `low_c`, `loss_k`, `recovery_min` (from
the end of the run until the room is back at `before_c`), `total_min` (from
its start), `expected_min` with `expected_from_min` / `expected_to_min`, and
`status`: `running`, `no_drop`, `recovering`, `recovered`, `not_recovered`
(12 h) or `unknown` (the room sensor was unavailable for over 10 minutes). The expectation is the median time the room needed after your earlier runs to
gain as many degrees (#1588) and needs three of them. A run after which the room
never gained that much counts as the slowest; when that is true for most of
them there is no expectation. `expected_to_min` is empty when too many runs never
got there to know the slow side; `expected_runs_back` counts the ones that did. It uses the room sensor from the
options and is not stored in the history database.

| Attribute | Meaning |
|---|---|
| `draws` | Today's draws: start, end, fall in K, kWh, litres of 40 °C water (not recorded) |
| `draws_today`, `litres_40_today`, `reheats_today` | Counts of today |
| `draws_week`, `kwh_drawn_week` | The last 7 days |
| `standing_loss_k_per_h`, `standing_loss_kwh_day` | Fall of the tank without draws or reheats, and its energy per day |
| `standing_loss_tank_c`, `standing_loss_hours` | Mean tank temperature and hours behind that figure |
| `volume_training` | Read-only weekly demand comparison for documented ESPAltherma v2 cylinders when no volume is already configured or known. Includes nominal litres, training days, timing, readiness, and modeled weekday kWh. It does not replace the active training profile or drive hot-water control. |

For the documented ETVX12S23EJ6V, the diagnostics can also compare 30-minute
R5T forecasts with and without a second reading from the same ESPAltherma v2
combined report. Both scores use the same later R5T observations; forecasts use
only earlier outcomes. The comparison does not confirm the second probe's
position, measure water drawn or change reserve, timing or control. Summary
errors remain unavailable until enough paired predictions have been scored.

| `hp_max_tank_c` | Highest temperature a reheat reached without the electric heater (7 days) |
| `tank_c`, `litres` | Last tank temperature and the volume used |
| `profile` | The weekly pattern (phase 2, every 6 h, not recorded): per weekday the days learned, `confidence` (`low` below 3 days, `medium`, `high` from 6), `kwh_day` and `slots` (30 min, local time: `kwh` mean, `p` chance of a draw, `kwh_draw` energy of a draw when there is one, at the draw's onset). Eight weeks, each week weighing 0.8 per week of age; days the series covers less than 80 % and today are left out, a covered day without a draw is an away day (`away_days`, not learned; a day with small uses only, such as hand washing, is learned as little use). `ready` from 7 learned days, else `reason` `few_days` (or `no_draws` when every covered day was without a draw) |
| `setpoint_advice` | The tank temperature the pattern needs (phase 3, advice only, every 6 h, not recorded). Per weekday the expected draws (slots with a chance of 50 % or more, joined) with the reheat before each (the regular schedule, including learned reheats, supplemented by weekly disinfection), the hours between and the temperature needed: 40 °C + the draw's energy + 20 % + the standing loss since that reheat, at least 45 °C, at most what the heat pump reaches (`days`); `needed_c` (the worst weekday, whole degrees, `worst`); `setpoint_c` and `setpoint_source` (`espaltherma`: the `DHW setpoint` attribute of v1 and v2; `onecta`: the water heater's target; `observed`: the highest reheat); `advice` (`kind` `lower` with `kwh_week`, `loss_kwh_week` and `eur_month` at the import price, or `raise`; nothing within 2 K: `reason` `setpoint_ok`); `late_reheats` (an ordinary scheduled reheat whose biggest draw comes more than 12 h after it; disinfection is never suggested as something to move); the hot-water `cop`, `cop_per_k` and `cop_basis` (`measured` from own runs when their end temperatures spread 5 K, else `estimate` 2.5 % per K); `text` in the language of Home Assistant. The advice is the daily setpoint: the weekly disinfection (legionella) stays as set. `disinfection`: the disinfection runs added to regular reheats, or reported separately when no regular schedule exists (#1480), from the P1/P2 field settings 2-00 / 2-02 (`source` `field_settings`) or else from the run that last brought the tank to 60 °C (`observed`), only while the disinfection status is `ok`; one within an hour of a scheduled reheat is not added twice. While every learned weekday has `confidence` `low`, `reason` is `low_confidence`: `days` stays, without `needed_c`, `advice`, `late_reheats` or `text`. Without a regular reheat schedule, the reason is `no_regular_reheat`: the draw pattern remains, and the last observed reheat time provides approximate daily timing if known. No setpoint, capacity verdict or move advice is calculated from this approximation or disinfection alone. |
| `schedule` | The reheats judged ([#642](https://github.com/elRadix/daikin_cycle_ml/issues/642), advice only, every 6 h): `source` (`schedule` = the Daikin Onecta schedule of the tank, `runs` = learned from the hot-water runs of 4 weeks), `reheats`, `next_day` (per reheat of tomorrow: outdoor temperature and expected COP now and in the best slot between 09:00 and 20:00, kWh saved, `advice`), `cop_model` (hot-water COP against the outdoor temperature), `reason` (`no_reheats`, `few_runs`: fewer than 5 runs with a COP, `no_forecast`), `move_log` (the last 30 days of finished runs, the best start against the usual one: `gained` for runs DCM moved, `missed` for the others, each with `runs`, `kwh`, `solar_kwh`, [#1921](https://github.com/elRadix/daikin_cycle_ml/issues/1921)), `boost_plan` (the next hot-water boost for the [Smart hot water blueprint](BLUEPRINTS.md#smart-hot-water-boost): `boost` with `start_ts` / `end_ts` / `start`, the `reheat` it serves (`reheat_ts`, `reheat_t_out`, `reheat_cop`), `t_out`, `cop`, `saving_kwh`, `minutes`, `text`; or `reason` `few_runs`, `no_reheats`, `no_gain`; `next_reheat` `ts` / `time`: the first reheat of the next 24 h, shown on the Planner card's Hot water tab), `move_plan` (beta.2, same form with `kind` `move`: the reheat itself moves to the better hour of its own day, earlier or later, planned from your own schedule even while it is moved; `reason` also `no_onecta`; both plans carry `weekday` and `target_c`, the setpoint plus the standing loss until the original time, at most 60 °C or the highest tank temperature seen), `current` (the Onecta schedule as it is now: `mode`, `id`, `name`, `read_only`, `enabled`, `days` per weekday), `legionella` (`last_hot_ts`: last tank sample at 60 °C or more, `days_since`, `status` `ok` within 8 days, `overdue` when the tank series covers more than 8 days without one, `no_data`, `off` when the P1/P2 field setting 2-01 reads disabled; `scheduled`: field settings 2-00 interval, 2-01 enabled, 2-02 start hour, 2-03 target, 2-04 duration, when read) (not recorded) |

#### Savings

`savings` (kWh, [#639](https://github.com/elRadix/daikin_cycle_ml/issues/639),
every 6 h): electricity saved this month against your own frozen baseline,
at the same weather ([Reports §9](REPORTS.md#9-savings)). Unknown while
the figure is collecting data, shows no measurable difference or has low
confidence. The cards show the estimate from the attributes in that case, with
how certain it is.

| Attribute | Meaning |
|---|---|
| `status`, `confidence` | This month: `collecting`, `no_difference` or `measured`; `low`, `medium`, `high` |
| `baseline` | `source` (`blueprint`, `own_history`, `reset`), `freeze_day`, `first_day` / `last_day`, `days`, `ready`, `heat_scale`, `controlled_before` |
| `periods` | `week`, `month`, `season`, `since_freeze`: days judged, saved kWh and %, expected and used kWh, COP against the baseline COP, heat against the frozen house, room effect, starts and BUH minutes avoided, days per control state, and `green` (#641: the heat pump's own solar in the same days: `green_kwh`, `hp_kwh`, `green_pct`, `value`, `days`; empty without solar data) (not recorded) |
| `by_control` | The same over blueprint, mixed and manual days apart (not recorded) |
| `provisional` | Per finished day that is not final yet: the saved kWh per function ([#1970](https://github.com/elRadix/daikin_cycle_ml/issues/1970)); in no total (not recorded) |
| `days` | The last 62 judged days: saved kWh and %, COP, baseline COP, control state, reason (not recorded) |
| `controllers` | Per blueprint ([#652](https://github.com/elRadix/daikin_cycle_ml/issues/652)): `blueprint`, `role`, first and last day, and per `week` / `month` / `season` / `total`: days, kWh and cost saved (negative = lost), actions, advice followed, `methods` (`modelled`, `measured`, `shared`), confidence (not recorded) |
| `ledger` | The import price used (`fixed` tariff or price `entity`, from the energy auto-detect) and the rows written in the last refresh |

Reset the baseline with the service `daikin_cycle_ml.reset_savings_baseline`.

#### Solar share

`solar` (%, [#641](https://github.com/elRadix/daikin_cycle_ml/issues/641),
every hour): how much of the heat pump's electricity this month was your
own solar, directly or through the home battery. Works without any
blueprint whenever the Energy dashboard knows a solar meter (and the heat
pump's meter, or this integration's own `electrical_energy_total_today`).
The native cards show it as a *☀ 42 % green this month* badge in the
header bar; the Reports card's **Solar** tab has the details per period
and day, today's plan and the missed-solar advice.

How it is counted, hour by hour from Home Assistant's hourly statistics:
the house uses import + solar - export + battery out - battery in; the
solar the house used directly is solar - export - the solar that charged
the battery; the battery keeps track of how much of its charge was solar
and gives that share back when it discharges. The heat pump gets the
house's green fraction (**Proportional**, the default) or the first claim
on it (**Heat pump first**, an upper bound), set in Configure → Energy.
Without a grid import meter the house load is unknown and Heat pump first
is used (`method`). Money only with a tariff: avoided import at the
import price minus the feed-in the heat pump took away at the feed-in
price.

| Attribute | Meaning |
|---|---|
| `today` | So far today: `hp_kwh`, `green_kwh` (of which `direct_kwh` from the panels and `battery_kwh` through the battery), `green_pct`, `solar_kwh`, `export_kwh`, `import_kwh`, `house_kwh`, `value` (money), `method`, `hours` (not recorded) |
| `week`, `month`, `season`, `year` | The same summed, with `days` and `best_day` (the day with the most green kWh) (not recorded) |
| `days` | The last 31 days: green kWh, heat pump kWh, green %, value (not recorded) |
| `mode`, `meters` | The allocation (`proportional`, `hp_first`) and the statistic ids read per series (`meters` not recorded) |
| `reason` | `no_solar` (no solar meter), `no_heat_pump_meter`, `no_days` (no hourly statistics yet), else empty |
| `plan` | Today's solar plan (#641 part 3, every hour; not recorded), see below |
| `next_boost` | The boost window if one is planned: `start`, `end`, `boost_kwh` (electric), `heat_kwh`, `extra_k` (the room's rise), `window_spare_kwh`; empty otherwise |
| `missed_30d` | The same over the last 30 days: `days` with complete solar data and `solar_kwh` ([#1921](https://github.com/elRadix/daikin_cycle_ml/issues/1921)); empty without such a day |
| `missed` | Only without a Solar boost blueprint (#641 part 5): yesterday's solar that a boost could have used, when it is 0.5 kWh or more: `day`, `export_kwh` (fed in), `grid_kwh` (the heat pump's grid electricity), `could_kwh` (the smaller of the two, no more than the heat the house stores at 1 K), `capped` (the store was the limit); empty otherwise |

Every finalised day also keeps its `solar` block in the day reports
(#508), and the week, month, season and year reports sum it; days from
before the update are filled in from the recorder's long-term statistics.

**Solar plan** (`plan` attribute): the spare solar for the rest of today
and the boost it could carry. It only reads; the Solar boost blueprint
acts on it (#641 part 4).

- Spare solar per hour = the solar forecast (the Energy dashboard's
  forecast) - the house without the heat pump - the heat pump's normal
  use (today's house plan, else its use in that hour over the last week)
  - the battery's charge (the battery comes first, up to 100 % at its
  highest charge power seen).
- The boost is the best block of hours with at least 0.5 kW spare. Its
  size is the heat the house can store 1 K above the setpoint (the heat
  per K learned from night cooling, #655, else the floor from the home
  profile), electric at this week's heating COP, and what the heat pump
  can still draw on top of its normal use. It starts the heat pump's
  learned ramp-up earlier (minutes until a run reaches 80 % of its power).
- Learned and kept in the model state: the forecast's bias per local
  hour (the last forecast of each hour against the solar meter), used
  only while it beats the raw forecast (`learning.skill` above 0); the
  base load per hour on workdays and weekends (needs a grid import
  meter, else 0.4 kW); the battery's charge power and capacity (from SOC
  changes; a capacity from the Energy dashboard wins).

| Key in `plan` | Meaning |
|---|---|
| `plan.ok`, `plan.reason` | A boost is planned; else `no_forecast`, `no_spare`, `no_storage` (no heat storage known), `too_small` (under 0.5 kWh) |
| `plan.rows` | Per hour ahead: `pv`, `base`, `hp`, `battery`, `spare` (kWh) |
| `plan.start`, `plan.end`, `plan.boost_kwh`, `plan.heat_kwh`, `plan.extra_k` | The boost window and size |
| `plan.pv_kwh`, `plan.spare_kwh`, `plan.battery_kwh`, `plan.base_src` | Totals for the rest of the day; `base_src` `learned` or `default` |
| `plan.battery_by`, `plan.battery_short_kwh` | When the battery is to reach its target (Configure -> Energy *Battery full by*; empty: as early as possible) and what the sun before then cannot give |
| `learning` | `skill` (1 - corrected error / raw error, empty until an hour slot has 7 days), `slots`, `pending` forecasts, `learned` this refresh |
| `bias_used`, `forecast_kwh` | Whether the corrected forecast was used; its total for today |
| `battery`, `battery_need_kwh`, `battery_target_soc`, `soc` | `max_charge_kw`, `capacity_kwh` with `capacity_src` (`configured` / `learned`), `capacity_learned_kwh`; the charge still needed up to the target (Configure -> Energy, default 100 %) |
| `size_factor`, `boosts` | The Solar boost blueprint's last five boosts, scored (#641 part 4): `hp_kwh`, `green_kwh`, `green_pct` during the boost, `after_kwh` against `normal_after_kwh` in the 6 hours after (`payback_kwh`); the next boosts' size factor (1.0, smaller when boosts ran on the grid) |
| `store_kwh_k`, `store_src`, `cop`, `ramp_min`, `base_load` | Heat per K (`learned` / `floor`), this week's heating COP, ramp-up minutes, base load per hour (`workday` / `weekend`) |

#### Plan

`plan` ([#652](https://github.com/elRadix/daikin_cycle_ml/issues/652),
every 15 min): today's timeline for the
[Planner card](../dashboard/cards/daikin-planner-card/README.md). The state is the
next planned action (`dhw_reheat`, `preheat`, `coast`), unknown when
nothing is planned. It only reads: nothing is switched. Every figure says
its basis; the plan's savings are `modelled` (our measured heat loss, heat
storage and hot-water COP against today's prices).

| Attribute | Meaning |
|---|---|
| `day`, `start`, `end`, `now`, `hours` | The local day (23 or 25 hours on a DST day) and the time of the refresh |
| `price`, `price_kind` | Import price per hour with `level` `cheap` / `normal` / `expensive` (lower, middle and upper third of the day's range, only when it spans 15 % of the mean); `fixed`, `entity` or `dynamic` (a provider's price list) (not recorded) |
| `solar` | Solar forecast per hour in kW (the Energy dashboard's forecast) (not recorded) |
| `t_out` | Outdoor temperature per hour, `src` `measured` before now and `forecast` after it (not recorded) |
| `tank`, `tank_plan` | Measured tank temperature today; the planned curve from now (standing loss, then the reheat's usual top) (not recorded) |
| `hp_plan`, `room_plan`, `house` | The heat planner's power per hour and room temperature, its cost against holding the room flat; `house.ok` false with `reason` `infeasible` when the heat pump cannot keep the room; `house.cop` (`measured`: the forecast's COP bands by outdoor temperature, else `carnot`), `house.hp_max_kw` (the heat pump's planned maximum, under the capacity limit), `house.cap` (`limit_kw`, `source` `option` or `month_peak`, `entity`), `house.solar_hours` (hours priced with spare solar at the export price) (#643; not recorded) |
| `runs` | Today's compressor runs: `start`, `end`, `mode`, `defrost`, `buh` (not recorded) |
| `actions` | `dhw_reheat` (`planned` and `moved`), `preheat`, `coast`, `solar_boost` (the solar plan's window with `green_kwh`, `heat_kwh`, `extra_k`; a planned action, so it can be `next`), and the bands `cheap`, `expensive`, `solar` (1 kW and more) and `mild` (above the turnover point), each with `start` / `end`, `saving_kwh`, `saving_cost` and `basis` where it applies (not recorded) |
| `spare` | Spare solar per hour from the solar plan (#641): `kw`, `pv` (not recorded) |
| `next`, `saving_cost`, `saving_kwh` | The next planned action and the day's modelled saving |

#### Totals for long-term statistics

The green-energy total excludes days with missing readings from a configured
export meter. It retries recent incomplete days for up to 60 days, without
counting the other totals twice. The recorder's whole-hour bins cannot
establish the split at a fractional local midnight, so those days are
reported as incomplete and are not added as measured green energy.


Four running totals ([#646](https://github.com/elRadix/daikin_cycle_ml/issues/646),
every 6 h) for Home Assistant's long-term statistics: a statistics graph
over years, or the Energy dashboard (`green_energy_total` as a device).
Every finalised day adds once and is never taken out again. Unknown until
the total holds a day.

| Key | Unit | State class | Adds per day |
|---|---|---|---|
| `savings_total` | kWh | `total` | The day's saving against the frozen baseline ([Reports §9](REPORTS.md#9-savings)); negative on a day above the baseline |
| `avoided_cost_total` | your currency | `total` | That saving x the day's import price |
| `heat_cost_total` | your currency | `total` | The heat pump's electricity x the day's import price |
| `green_energy_total` | kWh | `total_increasing` | The heat pump's electricity covered by your own solar, hour by hour: `min(heat pump, solar - export)` (an upper bound when other loads ran in the same hour) |

Attributes: `days` (the days the total holds), `first_day`, `through`
(the last day added). The price is the import price of the energy
auto-detect (a fixed tariff, or the day's mean of a price entity, whose
history the recorder keeps about 10 days: older days add no cost). Green
energy reads the recorder's hourly statistics of the heat pump meter (the
Energy dashboard's device line, else `electrical_energy_total_today`), the
solar and the grid export lines.

If a finalized saving initially has no complete recorded tariff, DCM can
value that same saving once when complete history becomes available within
60 calendar days, including the original day. DCM checks that the tariff
sensor still has the same registry identity, formula, currency and day
boundaries. The complete recorded day must have explicit, contiguous tariff
intervals, with start and end times and the same currency-per-kWh unit.
Only genuine observations recorded within the target day count. Recorder’s
synthetic carried-forward first state, a newly published quote after the day
closed, and a history of price changes alone do not prove coverage. DCM leaves
the value unpriced if the evidence is missing or conflicting. This does not
reprice past savings or change the heat pump's measured cost.

`heat_cost_total` also has `tariff` (#643, not recorded): the hour-by-hour
cost of the finished days. `reason` (`no_price`, `no_meter` or null),
`price` (the source and its `formula`), `yesterday` (the last finished
day: `kwh`, `cost`, `price_paid`, `price_mean`, `heat_kwh`,
`eur_per_kwh_heat`, `normal_cost` = the same kWh at the usual hourly
shape of the 28 days before, `saved` = normal minus paid, `cheap_share` =
the kWh bought in the cheapest quarter of the hours, `reason`: `idle`,
`flat_price` or `no_profile` when there is no comparison), `periods`
(`week`, `month`, `year`: `cost`, `kwh`, `saved`, `days`, `days_saved`)
and `days` (the last 14). The saving needs a price that changes during
the day; with a fixed tariff only the cost is shown.

### 2.7 Hybrid (EVLQ only)

| Key | Unit | Meaning |
|---|---|---|
| `hybrid_mode` | | `H/P only`, `Hybrid` or `Boiler only` |
| `boiler_efficiency_cop` | COP | The controller's boiler efficiency (information only) |
| `boiler_contribution_today_pct` | % | Share of today's samples with the boiler firing |
| `boiler_gas_efficiency` | % | Heat the boiler delivered (flow × ΔT) per kWh of gas, over its measured runs ([#644](https://github.com/elRadix/daikin_cycle_ml/issues/644)). Needs a gas meter (Energy dashboard, Configure → Energy, or the only gas meter sensor) and 3 runs. Attributes: `runs`, `gas_kwh`, `heat_kwh`, `reason` (`few_runs`, `implausible` with `eta_raw`: check the meter and the calorific value), `today`, `meter`, `calorific_kwh_m3`, `last_runs` (not recorded) |
| `heat_source_cost` | % | Share of this month's heat made by the cheaper source, heat pump or boiler ([#644](https://github.com/elRadix/daikin_cycle_ml/issues/644)). Hybrids with an import price and a gas price (option `gas_price_kwh` or the Energy dashboard). A kWh of heat costs the electricity price ÷ COP from the heat pump and the gas price ÷ the boiler's measured efficiency (0.90 until measured). Attributes: `now` (`hp`, `boiler` per kWh of heat, `break_even_cop`, `cop`, `cheaper`, `eta`, `t_out`; `advice`: the best switch-over, see below), `since` (first day judged), `gas_price`, `eta`, `eta_source` (`measured` / `assumed`), `yesterday`, `periods` (week / month / year: `heat_kwh`, `cost`, `lost`, `right_share`, per source) and `days` (both not recorded), `reason` (`not_hybrid`, `no_price`, `no_gas_price`). `now.advice` (#644 PR 3): `t_switch` (the outdoor temperature above which the heat pump makes heat for less, from the measured COP bands), `always` (`heat_pump` / `boiler` over the whole measured range), `break_even_cop`, `el` (this month's price paid by the heat pump, else the price now: `el_from`), `gas`, `eta`, `setting` (the unit's bivalent switch-over, field setting C-03, read through a P1/P2 bridge) and `action` (`lower`, `raise`, `keep`, `lowest`; 1.5 K tolerance), `reason` (`no_price`, `no_cop`, `insufficient_weather_coverage`, `non_monotonic_cost` when one temperature cannot represent the measured cost ordering) |

Bivalent installs that report `Bivalent Operation` as `ON` get the boiler
handling, not these sensors.

## 3. Binary sensors

| Key | Class | On when |
|---|---|---|
| `compressor_running` | running | The compressor runs |
| `heating_active` | heat | Heating |
| `cooling_active` | cold | Cooling |
| `dhw_active` | | Hot water: the I/U operation mode reads DHW while the compressor or backup heater runs. Not while the 3-way valve reports the space circuit with no water flow: the indoor unit uses "DHW" as its idle label while a heating run ramps down (#1482) |
| `defrost_active` | running | Defrosting |
| `buh_active` | heat | Backup heater on (attribute `step`: 0, 1, 2) |
| `pendulum_hourly` | problem | Cycles per hour at or above the threshold |
| `pendulum_daily` | problem | Cycles per day at or above the threshold |
| `short_run` | problem | The last run was shorter than the short-run threshold |
| `short_off` | problem | The last pause was shorter than the short-off threshold |
| `short_cycling_pattern` | problem | Several short runs within the short-cycling window |
| `high_cycle_rate` | problem | Cycles per hour above 1.5 × the pendulum threshold |
| `dhw_pendulum` | problem | Hot-water cycles per hour at or above the threshold |
| `setpoint_oscillating` | problem | The water setpoint keeps reversing |
| `heat_surplus` | problem | *Possible heat surplus*: during heating the leaving water stayed 5 K or more above its target for 10 minutes. The rooms may take less heat than the heat pump makes, for example with too few fan coils or valves open. It is a hint, not proof of the cause. Off below 3 K or when heating stops. Unknown without fresh readings; the 10 minutes then start again. Not judged during hot water, defrost, backup heat or a boiler; a target lowered in the last 30 minutes does not count. Attributes: `above_target_k`, `water_c`, `target_c` (not recorded) and `since` ([recipe](RECIPES.md#fan-coils-and-zone-valves), [#1632](https://github.com/elRadix/daikin_cycle_ml/issues/1632)) |
| `night_target` | | *Night target active*: the night target of [Room start/stop](CONTROL.md#a-lower-target-at-night) counts and heating has been off, so rooms of another system can go to their night target. Unknown without a night target (off by default) |
| `cop_physically_impossible` | problem | COP samples above the physical limit were rejected today |
| `source_stale` | problem | No fresh report for over 120 s. The [critical alert](ALERTS.md) also requires evidence of unavailability. |
| `missing_attrs` | problem | Required values are missing from the source (id `..._missing_attributes`) |
| `dhw_installed` | | A hot-water tank is detected (diagnostic, off by default) |
| `boiler_operation_demand` | running | Boiler heating (hybrid, diagnostic, off by default) |
| `boiler_dhw_demand` | running | Boiler making hot water (hybrid, diagnostic, off by default) |

## 4. Entity ids and languages

Home Assistant builds entity ids from the translated entity name:
`sensor.daikin_cycle_ml_cycle_state` on an English install,
`sensor.daikin_cycle_ml_cyclus_status` on a Dutch one,
`sensor.daikin_cycle_ml_etat_du_cycle` on a French one. A custom device
name changes the prefix. Unique ids never change, so renaming an entity
keeps its history; the native cards find their entities by unique id in
any language.

## 5. Services

All in the `daikin_cycle_ml` domain. `entry_id` selects the heat pump; it
may be left out when there is only one (except where marked required in
the UI).

| Service | Fields | What it does |
|---|---|---|
| `reset_counters` | `counters` (optional list) | Resets today's counters, all or the ones listed |
| `export_cycles` | `days` (30), `format` (`json` / `csv`) | Writes stored cycles to `/config` |
| `export_cop_hourly` | `days` (30), `mode`, `format` | Writes hourly COP rows to `/config` |
| `label_cycle` | `cycle_id`, `label` | Labels a stored cycle |
| `recompute_baseline` | `days` (7) | Relearns the ML baseline, adaptive thresholds and clusters from stored cycles |
| `recompute_kmeans` | `days` (28) | Retrains the clusters and reports the result |
| `run_maintenance` | `cycle_retention_days`, `alert_retention_days`, `vacuum` | Prunes old rows and optionally runs VACUUM now |
| `send_test_notification` | `message`, `target`, `alert_kind`, `ignore_filters` | Sends a test; `alert_kind: all_alerts` sends one of every alert ([Alerts](ALERTS.md)) |
| `notify` | `message`, `title`, `respect_quiet_hours` (on), `persistent` | Sends a message like the integration's alerts: Configure's notify target, quiet hours, else a persistent notification; used by the [blueprints](BLUEPRINTS.md#notifications) |
| `report_action` | `automation`, `blueprint`, `version`, `kind`, `entity`, `old`, `new`, `reason`, `cooldown_h`, `target`, `at_limit`, `paused`, `restore`, `max_hold_h`; with `kind: advice`: `action`, `best_time`, `why`, `expected_kwh`, `expected_cost`, `lost_kwh`, `lost_cost`, `confidence`, `confidence_reason`, `comfort`, `comfort_k`, `expires_h`, `no_advice_reason`, `slot_ts` and `check_ts` (the hot-water boost slot and the reheat it replaces, #642) ([advice first](BLUEPRINTS.md#advice-first)) | Called by the blueprints after each write; feeds the `control` sensor and keeps the cooldown, last sync and paused automations ([blueprints](BLUEPRINTS.md#who-controls-the-heat-pump)) |
| `dismiss_advice` | `advice_id` | Dismisses an open advice of a blueprint in Advise mode (the Efficiency card's Control tab does it): not followed, not counted as missed, still scored ([advice first](BLUEPRINTS.md#advice-first)) |
| `approve_advice` | `advice_id` | Applies an open advice of a blueprint in Ask mode (a tap on Apply in the notification or the Control tab does it): the automation runs at once and does that step ([advice first](BLUEPRINTS.md#advice-first)) |
| `release_control` | `automation`, `entity` | Puts back the values official blueprints hold away from their normal setting (all, or one automation or entity) ([fail-safe release](BLUEPRINTS.md#fail-safe-release)) |
| `set_blueprint_active` | `automation`, `active`, `turn_off_conflicting` (on) | Turns an automation that uses an official blueprint on or off; on also turns off the blueprints it may not run with |
| `set_model_profile` | `fields`, `points`, `reset` | Sets your own datasheet values or points for the model; empty = back to the datasheet (the Performance card uses it) |
| `set_unit_curve` | `low_ambient_c`, `low_lwt_c`, `high_ambient_c`, `high_lwt_c`, `remove` | Keeps the heating curve your controller shows, for the advice and the Efficiency card, when no P1/P2 bridge reads it. Writes nothing to the heat pump |
| `import_datasheet` | `payload`, `source_url` | Imports a datasheet for a model (required: `family`, `kw`, `lwt_min`, `lwt_max`, `nom_cop`; optional `points` and more) |
| `remove_user_datasheet` | `model_key` | Removes an imported datasheet |
| `assign_legacy_db` | `target_entry_id` | Moves a database to another heat pump (several heat pumps from before v1.10) |
| `archive_legacy_db` | | Unloads the entry and saves a standalone SQLite archive; reload the entry to start fresh |
| `export_legacy_db` | | Exports every table to CSV in `/config/daikin_cycle_ml_export_<entry>_<time>/` |
| `get_report` | `period_type` (`month`), `period`, `mode` (`all`), `compare` (`previous` / `last_year` / `none`), `history` (12), `include_days` | Returns one day / week / month / year / season with its comparison, trend and history (the Reports card uses it; [Reports](REPORTS.md)) |
| `export_reports` | `table` (`periods` / `days`), `period_type`, `mode`, `first_day`, `last_day`, `format` | Returns the stored reports as JSON or CSV |
| `rebuild_reports` | `full` | Builds the reports now; `full` clears and rebuilds them from the kept history |
| `set_home_profile` | `floor_area_m2`, `home_type`, `build_period`, `heating_system`, `screed_thickness_cm`, `design_temp_c`, `ref_indoor_c`, `calc_heat_loss_w`, `outdoor_sensor_entity`, `room_source` | Changes the home profile (left out = kept, `null` = cleared); reloads the integration ([Building](BUILDING.md#11-services)) |
| `recompute_building` | | Fills days missing building values from the kept history and refits the heat loss now ([Building](BUILDING.md#11-services)) |
| `get_card_setup` | `card`, `language`, `entry_id`, `rescan` | What a native card's Setup tab shows: its settings with Configure's labels, help and ranges, the status of every input it needs (missing room sensor, weather, power meter, ...) and the rules it judges by. `rescan: true` runs the energy auto-detect again first ([#658](https://github.com/elRadix/daikin_cycle_ml/issues/658), the Planner's **Re-scan**) |
| `set_card_settings` | `card`, `settings`, `entry_id` | Saves settings from a native card's Setup tab: only that card's own Configure options, within Configure's ranges, administrators only (`null` restores the default); reloads the integration |

When a person calls a service that changes the setup, the learned data or a
blueprint, that person must be an administrator. Automations and blueprints
may call them as before, and everyone can read and export reports.

Services that return data (`export_*`, `recompute_*`, `set_model_profile`, `get_report`, `rebuild_reports`, `set_home_profile`, `get_card_setup`, `set_card_settings`)
can be called with *Return response* in Developer tools.

## 6. Repair issues

| Issue | Raised when | What to do |
|---|---|---|
| `source_stale` | The source has not updated for 60 s | Check the selected entities and MQTT. Unchanged values can also cause this. Clears on a fresh report. |
| `missing_attrs` | Required values are missing from a v1 source | Enable them in the ESPAltherma definition ([Getting started §1](GETTING_STARTED.md#1-before-you-start)) |
| `espaltherma_v2_missing_attrs` | Required ESPAltherma v2 entities are missing | Enable them in the ESPAltherma v2 web UI, restart ESPAltherma |
| `dhw_missing_suspect` | No hot-water tank is detected, but the history has hot-water cycles | Ignore without a tank; otherwise check the source, or set *Hot-water tank* to *always* (Configure → Advanced) |
| `model_mismatch` | The unit code ESPAltherma reports (`Unit model`) does not fit the configured model | Reconfigure and pick one of the models named in the repair; clears by itself within an hour |
| `notify_failed` | The notify target failed repeatedly | Check the notify entity or service |
| `db_corrupt` | The database integrity check failed | Preserve a consistent backup and seek recovery or restore a verified compatible backup ([Database](DATABASE.md#7-backup-recovery-and-reset)). Deletion loses history. |
| `migration_failed` | A database migration failed | See [Troubleshooting §8](TROUBLESHOOTING.md#8-database) and open an issue with the log |
| `legacy_db_multi_entry` | A pre-v1.10 shared database was given to the oldest of several heat pumps | Correct with `assign_legacy_db`, `archive_legacy_db` or `export_legacy_db` |
| `datasheet_import_invalid` | `import_datasheet` got invalid data | The repair names the field |
| `datasheet_schema_unknown` | The imported datasheet has an unknown `schema_version` | Use `schema_version: 1` |
| `no_flow_heat_loss` | The heat-loss fit found no day with a flow value | Make ESPAltherma read `Flow sensor (l/min)` (or the P1/P2 bridge `sensors_flow`); clears by itself ([Building](BUILDING.md#12-repair-notice)) |
| `p1p2_no_raw_messages` | Comfort trim, Solar boost or Cheap-hours preheat is on Ask or Automatic, the P1/P2 bridge is the only source, *Heating offset* through P1/P2 is connected, and a working bridge has not sent all raw bus messages for 10 minutes | A suggestion: send `J7` to the bridge, so that P1/P2 can confirm the offset by itself ([Control](CONTROL.md#comfort-trim-with-p1p2-alone)); clears by itself when the messages arrive |
| `datasheet_load_failed` | The stored datasheets cannot be read | Bundled datasheets still work; remove `/config/.storage/daikin_cycle_ml.user_datasheets` to reset |
