# Chronological ML v2 baseline (P0)

Run `python -m tools.replay_ml_v2` from the repository root in the existing Home
Assistant test environment. The command does not control equipment, open the live
database, upload data, or modify the integration. It emits JSON to stdout.

## Frozen protocol

- Benchmark v1 pins the v2 implementation reference and uses 144 synthetic
  completed cycles spaced an hour apart. The first 48 are a warm-up; the last 96
  are holdout. Ambient temperature alternates between 2°C and 6°C. Fixed numeric
  perturbations and two labeled fault episodes (low COP and short cycling) are
  encoded in the tool; no test-fit seed selection is used.
- Both replay variants call production `behaviour_values` and
  `evaluate_behaviour`. The latter uses production scoring and persistence
  before any update. Frozen evaluation stops updating the baseline at the split;
  it still tracks alert streaks. Walk-forward can train on the current cycle
  only after scoring it. The labels are used only for evaluation.
- The harness rejects duplicate or out-of-order time keys. It is not a claim
  that the full runtime cycle eligibility, reconstructions, or event retention
  are audited; those are separate P0 tasks.

The v2 reference is beta commit `360149f`. The output below was captured
before changing the model. The replay always scores the implementation in the
current checkout; `v2_reference_commit` identifies the historical comparison
reference, not the current runtime version.

## Results and limitations

Both variants detected all 10 injected fault cycles, with zero synthetic false
alerts in 86 clean holdout slots and alerting on the first cycle of each
episode. These deliberately strong fault signals are smoke tests, not evidence
of reliability in homes or a target for real deployments. Delay is measured from
the first injected cycle timestamp, not from a fault's onset within a cycle.

The bundled sanitized EPRA12 SQLite fixture has 350 cycles (263 with positive
COP, 314 with outdoor temperature, 271 with a saved cluster ID), 13,237 sampled
COP rows and 248 period-report rows. The tool inventories it in a disposable
in-memory database. Recorded samples can support future descriptive coverage
or paired predictive comparisons if appropriate predictions and timestamps are
audited; they are not independent fault labels. Recorded precision, recall,
detection delay, forecast errors, and cluster stability are unavailable in this
baseline. No energy, cost, comfort, or savings benefit is inferred.
