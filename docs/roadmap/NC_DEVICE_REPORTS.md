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

Some connections need no signed report, because a second controller reads the
result from the heat pump: [heating on/off and the Onecta heating offset](../CONTROL.md).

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
| `boost_limit_c` | For Smart Hot Water Extra and Learned on P1/P2 and Onecta only. Signed numeric device-enforced boost ceiling in °C. The native Extra planner requires an exact match to the independently observed ceiling, a current verified schedule and known setpoint/capacity; EMHASS remains optional. Omit if unknown to block new boosts. |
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

## P1/P2 receive-path preflight

For E-series P1P2MQTT 0.9.58rc34, first query the bridge output mode and
filter using the upstream read-only `J` and `S` commands. Output mode bit
`0x0001` enables CRC-checked raw receive packets, `0x0002` retains decoded
parameters, and `0x0004` enables bridge pseudo-packets. A bridge with
mode `0x0002` and filter `1` sends decoded changed values only; unchanged
feedback and budget entities can become stale even while the bus is live.

Do not change settings blindly. With installation owner approval, record the
old mode, enable only the needed receive and pseudo-packet bits while keeping
existing outputs, measure message rates and health, and restore the old
mode if unhealthy. Do not write heat-pump parameters, persist bridge settings
or restart for preflight. Filter `0` requests unfiltered decoded output and
can produce substantially more MQTT traffic; do not enable it as a shortcut.
It does not guarantee every decoded entity receives a periodic report.
In a bounded field preflight the unchanged budget arrived as a new,
non-retained MQTT message without changing the HA entity's `last_reported`,
and the decoded deviation did not receive a new message in the test window.
The original mode and filter were restored. HA MQTT suppresses entity state
writes when tracked attributes have not changed unless an entity supports
and enables `force_update`. Merely enabling unfiltered output or examining
an unchanged state cannot prove fresh independent feedback. Never rewrite
the stock discovery configuration or manufacture an entity update to make
the freshness gate pass.

Use [p1p2_preflight.py](../../scripts/p1p2_preflight.py) on a separate host
with a broker ACL restricted to subscribing to the exact bridge receive
topic. Feed JSON lines with `topic`, `payload`, `retain`, `dup`, and an
independently recorded timezone-aware ISO-8601 `received_at` timestamp:

    python scripts/p1p2_preflight.py --topic P1P2/R/P1P2MQTT/bridge0 --bridge-timezone Europe/Brussels < capture.jsonl

Use the actual reviewed bridge timezone and identifier; the example is not
an installation template. The tool recognizes the timestamp format of the
pinned firmware, including the space after `R` observed on version
0.9.58rc34, rejects corrupt packets, retained deliveries, stale/future
clock data and ambiguous daylight-saving wall times, and separates received
main-zone heating-deviation observations from bridge budget pseudo-packets.
Unsynchronized bridge clocks and console captures remain unverified. A
recent candidate is not proof of broker isolation or a physical route.

This preflight does not create HA entities, enroll a reporter, sign reports,
change bridge output, write settings, or lower the existing freshness gate.
In particular, raw packet output alone does not refresh the stock decoded
HA feedback and budget entities under filter `1`. A safe end-to-end solution
must obtain real recurring decoded feedback (or a separately reviewed
independent observation path with equivalent freshness), not republish
cached values as new measurements. Actual equipment review, local scope pin,
verified operating permissions, and the existing signed report workflow are
still required before any Ask/Act command is eligible.

### Reviewed raw receipt verifier in DCM

After the administrator confirms the exact main-zone P1/P2 offset pair, DCM
subscribes read-only to that bridge's canonical raw receive topic. It does
not change the bridge mode, filter, firmware or MQTT discovery. The bridge
clock must use the same local timezone as Home Assistant; an ambiguous or
nonexistent local timestamp is rejected. Enable raw receive and pseudo-packet
reporting only during an authorized deployment or supervised test.

For this reviewed route, the verifier requires both a CRC-valid received
heating-offset frame and a separate bridge write-budget frame within 30
seconds, using strictly newer embedded timestamps. Retained messages,
nonzero MQTT QoS, other topics, stale measurements, conflicting same-second
values and disconnected or replaced MQTT transports cannot refresh the route.
It also requires the actual decoded sensor, actuator setpoint and budget to
agree numerically and rejects user/automation-originated or restored feedback.
Repeated unchanged raw readings do not modify any Home Assistant entity.

The external gateway independently subscribes and signs the report. DCM checks
the signed offset measurement timestamp and write budget against its own raw
receipt before accepting the report. Receipt mismatch does not give the
gateway permission; it waits for a new matching measurement, never retries a
signed packet of uncertain delivery. The reviewed route requires two distinct
matching signed reports and existing device/ownership, authority, reserve,
protection, readback and recovery checks. A post-command transition of the
actual HA feedback entity and subsequent independent repeated readings remain
necessary. No alternative route inherits a previous mandate.

The raw verifier currently covers main-zone heating offset for Comfort Trim,
Solar Boost and Cheap Hours Pre-heat only. Seeing other P1/P2 parameters is
not qualification for room, cooling, field settings, quiet or DHW writes.

Alternatively, the optional `paho-mqtt>=2` TLS capture subscribes directly
for a bounded period, requiring a dedicated read-only broker principal.
Set `P1P2_MQTT_USERNAME` and `P1P2_MQTT_PASSWORD` in the gateway's private
environment rather than on the command line. Supply the actual broker host
and CA bundle if not in system trust:

    python scripts/p1p2_preflight.py --broker mqtt.example.invalid --topic P1P2/R/P1P2MQTT/bridge0 --bridge-timezone Europe/Brussels --seconds 30

No raw packet contents, values, secrets or topic identifiers appear in the
summary. Transport health and recent observations are reported separately;
a healthy capture does not qualify a device or authorize control. A failed
connection, refused subscription, disconnect, or absence of received bus
frames returns a nonzero exit status.

### Operation-specific P1/P2 evidence

The E-series descriptor does not imply that every entity is writable on
all equipment. The main-zone weather-dependent heating deviation has
produced a changed-value received feedback and a matching actual LWT
change in an operator-authorized full-electric field test. It consumed
one bridge write-budget unit. This is evidence for that offset operation,
not autonomous qualification or a blanket capability grant.

The passive parser also reports *candidate* observations separately for:

- controller heating request, room on/off flag and room target; the latter
  two cannot qualify a room-control operation on an LWT-controlled unit;
- global Altherma enable, never a substitute for a space-only control;
- quiet-active state, which does not establish a requested selector or a
  supported quiet-mode write on a full-electric model;
- DHW boost flag, independent of DHW demand, and the controller requested
  DHW temperature; and
- the indoor unit's separately received DHW target response, mapped by
  stock discovery as `S1_DHW_Setpoint_1` (`400010`, payload bytes 4–5)
  rather than the controller request (`000010`). Packet `400013` is
  system settings/flow and must not be used as DHW target evidence.

The DHW target route needs a dedicated bounded, budget-accounted and
verified-return contract. Do not treat a P1/P2 temperature write as an
ESPAltherma RAM-only change. The boost route requires its own mode
readback, device-enforced limit and disinfection protections. A quiet
selector or field-setting readout is not evidence that the underlying
write works. No changes to these control permissions follow from the
passive parser.

### Independent main-zone offset relay adapter

The optional [p1p2_gateway.py](../../scripts/p1p2_gateway.py) connects a
live, exact-topic TLS MQTT subscription to `Reporter` for the reviewed
heating-offset scope of Comfort Trim, Solar Boost or Cheap-hours Preheat.
The local integrator must supply a dedicated authenticated HA socket,
a reviewed scope, protected signing key, and an independent callback
returning current `AuthorityEvidence` for the exact binding. Unknown or
stale authority, budget or device measurement blocks reporting. That
callback must establish real current exclusivity, permission, protection
and settling; it must not use constant approval flags or HA optimistic
command echoes. The provider may be absent until field qualification.

The adapter preserves the firmware's actual receive timestamp and only
uses CRC-valid live receive packets. It signs positive or negative
locally established authority facts without changing them. Separate
bridge pseudo-packets supply the budget, not the offset. A fresh same-value
report requires a new device timestamp; a replay, retained packet or
ambiguous same-second budget cannot refresh the observation. A disconnect,
queue overflow or rejected relay packet stops the subscription or report
path; reconnect requires a newly measured budget. The existing HA relay's
strict independent-report expiry and readback/pairing checks remain intact.
No device command, MQTT publish, bridge configuration, pin provisioning,
DHW or global-power route or permission bypass is introduced.

Run the provisioned adapter as a separate process with the optional service
launcher. The site module's named factory must return an async context manager
that yields an `OffsetGateway` built with a locally reviewed scope, a real
independent authority callback, and a `Reporter` with an authenticated HA
connection and protected Ed25519 key. Close that connection on exit. The
service enforces verified MQTT TLS, requires a dedicated broker principal in
its private environment, and stops on transport failure; it cannot provision
broker ACLs or create the independent authority. Verify the principal's
read-only ACL at the broker before starting. The launcher never substitutes
constant permission flags or a simulation for the site factory.

    python -m scripts.p1p2_gateway_service --provider my_site.authority:gateway --broker mqtt.example.invalid

The module and broker above are placeholders; the operator must provision the
actual local provider and private environment first. Pass `--ca-file` for a
private CA bundle. Neither a service start nor the command is commissioning.

This component is not a turnkey safety authority or a commissioning result.
In particular, the stock HA offset and budget sensors must still receive
fresh genuine updates. Do not feed stale cached values into the relay or
weaken the existing HA freshness requirement. Before a live installation,
verify the exact bridge/topic and receive-path isolation, and establish the
trusted local authority and HA feedback path. The current software tests
use a synthetic broker and keys, not equipment or real authorization.

### Local gateway provisioning for a reviewed main-zone offset

The bundled provider `scripts.p1p2_site:gateway` is an alternative to writing
a site factory. It requires an **independent local safety supervisor**.
The MQTT bridge alone cannot establish exclusivity, permission, protection
or verified return. Without that supervisor leave the relay disabled.
No part of this procedure creates field evidence.

1. On a dedicated Unix gateway install Python 3.13, aiohttp, cryptography
   and paho-mqtt 2. Use a private directory owned by the service account.
   Generate a separate Ed25519 key there, keeping its 32 raw private bytes
   and the HA token in separate owner-only files. Pin only the public key
   and reviewed scope in HA as described above. Keep the supervisor's
   signing key separate from both HA and the gateway.
2. Set `P1P2_SITE` to an owner-only JSON file. Provide the exact `scope`,
   gateway `public_key` and distinct `authority_key` (raw public keys in hex),
   `key_file`, `token_file`, `authority_socket` (absolute local paths),
   verified `websocket` (wss with path /api/websocket), exact `bridge` suffix,
   IANA `timezone` matching HA and bridge, and finite Unix `expires`.
   Confirm the pump, zone, sensor, broker ACL, model and physical receive path
   before setting `physical_review` to true. Use the same or earlier deadline
   as the HA policy. The provider cannot change the HA pin.
3. For each new received offset the supervisor receives a newline-terminated
   JSON request with `binding` and a random `challenge` over a Unix stream.
   Independently verify the binding and return both fields with the actual
   measured Unix time in `measured` and literal booleans for `exclusive`,
   `permitted`, `disinfection_clear`, `settled`, `release` and `rollback`.
   Sign the exact JSON bytes prefixed by ASCII DCM-authority-v1 and one
   zero byte. Return the hex Ed25519 signature, one space, the exact JSON
   and a newline within one second and 4096 bytes. Never manufacture facts
   from this request. Invalid responses stop the process.
4. After the read-only preflight, use the service command above with
   `--provider scripts.p1p2_site:gateway`. Verify the HA receipt path
   independently. Stop the service and revoke the pin on any discrepancy.
   Recheck the binding and perform a fresh physical review before restarting.
   The subscriber has no MQTT publish or equipment control path.
