# Automatic heat-arrival evidence (beta)

This is the evidence check for the heat-arrival follow-up
[#655](https://github.com/elRadix/daikin_cycle_ml/issues/655). The cool-down
time constant estimates how slowly a house loses heat; it does not measure
how quickly new water-side heat reaches the room.

The integration checks paired data already in Home Assistant Recorder for
the heat pump's own thermal readings, the configured room and outdoor
sensors, and nighttime coverage. It considers complete nights with verified
idle before a clean space-heating run. Missing readings, unsupported room
sources, defrost, DHW, backup heat, and hybrid or bivalent installations
are not treated as ordinary heat-pump response. Older recorder states
without water-side measurement provenance do not count. The check runs
during the normal savings refresh and requires no manual export or replay.

The replay compares immediate heat to a first-order arrival model using
an existing published heat-loss and heat-capacity model. It selects a
candidate on earlier qualifying nights and checks it on later nights
without refitting. Each validation window must improve over immediate
arrival by at least 0.05 K and 10% in mean absolute room-temperature error.
Otherwise no delay is selected. Unobserved gains, such as a fireplace,
can still make a model comparison misleading. Diagnostics show only the
summary, not identifiable raw room traces.

A candidate does not change planning or controls in this slice. The
current optimizer has only room temperature as its house state. Using
delayed heat for scheduling requires also modeling heat already in
transit and establishing its state at the start; simply moving the
advice to an earlier hour would not model comfort or capacity correctly.
Immediate arrival remains the plan fallback and no equipment writes change.
Real recorded-day verification remains open.
