# Native execution and automatic migration

Part of [#1086](https://github.com/elRadix/daikin_cycle_ml/issues/1086).
The beta runs a per-function review from the Native Control backend.
The seven legacy routes below have been exercised with simulated equipment.
[Comfort Trim and Quiet Hours](NC_CAPABILITY_MATRIX.md) bring the total to
nine native profiles. Quiet Hours has no legacy automation to import.
The backend now builds Home Assistant adapters for imported originals
during its normal scan. Fresh installations can instead enroll a
[native profile](../CONTROL.md#checking-a-new-installation). Neither opening
Planner nor saving advice enables a writer. On [upgrade](../CONTROL.md#existing-installations),
legacy services can refuse new commands and DCM can disable an identified
ungated writer. Check the local schedule before switching.

## Supported decisions in simulation

| Function | Adjustment | Return or recovery |
| --- | --- | --- |
| Room start/stop | Change heat/off on a climate entity or turn a switch on/off | Wait for the opposite decision and the minimum on/off time |
| Mild-weather turnover | Select the configured quiet option | Wait for minimum hold and fallback outdoor or room temperature |
| Learning guard | Pause only the configured automations currently on | Resume the recorded subset after learning settles |
| Smart Hot Water | Raise an ESPAltherma v2 RAM target, move an Onecta schedule or use a bounded P1/P2 or Onecta boost | Restore the saved target or exact schedule after the window |
| Solar boost | Apply a bounded offset or room increase after battery and peak checks | Restore the prior setting at window end |
| Cheap hours | Follow the verified price window, including forecast checks for delayed heat | Restore the prior setting at window end |
| P1/P2 curve synchronization | Apply changed bounds in safe order on a verified split hybrid, optionally reset offset | Keep the applied curve until release or rollback, then undo changes in reverse order |

Solar and price routes support Onecta room and offset control and P1/P2
offset control. They cannot both claim the same target. The curve path
requires an explicit request identity, at least seven days since sync and
more than 50 available writes before each forward command. Unsupported
methods, helpers, house settings, unverified devices and conflicting
targets must stay with their existing owner until individually qualified.

See the [route matrix](NC_CAPABILITY_MATRIX.md) for EMHASS intervals,
device limits and feedback requirements. The imported curve script
supports Advise and Act. Use a separate native profile for Ask and
review each point individually.

## What happens during an imported profile scan

1. Read the imported profile and its checksummed original from the
   installation database. Validate the pinned blueprint, instance, mode,
   local references, device, main zone and role. A changed administrator
   revision or missing source blocks a new handoff.
2. Require independent qualification, rollout permission, continuity of
   existing authority, exclusive ownership, fresh feedback and a drained
   original. Record the transition before requesting disable. Wait for a
   separate observation of a disabled and drained original. A script needs
   a managed editor that can fence future invocations.
3. Admit a bounded change only with sufficient budget for restoration.
   Ask requires an exact approval within 30 seconds for each step, including
   ordinary returns. For an enrolled native function, an administrator's
   Stop authorizes a controlled return and prevents further adjustments.
   Wait for independent confirmation. Act uses existing authority. Advise sends no equipment command.
   Off cannot enter the handoff. No trial adjustment is sent.
4. Save the command before dispatch. Confirm on a newer independent
   observation within 120 seconds. Uncertain calls cannot be repeated.
   Mismatches, timeout and manual takeover require recovery. Inspect the
   actual equipment and both owners before intervening.
5. A qualified editor may retire an idle, disabled original. On rollback,
   verify each outstanding return, recreate a removed original disabled
   from the archive, observe it disabled, then enable and verify handback.
   The integration never edits arbitrary Home Assistant YAML.

## Device binding and field evidence

The backend exposes a result for each function under `functions`.
It resolves the configured cycle sensor, main zone, active telemetry
sources, local helpers, targets, independent reports and bridge write
budget through the entity registry. The fingerprint includes the
profile scope and registry identities. Replacing a device while keeping
its name cannot reuse the previous proof. A shared target or competing
room and turnover controllers block the handoff.

P1/P2 and ESPAltherma v2 use MQTT device identities. Onecta uses the
Daikin Onecta integration. The current mappings require a common
source and actuator device. A separate gateway with no verified link
stays blocked. The learning guard accepts only recognized local
automations. Schedule moves require an independent schedule report.
Sensor discovery can match a dedicated feedback unique ID, a P1/P2
companion sensor or the Onecta offset role. A matching name alone
cannot establish that the sensor measures the equipment independently.

The [field provider and recovery guide](NC_FIELD_RECOVERY.md) describes
how the backend evaluates independently attested reports. Discovery runs
in the background. The provider cannot grant itself access to a device
or a configuration store. With no trusted transport the adapter reports
`qualification_required` or a more specific discovery failure. The
original owner stays in control. Managed deletion requires verified
recreation support. DCM leaves user YAML and shared templates alone.

## Forecasts and approvals

The backend evaluates the current solar and tariff windows, battery
state, household cap, tank reserve, reheat overlap and thermal forecast.
Room control can defer a new step if the measured heat-arrival forecast
predicts recovery. When a price plan includes a prediction, its comfort
bounds, feasible reference and heat demand must agree with the step.
The planner can veto an adjustment or end a held window. A prediction
cannot grant permission or prevent an otherwise safe return.
Physical comfort and savings still require measured outcomes.

The existing administrator WebSocket command `daikin_cycle_ml/native_commission`
accepts `function_status`, `function_approve` and `function_decline`
with `entry_id` and `feature`. Status returns the pending service,
payload, direction, expiry and one-time ticket. Approval and decline
require the ticket. An acknowledgement records a decision. A separate
runtime observation verifies execution. The public sensor exposes
only `ask_pending` for a proposal. Ownership notifications identify
verified handoff, retirement, rollback and recovery.

## Reproduce

Run both suites in the project test environment.

```sh
python -m pytest --no-cov tests/test_1086_fleet.py tests/test_1086_live_routes.py
```

The tests use Home Assistant service handlers, SQLite,
pinned blueprint files and simulated observations. They reopen the
journal between steps and expand the archived policies with Home
Assistant during recreation. See [native profiles](NC_PROFILES.md)
for advice settings and [offline checks](NC_OFFLINE_VALIDATION.md)
for the separate hardware capture matrix.
