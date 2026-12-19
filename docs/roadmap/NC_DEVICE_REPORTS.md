# Independent device reports for Native Control

Part of [#1086](https://github.com/elRadix/daikin_cycle_ml/issues/1086).

The Native Control backend accepts signed measurements from a trusted
installation gateway. The gateway must have an independent receive path.
A signature identifies the enrolled reporter. It cannot prove how the
reporter obtained a measurement. Stock firmware and Home Assistant (HA)
entities do not supply this signature. No signing key, gateway, physical
qualification or permission to edit automation storage ships with DCM.

| Backend | Source | Required evidence |
| --- | --- | --- |
| P1/P2 | `bus_receive` | Fresh bus response from the paired device, separate from the transmitted command. Preserve the bridge budget. |
| ESPAltherma v2 | `ram_readback` | Fresh working-memory target from the paired v2 unit in °C. Require the reviewed RAM-only mapping. |
| Onecta | `gateway_poll` | Fresh device poll of the paired management point, excluding cached values and optimistic updates. |

These reports supplement the existing device, sensor, protection,
ownership and readiness checks. Off and Advise never write. Ask still
requires its normal decision. Act can verify the first authorized change
without a separate test write. A receipt only acknowledges intake.
Check Planner & Control for the actual decision and recovery state.

## Connect a gateway

[Check route compatibility and the private qualification record](NC_CAPABILITY_MATRIX.md) before pairing.

On a fresh installation, first save **Automatic** in the [function profile](../CONTROL.md#automatic-control-by-function).
This enables discovery while execution is still off. The learning guard
uses the DCM cycle signal and has no external endpoint.

| Function | `feature` identifier |
| --- | --- |
| Comfort Trim | `damped_lwt_comfort_trim` |
| Room start/stop | `room_temp_climate_start_stop` |
| Mild-weather guard | `mild_weather_turnover_guard` |
| Smart hot water | `smart_hot_water` |
| Solar boost | `solar_boost` |
| Cheap-hours preheat | `cheap_hours_preheat` |
| Curve sync | `p1p2_curve_sync` |

1. On the trusted gateway, isolate each physical input and protect its
   Ed25519 signing key. Keep the key outside HA. Verify the input can
   distinguish live responses from cached, retained or echoed values.
   Use synchronized clocks. Do not feed HA states to the signer.
2. On a dedicated, authenticated HA administrator WebSocket, send a
   request with `type` set to `daikin_cycle_ml/native_device`, a unique
   integer `id`, the DCM `entry_id` and the identifier above in `feature`.
   Use `damped_lwt_comfort_trim` for Comfort Trim. The backend must
   already have discovered an explicit Ask or Act route. For a supervised
   trial, use Review with the paired feedback sensor before discovery. The result
   contains `scope`, the current load `generation` and the oldest bound
   sensor report time `observed`. It omits measurement values.
3. Independently review and pin the exact returned scope on the gateway
   and in the local HA configuration directory. Check the native or linked
   instance, entry, mode, backend, source, role, targets, sensor order
   and physical pairing. The binding includes registry identities.
   Recheck after remapping or changing the profile. Never auto-enroll
   a different scope returned by the relay.
4. Provision `daikin_cycle_ml_field.json` as a locally controlled JSON
   object keyed by the exact `scope.binding`. Use atomic replacement.
   Each record contains the fields below. The relay cannot set them.
5. Connect the gateway's trusted receive callback to
   [Reporter](../../scripts/native_device_reporter.py). Pass the
   authenticated dedicated socket, pinned scope and signer to
   `Reporter(socket, scope, signer)`. Call `await reporter.publish(event)`
   for each new independent device observation after the corresponding
   feedback arrives. The socket must support async `send_json` and
   `receive_json`. The signer must implement Ed25519 `sign(bytes)`.
   Set `first_id` above prior request IDs on that socket. On error
   discard the event and investigate the channel before resuming.
   Never change its timestamp or retry an old value as new evidence.

| Local record field | Meaning |
| --- | --- |
| `scope`, `public_key` | Reviewed scope object and hex-encoded raw 32-byte public key |
| `expires`, `reserve` | Absolute UTC Unix deadline in seconds and integer ceiling on available write capacity |
| `continuity`, `independent` | Existing permission and independent receive path verified on this installation |
| `local_restore`, `rollout` | Local restoration proved and this rollout authorized |
| `ram_only`, `split_hybrid` | Optional installation facts, false by default. RAM-only is mandatory for v2. |
| `retirement` | Optional reviewed removal permission, false by default. Also requires a separate configuration owner. |

The four required permission flags must be literal JSON true. Do not
set any flag based on fixture results. No public key in a packet, UI
setting or HA entity can substitute for local provisioning.

## Measurement contract

A gateway event contains the following fields. Supply the actual device
measurement time even if HA receives its feedback later.

| Event field | Meaning |
| --- | --- |
| `binding`, `source` | Pinned installation binding and physical receive path shown above |
| `sequence`, `measured` | Strictly increasing positive integer per feature and increasing UTC Unix seconds, at most 120 seconds old |
| `cached` | Must be false. Exclude retained messages and command acknowledgements upstream. |
| `rows` | One pair per target in scope order. Use `["K", 0.5]` for offsets, `["°C", 51]` for absolute targets, or `["state", value]` for modes and schedule objects. |
| `boost_limit_c` | For EMHASS Smart Hot Water Extra on P1/P2 and Onecta only. Signed numeric device-enforced boost ceiling in °C. Omit if unknown to block new boosts. |
| `exclusive`, `permitted`, `reserve` | Actual exclusive ownership, current permission and remaining integer write capacity |
| `disinfection_clear`, `settled` | Current protection and settling checks, false if unknown |
| `release`, `rollback` | Explicit release and recovery signals, normally false |
| `curve_request`, `last_sync` | Curve request string and last synchronization time in Unix seconds. Use an empty string and zero when inapplicable. |

For [EMHASS tank control](../EMHASS_BRIDGE.md#heat-the-tank-during-an-emhass-interval),
report one state pair. The P1/P2 `switch` route uses `["state", "off"]`
or `["state", "on"]` from the received bus value. The Onecta `performance`
route uses `["state", "heat_pump"]` or `["state", "performance"]` from a new
gateway poll. The normal Onecta state update after a write is optimistic.
Use only a measured, locally enforced maximum for the active boost program.
Never derive `boost_limit_c` from the requested plan, observed tank temperature
or a normal reheat target. Stock mode selection alone does not provide it.
A changed limit invalidates the previous request. Keep reporting the actual
mode if the limit becomes unknown so NCO can request a verified return.


The helper removes `binding` and `source` after comparison and adds
the complete discovery result as `channel`. It signs the byte prefix
`DCM-device-v1` followed by one zero byte and the exact UTF-8 JSON
packet. The second request adds `packet` as a string and `signature`
as 128 hexadecimal characters. Limit the packet to 32,768 characters.
Duplicate fields, a changed channel, a different key or a replay
cannot provide fresh evidence.

## Operational checks

- Confirm two distinct reports agree with the paired feedback at
  their respective observation times. Authorization ends at the
  earliest of the local deadline and the measurement and feedback
  freshness limits. A new load needs new reports.
- Provision before approving a supervised trial or selecting Comfort
  Trim Ask or Act. A provisioned trial requires signed readings alongside
  the operator's measurements at approval, adjustment and return.
  A release or rollback signal blocks a new adjustment. In Act, release
  requests a return to baseline and keeps the mandate. Rollback stops
  the mandate. Ask still requires separate return approval. Neither
  signal grants permission to write. Reserve two writes to adjust and
  one to return. Final confirmation consumes no additional write.
- For unattended operation, provision before enrollment. The requirement
  is saved with the mandate. Existing mandates retain their prior
  commissioning method. End them normally before switching methods.
  A signed mandate requires current evidence for both adjustment
  and return. A pre-command sample cannot confirm either effect.
- A changed or removed pin invalidates active samples on the next
  native scan or relay request. Use the normal stop and verified
  handback before planned key changes. If evidence disappears while
  equipment is adjusted, inspect the device and use the site's local
  recovery procedure. Never assume a blocked write restored anything.
- For managed retirement, the installation backend must separately
  register a trusted configuration owner under the exact binding in
  `runtime.live.field.owners` before reports arrive. Follow the
  [conditional removal and recovery contract](NC_FIELD_RECOVERY.md).
  If the registration changes, DCM blocks use of the old owner's sample.
  The relay cannot register an owner. Stock HA has no such owner.
  No generic YAML editing or deletion is authorized.

## Field acceptance in Planner & Control

Open **Control → Control readiness** as an administrator. The panel shows
whether supervised or automatic Comfort Trim is available, and whether
recovery of an existing automation was verified for each linked connection.
It explains outstanding checks and groups unbound connections under **Other
connections**. The panel refreshes every 15 seconds while Control is open.
A failed request or expired evidence never shows as available. Evidence
for one connection cannot qualify another.

The panel reads the admin-only `field_status` action. It cannot grant
permission, change mode, trigger a test, simulate a fault or edit a
blueprint. It shows the outcome of independently authorized work. The
existing runtime still decides each action. No GO overrides Ask, stop,
protection, ownership, readiness or recovery checks.

### Collect evidence

1. After reviewing the physical installation and the gateway as above,
   add `field_since` to the exact local policy record. Use the UTC Unix
   start time of the field evaluation in seconds. Use a separate binding
   for each feature. Keep the end time in `expires`. Without a valid
   field window the panel remains NO-GO. Changes to the policy invalidate
   the current reports and reset eligibility for prior Comfort Trim cycles.
2. Run the independent gateway during the authorized tests. Existing
   signed device packets automatically supply the device reading, source,
   receipt time and write reserve. DCM checks the live binding, operating
   limits, readiness, protections, feedback and capacity to return.
3. For each incident, connect the independent observer to
   `reporter.observe_incident(binding, kind, measured)` at onset. At a
   later observation call the same method with `resolved=True` and
   `safe=True` only when the outcome below has been verified. A failed
   or new incident withdraws that result. The next measurement includes
   the successful observations in the signed `drills` map. Its values are
   UTC Unix completion times, never booleans. A gateway implementing the
   wire protocol directly must send the current set on each report.
   After a reporter restart, recover the evidence from the trusted
   installation log or repeat the checks. Do not copy fixture results.

| Incident | Independently observed outcome |
| --- | --- |
| `override` | Native control yielded to a manual change with no blind overwrite. |
| `stale` | A visible reading aged beyond 120 seconds. New adjustments stayed blocked until fresh independent evidence returned. |
| `outage` | Loss of communication blocked further adjustment and recovery reconciled the actual value. |
| `restart` | An HA restart preserved obligations and no command was repeated. |
| `stop` | Stop prevented another adjustment and the device and original owner were reconciled. |
| `edit_refused` | The trusted configuration owner rejected an edit against a changed revision after handback and preserved the change. |

These observations require instrumentation at the gateway or configuration
owner. DCM cannot infer a safe outcome from silence or verify physical
wiring from a signature. Do not interrupt a running appliance to populate
the panel.

### How the decisions are calculated

- **Supervised** requires a current signed pair and the live Comfort Trim
  checks above. A pending command or recovery blocks a new trial.
- **Autonomous** also requires Act, two completed signed Act cycles and
  the five equipment incident outcomes in the field window. DCM records
  the baseline, requested value, independently confirmed return, time,
  unit and journal revision when the return is reconciled. The private
  installation database retains at most ten returns. Ask and operator-led
  trials cannot count as unattended cycles. The card displays the latest
  two returns. Missing reports after reload block GO until fresh evidence
  arrives.
- **Managed removal** covers the listed managed function instances on
  that backend. Each requires current retirement authority, the same
  registered owner, a validated archive, no unresolved references,
  conditional edit refusal evidence and a matching journal sequence
  through removal, disabled recreation and verified handback. The
  assessment is retrospective. It does not initiate a first removal.
  Unmanaged or undiscovered originals and shared blueprint files are
  outside the decision. Stock HA without a configuration owner stays NO-GO.

## Release decision

| Operation | Isolated HA and simulated reports | Physical installation |
| --- | --- | --- |
| Supervised adjustment | GO | Conditional GO after pairing, independent monitoring and local recovery checks |
| Unattended operation | GO | NO-GO until actual adjustment, readback, failure handling and restoration are verified per route |
| Automatic removal | GO with a simulated managed owner | NO-GO until exclusive edit rights, disabled recreation and verified handback are proved for the original |

Run `bash scripts/check-nc-hardware.sh` for offline replay. The
[transport tests](../../tests/test_1086_device_reports.py) use ephemeral
test keys, simulated device reports and isolated HA services. They do
not contact an appliance or modify an installed automation.

## Acceptance checklist for each installation

Record the beta commit, HA version, gateway and firmware versions, route,
operator and observation times in a private installation log. Keep keys,
raw packets and device identifiers out of public issues.

- [ ] Before supervised testing, verify the scope, limits, independent
  feedback, local recovery and agreement to the bounded adjustment.
  Confirm the actual device baseline and available return budget.
- [ ] In supervision, record the proposed value, actual change and restored
  baseline. Compare device observations with the signed reports. Check
  that stale or missing reports leave the operation pending.
- [ ] Before unattended use, verify repeated cycles, manual override,
  communication loss, stop, restart and return on that route. Resolve
  every outstanding command and verify a single active writer.
- [ ] Before retirement, verify the configuration owner's exclusive rights,
  exact archive, absence of references, edit refusal and recreation in
  the disabled state with the same identity. Demonstrate handback and
  sibling preservation. Keep the original when any check is unresolved.

The [isolated HA tests](../../tests/test_1086_nc_runtime.py) use a temporary
configuration owner for Comfort Trim. They exercise the transfer contract
separately from gateway enrollment. A signed report alone cannot authorize
deletion. The shared blueprint file stays in place.

## Reproduce the nine simulated checks

The HA native control job runs on Home Assistant 2026.12.2 with Python 3.14.
Onecta 6.2.4 requires at least HA 2026.12.0. The job checks the following
upstream revisions before it runs control commands in an isolated HA instance.

| Backend | Executed upstream code | Simulated boundary |
| --- | --- | --- |
| [P1P2MQTT v0.9.58rc34](https://github.com/Arnold-n/P1P2MQTT/tree/56fa520da628e480125ab091a955b59ac53c95c3) | Daikin E heating deviation command template in HA, compiled sign/magnitude decoder and DHW switch payload definitions | MQTT transport, bus and hydro unit |
| [ESPAltherma v2.0.0-beta.42](https://github.com/raomin/ESPAltherma/tree/8370a461fb41dc92ab72918554c180c334b0de25) | Compiled CurveControl, RAM-only limits and writes on profile 18002904 | Upstream FakeUnit, two RAM points read separately from the request |
| [Onecta 6.2.4](https://github.com/jwillemsen/daikin_onecta/tree/dc31c53823226a28fa588366d0af4187f7c32e50) | DaikinSetpointNumber, DaikinWaterTank and daikin-onecta 0.7.11 typed PATCH and GET | In-memory HTTP resource based on the Altherma fixture |

For a local run, use a fresh Python environment with g++ and uv. Set
`NCO_UPSTREAM` to a directory containing clean checkouts named `P1P2MQTT`,
`ESPAltherma` and `daikin_onecta` at the revisions above. Run from the
DCM repository root with a new output filename.

    uv pip install --override tests/ha-native-overrides.txt pytest-homeassistant-custom-component==0.13.375 daikin-onecta==0.7.11 aiosqlite hypothesis
    python -m tests.run_ha_native_matrix nco-simulation.json

The overrides align the test plugin with HA and its SQLAlchemy version.
The runner supplies an import shim for the plugin's unused logger fixture.
The suite loads DCM and its blueprint, isolates the legacy timer, supplies
paired entities and readiness, and routes HA service calls to device doubles.
It observes two adjustment and return cycles per backend, an integration
reload while enrolled, unavailable feedback, a manual change and Stop.
The restart check covers a config entry reload within HA. A full host
restart still needs installation testing.

The removal checks exercise the managed configuration protocol separately
on one simulated original per backend. They verify removal, disabled
recreation, handback and refusal of a stale revision. The test owner has
no access to the user's automation storage.

The CI artifact `nco-simulation.json` contains the nine decisions, source
revisions, verified returns and incident evidence. Times come from a test
clock. The reporter derives drills from incident callbacks and rejects
injected drill maps. The artifact cannot be imported as field evidence.

## Multiple installations

For a field policy containing more than one DCM entry, add a local
`pump_id` string alongside `scope` on every pin. Use the same stable,
opaque identifier for every route of one physical pump, including alternate
bridges. Confirm it against the installation inventory. Do not use the model,
a display name or a command value. No identifier grants write permission.

A shared ID across entries, reused target or feedback entity, or multiple
writer backends in one entry blocks the affected routes. Missing identity
in a multi-entry policy leaves ownership uncertain. Resolve conflicts while
the equipment is under local control. Restore the original verified binding
and obtain fresh reports before reconciling pending changes. Do not remove
a journal or switch writers during recovery. Monitoring stays available.

## Field inventory

Pair each main-zone function separately. For a model-specific test, add
the same `equipment` object to the local route policy and the independently
observed signed packet. It contains exactly three nonempty strings of up
to 96 characters. Use `model` for the installed pairing, `firmware` for
the observed revision and `zone` set to `main`. Do not send serial numbers.
The gateway must read the device inventory independently. Copying expected
values from the policy cannot establish physical identity.

If either side supplies inventory, both must match. Upgrade both ends
with control stopped. A mismatch withdraws the previous observation.
Changing the pin starts a new evidence series. Existing reporters without
inventory can still report readings. Their results cannot establish
model-specific support.

The admin-only `field_status` response includes `backends[backend].trials`
for signed function routes. A count requires the same policy, function,
mode and binding, every requested step confirmed and the final baseline
restored. An interrupted curve can be returned safely without qualifying
a full curve cycle. Older records without completeness and mode evidence
do not count. A pending transfer or stale observation withholds the count.
Review signed observations locally. Do not publish packets or identifiers.

Record the stale-reading incident separately from an outage. Confirm
that visible but expired data blocks adjustment and that fresh readings
restore monitoring safely. Never deliberately interrupt a live appliance.
The check observes gateway events and reads the journal. It does not
send a test command, provoke a fault or grant permission.
