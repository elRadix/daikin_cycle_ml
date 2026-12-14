# Active-heating room validation (offline)

The paired room comparison for
[#832](https://github.com/elRadix/daikin_cycle_ml/issues/832) exercises active
space heat for underfloor, radiator, and fan-coil cases. It is not connected to
Planner or Home Assistant. The existing automatic coast check is unchanged.

Both models start from the same issue-time room temperature, bounded weather
forecast, heat loss, thermal mass, and gains. The delayed calculation also uses
the bounded initial arrival state. Both then receive the **same independently
labeled water-side delivery** over a 30-minute holdout. The comparator rejects
unbounded intervals, gaps, nonmeasured inputs, mixed/unknown emitter types, gas,
co-fire, auxiliary heat, DHW, defrost, and missing or stale room endpoints.
The latest room reading at or immediately before the endpoint requires a
separate right-hand bracket. All-idle windows belong in the coast check.

Existing per-unit thermal Recorder attributes identify valid observations, not
independent whole-interval clean delivery labels. Cycle rows have aggregate
mode/confounder flags and an open active cycle is not clean-outcome evidence.
The tool therefore exercises explicitly labeled synthetic outcomes only; it
does not expand trusted Recorder sources or convert scheduled power into
delivered heat. A field evaluator still needs reliable time-aligned coverage
of delivered heat, clean mode and source, and room observations. This measures
conditional room-model agreement, not predicted dispatch accuracy, comfort in
deployment, or achieved savings. It adds no user setup, Act, or service calls.

## Native telemetry audit

| Existing evidence | What it establishes | Why active scoring abstains |
| --- | --- | --- |
| `thermal_power_live.attributes.heat_arrival_sample` | Positive water-side power from measured flow and temperature difference, with a compressor signal and heating classification. | The payload carries a 120-second source-time bucket and power, not interval energy or auxiliary-heat status. Recorder records the HA state update time, not the physical interval end. A recent point and a later bracket do not establish continuous delivery. |
| `cop_samples` | At an eligible sampling instant, positive thermal power can come from flow and temperature difference independently of a plan. The row can also carry sampled mode, backup-heater and boiler flags. | The nominal cadence is five minutes, and eligibility can skip defrost, transitions, or other excluded states entirely. The stored timestamp is the collection time. An absent row or flag is not an interval-wide negative observation. |
| Per-entry `cycles` | The recorded duration and aggregate confounder information of a persisted run. | An open run does not qualify as clean. Even after closure, aggregate flags do not supply coverage or independently measured delivered energy for each subwindow. |
| Room Recorder | A fresh endpoint with a right-hand bracket can serve as the held-out outcome. | A good room endpoint cannot repair missing delivery or mode evidence. |

For example, the same positive readings at 12:00 and 12:05 are consistent
with continuous compressor-only heating or a missing sample during a brief
mode change. Filling the intervening minutes from the last point would score
both histories identically. Copying these point readings into another store
would not resolve that ambiguity.

A trustworthy automatic input would be per-entry, source-timestamped
water-side energy increments covering explicit intervals, paired with a
continuous native mode/source history covering the same intervals. A
device-reported energy counter may qualify only if its physical measurement
basis, attribution, and reset behavior are known; an electrical-energy counter
or COP estimate does not qualify. Another option is a recorder of synchronized
native flow and supply/return measurements with source sequence/timestamps,
explicit coverage breaks, and independently observed mode and interlock
transitions. In either case unknown, stale, reordered or missing source data,
counter resets, and intervals with defrost, DHW, backup heat, or gas/co-fire
must withhold the eligible label. Prefer this from existing device
capabilities when available; do not require a user export.

Once those data exist, replay a small bounded set of fresh, bracketed room
holdouts against the same issued model inputs. Report only anonymous paired
errors and abstention counts. This would still validate room dynamics
conditional on delivery, not execution of recommendations or measured savings.
