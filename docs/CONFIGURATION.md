# Configuration

The source, the setup wizard, every option and the reconfigure flow. For a
first install with screenshots, start with [Getting started](GETTING_STARTED.md).

## Contents

- [1. Where settings live](#1-where-settings-live)
- [2. Source sensor](#2-source-sensor)
- [3. Setup wizard](#3-setup-wizard)
- [4. Options menu](#4-options-menu)
- [5. Reconfigure](#5-reconfigure)
- [6. Cookbook](#6-cookbook)
- [7. Scheduled jobs](#7-scheduled-jobs)

## 1. Where settings live

| What | Where | Changed with |
|---|---|---|
| Source, model, attribute names | The config entry (data) | Reconfigure |
| Thresholds, sensors, notifications, maintenance | The config entry (options) | Configure |
| Your model values (`kw`, compressor range, points) | The model profile store | Configure → Model profile, Performance card, `set_model_profile` |
| Imported datasheets | `.storage/daikin_cycle_ml.user_datasheets` | `import_datasheet` / `remove_user_datasheet` |

Saving options reloads the integration; nothing is lost (the run in
progress and today's counters are restored).

## 2. Source sensor

The heat pump's values come from ESPAltherma (published in one of two
ways) or from the P1/P2 MQTT bridge:

| Source type | What it is | Chosen in the wizard |
|---|---|---|
| Monolithic | ESPAltherma v1 or v2: one sensor (`sensor.althermasensors`) with every value as an attribute | *Combined sensor* |
| Individual | ESPAltherma v2: one entity per value (`sensor.espaltherma_*`) | *Individual entities*, with the entity prefix |
| Auto | Prefers a current, complete combined frame for a verified ESPAltherma v2 MQTT pair. Otherwise considers source coverage without mixing unverified devices. | *Auto-detect* |
| P1/P2 | [P1/P2 MQTT bridge](P1P2.md), no ESPAltherma: one entity per value, any prefix | *P1/P2 MQTT bridge*, then the map of bridge entities (stored as `p1p2_map`, prefix `p1p2_prefix`) |

The wizard detects what is there and suggests a type. The values to
enable in ESPAltherma are listed in
[Getting started §1](GETTING_STARTED.md#1-before-you-start).

**Names.** Spellings differ per model, firmware and language (`(R1T)`
suffixes, `I/U` / `O/U` prefixes, German names, the hybrid and HT
profiles). The integration knows all of these
([Model compatibility](MODEL_COMPATIBILITY.md)). Only when your firmware
uses a name it does not know, choose attribute mode *Manual* and map it.

**Missing values.** A value the cycle detector needs stops detection
until it is published again (a partial publish after a restart). Others
only switch off what uses them, and the `missing_attrs` repair lists them.
The 3-way valve, the pump state, the backup-heater steps and the setpoint
are not needed for detection.

**External sensors.** Optional, under Configure → Device → Sensors:

| Option | Use |
|---|---|
| `power_sensor_entity` | Electrical power of the heat pump from a meter in W or kW (for example a Shelly). Not a fallback: when set it is the first source of the electrical power, the energy and every COP (before the ESPAltherma value and the estimate), and it tells running from standing still when RPS is missing. If it also measures the backup heater, leave `buh_power_sensor_entity` empty |
| `buh_power_sensor_entity` | Instantaneous electrical power of the backup heater (for example W or kW), not cumulative energy (Wh or kWh). A reading below zero counts as off while the heat pump reports the heater off; without that report only down to -10 W. Leave unset if your main power meter already includes the backup heater |
| `cop_sensor_entity` | A COP sensor of your own (otherwise COP is computed) |
| `indoor_temp_sensor` | Room temperature for the curve advice's comfort guard |
| `room_setpoint_entity` | The room temperature you want: a thermostat (its target), an `input_number`, a `number` or a sensor. Wins over the Daikin room setpoint (*RT setpoint*, which the controller keeps at 20 °C even when it controls on leaving water) and the home profile's reference indoor temperature. Used by the curve advice, the comfort verdicts on the cards, native control and the forecast trim advice (unless the comfort trim reports its own target). When the indoor sensor is an average of rooms (a group or min/max sensor) and the setpoint belongs to one room, this step says so ([#659](https://github.com/elRadix/daikin_cycle_ml/issues/659)) |
| `room_setpoint_c` | A fixed room temperature in °C, for example 21, for a home without such an entity. Counts only when `room_setpoint_entity` is empty, and then also wins over the Daikin room setpoint ([#1660](https://github.com/elRadix/daikin_cycle_ml/issues/1660)) |

Check the unit: a power sensor in kW or kWh instead of W, or a COP sensor
that reads 0 between runs, makes samples drop silently.

## 3. Setup wizard

### 3.1 Paths

| Your setup | Screens |
|---|---|
| Bundled model, standard names | family → sensor and model → attribute check → cycle → pendulum → quality → notifications → confirm |
| ESPAltherma v2 entities | family → entity prefix → review → sensor and model → ... |
| Names the integration found under another spelling | ... → sensor and model → **diagnose** → attribute check → ... |
| Attribute mode *Manual* | ... → sensor and model → **map attributes** → attribute check → ... |
| Model *Custom* | ... → sensor and model → **heat-pump data** → **attribute mapping** (simple or advanced JSON) → attribute check → ... |

### 3.2 Screens

- **Model family.** Pick the family, or type any code you know: the indoor
  unit (`EHBX08EF6V`), the outdoor unit (`ERGA06EAV3`), both, or family and
  size (`ERGA06`, `EPRA14DAW1`). Empty means the basic profile. What you
  typed is kept as `model_code` (shown in diagnostics).
- **Sensor and model.** The source sensor, the exact model (the list
  names the indoor units sold with each) and the attribute mode.
- **Heat-pump data** (Custom): nominal kW, water temperature range,
  nominal COP, optional points; the same fields as `import_datasheet`.
- **Attribute mapping** (Custom / Manual): one field per value, or a JSON
  object `{"<name the integration uses>": "<your name>"}`.
- **Attribute check.** What was found and what is missing.
- **Cycle detection, Pendulum, Quality, Notifications.** The same options
  as in [§4](#4-options-menu), with their defaults.
- **Confirm.** Creates the entry and the device.

## 4. Options menu

**Settings → Devices & services → Daikin Cycle ML → Configure.**

For the built-in plan, open the **Settings** gear in [Planner](../dashboard/cards/daikin-planner-card/README.md).
To display an existing optimizer's plan, choose **Configure → EMHASS** on a
[compatible build](BETA.md). Start with [looking at the plan](EMHASS_BRIDGE.md#quick-start)
and a dedicated electricity meter. No YAML is needed for monitoring.

### 4.1 Device

| Option | Default | Meaning |
|---|---|---|
| `compressor_rps_threshold` | 3 | The compressor counts as running above this speed |
| `fallback_power_threshold_w` | 200 | Running when the power sensor is above this and there is no speed |
| `power_sensor_entity`, `buh_power_sensor_entity`, `cop_sensor_entity`, `indoor_temp_sensor`, `room_setpoint_entity` | | See [§2](#2-source-sensor) |
| `comfort_min_c`, `comfort_max_c` | 20, 24 | Comfort guard of the curve advice |

### 4.2 Pendulum

| Option | Default | Meaning |
|---|---|---|
| `short_run_threshold_min` | 20 | A run shorter than this is a short run |
| `short_off_threshold_min` | 5 | A pause shorter than this is a short pause |
| `short_cycling_window_min`, `short_cycling_min_cycles` | 60, 3 | That many short runs within the window raise `short_cycling_pattern` |
| `pendulum_cycles_per_hour` | 4 | Cycles per hour for `pendulum_hourly` (`high_cycle_rate` at 1.5 ×) |
| `pendulum_cycles_per_day` | 40 | Cycles per day for `pendulum_daily` |
| `dhw_pendulum_cycles_per_hour` | 3 | Hot-water cycles per hour for `dhw_pendulum` |
| `setpoint_oscillation_threshold`, `setpoint_osc_window_min`, `setpoint_osc_min_delta` | 6, 30, 0.5 °C | Setpoint changes with reversals within the window raise `setpoint_osc` |

### 4.3 Quality & ML

| Option | Default | Meaning |
|---|---|---|
| `good_run_threshold_min` | 45 | Run length for full marks |
| `good_dt_threshold_k` | 5 | Peak ΔT scoring reference (also the Efficiency card's default target, 2–15 K). A shortfall reduces the score proportionally; it does not establish a hydraulic fault or equipment minimum. |
| `good_off_threshold_min` | 20 | Pause for full marks |
| `target_cycles_per_day` | 8 | Used in the advice |
| `buh_penalty_legionella_waived` | on | No backup-heater penalty on legionella runs |
| `adaptive_thresholds_enabled` | off | Use the learned thresholds ([ML §4](ML.md#4-adaptive-thresholds)) |
| `adaptive_min_samples` | 20 | Runs per mode before learned values are used |

### 4.4 Notifications

A sub-menu; see [Alerts](ALERTS.md) for every alert.

| Screen | Options |
|---|---|
| Delivery | `persistent_enabled`, `notify_service` (notify entity or service), `notify_emoji_enabled`, `action_advice_enabled` |
| Quiet hours and status | `quiet_hours_enabled`, `quiet_hours_start` / `_end` (22:00-07:00), `alert_aggregation_minutes` (30), `status_update_enabled`, `status_update_interval_hours` (24), `advice_digest_enabled` (off: the open advice of the blueprints once a day at 18:00, #645) |
| Content and language | The seven alert groups, `notification_language` (`auto`, `en`, `nl`, `fr`, `it`, `de`, `pl`) |
| Per-alert enables | One switch per alert ([Alerts §5](ALERTS.md#5-switching-alerts-off)) |
| Test notifications | Send one alert or all of them |

### 4.5 Advanced

| Option | Default | Meaning |
|---|---|---|
| `dhw_present` | `auto` | Hot-water tank: `auto` (detected), `always`, `never` (see [§6.4](#64-bivalent-and-no-hot-water-tank)) |
| `retention_enabled` | on | Daily maintenance at 03:00 |
| `cycle_retention_days` | 90 | Older cycles are rolled up and removed |
| `alert_retention_days` | 90 | Older alert records are removed |
| `vacuum_enabled` | on | VACUUM after pruning |
| `daily_summary_live_enabled` | on | Update the daily summary as each cycle closes |
| `season_start_month` | 10 | First month of the heating season (SPF, season reports) |
| `degree_day_scheme` | `auto` | Degree days used to compare report periods: `auto` (country of Home Assistant), `nl18`, `nl18w`, `be1515`, `be165`, `fr18`, `fr17`, `fr15` ([Reports](REPORTS.md#5-degree-days)) |

### 4.6 COP calculation

Electrical input, highest priority first:

1. your **power sensor** (`power_sensor_entity`, plus `buh_power_sensor_entity`);
2. **ESPAltherma 2.0 Stats** (`Stats: Electrical input estimated (kW)`), detected automatically;
3. **estimate from the inverter current**: `INV primary current × 230 V ×
   supply_phases` + the backup heater (`buh_step1_kw`, `buh_step2_kw`,
   default 3 kW each) + 100 W for pump, fan and electronics.

`supply_phases` (1 or 3) and the backup-heater steps only matter for the
estimate. `sensor.daikin_cycle_ml_electrical_power_estimated` shows the
value and, in `source`, which path was used.

For stored COP evidence on a split-meter installation, DCM does not pair a
system COP with a compressor-only meter reading if the backup heater is on
or the separate meter cannot establish that it is at zero. DCM leaves these
samples out of stored COP evidence and learning rather than treating a system
COP as compressor-only. A rejected hot-water COP sample or a fresh, directly
metered backup-heater draw between samples leaves a gap in that confirmed
hot-water run. The week comparison cannot interpolate across it, and the
optional shadow learner starts a new pair after a gap or restart. This does
not change live COP or rewrite existing reports.

Outdoor model codes with V3 or W1 supply suffixes now suggest one or three phases respectively when no explicit setting exists. Confirm the actual outdoor supply; indoor 9W auxiliary heater codes do not establish compressor phases. Existing manual selections are retained. For Hot Water, enter the actual cylinder litres under Energy when the detected indoor model size is missing or incorrect. S18/S23/S26 identify conventional 180/230/260 L cylinders; ECH2O stores are not inferred as potable capacity.

### 4.7 Model profile

Your own values for the model chosen in setup. They win over the
datasheet everywhere (COP against the datasheet, the alert, every card).
Empty = use the datasheet or the learned value.

| Field | Meaning |
|---|---|
| `kw` | Nominal heat output, when your unit differs from the datasheet |
| `rps_min`, `rps_max` | Compressor speed range. Learned from steady runs of 20 min or more over 60 days (minimum: 5th percentile of the run means) and one year (maximum: the highest speed at least 3 runs reached) after 20 runs. Heating-curve evidence ignores a manual minimum below half the learned one |
| `points` | Datasheet points: `t_out`, `t_lwc`, `hmax` (maximum heat), `cop` |

**Maximum heat per point:** your value wins; else an estimate from the
A7/W35 maximum (1 % less per K outdoor below 7 °C, 0.5 % less per K water
above 35 °C), never below a Daikin rating point or what your heat pump
delivered at 90 % of its top speed or more.

Every value shows its source on `hp_specs` (`datasheet`, `learned`,
`manual`). The Performance card and the service `set_model_profile` edit
the same profile (`null` removes a value, `reset: true` starts over).

### 4.8 Home profile

Your house, all optional (0 or Unknown = not set). The heat-loss
coefficient itself is always measured from your heat pump's data; these
fields only turn it into numbers you can compare.

| Field | Used for |
|---|---|
| `floor_area_m2` | W/m² and the insulation class (`building_specific_load`) |
| `home_type`, `build_period` | Shown on the Building card; not used in the calculation |
| `heating_system` | Underfloor heating stores heat in the screed (floor battery) |
| `screed_thickness_cm` | The floor-battery estimate |
| `floor_heating_area_m2` | Only the floor with heating pipes (#655); 0 = heated floor area × the share of the heat emitters |
| `design_temp_c` | Peak load at the design temperature (default -7 °C) |
| `ref_indoor_c` | Indoor temperature of the peak load (default 20 °C) |
| `calc_heat_loss_w` | The installer's calculated heat loss at the design temperature, compared with the measured value (`installer_diff_pct` on `building_peak_load`) |
| `outdoor_sensor_entity` | An outdoor sensor in the shade for the building values, instead of the unit's own sensor |
| `room_source` | `auto` (the room sensor from Configure → Device, or without one the unit's or P1/P2 thermostat's reading; an unavailable sensor is not replaced), `sensor`, `unit` or `combined` (the mean of both within 3 K) |
| `weather_entity` | A `weather.*` entity with an hourly forecast (temperature, clouds). The heat forecast uses it for the rest of today and tomorrow, and each day is judged by the forecast stored the evening before ([Reports §1.3](REPORTS.md#13-with-a-weather-forecast)). Recommended: [Open-Meteo Enhanced](https://github.com/sayurin/open_meteo_local), free, no API key, hourly clouds. Empty = no forecast; the cards then ask for one |
| `lwt_trim_forecast` | *Off* (default), *Advise* or *Follow*: the forecast trim advice ([#596](https://github.com/elRadix/daikin_cycle_ml/issues/596), sensor `recommended_lwt_trim`). Advise looks ahead over the floor's response time (weather forecast, sun, the measured heat loss) and publishes how many kelvin the leaving water should change from now (0 = keep it); nothing follows it (shadow mode). Follow lets an eligible, separately authorised native Comfort Trim use the advice within its cooldown and safety limits, never against a room that is off its target; this setting alone does not authorise a write. Needs `weather_entity` and a learned heat loss. Also on the Efficiency card: Control tab, **Turn on (advice only)** and **Let the trim follow it**, or ⚙ Setup |

The heat loss needs a flow measurement: without one, `building_heat_loss`
stays unknown with the reason `no_flow_measurement` and a repair notice
says so. The same fields can be changed on the Building card (Profile tab)
or with the service `set_home_profile`. How everything is measured:
[Building](BUILDING.md).

For a registered hourly weather entity, Planner keeps the last valid forecast
hours locally. During a provider outage they remain available as cached
estimates, not as current sensor readings or permission to change heating.
A partial update replaces only the hours it supplies. The cache follows
the Home Assistant local day; choosing a different weather source does not
reuse the previous source’s forecast.

### 4.9 Energy

Since [#658](https://github.com/elRadix/daikin_cycle_ml/issues/658)
Daikin Cycle ML finds the energy inputs itself; this step shows what it
found and lets you change only what is wrong (empty = automatic). It looks
in this order:

1. **The Energy dashboard** (Settings → Dashboards → Energy): grid import
   and export meters and their price (an entity or a fixed number), solar
   production and the solar forecast linked to it (Forecast.Solar,
   Solcast, Open-Meteo Solar through Home Assistant's forecast platform),
   the home battery (and its charge sensor), the gas meter and gas price,
   and the heat pump's own meter when it is listed as a device.
2. **Known integrations:** the battery-class sensor on the battery's
   device, the P1 quarter-hour average demand (DSMR, HomeWizard) for the
   Belgian capacity tariff, and the first `weather.*` entity.
3. **Home Assistant itself:** location, time zone and currency.
4. **The model code:** the tank volume (ETVX…S18 = 180 L, S23 = 230 L,
   EKHWS200 = 200 L), marked *estimated*.

| Field | Meaning |
|---|---|
| `energy_solar`, `energy_import_price`, `energy_export_price`, `energy_battery` (charge %), `energy_gas`, `energy_p1_peak`, `energy_weather` | An entity that replaces what was found |
| `energy_tank` | The tank in litres; 0 = from the model code |
| `price_factor`, `price_adder` | The tariff formula ([#643](https://github.com/elRadix/daikin_cycle_ml/issues/643)): your import price = factor x the price sensor + adder, for a spot price sensor without taxes or the supplier's mark-up (for example 1.06 and 0.15 for 6 % VAT plus 15 ct network and taxes per kWh). Defaults 1 and 0: the sensor is already the price you pay. Used for every cost the integration works out (savings, blueprint gains, hot-water advice, the Planner); not for a fixed tariff. 15-minute prices are averaged per hour |
| `solar_share` | How the solar the home used is split for the heat pump's green share ([#641](https://github.com/elRadix/daikin_cycle_ml/issues/641), sensor `solar`): **Proportional** (default) gives it the same green share as the rest of the house, **Heat pump first** the first claim (an upper bound) |
| `battery_target_soc` | The charge (%) the solar plan leaves for the home battery before it counts solar as spare for a boost ([#641](https://github.com/elRadix/daikin_cycle_ml/issues/641)); default 100 (full). Set it to what your battery management actually keeps |
| `battery_target_hour` | The local hour (0-23) by which the battery is to reach that charge. The plan then charges it as late as possible before that hour, so the morning sun can go to a boost first; after it the battery holds its target. Empty (default): as early as possible |
| `capacity_limit_kw` | The quarter-hour demand (kW) the plans may never exceed (capacity tariff, #643). The house plan keeps the heat pump at this minus 0.5 kW for the rest of the house, at most 3 kW. Empty (default): the month's peak so far from a P1 monthly-peak entity (DSMR `maximum_demand_current_month`, HomeWizard `monthly_power_peak_w`), at least 2.5 kW; without one, no limit. Smart hot water may move its scheduled run, and Solar boost may run, when 3 kW for the heat pump plus the busiest usual hour of the house (at least 0.5 kW) fits within it. Cheap-hours preheat follows the same rule, and needs a measured use of the house. Other hot-water methods need their own native capability and safety checks; an unsupported method is not a guaranteed physical capacity limit or permission to write |
| `plan_preheat_k` | How far above the room target (K) the house plan may warm the house in cheap or sunny hours, to coast through expensive ones, or before a cold spell also with a fixed price (#672, #1839). 0 - 3 K; default 1.0. Also on the Planner card's Settings tab |
| `plan_coast_k` | How far below the room target (K) the house plan may let the room cool in expensive hours (#672). 0 - 2 K; default 0.5. 0 = never below the target |
| `energy_not_used` | Inputs you do not have: the features that need them stay off |
| `gas_calorific_kwh_m3` | kWh per m³ of your gas (on the bill; about 10.5-11.5 in Belgium and the Netherlands); empty = 11.0. Used for the boiler's measured efficiency (#644) |
| `gas_price_kwh` | What a kWh of gas costs you, with transport and taxes (hybrids, #644). Empty: the Energy dashboard's gas price per meter unit, converted with the calorific value. Used by `heat_source_cost` |

The scan runs at start-up, whenever the Energy dashboard changes and after
this step is saved. Diagnostics show it under `energy_setup`.

**More than one home battery (beta).** In the Home Assistant Energy
dashboard, list each physical battery once, with its own charge and
discharge statistics. Where your Home Assistant version offers them,
enter each battery's usable capacity in kWh and select its own charge
percentage sensor. If the percentage sensor is not chosen there, DCM
can find it when exactly one battery-class sensor belongs to that
battery's meter device. Do not mix a combined bank meter with its
individual member meters.

In **Configure → Energy**, clear a previously chosen individual
`energy_battery` sensor to enable automatic aggregation. DCM sums the
verified configured capacities and weights the separate charge
percentages by capacity. For example, 4 kWh at 25% plus 8 kWh at 75%
means 12 kWh at 58.3%, requiring 5 kWh to reach 100%. The Planner reserves
that demand before allocating solar to the heat pump.

If you already have a genuine whole-bank charge percentage sensor, you
may keep it as an explicit override. It still needs the complete,
known capacities and distinct meters of the bank; a known individual
battery's sensor cannot be treated as the entire bank. When a capacity
is not provided by the installed Home Assistant version, or a required
charge reading is missing, stale (over 15 minutes), ambiguous or not in
percent, DCM leaves the bank's charge/required energy unverified rather
than assuming one battery, equal capacities, or zero. The solar plan
withholds unverified spare energy. For a bank, its historical charge
rate and house base-load learning also use only hours with valid
charge and discharge statistics from every battery; a missing member
is not treated as zero. If no such charging history exists, DCM still
shows the verified charge and energy needed, but cannot allocate
spare solar. Distinct aliases of the same physical meter cannot be
identified reliably by their entity names; configure each source only
once. Existing meter totals and single battery setups retain their
previous behavior. DCM does not control
the batteries.

**Fixed tariffs and currency (beta).** Home Assistant Energy records fixed
rates as numbers without their currency. In **Configure → Energy**, the
fixed import/feed-in currency fields appear only for a uniquely identified
grid meter and rate. Enter the actual three-letter currency (for example
EUR) of the shown tariff; this does not convert it. An empty field leaves
the existing confirmation alone. Confirm again when the meter or rate
changes. Import and export are confirmed separately. A dedicated cost or
feed-in compensation statistic takes precedence over a retained fixed number;
that inactive rate is not available for currency confirmation.

DCM records the currency and confirmation time for that exact selected
rate. A Home Assistant display-currency change does not convert it.
Planner keeps current and future confirmed rates, including zero and
negative prices, separate from historical observations. It leaves past
slots and any slot starting before confirmation unlabelled; the current
quote and prospective heating estimates can still be shown when confirmed.
A selected fixed rate cannot prove a historical cost before confirmation.
Known source changes discard the old confirmation; changes and reversions
while Home Assistant is offline cannot be observed. An incompatible or
unknown price currency withholds the affected monetary display, not
independent kWh readings or the equipment safety checks.

For price entities, currency must be explicitly declared per kWh by the
selected registry source. A forecast slot requires matching bounded
provider quotes; old Recorder numbers cannot inherit today's currency.
Generated Energy cost sensors, inferred intervals and undenominated
adders are not accepted as quote evidence. No automatic FX conversion or
historical relabelling is performed.

**Price lists.** When the import price is a sensor that lists its coming
hours, the plan uses those hours and nothing after the last one. The Belgian
Electricity Prices integration (`be_electricity_prices`) provides all-in
retail prices including per-kWh network costs and taxes. DCM does not apply
its generic price factor or adder again. See the [Belgian contract selection
guide](BELGIAN_ELECTRICITY_PRICES.md) to choose or switch an installed
supplier/contract.

**Solar forecast.** The plan corrects the solar forecast per hour of the day
with what your panels really made, after 7 learned days for that hour and
only while the correction beats the raw forecast. The plan can therefore show
less sun than your forecast sensor.

**Auto tariff preview (beta).** When there is no configured import price,
Planner can show current and upcoming rates from compatible Home Assistant
integrations. Explicit prices, the Energy dashboard and **Not used** still
take precedence. Auto uses the configured Home Assistant country to filter
markets when available and never infers it from a weather location.

| Market | Existing Home Assistant feed | What the preview shows |
|---|---|---|
| GB | [Octopus Energy: Agile import](https://bottlecapdave.github.io/HomeAssistant-OctopusEnergy/entities/electricity/#current-day-rates), one import meter. Enable that meter's current and next-day rate event entities if disabled. | Half-hour GBP/kWh rates including VAT; no export, Intelligent Go dispatch or Northern Ireland support. |
| BE, FR, NL | [Nord Pool](https://www.home-assistant.io/actions/nordpool.get_prices_for_date/), for the matching market area. | Wholesale rates, not a supplier bill; not a substitute for EDF Tempo, off-peak schedules or other retail tariffs. |
| NL | [EnergyZero](https://www.home-assistant.io/actions/energyzero.get_energy_prices/) | Market rates with VAT, not the supplier's all-in rate. |
| NL | [Zonneplan](https://www.home-assistant.io/actions/zonneplan.get_electricity_prices/), with an electricity contract. | All-in EUR/kWh rates already supplied by Zonneplan; no extra adjustment. |

You do not need to create actions, scripts or template sensors for this
preview. If accounts or markets remain ambiguous, use the existing manual
import-price selection. Source contracts have offline regression tests;
they are not equivalent to verification on a live installation. The public
[redacted Octopus event excerpt](https://github.com/BottlecapDave/HomeAssistant-OctopusEnergy/discussions/619)
covers two historical half-hour prices, not account discovery or tomorrow's
coverage. Nord Pool, EnergyZero and Zonneplan examples are synthetic tests
of the published interfaces.

[ENGIE Belgium](https://www.home-assistant.io/integrations/engie_be/) is
not an auto-preview source. Its dynamic EPEX sensors expose wholesale
price summaries, not the full all-in supplier tariff.

The card identifies the source and how far the continuous quotes extend.
An unavailable source does not quietly switch to another. Auto is a
preview only: no cost history, price adjustment formula or automation
uses these prices. To use a rate in a plan or cost comparison, select the
actual import price in the existing settings. If you have a fixed
tariff, keep it; the planner can still compare heat-pump efficiency at
different outdoor temperatures.

The [Planner card](../dashboard/cards/daikin-planner-card/README.md)'s
Setup tab shows the same inputs (import price, feed-in price, solar
forecast, tank) with where each was found, lets an administrator change
the price sensors and the tank litres, and links to the Energy dashboard
settings and to this step.

Choose one forecast in the Energy dashboard for each solar production
meter. It should cover all panels measured by that meter. A roof with two
faces on one inverter can have one forecast per face, for example two
Forecast.Solar entries for east and west: DCM adds them when they come from
the same integration and each has its own direction or tilt. If one meter
has forecasts from different services or two for the same face, a forecast
is shared by several meters, or only some meters have forecasts, DCM cannot
infer which panels each forecast represents. It withholds the combined forecast
from Planner and forecast-based Solar Boost. Measured solar production
is unchanged. Solar Boost uses local forecast slots even when the time
zone is offset by part of an hour. Its historical learning keeps the
UTC-hour measurement basis, so those differently aligned local slots
are not bias-corrected. Distinct forecasts for independent meters are added only
for hours complete across every source. Missing sub-hour readings are
not zero when the provider's timestamps reveal a shorter interval.
Provider intervals that straddle a displayed hour contribute only their
overlapping share, and every displayed hour must have full coverage.
After sunset, the rolling plan can show partial coverage from tomorrow
even when today's forecast has ended. A successful fetch does not
establish when a provider generated its model.

For Planner input outages, weather and selected solar forecasts retain valid
same-source slots. The tariff preview retains verified published quotes,
including a supported explicitly selected Nord Pool tariff. Its saved daily
chart preserves the provider’s original time slots and leaves gaps blank.
Settings changes,
expired quotes and uncovered hours do not borrow old data. Supported price
and PV entity updates refresh Planner after a short delay to group updates;
providers without update events refresh at their normal polling interval.
None of these fallbacks authorize automatic switching or substitute for
live sensor safety checks or measured electricity costs.

## 5. Reconfigure

**⋮ → Reconfigure** on the integration:

- **Basic:** change the source sensor or the model, keep everything else.
- **Full:** run the whole wizard again with the current values filled in.

History stays; the entry id and entity ids do not change.

## 6. Cookbook

### 6.1 Model not in the list

Type the indoor or outdoor code in the family field first. Still nothing:
choose the basic profile, or Custom with your own data, and add points
later in Configure → Model profile.

### 6.2 Firmware with other attribute names

Attribute mode *Manual* and map only the names that differ; leave the
others empty.

### 6.3 Only the important alerts

Keep the groups `data_quality` and `component_health` on, switch the
others off (Content and language), and turn on quiet hours.

### 6.4 Bivalent and no hot-water tank

**Boiler signals.** In ESPAltherma enable `Bivalent Operation`,
`Boiler Operation Demand` and `Boiler DHW Demand` (German firmware:
`Bivalenter Betrieb`). While `Bivalent Operation` reports `ON`,
boiler-only periods give no heat-pump COP samples and no short-cycle or
pendulum alerts, as on an EVLQ hybrid. With `OFF`, or without it,
the boiler values are ignored: ESPAltherma v1 also sends `OFF` on heat pumps
without a boiler.

| Setup | `dhw_present` |
|---|---|
| Heat pump with a hot-water tank | `auto` |
| No hot-water tank (for example bivalent direct, space heating only) | `never` |
| The boiler heats the tank but the heat pump sees its sensor | `always` |

`binary_sensor.daikin_cycle_ml_dhw_installed` (diagnostic) shows the
result. The `dhw_missing_suspect` repair appears when no tank is detected
but the history has hot-water cycles.

### 6.5 Which heating curve to set

The Efficiency card's Curve tab shows the advised two-point curve in
large type with the field settings it goes in ([1-00]..[1-03]) and how
sure each point is, the unit's own curve (read through the P1/P2 bridge)
and one square per day coloured by the room (blue too cool, green OK,
red too warm). It needs 14 heating days in 3 outdoor bands. Set the
curve by hand at the unit or in the Onecta app: this advice writes
nothing. See `curve_2pt` in [ENTITIES.md](ENTITIES.md).

The second graph is laid out like the Daikin controller. The cold point
sets the water temperature in frost, the mild point the one in mild
weather. Too cold indoors when it freezes: raise the cold point. Too cold
in mild weather: raise the mild point. Change 1 °C at a time and wait two
days.

The curve in the unit is read when a P1/P2 bridge publishes it. Next to
another source, such as ESPAltherma, that works once you chose a P1/P2
connection for this heat pump in the Planner card. ESPAltherma itself does
not read the curve: without such a bridge, fill in the four
numbers from the controller below the graph. Take the space heating curve,
not the one with the tank (hot water). They are kept for the graph and the
advice only; nothing is sent to the heat pump.

On a same-source, non-hybrid feed, the advice can correct for consistently
different measured and requested leaving water temperatures at low compressor
speed. It needs at least two half-hour-or-longer windows each on three
completed local days in the last week, with stable water temperatures and
targets, and agreement within 1 K across daily medians. Startup, defrost,
assisted heat and stale samples do not qualify. Its whole-degree correction
is optional; without this evidence the existing advice is unchanged. No
historical correction is inferred from old database rows or from split
feeds without verified same-time measurements. The sensor and diagnostics
report the separate median of logged relative trim steps when available:
that is evidence about the controller, not an extra correction on top of
the curve fitted from measured water and heat.

### 6.5a Curve advice too eager

Raise `comfort_min_c` so it lowers less, or lower `comfort_max_c` so it
raises less. Link the room thermostat or a room sensor
(`indoor_temp_sensor`) so the comfort guard works from the real room.

### 6.6 Clusters keep failing

`daikin_cycle_ml.recompute_kmeans` with `days: 28`; each mode needs 12
cycles. The result is sent as a notification.

## 7. Scheduled jobs

| Job | When |
|---|---|
| Read the source | Every 30 s |
| Save the ML state | Every 6 h and on stop |
| Maintenance (retention, rollups, VACUUM) | Daily 03:00 |
| Cluster retrain | Sunday 04:00 |
| Status update | Every `status_update_interval_hours` when enabled |

`run_maintenance`, `recompute_baseline` and `recompute_kmeans` run them on
demand.
