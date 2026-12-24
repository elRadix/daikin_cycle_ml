# Smart Hot Water comfort preview

The Hot Water tab has two jobs: tell you whether the tank is likely to
cover the next draws, then explain the next reheat. The new reserve
forecast starts in Advice mode. It is separate from the existing Smart
Hot Water blueprint: a preview will not move a schedule, change a target,
start a boost, or change the heat pump's own disinfection program. Check [native control readiness](../CONTROL.md) before considering any equipment change.

## Read the preview

[![Planner Hot water with the tank gauge, detected draw and scheduled reheat](../../dashboard/cards/daikin-planner-card/screenshot-hot-water.png)](../../dashboard/cards/daikin-planner-card/README.md#the-tabs)

[View the full Hot Water screen, including schedule and history](../../dashboard/cards/daikin-planner-card/screenshot-hot-water-details.png).

The temperature inside the tank picture is the verified recent sensor
reading. The fill is an estimate of usable hot-water reserve, not a sensor
for water volume. With a fresh reading, its color goes from cold blue
(10 °C) to hot red (60 °C).

If the current reading is unavailable, the gauge stays visible. **Last tank
reading** shows the saved temperature and time when available, and labels
any reserve estimate as belonging to that reading. If there is no usable
history, the gauge stays neutral and the reserve is marked unknown. A known
**Scheduled reheat** can still be shown even when there is no reliable
recommendation. It is the regular schedule, not a boost started by the card.

- **Enough:** the model expects the available reserve to cover the
  upcoming draws in the preview window. It is not a measurement of
  litres at the tap or a guarantee about an unexpected large draw.
- **Low reserve:** the model expects the reserve to dip too far. See the
  suggested reheat and its reason before considering a change.
- **Learning:** there are not yet enough covered days to forecast demand.
  The normal schedule remains the baseline.
- **Last tank reading / unavailable:** there is no trustworthy current
  reading. Historical temperature is useful context, not a comfort promise.

A detected draw is not a tap-flow measurement. The estimated litres at
40 °C are the mixed-water equivalent of the estimated energy drawn,
assuming 10 °C incoming water. The 40 °C figure is a comparison unit,
not the tank target or a disinfection setting.

Home Assistant's time zone is used for the weekday pattern and plan.
The forecast combines all expected draws before a reheat and accounts for
standing loss over that interval. When the evidence does not justify
changing the next reheat, the preview keeps the normal schedule.

## How DCM knows what is left in the tank

Water at 40 °C is the least that still gives a warm shower. A tank is layered:
the top stays hot while the lower probe is already cool. DCM therefore learns
from your own full reheats, by the heat pump alone, how much heat was still in the
tank when they started. It takes the careful quarter of those results as your
stock. The upper probe is used when its place in your model is documented.

This needs four full reheats of at least 20 minutes. Until then DCM counts only
the heat above 40 °C, which is on the low side.

Small uses, such as washing hands, hardly move the probe. When a reheat put more
heat into the tank than the detected draws and the standing loss explain, DCM
spreads the difference over the moments at which the tank cooled faster than usual.

## Where the history comes from

Once after the update DCM reads the tank temperature of the last eight weeks from
Home Assistant, or less when you keep cycles for a shorter time. It uses the
readings first. For older days it uses the hourly statistics, which Home Assistant keeps when the readings are gone.
Checked on a real tank, the daily use from hourly statistics is within about 5 %
of the use from readings. Values that DCM stored itself are never replaced, and
estimated hours are not used to learn the stock. A tank temperature inside a combined
sensor has no statistics; DCM then uses a separate R5T sensor, if its values agree.

## Compare before enabling Act

Replay the normal schedule and preview on the same recorded days. Count
shortfalls first, then compare electricity cost, backup-heater energy,
and extra compressor starts. Separate an actual observed shortfall from
a modelled one. Test consecutive draws, unexpected demand, no-use days,
outages, clock changes, and independent tanks. Do not use a sparse or
unsupported temperature source to score comfort or infer a saving.
Use the [offline shadow replay](../DHW_SHADOW_REPLAY.md) on matched days;
the batch result does not hide a comfort regression behind cheaper energy.
A day without draws only supports a quiet pattern after repeated days
with nearly complete, freshly verified tank observations. Older
unmarked history and recorder outages never qualify as quiet.

Changing equipment always remains a separate opt-in step. The new
preview must not claim a boost or schedule change was sent. The existing
controls and equipment safety limits continue to apply.
