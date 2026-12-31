# DHW scenario diagnostics

Run `python -m scripts.dhw_scenarios private.json` from the repository root.
Use the synthetic example in `tests/test_dhw_scenarios.py` as a starting point.
Keep the input outside Git. Results describe one installation in comparison mode.
They cannot modify a schedule, reserve, target, safety setting or evidence journal.

Use the [policy replay](DHW_POLICY_REPLAY.md) identity fields on the envelope,
each day and each run. Include the same `evidence` value (`synthetic` or
`historical`) throughout. The caller must establish provenance and probe
positions independently. All time stamps are Unix seconds.

## Cumulative demand

Supply a time zone in `zone`, the next local date in `target` (YYYY-MM-DD),
a forecast timestamp in `issued` within 24 hours before that date, and an
explicit `context` of `normal`, `guests`, `home_office` or `school_break`.
Choose the context before the forecast. On the next invocation use the
applicable context again. No classifier infers a holiday from silence.

Supply 1–56 unique `days` from the preceding 56 calendar days with `date`,
`recorded`, `context`, `complete`, `reconciled` and 24 local-hour draw totals
in `hourly_kwh`. Supply each reconciled draw once. Missing measurements invalidate
a day. A fully observed day with no use contributes 24 zeros. Only matching
weekday or weekend observations in the same context recorded by issuance
count. An absence can be labelled `away` and never trains a normal day.
The fixed-hour format excludes 23- and 25-hour days and withholds forecasts
on those days. The native civil-time event replay remains separate.

At least eight matching days are required. Index 7 of `p50_kwh` is the
median cumulative draw through 07:59 local time. `p90_kwh` uses the nearest
rank at each hour. This is a descriptive upper scenario. The points can come
from different days and provide no simultaneous 90% guarantee.

## Post-reheat observations

Supply 1–336 ordered `runs` before issuance with `start`, `end`, `recorded`,
`meter_split_verified`, `compressor_heat_kwh`, `compressor_electric_kwh`,
`auxiliary_electric_kwh` and `defrost`. Use independently separated meters.
Only measured compressor energy enters compressor COP. The reported power
is the median of run-average electrical kW. Defrost runs remain in their own
group. The auxiliary sum covers metered runs only.

For heating without defrost or backup, verify `positions_verified` for the
specific model, `idle_verified` and `no_draw_verified` across the entire
observation interval. Supply `lower_c` and `upper_c` at completion and
`after_lower_c` and `after_upper_c` at `after`, 5–20 minutes later.
`pair_age_s` is the oldest age relative to the respective observation.
A starting gap of at least 3 K followed by opposite changes of at least
1 K each without inversion flags possible mixing. These are exploratory
thresholds. Probe lag can look similar. Missing pairs give no estimate.
No additional usable litres are inferred from this signal.
