# NC1 Comfort Trim review

Scope for [#1086](https://github.com/elRadix/daikin_cycle_ml/issues/1086)
is a private copy for one P1/P2 heating offset in one installation. Configure
edits that copy. The loaded automation retains its state, settings and control.
Native mode stays Off. The maintainer delegated the review.

## Decisions for the first supported feature

| Check | Evidence and supported behavior |
| --- | --- |
| Source and defaults | test_1086_nc1_trim_preferences.py compares both pinned official files with the inventory. Version 1.5.3 has 27 inputs and no mode. Version 1.9.3 has 28 inputs and an Act default that grants no permission. Preserve explicit false and zero. Defer edited and unrecognized files. |
| Independent preferences | test_1086_nc1_trim_settings.py exercises 14 editable settings, simultaneous editors, two installations and stale revision rejection. The six profile limits compare the current saved values with a preview. With home settings off the values are unchanged. With home settings on only tighter, valid values apply. Missing or inconsistent limits show a dash. Equipment limits remain unverified. |
| Discovery and exact binding | test_1086_nc1_installed_trim.py and test_1086_nc1_split_p1p2_shadow_binding.py exercise deployed inputs, aliases and competing bridges. Require the registered source, configured channel, selected entry, automation and one matching MQTT device. A shared broker, entity name or available sensor cannot replace an unavailable climate control. |
| Reversible storage | test_1086_nc1_trim_settings_restart.py opens the same registry and database in a new HA context. Preserve the insert-only original and archive each saved revision in the same SQLite transaction as the current copy. On upgrade archive the latest old revision on the next save. Superseded edits already lost on prior versions cannot be recovered. |
| Inert import | test_1086_nc1_reconnect.py and test_1086_nc1_shadow_late_return.py cover late channels and lifecycle changes. Opening a form rechecks the automation after the database read. No saved mode, preview or profile is authority to write. |
| Handoff and rollback | test_1086_nc1_persisted_rehearsal.py uses the stored original. test_1086_nc1_mock_trim_migration.py exercises the isolated transaction, failures, competing writes and interrupted cleanup. The implementation uses no HA automation configuration write API. |
| Acceptance boundary | Run the full suite, strict types, lint, Markdown checks and hosted CI. Link the tested and merged commits in #1086. Self-review covers the offline scope only. |

## Other inputs and unsupported cases

- Keep the selected cycle sensor, backend, offset, budget and room references
  in the original. Require any explicit room and budget references to match
  the configured telemetry and bridge. Reject competing device assignments.
- Leave a separate setpoint entity, last-step helper, ESP target, unproven
  zone or split device on legacy control. Preserve the original YAML. The
  ESP curve and working-memory inputs do not control a P1/P2 offset.
- Preserve the existing enabled state and requested mode separately.
  Never infer Act permission from installation, a default or an old hold.
- Stock HA editor access does not establish integration permission to
  delete or recreate an automation. The [managed recovery checks](NC_FIELD_RECOVERY.md)
  cover conditional edits with a simulated configuration owner and an
  isolated HA reload. Production installations still require an owner
  with independently verified permissions and identity preservation.

The offline checks do not qualify physical association, a field adapter,
automatic cutover or rollback on the user's system. These require separate
evidence before enabling an equipment or automation write.
