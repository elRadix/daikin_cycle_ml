# Zonneplan One with Daikin Cycle ML (beta)

Use the electricity price, smart meter, solar and battery data already
available in Home Assistant to help DCM plan your heat pump. You do not need
EMHASS, a Zonneplan script, a separate login in DCM or an API token in DCM.

This guide describes the v2 beta branch, including the next beta.19 guide.
Check the actual installed version and [release availability](https://github.com/elRadix/daikin_cycle_ml/releases).
Published beta.18 already supports the Zonneplan sources described here; newer
fields depend on your version. Install beta.19 only when it is marked
Pre-release. See the [matching beta guide](BETA.md).

[Set it up](#set-it-up-in-home-assistant) · [Read the Planner](#what-you-see-in-planner) · [Understand the prices](#why-the-quarter-and-hour-prices-differ) · [Other energy sources](#which-zonneplan-entities-can-i-use) · [Battery tonight](#battery-tonight) · [Troubleshooting](#troubleshooting)

DCM reads Home Assistant data published by the optional
[Zonneplan One integration](https://github.com/fsaris/home-assistant-zonneplan-one).
The source contract was checked against upstream 2026.12.1,
[commit 194a7cf](https://github.com/fsaris/home-assistant-zonneplan-one/tree/194a7cf198eed45e3605b69da2be26f4e56504a6).
Zonneplan One remains responsible for its own login, data and equipment.
DCM does not call Zonneplan services or write to its assets.

## Set it up in Home Assistant

### 1. Check the right contract

1. Open **Settings → Devices & services** (Instellingen → Apparaten &
   diensten), find **Zonneplan One**, and open the device for your electricity
   contract. If you have not installed it, follow the
   [Zonneplan One installation instructions](https://github.com/fsaris/home-assistant-zonneplan-one).
2. In **Developer Tools → States** (Ontwikkelaarshulpmiddelen → Statussen),
   select your contract's actual tariff entity. Entity names and IDs can
   include an address or a user-defined prefix; do not copy someone else's ID.
3. For a quarter-hour tariff, choose **Current quarter hourly electricity
   tariff** (Huidig kwartier elektriciteitstarief). For an hourly tariff,
   choose **Current hourly electricity tariff** (Huidig uur elektriciteitstarief).
   The older **Current electricity tariff** (Huidig elektriciteitstarief)
   remains compatible when it provides the legacy forecast format, but the
   modern entity matching your contract is preferred.
4. Check that the selected sensor has a numerical value in EUR/kWh or €/kWh.
   Its forecast needs published intervals. On the modern sensors, inspect
   the `forecast` attribute: each interval has a start, an end and a
   tax-inclusive price. A single current value is not a forecast.

Do not use **Current EPEX price** as your supplier's import price: it is a
market price, not the contracted charge. Do not select a tariff from another
address just because it is available under the same Zonneplan account.

### 2. Link your home in Energy

Open **Settings → Dashboards → Energy** (Instellingen → Dashboards → Energie).
If you already use HA Energy, check your existing entries instead of adding
the same meters again.

1. For grid import, select your Zonneplan Connect P1 import energy statistic
   and the matching import price entity from step 1 (if your grid meter is
   supported by Home Assistant Energy). Choose the price-entity cost option,
   not a fixed price or total-cost sensor. Add the corresponding return-to-grid
   statistic separately if you have one.
2. Keep the heat pump's own electricity meter separate. If you have a
   dedicated meter, include it as an individual device in Energy or use the
   existing DCM device sensor setting. Household grid consumption includes
   other devices, and is not your heat pump's electricity consumption.
3. If you have solar, add the production statistic once and link a compatible
   solar forecast that covers those panels. If you have batteries, gas or
   an EV, see [the source table](#which-zonneplan-entities-can-i-use) below.
   Only configure equipment you actually have.
4. Save the Energy settings. DCM reads your existing Energy configuration
   and updates its source detection; no extra Zonneplan account is created.

### 3. Check DCM's source selection

1. Add **Daikin Cycle ML · Planner & Control** to your dashboard if you do not
   have the card yet: **Edit dashboard → Add card → Daikin**. Select the right
   heat pump if you have more than one.
2. Open the **Settings** gear (Instellingen) → **Sensors** (Sensoren)
   → **Source settings** (Broninstellingen). The **Import price** setting
   should identify the correct Zonneplan sensor from step 1. You can also
   change it under **Settings → Devices & services → Daikin Cycle ML →
   Configure → Energy**.
3. Leave the DCM import-price override empty to use the configured Energy
   dashboard rate. If the wrong rate has been selected, explicitly select
   the correct entity and **Save** (Opslaan). An explicit override takes
   precedence over Energy. Keep the **Price formula: factor** at 1 and
   **Price formula: adder** at 0 for the already tax-inclusive modern
   Zonneplan rates. Adding VAT or the same supplier mark-up again would
   double-count it; this is not a way to reproduce the full supplier bill.
4. Expand **Zonneplan sources** (Zonneplan-bronnen) under **Settings → Sensors**.
   It shows detected options from linked devices, such as **Quarter-hour
   import**, **Hourly import**, **Battery SoC**, **PV total** and **EV power**.
   This is a read-only inventory, not a list of selected meters or a control
   panel. If an asset is not listed, link the appropriate Energy statistic
   for that asset first. DCM deliberately does not infer a shared home from
   a provider account.
5. Return to **Today** and open **Details → Data and sources → Planner health check**. Check **Import
   tariff**, weather, room and target. PV is optional. Allow up to 15 minutes
   for the first plan. In **Control**, leave the functions in Off or Advice
   while you test data.

## What you see in Planner

These Dutch mobile screenshots are from the actual beta card 2.64.2,
mounted in Chromium with **synthetic** Home Assistant Zonneplan One data.
They are not real household measurements or an equipment-control test.

| Today → Details → Hour by hour (12:00 selected) | Settings (detected Zonneplan sources) |
| --- | --- |
| [![Planner timeline and interval explanation](images/zonneplan/zonneplan-planner-plan-nl.png)](images/zonneplan/zonneplan-planner-plan-nl.png) | [![Zonneplan source inventory](images/zonneplan/zonneplan-planner-settings-nl.png)](images/zonneplan/zonneplan-planner-settings-nl.png) |

In this example, four quarter-hour rates (15, 18, 25 and 33 ct/kWh)
average **22.75 ct/kWh** for 12:00–13:00 while the first quarter's active
rate is 15 ct/kWh. PV production is detected, but the solar forecast
covers one hour only. Cost and battery estimates are withheld when their evidence or
reserve/efficiency inputs are missing. Notice the separate read-only
source inventory: no asset is controlled.

- **Settings → Sensors → Zonneplan sources** shows the actual detected
  entity names for your linked devices. It also distinguishes estimated
  return compensation from retail import rates and measured PV from
  forecast PV.
- **Today → Details → Data and sources → Planner health check** shows availability, gaps and learning
  dependencies. If the learned house or hot-water model is not ready, the
  missing estimates are not shown as zero. Weather and tariff data can
  still be visible while learning continues.
- **Today → Details → Hour by hour** (Today / Tomorrow / 24 h) shows the available import-rate bars,
  solar forecast (when configured), outdoor temperatures and proposals.
  Select an hour to inspect its evidence. Earlier verified provider quotes
  are faded; earlier rates without matching evidence are not shown.
- **Savings** separates modelled opportunities from measured cost and
  evidence-backed comparisons. Household/account-level net bills, flex
  trading earnings and session charges are not heat-pump meter values.
- The [interactive demo](https://elradix.github.io/daikin_cycle_ml/demo/) is
  independent of your home. It uses synthetic data; your own card uses
  your selected Home Assistant inputs.

The Planner works with the native heat-pump model without EMHASS or
blueprints. A plan or a favorable price alone does not grant equipment
control permission.

## Why the quarter and hour prices differ

The Zonneplan entity state is the currently active contract interval.
The Planner normally displays **complete hourly planning slots**, using
a time-weighted average of the published intervals that cover each hour.
The **Price now** (Prijs nu) tile under **Today → Details → Data and sources** is separate: it shows the
verified active interval from the selected provider, with the time when
that quote ends. At that boundary the old quote becomes unavailable until
a new matching provider observation is incorporated. It never substitutes
the hourly mean for the current quarter.

[![Actual Dutch Today price detail with provider expiry](images/zonneplan/zonneplan-planner-today-price-detail-nl.png)](images/zonneplan/zonneplan-planner-today-price-detail-nl.png)

*Actual beta card rendered with synthetic Zonneplan data: €0.15/kWh active
until 12:15; the 12:00–13:00 planning bar remains €0.2275/kWh. The savings
shown in the example are modelled, not observed.*

For example, consider these illustrative prices for a quarter-hour contract:

| Period | Published import price |
| --- | ---: |
| 13:00–13:15 | 20 ct/kWh |
| 13:15–13:30 | 30 ct/kWh |
| 13:30–13:45 | 40 ct/kWh |
| 13:45–14:00 | 50 ct/kWh |

At 13:20, the source's active quarter is 30 ct/kWh. The complete hourly
Planner slot 13:00–14:00 is **35 ct/kWh**: the four equal 15-minute
intervals averaged together. The heat pump's actual cost depends on how
much electricity it used in each interval; this hourly planning rate
is not an invoice amount. For a published hourly contract, there is one
rate covering the entire hour. In the rolling **24 h** view, hour-long
slots can start between clock hours; the calculation weights the actual
overlap with each published period.

The modern Zonneplan amounts retain their published precision (10⁻⁷ EUR).
DCM checks the current sensor's EUR/kWh value against its active interval
before trusting the published quotes. It does not extend an expired quote
or guess the next one. If a quarter is missing, a complete hour cannot
be established. The slot stays blank, not zero; negative prices, when
valid, are not treated as missing. If tomorrow's rates are not yet published,
tomorrow's missing prices and related cost estimates stay unavailable.

The same applies if currency, intervals or current values disagree. Earlier
verified provider quotes are display-only and do not qualify future
costs, savings or control. At the autumn clock change, the repeated hour
is distinguished using its actual timestamp.

## Which Zonneplan entities can I use?

These are the supported upstream entity names, not example entity IDs.
Names in your Home Assistant may be translated or have a device/address
prefix. Select actual compatible statistics from your installation.

| Data | Zonneplan source | DCM behavior |
| --- | --- | --- |
| Quarter-hour import tariff | Current quarter hourly electricity tariff | Tax-inclusive EUR/kWh. Reads complete published intervals for the selected contract. |
| Hourly import tariff | Current hourly electricity tariff | Same checks for a contract with hourly rates. |
| Older import tariff | Current electricity tariff | Deprecated upstream; the legacy forecast shape stays supported. |
| Return price | Current return price | Estimated VAT-exclusive return compensation per quarter. Discovered, not proof of export value or a verified fixed future tariff. |
| Market price | Current EPEX price | Market information only; do not use instead of your retail import rate. |
| Grid import and return | Electricity consumption today / Electricity returned today | Zonneplan Connect P1 energy statistics. Use the actual compatible statistics separately in Energy. Never substitute household grid energy for the heat pump's own meter. |
| PV production | Yield total / Yield today | Observed production, not a forecast. Choose an aggregate meter or nonoverlapping inverter meters, never both. Link a separate supported HA forecast for the same panels. |
| Battery SoC and energy | Percentage / Delivery today / Production today | Select each physical battery's actual compatible charge/discharge statistics and capacity in Energy. DCM pairs fresh percent readings with confirmed capacity; an observed battery mode is not a dispatch schedule. |
| Battery mode / Powerplay | Battery control mode / Powerplay / Powerplay scenario | Informational only. Zonneplan retains ownership of these controls and schedules. |
| EV charging | Charge point power / Charge point energy delivered session | Informational household load. Session energy resets and is not a lifetime electricity statistic. Do not substitute it for the heat pump's meter. |
| Gas meter | Gas consumption today | Use the correct Energy gas statistic for your hybrid installation, if applicable. |
| Gas tariff | Current gas tariff | Link the gas price in Energy when applicable (EUR/m³). Hybrid price comparisons require an explicitly configured gas calorific value of 8–14 kWh/m³ and a matching current tax-inclusive daily EUR/m³ quote. |

For a hybrid heat pump, enter the actual gas calorific value from your
supplier in **DCM Configure → Energy → Gas calorific value**. Converted
historical gas costs are not upgraded to verified money evidence.
Electricity pricing remains independent. A standalone electric heat pump
does not need gas data.

### Solar and PV

Measurement of daily or lifetime yield is not a weather-based forecast. In
Energy, link a supported HA solar forecast, such as Forecast.Solar, Solcast
or Open-Meteo Solar, for the panels covered by each production meter.
Do not duplicate the same panels in several forecast entries. If forecast
scope is ambiguous or coverage is incomplete, DCM withholds the affected
forecast instead of filling the gaps. Measured production continues to
work.

### More than one battery

List each physical battery once, with its own charge/discharge statistics
and verified capacity. In DCM **Configure → Energy → Home battery bank
charge (%)**, keep the override empty to allow automatic bank pairing.
Use an explicit override only when it represents the whole bank, not a
single battery that is part of it.

## Battery tonight

**Planner → Today → Details → Hour by hour → Battery tonight** (below the timeline and
action table) is a read-only charging comparison,
not the battery controls. For a qualified estimate:

- Configure verified battery capacity and fresh bank SoC in Energy.
- In **Planner → Settings → Hot water and storage** (Warm water en opslag),
  set **Battery target charge**, **Battery minimum reserve**, and **Battery
  charging efficiency** to the values relevant to your installation. Set
  a target hour if appropriate. Use the inverter/battery specification for
  charging efficiency; do not guess. Empty reserve or efficiency disables
  the overnight comparison.
- It also needs complete meter history, future import-price evidence,
  forecast PV, and the planned space-heating and hot-water loads over the
  same intervals. An unavailable estimate identifies the missing inputs.
- A comparison shows an illustrative charge-only alternative, its
  grid/PV charging and modelled energy-cost difference. It is not proof
  of savings or a prediction of the monthly quarter-hour demand charge.
- Historic household consumption can include EV energy. This is not a
  forecast of your next EV charging session or a battery-discharge optimizer.

DCM's reserve is a planning input, not a change to the battery's Powerplay
reserve or a guarantee of how an external controller will act. DCM does
not change an inverter, battery control mode, Powerplay, EV charging
schedule or vehicle settings.

## Do I need EMHASS?

No. DCM's built-in Planner uses its own weather, import price, optional PV
and learned heat-pump model. If you already use EMHASS to coordinate
household loads, battery and EV, it may remain your household optimizer.
See the [optional EMHASS bridge](EMHASS_BRIDGE.md) and start by only looking at the plan.
Check source and load mapping, including the dedicated heat-pump meter.
An EMHASS plan is not permission for DCM to operate the heat pump.
Native control requires its own independent feedback, qualification,
per-function consent and safety gates.

## Troubleshooting

| What you see | What to check |
| --- | --- |
| No tariff bars, although an active provider price appears | Select the correct import entity, confirm EUR/kWh, Home Assistant currency EUR, and explicit published interval coverage. A current value cannot prove a complete forecast slot. |
| Price now differs from Zonneplan | Today shows the active verified interval; the Plan graph shows complete hourly averages. If Today is unavailable, check the selected current tariff sensor, currency, interval bounds and update time. Also check the price factor and adder. |
| Only some hours, or no tomorrow prices | Check the selected entity's published start/end intervals. Missing or unverified prices stay blank; a missing earlier quote does not invalidate later verified rates. |
| Detected candidates from a contract, but no solar/battery/EV entities | Link the appropriate devices/statistics for the same home in Energy. DCM intentionally does not expose unrelated addresses or unlinked assets just because they share an account. |
| No PV forecast | Check the Energy solar forecast mapping rather than adding the yield meter as a forecast. |
| Battery tonight gives no estimate | Read the reason and check battery capacity, SoC, reserve, efficiency, load history, quoted prices and future PV/heat-pump load inputs. Do not change battery mode just to get an estimate. |
| An estimate exists but the invoice does not match | Compare measurement scope and units. Zonneplan's account-level invoice, return estimate and flex earnings are not the heat pump's measured cost. |
| Entity unavailable after a provider outage | Wait for fresh data and recheck the selected source. DCM does not silently select another contract or invent a price. Keep the heat pump's own safe defaults and independent schedules. |

If something remains wrong, share the installed DCM and Zonneplan One
versions, the actual tariff entity's unit, screenshots of **Planner →
Settings → Sensors → Zonneplan sources**, **Today → Details → Data and sources → Planner health check**, and the
affected hour under **Hour by hour**. Use the [DCM diagnostic instructions](DIAGNOSTICS.md)
without sharing credentials, account identifiers, addresses or private
billing information.

Upstream's return price limitations are explained in its
[return-price documentation](https://github.com/fsaris/home-assistant-zonneplan-one/blob/194a7cf198eed45e3605b69da2be26f4e56504a6/README.md#how-the-return-price-is-estimated).
