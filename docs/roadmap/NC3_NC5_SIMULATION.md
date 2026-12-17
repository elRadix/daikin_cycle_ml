# NC2 through NC5 offline compatibility

Part of [#1086](https://github.com/elRadix/daikin_cycle_ml/issues/1086).
The integration stays Off. Home Assistant (HA) runs the installed blueprints
in temporary test environments. This document describes the original
fixture rehearsal. See the [installed runtime](NC_RUNTIME.md) for the
entry journal, service dispatch, sensor checks and rollback now available
in the integration. Field evidence and a durable editor remain external.
The native comparisons are pure functions and never authorize a command.

## NC2 execution and recovery

The [backend validation](NC_OFFLINE_VALIDATION.md) identifies which readings
come from captures. A loaded Comfort Trim instance supplies its explicit
inputs. The test records the original before requesting a runtime disable,
checks that the automation is off with zero running actions, then lets the
journal admit a single simulated adjustment. A separate service updates a
sensor. The return requires another observation and a separate permit.
Reopening the proposal database must prevent duplicate dispatch.

| Condition | Expected outcome |
| --- | --- |
| Expired approval or reactivated legacy owner | Zero fixture writes. A claimed but unresolved proposal stays fenced. |
| Manual change or missing sensor before return | One adjustment. Do not overwrite the new value. |
| Failed adjustment or return transport | Keep recovery pending after reopening SQLite. Do not retry an uncertain handoff. |
| Missing Act continuity or permission to disable | Preserve the active legacy automation. |
| Successful return | Confirm the original value, fence the simulated owner, then restore the previous automation. |
| Enable not applied | Report paused recovery with the native writer off. |

The HA matrix covers Ask and Act for Onecta and P1/P2 relative offsets and
an ESPAltherma v2 RAM target. ESPAltherma v1 has no writable role. The real
P1/P2 capture lacks an available climate endpoint. Successful tests supply
a replacement. No equipment response, timing or physical pairing is proven.

## NC3 input, trigger and policy review

[The inventory](../../custom_components/daikin_cycle_ml/engine/native_feature_inventory.py)
pins every file by digest, domain and path. Each input keeps its name, type,
default, selectors, units, limits and explicit presence. Entity references
remain separate until independently associated. An Act default cannot
supply consent. The HA compatibility test loads all 13 files and verifies
the source, trigger sequence and lack of changes on an unsupported pairing.

| Function | Version and input count | HA trigger | Offline comparison and limits |
| --- | --- | --- | --- |
| Comfort Trim | 1.9.3 (28), 1.5.3 (27) | 10 min | Fixed manual targets, dwell, bounds, learning and one-step return on 1.9.3. Preserve adaptive settings and archived inputs without activation. |
| Mild Weather Turnover | 1.7.4 (18), 1.4.1 (17) | 5 min | Manual temperature, hysteresis and minimum hold versus P1/P2 quiet mode. No cap or firmware permission inferred. |
| Room Start/Stop | 1.5.5 (17), 1.2.2 (15) | 5 min | Celsius thermostat, dwell, turnover and frost. Defer external setpoints, ambiguous controllers and overrides. |
| Learning Phase Guard | 1.3.3 (5) | 15 min and startup | Only running dependents may pause. Resume only owned pauses once settled. Unknown learning state cannot release the guard. |
| Smart Hot Water | 1.1.5 (11), 1.1.4 (11), 1.1.2 (11) | 2 min and startup | Compare an extra RAM target with the tank-hot veto and temperature cap. Only reviewed move schedules enter joint planning. Preserve native hygiene routines. |
| Solar Boost | 1.0.4 (19) | 2 min, startup and sustained import | Compare offset and Celsius thermostat increments. Require residual PV, battery readiness and peak clearance. Grid monitoring and device release stay with the blueprint. |
| Cheap Hours | 1.0.5 (16) | 2 min and startup | Compare preheat and coast for offsets and Celsius thermostats. Respect comfort limits, dwell, solar priority and device bounds. |
| P1/P2 curve sync | 1.3.2 (13) | Manual script | Compare four main-zone readings. The hybrid capture differs at the cold-weather point, 33 °C observed and 35 °C configured. Never reset offsets or edit fields. |

The numeric comparisons require a selected, verified opportunity. A P1/P2
budget must exceed the configured minimum. Explicit unresolved dependencies,
unsupported methods and unverified peak controls withhold a result. The
existing HA tests exercise switch, water-heater performance, notification
and release paths. These remain legacy operations. Coverage of those tests
does not qualify a new native adapter.

Hybrid pricing reuses the fuel comparison only with a verified tariff,
efficiency and COP. Source selection and co-firing remain outside the
adapter set. Active defrost vetoes planning. A caller can exclude individual
forecast intervals for predicted risks. No path inhibits native defrost.
A hold seen by the shared arbiter blocks competing advice. Room and
turnover conflict on the same installation even with different actuators.

## NC4 joint review and evidence

[The horizon review](../../custom_components/daikin_cycle_ml/engine/native_heat_plan.py)
evaluates space heating and tank reserve on a common clock, preserving
native reheat slots. Stale forecasts, unknown tariffs, gaps, manual control,
unmet reserve or protection uncertainty withdraw the recommendation.
Unverified PV or battery availability triggers a grid-only comparison.
A different observation, policy, owner, forecast, hold or resource window
invalidates the prior recommendation. Replan against the new horizon.

The test chooses a schedule before opening the EPRA recording. It takes
the last third of eligible hourly outdoor averages after excluding rebuilt
and transition samples and requiring at least six observations per hour.
It compares 26 non-overlapping, contiguous eight-hour sequences. Only
outdoor temperature is observed. Tariffs, PV, thermal response, COP,
draws, starting room state and water reserve are hypothetical.

Both paths must satisfy the comfort band during recovery, have identical
start counts and no reserve deficit. Terminal tolerances are 0.05 °C for
both room bounds, 0.05 kWh for tank reserve and 0.1 kWh for delayed heat.
Compare electricity, imports, foregone exports and cost. An early unmet
draw rejects the comparison. Unknown backup heat stays unknown. These
scenarios establish no measured savings or forecast accuracy.

## NC5 migration and rollback

| Installation | Offline rehearsal | Live disposition |
| --- | --- | --- |
| Qualified Comfort Trim 1.9.3 on the three tested channels | Preserve Advise, Ask or Act. Reopen SQLite across disable, activate, remove, fence, recreate and enable. | Keep legacy ownership until physical qualification and equivalent authority are established. |
| No supported deletion or unresolved references | Retain a disabled copy in the simulated transfer. | Never modify user YAML. |
| Temporary editor with removal and recreation | Reload HA and verify persisted absence. Fence before recreating, stage disabled, reload the exact original and verify the prior enabled state. | No production editor or delete service is assumed. |
| Other functions, archived files, custom content, ambiguous associations or missing permissions | Keep inputs and owners intact. Reject unsupported pairing. | Leave the original in place. |

The fixture edits only its own temporary configuration. Runtime toggles do
not prove durable permission. See the [HA service inventory](NC_OFFLINE_VALIDATION.md)
for compatibility limits. Physical adapter qualification, continuity of
real authorization, measured outcomes and rollout review remain open.

## Reproduce

From the repository test environment run

    python -m pytest --no-cov tests/test_1086_nc*.py
    bash scripts/check-nc-hardware.sh

The second command also runs the legacy blueprint, device binding, outage,
planner, recovery and diagnostic corpus regressions.
