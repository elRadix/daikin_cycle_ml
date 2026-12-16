# NC0 baseline guarantees and device prerequisites

This is the NC0.1.2 evidence crosswalk for [#1087][nc0]. It records
what the existing controls and offline fixtures establish and what
remains unqualified. The separate [writer inventory][inventory]
catalogues shipped routes and legacy copies. This audit grants no
authority, does not identify hardware by its name, and does not change
existing control behavior.

## Exact baseline and offline compatibility

Baseline beta [`011a306`][baseline], tree
`4825fcaf8d5d2e87998d20649c9906bfd1ca2569`. [PR #1131 CI][ci] tested
synthetic merge `42d45d1349b0b32672af792fcd38f49565f971a1` with that
same tree and ordered parents. Across four shards, GitHub checked
13,009 cases exactly once and reported 31,891 statements and 10,550
branches with zero misses. Eleven job contexts succeeded; the
conditional Markdown guard was skipped on the test-only diff. This
is the verified PR run, not a separate CI run on the eventual merge SHA.

| Existing path / role | Guarantee and exact offline evidence | Not established; keep ineligible without proof |
| --- | --- | --- |
| Guarded legacy DHW action | The [service handler][handlers] selects the coordinator and checks authorization for the exact entry, role, owner and operation. [`ControlTracker.async_dhw_write`][guarded] uses the [legacy entity lock][legacy-lock] and records original state and hold before the service await. [#1129][parity] archived official Smart Hot Water 1.1.4 reaches the real legacy release handler after entry reload, makes one mock downstream call on the matching held number, and refuses writes for changed or already-original state while retaining the hold. | The legacy lock uses an HA entity and, when the configured target is not shared across peers, an entry-scoped tank key. Neither establishes canonical physical ownership. The per-entry legacy Store and HA response are not the mock durable acknowledgement or independent device readback. The target replay does not validate boost switches, performance mode, Onecta schedule rollback, or direct beta.1/.2 copies. |
| Legacy reporting, approval, activation and release | [Registered handlers][handlers] scope calls to the selected coordinator and existing controller/advice/hold where applicable. [#1116][lifecycle-parity] compares the real offline service catalogue and existing Advise automation across setup and reload; [#1126][takeover] verifies one authenticated exact-entity same-value action can retire the matching hold without touching its sibling. | A report, notification, approval or active automation is not equipment authority. Direct cards/blueprints and external writers do not take the mock lock. Disabled legacy writer or unobserved external event does not settle a hold. |
| Absolute LWT / Onecta, P1/P2 or ESPAltherma v2 | [Backend discovery][discovery] identifies candidate roles, not physical pairings. [#1123][registry] verifies selected P1/P2 explicit-prefix registry isolation offline. [#1128][mock-act] and [#1131][mock-confirm] prove only a fake absolute-LWT Act admission and independently selected latest confirmation. | Exact physical installation/zone/function binding, actual mode and limits, current backend health, external ownership exclusion and independently correlated readback/typed original. No fallback from a similar name, retained value or another heat pump. |
| LWT offset / Onecta or P1/P2 | [#1125][trim] compares official archived Comfort Trim 1.5.3 with then-current YAML using the same offline target and distinguishes published readiness denial from legacy behavior. | Offset is not absolute LWT or a weather-curve snapshot. Restore requires the selected backend's exact original offset/curve, not nearby telemetry, a same-valued sibling or the current default. |
| HVAC mode and relay demand | [#1129][parity] archived Room Start/Stop 1.2.2 versus current demonstrates a mocked climate-mode request when eligible and preserves an authenticated manual off in both. | Climate-mode parity does not qualify every relay or establish compressor state. Actual enable/mode and separate demand feedback are required where supported. |
| Cap magnitude, enable and compound curve | [ESPAltherma cap evidence][esp-cap] separates candidate values, units and receipt from command; [P1/P2 classification][p1p2-writes] distinguishes guarded and uncertain legacy writes. The [compound contract][compound] checks bounded typed shape and role order. | Amps, watts and percent are not interchangeable. Cap enable and cap magnitude, offset and curve points, DHW target and schedules each need an exact paired identity, limits, original vector, causal confirmation and separate restore evidence. A partially applied compound stays unresolved. |

The focused offline Onecta registry witness demonstrates a single
candidate absolute-LWT route, then rejects automatic selection when a
second same-model device exposes an offset with the same displayed
value. The registry still knows the two independent entries. The
fixture supplies an opaque synthetic binding for positive pure
comparison; unknown association and conflicting/unresolved legacy owner
veto the mock candidate, and matching sibling or optimistic state
cannot corroborate the readback or restoration. This is registry and
pure evidence, not a fake dispatch or a known physical pairing.

## Open device-specific prerequisites

- [#1072][p1p2] remains open. R1T alias handling, selected telemetry
  availability and bridge metadata are monitoring evidence. For each
  relevant role, require selected bridge, installation and zone
  association, current control mode/profile, compatible limits, genuine
  freshness, write budget/error protection and independent readback.
  Absolute LWT, offset, quiet mode and compound curves must be qualified
  separately. A configured prefix or discovered registry row cannot
  prove a physical alias.
- [#1074][esp] remains open. Selected cap observation and catalogue
  evidence do not qualify generic target, LWT, DHW or cap commands.
  Require the exact selected device, board/firmware and supported role;
  separately verify cap value versus enable, units, retained-state
  freshness, typed original curve/target and restoration. ESPAltherma
  v1 stays monitoring-only unless independently documented otherwise.
- Onecta must not infer device/zone identity or independent application
  from an entity suffix, similar temperature or cloud acknowledgement.
  Before candidate actuation, require explicit route and role, exclusion
  of other writers, backend-confirmed causal state and a qualified undo
  for the selected feature. Absence of capability should not break
  valid monitoring.

Named prerequisites remain open rather than being silently reclassified
as accepted. This crosswalk identifies the present guarantees; it does
not substitute for the independently reviewed native runtime, storage
or hardware gates in the original NC0 checklist.

[nc0]: https://github.com/elRadix/daikin_cycle_ml/issues/1087
[inventory]: ./NATIVE_CONTROL_NC0_LEGACY_WRITERS.md
[baseline]: https://github.com/elRadix/daikin_cycle_ml/tree/011a306654f5d1ec72b8bb96d32a055efbdf84cd
[ci]: https://github.com/elRadix/daikin_cycle_ml/actions/runs/49759236693
[guarded]: https://github.com/elRadix/daikin_cycle_ml/blob/011a306654f5d1ec72b8bb96d32a055efbdf84cd/custom_components/daikin_cycle_ml/control.py#L749-L847
[legacy-lock]: https://github.com/elRadix/daikin_cycle_ml/blob/011a306654f5d1ec72b8bb96d32a055efbdf84cd/custom_components/daikin_cycle_ml/dhw_actuator.py
[parity]: https://github.com/elRadix/daikin_cycle_ml/pull/1129
[handlers]: https://github.com/elRadix/daikin_cycle_ml/blob/011a306654f5d1ec72b8bb96d32a055efbdf84cd/custom_components/daikin_cycle_ml/control.py#L1277-L1405
[lifecycle-parity]: https://github.com/elRadix/daikin_cycle_ml/pull/1116
[takeover]: https://github.com/elRadix/daikin_cycle_ml/pull/1126
[discovery]: https://github.com/elRadix/daikin_cycle_ml/blob/011a306654f5d1ec72b8bb96d32a055efbdf84cd/custom_components/daikin_cycle_ml/blueprint_support.py
[registry]: https://github.com/elRadix/daikin_cycle_ml/pull/1123
[mock-act]: https://github.com/elRadix/daikin_cycle_ml/pull/1128
[mock-confirm]: https://github.com/elRadix/daikin_cycle_ml/pull/1131
[trim]: https://github.com/elRadix/daikin_cycle_ml/pull/1125
[esp-cap]: https://github.com/elRadix/daikin_cycle_ml/blob/011a306654f5d1ec72b8bb96d32a055efbdf84cd/custom_components/daikin_cycle_ml/espaltherma_power_limit.py
[p1p2-writes]: https://github.com/elRadix/daikin_cycle_ml/blob/011a306654f5d1ec72b8bb96d32a055efbdf84cd/custom_components/daikin_cycle_ml/engine/p1p2_writes.py
[compound]: https://github.com/elRadix/daikin_cycle_ml/blob/011a306654f5d1ec72b8bb96d32a055efbdf84cd/custom_components/daikin_cycle_ml/engine/native_control_compound_contracts.py
[p1p2]: https://github.com/elRadix/daikin_cycle_ml/issues/1072
[esp]: https://github.com/elRadix/daikin_cycle_ml/issues/1074
