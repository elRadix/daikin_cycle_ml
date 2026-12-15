# ML v3 E1: source-to-consumer evidence inventory

Audit base: beta `5742038b`. This inventory supports #674 and #673;
#831 and #832 remain open. No operating decision or training target is
changed. The export is a receipt preflight, not a prospective field dataset.

| Evidence | Producer and retained data | Consumer and verified limit |
| --- | --- | --- |
| Paired COP | `coordinator.py`: normalized `DataSnapshot` and interval sampling; `storage/db.py`: `async_store_cop_sample`, `async_insert_cop_sample`. Collection timestamp, COP tag, values and legacy flags do not retain independent heat/electrical alignment, role/epoch, or observed exclusion continuity. | `engine/cop_context_evidence.py:aggregate`, `tools/replay_cop_evidence.py`, `tests/test_831_cop_context_evidence.py`. Same-record context and paired chronological scoring are available; physical validation is not. |
| Room heat and coast | `heat_arrival_tracker.py:heat_sample` emits source bucket plus flow/temperature-derived power (or explicit idle point); Recorder retains HA update times. `planner_coast_tracker.py:_scope/_settle` scopes outcome matching. Scheduled power, a point, and cycle summaries cannot prove interval delivery. | `engine/planner_coast_evidence.py` and `engine/planner_active_evidence.py:compare` require qualifying context; the latter has no deployed verified-delivery producer. `tests/test_832_planner_active_evidence.py` uses independent synthetic labels. |
| Daily energy | `engine/daily_energy_eligibility.py:abstention` checks matching coverage and source continuity; `storage/daily_energy_shadow.py:replay` retains the offline-only boundary. Aggregate runtime is not aligned meter coverage. | `engine/daily_energy_shadow.py:measurements/residual`, `tests/test_831_daily_energy_eligibility.py`. Unknown backup, gas/co-fire, or measurement coverage cannot become clean source evidence. |
| DHW outcome | `engine/dhw_validation.py:advance/summarize` pairs same-tank temperature outcomes; readings alone are not measured draws, clean delivery or executed reheats. | `tools/replay_dhw_holdout.py`, `tests/test_832_dhw_validation.py`. Temperature comparisons and synthetic demand are available; field draw, comfort and comparable costs remain unscored. |
| Healthy reference | `healthy_reference_diagnostics.py:status` withholds commissioning; `ml/healthy_reference.py` requires independent certification, chronology and scoped state. | `tools/replay_healthy_reference.py`, `tests/test_831_healthy_available_at.py`. Synthetic fault delay/false flags are available; not independently labeled field faults. |

The export addresses the first visible gap: it checks bounded resolved HA
input receipts individually and reports aggregate exclusions separately for
paired COP and active room heat. A recent retained/replayed HA receipt is
not proof of a new source frame. No source/frame continuity, clock or
meter synchronization, endpoint identity, or explicit auxiliary-off
label is synthesized, even if all receipts are recent. No IDs, sample
values or timestamps are added to this section. Unsupported or incomplete
inputs do not disable existing monitoring. The check is per-entry, at
export only, at most 64 distinct resolved input entities, no database
reads, history scans, state retained across restart, or additional polling.

Prospective validation still needs trustworthy source time/frame and mapping
epoch, independent same-boundary signed thermal and electrical signals, and
interval-wide observed mode and exclusions for defrost, DHW, gas/co-fire and
backup heat. For room heat it additionally needs contiguous attributable
water-side delivery and a fresh bracketed room outcome. Reuse existing
producers if they can later supply these; do not infer them from the plan or
from a newer nearby report. The previously inspected COP archive favored
Planner on 17 common targets (0.328 vs 0.521 COP MAE; coverage of prediction
101/106 vs 17/106). No model defaults, P0, anomaly or control behavior change.
