# ML v3 validation limits on beta

The implementation tracks eligibility separately from model accuracy. A missing
label is not a negative result, a known fault, or a zero-valued measurement.

| Question | Existing automatic evidence | Still not established |
| --- | --- | --- |
| Contextual COP better on the same recorded hours? | Same-record context and a frozen chronological comparator | Independent metering and robust improvement; the current model won the two available comparisons |
| Healthy reference suitable for drift detection? | Snapshot eligibility reasons and synthetic labeled replay | An independently verified healthy commissioning window and subsequent fault validation |
| Weather-adjusted electricity anomaly? | Source durations distinguished as measured, inferred or unverified | Aligned, attributable thermal/electric intervals, unchanged physical scope and no alternative heat |
| Room response after heating stops? | Recorder-bracketed room outcome with zero delivered heat | Response, comfort and cost under independently verified active delivery |
| Hot-water model accurate? | A frozen temperature reference matched to a fresh reading from the same tank | Labeled draw volume, delivered heat, actual schedule execution or cost |

## Bounded work per entry

- Room coasting keeps one pending origin and up to 96 resolved entries in a
  14-day window. An origin can be issued at most hourly. A mature origin queries
  bounded history for two entities and checks for overlapping runs. Raw
  temperature traces do not enter the diagnostics summary.
- Hot water keeps one pending reference and at most 336 recent matched pairs.
  The temperature-diagnostics summary is aggregate only. A 30-minute forecast
  does not measure a draw or the amount of heat delivered.
- Crash recovery bounds pending cycle observations to 256. At the limit raw
  history remains durable, but new observations are not enrolled until capacity
  frees. The cap is not a guarantee of how long an outage can be recovered.

Local synthetic CPU smoke on Python 3.13.18, x86-64: seven batches of
1,000 calls after 50 warm-ups. Median CPU per call was 0.115 ms for room-coast
compaction and aggregation at 96 rows and 0.004 ms for settling a full
336-row tank ledger. Estimated peak temporary allocation for one call by
tracemalloc was 27 KiB and 6 KiB, respectively. Compact JSON examples were
11.1 KiB (room ledger) and 61.0 KiB (tank ledger with a pending reference).
These figures exclude all SQLite, Recorder, sensor I/O and event-loop
scheduling; they are not hard limits or live-device latency measurements.

## Decision

Retain current defaults unless a proposed model wins a separate, chronological
comparison on a shared eligible population without degrading comfort. Keep
control and savings claims separate. The integration does not ask users to
run data-collection scripts or export their logs to advance these checks.

## Automatic comparisons on beta

The Home Assistant diagnostics export includes `ml_v3_cop` after collection.
The coordinator observes accepted COP samples without changing storage or
selection of the original readings. The separate local comparison uses the
first 48-pair window with at least 2 K of outdoor spread for fitting, then 16 common residuals for calibration,
then evaluates subsequent samples without refitting. Each forecast uses context
from the preceding sample. Both models predict the same next sampled COP,
300 to 360 seconds later. Each mode retains at most 192 recent outcome records
plus its frozen fit, calibration data and one outstanding forecast. The storage
key is `ml_v3.cop_shadow.1`. A changed entry, source list, COP origin or meter
binding starts a new cohort.

A fresh sensor report is a proxy. The new comparison ignores the legacy
power-stability flag. It distinguishes missing, COP-derived and reported
electricity. Similar endpoints require distinct meter reports within 90 seconds
of the respective samples and at most 10% endpoint change. Steady power
between them, independent metering, gas exclusion and alignment remain
unproven. All sample durations therefore remain unknown. Positive water-side
output requires positive flow and a usable temperature difference. Historical
readings and independently metered COP are never repaired from that estimate.

The prospective comparator is a weather smoother. The separate hourly archive
replay compares against Planner bands. On the existing public archive the
candidate's heating MAE was 0.5208 versus 0.3281 on 17 common hours. Both
reports include baseline fallback. Neither result qualifies a new default.

Room diagnostics group half-hour forecast requests by emitter and distinguish
available, scored, interrupted, expired and excluded windows. A persisted
interruption marker prevents reissuing a pending forecast on restart. The
collector evaluates only a verified zero-heat trajectory. An overlapping run
does not establish delivered heat. The offline active replay also reports bias,
interval width, idle endpoint overshoot and errors with immediate fallback.
Target shortfall is an endpoint approximation. It cannot prove time spent
outside the comfort band or comparable savings.

The second tank probe comparison reports expired and training-only pairs and
signed prediction errors. Physical probe position, draws, usable reserve and
reheat remain unverified. No alarm, control permission or setpoint consumes
these results.

## Hourly heating COP comparison (#831)

The diagnostic model `planner_persistence_half_v2` averages the existing
weather-band prediction and the last hour's observed COP with equal weight.
The weight was fixed after examining earlier training windows. There is no
retuning on the original 17-hour comparison. The forecast never uses the
target hour's weather, load, or COP. No new runtime dependency is needed.

Run `python -m tools.replay_cop_evidence` to reproduce the archived results.
The heating report retains the original regression and adds `hourly_blend`.
The same chronological split reserves the first 60% for fitting, the next
20% for calibration and the last 20% for comparison.

| Previously inspected archive | Paired hours | Planner MAE | Blend MAE |
| --- | ---: | ---: | ---: |
| All hours with a Planner forecast | 101 | 0.4132 | 0.3496 |
| Subset also supported by the older context model | 17 | 0.3281 | 0.3614 |

Five of 106 holdout hours had no forecast. On the 101 paired hours, repeating
the last observation alone scored 0.3726. Bias improved from -0.1004 to
-0.0389. Nominal 90% interval coverage was only 75.2% for the blend and
74.3% for Planner using 92 common calibration pairs. The exploratory 95%
UTC-day bootstrap interval for the MAE reduction was 0.0204 to 0.1070.
Only six days from one previously inspected home contribute. The six
expanding-window checks scored 283 paired hours, with five wins and one loss.
These windows overlap the primary evaluation and add no independent homes.

For fresh comparisons, `ml_v3_cop.hourly_heating` records aggregate errors
separately from the existing next-sample model. Within the same source scope,
the first 48-pair window with six observations in at least one outdoor
band trains the hourly model. Both comparisons slide an unsupported window
one pair at a time until a model can be fitted. Training then freezes.
The v2 hourly cohort starts separately to exclude earlier comparisons
that may have crossed gaps at hour boundaries. Next, 16 common pairs
calibrate the comparison. The last 192 scored pairs are retained. The
collector issues in the final five minutes of a UTC hour, using accepted
heating samples across all four quarters with gaps of 300 to 360 seconds.
A missed window or changed source cannot score an old prediction. The
archive lacks full meter provenance and uses sampled hourly values. Its
replay cannot certify the stricter live collector. No production model,
settings or control authority change.

## Review criteria for future independent data

The following are proposed screening thresholds for the next untouched cohort.
They do not authorize any automatic promotion. Freeze model versions, source
epochs, mode, emitter and chronological split before collecting evaluation data.
Keep prior archives separate. Require at least 30 distinct days and 100
independent eligible outcomes per supported stratum, including cold starts
and setbacks. This minimum spans weekly variation and limits single-event
influence. Report sparse strata separately. Require at least 90% availability,
at least 5% paired MAE improvement, no worse error with fallback, no increased
comfort shortfall and no worse absolute bias. Report nominal 90% interval
coverage and width together. Require a day-block uncertainty analysis and
independent review before any change. An inconclusive result retains current
defaults. Degradation needs independent healthy and fault labels. Daily energy
requires aligned full-day meters and verified auxiliary and gas exclusions.

## Container evidence

The ML container job runs Home Assistant Core 2026.12.2 twice in the official
image, offline, using the same temporary SQLite database. It exercises the
coordinator sampling method and tank collector directly using synthetic HA
states and a controlled observation clock. It verifies persistence, a matched
tank endpoint and zero service calls during collection. The artifact records
the image digest and aggregate JSON for both boots, plus separate synthetic
room and drift comparisons. Each boot also replays the reviewed COP archive.
A separate synthetic hourly stream persists a pending prediction on the first
boot and scores it on the second. This is a component integration test. It does
not exercise onboarding, radio bridges or independent physical delivery.
