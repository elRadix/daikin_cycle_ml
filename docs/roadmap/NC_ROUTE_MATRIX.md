# Native control route evidence

Use this to interpret Planner & Control on beta. A cell describes a candidate
operation in the main zone. It gives no permission to operate a model.
A dash means there is no corresponding route in this control path.
ESPAltherma v1 is read-only. Independent reports must come from the same
entry, device and bound actuator, using the source shown in the header.

| Function | P1/P2 bus receive | ESPAltherma v2 RAM readback | Onecta gateway poll |
| --- | --- | --- | --- |
| Comfort Trim | LWT offset | LWT target | LWT offset |
| Room demand | Climate or switch | Climate or switch | Climate or switch |
| Turnover or quiet schedule | Quiet selector | — | — |
| Curve sync | Four points and optional offset reset | — | — |
| Smart hot water | Boost switch | Bounded RAM target | Performance mode or schedule |
| Solar Boost | Climate offset | — | Number offset or room temperature |
| Tariff or efficient heating | Climate offset | — | Number offset or room temperature |

The [route tests](../../tests/test_1355_routes.py) exercise 18 imported command
contracts in Ask and Act with synthetic conditions. They start at the gateway
after discovery. They check refusal without independent evidence, approval
expiry, readback, reverse order, original settings and handback. For live
binding, see [route discovery](../../tests/test_1086_live_routes.py) and
[signed reports](../../tests/test_1086_device_reports.py). For the separate
Trim path see [standalone control](../../tests/test_standalone_control.py).
These tests cannot establish an installed pump's firmware, independent feedback
or actuator limits. Missing model support blocks curve and quiet control.

## Before enabling control

1. Start in Off or Advise. Neither sends equipment commands. Select one
   installation and confirm the source, main zone, target and separate
   feedback channel. An ambiguous source or target blocks enrollment.
2. Check the effective mode in Planner & Control. Ask needs a current
   approval for each proposed effect. Act needs an active administrator
   mandate and independent evidence. A requested mode alone is insufficient.
   Check the backtest, direction score and 14-day observation where applicable.
   Recheck after changing device, configuration or tariff basis.
3. Check limits, freshness and the reserve for both apply and return. A
   switch or performance boost needs the linked EMHASS tank plan and a
   verified device temperature limit. A flat tariff requires predicted
   energy reduction. It cannot provide a cheaper price window.
4. Keep the original enabled until takeover qualifies. If an effect is
   pending, obtain a fresh independent report before retrying. Use Stop
   for a controlled return and verify readback. A manual change requires
   reconciliation. Never assume a command echo is a restored value.

## Concurrent requests

An active tank reservation takes priority over solar and tariff heating.
A solar reservation takes priority over tariff heating. Defrost forecasts
can defer discretionary boosts without changing manufacturer defrost.
Competing writers stay blocked even if the plan ranks one first. Room and
turnover conflict. Quiet and turnover use the same selector. Curve, offset
and Trim changes are coupled. The separately verified ESP RAM heating and
tank pair runs serially. Unknown ownership cannot enable a second writer.

The learning guard pauses new actions without blocking returns. It has no
standalone equipment approval. Hybrid price comparison remains advice.
See [meter comparisons](NC_OUTCOME_REPLAY.md) for retrospective estimates.
No modeled benefit or favorable result grants field qualification.
