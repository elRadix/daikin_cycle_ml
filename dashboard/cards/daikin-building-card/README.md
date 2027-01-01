# Building — native card

Polish follows the Home Assistant language automatically. Set `language: pl` to select it explicitly.

A native card of **Daikin Cycle ML**: `type: custom:daikin-building-card`.
Your house as the heat pump measures it, **live**: the water flowing to your
underfloor heating, radiators or fan coils, heat leaving through roof and
walls, solar panels on the roof, and every part explained on a tap. Then the
**heat loss** (W/K), the **peak
load** at the design temperature, **W/m²** and the insulation class, the
installer's calculation against the measured peak, **degree days** and heat
per degree day, the **thermal battery** of an underfloor system (the heat
stored in the screed, the live heat balance, the turnover point) and your
home profile. The integration serves the card itself: nothing to install, no YAML to paste.

**[Installation](#installation)** · **[Options](#options)** · **[The tabs](#the-tabs)** · **[The Live tab](#the-live-tab)** · **[How the heat loss is measured](#how-the-heat-loss-is-measured)** · **[The thermal battery](#the-thermal-battery)** · **[Troubleshooting](#troubleshooting)**

**The full guide (what the heat loss is, how it is measured, setup, sensors, services): [Building](../../../docs/BUILDING.md).** Every tab of the card links to its section.

[CHANGELOG](CHANGELOG.md) · [All cards](../../README.md)

![Tab tour](tabs.gif)

| Live | Overview: area and fit warnings | Heat loss: fit of a real home | Thermal battery: datasheet estimate |
|---|---|---|---|
| [<img src="preview.png" width="200" alt="Live tab">](preview.png) | [<img src="screenshot-overview.png" width="200" alt="Overview with entered heated area and two fit warnings">](screenshot-overview.png) | [<img src="screenshot-heat-loss.png" width="200" alt="Heat loss with a fit through 46 days and the days left out">](screenshot-heat-loss.png) | [<img src="screenshot-dark.png" width="200" alt="Thermal battery and datasheet turnover estimate in dark mode">](screenshot-dark.png) |

The Overview and Thermal battery examples use simulated homes.

---

## Why

The heat loss of the house decides everything else: the heat pump size, the
heating curve, how long the floor keeps the room warm. The card measures it
from your own heat pump's data, so you see what insulation work changed and
whether the installer's calculation was right.

## Installation

1. Update Daikin Cycle ML (Settings → Marketplace) and restart Home Assistant.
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
| `default_tab` | `live` | `live`, `overview`, `battery`, `heat_loss`, `degree_days` or `profile` |
| `emitters` | home profile | Heat emitters on the ground floor: `underfloor`, `radiators`, `mixed`, `fan_coils`, or combined with `+` (`underfloor+fan_coils`, `radiators+fan_coils`, `underfloor+radiators+fan_coils`) |
| `upstairs` | none | Emitters of a second storey, same values (for example `radiators+fan_coils`): the Live tab then shows two floors |
| `pv_entity` | none | Your solar power sensor (W or kW): panels on the roof, a solar bar, and how much of the heat pump the sun covers |
| `boiler` | auto | `on` draws the chimney of a gas boiler (bivalent install); automatic on a hybrid unit; `off` hides it |
| `night` | auto | `auto` shows a night sky after sunset (`sun.sun`); `on` / `off` force it |
| `title` | Building | Card title |
| `language` | Home Assistant | `en`, `nl`, `fr`, `it`, `de` or `pl` |
| `device_id` | first heat pump | When you have several |

The floor area, the type of home, the design temperature and the
installer's value are set in **Configure → Home profile** (all optional).

## The tabs

| Tab | Shows |
|---|---|
| **Live** | The house as it runs now, tap any part for an explanation (see [The Live tab](#the-live-tab)) |
| **Overview** | Heat loss (± uncertainty), peak load at the design temperature, W/m² with the area used and the class when supported, heat per degree day, today's degree days; the installer's calculation against the measured peak |
| **Thermal battery** | The house with the room and outdoor temperature and the floor's stored heat as a battery; the heat balance (heat pump in against what the house loses); how long the floor keeps the room warm; the turnover point; the state (charging, full, compressor off) |
| **Heat loss** | Every valid day as a point (heating power against indoor − outdoor) with the fitted line: the newest orange, days rebuilt from history as rings, days measured less than 95 % paler; the fit (gains, sun, r², the outdoor temperature where heating stops); the steady-night check; the days left out and why |
| **Degree days** | Today, yesterday and the season; heat per degree day over 7 / 30 days, the season and the same period last season; this season's degree days against last season's |
| **Profile** | Your home profile as a form, the same fields and order as Configure → Home profile under four headings (Home, Heating, Design and installer, Sensors and forecast): change a field and press *Save* (calls `set_home_profile`, needs an administrator; the integration reloads and the tab shows the saved values) |

## The Live tab

A cross-section of your house with what happens now, all from the
integration's own sensors:

- **Outdoor unit**: black with the Daikin wordmark, **green while the sun
  covers its electrical power**; the fan turns with the compressor speed,
  shown next to it in rps; under it the model, the heat delivered, **ΔT** and
  the water flow. A snowflake pulses during a defrost.
- **Water**: the supply (red) and return (blue) pipes to your emitters, with
  dots moving at the real flow; they stop when the compressor stops or the
  heat goes to the hot-water tank.
- **Emitters** (`emitters`, else the home profile): underfloor loops seen in
  section, from hot at the manifold to cooled at the far end, with a pulse
  running along them; a radiator with convection waves; a fan coil with a
  turning fan and warm air. With `upstairs` the house gets two floors, for
  example underfloor heating below and radiators and fan coils above.
- **Floor battery**: the screed fills with the stored heat (underfloor only).
- **Heat loss**: arrows through the roof and walls, stronger when the house
  loses more; the walls and ceiling show their insulation.
- **Solar** (`pv_entity`): panels on the roof, the sun beaming to them while
  they produce, a solar bar and the share of the heat pump the sun covers
  (other loads in the house are not counted).
- **Chimney** only with a gas boiler: a hybrid unit, or `boiler: on`.
- **Night**: a dark sky with the moon and stars after sunset, the window lit.

![Current synthetic heating-only chart: electricity compared separately from net heat and thermal demand](../../../docs/images/forecast/building-today.png)

- **Space heating today so far** (with the Heat forecast sensor): recorded
  or inferred space-heating electricity versus the expectation (bar, mark,
  percentage), plus net building heat estimated from water flow × ΔT versus
  modelled heat demand. The electricity is always shown, the heat from 90 % measured
  on; the percentage needs the full day. Tap to see how much was measured.
  Without a reliable energy separation a value is unavailable, not zero.
  Today's and tomorrow's heating-only electricity and thermal forecasts use
  their own weather horizons. Tap for evidence and coverage details.
  Hot-water and cooling activity do not enter this heating comparison. Their
  energy remains available in the Efficiency and Reports views; the public
  combined heat-forecast sensor and existing combined attributes are unchanged.
  Without a weather forecast a note asks for one (free:
  [Open-Meteo Enhanced](https://github.com/sayurin/open_meteo_local),
  Configure → Home profile → *Weather forecast*).

The following examples use synthetic observations, not a customer's readings.
The room-heating example records 22.1 kWh of electricity and 65.0 kWh of
net heat. A separate tank run is excluded; the forecast for each heating
horizon remains independent.

[Mobile view (Dutch)](../../../docs/images/building/heating-only-mobile-nl.png) ·
[Desktop view (Dutch)](../../../docs/images/building/heating-only-desktop-nl.png)

Every part of the house, every tile and every bar is a button: tap (or press
Enter) to read what it shows with your numbers; tap again or ✕ to close. The
tiles show the same figures as the Overview: heat loss ± its uncertainty (or
how far the learning is), the peak load with W/m² and the insulation class.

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
- Until the value is published, the card shows a provisional value and
  a dashed line when there is enough data for an early estimate. That
  estimate can be low before the model separates sunlight and internal
  heat gains. A published fit can still carry a warning if individual
  days vary widely; don't use it on its own for sizing.
- The Overview lists the heated floor area used for W/m². Enter all heated
  rooms, not just the area with underfloor heating pipes. If the area or
  resulting W/m² looks implausible, the card hides the insulation class
  and links to the Profile tab so you can check the area. Profile lists
  examples inside and outside the insulated shell and explains how cooler
  rooms affect comparisons. Configure → Home profile also flags a saved
  area below 30 m² or a specific load above 250 W/m². You can still save
  the correct area of a small home.

The Performance card shows the same heat loss as one line: what the house
needs at today's outdoor temperature next to what the heat pump gives.

## The thermal battery

- **Heat balance** = space heat the heat pump gives now (flow × ΔT) − what
  the house loses now (heat loss × (room − outdoor) − internal gains).
- **Stored heat**: the running sum of the balance, between empty and the
  screed's usable capacity: floor area × screed thickness × 0.556 kWh/(m³ K)
  × 3 K (screed about 2000 kg/m³; the floor may run about 3 K above the
  room). Mixed underfloor and radiators count half the area; radiators
  and fan coils store next to nothing, so the battery is not shown.
- The first value is an estimate (half full); it is exact once the floor
  has been full or empty once, and it survives a restart.
- **Keeps the room warm for** = stored heat ÷ what the house loses now.
- **Turnover point**: the outdoor temperature above which even the lowest
  compressor speed gives more heat than the house needs, so the heat pump
  starts switching on and off. Learned from your runs at minimum speed; it
  appears after about 20 of them. For selected models with verified
  manufacturer data, the card can show a **Datasheet estimate** first
  if the published heat-loss fit is not flagged as noisy and the estimate
  falls within the outdoor temperatures used for the fit. This is advice
  only: the measured value takes precedence and the estimate does not
  change automation settings.
- **Heating limit**: the outdoor temperature above which the house needs no
  heating at all (internal gains and sun cover the loss).
- Needs the heat emitters (underfloor or mixed) and the floor area in
  Configure → Home profile; the screed thickness is assumed 6 cm when it
  is not set. Mixed systems count half the floor area; set **Floor heating
  area** (Profile tab or Configure) when only part of the floor has pipes,
  for example 9 m² in the kitchen of a radiator house (#655).
- **Your house cools 1 °C in ... h** (#655): learned from nights the
  compressor is off (room sensor needed, from 3 nights). On radiator and
  mixed homes **Keeps the room warm for** then uses the whole house's
  stored heat.

## Setup tab

While saving, settings fields stay locked until readback settles. If the
connection briefly drops, unsaved edits are restored for the same administrator
and installation only.

Use the top-right **Settings** button to open setup and diagnostics.
**Back** returns to the card. The footer keeps status shortcuts and the
card version. The tab has:

- **Versions**: this card, the integration and the heat pump model.
- **Data the card uses**: source, water temperatures, flow, outdoor temperature, room temperature, weather forecast, floor area, heat-loss days; each OK, optional, to check or
  missing, with what to do when it is not OK (for example *No room sensor:
  comfort and heat loss need one*).
- **Rules and numbers**: the thresholds the card judges by and what it has
  learned or stored so far.
- **Settings**: room temperature sensor, outdoor sensor, weather forecast entity (the rest of the home profile stays on the Profile tab). Same labels, help and ranges as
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

| Symptom | Check |
|---|---|
| *Learning: n of 14 valid days* | Wait for more heating days; colder and milder days are both needed |
| *No flow measurement* | The heat loss needs the water flow (ESPAltherma `Flow sensor (l/min)` or a flow entity) |
| No W/m² | Set the floor area in Configure → Home profile |
| No battery on Thermal battery | Set the heat emitters to underfloor (or mixed) and the floor area in Configure → Home profile |
| *Daikin Cycle ML not found* | The integration is set up and its sensor `building_heat_loss` exists |
