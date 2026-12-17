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

1. On the trusted gateway, isolate each physical input and protect its
   Ed25519 signing key. Keep the key outside HA. Verify the input can
   distinguish live responses from cached, retained or echoed values.
   Use synchronized clocks. Do not feed HA states to the signer.
2. On a dedicated, authenticated HA administrator WebSocket, send a
   request with `type` set to `daikin_cycle_ml/native_device`, a unique
   integer `id`, the DCM `entry_id` and the blueprint stem in `feature`.
   Use `damped_lwt_comfort_trim` for Comfort Trim. The backend must
   already have discovered an explicit Ask or Act route. The result
   contains `scope`, the current load `generation` and the oldest bound
   sensor report time `observed`. It omits measurement values.
3. Independently review and pin the exact returned scope on the gateway
   and in the local HA configuration directory. Check the original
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
| `exclusive`, `permitted`, `reserve` | Actual exclusive ownership, current permission and remaining integer write capacity |
| `disinfection_clear`, `settled` | Current protection and settling checks, false if unknown |
| `release`, `rollback` | Explicit release and recovery signals, normally false |
| `curve_request`, `last_sync` | Curve request string and last synchronization time in Unix seconds. Use an empty string and zero when inapplicable. |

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
- Provision before selecting Comfort Trim Ask or Act. The requirement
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
  The relay cannot register an owner. Stock HA has no such owner.
  No generic YAML editing or deletion is authorized.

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
