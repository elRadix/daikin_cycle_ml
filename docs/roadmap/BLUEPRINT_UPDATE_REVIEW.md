# Blueprint updates in Planner

**Historical design / release snapshot.** Retained for context; it is not the current v2 user guide or a statement of current readiness. See [current documentation](../CONTROL.md).

Planner separates local files, automations that use them, and available
versions. A missing file is shown only when Home Assistant returned that
domain's inventory. Unknown versions, unclear provenance, confusing
duplicate files, and unavailable inventories are reported separately.
Automation names in the review are possible consumers identified by their
known blueprint role, not an exhaustive dependency list.

## Why this is a review, not Update all

Home Assistant's admin-only `blueprint/list` endpoint returns file metadata, not
local contents or a content fingerprint. A version and source URL can remain
the same after a customization. Planner has no safe proof that all local
files are unmodified. `blueprint/save` can replace one file but has no
compare-and-swap or batch transaction; replacing a file reloads its consumers
in current Home Assistant. The active controller/hold view in Planner is a
snapshot and not a lock. A file save during an active HVAC hold or a concurrent
native edit could therefore change behavior or overwrite unconfirmed changes.

This review calls only `blueprint/list`. It never imports, saves, reloads or
changes an automation's mode. Multiple files can be reviewed together. If a
bulk update is implemented later, require immutable approved artifacts,
compare against recognizable local content and exact consumers, prevent
concurrent edits during replacement/reload, and recheck active holds
immediately before committing. Do not treat unknown or stale data as safe.
