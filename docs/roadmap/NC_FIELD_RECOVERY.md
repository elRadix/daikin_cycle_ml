# Native Control field qualification and legacy recovery

Part of [#1086](https://github.com/elRadix/daikin_cycle_ml/issues/1086).

Keep the shared blueprint and original configuration. For a managed
original, verify disabled recreation with the same identity and settings,
then hand control back. Obtain a fresh independent report and verify
that the owner rejects a stale revision without modifying the current
configuration. A refusal before handback cannot validate the restored
owner. All eight recorded transitions must belong to the same signed
policy. Older journals retain recovery data but cannot prove a new
removal decision without that policy history. Never delete or recreate an original to fill a missing result.
See [field inventory](NC_DEVICE_REPORTS.md#field-inventory).

The backend reviews supported [native functions](NC_FUNCTIONS.md) during
normal Home Assistant scans. No extra commissioning card or trial write
is needed. Before an [upgrade](../CONTROL.md#existing-installations),
check the local schedules and preserve the original YAML. The integration
can disable an identified legacy writer before native control is ready.
An imported profile alone grants no permission to send commands.
No transport or configuration owner has been qualified on physical
equipment by these tests.

## How qualification works

For P1/P2, ESPAltherma v2 and Onecta, see the
[signed device report setup](NC_DEVICE_REPORTS.md) for the gateway
protocol, permission boundaries and release decisions.

A trusted installation transport can attach a report reader through
`runtime.live.field.attach(runtime, name, reader, owner)` after discovery.
The provider subscribes to state changes and recurring reports and
checks the reader on subsequent reviews. A push transport can deliver
the same evidence through `runtime.field_report(name, report, owner)`.
Both are private integration interfaces. Neither is a dashboard command.

1. The transport must establish the installation, current load generation,
   exact route, original instance, mode, local restoration, continuity of
   existing permissions, independent measurement and rollout authority.
   The integration cannot infer these facts from state names or values.
2. The provider compares report sequence, sensor identities, measurements
   and report time against the bound channels. It requires two distinct
   recent reports for the same authority and configuration owner.
   Learning Guard checks local automation state. Physical roles also
   match the feedback timestamps.
3. Qualification expires at the earlier of the authority deadline and
   120 seconds after the last attested report. A repeated observation
   cannot extend it. A restart discards prior permission and listeners.
4. Before a change, the backend rechecks the existing readiness and
   backtest rules, including the applicable 14-day advice and verified
   legacy history rules. Ask still requires the exact approval.
   A rollback request can bypass an unmet readiness gate to unwind a
   handoff. Equipment returns still require permission, ownership,
   adequate budget and readback.

The provider accepts the transport's independently established evidence.
It cannot prove a particular physical sensor is independent, a gateway
write only changes RAM, or local restoration works on an installation.
A production transport must establish those facts before rollout.

## Managed retirement

The configuration owner must be authorized to make conditional edits
and restore an exact instance disabled with its original identity.
It supplies a synchronized, drained snapshot including the revision,
scope, source digest, configuration, permissions and external references.
It must compare the complete snapshot atomically when applying a change,
deduplicate the transaction and confirm persistence and reload.
The same managed editor supports a commissioned Comfort Trim transfer
through `Managed.trim(owner, row)`. Its existing commissioning and
equipment gates still apply.

DCM records each ownership phase in the installation database before
requesting an effect. Only an idle, disabled original may be removed.
A changed configuration, unresolved references, missing recreation
permission or unverified identity prevents deletion. A script needs
both a persistent fence and a way to undo it. Shared blueprint files,
helpers, history and unrelated automations remain intact.

The built-in HA administrator editor alone does not provide the required
conditional operation. DCM does not edit arbitrary YAML or remove a
registry entry to simulate deletion. Without a supported owner, an
otherwise qualified, migrated automation remains disabled when retirement
is requested.

## Interpreting recovery

The Control sensor exposes per-function results in `native_control`.
`migration_phases` reads the persisted journal independently of current
qualification. `cleanup_pending` gives the current reason when known.

| Observation | Backend behavior |
| --- | --- |
| Missing reports or expired authority | Pause and obtain fresh evidence. Keep the stored phase. |
| Removal explicitly refused | Keep the original disabled and record retained ownership. Do not retry deletion. |
| Removal outcome unknown | Fence commands. Wait for a definitive owner snapshot. Never repeat an uncertain edit. |
| Configuration owner confirms a matching tombstone and HA unloaded the instance | Confirm removal even if HA retains an unavailable registry placeholder. |
| Readback or return pending | Reconcile the owned adjustment before handback. |
| Rollback after removal | Recreate disabled from the archive and confirm it separately. Remain fenced until handback is authorized. |
| Original enabled and verified | Record restoration. A later scan cannot repeat the enable operation. |

If ownership is uncertain, check the stored phase, the configuration
owner and actual device state before intervening. Avoid enabling a
second writer.

## Reproduce the offline checks

```sh
python -m pytest --no-cov tests/test_1086_field_recovery.py tests/test_1086_live_routes.py tests/test_1086_fleet.py
bash scripts/check-nc-hardware.sh
```

The tests use simulated independent reports for all seven routes.
A temporary HA configuration exercises removal and recreation through
the automation loader. The isolated test owner verifies saved content,
the original registry ID, disabled recreation and sibling preservation.
Separate tests reopen the journal after refusal, a lost acknowledgement
and an uncertain deletion. These results establish offline behavior only.

## Interrupted handoffs

| Observed state | What to verify before continuing |
| --- | --- |
| Disabling | The exact original is disabled and no run is still executing. |
| Deleting | The managed owner confirms removal of the archived identity. An unavailable entity alone proves nothing. |
| Recreating | The same automation ID and settings are back, initially disabled. |
| Enabling | The original is enabled and no native effect remains outstanding. |
| Recovery | Compare the independent device reading with the original and requested values. Resolve overrides locally. Do not retry automatically. |

A timeout or conflicting feedback takes precedence over a pending change on
the card. Wait for the existing operation to be reconciled. A restart does
not authorize a second edit or a second equipment command.
