# Automatic room-coast validation

Beta gathers a narrow room-temperature holdout for
[#832](https://github.com/elRadix/daikin_cycle_ml/issues/832) as part of the
existing Planner refresh. No user export, new sensor, or command is needed.

At issue time it freezes immediate and delayed 30-minute room estimates
for the hypothetical case of **no new water-side heat**. Both use the same
fresh, in-range outdoor forecast with complete coverage of the 30-minute
window, and the same building fit. The delayed estimate needs
the same entry's validated arrival model and bounded recent heat already in
transit. At most one origin can be issued per hour. This does not treat the
Planner recommendation as an executed dispatch.

After the interval, Home Assistant Recorder must supply a fresh room
reading at the endpoint with a right-hand bracket, and fresh, contiguous
measurements proving zero water-side heat across both interval endpoints.
Any overlapping compressor/backup/DHW/defrost cycle, unexplained gap,
changed source, or stale outcome is withheld. Hybrid and unknown or mixed
emitters are excluded. The initial paired room reading must already be
known to the validated start used by the Planner.

Pending origins are memory-only and discarded across restart. Per-entry
SQLite stores up to 96 resolved timestamps, emitter labels, anonymous
absolute errors and reason codes for 14 days. The Planner diagnostics show
only counts, paired MAE and modeled interval coverage; not raw readings,
timestamps, entity IDs or predictions. The check neither changes the
Planner output nor routes into readiness, Ask/Act, or services.

This is conditional evidence for observed coasting, not a validation of
preheat or other nonzero dispatch, comparison of controls, measured savings,
or proof of field accuracy.
