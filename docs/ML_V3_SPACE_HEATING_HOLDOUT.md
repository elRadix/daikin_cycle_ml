# Space-heating holdout evidence (ML v3 P2)

Validation notes for [#832](https://github.com/elRadix/daikin_cycle_ml/issues/832).
The offline replay does not install a learner, update the Planner, or change
readiness, Ask/Act, or heat-pump services.

## Indoor response and comfort

The replay compares the production immediate house equation with the native
two-state model from #655/#814. Both start from the same measured room
temperature and forecast-time building parameters, then receive the **same
archived dispatch and weather**. The delayed path also needs a validated
single-emitter delay, a contemporaneous bound on heat already arriving,
and weather within the learned envelope. Mixed or unknown emitters,
inadequate warm starts, and unsupported weather leave the immediate
prediction in place. A future-issued, stale, or incomplete forecast has
no prediction in this comparison.

Actual room readings never seed either path after the decision. Scoring
stops on an unverified heat path, unexecuted dispatch, or interruption
such as defrost, DHW, backup heat, or restart. The result separates issued
slots, paired slots, temperature error, coverage of the modeled temperature
range, and duration-weighted endpoint comfort proxies. Endpoint metrics
are not time-continuous room observations.

The independent fine-step synthetic replay covers underfloor, radiators
and fan coils (8 paired hours each). For the three constructed signals,
immediate MAE is 0.53, 0.29 and 0.22 K; delayed MAE is below 0.001 K and
all endpoints lie inside the respective modeled bounds. This checks the
implementation under its own physical assumptions, **not** field accuracy.
An unsupported mixed case gets 8 immediate slots and no delayed output.

## What the public recording supports

The bundled Dec 6 archive contains eight timestamped, pre-day forecasts.
Both replay comparators produce a prediction for each of the eight origins.
Five dates have finalized usable heating report outcomes. On those **same
five dates**, the archived heat forecast's MAE is 11.27 kWh/day versus
7.73 for a weather-matched historical median. Conditional heating COP
MAE is 0.124 for the native temperature bands rebuilt from prior available
rows versus 0.092 for the matched historical median.

The benchmark uses the forecast outdoor temperature known on the night
before each day. Earlier heating rows must have been finalized and
already available at forecast issue time; newer revisions are excluded.
The benchmark needs at least three recent days within ±2 K bracketing the
forecast temperature. These are household-level daily report aggregates
from **one** installation, not separately audited meters, and the COP
baseline is reconstructed rather than a logged Planner COP. Neither
small-sample comparison chooses a replacement model.

There are **zero paired indoor holdout origins** in this archive: it
does not contain synchronized room history, Planner inputs at issue time,
and the executed dispatch at the required resolution. True comfort
errors, field coverage of the delayed interval, and cost at comparable
comfort remain unverified. Daily heat and COP results are not substitutes.

Only independently verified idle with zero delivered heat counts as idle in
the offline room replay. If an idle label accompanies positive water-side
delivery, the interval and the rest of that forecast abstain: even a close
match with the planned heat cannot establish a clean delivery path. A later
room reading does not repair the missing evidence. This does not infer a
compressor stop or change the Planner.

The per-emitter `hours_accounting` separates hours requested, hours with
an immediate or delayed prediction, and exclusions from the paired score.
Prediction availability does not imply a verified outcome. Paired hours
plus the hours excluded under each non-overlapping reason account for the
known requested slot durations. Slots with unusable durations are counted
separately rather than given an invented duration. This accounting uses the
requested slot widths, not time spent outside those slots.
