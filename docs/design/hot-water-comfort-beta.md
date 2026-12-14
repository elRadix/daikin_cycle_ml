# Smart Hot Water comfort preview

The Hot Water tab has two jobs: tell you whether the tank is likely to
cover the next draws, then explain the next reheat. The new reserve
forecast starts in Advice mode. It is separate from the existing Smart
Hot Water blueprint: a preview will not move a schedule, change a target,
start a boost, or change the heat pump's own disinfection program. Use
**Open Smart Hot Water blueprint** in the card to import the optional
blueprint. Creating and enabling its automation is a manual step in
Home Assistant; **Act** still depends on the blueprint's readiness checks.
The reserve preview stays read-only even when the existing blueprint is enabled.

## Read the preview

The temperature inside the tank picture is the verified recent sensor
reading. The fill is a low, medium, or high estimate of usable hot-water
reserve from the learned temperature range, not a sensor for water
volume. Color is separate: the fresh measured temperature tints the
tank from cold blue (10 °C) to hot red (60 °C), with neutral colors
when the temperature is unavailable. Without reliable inputs, the
drawing does not claim a reserve or a current temperature.

- **Enough:** the model expects the available reserve to cover the
  upcoming draws in the preview window. It is not a measurement of
  litres at the tap or a guarantee about an unexpected large draw.
- **Low reserve:** the model expects the reserve to dip too far. See the
  suggested reheat and its reason before considering a change.
- **Learning:** there are not yet enough covered days to forecast demand.
  The normal schedule remains the baseline.
- **Unavailable:** the tank reading is missing, old, or cannot be tied
  safely to this heat pump. Do not infer demand or promise availability.

Home Assistant's time zone is used for the weekday pattern and plan.
The forecast combines all expected draws before a reheat and accounts for
standing loss over that interval. When the evidence does not justify
changing the next reheat, the preview keeps the normal schedule.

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
