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
