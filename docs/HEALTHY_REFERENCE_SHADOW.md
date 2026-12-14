# Healthy COP reference and degradation shadow (#831)

This is an isolated local experiment, not an integration alert or a new
default. It does not read the live database, change the adaptive baseline,
or send control commands.

## Evidence contract

- Commission explicitly identified healthy COP observations. Record each
  mode separately, with actual outdoor temperature, leaving-water temperature,
  compressor load fraction, valid source age and at least 80% coverage.
  Unknown or impossible inputs, poor coverage, co-fire, defrost and confirmed
  faults do not enter the reference or advance the drift statistic.
- Keep one observation per six-hour UTC slot per context. A context is a
  fixed 4°C outdoor band, 5°C leaving-water band and quarter-load band.
  At least 12 independent slots are needed in each context. Sealing freezes
  their median COP and robust spread; other contexts remain unsupported.
  Never import a label from the holdout into commissioning.
- In the holdout, compare only with prior values from that same mode and
  context. No interpolation or nearest-context fallback is used. A reference
  older than 180 days does not score. A large robust spread (>0.30 COP)
  returns limited confidence even when the sample count is high.
- A bounded, one-sided cumulative statistic looks for repeatedly low COP
  versus the frozen reference. Its scale floor is 0.12 COP; its allowance is
  0.75 standard units, with evidence clipped at four units per slot. A
  suspicion needs a cumulative score of at least 7.5 and evidence in three
  successive qualifying slots. After more than 30 hours without matching
  observations, the streak restarts. A suspicion is not a diagnosis.
- At most 24 contexts and 24 calibration slots per context are retained.
  Sealing drops the samples and retains one summary and drift accumulator
  per supported context. Versioned state refuses malformed data or a
  different mode or configuration epoch. Explicit recommissioning starts
  a new reference; nothing learned in the holdout adapts the healthy baseline.

## Synthetic comparison

Run `python -m tools.replay_healthy_reference` with the repository's existing
test environment. The deterministic v1 fixture offers the same ordered,
qualified observations to production v2 and the shadow: 48 commissioning
slots, 24 clean holdout slots, then 48 slots with COP drifting down by 0.008
per six-hour observation. Small fixed perturbations occur throughout.
The holdout boundary and drift schedule are defined before either model
runs. Commissioning is declared healthy; future fault labels are used
only for the metrics.

| Method | Clean slots flagged (24) | Drift slots flagged (48) | First detection after drift onset |
|---|---:|---:|---|
| v2 walk-forward | 0 | 0 | Not detected |
| v2 frozen after commissioning | 0 | 0 | Not detected |
| Healthy reference shadow | 0 | 23 | 150 hours (25 six-hour intervals) |

The shadow produced a value in all 72 holdout slots at the single synthetic
context. This deliberately isolates one slow COP drift from weather or
missing measurements; it is not an accuracy, reliability or savings
claim. Real-world false alerts, confidence calibration and detection delay
remain unknown. More independently labeled holdout cases, including
weather, changed emitter conditions and sensor faults, are needed before
enabling the shadow in production. Weather-normalized daily energy
residuals are a separate comparison; they are not inferred from this COP
experiment.


## Integration diagnostics preflight

The `healthy_reference` diagnostics section remains **withheld** even when
the latest snapshot looks usable. A recent report comes from the chosen
telemetry source; it does not prove that the power, heat, temperatures and
load were measured together throughout a completed cycle. A configured COP
sensor is a value, not evidence that the underlying measurement chain was
verified. A meter on the electrical side does not prove the thermal side:
the existing computed-COP source can also use an RPM estimate. An
operating-context status reports what was observed, not the absence of all
backup heat or defrost during the whole cycle.

An opt-in commissioning workflow would first need read-only, per-entry
aggregation of matched interval duration and coverage with distinct heat and
power provenance, measured context and exclusion flags. It would also need
an explicit, independently verified healthy window tied to a configuration
epoch. Historic COP counts or an existing v2 baseline cannot supply these.
The preflight adds no database reads or writes and exports only short status
codes: no source IDs, calibration samples, model payloads or raw readings.
