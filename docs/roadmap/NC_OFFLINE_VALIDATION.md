# Native control offline validation

Part of [#1086](https://github.com/elRadix/daikin_cycle_ml/issues/1086).
This extends the [NC1 review](NC1_OFFLINE_REVIEW.md), [Onecta replay](NC2_OFFSET_REPLAY.md)
and [NC3–NC5 simulation](NC3_NC5_SIMULATION.md). None of these checks grants
permission to control a heat pump or replace an automation.

## NC1 input decisions

The table covers both pinned versions of Damped LWT Comfort Trim.
Version 1.5.3 has the first 27 inputs. Version 1.9.3 adds run_mode.
Each group is disjoint. The test compares their union with both source schemas.

| Destination | Installed inputs | Behavior for the P1/P2 preview |
| --- | --- | --- |
| Room preferences | target_temp, follow_room_setpoint, deadband | Retain fixed fallback in °C, thermostat preference and K deadband independently. |
| Adaptation | house_settings, follow_advice | Keep manual values. With adaptation enabled, only accept tighter valid profile bounds. |
| Equipment bounds | min_offset, max_offset, min_lwt, max_lwt | Keep offsets in K and leaving water temperatures in °C. Unverified hardware limits stay unknown. |
| Safeguards | cooldown_hours, min_write_budget, pause_while_learning | Preserve duration, budget floor and requested learning pause. These preferences cannot authorize writes. |
| Notifications | notify_steps, notify_problems | Preserve explicit false independently of the defaults. |
| Source and endpoint | dcm_sensor, backend, offset_entity | Require the selected entry and exact registered channel. Automatic backend order alone cannot qualify a device. |
| Additional references | room_sensor, write_budget_entity | Match explicit references against configuration and selected device. Reject competing assignments. |
| Unsupported references | target_entity, last_step_helper, esp_target_entity | Defer if present. Preserve the external dependency and leave its owner unchanged. |
| ESP-only settings | esp_working_memory, curve_low_amb, curve_high_amb, curve_low_lwt, curve_high_lwt | Preserve in the original. Never apply to the P1/P2 offset. |
| Requested mode | run_mode | Show absent, explicit or default separately. The 1.9.3 Act default cannot become a grant. |

Configure shows changes from the original in English, Dutch, French and Italian.
Only the 14 editable values appear in that comparison. The first copy retains
the original inputs, defaults, enabled state and requested mode. A private backup
failure uses a separate notification ID for each installation. A matching backup
clears that warning without announcing a migration.

### What the evidence check can establish

The read-only review reopens the current settings through HA discovery. It
requires exactly one association, an independent zone, the original digest,
the current revision, the same entry and automation, verified references and
the MQTT registry, device, entry and unique channel IDs. A stale revision or
replaced channel invalidates the comparison. The preview keeps the original
source separate from the user's saved overrides. Hardware and learned limits
must refer to that same binding and zone.

The offline matrix supplies a simulated association. The separate
[supervised provider](NC_COMMISSIONING.md) checks live HA registration
and requires physical verification by an administrator. Never synthesize one from MQTT prefixes, entity names
or a common broker. Real installation evidence must identify the physical
installation, zone, endpoint and any shared helpers before widening eligibility.
The test that changes a registry ID uses synthetic MQTT entities.

### Home Assistant compatibility

| HA version | Temporary YAML and registry | Managed configuration |
| --- | --- | --- |
| 2026.9.0 | Reload preserved the entity and unique ID in both entry orders. Runtime turn_on and turn_off are registered. | No automation create, update, delete, remove or recreate service was advertised. |
| 2026.12.2 | Same reload and runtime service checks. | Same service inventory. |

The probe lists services without invoking toggles. A registered toggle cannot
prove durable disablement. Both versions use an HTTP configuration editor
([2026.9.0](https://github.com/home-assistant/core/blob/2026.9.0/homeassistant/components/config/automation.py),
[2026.12.2](https://github.com/home-assistant/core/blob/2026.12.2/homeassistant/components/config/automation.py)).
Its existence does not establish integration-side edit permissions or guarantee
that recreated references survive. Treat YAML and managed removal as unsupported
on both versions. Leave existing automations untouched. In a simulated qualified
handoff without safe deletion, keep the disabled copy and report pending cleanup.

### Recovery checks

The subprocess matrix terminates before and after each of disable, activate,
delete, fence, recreate and enable. The parent reconstructs the independent
fake store and opens the SQLite journal again. It checks that an unconfirmed
operation is never issued twice. A confirmed deletion requires independent
absence evidence before reconstruction. Rollback must reproduce the exact
original, including the helper, ID, Unicode alias and explicit zero and false.

## NC2 through NC5

| Milestone | Additional offline checks | Remaining evidence |
| --- | --- | --- |
| NC2 | Expiry at admission and expiry of the separate return permit for Ask and Act. A refused return keeps the obligation open. | Physical pairing, outage behavior and independent device readback and restoration for each supported combination. |
| NC3 | Reject coincident curve endpoints and duplicate active controllers. Disabled copies cannot change the result when their order changes. | Per-function parity for remaining strategies and independent qualification of each writable role. |
| NC4 | Withhold unsupported extra hot water, room-only solar allocation to a tank, invalid residual energy and malformed held-out comparisons. | Representative matched outcomes, including actual comfort, tank reserve and recovery. No field savings claim. |
| NC5 | Persist an outstanding proposal before mock dispatch. Discard in-memory hold state on restart and still prevent a second writer. Report deferred, paused, cleanup, return and rollback status separately. | Supported migration APIs, equivalent authority, hardware matrix and release review. |

## P0 and P1 backend validation

These tests use Home Assistant's test environment, temporary SQLite databases
and a detached mock gateway. The reference blueprint calls fake services.
No replay grants control, changes the live mode or migrates a real automation.

| Source fixture | P0 lifecycle | P1 control and recovery |
| --- | --- | --- |
| ESPAltherma v1 standby | Monitor through setup, repeated updates, reload and unload. Refuse a borrowed v2 binding. | Reject Ask and Act migration. Keep the original automation. |
| ESPAltherma v2 ETVX12S23 | Read 31.4 °C from telemetry. Register a separate simulated RAM target. | Compare the absolute target with the configured weather curve. Request 28.4 → 29.4 °C and verify return to 28.4 °C. Refuse missing RAM evidence or invalid outdoor data. |
| P1/P2 EPRA12EAV3 bridge0 | Read 33 °C and reject the unavailable climate entity in the capture. | Substitute a test climate entity for the successful path. Request −1 → 0 K and verify return to −1 K. The bridge budget must exceed the configured minimum. |

All six setup orders share one MQTT configuration. Each installation keeps
its own source and database. Moving the selected device to a different
installation during admission must prevent the mock call. The companion
runner includes the individual sensor lifecycle and source outage tests.

For each simulated target, compare upward and downward steps with the
installed Comfort Trim blueprint. Run Ask and Act through the journal.
A lost transport acknowledgement can be resolved by independent feedback.
Missing or contradictory feedback, manual takeover or failed restoration
leaves the obligation open. Reopen the upgrade journal after interruption
and check that the legacy writer cannot resume with an unresolved return.

### Predictive comparisons

The 34 diagnostic exports provide starting snapshots. Fourteen permit a
matched comparison with simulated future conditions. The others have
missing inputs, insufficient reserve or enough stored heat to skip a start.
The named v1 and v2 samples have too little reserve. The P1/P2 sample has
enough for the 3 kWh draw. Raising the assumed draw to 3.1 kWh exercises
the comparison path.

Both schedules use the same assumed 200 L cylinder, 40 °C floor, 55 °C
target, weather, tariff and demand. Compare starts, energy, cost and reserve.
Reject an early draw that invalidates the comparison. Measured comfort,
energy savings and physical readback remain unverified.

## Reproduce

From the repository root in the test environment run

    python -m pytest --no-cov tests/test_1086_nc*.py
    bash scripts/check-nc-hardware.sh

In separate environments with the exact HA versions above and aiosqlite run

    PYTHONPATH=. python tests/ha_blueprint_binding_smoke.py

The process tests use temporary storage. No test needs an existing HA
configuration, a broker, a cloud account or an attached heat pump.
