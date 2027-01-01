# Daily summary — native card

Polish follows the Home Assistant language automatically. Set `language: pl` to select it explicitly.

A native card of **Daikin Cycle ML**:
`type: custom:daikin-daily-summary-card`. Six tabs (Today, Overview,
Quality, Cycles, Duration, Events), today's live run and alerts, day
details on tap, English / Dutch / French / Italian / German / Polish, light and dark theme. The
integration serves the card itself: **nothing to install, no YAML to
paste**, and it updates with the integration.

**[Installation](#installation)** · **[Options](#options)** · **[Tabs](#tabs-overview)** · **[Troubleshooting](#troubleshooting)**

[CHANGELOG](CHANGELOG.md) · [All cards](../../README.md)

![Tab tour](showcase.gif)

On **Today**, expand **Why today?** to see up to three observations
with a follow-up check. Compare backup heat with hot-water demand and
outdoor conditions. When two defrost counts disagree, compare their
sources without adding them. Low quality alone cannot establish the cause.

![Earlier illustrative Today tab](screenshot-today.png)

![Current Today baseline footer; unavailable live values shown as dashes](../../../docs/images/beta19/daily-summary-baseline.png)

Current synthetic example: whole-heat-pump electricity against the comparable baseline, not a measured DCM-only effect.
![Overview tab](screenshot-overview.png)
![Quality tab, day details open](screenshot-quality.png)
![Cycles tab](screenshot-cycles.png)
![Duration tab](screenshot-duration.png)
![Events tab](screenshot-events.png)

---

## What it shows

| Tab | Content |
|---|---|
| **Today** | Live run (mode, how long, since when, live score); today's cycles, starts, runtime, COP, green share, quality, backup-heater time and defrosts; one line against your savings baseline (#639: the last judged day, *yesterday −10.2 % (1.5 kWh less)*, "yesterday" by Home Assistant's calendar, and the month's figure or its status); **today's alerts** (tap one for its details; 3 shown, *Show all* for the rest) |
| **Overview** | Period quality, cycles (and per day), runtime, average cycle, backup-heater minutes, defrosts; runtime per mode; best and worst day; trends |
| **Quality** | Quality per day with good / mid / low bands, the period average and an axis that fits the data; good / mid / low days |
| **Cycles** | Cycles per day stacked per mode, with the average; total, per day, busiest day, average cycle |
| **Duration** | Runtime per day, one block per run with its duration inside (1.9.0), and the average; tap a day for the whole length of its cycles; total, per day, average and longest cycle |
| **Events** | Defrosts and backup-heater minutes per day; totals, defrosts per cycle, days with backup heater |

*vs. the [Daily summary (tabbed)](../daily-summary-tabbed/README.md) YAML
card:* the same per-day data and figures, plus the **Today** tab with the
live run and today's alerts, a **visual editor**, the **card picker**,
**several heat pumps**, and **no frontend cards from the Marketplace**. Updates arrive with
the integration: no re-pasting.

On **Today**, if the equipment's defrost count differs from the count DCM
observed, the tile shows both with their sources. The card does not add the
counts or change the totals stored in history.

### Hybrid activity today

![Hybrid Today view showing three stacked session bars and one expanded timeline](screenshot-hybrid-sessions.png)

*Native card rendered with synthetic ESPAltherma hybrid data.*

On supported hybrid systems, the Today tab shows measured compressor-on
time and verified starts separately from the active and last recorded
heating episodes. An episode can span gas support and a defrost without
representing uninterrupted compressor operation.

Phase bars show observed heat-pump-only, combined, boiler-only, defrost
and unknown time. The coverage line reports classified time, including
observed idle time, and unknown time can include a sampling gap. Time
before the first observation is not inferred. A dash means no confirmed
value; zero with evidence means none was observed.

For supported P1/P2 and ESPAltherma v1/v2 configurations, each observed
heating session has a left-to-right bar. Segment width shows elapsed time,
not energy or cost. Bars share the same scale: an unfilled track is simply
a shorter session, while a striped segment is unknown time. Open a row
to see the time range for each segment.

| Segment | Meaning |
|---|---|
| **Heat pump** | The compressor was observed running without a boiler signal. |
| **Heat pump + gas** | Both sources reported activity; the same time is counted only once. |
| **Gas** | The boiler signal was active with the compressor off. |
| **Defrost** | Defrost was reported. When the heating session is known to continue, it is not shown as a new session. |
| **Unknown** | The required signals were missing, stale or disagreed; the card does not guess. |

On ESPAltherma, the boiler signal represents heating demand, not
independently measured gas combustion. A data gap does not prove a stop
or a new start. Older episodes without phase data keep their existing
duration; the card does not reconstruct individual phases from daily totals.

---

## Requirements

### Backend

- **daikin_cycle_ml** `>= v1.25.0`.

### Frontend

- None. No button-card, stack-in-card, card-mod or mushroom; no Lovelace
  resource. The integration registers the card on every dashboard.

---

## Installation

1. Update Daikin Cycle ML (Settings → Marketplace) and restart Home Assistant.
2. Refresh the browser once (`Ctrl`+`Shift`+`R`; in the app: pull down).
3. **Edit dashboard → + Add card**, search **Daikin Cycle ML · Daily summary**.
4. Pick the options in the visual editor (all optional) and **Save**.

Or in YAML (**+ Add card → Manual**):

    type: custom:daikin-daily-summary-card

The card finds its entities by itself (any language, renamed entities
too) and shows your heat pump model in the header.

---

## Options

All optional. The visual editor sets them; in YAML:

| Option | Default | Values | Effect |
|---|---|---|---|
| `device_id` | first found | a Daikin Cycle ML device | Which heat pump, when you have more than one |
| `title` | Daily summary | text | Header title (the model is added) |
| `default_tab` | `today` | `today`, `overview`, `quality`, `cycles`, `duration`, `events` | Tab shown first |
| `window` | `7` | `7`, `15`, `30` | Days shown first (tabs Overview to Events) |
| `tabs` | all | list of tabs | Tabs to show, in this order |
| `language` | auto | `en`, `nl`, `fr`, `it`, `de`, `pl` | Card language; auto = Home Assistant language, then the integration language, then English |
| `show_help` | `true` | `true`, `false` | Explanation line under each tab |

### Language and theme

The card speaks the Home Assistant language (English, Dutch, French, Italian, German or Polish);
`language` forces one. Numbers and dates follow that language (`5,2` in
Dutch and French). Colours come from the Home Assistant theme, so the dark
theme needs no option:

![Today, dark theme](screenshot-dark-today.png)

| Dutch | French |
|---|---|
| ![Vandaag](screenshot-nl-today.png) | ![Aujourd'hui](screenshot-fr-today.png) |

---

## Tabs overview

### Today

What the heat pump does right now and today's totals. The green dot pulses
while the compressor runs. When the first cycle since setup is still
running, a note explains that quality and per-cycle numbers appear when the
compressor stops (normal for a heat pump that runs for days at minimum
speed).

### Overview

The period at a glance: quality is the **average of all cycles** in the
period (#436), the same figure as the other summary cards. Tap the best or
worst day to open it on the Quality tab.

### Quality

One point per day: the average score of the cycles that started that day.
Bands: good ≥ 70, mid 40–70, low < 40; the dashed line is the period
average.

A day covered only by a run that started earlier (one run of several days)
shows that run's score as an open, dashed point. It is not counted again in
the average or the day counts.

When the scoring rule changes, DCM converts older days to the current rule
while reading, so the line and the average cover the whole period. The stored
scores do not change. Days that cannot be converted (their runs were already
cleaned up) get their own piece of line and no shared average.

### Cycles

Cycles per day per mode (heating, hot water, cooling). A cycle counts on the
day it starts. The light part of a bar, and the number after the plus, is a
run that began the day before or is still going. Many short cycles
cost efficiency and wear; the average run is in the tiles.

### Duration

Compressor runtime per day per mode. A run that crosses midnight counts on
both days, each with its own part.

### Events

Defrosts and backup-heater minutes per day, from the integration's per-day
event counters. Few is good.

---

## Day details

Tap a bar, a point or the best / worst day to open that day:

![Day details](screenshot-dark-quality.png)

| Field | Meaning |
|---|---|
| Quality | Average score of the day's cycles |
| Cycles, runtime | Cycles started that day, runtime on that day |
| Avg run segment | Average duration of the segments on that day, including an open run's elapsed portion |
| Longest run segment | Longest portion of any run on that day |
| Backup heater, defrosts | Minutes and events of the day |
| Per mode | Cycles, runtime and quality of heating, hot water and cooling |

A run that crosses midnight contributes one segment to each day it runs. The period tiles are for whole cycles since 1.9.0; with an older integration they summarize the daily segments.

Tap the day again or ✕ to close. Keyboard: Tab to a tab, the best / worst
day or an alert, Enter to open.

---

## Entity compatibility

| Entity (English id) | Used for |
|---|---|
| `sensor.daikin_cycle_ml_daily_summary_recent` | Per-day rows (`days`, `runs`, `events_by_day`): tabs Overview to Events |
| `sensor.daikin_cycle_ml_hp_specs` | Model, family, power, refrigerant in the header |
| `sensor.daikin_cycle_ml_current_cycle` | Live run: mode, duration, start |
| `sensor.daikin_cycle_ml_quality_today` | Quality today, live score |
| `sensor.daikin_cycle_ml_cycles_today`, `…_compressor_starts_today`, `…_runtime_compressor_today`, `…_cop_combined_today`, `…_runtime_buh_today`, `…_defrost_count_today` | Today's tiles |
| `sensor.daikin_cycle_ml_solar` | Today's green share (shown when DCM knows your solar meter) |
| `sensor.daikin_cycle_ml_alerts_today` | Today's alerts |
| `sensor.daikin_cycle_ml_cycle_state`, `…_last_cycle` | Integration language; first-cycle note |

The card looks entities up in the entity registry by their translation key,
so Dutch and French ids (`sensor.daikin_cycle_ml_recent_dagoverzicht`,
`sensor.daikin_cycle_ml_resume_des_derniers_jours`) and renamed entities
work. With two heat pumps, `device_id` picks one; without it the card uses
the first it finds.

---

## Customization examples

Quality first, two weeks:

    type: custom:daikin-daily-summary-card
    default_tab: quality
    window: 15

Only today and events, no explanations, in Dutch:

    type: custom:daikin-daily-summary-card
    tabs: [today, events]
    language: nl
    show_help: false

Second heat pump:

    type: custom:daikin-daily-summary-card
    title: Garage
    device_id: 3958a89df58ce6bdbc0af7481004d13b

---

## Setup tab

While saving, settings fields stay locked until readback settles. If the
connection briefly drops, unsaved edits are restored for the same administrator
and installation only.

Use the top-right **Settings** button to open setup and diagnostics.
**Back** returns to the card. The footer keeps status shortcuts and the
card version. The tab has:

- **Versions**: this card, the integration and the heat pump model.
- **Data the card uses**: source, water temperatures, flow, outdoor temperature, power meter, model; each OK, optional, to check or
  missing, with what to do when it is not OK (for example *No room sensor:
  comfort and heat loss need one*).
- **Rules and numbers**: the thresholds the card judges by and what it has
  learned or stored so far.
- **Settings**: the cycle thresholds: short run and short pause, good run, good pause and good ΔT, target cycles per day, pendulum limit. Same labels, help and ranges as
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
Tap it for the Control sensor; the Efficiency card's **Control** tab has the
details and the on / off switches ([check existing controls](../../../docs/CONTROL.md#existing-installations)).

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

### Card not in the card picker / "Custom element doesn't exist"

The integration loads the card when it starts. Check that Daikin Cycle ML
is set up and running, then refresh the browser (`Ctrl`+`Shift`+`R`).

### "Daikin Cycle ML entities not found"

The integration is not running, or `device_id` points to another device.
Remove `device_id` to use the first heat pump found.

### "No daily data yet"

Normal on the first day: the per-day tabs fill after midnight. The Today
tab works from the start.

### "The first cycle is still running"

Normal for a heat pump that has run without stopping since setup: quality
and per-cycle numbers come when the compressor stops for the first time.

### Old look after an update

Refresh the browser once. The card URL carries the integration version,
so a normal refresh is enough.

---

## Data & limitations

- Days come from `daily_summary_recent` (up to 30 days shown).
- Quality and cycle counts belong to the day a cycle started; runtime is
  split over the days a run covers.
- Today's alerts show the integration's alert history of today (the same
  list as `sensor.daikin_cycle_ml_alerts_today`).
- The live run duration refreshes every minute.
- Screenshots are rendered from the states of a real integration (tests
  `tests/test_daily_summary_native_card.py`).

### P1/P2 phase observations

The active heating episode is not the measured compressor-on counter.
Compressor time covers verified samples and may be lower than actual running
time. Hybrid phases need recent readings for each required P1/P2 signal.
Unchanged values may not get a fresh timestamp in Home Assistant, and some
bridge output modes may publish only when values change. Missing intervals
stay unknown rather than being counted as off. Diagnostics show each
mapped input's report age and eligibility at the last phase sample.

See [Home Assistant's MQTT documentation](https://www.home-assistant.io/integrations/mqtt/)
and the [P1/P2 MQTT output filter](https://github.com/Arnold-n/P1P2MQTT/blob/56fa520/doc/P1P2MQTT.md#commands-to-be-executed).
No bridge or MQTT setting change is required for the card.
