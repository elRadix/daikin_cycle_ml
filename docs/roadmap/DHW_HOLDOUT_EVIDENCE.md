# Hot-water holdout evidence (#832, #651)

Run `python -m tools.replay_dhw_holdout` from the beta checkout. This tool
writes no files, sends no commands, and uses no private installation data.

## What was scored

The public anonymized SQL fixture contains 85 DHW compressor cycles but no
tank readings or independent hot-water-draw labels. Run timing is not tap
demand. Real demand accuracy, tank temperature error, comfort misses, time
below target, cost at comparable comfort, and savings are **not scored**.

In synthetic controls, the production learner sees a fixed 28-day prefix.
The next four local dates are held out, including the 23-hour spring or
25-hour autumn day. A partial measurement day and an intervention day are
excluded from the score. The demand label is the independently specified
synthetic withdrawal, not another run of the production draw detector on
held-out readings. At each held-out midnight the preview sees only the
initial reading, its frozen model, and a synthetic known native schedule.

| Synthetic result | Spring | Autumn |
| --- | ---: | ---: |
| Demand forecasts available | 2/2 | 2/2 |
| Demand MAE (kWh) | 0.172 | 0.172 |
| Quiet tank forecast MAE (°C, 24 points) | 0.025 | 0.025 |
| Quiet tank persistence comparator MAE (°C) | 0.130 | 0.130 |
| Demand MAE when the held-out draw doubles (kWh) | 0.456 | 0.456 |

The tank comparison is only a six-hour quiet, no-reheat/no-draw control;
it is not evidence that the forecast predicts actual draw periods or
reheat dynamics. A stale tank reading retains the native schedule fallback
and advice-only mode. No candidate demand model is selected and no runtime,
actuator, tariff, Ask/Act, or learning-readiness defaults are changed.

## Capturing future labels locally

The tank sampler keeps up to 336 matched temperature-reference pairs in the
local SQLite `model_state` key `dhw_temperature_validation_v1`. Every eligible
half-hour slot can issue one standing-loss-only reference from a matched
fresh tank report. A separate report at or within two minutes after the
30-minute horizon supplies the outcome; stale, missing, or changed-source
pairs abstain. A pending pair survives restart. The stored issue, due, and
observation timestamps allow scoring at a declared tolerance; completed
pairs contain no entity identifiers. The ledger does not feed the Planner,
change a schedule, or infer that a scheduled reheat ran. Draws, delivered
heat, and cost are not instrumented by this temperature-only reference.

DHW diagnostics expose only an aggregate `temperature_validation` summary:
matched endpoint count, pending state, total unpaired attempts, and mean
absolute error for the standing-loss reference and a no-change temperature
reference evaluated on the same retained pairs. No pairs means no error
estimate, and a storage outage is reported separately. These pairs can
include real-world disturbances; the summary is not a controlled comparison
of hot-water actions. It deliberately leaves draw demand, delivered heat,
schedule execution, and cost unscored and exports no evidence rows or
source identifiers.

### Synthetic demand comparator

The simple comparator forecasts the median of the independently defined
synthetic daily demand labels in the 28-day training window. It does not use
learner estimates or held-out labels. The replay compares demand errors and
signed bias on the same eligible days on which the learner forecasts.
A baseline forecast can be available without any score when the learner
abstains. Partial and intervention days still cannot qualify.

The prior median is 0.628 kWh. At the normal synthetic draw the median has
0.000 kWh MAE versus the learner's 0.172. When only held-out draws double,
the unchanged median has 0.628 kWh MAE versus 0.456 for the learner. Each
case has only two paired days; the normal case deliberately matches training
demand. This is a fixed synthetic benchmark, not an installed Planner model,
a validation of either method on field draws, or a recommendation to switch.
