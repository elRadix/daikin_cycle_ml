# Period reports

Day, week, month, year and heating-season reports of your heat pump, stored
for good and compared with the previous period or the same period a year
earlier. Shown by the [Reports card](../dashboard/cards/daikin-reports-card/README.md),
available to automations through a sensor and a service.

## Contents

- [1. What is in a report](#1-what-is-in-a-report)
- [2. Periods](#2-periods)
- [3. How a day is checked](#3-how-a-day-is-checked)
- [4. Comparing periods](#4-comparing-periods)
- [5. Degree days](#5-degree-days)
- [6. When reports are built](#6-when-reports-are-built)
- [7. Using the reports](#7-using-the-reports)
- [8. Limits](#8-limits)
- [9. Savings](#9-savings)

## 1. What is in a report

Per mode (heating, hot water, cooling) and for the whole heat pump
(`all`):

| Group | Values |
|---|---|
| Energy | Electricity and heat (kWh), COP = heat ÷ electricity over the days that passed the checks |
| Running | Running time, starts, runs, mean run, starts per running hour, duty cycle |
| Quality | Mean cycle quality (weighted by starts), compressor speed |
| Temperatures | Outdoor mean / coldest / warmest, leaving and return water, ΔT, flow (weighted by running time) |
| Weather | Degree days in every scheme ([§5](#5-degree-days)), COP per 2 K outdoor band |
| Events | Backup-heater minutes, defrosts and defrost time, alerts per type, ML anomalies |
| Coverage | Days in the period, days recorded, days with running, days that passed the checks, failed checks per type |
| Expected (`all`, `expect`) | The house's heat loss over the period (UA, W/K), heat needed against the heat delivered, expected electricity against the actual, and the forecast's error and hit rate ([§1.1](#11-expected-against-actual)) |

When trusted boiler activity overlaps a heat-pump run, the water loop can
include gas heat. Reports retain the measured electricity, but leave that
mode’s heat and the whole-day COP unknown. Period COP still uses only
comparable days; period heat stays unknown if any included day is affected.

### 1.1 Expected against actual

Every finished day is judged with the 120 days before it only, the way it
would have been judged that night ([#547](https://github.com/elRadix/daikin_cycle_ml/issues/547)):

- **Heat loss of the day** (`ua_day_w_k`): the day's space heat against the
  room minus outdoor temperature, with the internal and sun gains of the
  [heat-loss fit](BUILDING.md#4-how-the-heat-loss-ua-is-measured). Days the
  fit does not accept get a reason (`ua_day_reason`).
- **Heat needed** (`heat_need_kwh`): what the fit says the house needed at
  that day's room, outdoor temperature and sun, against the heating heat
  (`heat_delta_pct`). Needs a published heat loss.
- **Expected electricity** (`el_expected_kwh`): that heat at the COP the
  heat pump reached at the same outdoor temperature on earlier days, plus
  the hot-water electricity of the same weekday (last 8 weeks). The COP per
  2 K band comes from the meter (days whose heating energy passed the
  checks, at least 3 per band). Bands the meter does not cover (often the
  cold ones) come from the hourly COP of `cop_hourly`, scaled by the ratio
  of meter to hourly COP over the bands both have (`src: hourly`, `scale`).
  Linear between band centres. Against the day's electricity:
  `el_delta_kwh`, `el_delta_pct`.
- **Forecast** (`forecast_el_kwh`, `forecast_error_pct`): the same model
  fed with the day before (its outdoor and room temperature and sun), so it
  only knows what was known at midnight (`forecast_source: persistence`).
  An optional weather forecast replaces it later.
  A logged weather forecast is scored whenever the day's energy is valid,
  also on a day without an expectation (`no_fit`).

A day is not judged (`reason`) without a published heat loss (`no_fit`),
without an outdoor temperature (`no_temperature`), without COP history at
that temperature (`no_cop_history`), with cooling (`cooling`) or when its
heating energy failed the checks (`checks`). When only the hot water failed
a check, the day is judged on heating alone (`el_basis: heating`: heating
electricity against the expected heating electricity). A period adds up the judged days:
UA weighted by the temperature difference, the sums of needed, delivered,
expected and actual energy, and for the forecast the mean absolute error
(`forecast_wape_pct`), the bias and the share of days within 15 %
(`forecast_hit_pct`). The comparison ([§4](#4-comparing-periods)) shows the
change of UA, of the electricity against expected and of the forecast
error, without a verdict.

Existing history is filled once after the update (frozen days and periods
get the block added; their measured values do not change).

### 1.2 The heat forecast sensor

`sensor.daikin_cycle_ml_heat_forecast` applies the same models (from the
days before today) to today as it goes:

- **So far**: every hour at its own measured outdoor temperature, the room
  and the sun so far, plus the hot water: what the heat pump should
  have used by now (`expected_so_far_kwh`), against what it used
  (`actual_so_far_kwh`, `delta_kwh`, `delta_pct`). Hot water runs at its
  own hours: what the tank already used today (up to a normal day's) is
  expected so far, and the rest of the day expects only what is left, so a
  tank heated at night no longer reads as "above expected" in the morning
  ([#605](https://github.com/elRadix/daikin_cycle_ml/issues/605)).
- **Heating and hot water apart**: `heating_so_far_kwh` against
  `heating_expected_so_far_kwh` (`heating_delta_pct`), and
  `dhw_so_far_kwh` next to a normal day (`dhw_kwh`). The cards judge heating
  only, so a tank disinfection does not read as heating above expected
  ([#1663](https://github.com/elRadix/daikin_cycle_ml/issues/1663)).
- **Today** (the state): so far plus the rest of the day at the latest
  hour's outdoor temperature.
- **Tomorrow**: a whole day at today's outdoor mean, yesterday's sun and
  tomorrow's weekday for hot water (`tomorrow_el_kwh`, `tomorrow_cop`).
- **Minimum output**: a unit that ran almost without stopping (mean duty
  90 % or more over the last days) cannot deliver less than its learned
  output at minimum compressor speed. On mild days that output is the
  floor of every hour so far, the rest of today and tomorrow;
  `min_output_floor` says where it applied.
- **Quality**: the error of the day-ahead forecasts of the last 14 days
  (`forecast_error_pct`, the mean absolute error; `forecast_hit_pct`, days
  within 15 %) gives `confidence`: high up to 10 %, medium up to 25 %, else
  low; low with fewer than 7 judged days; `learning` (state unknown) until
  the heat loss is published and the COP has history.

The hours are kept with the day's other accumulators and survive a
restart. `hourly` is not written to the recorder.

On the cards: the Reports card's *Heat loss & forecast* tab, *Today so far*
on the Building card's Live tab and the Efficiency card's Today tab.

| Reports | Building | Efficiency |
|---|---|---|
| ![Reports card, Heat loss and forecast tab](images/forecast/reports-forecast.png) | ![Building card, Today so far](images/forecast/building-today.png) | ![Efficiency card, Today tab with the expected values](images/forecast/efficiency-today.png) |

### 1.3 With a weather forecast

Configure → Home profile → *Weather forecast* (`weather_entity`): any
`weather.*` entity with an hourly forecast (Met.no, Open-Meteo, the
integration of your weather service). The integration reads
`weather.get_forecasts` (type `hourly`) once an hour.

Without one, the Building (Live), Efficiency (Today) and Reports
(Forecast) cards show a note asking for it (#585), and the forecast
repeats today's weather: in a warming or cooling week that is 20-25 % off
every day.

**Recommended: [Open-Meteo Enhanced](https://github.com/sayurin/open_meteo_local)**
(`open_meteo_local`), the best free source for this forecast:

- free, no account and no API key (Open-Meteo's public forecast);
- an hourly forecast **with cloud coverage**, which the sun term below
  uses (the built-in Open-Meteo integration has no cloud coverage, so the
  sun is never taken off a cloudy day);
- days follow your local calendar day, the same day the reports use;
  refreshed every 15 minutes; up to 16 days ahead;
- open source (Apache-2.0); needs Home Assistant 2026.11 or later and
  internet access to `api.open-meteo.com`.

Setup:

1. Install *Open-Meteo Enhanced* as its README describes (Home Assistant
   the Marketplace), restart Home Assistant.
2. Settings → Devices & services → Add integration → *Open-Meteo
   Enhanced* → choose the zone of your house (*Home*). It creates one
   `weather.*` entity for that zone.
3. Daikin Cycle ML → Configure → Home profile → *Weather forecast*: pick
   that entity.

The card note disappears on the next update; `heat_forecast` reads
`source: forecast` within the hour. If the entity cannot be read, the
cards say so (`weather_error`) and the forecast falls back to today's
weather. What the forecast does with it:

- **Rest of today** and **tomorrow** use the forecast hours, each at its
  own temperature and COP; hours the forecast does not cover count at its
  mean. A window needs 75 % of its hours, else the persistence forecast is
  used.
- **Sun**: the sunniest of the last 14 days stands in for a clear day; the
  forecast's cloud cover takes up to three quarters of it away
  (`tomorrow_sun_h`, `tomorrow_cloud_pct`).
- `source` reads `forecast`; `weather_entity` and `weather_error` (the last
  read's problem, if any) are attributes. A failed read keeps the last good
  forecast for 3 hours.
- **Day-ahead log**: after each read, tomorrow's forecast is stored as
  `forecast_log.<day>`. The last one made before the day began judges that
  day: `forecast_source: weather` on the day row, with the persistence
  forecast kept next to it (`forecast_persistence_el_kwh`), so the gain of
  the weather forecast is visible.

Example automation, an evening notification:

    automation:
    - alias: Heat pump - tomorrow's forecast
      triggers: [{trigger: time, at: "20:00:00"}]
      actions:
        action: notify.mobile_app_phone
        data:
          message: >
            Tomorrow about
            {{ state_attr('sensor.daikin_cycle_ml_heat_forecast', 'tomorrow_el_kwh') }} kWh,
            COP {{ state_attr('sensor.daikin_cycle_ml_heat_forecast', 'tomorrow_cop') }}.
            Today so far
            {{ state_attr('sensor.daikin_cycle_ml_heat_forecast', 'delta_pct') }} % against expected.

## 2. Periods

| Period | Key | Bounds |
|---|---|---|
| Day | `2026-11-28` | One local day, against the day before or the same date last year (29 February: the 28th); its report also has the hours of the day (COP, water and outdoor temperature, running minutes) |
| Week | `2026-W48` | ISO week, Monday to Sunday, local time |
| Month | `2026-11` | Calendar month |
| Year | `2026` | Calendar year |
| Heating season | `2026/27` | From the first day of *Season start month* (Configure → Advanced → Season, default October) for twelve months |

A day is final two days after it ended (late cycle closes and hourly
rollups have landed by then); a period is final once it is over and all its
days are final. Final rows are never rewritten, except by a full rebuild.

## 3. How a day is checked

Every mode of every day is checked; a failing day is stored with its
checks and listed in the card, but the first five checks keep its energy
out of the period COP and out of the comparisons.

| Check | Fails when |
|---|---|
| `no_energy` | More than 10 minutes running with less than 0.05 kWh electricity |
| `cop_out_of_range` | COP below 1, or above 0.65 × Carnot × 1.05 at the day's outdoor and water temperature (the same ceiling as every COP sample) |

A mode with an energy check stays out of the day's COP. The whole-day COP
needs the remaining modes to carry at least 90 % of the day's electricity;
otherwise it is unknown (never the hot water's COP shown as the day's).
| `heat_mismatch` | The COP samples cover 70 % of the running time and their heat (flow × ΔT) differs more than 15 % from the heat meter |
| `power_mismatch` | Same, for the electrical power |
| `outlier` | The COP is more than 3 MAD from the median of 30 or more earlier days in the same 2 K outdoor band |
| `runtime_bounds` | Running time longer than the day |
| `low_coverage` | Source data for less than 80 % of the day (Home Assistant or ESPAltherma was off) |
| `clock` | The day has an unexpected length. A 23½- or 24½-hour day is valid when the configured Home Assistant timezone confirms that day’s half-hour DST change. |

The half-hour DST check applies when reports are built. Existing finalised reports
are not rewritten automatically for this check.

## 4. Comparing periods

The reference is the previous period (week 47 for week 48) or the same
period a year earlier (week 48 of last year; week 53 compares with week 52
when last year had none).

- **Change** of every value, in % or, for quality and the backup-heater
  share, in points.
- **COP, same weather**: COP is calculated in each shared outdoor band
  with usable data (at least two). Both periods use the same weights, the
  electricity used by the two periods combined in each band, so different
  mixes of outdoor temperatures cannot by themselves change the result.
- **kWh per degree day**: electricity ÷ degree days (from 10 degree days
  up), the weather-normalised energy use. Only days with a valid COP
  count, on both sides of the division.
- **Trend** over the last 12 periods: the slope of COP, kWh per degree
  day, quality, run length and starts per hour (rising / falling / steady).

Verdicts:

| Metric | Good | Watch | Act |
|---|---|---|---|
| COP (same weather when available) | down less than 3 % | 3-10 % lower | more than 10 % lower |
| kWh per degree day | up less than 5 % | 5-15 % higher | more than 15 % higher |
| Quality | down less than 3 points | 3-10 points lower | more than 10 points lower |
| Mean run | down less than 10 % | 10-30 % shorter | more than 30 % shorter |
| Starts per running hour | up less than 20 % | 20-50 % more | more than 50 % more |
| Backup-heater share | up less than 1 point | 1-5 points | more than 5 points |

Runs of 45 minutes or more on average are always good, and so are the
starts that match them: milder weather or a paused heating shortens long
runs without short cycling.

The overall verdict is the worst of these. When either period has data on
fewer than 80 % of its days, every verdict reads **incomplete**: the
numbers are shown, never judged as if the period were full.

## 5. Degree days

Every scheme is stored for every day; the comparisons use the one set in
**Configure → Advanced → Season → Degree days**. *Automatic* follows the
country of Home Assistant.

| Scheme | Country | Method |
|---|---|---|
| `nl18` | Netherlands (automatic) | 18 °C − daily mean |
| `nl18w` | Netherlands | Same, × 1.1 November-February, × 0.8 April-September |
| `be1515` | Belgium (automatic) | 15 °C − equivalent temperature (0.6 × today + 0.3 × yesterday + 0.1 × the day before) |
| `be165` | Belgium | Same, base 16.5 °C (Synergrid) |
| `fr18` | France (automatic) | 18 °C − (Tmin + Tmax) ÷ 2 (DJU) |
| `fr17`, `fr15` | France | Base 17 °C or 15 °C |
| `cdd18` | All | Cooling degree days: daily mean − 18 °C |

Other countries use `nl18`. The temperature is the outdoor sensor of the
heat pump, averaged over the whole day; days from before this feature use
the hours the compressor ran.

## 6. When reports are built

- **After the update**, once on the first start, from all history the
  integration still has: daily cycle totals (kept for good), energy and
  runtime per day (400 days), COP samples and hourly COP (365 days). Older
  days get the cycle values only; their coverage shows it.
- **Every night** after the 03:00 maintenance: the days since the last
  build and their periods. The current week / month / year grows until it
  ends.
- **On heating-season start change**: only the season ranges and their
  totals are rebuilt from saved daily reports when the entry reloads.
- **On request**: `daikin_cycle_ml.rebuild_reports` (now), with `full: true`
  to clear and rebuild everything (days older than the kept history are then
  lost).

The tables `daily_stats` and `period_reports` are described in
[Database §2.8](DATABASE.md#28-daily_stats).

## 7. Using the reports

- **Reports card**: `type: custom:daikin-reports-card`
  ([manual](../dashboard/cards/daikin-reports-card/README.md)).
- **Sensor `last_month_report`**: the COP of the last finished month; its
  attributes hold `period`, `el_kwh`, `th_kwh`, `el_per_dd`,
  `cop_vs_previous_pct`, `cop_vs_last_year_pct`, `verdict_vs_previous`,
  `verdict_vs_last_year`, the weather-matched `cop_matched_vs_previous_pct`
  the verdict judges, `verdict_by_vs_previous` (what made it *watch* or
  *act*), `coverage_days` (share of the month's days with data: 1 = every
  day) with `days_with_data` / `days_in_period`, and more ([Entities](ENTITIES.md#24-cop)). See the
  [monthly report recipe](RECIPES.md#monthly-report-to-your-phone).
- **Service `get_report`** (*Return response* in Developer tools):

```yaml
action: daikin_cycle_ml.get_report
data:
  period_type: month
  period: "2026-11"
  mode: heating
  compare: last_year
```

- **Service `export_reports`**: days or periods as JSON or CSV, for a
  spreadsheet.

## 8. Limits

- Costs are not part of the reports (tariffs differ too much).
- COP needs electrical energy: without a power sensor or ESPAltherma
  power values, reports show running, temperatures and events only.
- A heat pump replaced or set up again starts a new history.

## 9. Savings

Savings answer one question: does the heat pump now use less electricity
than it did before, at the same weather? Two things count: it turns
electricity into heat better, and it makes less heat because DCM keeps the
room from getting warmer than needed. They are measured
against your own history, never against a datasheet or other homes (#639).

![Current Reports Savings example showing DCM functions, outside them and whole heat pump](images/beta19/report-savings.png)

Synthetic low-confidence weather-normalised estimates: the split is not separately metered DCM savings. Preliminary days are excluded from final totals.

### 9.1 The frozen baseline

The expected-against-actual figures of [§1.1](#11-expected-against-actual)
follow the house over the last 120 days, so an improvement fades out of
them. Savings use the same models (heat-loss fit, COP per 2 K outdoor band,
hot-water kWh per weekday and hot-water COP), frozen once:

| Source | When |
|---|---|
| `blueprint` | Historical compatibility name for a control-attributed baseline; a qualified control write with at least 14 qualifying days before it |
| `own_history` | Without a blueprint: the first day after 30 qualifying days on which the fit is published and COP bands exist. A blueprint baseline replaces it once a blueprint writes |
| `reset` | The service `daikin_cycle_ml.reset_savings_baseline`: the days before today |

A qualifying day is a finalised day with valid heating (and hot-water)
energy, no cooling and an outdoor temperature. The baseline is stored in
`model_state['savings_baseline']` and does not move afterwards.

### 9.2 One day

A complete day that is not final yet gets a preliminary figure per function
the next morning ([#1970](https://github.com/elRadix/daikin_cycle_ml/issues/1970)):
attribute `provisional` of the savings sensor. It is for the Planner chart only and
is never stored or added to a total.

Each finalised day from the freeze day on gets a `savings` block:

- `el_expected_kwh`: the heat the day delivered divided by the frozen COP at
  the day's outdoor temperature, plus the day's hot-water heat
  divided by the frozen hot-water COP
  ([#1918](https://github.com/elRadix/daikin_cycle_ml/issues/1918)), plus
  `less_heat_kwh`. Without measured hot-water heat the frozen kWh of the
  weekday counts instead. `saved_kwh` = expected - used, `saved_pct`
  the same in per cent.
- `less_heat_kwh`: the electricity not needed because the room was cooler
  than in the baseline; negative when it was warmer. It counts only for the
  part of the day a heating function was on Automatic (or a blueprint ran),
  and it is an estimate from the house's heat loss
  ([#1883](https://github.com/elRadix/daikin_cycle_ml/issues/1883)). A pause
  after which the room gets just as warm saves no heat, so hours without
  heating are not counted as such.
- `dhw_saved_kwh`: the hot-water part of `saved_kwh`: the same heat with a
  better COP than under your earlier schedule. Using less hot water is not a
  saving, and using more is not a loss.
- `cop` against `cop_base`; `starts_avoided` (frozen starts per running hour
  x running hours, minus the starts); `buh_avoided_min` (frozen BUH minutes
  per degree day x degree days, minus the BUH minutes).
- `heat_expected_kwh`: the heat the frozen house needed at the day's
  weather and room temperature, scaled by the fit's own error over the
  baseline days (`heat_scale`). It moves with the season, so it is not part
  of the saving.
- `room_kwh`: electricity for a room warmer (+) or cooler (-) than the
  baseline's room temperature over the whole day, whoever set it. Only the
  controlled part is in the saving (`less_heat_kwh`).
- `control`: `blueprint` (90 % of the day or more under a blueprint),
  `manual` (10 % or less) or `mixed`, with `control_share`.

A day colder or warmer than any band the baseline saw (one band of margin)
gets `reason: out_of_range` and no figures: the baseline never ran in that
weather.

### 9.3 A period

Weeks, months and seasons sum their days (`savings` in each period report).
The daily differences give the confidence:

| Status | Meaning |
|---|---|
| `collecting` | Fewer than 7 judged days, or a baseline of fewer than 14 days |
| `no_difference` | The difference is inside twice the standard error of the daily differences |
| `measured` | Confidence `high` (28 days or more, over three standard errors), `medium` (14 days or more) or `low` |

`shown: true` means measured with medium or high confidence. The cards always
show the kWh, with how certain it is; the badge in the footer and the state of
the `savings` sensor wait for `shown`
([#1885](https://github.com/elRadix/daikin_cycle_ml/issues/1885)). Days with a function in control (`blueprint` in the data),
mixed days and days without control (`manual` in the data) are counted apart
(`control_days`). A day counts as controlled when an authorised Planner
function was on Automatic, or an older blueprint automation reported, for at
least 90 % of the day ([#1822](https://github.com/elRadix/daikin_cycle_ml/issues/1822)).
A saving in such a period is a difference in that period, not proof that the
function caused it.

The Reports card's **Savings** tab shows the period's figures, a running
total per day, the best and weakest day and the days not judged with the
reason; the baseline and the total since it come from the `savings` sensor.

**Per function** (Planner, Savings tab): each function on Automatic, built-in
or blueprint, gets its share of the day. A hot-water function gets the
hot-water part, a heating function the rest. Heating functions that ran on
the same day share it equally. "What DCM saves" is the sum of the list; a year
is the total since the baseline. The amount comes from the price of each day.
When a day has no proven price it is kWh × the average price you paid in that
period. The last 14 days are worked out again at every refresh; older days once,
when an update changes the formula.

**Three lines that add up** (Planner and Reports, Savings tab) ([#1887](https://github.com/elRadix/daikin_cycle_ml/issues/1887)):

| Line | What it counts |
|---|---|
| By the DCM functions | The sum of the functions on Automatic |
| Outside the DCM functions | The rest: days and hot water that DCM did not control. A minus means more electricity than expected |
| Whole heat pump | The two together: the period's `saved_kwh` |

The chart in the Planner stacks the saved kWh per function: per day for a week
or month, per month for a year. A loss stands below the zero line. The
`savings` sensor has the figures per controller in `daily` (the current week
and month) and `monthly` (the last 12 months)
([#1889](https://github.com/elRadix/daikin_cycle_ml/issues/1889)).

`get_report` returns the first line as `data.savings.functions` (`kwh`, and
`price_paid`: the average price you paid in that period, empty without a proven
price). The Daily summary's percentage is about the whole heat pump.

### 9.4 Limits

- A room that is cooler because you lowered the target yourself counts as a
  saving too while a heating function is on Automatic. Another room sensor
  shifts the figure as well.
- Fewer showers look like a hot-water saving.
- Using more of your own solar power or cheaper hours lowers the cost, not
  the kWh. That is in the Solar tab and in the measured cost, not here.
- A baseline from the shoulder season judges no cold days until a reset in
  winter; prod-1's own-history baseline (October) left out a -2 °C day.
- Changes outside the heat pump (insulation, a new occupant, the hot-water
  habits) move the figures as well.
- Hybrid boiler gas is not part of the saving yet.

### 9.5 Over years

`savings_total` (and the cost totals) keep every day's saving in Home
Assistant's long-term statistics
([Entities](ENTITIES.md#totals-for-long-term-statistics)). A reset of the
baseline changes no day already counted.

### What you could have saved

The Planner's **Savings** tab lists every function that is off or only
advises, with an estimate for the last 30 days
([#1921](https://github.com/elRadix/daikin_cycle_ml/issues/1921)):

- Room start/stop, comfort trim and the mild-weather guard: DCM replays the
  last 30 days as if the function had been on.
- Smart hot water: before each run DCM compares the best start with the usual
  one. It adds up the difference in electricity and own solar power. This
  needs a hot-water schedule in Onecta and starts empty after the update.
- Solar boost: the exported solar power the heat pump could have used, no
  more than the house can store.

These are estimates, not measurements. They are never added to the savings,
and there is no total: two functions can count the same electricity. Below
1 kWh the card says there is little to gain. When Smart hot water moved runs,
**Per function** shows their extra own solar power.
