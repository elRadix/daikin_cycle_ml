# Zonneplan One with Daikin Cycle ML

DCM consumes Home Assistant data published by the optional
[Zonneplan One integration](https://github.com/fsaris/home-assistant-zonneplan-one).
No separate Zonneplan login, dependency, API calls or controls are required.
The source contract was checked against upstream 2026.12.1,
[commit 194a7cf](https://github.com/fsaris/home-assistant-zonneplan-one/tree/194a7cf198eed45e3605b69da2be26f4e56504a6).

## Choose the inputs for this home

In Home Assistant's Energy dashboard, link your source to the correct
Zonneplan contract, especially when an account has multiple addresses.
Alternatively, set the import price in DCM's Planner → Settings → Source
settings. Planner displays detected candidates without selecting them.
The existing Energy dashboard configuration or explicit override wins.
Related candidate names are visible only for explicitly linked devices (or
one unambiguous electricity contract); another address or unlinked asset must
be selected in Home Assistant first. The integration does not infer a shared
installation from a provider account. Net utility bills and flex trading
earnings are household/account-level statistics, never heat-pump meter values.

| Data | Source | DCM behavior |
| --- | --- | --- |
| Import tariff | Current quarter hourly electricity tariff or Current hourly electricity tariff | Actual tax-inclusive EUR/kWh; reads published intervals only. Pick the quarter-hour source for a quarter-hour contract, or the hourly source for an hourly contract. |
| Older import tariff | Current electricity tariff (deprecated upstream) | The existing flat-row adapter remains compatible. |
| Return price | Current return price | Upstream derives an estimated VAT-exclusive compensation per quarter, not an invoice amount. Shown as a discovered source, not used as a fixed future export rate or proof of cost. |
| EPEX | Current EPEX price | Market preview, not a retail import or verified export quote. |
| Grid and gas | Zonneplan Connect P1 statistics / gas statistics | Choose the corresponding import/export and gas statistics in Energy. Do not select household grid use as heat pump-only energy. |
| PV | Yield total or Yield today | Use the aggregate or nonoverlapping inverter meters, never both. This is measured production; for a production forecast, link a supported HA solar forecast to the Energy meter. |
| Battery | Percentage, Delivery today, Production today | Select the correct charge/discharge statistics and battery capacity in the Energy dashboard. DCM uses observed energy, SoC and a reserve preference, not the battery's Powerplay schedule. |
| EV charging | Charge point power, Energy delivered session | Informational household load; session energy resets and is not lifetime energy. Never substitute for the heat pump meter. |
| Gas tariff | Current Zonneplan gas tariff | Link the gas price in Energy when applicable (EUR/m³). DCM requires the explicitly configured calorific value (8–14 kWh/m³) and a matching current tax-inclusive daily EUR/m³ quote for hybrid comparisons. Converted historical gas costs are not upgraded to verified money evidence; electricity pricing remains independent. |

Modern hourly/quarter-hourly import intervals retain the published 10⁻⁷ EUR
precision. DCM checks the current sensor's EUR/kWh value against the active
interval, never extends a published quote past its end, distinguishes the
repeated hour at the autumn clock change, and does not invent a missing tariff.
An unverifiable or unavailable quote cannot qualify future cost evidence.

Zonneplan retains ownership of its inverter, battery control mode, Powerplay,
dynamic charging and vehicle schedules. DCM does not alter any of them. A
configured battery reserve is a planning input, not a guarantee of how an
external controller will act. Existing DCM native-control qualification,
independent equipment feedback, and per-function consent remain required.

Upstream's return price limitations are explained in its
[return-price documentation](https://github.com/fsaris/home-assistant-zonneplan-one/blob/194a7cf198eed45e3605b69da2be26f4e56504a6/README.md#how-the-return-price-is-estimated).
