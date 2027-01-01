# Advice catalogue

What the Efficiency card, the Performance card, the heating-curve advice
and the forecast trim say in each situation, and why. The rules were
checked by an HVAC review on the runs of a real installation (EPRA12EAV3)
and run through the real card in the tests
(`tests/test_623_advice_catalog.py`, 45 situations).

## The rule behind every verdict: a time frame, never one reading

A heat pump changes its water temperature slowly. On the reviewed
installation the water needed, after a start:

| Runs | Time to come within 1 K of its level |
|---|---|
| half of them | 14 minutes or more |
| one in ten | an hour or more |
| the slowest | almost 3 hours (after hot water, a cold floor) |

So one reading below the target says nothing. The integration and the
cards collect a time frame first:

| What | Time frame | Judged when |
|---|---|---|
| Water against its target | last hour of **settled** heating | 30 minutes of it are in |
| Room against its setpoint | last hour | 30 minutes of it are in (trim: 15) |
| Comfort, heat loss, overheating | day means | the day is recorded |

*Settled* heating leaves out: the first 30 minutes of a run, 20 minutes
after a defrost, hot water, and the backup heater. Until the time frame is
in, the card says **Collecting** with the minutes it has.

## The water against its target

| Situation | Verdict | Why |
|---|---|---|
| Within 1 K | On target | The unit follows its curve |
| Below, first 10 min of a run | Warming up | Every start begins cold |
| Below and rising 0.3 K per 10 min or more | Warming up, on target in about N min | Still on its way |
| Below, within 20 min after a defrost | Back from a defrost | The defrost took heat from the water |
| Below, target raised 0.5 K or more in 30 min | Target raised | The water follows a new target |
| Below, not enough settled heating yet | Collecting | One reading is no shortfall |
| Below over the settled hour, compressor under 85 % of its top speed | Holds back | The unit asks for less (its own ramp, room modulation): capacity is left |
| Below over the settled hour, compressor near its top speed | Slightly / far below | The unit runs at its limit |
| Above over the settled hour | Slightly / far above | The lowest output is more than the house needs |
| Far above over the settled hour, room cold | Far above, the heat does not reach the room | Not a low demand: valves, flow, air, the room sensor's place |

The top speed is the model profile's maximum (Configure → Model profile),
else the highest speed learned. Without one the card judges on the gap only.

## Flow and ΔT

ΔT is the temperature difference between the leaving and return water.
The Efficiency card compares it with a chart reference, not an equipment
setting. A small ΔT can be normal at low heating output; a large ΔT is not
proof of restricted flow. Neither alone is a reason to change pump speed.
Keep the manufacturer’s required circulation. If the readings remain
unusual during steady space heating, check whether the flow and water-temperature
sensors are reporting and compare with similar runs. A reported zero during
operation or a reading below the configured space-heating minimum is a
separate flow warning, not a ΔT diagnosis.

The card describes sustained ΔT only with fresh, synchronized measurements
throughout a comparable heating interval. The [measurement requirements](../dashboard/cards/daikin-efficiency-card/README.md#timed-heating-observations)
include a separate heat meter. A calculated target flow below your configured
minimum would require crossing that limit at the current output. Equality
leaves no margin. Neither tells you the lowest speed the pump can reach.
A maximum-speed setting cannot establish that speed either.

A low peak alone no longer generates a flow or pressure recommendation.
A departure from the learned temperature pattern can still prompt a
comparison with steady runs at similar load. The stored peak alone
cannot establish that circulation is restricted.

## The backup heater

| Situation | Verdict |
|---|---|
| During a defrost or while the water recovers | Part of the defrost, nothing to do |
| While the water warms up, is held back, or the time frame is not in | Helps while warming up: the unit's own settings let it in; check the balance temperature only when it happens every day outside starts and defrosts |
| The water stays below its target, no longer rising, compressor near its top speed | Helps: the heat pump alone cannot reach the curve in this weather |

## Room and water together (headline advice)

The room is judged on its last hour: cold = more than 0.5 K below its
setpoint, warm = more than 1 K above. A room sensor or thermostat set on
the card (`room_entity`) is judged on its own last hour.

| Room | Water | Advice | Curve |
|---|---|---|---|
| cold | on target | Raise the curve (1 °C per 0.5 K, the end for the current weather) | warmer |
| cold | short at top speed | The heat pump cannot keep up | do not raise |
| cold | short at part speed | The unit asks for less heat than the room needs: set the unit's room setpoint to your real target first | do not raise |
| cold | warming up / collecting | The water is still warming up: wait until it levels off | do not raise |
| cold | far above its target | The heat does not reach the room: valves, thermostatic heads, flow, air, room sensor place | do not raise (the water is already above its target) |
| comfortable | on target | All good | keep |
| comfortable | short at top speed | The target is higher than the house needs | keep |
| comfortable | part speed / collecting | Nothing to do | keep |
| comfortable | far above | The lowest output is more than the house needs: expect on/off runs | keep |
| warm | any | Lower the curve (saves energy, about 6 % per °C) | cooler |

Water above its target in a comfortable room is a limit of the unit, not a
fault: a note in the tabs, no action. When DCM's own room function is on
Automatic, a warm or cool room is a note as well: DCM corrects it and you do
not need to do anything. A heat pump that cannot keep up, heat that does not
reach the room and faults still ask for your attention.

A blueprint that steers the water (comfort trim, curve sync) corrects the
room itself: the card then says so instead of a step by hand.

## Heating-curve advice (integration)

| Situation | State | Reason |
|---|---|---|
| Target above what ran well in this weather, room not cold | lower | |
| Target below it, room cold | raise | |
| Settled room more than 1 K above its setpoint | lower, 1 °C per 0.5 K (max 3) | `room_above_setpoint` |
| Settled room more than 0.5 K below, water reaches its target | raise | `room_below_setpoint` |
| Room day mean above the comfort maximum on the last 3 days | lower | `room_too_warm` |
| Water behind its target over the settled hour | keep | `unit_tracking_behind` |
| Time frame not judged | no tracking verdict | `tracking_hold`: collecting, rising, target_raised, held_back |

A lower curve moves the room by about 0.2 K per °C of water: one advice
corrects about 40 % of the room error, so it never overshoots; it repeats
while the room stays off.

## Performance card: at its limit

*At its limit* (red) only when the water stayed more than 2 K below its
target over the settled hour with the compressor within 10 % of its
confirmed top speed. A warm-up at full speed shows *Near its limit*.

## Forecast trim

In v2 a fitted curve and forecast trim are advice unless a separate native control function has been explicitly authorised and its safety checks pass. Extrapolation beyond measured conditions is marked; physical confirmation and room forecast accuracy are separate evidence.

The room error is the mean of the last hour (15 minutes at least); before
that the trim says *collecting the room temperature* and keeps its value.

## Blueprints that keep reversing themselves

| Situation | What happens |
|---|---|
| A blueprint reverses itself (trim up and down, start / stop flapping) | Its own copy of the house settings gets one step wider (at most once per 2 days, 4 steps); the alert names the new values |
| Two quiet weeks | One step back |
| **Use the house settings** on | The blueprint uses the wider values from its next run |
| **Use the house settings** off | The Efficiency card shows what differs, **Sync house settings** writes it |

Details: [blueprints](BLUEPRINTS.md#the-house-settings).
