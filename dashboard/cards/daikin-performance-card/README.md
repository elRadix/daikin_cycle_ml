# Performance — native card

Polish follows the Home Assistant language automatically. Set `language: pl` to select it explicitly.

A native card of **Daikin Cycle ML**:
`type: custom:daikin-performance-card`. A car-style cluster that shows how
hard your heat pump works **against what its own model can deliver** at
today's outdoor and water temperature: capacity used, compressor speed and
electrical power, the COP against the Daikin rating point, and how much
heat the heat pump still has in reserve. The integration serves the card
itself: nothing to install, no YAML to paste.

**[Installation](#installation)** · **[Options](#options)** · **[What the dials show](#what-the-dials-show)** · **[Model profile](#model-profile)** · **[Where the maximum heat comes from](#where-the-maximum-heat-comes-from)** · **[Troubleshooting](#troubleshooting)**

Expand **Why compare these conditions?** below the verdict. For a useful
comparison, choose steady heating runs with similar outdoor and leaving-water
temperatures. Check the source below the dial before comparing a measured
value with a learned limit, an estimate or a datasheet value.

[CHANGELOG](CHANGELOG.md) · [All cards](../../README.md)

| Phone | Model profile | Dark |
|---|---|---|
| [<img src="preview.png" width="200" alt="Performance card">](preview.png) | [<img src="screenshot-profile.png" width="200" alt="Model profile">](screenshot-profile.png) | [<img src="screenshot-dark.png" width="200" alt="Dark">](screenshot-dark.png) |

---

## Why

A single "load" of heat output ÷ nominal kW hides what matters. In mild
weather a 12 kW unit making 5 kW is relaxed; in frost with hot water the
same unit can be at full compressor speed while that number still says
65 %. This card measures the heat against what *your model* can deliver at
*this* outdoor and water temperature.

## Installation

1. Update Daikin Cycle ML (Settings → Marketplace) and restart Home Assistant.
2. Refresh the browser once.
3. **Edit dashboard → + Add card**, search **Daikin Cycle ML · Performance**.

Or in YAML:

    type: custom:daikin-performance-card

## Options

| Option | Default | Meaning |
|---|---|---|
| `primary_load` | `compressor` | The big dial: `compressor`, `thermal` or `electrical` |
| `title` | Performance | Card title |
| `language` | Home Assistant | `en`, `nl`, `fr`, `it`, `de` or `pl` |
| `device_id` | first heat pump | When you have several |

The limits are not card options: they belong to the integration, so every
card and alert uses the same values (see [Model profile](#model-profile)).

## What the dials show

| Dial | Formula | Limit comes from |
|---|---|---|
| **Capacity used** | heat output ÷ maximum heat at (outdoor, water) | [maximum heat](#where-the-maximum-heat-comes-from), interpolated between the points |
| **Compressor** | speed ÷ maximum (the dial starts at 0 rps, so a compressor below its minimum still shows; #491) | your values, or learned from your runs (the highest speed at least 3 runs reached in the last year) |
| **Electrical power** | electrical input ÷ maximum input | maximum heat ÷ COP at (outdoor, water), at least Daikin's maximum input at A7/W35 (EPRA08/10/12: 1.69 / 2.04 / 2.28 kW). Frost and warmer water need more power |
| **COP vs rating point** | live COP ÷ COP of the Daikin rating point at (outdoor, water) | datasheet COP points, Carnot-scaled outside them. A heat pump at part load is normally above its rating point |

**Reserve** is the heat the heat pump can still add at this outdoor and
water temperature (an estimate). When the unit delivers more than the
estimate, the maximum is raised to what it does: a heat pump cannot
deliver more than it can.

**At its limit** (red) only when both are true over the last hour of
settled heating (1.7.2, [#623](https://github.com/elRadix/daikin_cycle_ml/issues/623); settled leaves out the first 30 minutes of a run,
20 minutes after a defrost and the backup heater):

- the leaving water stays more than 2 K below its target (the unit cannot
  keep up), and
- the compressor runs within 10 % of a **confirmed** top speed (your
  value in the model profile); without one, the heat is at the estimated
  maximum.

The backup heater is shown from its own signal, never predicted: the
Daikin controller switches it on by its settings (equilibrium
temperature, delay after a start, defrost, emergency mode). When it runs
while the heat pump still has reserve, the card says so.

**Cold day** compares the building's peak load at your design temperature
with the heat the heat pump can give there with water of 35 °C. It shows
once the heat loss of your home is known. During a hot-water run the card
says that the heat goes to the tank.

Verdicts: running with room to spare, working hard, at its limit (with or
without the backup heater), backup heater on with reserve, defrost,
compressor off, and water far above its target (the rooms may take less heat
than the heat pump makes). While the water warms up, recovers from a defrost or
the hour is still collecting, a full-speed compressor shows *Near its
limit*, never *At its limit*. See the [advice catalogue](../../../docs/ADVICE.md).

## Model profile

Open **▸ Model profile** on the card (or **Configure → Model profile** in
Home Assistant). It starts from the datasheet of the model chosen in setup:

- **Compressor minimum / maximum**: learned from your own runs after 20
  steady runs. A learned maximum is the highest speed at least 3 runs reached (mild
  weather rarely needs full speed); type your unit's top speed to confirm it.
- **Points**: per outdoor and water temperature the **maximum heat**
  (`hmax`) and the **spec COP** at the Daikin rating point.
- **Add point** for a condition the datasheet does not list: on the last
  row of the table type the outdoor and water temperature (for example
  −7 and 35) and the maximum heat in kW and/or the COP from your
  datasheet's capacity table at that condition, then press **Add point**.

Every value shows its source: **Datasheet**, **Estimate**, **Learned** or
**Manual**. **Remove my value** goes back to the other sources. Your
values are saved in the integration and used everywhere: COP against the
datasheet, the normalised COP, alerts and the other cards.

## Where the maximum heat comes from

The same rule for every model. Daikin's EN 14511 capacities in a datasheet
are **rating points**: Daikin chooses the compressor speed per test point
(EPRA08, 10 and 12 all list 6.17 kW at A7/W35, and more at A-7 than at
A7). The unit can deliver *at least* that much there, so they are a lower
bound, not the maximum (reviewed with a Daikin application engineer, #478).

Per outdoor and water temperature:

1. **Manual**: your own value always wins.
2. **Estimate** from the maximum at A7/W35: Daikin's product-table maximum
   (EPRA12: 9.97 kW) or else the nominal kW of the model, 1 % lower per K
   outdoor below 7 °C and 0.5 % lower per K water above 35 °C.
3. **Never below what the unit is known to reach**: a Daikin datasheet
   capacity at that point (source **Datasheet**) or what your own heat
   pump delivered at high speed (**Learned**, per 5 K band, after 30
   samples on 3 days) raises the estimate; they never lower it.

| Model | Maximum at A7/W35 |
|---|---|
| EPRA08 / 10 / 12 EAV3 | 7.95 / 9.25 / 9.97 kW (Daikin product table) |
| EPRA14 / 16 / 18 DAV3 | 10.18 / 10.91 / 12.12 kW (Daikin product table) |
| EPSK12 / 14 AW1 | 11.99 / 13.34 kW (Daikin product table) |
| EVLQ05 / 08 CV3 | 5.12 / 10.02 kW (Daikin product table) |
| all other models | the nominal kW (an estimate; type yours to correct it) |

## Setup tab

While saving, settings fields stay locked until readback settles. If the
connection briefly drops, unsaved edits are restored for the same administrator
and installation only.

Use the top-right **Settings** button to open setup and diagnostics.
**Back** returns to the card. The footer keeps status shortcuts and the
card version. The tab has:

- **Versions**: this card, the integration and the heat pump model.
- **Data the card uses**: source, water temperatures, flow, outdoor temperature, power meter, backup-heater meter, model; each OK, optional, to check or
  missing, with what to do when it is not OK (for example *No room sensor:
  comfort and heat loss need one*).
- **Rules and numbers**: the thresholds the card judges by and what it has
  learned or stored so far.
- **Settings**: compressor-on threshold (rps), fallback power threshold, backup-heater steps (kW) and supply phases. Same labels, help and ranges as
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

When a learned value is above the estimate, the other points rise with it
(same weather and water factors, never above what was measured). They stay
marked **Estimate**. Your own values are never changed.

## Troubleshooting

- **Compressor dial "—"**: the speed range is learned after 20 steady
  runs; or type it in the model profile.
- **"Maximum = highest speed seen so far"**: type your unit's top speed in
  the model profile to make the compressor dial and "at its limit" exact.
- **"Nearest point …" under the dial**: add a point closer to the current
  outdoor and water temperature.
- **Card not found** in the picker: refresh the browser once after the update.
