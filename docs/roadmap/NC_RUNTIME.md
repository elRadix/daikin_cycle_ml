# Native control in Home Assistant

Part of [#1086](https://github.com/elRadix/daikin_cycle_ml/issues/1086).
The installed integration starts with native control **Off**. It discovers
blueprints, records an eligible original and evaluates advice. A stock
installation has no field authority provider. It will leave the existing
automation enabled and will never send an equipment command on its own.

## Reading the Control sensor

The Control sensor exposes native_control for its own entry. The feature
list contains verified copies. The unverified count covers selected copies
that failed file or reference checks. An advisory may include a room or
turnover result, learning pause count, solar or price comparison, joint
planning reason and next candidate interval. Advice grants no permission.

| Phase | Meaning |
| --- | --- |
| starting, no_source, monitoring | Waiting for the entry, a matching source or a verified original. |
| shadow | The entry database contains the original. Legacy ownership is unchanged. |
| disabling, disabled | Check that the selected automation is off with no running actions before activation. |
| active | A durable ownership record exists. Check mode and recovery_pending too. Lost authority leaves effective mode off. |
| sending, held, returning | The adjustment needs confirmation, the adjusted value was observed, or the return needs confirmation. |
| deleting, recreating | An independent configuration editor must confirm the new durable state. Stock HA has no such integration here. |
| fenced, enabling, restored | Native dispatch is blocked before the original is restored and checked. |
| recovery_required | Ownership, configuration or storage could not be verified. Inspect the physical value and existing writers before intervention. |

Never erase the entry database to clear a pending command. A timeout can
mean that the device acted. A new process epoch, replaced device or changed
configuration needs fresh evidence. A restored record confers no authority.

## Runtime boundaries

The entry subscribes at Home Assistant startup and automation reload, and
reviews inputs during the Control tracker check. Unloading cancels its
subscriptions. Reviews across entries share a lock. A completed transition
triggers another read of storage, installation and authority. Waiting for
evidence yields until a new event or scheduled review.

- **NC2** uses the actual number.set_value or climate.set_temperature
  service for a commissioned Comfort Trim 1.9.3 manual channel. Explicit Ask
  or Act, fresh independent selection, a reserved return and scoped authority
  are required. The database claims the proposal and any Ask consent in
  the same transaction that records the command. A service response cannot
  confirm an adjustment. A separate registered sensor, attested packet,
  matching proposal, binding, sequence, clock, unit and value are required.
  Return needs its own current permit and confirmation of the original.
- **NC3** checks pinned files, entry and reference ownership. It compares
  supported room, turnover, learning, price and solar decisions with live
  inputs. A learning suggestion cannot pause another automation. Unresolved
  dependencies, adaptive settings, unsupported channels, hot-water equipment
  actions and curve changes remain with their existing owners.
- **NC4** reviews available tank reserve, scheduled reheat, draw profile,
  losses, forecast freshness, tariffs, residual solar and competing holds.
  A delivery model must match the current forecast. Nominal capacity alone
  cannot establish a safe action or measured savings.
- **NC5** preserves the original, artifact and enabled state in the entry
  database. Pending records survive reload. A changed original or a saved
  NC1 preference revision prevents a new automatic handoff. Rollback waits
  for outstanding equipment obligations before fencing native ownership.
  With no supported editor the disabled copy stays in place. The runtime
  never edits user YAML. The fixture export excludes private rows.

## Commissioning and verification

NativeRuntime.commission accepts a trusted in-process SensorCommission
for one load. A qualified adapter must independently select the route,
supply current permissions and limits, attest the actual sensor packet,
and schedule review on new approval, release or rollback evidence. The
sensor listener also schedules review on feedback. No service payload,
registry match, test fixture or saved mode can enroll a device.

Run the entry and failure tests with

    python -m pytest --no-cov tests/test_1086_nc_runtime.py

The entry test uses HA setup, automation, service routing, state events and
SQLite with a simulated P1/P2 bridge. The transfer matrix exercises Ask and
Act on P1/P2, Onecta and a hypothetical ESPAltherma v2 RAM endpoint with
mocked device services. ESPAltherma v1 has no writable role. The optional
editor is a test double. No test establishes physical pairing, independent
device response, supported persistent deletion or field rollout approval.
See the [offline matrix](NC_OFFLINE_VALIDATION.md) for capture limitations.
