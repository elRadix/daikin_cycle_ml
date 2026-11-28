# Building — native card

A native card of **Daikin Cycle ML**: `type: custom:daikin-building-card`.
Your house as the heat pump measures it: **heat loss** (W/K), the **peak
load** at the design temperature, **W/m²** and the insulation class, the
installer's calculation and the heat pump size against it, **degree days**
and heat per degree day, and your home profile. The integration serves the
card itself: nothing to install, no YAML to paste.

**[Installation](#installation)** · **[Options](#options)** · **[The tabs](#the-tabs)** · **[How the heat loss is measured](#how-the-heat-loss-is-measured)** · **[Troubleshooting](#troubleshooting)**

[CHANGELOG](CHANGELOG.md) · [All cards](../../README.md)

| Overview | Heat loss | Dark |
|---|---|---|
| [<img src="preview.png" width="200" alt="Building card">](preview.png) | [<img src="screenshot-heat-loss.png" width="200" alt="Heat loss">](screenshot-heat-loss.png) | [<img src="screenshot-dark.png" width="200" alt="Dark">](screenshot-dark.png) |

---

## Why

The heat loss of the house decides everything else: the heat pump size, the
heating curve, how long the floor keeps the room warm. The card measures it
from your own heat pump's data, so you see what insulation work changed and
whether the installer's calculation was right.

## Installation

1. Update Daikin Cycle ML (HACS) and restart Home Assistant.
2. Refresh the browser once.
3. **Edit dashboard → + Add card**, search **Daikin Cycle ML · Building**.

Or in YAML:

    type: custom:daikin-building-card

On the first start the integration fills earlier days from the history it
keeps (COP samples and the room temperature of each run). The heat loss is
shown after 14 valid days with at least 6 K between the coldest and the
mildest of them.

## Options

| Option | Default | Meaning |
|---|---|---|
| `default_tab` | `overview` | `overview`, `heat_loss`, `degree_days` or `profile` |
| `title` | Building | Card title |
| `language` | Home Assistant | `en`, `nl` or `fr` |
| `device_id` | first heat pump | When you have several |

The floor area, the type of home, the design temperature and the
installer's value are set in **Configure → Home profile** (all optional).

## The tabs

| Tab | Shows |
|---|---|
| **Overview** | Heat loss (± uncertainty), peak load at the design temperature, W/m² with the class, heat per degree day, today's degree days; the installer's calculation and the heat pump size against the peak |
| **Heat loss** | Every valid day as a point (heating power against indoor − outdoor) with the fitted line; the fit (gains, sun, r², the outdoor temperature where heating stops); the days left out and why |
| **Degree days** | Today, yesterday and the season; heat per degree day over 7 / 30 days and the season |
| **Profile** | Your home profile and where to change it |

## How the heat loss is measured

- Each day gives one point: the mean space-heating power (flow × ΔT of the
  heat pump, hot water and defrost excluded) against the mean room minus
  outdoor temperature, plus the sun.
- A weighted fit of `power = UA × (room − outdoor) − gains − sun` gives the
  heat loss UA in W/K. Recent days weigh more (60-day half-life), so the
  value follows insulation work.
- A day is left out when less than 90 % of it was measured, the room
  drifted more than 0.5 K (the floor stored or gave back heat), defrost
  took more than 10 % or no heating was needed.
- Peak load = UA × (reference room − design temperature). The class
  (passive … poorly insulated) is shown only when the uncertainty is
  15 % or less.
- Until the value is published, the card shows the provisional value and
  the dashed line.

The Performance card shows the same heat loss as one line: what the house
needs at today's outdoor temperature next to what the heat pump gives.

## Troubleshooting

| Symptom | Check |
|---|---|
| *Learning: n of 14 valid days* | Wait for more heating days; colder and milder days are both needed |
| *No flow measurement* | The heat loss needs the water flow (ESPAltherma `Flow sensor (l/min)` or a flow entity) |
| No W/m² | Set the floor area in Configure → Home profile |
| *Daikin Cycle ML not found* | The integration is set up and its sensor `building_heat_loss` exists |
