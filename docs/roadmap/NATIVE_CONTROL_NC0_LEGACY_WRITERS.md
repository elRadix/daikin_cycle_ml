# NC0 legacy writer and backend capability inventory

**Baseline:** beta [`3bb129e`][base]. Static audit of the eight bundled
blueprint files and each repository-owned card, service and integration route
below. The [comparison from the first inventory][compare] shows no changes
to those legacy writer sources. The added NC0 contract/storage helpers are
not registered legacy services or equipment callers.

Installed blueprints are copies. Only [specifically pinned offline replays][parity]
provide version-specific historical behavior. Unknown imported versions,
local/custom automations, the cloud app and the device panel are outside
this census. This inventory establishes neither hardware qualification nor
permission to enable native writers. The pinned [latest stable][stable-routes]
has five of these paths; [beta.3][beta3-routes] has the same eight as this
beta audit. This confirms route coverage for those release trees, not a
census or replay of every prior imported version.

## Bundled writer inventory

Sources: [automation YAMLs][automations] and [P1/P2 script YAML][curve].
A direct service call, configured default, enabled automation, or advice record
does not prove an equipment result, effective readiness or ownership.

| Blueprint or script | Trigger / configured default | Selection, action and ownership boundary |
| --- | --- | --- |
| `room_temp_climate_start_stop` 1.5.5 | `/5`; Act | Selected climate or relay, hysteresis, minimum on/off time, turnover, frost, defrost and applicable readiness/conflict checks. Direct HVAC mode or on/off action with start/stop/hold report. Manual off normally blocks start; frost is separate. Restoring legacy climate “on” as Heat does not prove a compressor state. |
| `damped_lwt_comfort_trim` 1.9.3 | `/10`; Act | Selected offset or supported absolute target, current value, cooldown, water limits and operating state. Writes number/climate, may update a helper, reports the step. An explicitly published readiness map must allow the automation; an absent whole map follows the legacy compatibility branch. Ask still needs matching advice where applicable. |
| `mild_weather_turnover_guard` 1.7.4 | `/5`; Act | Configured select, number, climate mode or on/off route; turnover/frost, hold and conflict checks. Reports holds/releases. A foreign or changed target cannot be treated as an unchanged owned hold. |
| `cheap_hours_preheat` 1.0.5 | `/2` and HA start; Advise | Selected number/climate preheat or coast; plan, comfort, and applicable conflict/readiness/approval checks. Reports temporary settings and restoration. Mode change does not settle a pending hold. |
| `learning_phase_guard` 1.3.3 | `/15` and HA start; Act | Pauses configured automations during learning and resumes the automations it recorded as paused. Unknown helper/restart state does not establish resume ownership. |
| `smart_hot_water` 1.1.5 | `/2` and HA start; Advise | Guarded target/boost start, refresh and release; separate direct Onecta schedule change and restore. New writes require an eligible plan/route and Act or matching approval. Release is for the matching existing owner; intervening schedule changes are preserved. |
| `solar_boost` 1.0.4 | `/2`, HA start and sustained grid import above tolerance; Advise | Solar window, comfort and applicable readiness/conflict checks. Guarded DHW plus configured direct water-heater, number, climate or switch routes. Reports temporary settings/releases; delayed state is not confirmation. |
| `p1p2_curve_sync` 1.3.2 | Explicit script invocation; Act | Configured P1/P2 curve route, mode and current advice; compound number writes plus optional climate/lock helper. A successful individual call or helper update does not establish atomic application or rollback. |

The manual [Efficiency card][card] also calls climate, number or input-number
services for a configured target. Its UI checks do not establish native
ownership.

### Known shipped legacy differences

These are exact shipped copies from [v1.41.0][stable-routes],
[beta.3][beta3-routes] and the audited [beta][base], not installed-version
detection. A new readiness gate cannot retroactively qualify an older copy
or prove that an older, disabled automation's hold has settled.

| Role | Stable → beta.3 → audited beta | Control-relevant source difference |
| --- | --- | --- |
| Comfort Trim | 1.5.3 → 1.9.2 → 1.9.3 | [Stable][trim-old] has no explicit run mode or published readiness branch. Beta adds Act/Ask/Advise and selected readiness; an absent whole readiness map is the legacy compatibility case. Direct number/climate writes, reports and optional helper remain. |
| Mild Weather Guard | 1.4.1 → 1.7.1 → 1.7.4 | [Stable][mild-refresh-old] and [beta.3][mild-refresh-beta3] can re-send an already owned working-memory power cap at the periodic tick while usable and unblocked. Stable lacks explicit run mode and published readiness. [Audited beta][mild-new] removes the recurring write, requires selected live cap evidence for a new cap, and separately checks ownership and minimum write budget for restoration even when new actions are Advise-only. |
| Room Start/Stop | 1.2.2 → 1.5.2 → 1.5.5 | [Stable][room-old] lacks explicit run mode and the published readiness branch. Beta adds exact applicable readiness/approval behavior with the absent-map compatibility case. Direct HVAC/relay action, dwell, room/turnover, manual-off and separate frost conditions remain. |
| Learning Phase Guard | 1.1.1 → 1.3.1 → 1.3.3 | [Stable][learn-old] toggles configured automations/helpers on its conditions, without explicit run mode. Beta adds Act/Ask/Advise and matching Ask advice, not the same readiness predicate as Trim. In [audited beta][learn-new], an owned resume when learning has ended is separate from permission to pause anew. |
| P1/P2 Curve Sync | 1.2.0 → 1.3.0 → 1.3.2 | [Stable][curve-old] lacks explicit run mode; [beta][curve-new] adds Act or no-write Advise preview. Compound curve number writes, optional climate/lock helper, budget and wait checks remain manually invoked, not atomic. |
| Cheap Hours Preheat | absent → 1.0.3 → 1.0.5 | [Beta.3][cheap-beta3] and [audited beta][cheap-new] default to Advise and require dynamic pricing plus the selected readiness decision for action/approval. Direct climate/number changes and owned restore remain. |
| Smart Hot Water | absent → 1.1.4 → 1.1.5 | [Both beta pins][smart-beta3] default to Advise, require selected readiness for new actions, and use guarded DHW plus separate Onecta schedule change/restore. The [pinned 1.1.4 replay][parity] covers a number-target release after reload, not the schedule path or physical readback. |
| Solar Boost | absent → 1.0.2 → 1.0.4 | [Both beta pins][solar-beta3] default to Advise, keep guarded DHW and direct configured routes, and use sustained grid import to stop. [Audited beta][solar-new] also blocks starting if instantaneous import exceeds tolerance; that does not alter the sustained-import condition for an existing boost. |

#### Earlier direct DHW copies

[Beta.1][beta1] and [beta.2][beta2] have the same route names, but
their Smart Hot Water and Solar Boost **call equipment services directly**
for these DHW actions. They do not enter the shared DHW guarded dispatcher
and claim path used by beta.3 onward. The published readiness decision
and the actual dispatch path are separate; an older active automation or
an unresolved hold is still a potential writer even when newer copies
use a shared guard.

| Shipped copy | Direct DHW route and gate difference |
| --- | --- |
| [Smart Hot Water 1.0.0, beta.1][smart-beta1] | Starts, releases and refreshes the selected mode, number target or boost switch directly. A missing whole readiness map follows the older compatibility branch. |
| [Solar Boost 1.0.0, beta.1][solar-beta1] | Direct DHW and retained-target refresh alongside direct space changes. Same absent-map compatibility behavior. |
| [Smart Hot Water 1.1.2, beta.2][smart-beta2] | Direct schedule move/restore, number or water-heater temperature change, boost and held-number refresh. New action requires a selected readiness decision; the write still does not use the shared dispatcher. |
| [Solar Boost 1.0.1, beta.2][solar-beta2] | Direct DHW start, release and refresh with explicit selected readiness for new action. |

The earlier [Cheap Hours Preheat 1.0.0, beta.1][cheap-beta1] also accepts
an absent whole readiness map. [1.0.1, beta.2][cheap-beta2] requires
the selected exact ready decision but not dynamic prices. That price
prerequisite first appears in the audited [beta.3 copy][cheap-beta3].
The configured direct number/climate paths in those older copies can
therefore operate under conditions the later copy rejects.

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

### Consumers, scope and permissions

The [service declarations][services] and [registered handlers][handlers]
are the contract for exposed services. [Instance discovery][instances]
resolves the selected integration sensor, config entry, original blueprint
inputs, target and possible aliases. That is a legacy selection, not an
independent physical binding. An implicit entry is only accepted when the
coordinator selection is unambiguous. Bundled templates may also use their
legacy first-compatible-sensor fallback; explicit installation selection is
not inferred from a missing input. The [tracker output][tuning] publishes
configured inputs, tuned values, per-instance readiness/backtest and Act
gates separately; defaults alone do not describe effective behavior.

| Consumer / route | Existing permission and scope | Observable result and limit |
| --- | --- | --- |
| Efficiency manual LWT | Card-configured exact entity and supported domain; matching direction, value and curve ownership checks; direct HA climate, number or input-number service under HA permissions. | No integration admission, hold, or independent restore/readback. |
| Smart Hot Water/Solar: `write_dhw_control` | Explicit admin check when a user is present; exact enabled blueprint, source entry, owner, method and role. Starts additionally recheck configured mode and applicable approval/readiness. | Existing lock and hold preparation before the HA call; HA response is not device readback. |
| Efficiency Safety/HA: `release_control` | Explicit admin check when a user is present; selected coordinator plus optional automation/entity filter. | Reports released/failed/held; failures or ambiguity can leave a hold unresolved. |
| Efficiency Control/HA: `approve_advice`, `dismiss_advice` | Explicit admin check when a user is present; selected entry and existing advice ID. [Mobile notification listener][mobile] is a separate advice event path keyed to the existing advice ID and its lifetime; it does not call the public service wrapper. | Approval may trigger the legacy automation; its later checks still apply. Approval, dismissal and notification do not confirm a write. |
| Efficiency Control/HA: `set_blueprint_active` | Selected coordinator and known automation. An optional confirmed conflict list, when supplied, limits which conflicts may be turned off. The handler does not itself call the explicit admin-if-user wrapper used by release and approval. This describes the source check, not an unrestricted grant. | Calls HA automation on/off. Scripts remain on demand. Disabling an automation does not prove its holds cleared or transfer ownership. |
| Planner DHW button/HA: request or cancel boost | Existing manual admin service wrapper and selected entry/request. | Queues or cancels an intention; later equipment action uses guarded DHW. |
| Planner Blueprint WebSocket | [Admin-only exact entry and registered cycle sensor][planner-ws]; selects one existing automation or one supported blueprint. | Returns existing metadata or an editor draft. Does not install, edit or enable an automation. |
| Bundled YAML/legacy HA: `report_action` | Selected coordinator plus reported automation, blueprint, role/action and target. The handler does not call the explicit admin-if-user wrapper. | Records advice, accounting and holds. A reported action is not canonical ownership or independent equipment confirmation. |
| Notification forwarding | [Configured notification service][notify] and coordinator dispatch; not a control intent or extra actuator role. | Notification delivery and user action are not readback. |

### Lifecycle and manual change

The [per-entry tracker setup][watch] subscribes to held/discovered targets,
the 60-second checks, and HA stop. [Periodic restoration][hold-lifecycle]
checks stale source evidence and due, disabled or removed holds. The
[due check][restore-due] applies a 180-second missing-owner reload grace.
Orderly HA stop requests release. [Ordinary unload][entry-lifecycle]
detaches the tracker and saves its own per-entry state; unload alone is
not unconditional release. Entry removal [reopens its exact legacy
control Store][removed-release] and attempts restoration before deleting
that entry's SQLite database. An unreadable Store gives no restore target.
Abrupt process loss is not evidence that the stop callback ran.

An [authenticated exact-addressed call][observers] can retire an owned
legacy hold even at the same value; DHW records the applicable manual
cooldown. Non-user changed-state attribution is partial. Indirect area or
device targets, renamed/sibling aliases, other automations, the cloud app
and a device panel are not a universal observable ownership signal.
Absence of such events cannot authorize native writes or restore.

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

[base]: https://github.com/elRadix/daikin_cycle_ml/tree/3bb129ebde0a045540dd513f07c8ccc8eebc9414
[automations]: https://github.com/elRadix/daikin_cycle_ml/tree/3bb129ebde0a045540dd513f07c8ccc8eebc9414/blueprints/automation/daikin_cycle_ml
[curve]: https://github.com/elRadix/daikin_cycle_ml/blob/3bb129ebde0a045540dd513f07c8ccc8eebc9414/blueprints/script/daikin_cycle_ml/p1p2_curve_sync.yaml
[card]: https://github.com/elRadix/daikin_cycle_ml/blob/3bb129ebde0a045540dd513f07c8ccc8eebc9414/custom_components/daikin_cycle_ml/frontend/daikin-efficiency-card.js#L397-L406
[dhw-service]: https://github.com/elRadix/daikin_cycle_ml/blob/3bb129ebde0a045540dd513f07c8ccc8eebc9414/custom_components/daikin_cycle_ml/control.py#L749-L847
[dhw-actuator]: https://github.com/elRadix/daikin_cycle_ml/blob/3bb129ebde0a045540dd513f07c8ccc8eebc9414/custom_components/daikin_cycle_ml/dhw_actuator.py
[release]: https://github.com/elRadix/daikin_cycle_ml/blob/3bb129ebde0a045540dd513f07c8ccc8eebc9414/custom_components/daikin_cycle_ml/control.py#L349-L420
[undo]: https://github.com/elRadix/daikin_cycle_ml/blob/3bb129ebde0a045540dd513f07c8ccc8eebc9414/custom_components/daikin_cycle_ml/engine/control_hold.py#L154-L188
[draft]: https://github.com/elRadix/daikin_cycle_ml/blob/3bb129ebde0a045540dd513f07c8ccc8eebc9414/custom_components/daikin_cycle_ml/planner_automation.py#L215-L259
[services]: https://github.com/elRadix/daikin_cycle_ml/blob/3bb129ebde0a045540dd513f07c8ccc8eebc9414/custom_components/daikin_cycle_ml/services.yaml
[binding]: https://github.com/elRadix/daikin_cycle_ml/blob/3bb129ebde0a045540dd513f07c8ccc8eebc9414/custom_components/daikin_cycle_ml/blueprint_support.py
[p1p2-policy]: https://github.com/elRadix/daikin_cycle_ml/blob/3bb129ebde0a045540dd513f07c8ccc8eebc9414/custom_components/daikin_cycle_ml/engine/p1p2_writes.py
[power]: https://github.com/elRadix/daikin_cycle_ml/blob/3bb129ebde0a045540dd513f07c8ccc8eebc9414/custom_components/daikin_cycle_ml/espaltherma_power_limit.py
[observers]: https://github.com/elRadix/daikin_cycle_ml/blob/3bb129ebde0a045540dd513f07c8ccc8eebc9414/custom_components/daikin_cycle_ml/control.py#L549-L600
[p1p2]: https://github.com/elRadix/daikin_cycle_ml/issues/1072
[esp]: https://github.com/elRadix/daikin_cycle_ml/issues/1074
[shared]: https://github.com/elRadix/daikin_cycle_ml/issues/646
[nc0]: https://github.com/elRadix/daikin_cycle_ml/issues/1087
[nc1]: https://github.com/elRadix/daikin_cycle_ml/issues/1086

[compare]: https://github.com/elRadix/daikin_cycle_ml/compare/9e589244f361539db1e93ba317e93fbc4978d0b6...3bb129ebde0a045540dd513f07c8ccc8eebc9414
[parity]: https://github.com/elRadix/daikin_cycle_ml/issues/1087#issuecomment-7764750386
[handlers]: https://github.com/elRadix/daikin_cycle_ml/blob/3bb129ebde0a045540dd513f07c8ccc8eebc9414/custom_components/daikin_cycle_ml/control.py#L1277-L1405
[instances]: https://github.com/elRadix/daikin_cycle_ml/blob/3bb129ebde0a045540dd513f07c8ccc8eebc9414/custom_components/daikin_cycle_ml/control.py#L174-L292
[mobile]: https://github.com/elRadix/daikin_cycle_ml/blob/3bb129ebde0a045540dd513f07c8ccc8eebc9414/custom_components/daikin_cycle_ml/advice_ask.py#L142-L156
[hold-lifecycle]: https://github.com/elRadix/daikin_cycle_ml/blob/3bb129ebde0a045540dd513f07c8ccc8eebc9414/custom_components/daikin_cycle_ml/control.py#L1129-L1150
[entry-lifecycle]: https://github.com/elRadix/daikin_cycle_ml/blob/3bb129ebde0a045540dd513f07c8ccc8eebc9414/custom_components/daikin_cycle_ml/__init__.py#L461-L536
[removed-release]: https://github.com/elRadix/daikin_cycle_ml/blob/3bb129ebde0a045540dd513f07c8ccc8eebc9414/custom_components/daikin_cycle_ml/control.py#L1371-L1382
[watch]: https://github.com/elRadix/daikin_cycle_ml/blob/3bb129ebde0a045540dd513f07c8ccc8eebc9414/custom_components/daikin_cycle_ml/control.py#L445-L478
[restore-due]: https://github.com/elRadix/daikin_cycle_ml/blob/3bb129ebde0a045540dd513f07c8ccc8eebc9414/custom_components/daikin_cycle_ml/control.py#L1038-L1072
[planner-ws]: https://github.com/elRadix/daikin_cycle_ml/blob/3bb129ebde0a045540dd513f07c8ccc8eebc9414/custom_components/daikin_cycle_ml/planner_automation.py#L254-L281
[tuning]: https://github.com/elRadix/daikin_cycle_ml/blob/3bb129ebde0a045540dd513f07c8ccc8eebc9414/custom_components/daikin_cycle_ml/control.py#L987-L1024
[notify]: https://github.com/elRadix/daikin_cycle_ml/blob/3bb129ebde0a045540dd513f07c8ccc8eebc9414/custom_components/daikin_cycle_ml/blueprint_support.py#L516-L544
[stable-routes]: https://github.com/elRadix/daikin_cycle_ml/tree/d36e775af4872642d2f15f48c7821a125931a038/blueprints
[beta3-routes]: https://github.com/elRadix/daikin_cycle_ml/tree/3cb4beed137014c3d10d556c94ccd2ff69c4d601/blueprints
[trim-old]: https://github.com/elRadix/daikin_cycle_ml/blob/d36e775af4872642d2f15f48c7821a125931a038/blueprints/automation/daikin_cycle_ml/damped_lwt_comfort_trim.yaml#L315-L340
[mild-refresh-old]: https://github.com/elRadix/daikin_cycle_ml/blob/d36e775af4872642d2f15f48c7821a125931a038/blueprints/automation/daikin_cycle_ml/mild_weather_turnover_guard.yaml#L351-L358
[mild-refresh-beta3]: https://github.com/elRadix/daikin_cycle_ml/blob/3cb4beed137014c3d10d556c94ccd2ff69c4d601/blueprints/automation/daikin_cycle_ml/mild_weather_turnover_guard.yaml#L390-L397
[mild-new]: https://github.com/elRadix/daikin_cycle_ml/blob/3bb129ebde0a045540dd513f07c8ccc8eebc9414/blueprints/automation/daikin_cycle_ml/mild_weather_turnover_guard.yaml#L267-L321
[room-old]: https://github.com/elRadix/daikin_cycle_ml/blob/d36e775af4872642d2f15f48c7821a125931a038/blueprints/automation/daikin_cycle_ml/room_temp_climate_start_stop.yaml#L228-L249
[learn-old]: https://github.com/elRadix/daikin_cycle_ml/blob/d36e775af4872642d2f15f48c7821a125931a038/blueprints/automation/daikin_cycle_ml/learning_phase_guard.yaml
[learn-new]: https://github.com/elRadix/daikin_cycle_ml/blob/3bb129ebde0a045540dd513f07c8ccc8eebc9414/blueprints/automation/daikin_cycle_ml/learning_phase_guard.yaml#L113-L145
[curve-old]: https://github.com/elRadix/daikin_cycle_ml/blob/d36e775af4872642d2f15f48c7821a125931a038/blueprints/script/daikin_cycle_ml/p1p2_curve_sync.yaml
[curve-new]: https://github.com/elRadix/daikin_cycle_ml/blob/3bb129ebde0a045540dd513f07c8ccc8eebc9414/blueprints/script/daikin_cycle_ml/p1p2_curve_sync.yaml#L171-L227
[cheap-beta3]: https://github.com/elRadix/daikin_cycle_ml/blob/3cb4beed137014c3d10d556c94ccd2ff69c4d601/blueprints/automation/daikin_cycle_ml/cheap_hours_preheat.yaml#L233-L258
[cheap-new]: https://github.com/elRadix/daikin_cycle_ml/blob/3bb129ebde0a045540dd513f07c8ccc8eebc9414/blueprints/automation/daikin_cycle_ml/cheap_hours_preheat.yaml#L234-L260
[smart-beta3]: https://github.com/elRadix/daikin_cycle_ml/blob/3cb4beed137014c3d10d556c94ccd2ff69c4d601/blueprints/automation/daikin_cycle_ml/smart_hot_water.yaml#L329-L382
[solar-beta3]: https://github.com/elRadix/daikin_cycle_ml/blob/3cb4beed137014c3d10d556c94ccd2ff69c4d601/blueprints/automation/daikin_cycle_ml/solar_boost.yaml#L267-L288
[solar-new]: https://github.com/elRadix/daikin_cycle_ml/blob/3bb129ebde0a045540dd513f07c8ccc8eebc9414/blueprints/automation/daikin_cycle_ml/solar_boost.yaml#L267-L294
[beta1]: https://github.com/elRadix/daikin_cycle_ml/tree/3b2beb6cc9382d9e791e22f9d4f4f38dfaf1ea64/blueprints
[beta2]: https://github.com/elRadix/daikin_cycle_ml/tree/ab5f2bbcce28f648056e507d4f6c6a889392bce0/blueprints
[smart-beta1]: https://github.com/elRadix/daikin_cycle_ml/blob/3b2beb6cc9382d9e791e22f9d4f4f38dfaf1ea64/blueprints/automation/daikin_cycle_ml/smart_hot_water.yaml#L190-L310
[solar-beta1]: https://github.com/elRadix/daikin_cycle_ml/blob/3b2beb6cc9382d9e791e22f9d4f4f38dfaf1ea64/blueprints/automation/daikin_cycle_ml/solar_boost.yaml#L280-L410
[smart-beta2]: https://github.com/elRadix/daikin_cycle_ml/blob/ab5f2bbcce28f648056e507d4f6c6a889392bce0/blueprints/automation/daikin_cycle_ml/smart_hot_water.yaml#L260-L492
[solar-beta2]: https://github.com/elRadix/daikin_cycle_ml/blob/ab5f2bbcce28f648056e507d4f6c6a889392bce0/blueprints/automation/daikin_cycle_ml/solar_boost.yaml#L280-L412
[cheap-beta1]: https://github.com/elRadix/daikin_cycle_ml/blob/3b2beb6cc9382d9e791e22f9d4f4f38dfaf1ea64/blueprints/automation/daikin_cycle_ml/cheap_hours_preheat.yaml
[cheap-beta2]: https://github.com/elRadix/daikin_cycle_ml/blob/ab5f2bbcce28f648056e507d4f6c6a889392bce0/blueprints/automation/daikin_cycle_ml/cheap_hours_preheat.yaml
