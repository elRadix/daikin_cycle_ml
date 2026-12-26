# Comfort Trim commissioning

[Tracker #1086](https://github.com/elRadix/daikin_cycle_ml/issues/1086) ·
[Runtime states](NC_RUNTIME.md) · [Capture limits](NC_OFFLINE_VALIDATION.md)

## Automatic checks in Planner & Control

For a [fresh installation](../CONTROL.md#automatic-comfort-trim-on-a-new-installation),
save Automatic in the native Comfort Trim profile. DCM binds the main device,
actuator, independent sensor, limits and settings. Changing that binding blocks
the previous authorization. Two fresh signed observations and the readiness
checks precede the administrator's Act confirmation. Keep watching until the
field checks for unattended operation pass.

For a linked installation, open **Control**. DCM checks the loaded
and saved Comfort Trim 1.9.3 source, actuator, feedback and competing
owners in the background. The result appears on the next Control sensor
refresh. These checks require no dashboard session or commissioning
approval. Off and Advise never issue native equipment commands. DCM blocks new legacy commands. Verify the pump’s own schedule and any
external controllers separately.

A separate sensor must provide recurring measurements on the same
integration entry and device as the actuator, except for a reviewed
cross-adapter route on the same physical pump. For example, Onecta may use
the P1/P2 main-zone deviation reading. P1/P2 uses the matching
main heating deviation sensor in K. ESPAltherma v2 requires a RAM target
and LWT target feedback in °C. Onecta requires weather-dependent offset
feedback in K. For these last two backends DCM accepts a unique sensor
with the registry translation key `lwt_target` or `leaving_water_offset`
respectively, optionally suffixed with `_feedback`, or the actuator's
registry unique ID with that suffix. Display names and coincident values
cannot establish the association. Missing or ambiguous feedback blocks
automatic selection. Software cannot establish physical independence
from registry data alone. ESPAltherma v1 stays read-only.

The available action follows the linked configuration. Import itself
does not transfer permission. Only a Home Assistant administrator can
choose native control.

- **Ask** shows the specific change. A request expires after 30 minutes.
  After verified readback, approve the return separately. Keep monitoring
  the unit until the original value and legacy owner are restored.
- **Act** authorizes ongoing adjustments and returns. DCM checks readback
  on the first permitted adjustment. There is no separate test write or
  second approval. The existing heating, ownership, budget and timing
  guards apply. Use **Stop automatic control** to stop new adjustments
  and request a verified return.
- **Blocked** means DCM cannot proceed. Check the source, paired device,
  independent feedback or competing writer indicated in Control.
  If a command is uncertain, check the device locally. Do not retry or
  enable a second controller. See [recovery](NC_UNATTENDED.md).

### Check an alternative connection before pairing

In **Settings → Devices & services → Daikin Cycle ML → Configure → Main and backup controller →
Connect a controller**, choose the control first. The next screen lists the checks for each matching device. Leave
the target empty and submit to refresh. Check the physical pump and zone or tank before
confirming. A review does not grant permission to adjust the equipment.

For Comfort Trim, the Onecta number sets the offset. DCM also needs a separate, current
reading from the same Onecta device in weather-dependent mode. With no matching sensor,
keep advice enabled or review another eligible connection. ESPAltherma Auto, a temperature
reading, a calculated deviation or a template copying the number cannot confirm this change.
The 14-day observation period needs a verified connection and valid heating observations.

**Onecta 6.2.4 compatibility.** The pinned upstream Altherma fixture exposes the offset
number but supplies no eligible separate readback. The upstream sensor description
(`leavingwateroffset`, temperature difference in °C) alone creates no such measurement.
The test in `tests/ha_native_matrix.py` runs upstream number and sensor discovery with the
original registry keys. Its separate simulated control exercise supplies independent reports
explicitly. That simulation cannot qualify the installed adapter.

For alternative Onecta routes we require exactly one same-device sensor with the actuator
unique ID plus `_feedback` or the explicit `leaving_water_offset_feedback` role. Historical
installation-scoped bindings additionally recognize `leaving_water_offset` within their
verified source. Both require a matching independent value in K. The P1/P2 deviation
channel has its own identity checks. An arbitrary temperature sensor cannot substitute.

## EMHASS power feedback

The optional [closed-loop heating setting](../EMHASS_BRIDGE.md#optional-closed-loop-heating)
compares measured pump watts with a matched heating slot. It can request a
single 1 K correction within the existing Comfort Trim limits. Ask binds approval
to that solve and slot. Act requests a return when the demand ends. Independent
device feedback remains required in addition to the electrical power meter.

[Preheating and hot water](../EMHASS_BRIDGE.md#preheat-before-the-room-gets-cold)
are separate opt-ins. Test the cool half of the comfort band under Comfort
Trim. For Smart Hot Water Extra, verify both directions of the P1/P2 boost
switch, Onecta performance mode or ESPAltherma v2 temporary RAM target under
separate ownership. P1/P2 and Onecta also require a verified device-enforced
[boost limit](NC_DEVICE_REPORTS.md#measurement-contract). Do not start a trim handoff while
a tank command still needs confirmation or recovery. Both paths retain
all nine gates. Container replay cannot qualify a physical installation.

## Review each profile

Open **Planner & Control → Control**. Each of the [nine profiles](../CONTROL.md#automatic-control-by-function)
shows its effective mode and next check. Use the advice counter to review the
observation period, the last valid sample and any reset. Completing that
period never authorizes control. Curve Sync has separate point and budget
checks. Learning Guard pauses new starts internally.

For **Quiet Hours**, check local time, comfort limits and the independent
P1/P2 selector reading. Stop any room or mild-weather controller first.
[Review or stop](NC_CAPABILITY_MATRIX.md#quiet-hours) the current profile
and wait for a verified return. A prior authorization cannot move to this
profile. If the device is unsupported, leave the schedule off.

## Choose a control route on a multi-adapter installation

You can keep more than one adapter for monitoring. Choose one writer for
each function you intend to use. The read source does not grant permission
to write through another adapter. Qualify heating and hot water separately.

- **A function the model does not support stays unavailable.** Installer
  curve fields and quiet-mode writes through P1/P2 are limited to catalogued
  split hybrids. An EPRA, an unconfirmed hybrid or an unknown model is not
  upgraded based on another bridge's reported model. A temporary leaving-water
  offset is a different operation and needs its own pairing and limits.
- **An alternate backend must implement the same operation.** During
  pre-dispatch review, DCM ignores unsupported actuator types. If more than
  one supported choice remains, specify a target instead of relying on Auto.
  A hot-water boost is not a room-temperature or installer setting change.
- **An unverified association blocks the alternate.** Similar names, equal
  temperatures and a unique cloud entity aren't enough to link two HA
  devices. If the selected telemetry and proposed endpoint are registered
  separately and DCM cannot verify the association, keep that route in Off
  or Advise. Do not select another adapter merely to bypass a failed check.
- **No change of writer during a hold or return.** Loss of telemetry, account
  budget, approval, feedback or qualification does not open a second route.
  Confirm the original setting locally before qualifying another writer.

### P1/P2 capabilities by heat-pump type

[The bridge maintainer’s model guide](https://github.com/Arnold-n/P1P2MQTT#which-brands-and-models-are-supported)
and [Home Assistant entity guide](https://github.com/Arnold-n/P1P2MQTT/blob/main/doc/HomeAssistant.md#control-and-entity-overview-daikin-altherma--e-series)
describe bridge capabilities, not DCM commissioning results.

| Operation | Full-electric Altherma 3 (e.g. EPRA12EAV3) | Catalogue-listed Altherma R split hybrid (EVLQ family) | Unconfirmed monobloc hybrid (EJHA) |
| --- | --- | --- | --- |
| Temporary weather-dependent heating offset | Candidate | Candidate | Only if the exact bridge route and readback qualify |
| Quiet-mode write through P1/P2 | Blocked in NCO | Candidate | Blocked pending evidence |
| Installer curve points [1-00]–[1-03] through P1/P2 | Blocked in NCO | Candidate | Blocked pending evidence |
| Hot-water boost | Qualify switch, feedback and device-enforced limit separately | Same, where exposed by the installation | Same, where exposed by the installation |

A candidate still needs the actual entity on the selected device, independent
feedback, suitable operating mode, write budget, permission and all execution
and restoration checks. An ESPAltherma RAM target in °C is not a replacement
for a heating offset in K. The P1/P2 bridge also documents a hybrid gas-price
control; the restricted NCO routes above do not enable gas-price writes.

## Reviewing a request in Planner

Control refreshes private details for administrators while open. Verify
the installation, target, measured feedback channel, proposed change and
return conditions. A displayed offer expires after 30 minutes. Declining
suppresses the unchanged offer for 30 minutes and sends no equipment
command. Declining a return leaves the current adjustment in place.
A later return needs fresh feedback and a new decision. An accepted Ask
step must start within 30 seconds. Changing installation or disconnecting
clears the displayed session. On reconnect, review the current status.

## Optional supervised trial for existing installations

**An approved trial can change the heat pump.** The installed integration
starts Off. An administrator can review one proposed adjustment, verify its
effect on the equipment, authorize its return and confirm that the original
automation is back on. Stay with the equipment for the entire trial. A lost
connection, rejected confirmation or timeout can leave the adjusted value
in place and legacy control disabled. No timer blindly overwrites the unit.

The provider supports explicit Ask and Act configurations for commissioning.
Both require approval of this specific trial. Neither creates continuing
permission to run autonomously. For optional [unattended Act](NC_UNATTENDED.md),
read the reporting requirements before starting the trial.
The dashboard can resume an in-memory
session for the same administrator. An integration reload or HA restart
discards approval and keeps the durable recovery record.

## Before opening the card

Use a verified main-zone Comfort Trim 1.9.3 installation with its original
enabled and saved. The installed automation must select its DCM cycle
sensor, backend, target and run mode explicitly. It must use fixed limits
and a manual room target. House settings, following the room setpoint,
following advice and unresolved helper inputs prevent commissioning.
An existing NC1 preference revision requires migration review.

The provider requires the Control readiness gate, backtest and scored
advice period. Grandfathered legacy permissions do not transfer. It checks
fresh heating telemetry, dwell time, competing writers, holds, current
device limits and available writes. Verify that there are no other
controllers outside HA, that the selected hardware supports the operation,
and that you can restore the original value locally. Leave control Off if
you cannot verify any of these conditions.

| Backend | Live target and checks | Independent feedback |
| --- | --- | --- |
| P1/P2 | Registered main heating deviation climate in heat mode, paired setpoint mapping and bridge budget. Two writes must remain above the configured minimum. | The corresponding deviation sensor on that MQTT device, in K. The supplied EPRA capture has an unavailable climate control. |
| ESPAltherma v2 | Paired MQTT LWT target number in °C with verified working-memory-only behavior. The proposed absolute value is constrained by the installed curve. | Separate target readback in °C. Water temperature or a copied command does not prove a RAM target. The supplied capture alone lacks the required writable role. |
| Onecta | One registered weather-dependent leaving-water offset number with delta-temperature metadata. Check the account allowance and local budget. | Separate measured offset in K from the same registered device, or the exact main-zone deviation reading of a reviewed P1/P2 bridge on the same physical pump. The captured number alone is insufficient. |

The feedback sensor must be distinct, current and independently sourced,
with a verified same-device registration or explicitly reviewed cross-adapter route. An administrator
must verify the physical association and data path. A template mirroring a
command, optimistic state or copied diagnostic file cannot establish this.
The recorded fixtures are never read by the running integration. If a
backend exposes no independent measurement, commissioning remains blocked.
ESPAltherma v1 has no supported writable role.

## Add the administrator card

In a Home Assistant dashboard, use a manual card. Replace both example
entity IDs with the actual cycle and independent feedback sensors for the
same unit. The integration registers the card module at setup.

```yaml
type: custom:dcm-native-commission
entity: sensor.example_cycle_state
feedback: sensor.bridge0_lwt_deviation_heating
```

1. Select **Review without writing**. Check the backend, target, original
   value, one-step proposal, unit and return value against the equipment.
   Review leaves the existing automation running.
2. Enter the original reading from the equipment. Only approve after
   checking the pairing, independent feedback, exclusive control and
   operating limits. Review expires after 30 minutes. Dispatch requires
   fresh admission within another 30 seconds. An accepted request is
   queued. Use **Refresh or resume this session** to inspect progress.
3. When the phase is **sending**, check the equipment independently.
   Enter its adjusted reading and confirm. The registered feedback sensor
   must have changed after dispatch. The provider also checks the current
   actuator, unit and a recent sensor report. An HA service response alone
   cannot move the trial to **held**.
4. In **held**, verify the value is still owned and enter it again. Select
   **Return to the original value**. A separate 15-second permit, live
   protections, unchanged feedback and remaining budget are required.
5. In **returning**, measure the restored value and confirm the return.
   Check **restored** and the enabled state of the original automation.

## If progress stops

Before dispatch, cancel a reviewed proposal or a transfer without an
outstanding command. During an unresolved adjustment or return, inspect the
actual device, the automation and the Control sensor. Never repeat a write
to see whether it worked. A reported failure can follow a successful
device change. A manual takeover, replaced sensor or lost authority can
require manual recovery. Keep competing writers stopped, reconcile local
control with the equipment operator and verify the original value before
re-enabling legacy control. Preserve the journal for recovery.

## Verification without equipment

Run the Python tests in the repository test environment and the card smoke
test with Node and Playwright Chromium installed.

    python -m pytest --no-cov tests/test_1086_live_provider.py tests/test_1086_nc_runtime.py
    node tests/native_commission_card.cjs

The matrix uses captured installation data and simulated missing device
channels, current telemetry, readiness, service effects and operator
observations. The dashboard test uses a simulated WebSocket. These checks
exercise software behavior only. They cannot establish firmware behavior,
physical independence of measurements or field rollout approval.

### Review an alternative registered on another adapter

P1/P2 and ESPAltherma MQTT identifiers identify the bridge; Onecta identifies
the gateway. The same heat-pump model or a matching value is not proof that
two adapters are wired to the same indoor unit, main zone or tank.

In Home Assistant, open **Daikin Cycle ML → Configure → Main and backup
controller → Connect a controller**. An administrator can review an exactly
selected actuator and a separate feedback entity. An old report does not block
the review, but control needs a fresh one. The installer must physically confirm that
both adapters serve the selected unit and zone. DCM saves the review with the
specific registry identities and asks for a fresh review when those identities
or feedback no longer agree. It won't reuse a registered device from another
installation that has already claimed it.

The review distinguishes a heating-curve offset in K, an absolute
leaving-water target in °C, a hot-water target, and a hot-water boost mode.
None substitutes for another merely because a different adapter can set it.
A saved review is **not** a control preference, a commissioning result, or
permission to issue a command. It does not modify the active adapter, the
heat pump, or any Home Assistant automation. See
[#1338](https://github.com/elRadix/daikin_cycle_ml/issues/1338) for the remaining
standalone commissioning and cross-adapter ownership work.

## Can ESPAltherma verify the Onecta offset?

No. Subtracting a weather curve from a reported leaving-water setpoint
produces an **observation-only estimate**. A setpoint rounded to a whole
degree may hide a change. The controller may also use a different outdoor
average, an updated curve, a setpoint limit or an override. Never select
a derived sensor, a template or a command echo as independent feedback.
A supervised bidirectional experiment observing only the absolute water setpoint
may demonstrate correlation, but it does not identify the offset independently of
weather, curve limits, overrides or timing. It is not a commissioning path and does
not grant Ask or Automatic authority. A reviewed main-zone deviation reading from
P1/P2 on the same heat pump, or a separate actual offset reading in K from the same
registered Onecta device, remains the supported independent feedback. Valid
observation days may accrue without a paired offset route; they are not permission.

[Offline comparison](../../tools/assess_esp_offset.py) uses a clamped
two-point heating curve in °C and compares the difference in K against
a separately supplied reference for the same pump, zone and instant.
The reference label records the caller's assumption. The script cannot
authenticate evidence and has no path to the integration. For an offline
replay, pipe a JSON array with the fields in the
[synthetic example](../../tests/test_1474_offset_study.py) to
`python tools/assess_esp_offset.py`. Use a synchronized device report
for each input, with ages in seconds and curve revisions captured at
the time of the report.

| Synthetic result | Count or error |
|---|---|
| Input snapshots | 11 |
| Excluded | 6 · curve change, defrost, hot water, override, stale reference, setpoint limit |
| Compared | 5 |
| Exact matches | 3 |
| Signed errors after rounding | +0.25 K and −0.50 K |
| Mean absolute error | 0.15 K |
| Maximum absolute error | 0.50 K |

These are deliberately chosen examples, not field accuracy statistics.
The 501 matches reported in [discussion #1439](https://github.com/elRadix/daikin_cycle_ml/discussions/1439)
have not been independently replayed. A real study needs time-aligned
references, excluded intervals and mismatches as well as successful matches.
