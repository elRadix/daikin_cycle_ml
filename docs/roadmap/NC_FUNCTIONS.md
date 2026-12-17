# Native execution and automatic migration

Part of [#1086](https://github.com/elRadix/daikin_cycle_ml/issues/1086).
The beta runs a per-function review from the Native Control backend.
The seven routes below have been exercised with simulated equipment.
No field adapters are registered for these roles. Upgrading leaves existing
automations and scripts in place. Opening Planner or saving an advice
profile cannot enable a writer.

## Supported decisions in simulation

| Function | Adjustment | Return or recovery |
| --- | --- | --- |
| Room start/stop | Change heat/off on a climate entity or turn a switch on/off | Wait for the opposite decision and the minimum on/off time |
| Mild-weather turnover | Select the configured quiet option | Wait for minimum hold and fallback outdoor or room temperature |
| Learning guard | Pause only the configured automations currently on | Resume the recorded subset after learning settles |
| Smart Hot Water | Raise a RAM-only ESPAltherma v2 target or move an Onecta schedule | Restore the saved target or exact schedule after the window |
| Solar boost | Apply a bounded offset or room increase after battery and peak checks | Restore the prior setting at window end |
| Cheap hours | Follow the verified price window, including forecast checks for delayed heat | Restore the prior setting at window end |
| P1/P2 curve synchronization | Apply changed bounds in safe order on a verified split hybrid, optionally reset offset | Keep the applied curve until release or rollback, then undo changes in reverse order |

Solar and price routes support Onecta room and offset control and P1/P2
offset control. They cannot both claim the same target. The curve path
requires an explicit request identity, at least seven days since sync and
more than 50 available writes before each forward command. Unsupported
methods, helpers, house settings, unverified devices and conflicting
targets must stay with their existing owner until individually qualified.

## What happens during a scan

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
   returns. Act uses existing authority. Advise sends no equipment command.
   Off cannot enter the handoff. No trial adjustment is sent.
4. Save the command before dispatch. Confirm on a newer independent
   observation within 120 seconds. Uncertain calls cannot be repeated.
   Mismatches, timeout and manual takeover require recovery. Inspect the
   actual equipment and both owners before intervening.
5. A qualified editor may retire an idle, disabled original. On rollback,
   verify each outstanding return, recreate a removed original disabled
   from the archive, observe it disabled, then enable and verify handback.
   The integration never edits arbitrary Home Assistant YAML.

The backend exposes a per-function result under `functions`. A missing
adapter reports the discovery reason, `no_original` or
`qualification_required`. The public result hides approval tickets.
A trusted installer adapter must supply independent evidence, approval
delivery and a supported editor for any managed changes. The test adapter
models these operations. No field rollout, physical response or durable
site-specific editor has been certified.

## Reproduce

Run `python -m pytest --no-cov tests/test_1086_fleet.py` in the project
test environment. The tests use Home Assistant service handlers, SQLite,
pinned blueprint files and simulated observations. They reopen the
journal between steps and expand the archived policies with Home
Assistant during recreation. See [native profiles](NC_PROFILES.md)
for advice settings and [offline checks](NC_OFFLINE_VALIDATION.md)
for the separate hardware capture matrix.
