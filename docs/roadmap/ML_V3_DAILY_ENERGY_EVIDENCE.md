# Prospective daily energy eligibility (inactive)

The separate pure eligibility gate is not wired into the production integration
or the offline replay entry point. It gives operators no new alert or inference.
Passing it would only allow the existing weather support and chronological
checks to run, not certify a fit or confirm a fault.

| Required input | What exists now | What a prospective producer still needs |
| --- | --- | --- |
| Finalized, exact HA-local day bounds | Report finalization and local date length | Bind the verifier output to the same entry, finalized report revision, and local start/end instants. |
| Complete operating classification and all attributed heating intervals | Instantaneous mode, runtime aggregates and disjoint source-duration accounting | Exhaustive classified intervals including off/other modes and explicit gaps, accounting for transitions and restart; durations alone cannot locate a missing interval. |
| Dedicated electrical meter and independently measured thermal energy on the exact same heating intervals | V1 evidence carries duration tallies and a latest offset, not interval identity, paired energy, or source continuity | Track matched intervals and their source-qualified quantities without circular power × COP heat or inferred electricity. Prove coverage and tie the actual qualified quantities to the finalized input used by the replay. |
| Verified absence of gas, backup heat and other confounders | Positive flags detect some known contributions; missing indicators do not prove absence | Verify an installation declaration or contemporaneous trusted data across all relevant operation. An unknown value remains unknown. |
| Continuous configuration, and the same independent reference epoch | Live configuration and chronological report data | Persist an opaque per-entry revision for source/model changes, bound to day proof and a frozen prior-only reference. Clock/calendar/source changes interrupt continuity; do not generate a retroactive proof. |

Equal durations from different windows are not comparable. A missing proof is
not an observed zero, and this contract does not reclassify historical days.

## Runtime source feasibility

No automatic producer is enabled. The existing sources can support separate
observations but cannot establish all of the proof for a finalized day:

- **Configured W/kW power:** a recent HA report is evidence about that sensor
  at an endpoint, not proof of a dedicated heat-pump meter, unchanged
  measurement scope, or a gap-free series. The current positive-power check
  also does not verify off/zero intervals. Raw meter IDs must not leak into
  report evidence; use a local revision and explicit measurement scope.
- **Recorder heat-pump energy statistics:** an explicitly selected device
  counter can provide interval energy deltas. The fallback is this
  integration's accumulator, which can include estimates. Even the external
  counter's hourly total does not isolate a heating start/stop, DHW, standby or
  backup heater within that hour. A zero or missing change does not establish
  a completely observed off interval.
- **Flow and temperature difference:** fresh flow and signed supply/return
  temperatures can support independent water-side heat only for their shared
  interval and the intended hydraulic loop. A monolithic bridge report is not
  independent calibration of the underlying channels; individual ESPAltherma
  and P1/P2 need per-role report times. The recorded thermal cascade can use
  power × COP instead, which is not an independent label. Shared water-loop
  measurements cannot apportion gas or backup contribution.
- **Gas, backup and other heat:** positive trusted signals can veto a candidate,
  but a non-EVLQ model, missing bivalent flag, zero/missing meter reading, or
  empty boiler run list does not prove a day clean. Other heat sources can be
  outside the Daikin integration. Require a verified installation declaration
  with continuity or a complete trusted independent channel for each present
  source. Missing feedback must remain unknown.
- **Joining the sources:** the v1 proof payload keeps marginal durations and
  the latest observed offset. Two histories can have the same finalized
  payload and measurements with completely different time pairing. It cannot
  be upgraded into matched evidence retrospectively.

The smallest next runtime slice that could add usable evidence is opt-in
paired interval capture **after** confirming meter and hydraulic scope.
Tag each accepted interval with an opaque configuration revision and measured
electrical/thermal quantities, not just durations. Persist bounded gaps,
mode boundaries and observed off intervals separately, checkpoint without
bridging restarts, and bind to the exact finalized report/date. It may show
how much paired evidence exists, but stays ineligible without complete
classification and verified absence of confounding heat.
