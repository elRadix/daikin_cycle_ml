# Domestic hot-water field outcomes (#1519, #1512, #1524)

Room temperature alone says nothing about a shower running out of hot water.
The signed native-device field review therefore does not apply its room-heat
meter comparison to Smart Hot Water, even when the device confirms both the
change and return. Existing week-on-week DHW meter comparisons remain
observational, not attributed savings.

## Prospective, read-only paired evaluation

Use `python -m scripts.dhw_outcome < private-comparison.json` from the checkout.
The JSON contains three objects (`event`, `actual`, `baseline`). Use one complete
controlled service window and one earlier uncontrolled window of equal length
(4 hours to 7 days). Include the following without publishing personal history:

- Event: `proposal`, `route_binding`, `applied_at`, `measured` (independent return
  timestamp), `complete=true`, `returned=true`, `independent_readback=true`.
  The actual service window must include the complete change and return and
  extend beyond the return. Select the comparison endpoints prospectively to
  include the following demand and normal recovery; do not stop the clock at
  the intervention's apparent low point.
- Both windows: opaque matching `installation`, `route_binding`,
  `electricity_boundary`, `comfort_boundary`, `stock_boundary`, and `start`/`end`
  epoch seconds. Actual uses `proposal` from the event and `uncontrolled=false`;
  baseline has no proposal and `uncontrolled=true`. Choose comparable season,
  demand and operating conditions independently of the result.
- Independently measured `electricity_kwh`, `delivered_kwh`, `delivered_l`,
  `stock_start_kwh`, `stock_end_kwh`, `cold_inlet_c`, `ambient_c`,
  `min_outlet_c`, `comfort_target_c`, `requests`, `unmet_requests`.
  Need independently observed water demand including unsatisfied requests,
  outlet service temperature, and stock at both boundaries. Estimated shower
  equivalents, tank-probe drops, humidity and pump commands are not substitutes.
- Set `complete`, `tap_metered`, `stock_metered`, `input_metered`,
  `includes_backup`, `includes_booster`, `whole_service_window`,
  `fresh_measurements` true only if
  documented by the independent measurements. The electric scope must be
  `input_scope="dhw_only"`, including compressor and electric heaters and any
  attributable recovery/standby load. Shared space heating or other electric
  loads must not be counted as DHW. `override`, `competing`, `disinfection`,
  `confounded`, `other_heat_source` must all be false; a fuel shift or a hygiene
  cycle would invalidate this comparison. Never change hygiene settings to
  obtain a match.

The evaluator rejects missing, stale/incomplete, mismatched and confounded
windows. Equivalent service requires identical request counts and target,
zero unmet requests, delivered water and heat within 5%, measured stock at each
boundary within 0.25 kWh, and comparable inlet, ambient and minimum outlet
conditions within 1 °C. These are comparison tolerances, not health thresholds
or native control limits. Its electricity result is reference minus controlled
consumption, including negative outcomes. It does not report cost or causal
savings; it cannot authenticate a locally assembled input. Tariff/source costs
need separately matched, measured import/export and storage impact.

Do not treat signed simulated feedback, humidity, a boost switch, tank probes,
or a predicted heat budget as physical confirmation. Continue the Daikin
hygiene and fallback schedules. Only existing qualified native routes can be
supervised under their own permissions. The evaluation never sends commands,
changes readiness, or enables any route. Missing independent hot-water service
measurements correctly means there is no equivalent-comfort result yet.

## Weekly and monthly matched-service observation report (#1524)

The same private command accepts a batch of independent pairs instead of one
pair: a JSON object with `pairs` (a list of the objects described above),
`timezone` (an IANA name such as `Europe/Brussels`) and `as_of` (the observation
cutoff in epoch seconds). Keep the input private; this command neither uploads
it nor imports results into the control journal.

The report lists the number of eligible pairs, exclusion reasons, and weekly
(ISO civil week) / monthly results in the chosen timezone. Each period contains
only matched samples: actual and reference electricity, reference minus actual
electricity (including negative results), the number of pairs and total elapsed
hours observed. These are **not full-period energy totals or causal savings**.
Samples ending beyond the cutoff, reused proposals or overlapping meter windows
(including invalid competing rows), and mixed metering/installations are
excluded. A service window crossing a calendar boundary is not prorated or
counted in that granularity. An empty set of matches yields an empty period
report, not zero savings. Compare complete independently measured equivalent
service only; the command checks supplied evidence, not its authenticity.
