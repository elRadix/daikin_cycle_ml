# Upgrade Guide

How to update, what happens on its own, and the few changes in the
project's history that needed something from you. What is new in each
release is in the [release notes](https://github.com/elRadix/daikin_cycle_ml/releases)
and the [CHANGELOG](../CHANGELOG.md).

## Contents

- [1. Updating](#1-updating)
- [2. What happens on its own](#2-what-happens-on-its-own)
- [3. Changes that needed action](#3-changes-that-needed-action)
- [4. Coming from an old version](#4-coming-from-an-old-version)
- [5. Going back to an older version](#5-going-back-to-an-older-version)
- [6. If something goes wrong](#6-if-something-goes-wrong)

## 1. Updating

Before moving from v1 stable to v2 beta, make and keep a full pre-beta
Home Assistant backup outside the running instance. Export any additional
records you need and save your automation YAML. Check that the heat pump's
local heating and hot-water schedules can maintain comfort independently.
Stop authorized changes and verify the original setting first. An imported
writer may stop before its replacement qualifies. The five official
v1.44.0 legacy blueprints (four automations and one script) keep their YAML
and inputs; verified ungated writers may be disabled, not deleted. Custom
copies and external controllers need separate review. Native control starts
without new permission; do not install the same pump twice. Update the independent reporter for the separate
[stale-reading drill](roadmap/NC_DEVICE_REPORTS.md#field-inventory).
Previously recorded edit refusals before handback no longer qualify.
Keep the original until [recovery](roadmap/NC_FIELD_RECOVERY.md) is verified.

1. **Settings → Marketplace → Daikin Cycle ML → Update** (HACS before Home Assistant 2026.11) for a normal update.
   For an opt-in beta, use **Install another version** (HACS: Show beta versions)
   only after the [release is published](BETA.md#install-the-beta).
2. **Restart Home Assistant.** A reload of the integration is not enough
   for new translations and new entities.
3. **Refresh the browser once** (`Ctrl`+`Shift`+`R`; in the app, pull
   down) so the native cards load their new version.
4. **YAML cards:** re-paste the YAML from `dashboard/cards/` when the
   release notes list that card; the Marketplace does not update pasted cards.
5. Read the release notes' *After updating* section: it says when a card
   needs re-pasting or an option is worth a look.

A full pre-update backup is strongly recommended for any upgrade and is
required for the supported v1 → v2 rollback procedure below.

## 2. What happens on its own

- **Database migrations** run once on the first start after an update:
  new columns and retained or rebuilt summaries as needed. Completed
  migrations leave markers; incomplete work is recovered or retried safely.
  History imports are source-bound. Large databases can take time.
  Details: [Database, migrations](DATABASE.md).
- **Options** keep their values. A new option starts at its default; a
  removed one is ignored.
- **Entity ids** are normally retained. Review the entity list for new or
  disabled entities and source/mapping changes; never assume a recreated
  entity has the same control identity.
- **Native cards** come with the integration and update with it.

## 3. Changes that needed action

The table records earlier v1 changes. The v2 ownership migration also
needs the local-schedule, backup and recovery checks in section 1.

| Release | Change | What to check |
|---|---|---|
| v1.4.0 | Three sensors got English ids: `today` → `cycles_today`, `cop_vandaag` → `cop_today`, `stooklijn_advies` → `heating_curve_advice` | Automations and dashboards using the old ids |
| v1.6.0 | `cop_today` became heating-only; the old blended value is `cop_combined_today`. Options were regrouped (`maintenance` became `advanced`) | Automations reading `cop_today` |
| v1.10.0 | One database per heat pump (`daikin_cycle_ml_<entry>.db`) instead of one shared file | Only with several heat pumps: a repair issue says which entry got the old history; the `assign_legacy_db`, `archive_legacy_db` and `export_legacy_db` services correct it |

## 4. Coming from an old version

Select a release supported by your Home Assistant version. The database
migrations run in order on the first start. If moving to v2, follow the
[beta checklist](BETA.md#existing-installation) and keep the original backup. Then:

- check automations against the table in [§3](#3-changes-that-needed-action);
- open **Reconfigure** and pick your exact model if you set it up as
  *Custom* or *Basic profile* before your model was in the list (it also
  accepts indoor-unit codes);
- add the native cards (Add card → search *Daikin*) and remove YAML cards
  you no longer need.

## 5. Going back to an older version

Direct in-place downgrade over a migrated database is unsupported. In
particular, pending recovery journals and schema changes must not be handed
to an older integration. Do not delete the database to make an older version
load.

1. Stop authorized functions and verify all pending returns and the actual
   local heating and hot-water settings. Do not force a handback while ownership
   is unknown.
2. If you need records collected since the backup, export them with
   `export_cycles` and `export_cop_hourly` ([Entities §5](ENTITIES.md#5-services)).
   These exports are not a full integration restore.
3. In **Settings → System → Backups**, restore the complete verified backup
   from before the upgrade, including the integration version, configuration,
   database, Recorder and original automation YAML. A complete restore also
   reverses unrelated changes made since the backup.
4. After restart, check actual heating, hot water, readings and controller
   ownership; the earlier automation settings may be active again. Keep one
   writer per actuator.

The beta software qualification includes a full offline synthetic v1.44.0
fixture restore on HA 2026.12.4. This is not a native Home Assistant backup
API test or physical recovery of your own installation. See the
[beta field checks](BETA.md#software-verification-and-field-checks).

## 6. If something goes wrong

**Home Assistant does not start:** rename
`/config/custom_components/daikin_cycle_ml` to `daikin_cycle_ml.disabled`,
restart, read the log, and open an issue with the error.

**The integration does not load:** Settings → Devices & services → Daikin
Cycle ML → ⋮ → Reload; then restart. A `migration_failed` repair or a
database error in the log: see [Troubleshooting §8](TROUBLESHOOTING.md#8-database).

**Entities unavailable or gone:** reload first. Entities a release
disabled by default are under the device's entity list (*+N disabled
entities*).

**Values look wrong after the update:** download the diagnostics
(**Download** / **Copy** at the bottom of a native card) and open an
issue ([what is in the file](DIAGNOSTICS.md)).
