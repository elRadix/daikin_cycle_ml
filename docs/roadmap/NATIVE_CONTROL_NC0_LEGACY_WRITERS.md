# NC0 legacy writer and backend capability inventory

**Baseline:** beta [`9e589244`][base]. Static audit of the eight bundled
blueprint files and the integration paths below. Installed blueprints are copies
and may differ. Historical versions, local or custom copies, external writers
and real equipment were not audited. This is not hardware qualification or
permission to enable any native writer.

## Bundled writer inventory

Sources: [automation YAMLs][automations] and [P1/P2 script YAML][curve].
A direct service call, configured default, enabled automation, or advice record
does not prove an equipment result, effective readiness or ownership.

| Blueprint or script | Legacy action and release boundary |
| --- | --- |
| `room_temp_climate_start_stop` | Direct HVAC mode or on/off action. Records start/stop and holds; normal climate “on” restores as Heat, not a physical readback. |
| `damped_lwt_comfort_trim` | Direct number/climate offset or temperature target. Records undo, may update a helper. |
| `mild_weather_turnover_guard` | Direct select, number, climate mode or on/off action depending on configured route. Records hold/release. |
| `cheap_hours_preheat` | Direct climate/number preheat, coast and restore. Reports action. |
| `learning_phase_guard` | Indirect writer: pauses/resumes configured automations and updates helpers. Disabled automation does not prove its holds cleared. |
| `smart_hot_water` | Guarded DHW start, refresh and release. Separate direct Onecta schedule change and restore. |
| `solar_boost` | Guarded DHW plus configured direct water-heater, number, climate or switch actions and releases. |
| `p1p2_curve_sync` | Manually invoked compound curve number writes, with optional climate temperature or lock helper. Not an absolute-LWT scalar write. |

The manual [Efficiency card][card] also calls climate, number or input-number
services for a configured target. Its UI checks do not establish native
ownership.

## Integration writers and restore boundary

- [Guarded DHW][dhw-service] checks caller, entry, role, owner and scope. The
  [actuator][dhw-actuator] prepares the original and hold before the legacy HA
  call and rechecks authorization. A completed blocking call is not a physical
  confirmation. Boost request and cancel services manage the request, not
  independent equipment routes.
- [Legacy release and fail-safes][release] handle deadlines, stale sources,
  shutdown and teardown where applicable. [Restore construction][undo]
  translates typed legacy values to HA calls. DHW retains ambiguity when
  held/current/normal state cannot be established; a generic successful service
  response does not prove equipment restored.
- [Registered services][services]: action reporting supplies accounting,
  holds and budget facts; approve/dismiss changes advice state; activating a
  blueprint can displace an identified conflicting automation but does not
  transfer physical ownership. [Planner drafts][draft] do not edit installed
  automations. These paths are not a new NC0 gateway.

## Backend role matrix

| Backend | Existing source and role evidence | Not qualified |
| --- | --- | --- |
| Onecta | Configured device and climate room/HVAC; climate or number absolute/offset LWT; water-heater target/mode and separate native schedule. | A lone legacy entity, duplicate role or cloud acknowledgment cannot identify a device/zone or prove application. Schedule needs independent undo and ownership. |
| P1/P2 MQTT | Configured bridge prefix, including explicit empty prefix; mapped room climate, absolute/deviation targets, heat switch, DHW target/boost and model-gated quiet/curve where discovered. [Existing classification][p1p2-policy] distinguishes guarded and uncertain routes. | Prefix, name, model family and registry metadata do not establish canonical physical pairing. Duplicate aliases, retained data and compound curves remain unqualified. See [#1072][p1p2]. |
| ESPAltherma v1 | Telemetry; no control role inferred. | Valid telemetry alone grants no write or readback capability. |
| ESPAltherma v2 | Legacy MQTT candidates for absolute LWT, tank target/powerful switch and power-limit number. [Cap evidence][power] separately checks the device, receipt, candidate uniqueness, units and limits. | A first discovery match, aggregate receipt, advertised range or blocked flag is not an actuator or enable/readback proof. Do not silently convert A-valued limits into W or percent. See [#1074][esp]. |

[Discovery and caching][binding] do not establish an installation/device/zone
and function binding. An implicit single configured entry identifies a
coordinator, not every alias of a physical endpoint.

## Open coexistence gates

1. **Identity:** prove cross-backend aliases share an actuator without treating
   unrelated units, duplicate roles, a separate tank or zones as aliases.
   Missing or ambiguous capability stays read-only. Source-specific ownership
   evidence belongs in [#1072][p1p2] and [#1074][esp].
2. **External ownership:** the [legacy observers][observers] have partial
   visibility into addressed service calls and state changes. Prove a newer
   external ownership revision can block native admission and restore even at
   the same observed value. Missing evidence is not exclusive ownership.
3. **Readback and restore:** independently correlate the exact endpoint,
   role/unit, operation and later observation. Optimistic state, transport
   receipts and retained values do not prove application. Preserve an
   unresolved restoration obligation for ambiguous holds or partially applied
   compounds. Do not assume disabling an automation clears its hold.
4. **Acceptance split:** [#646][shared] captures legacy safety and budget
   behavior, not canonical device identity or independent backend readback.
   [#1087][nc0] remains open for broader offline integration evidence and
   [#1086][nc1] for formal qualification and migration. No live change follows
   from this static audit.

[base]: https://github.com/elRadix/daikin_cycle_ml/tree/9e589244f361539db1e93ba317e93fbc4978d0b6
[automations]: https://github.com/elRadix/daikin_cycle_ml/tree/9e589244f361539db1e93ba317e93fbc4978d0b6/blueprints/automation/daikin_cycle_ml
[curve]: https://github.com/elRadix/daikin_cycle_ml/blob/9e589244f361539db1e93ba317e93fbc4978d0b6/blueprints/script/daikin_cycle_ml/p1p2_curve_sync.yaml
[card]: https://github.com/elRadix/daikin_cycle_ml/blob/9e589244f361539db1e93ba317e93fbc4978d0b6/custom_components/daikin_cycle_ml/frontend/daikin-efficiency-card.js#L397-L406
[dhw-service]: https://github.com/elRadix/daikin_cycle_ml/blob/9e589244f361539db1e93ba317e93fbc4978d0b6/custom_components/daikin_cycle_ml/control.py#L749-L847
[dhw-actuator]: https://github.com/elRadix/daikin_cycle_ml/blob/9e589244f361539db1e93ba317e93fbc4978d0b6/custom_components/daikin_cycle_ml/dhw_actuator.py
[release]: https://github.com/elRadix/daikin_cycle_ml/blob/9e589244f361539db1e93ba317e93fbc4978d0b6/custom_components/daikin_cycle_ml/control.py#L349-L420
[undo]: https://github.com/elRadix/daikin_cycle_ml/blob/9e589244f361539db1e93ba317e93fbc4978d0b6/custom_components/daikin_cycle_ml/engine/control_hold.py#L154-L188
[draft]: https://github.com/elRadix/daikin_cycle_ml/blob/9e589244f361539db1e93ba317e93fbc4978d0b6/custom_components/daikin_cycle_ml/planner_automation.py#L215-L259
[services]: https://github.com/elRadix/daikin_cycle_ml/blob/9e589244f361539db1e93ba317e93fbc4978d0b6/custom_components/daikin_cycle_ml/services.yaml
[binding]: https://github.com/elRadix/daikin_cycle_ml/blob/9e589244f361539db1e93ba317e93fbc4978d0b6/custom_components/daikin_cycle_ml/blueprint_support.py
[p1p2-policy]: https://github.com/elRadix/daikin_cycle_ml/blob/9e589244f361539db1e93ba317e93fbc4978d0b6/custom_components/daikin_cycle_ml/engine/p1p2_writes.py
[power]: https://github.com/elRadix/daikin_cycle_ml/blob/9e589244f361539db1e93ba317e93fbc4978d0b6/custom_components/daikin_cycle_ml/espaltherma_power_limit.py
[observers]: https://github.com/elRadix/daikin_cycle_ml/blob/9e589244f361539db1e93ba317e93fbc4978d0b6/custom_components/daikin_cycle_ml/control.py#L549-L600
[p1p2]: https://github.com/elRadix/daikin_cycle_ml/issues/1072
[esp]: https://github.com/elRadix/daikin_cycle_ml/issues/1074
[shared]: https://github.com/elRadix/daikin_cycle_ml/issues/646
[nc0]: https://github.com/elRadix/daikin_cycle_ml/issues/1087
[nc1]: https://github.com/elRadix/daikin_cycle_ml/issues/1086
