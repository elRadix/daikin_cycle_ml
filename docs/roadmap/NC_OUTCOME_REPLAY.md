# Comparing a confirmed Comfort Trim cycle

Use this offline review only with a private export from the field decision for
the same installation and current feedback binding. The tool does not verify
signatures in exported JSON. The running integration verifies signed reports
before it records the proposal, first confirmed application and final return.
Older records without an application timestamp are ineligible.

Run `python scripts/native_outcome.py < private-comparison.json` locally.
Keep the input out of GitHub. See [the synthetic fixture](../../tests/test_1355_outcome.py)
for the input shape. Provide three objects.

* `event` is one autonomous review event with the original proposal ID,
  before/requested/restored values, applied_at and measured return time.
* `actual` is a metered interval from the first confirmed application through
  the confirmed return or later, including recovery. Set proposal to the same ID.
* `baseline` is a prior uninterrupted interval without intervention.
  Mark uncontrolled only after checking other controls and the journal.

Use Unix seconds, Celsius, delivered heat and inputs in kWh. Electricity
includes the solar share. Convert gas to kWh using measured billing data.
Use total cost and comparable unit rates in the same currency. Use a single
pseudonym per installation. Report zero only for an observed zero or a
physically absent source. Exclude changing tariffs within a window,
unmatched occupancy, different initial thermal state, unrelated hot-water
loads, changed equipment, resets, missing samples and delayed recovery by
marking the window incomplete or confounded. Check manual changes separately.

The comparison requires equal duration, target and rates, outdoor means
within 0.5 K, delivered heat within 5% and room minimum, mean and final
temperature within 0.2 K. Both windows must meet the target throughout.
These conservative screening tolerances are for offline review only.
The result is actual minus baseline. Negative cost alone cannot establish
causal savings. No outcome modifies training, authorization or release gates.
