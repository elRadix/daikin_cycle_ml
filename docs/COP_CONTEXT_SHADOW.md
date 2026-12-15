# Local COP context experiment (#831)

Run `python -m tools.replay_cop_context` in the repository's existing test
environment. The tool opens only the bundled sanitized SQL snapshot in memory.
No integration settings, learned production models, or controls are changed.

The experiment predicts sampled mean COP for the next observed same-mode UTC
hour from the **previous completed contiguous same-mode hour**. It uses
continuous outdoor temperature and lagged LWT and electrical kW, with a fixed
bounded ridge fit. Missing or outside-training-range input yields no contextual
estimate. Reported fallback availability uses the Planner estimate, not model
success. No features from the current target hour are used as predictors.
Neither test observations nor calibration residuals tune the training.
The fixed chronological split is 60% train, 20% interval calibration, 20%
holdout, by mode. The symmetric absolute-error interval is nominal 90%;
serial correlation and weather changes mean this is not a coverage guarantee.

Observed COP is filtered to 1–8 and rows flagged as transition artifacts,
co-fire, auxiliary heating or reconstructed are excluded; hour/mode aggregates
require at least five remaining samples. This is sampled running-hour COP, not
meter truth. The comparison calls the actual heating Planner
`day_expect.hourly_bands` and `day_expect.cop_at`, on the same chronological
task with prior outdoor readings. It is the hourly-only arm: the production
meter/day-band blending uses another estimand and is not benchmarked here.
Behaviour v2's 4 K buckets score anomalies; they are not this COP predictor.

## Recorded outcome: keep the current default

On the public fixture, 7,040 of 13,237 samples meet the listed selection
criteria before aggregation. Heating has 120 holdout hours. Candidate
availability is 45/120; the Planner comparator is available for 114/120.
For the same 45 paired hours, candidate MAE and signed bias are 0.5007 and
−0.4542 COP, versus Planner 0.4420 and −0.3778. Restricting the Planner to
training rows with complete context would raise its MAE to 0.5685; that
restriction does not reflect its ability to use additional outdoor-only rows.
The interval radius is 0.7561 COP, covering 38/45 (84.4%) recorded hours
with a candidate prediction. DHW has no supported comparison and there are no
eligible cooling hours. These are counts from one installation and period.

The deterministic synthetic control gives paired MAE 0.1761 versus 0.2418
for Planner (48/48 available), demonstrating that useful lagged context can
help in this designed signal. It does not outweigh the recorded results.
Do not promote the candidate, change planning defaults, or infer savings.

## Second candidate: predeclared weather-only benchmark

No new archive has been examined. The previously reported bundled
archive is not unseen and isn't scored against this second candidate.
The fixed spec uses the prior contiguous same-mode hour's outdoor
temperature, the same quality filters and 60/20/20 chronological split,
and up to 512 training hours. Predict with a triangular weight falling
to zero at 3 K, requiring eight supported hourly neighbors, 24 valid
training hours, and a 2 K training span. Do not extrapolate; calibrate
the nominal 90% interval on the middle partition only.

Run `python -m tools.replay_cop_context --weather-synthetic` for a smoke
test. For independent validation, freeze this commit, identify a
previously unseen non-overlapping sanitized archive and record its
provenance and digest **before** running
`python -m tools.replay_cop_context --weather-fixture /path/to/trusted.sql.gz`.
Only pass trusted compatible SQL dumps; the CLI cannot check provenance
or detect a re-export of already-inspected rows. Compare paired heating
MAE/bias, all-holdout availability, and interval coverage rather than
assuming an abstention is a win. Report results per archive, mode, and
paired count, including negative results; do not promote a model from
one archive, synthetic results, or the absence of a baseline.

## Matched-interval audit before prospective scoring

Run `python -m tools.replay_cop_evidence` to audit the previously inspected
bundled archive, or use `--db-copy local-copy.db --first-ts START --last-ts END`
(with UTC seconds) on a trusted, previously captured SQLite copy from one
entry. The tool opens that copy read-only. It refuses incompatible schemas
and windows with more than 32,768 selected rows rather than silently dropping
a prefix. It prints only aggregated counts and scores.

Independent averages of outdoor temperature, leaving-water temperature and
power can look complete even if no interval row has all three. This audit
requires five or more distinct intervals spanning all four UTC quarters of an hour,
with each contextual vector coming from the **same interval row**. It also
requires explicit recorded flags for reconstruction, transition, auxiliary
heat and stable power, discards duplicate timestamps and skips mixed-mode
hours rather than assigning whole hours to two modes. Matching interval rows
and sampling four quarters do **not** prove paired meter timestamps, thermal
or electrical metering, whole-cycle coverage, or independently healthy
operation. In particular older schema defaults and a COP source tag cannot
establish those claims.

The fixed #857 context model, lag and calibration are unchanged. The audit
reports comparable availability and errors by mode and by what the preceding
contiguous hour supports: matched context, outdoor only, or no usable context.
Source categories are reported as provenance counts, not as metered labels.
No fit or interval calibration sees holdout observations, and prediction
availability is conditional on a retrospectively observed same-mode sampled
target hour. This is not a forecast of the next operating mode.

On the already inspected public archive, this qualification leaves 106
heating holdout hours. The candidate is available on 17 and Planner's hourly
comparator on 101. On the same 17 hours, candidate MAE and signed bias are
0.5208 and −0.4462 COP; Planner's are 0.3281 and −0.1314. The candidate's
interval covers 14/17; all 106 target hours have unrecorded COP provenance.
This is a robustness audit on a changed sampling population, not an
independent validation, an improvement over the reported #857 benchmark,
or a score for the predeclared weather-only candidate. Keep the existing
defaults. Independent data with verified channel provenance, paired measured
coverage and non-overlapping holdout periods are still needed.

### Compare uncertainty on the same hours

The paired uncertainty audit fits neither model to the calibration or test
partition. It computes a nominal 90% symmetric radius per method using only
the calibration hours on which **both** methods forecast, with at least 12
such residuals. It then reports coverage for both radii on the **same**
paired holdout hours, by input quality. Twice the radius is the interval
width. This is empirical coverage, not a guarantee under changing conditions.
The original candidate-only interval is retained for comparison with older
audits; do not compare that coverage directly against the paired Planner result.

In the previously inspected archive, both methods had predictions on 79
calibration hours. Radius was 0.7101 COP for the candidate and 0.5555 for
Planner. Both intervals covered 14 of the same 17 holdout observations
(82.4%); Planner was narrower, had lower paired MAE, and was available on
101/106 hours versus the candidate's 17/106. These are aggregate replay
numbers, not independently labeled field evidence or a change to forecasts.
False positives and detection delay are separate from forecast coverage;
the healthy-reference comparison remains synthetic until independent fault
and commissioning labels are available.
