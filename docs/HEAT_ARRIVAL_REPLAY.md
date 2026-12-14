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

## Native Planner preview

The Planner can use a qualified candidate in a separate **Heat-delay preview**.
The app reconstructs a bounded estimate of heat already reaching the room from
recent measured water-side output. A current room reading, matching source and
house-model parameters, and a continuous usable history are required. The model
does not assume that the previous plan's requests were executed. There is no
manual setup or export.

The preview reuses Home Profile's emitter type. Underfloor heating, radiators
and fan coils can each qualify, but none receives a preset delay. A response
too fast to distinguish from the immediate model does not trigger a delay
preview. Mixed, missing, or unsupported types keep the existing plan: a
single measured response has not been validated for mixed emitters. Editing
the emitter invalidates the current fit for planning until it is evaluated
again.

The preview shows electrical power and modeled room-temperature ranges for
remaining slots, including only the time still available in the current hour.
It honors comfort at both bounds of the starting estimate, tariff coverage,
and conservative electrical and demonstrated output ceilings. It is not a
command to run equipment, does not change hot-water planning, and does not
enter measured savings or Ask/Act decisions. It can be absent while the
installation is learning or when the telemetry, forecast or proposed schedule
does not qualify; the existing plan is unchanged.

Recorded-home validation remains open. A synthetic recovery of a two-hour lag
is a test of the method, not a measured delay for a particular installation.

## Blueprint shadow comparison

Room Temperature Start/Stop and Cheap Hours Preheat log their existing request,
comfort bounds, and relevant guards as `heat_delay_shadow` in the Home Assistant
automation trace. It stays `withheld` until the corresponding heating dispatch
and comfort schedule can be verified. A Planner preview is not a record of what
one blueprint asked the unit to do and must not be used as evidence for one.

Offline comparison tests cover both starting-state bounds, a real remaining
window and signed price quotes. A hypothetical earlier slot may prevent a
comfort miss without saving money. A cost comparison is only meaningful with
comparable terminal comfort and heat still on its way to the room. These traces
do not submit advice, accrue readiness or change any action.
