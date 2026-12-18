# EMHASS external plan comparison (read-only verifier)

See the [Home Assistant wizard](../EMHASS_BRIDGE.md#quick-start) for meter selection and setup. The historical median and approximate samples are display-only and cannot verify savings.

Issue #656 separates optional learned-parameter export from plan comparison.
The verifier compares a locally captured, pre-issued plan with independent,
exactly paired observations. It does not own EMHASS, issue commands, count
actuator writes, or publish any information to a savings ledger. A lower
observed kWh than planned is not savings; the load might not have followed
the plan, and a plan is not a credible untreated counterfactual.

## Producer contract

1. Bind explicitly to the Daikin entry, EMHASS deferrable-load index, and an
   opaque configuration/source revision on both sides. A matching name is
   not a physical meter assignment.
2. Prefer EMHASS's [full plan and correlated run
   metadata](https://github.com/davidusb-geek/emhass/blob/v0.20.0/docs/publish_data.md).
   Establish that this is a real completed run and record a trusted local
   capture time before the interval. The HA scalar may be the nearest
   published timestep rather than current power; a republish can refresh
   its HA timestamp without generating a plan. The horizon attributes can
   be disabled, and default first publish can show example values. None
   of these alone verifies a pre-issued plan.
3. Translate explicitly defined average power in W over each half-open,
   absolute UTC interval. Do not invent the final slot end, fill schedule
   gaps, splice MPC revisions, or confuse a predicted starting temperature
   with the end of an interval. Preserve UTC offsets when parsing local
   timestamps. A 15-minute 2 kW slot represents 0.5 kWh, not a 2 kWh slot.
4. Only submit independently measured electricity for the exact interval
   and scope. No whole-home total, unsupported counter/unit, own inferred
   energy accumulator, missing interval, or duplicate observation. Optional
   temperature errors require the same modeled/measured stream at the
   verified endpoint. Verify coverage, continuity, and no reconstruction
   in the caller; a measurement label alone is insufficient.
5. Present planned and measured totals for **paired completed slots only**,
   and always display the completed plan-slot count alongside paired slots.
   Missing outcomes are not measured zero. Report MAE as agreement only.
   A separate field study would require verified actuation, competing
   controller checks, and an independently defined comparable baseline
   before any causal savings claim.

The packet parser accepts tagged EMHASS v0.20.0 [plan schema
1.1](https://github.com/davidusb-geek/emhass/blob/v0.20.0/docs/api/v1/plan.schema.json)
and the correlated [last-run
response](https://github.com/davidusb-geek/emhass/blob/v0.20.0/docs/api/v1/last-run.schema.json).
It accepts day-ahead or MPC, not retrospective perfect optimization. The
correlation uses the upstream completion timestamp, not a unique run ID.
Readers should serialize optimization/capture when different optimizations
could finish within one timestamp tick; mismatched run and plan timestamps
are rejected. The validated reader must enforce authenticated endpoint identity and bounded
response bytes before JSON decoding. Pass this run's vetted timestep
explicitly; Python does not guess it from configuration defaults or the
last row. The packet parser deliberately does not map row temperature to an
unverified end value.

The [HA bridge](../EMHASS_BRIDGE.md#automatic-connection) polls plan and last-run
and can submit the learned model as per-run settings on an isolated optimizer.
On shared installations, [the existing automation](../EMHASS_BRIDGE.md#connect-your-existing-schedule)
owns the live solve. The bridge checks passive mappings against distinct
comfort bounds or matches each enriched flow against a dry run using its
time grid, power and predicted temperatures. A forecast cost difference
is separate from independently verified savings.
The external study line requires separate precommitted baseline and post-slot
evidence. The comparison alone never provides a savings figure. Each paired
interval is checked against its own immutable run. Rolling totals aggregate
completed comparisons without constructing an artificial composite plan.
The API cannot validate physical meter scope, comfort or actuation by itself.
Keep #877 open for installation evidence.
