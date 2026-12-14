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
