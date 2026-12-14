# Offline heat-arrival replay (beta)

This is the evidence check for the heat-arrival follow-up
[#655](https://github.com/elRadix/daikin_cycle_ml/issues/655), part of the
[beta roadmap](roadmap/BETA_IMPLEMENTATION_PLAN.md). The cool-down time constant
estimates how slowly a house loses heat; it does not measure how quickly new
water-side heat reaches the room. The replay compares an immediate-arrival model
with a first-order arrival model. It does not update a sensor, planner, blueprint,
database, or heat pump. Immediate arrival remains the planner's behavior.

The replay is a development check, not a workflow for Home Assistant users.
Do not ask users to run scripts or export data. The follow-up integration should
obtain eligible paired measurements automatically from Home Assistant history
and leave the current plan unchanged when the evidence is insufficient.

## Internal evidence format

The root JSON object has these fields:

| Field | Meaning |
| --- | --- |
| `evidence` | `recorded` for real paired traces; `synthetic` for a test. This is the operator's declaration, not something the script can establish. |
| `step_s` | Interval length in seconds: 900, 1800, or 3600. |
| `ua_w_k`, `capacity_kwh_k`, `gains_w` | Previously fitted building parameters. Use the same values for every window, obtained independently of the replay windows. These values are not re-fitted by the script. |
| `windows` | Four to sixty independent, complete 8- to 12-hour windows. Starts must be at least 24 hours apart. |

Each window has a Unix `start_ts` in seconds, a `paired_and_unconfounded` flag,
and ordered `intervals`. For each interval provide the exact `offset_s` from
the window start, `room_start_c` and `room_end_c` sampled at its boundaries,
and `outdoor_mean_c` and `heat_kw` averaged across that interval. Heat means
measured water-side space-heating output, not electrical power, and zero must be
an observed idle interval, not missing data. At least two hours of confirmed idle
must lead into the response; exclude windows with appreciable residual floor heat
at the start, sunlight, disinfection or DHW, defrost, gas or backup heat, or
other material unmodelled gains. Set the flag only after those checks. Do not
interpolate gaps or substitute daily weather averages. Keep household traces
private.

## Reading the result

The replay chooses a delay on the earlier half of the windows, then checks the
later half without refitting. Each validation window must improve over immediate
arrival by at least 0.05 K and 10% in mean absolute room-temperature error.
Otherwise no delay is selected. Synthetic input can test the comparison but
cannot validate a real installation. A candidate is a model comparison, not a
guarantee that the delay is causal or should be used for control.

The public prod-1 database has cycle and COP samples (including outdoor
temperature and heat estimates), but no paired point-in-time indoor room history
from Home Assistant Recorder. Field replay remains open until those paired
room, outdoor and heat traces are available.
