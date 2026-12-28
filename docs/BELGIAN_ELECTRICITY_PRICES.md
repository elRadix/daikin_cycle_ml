# Belgian Electricity Prices in the DCM Planner

Daikin Cycle ML can read the prices from [Belgian Electricity Prices](https://github.com/renaudallard/homeassistant_be_electricity_prices) in Home Assistant. This is optional; the normal Energy dashboard and other price sources still work.

## Choose or switch a contract

1. Install and configure **Belgian Electricity Prices** in Home Assistant. Configure the supplier and contract in that integration, not in DCM.
2. Open the **Daikin Cycle ML Planner → Settings → Connections**. Under **Belgian electricity contract**, choose the installed supplier/contract by name. DCM does not guess which home or contract belongs to the heat pump.
3. Press **Save**. DCM reloads its settings and recalculates the plan with the selected source. When both sensors are available, the corresponding import and injection tariff of that contract are used; a separately selected non-Belgian export source is preserved.
4. To change to another installed contract, select it and save again. This changes only the Planner's price inputs, not your actual energy supplier, your Belgian Electricity Prices settings, or any Home Assistant Energy dashboard configuration.

You can also select the exact contract price sensor directly in the Home Assistant Energy dashboard. An explicit DCM price source overrides that dashboard selection. If you have marked electricity or injection as not used in DCM's Energy configuration, enable the input there first.

## What the Planner reads

- The contract's **current price** sensor provides the all-in import tariff. DCM does not add its generic price factor or surcharge again.
- Only a matching **injection price** sensor from the same registered contract/device is linked. A variable injection tariff is not treated as a fixed export price; only an independently verified constant horizon can be used as such.
- Forecasts with missing, invalid, stale or nonmatching information cannot substantiate optimization or savings. Tomorrow's prices are available when the upstream integration publishes them.

The cost of a finished day counts when the contract in Belgian Electricity Prices did not change since that day began. After you change that contract or its settings, earlier days that already had a cost keep it; a day without one, and the day of the change, stay without an amount. Their electricity use still counts. DCM does not recalculate past days with the new contract.

The provider's tariff type determines whether prices vary by hour, quarter-hour, or remain constant. This connection reads price information only. It does not change supplier contracts or operate the provider's equipment. The native DCM Planner remains usable without EMHASS.

Day-ahead fallback data: [energy-charts.info](https://energy-charts.info) / Bundesnetzagentur | [SMARD.de](https://www.smard.de), [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/). The upstream integration applies the selected contract formula to these market prices.
