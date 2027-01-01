# Reports — native card

Polish follows the Home Assistant language automatically. Set `language: pl` to select it explicitly.

A native card of **Daikin Cycle ML**: `type: custom:daikin-reports-card`.
Day, week, month, year and heating-season reports of your heat pump: COP,
energy, temperatures, flow, cycling, backup heater, defrosts, alerts and ML
anomalies, **compared with the previous period or the same period last
year**, with a verdict per metric. The integration serves the card itself:
nothing to install, no YAML to paste.

**[Installation](#installation)** · **[Options](#options)** · **[The tabs](#the-tabs)** · **[How periods are compared](#how-periods-are-compared)** · **[Troubleshooting](#troubleshooting)**

[CHANGELOG](CHANGELOG.md) · [All cards](../../README.md)

![Earlier illustrative tab tour](tabs.gif)

![Current synthetic Savings: DCM functions, outside them and whole heat pump](../../../docs/images/beta19/report-savings.png)

The weather-normalised split is an estimate, with confidence shown; it is not separately metered DCM savings.

| Overview | Compare | Dark |
|---|---|---|
| [<img src="preview.png" width="200" alt="Reports card">](preview.png) | [<img src="screenshot-compare.png" width="200" alt="Compare">](screenshot-compare.png) | [<img src="screenshot-dark.png" width="200" alt="Dark">](screenshot-dark.png) |

---

## Why

A month with more kWh is not a worse heat pump when it was colder. The
card compares energy **per degree day** and the COP **at the same outdoor
temperature**, so you see whether the heat pump itself did better or worse.

## Installation

1. Update Daikin Cycle ML (Settings → Marketplace) and restart Home Assistant.
2. Refresh the browser once.
3. **Edit dashboard → + Add card**, search **Daikin Cycle ML · Reports**.

Or in YAML:

    type: custom:daikin-reports-card

The first reports are built right after the update, from the history the
integration still keeps (COP samples and energy up to a year back, daily
cycle totals for good). After that, every night after 03:00.

## Options

| Option | Default | Meaning |
|---|---|---|
| `period_type` | `month` | `day`, `week` (ISO, Monday to Sunday), `month`, `year`, `season` or `range` (any dates) |
| `mode` | `all` | `all`, `heating`, `dhw` or `cooling` |
| `compare` | `previous` | `previous`, `last_year` or `none` |
| `default_tab` | `overview` | `overview`, `energy`, `temps`, `cycling`, `events`, `forecast`, `savings` or `compare` |
| `title` | Reports | Card title |
| `language` | Home Assistant | `en`, `nl`, `fr`, `it`, `de` or `pl` |
| `device_id` | first heat pump | When you have several |

The heating season starts in the month set in **Configure → Advanced →
Season**; the degree-day method is set there too (*Automatic* follows the
country of Home Assistant).

## The tabs

| Tab | Shows |
|---|---|
| **Overview** | COP, electricity, heat, running time, starts and quality with their change and a sparkline of the last periods, and a verdict per metric |
| **Energy & COP** | Electricity, heat and COP per mode; every day of the period (electricity with its average, COP on the right axis); the last 12 periods; the days left out of the COP and why. A **day** shows its hours: running minutes and COP per hour |
| **Temperatures** | Outdoor mean / coldest / warmest, leaving and return water, ΔT, flow, degree days; per day (coldest – warmest band, outdoor, leaving and return water) or, for a day, per hour |
| **Cycling** | Starts, runs, mean run, starts per running hour, running time, quality, compressor speed; starts and mean run per day; starts and quality over the last periods |
| **Events & ML** | Backup heater minutes and share, defrosts, ML anomalies, alerts per type; defrosts and backup-heater minutes per day |
| **Heat loss & forecast** | The house's heat loss (W/K) and the heat it needed against the heat delivered; the electricity expected for this weather against the electricity used, with a line on whether that is on, above or below expectation; the day-ahead forecast, its error and the days within 15 %. Per day: electricity used (bars), expected and forecast (lines), and the heat loss per day; days not judged with their reason ([Reports §1.1](../../../docs/REPORTS.md#11-expected-against-actual)). Without a weather forecast the tab asks for one (free: [Open-Meteo Enhanced](https://github.com/sayurin/open_meteo_local), [Reports §1.3](../../../docs/REPORTS.md#13-with-a-weather-forecast)) |
| **Savings** | The electricity used against what the heat pump of your frozen baseline would have used at the same weather for the same heat and hot water ([Reports §9](../../../docs/REPORTS.md#9-savings)): one line with the kWh and how certain it is, expected and used kWh, COP now and of the baseline, starts and backup-heater minutes avoided, the extra for a warmer room, the days under a blueprint, mixed or manual; per day the saving (bars) and the running total (line), the best and weakest day, the days not judged and why, and the total since the baseline. On a hybrid, **Heat pump or boiler** ([#644](https://github.com/elRadix/daikin_cycle_ml/issues/644)): the cost of a kWh of heat now from each source and the cheaper one, and for the week, month or year the share of the heat made by the cheaper source and what the dearer one cost |
| **Solar** | The share of the heat pump's electricity that was your own solar ([sensor `solar`](../../../docs/ENTITIES.md)): straight from the panels, through the battery, from the grid, fed in and its value; per day own solar against the total, the best solar days, how many days the totals hold when meter readings are missing, today's solar plan (forecast per hour, used, spare and the boost window), whether the forecast learning is ready and the counting mode. Without an existing Solar Boost automation: what yesterday's exported solar could have done. Shown with a solar meter in the Energy dashboard |
| **Compare** | Every metric side by side with the change (heat loss, electricity against expected and the forecast error included); kWh per degree day and COP over the last periods |

**Why Good / Watch / Act.** The badge in the header is explained right under
the controls: for example *Worth a look compared with Week 47 · 2026: COP
at the same outdoor temperature −3.3 %; Cycle quality −6.5*. Tap it (or the
badge) for the verdict of every metric on Overview.

**Charts** have gridlines with values, units, a second axis for COP on the
right, the average as a dashed line and the period shown highlighted.
Labels are weekdays in a week, day numbers in a month and local clock times
in a day. Repeated times show their UTC offsets. Each hourly bucket belongs
to the local day when it starts, including buckets that span midnight in
time zones with a fractional UTC offset.

## Choosing a date or a range

- **Day**: a date picker; choose any day with a report, or step with ‹ ›.
- **Date range**: two date pickers, *From* and *To* (by default the last 7
  days up to yesterday). The report is built on the spot from the stored
  days, with every tab and chart, and compared with the same number of days
  just before it, or with the same dates last year.

The same is available as an action: `daikin_cycle_ml.get_report` with
`period_type: range`, `start` and `end`.

## How periods are compared

- **Change**: green when it is better for the heat pump (higher COP,
  longer runs, fewer starts per hour, less backup heater), red when worse,
  grey when it only describes the period (kWh, outdoor temperature).
- **COP, same weather**: COP is calculated in each shared 2 K outdoor
  band, then both periods are averaged with the same weights (pooled
  electricity per band). A change in the weather mix alone does not count
  as a change in efficiency.
- **kWh per degree day**: electricity divided by the degree days of the
  period, so a colder period is not "worse".
- **Verdict**: *Good*, *Watch* or *Act* per metric (for example COP at the
  same weather: Watch from 3 % lower, Act from 10 % lower). A period with
  data on fewer than 80 % of its days is shown but not judged
  (*Incomplete*).
- Days that fail the integration's checks (no energy metered, COP outside
  what physics allows, meter and samples disagree, an unusual COP for the
  weather) are stored but left out of the COP; Energy & COP lists them.

The reports are kept for good; `daikin_cycle_ml.rebuild_reports` rebuilds
them, `daikin_cycle_ml.export_reports` exports them as JSON or CSV.

## Setup tab

While saving, settings fields stay locked until readback settles. If the
connection briefly drops, unsaved edits are restored for the same administrator
and installation only.

Use the top-right **Settings** button to open setup and diagnostics.
**Back** returns to the card. The footer keeps status shortcuts and the
card version. The tab has:

- **Versions**: this card, the integration and the heat pump model.
- **Data the card uses**: source, outdoor temperature, power meter, room temperature, weather forecast, report history; each OK, optional, to check or
  missing, with what to do when it is not OK (for example *No room sensor:
  comfort and heat loss need one*).
- **Rules and numbers**: the thresholds the card judges by and what it has
  learned or stored so far.
- **Settings**: degree-day scheme, weather forecast entity, outdoor sensor. Same labels, help and ranges as
  Settings → Devices & services → Daikin Cycle ML → Configure. An
  administrator can change them here; *Save* reloads the integration. An
  emptied field goes back to the default.
- **Documentation**: this guide and the related docs.
- **Help and bug reports**: *Report an issue* opens a GitHub bug report with
  the card, the versions and the model filled in; **Download** saves the
  diagnostics file as `daikin_cycle_ml_diagnostics_<date>_<time>.json` and **Copy** puts it on the clipboard (Home Assistant's
  diagnostics file for this heat pump, without the list of every other
  custom integration). An administrator account is needed.

Once an automation uses a Daikin Cycle ML blueprint, a badge next to
**⚙ Setup** says who controls the heat pump (🤖 *Controlled by 2
blueprint(s)*, ✋ *Manual control*; orange when a blueprint needs a look).
Tap it for the selected heat pump's Control sensor; the Efficiency
card's **Control** tab has the details and the on / off switches
([check existing controls](../../../docs/CONTROL.md#existing-installations)). Changing the card's
device reloads Setup for the new heat pump and discards any unsaved changes
for the previous one.

A second badge shows the saving once it is measured (#639): for example
*📉 −8 % energy this month · COP +0.3*, against your own frozen baseline at
the same weather; only at medium or high confidence, orange when the heat
pump used more. Tap it for the `savings` sensor; the Reports card's
**Savings** tab has the details ([Reports §9](../../../docs/REPORTS.md#9-savings)).

A third badge shows the green share once there is solar (#641): for example
*☀ 42 % green this month*, the heat pump's electricity from your own
panels, directly or through the battery. Tap it for the `solar` sensor;
the Reports card's **Solar** tab has the details.

## Troubleshooting

| Symptom | Check |
|---|---|
| *No report yet* | The first build runs on the first start after the update; check the log for `Period reports backfilled` |
| *Daikin Cycle ML not found* | The integration is set up and its sensor `last_month_report` exists |
| A period says *Incomplete* | Home Assistant or ESPAltherma was off for part of it |
| Numbers of the current period change | The current week / month / year is rebuilt every night until it ends |
