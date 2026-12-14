# ML v3 daily energy anomaly shadow (#831)

This is an offline, read-only replay. It does not register a sensor, send
alerts, change the existing anomaly path, or feed savings or control.
Only use independently verified electricity data on a non-gas-assisted
installation. Stored report kWh alone does not prove that the electricity
came from a meter. Days with explicit boiler/co-fire evidence are excluded
even when the installation is otherwise declared non-gas-assisted.

## Evaluation contract

- Freeze the production heat-loss and meter-backed COP models using only
  clean, finalized days before calibration (up to 120 local dates).
  Operators can exclude independently known faults or configuration
  changes from training/calibration. No evaluation date changes that fit
  or the calibration.
- Use only space-heating electricity relative to that day's weather and
  room temperature. Require measured temperature and heat evidence,
  correctly bounded local days, supported observed weather, and adjacent
  measured COP bands; never extrapolate. If a fitted solar term needs
  sunlight data and that evidence is absent, skip the day. Exclude cooling
  and ambiguous calendar bounds.
- Freeze the median calibration residual and robust spread from at least
  ten qualifying days. A shadow candidate requires three consecutive
  local days of same-direction deviation above both the relative and
  absolute thresholds (at least 18% and 1.5 kWh). A gap or inadmissible
  day breaks the streak. A candidate is not a diagnosed fault.
- The adapter reads at most 120 lookback plus 90 calibration/evaluation
  dates, existing daily rows and already stored co-fire timestamps only.
  It writes nothing. Replaying a fixed interval is reproducible.

## Offline evidence and limitations

In the deterministic synthetic weather-mix test, changing from cold to
mild days with unchanged efficiency flagged all five healthy days under
a raw-kWh comparator (same 18% relative threshold), but zero under this
shadow candidate. An injected 35% sustained change was first marked a
candidate on its third eligible day. Gradual drift, missing days,
co-fire, unsupported weather and 23-/25-hour local days are also covered.
The raw-kWh comparator is a synthetic illustration, not a head-to-head
claim against deployed v2 alert logic.

The public anonymized DB replay (five held-out dates, 2026-12-01 to
2026-12-05, Brussels calendar) produced no scored days: four lacked
required measurements and one was missing/not finalized. No dates were
usable for calibration. That run exercises the read-only adapter and
abstention, not equipment performance; the public fixture does not
independently label faults or certify meter provenance. Do not treat
unscored days as true negatives.

Before any activation, obtain independently verified healthy/fault
labels, multiple installations with complete meter/weather coverage,
and equal chronological folds against frozen v2. Measure false
candidates per eligible day, detection delay, and availability together;
a more cautious model is not better solely because it publishes less.
