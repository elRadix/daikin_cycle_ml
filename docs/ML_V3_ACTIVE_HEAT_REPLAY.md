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
