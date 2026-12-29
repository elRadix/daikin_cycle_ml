# Native advice settings

Part of [#1086](https://github.com/elRadix/daikin_cycle_ml/issues/1086).
Use these profiles to compare decisions without handing equipment control
to a new writer. The profiles run in Home Assistant even when the dashboard
is closed. Each installation has its own settings and revision history.

## Planner & Control

Use a single `custom:daikin-planner-card`. Administrators can open the
gear and select Native advice in Settings. The editor uses the same
per-installation revision as the standalone card. Control handles
automatic checks, approvals, stop and recovery. A newly opened view
never initiates handoff. If the connection drops, wait for the selected
installation and its current status before editing.

## Optional standalone administrator card

Use a manual dashboard card. Replace the example with the cycle state
sensor of the unit you want to review. This card needs no blueprint,
write target or feedback sensor.

```yaml
type: custom:dcm-native-preferences
entity: sensor.example_cycle_state
```

Select a function, choose **Advise**, adjust the values and save. Use
**Refresh** for the latest priority and decision. The revision is shared
across the installation. Refresh and review the current values if another
administrator saved first. **Undo last change** restores that function's
previous selection as a new revision.

New native profiles start **Off**. Changing an advisory profile leaves
the original automation, the Configure preview and any commissioned Act
permission unchanged. A function that runs on Automatic or Ask takes new
ordinary values without a stop (#1915). To stop equipment control use **Stop automatic
control** for the enrolled function in Planner & Control. Check for a
[verified return](../CONTROL.md#checking-a-new-installation) before handing
control back. See the [Comfort Trim recovery guide](NC_UNATTENDED.md)
if a Trim adjustment is still active.

## What the comparison covers

| Function | Decision and limits |
| --- | --- |
| Comfort Trim | Compare room temperature with the selected target and deadband. Automatic house settings and unresolved advice inputs defer the comparison. Commissioning still uses its separately verified original. |
| Room start/stop | Review a fixed thermostat target, hysteresis, frost protection, turnover and dwell. A restart decision needs a confirmed heating stop and fresh measurements. |
| Mild weather | Compare the manual threshold and minimum hold with current conditions. A conflicting room controller or unsupported forecast hold prevents a recommendation. |
| Learning guard | Report when learning calls for a pause. The comparison never toggles dependent automations. |
| Smart Hot Water | Check the current schedule, reserve and disinfection guards. Distinguish an existing owner's return, a proposed move and a bounded extra boost. |
| Solar boost | Review supported space-heating adjustments using the available surplus, battery, room and peak constraints. |
| Cheap hours | Check current price or efficiency windows against equipment limits and the heat-arrival forecast when supplied. |
| P1/P2 curve | Compare four fresh, paired main-zone fields. Report the differing field names without changing installer settings. |

The editor uses the pinned blueprint selectors. It retains settings that
apply only to future execution, including write limits and hold parameters.
Only supported comparisons above use them today. Unresolved helpers, older
artifacts and ambiguous installations require review. Hybrid cost context
requires measured boiler efficiency. Defrost suspends recommendations.

## Priority and predictive evidence

The Control sensor exposes a bounded summary under
`native_control.native_advice`. Read `decisions` with `priority`. Reserve
protection and an existing schedule return take priority. For simultaneous
eligible requests the order is hot water, room or turnover, comfort,
solar and price. The other comparisons identify the higher priority
function. A proposal conveys no service permission.

When Cheap Hours has a fresh, contiguous heat-arrival forecast with a
feasible reference, the complete predicted room band must fit the
configured limits. The first accepted interval with at least five minutes
of lead time is frozen for comparison. A later forecast cannot improve
that score retroactively. A fresh observation at or within two minutes
after the boundary contributes to the matched count, the count inside
the band and the mean absolute error from its midpoint in °C. Interruptions
and gaps can discard a prediction. A changed settings revision starts
another series. These figures measure forecast agreement under observed
operation. They cannot establish avoided electricity use or savings.
Joint dispatch still needs evidence of deliverable heat at the chosen
tank target and equivalent displaced room load.

## Automatic import and recovery

HA checks loaded instances against the pinned file, selected entry,
registry identities and saved configuration. One eligible current copy
can supply its explicit inputs and defaults automatically. Its source
configuration and prior enabled state are retained privately. An enabled
Advise copy can supply advisory intent. An Ask or Act copy grants no
native permission. A disabled original remains inactive.

The Control sensor reports `settings_status` and the import count and
deferrals under `preferences`. A persistent notification reports import,
deferral or storage recovery. An import counts settings copies only.
Automatic writer handoff, deletion and recreation require their own
qualification. This importer never edits user YAML or disables a writer.

If a binding changes, check the device, installation, references and
saved automation. Restoring the original mapping allows another review.
For an intentional replacement, refresh and choose **Start fresh with
current source** when available. The new profile starts Off. The old
revision stays in private history and cannot be applied to a different
binding. For storage recovery, check database access and integrity before
editing. Never erase a journal to resolve a pending command.

## Check a migration

Native Advice 1.1.0 shows the selected profile's eligibility alongside
Comfort Trim ownership. A verified profile can still have no native owner.
On import and reload, check for other automations that claim a writer or
helper, including copies associated with another entry. A shared MQTT
broker alone cannot establish that the target belongs to this unit.
Split device records without a verified link need review.

On successful import, the private database keeps the pinned blueprint
text, saved instance configuration and original enabled state together.
A later disable leaves that first state intact. Treat database backups
as private. Recovery checks the entry, scope, checksum, artifact and
input selectors before expanding the saved policy. Keep your own HA
backup for recovery of the rest of the installation.

The isolated HA tests reopen the database and expand each saved policy
into a regular automation or script. They repeat trigger, service, guard
and restoration assertions with simulated services and no installed
blueprint file. These tests exercise the original policy logic. They
do not qualify independent native equipment writers. Only a separate
Comfort Trim ownership notification confirms a verified handoff or
rollback. If recovery is required, review the original and pending
commands before enabling either writer.

See [native execution and migration](NC_FUNCTIONS.md) for the seven
additional roles tested with simulated endpoints and the remaining
field qualification requirements.

## Reproduce the checks

```sh
python -m pytest --no-cov tests/test_1086_profiles.py tests/test_1086_nc4_horizon.py
python -m pytest --no-cov tests/test_1086_closeout.py tests/test_1086_detached.py
node tests/native_preferences_card.cjs
node tests/native_commission_card.cjs
bash scripts/check-nc-hardware.sh
```

The card tests use the recorded state fixture and simulated WebSocket
responses under English, Dutch and French locale settings. The HA tests
exercise the registered command, actual storage and entry reload. Neither
establishes field qualification.
