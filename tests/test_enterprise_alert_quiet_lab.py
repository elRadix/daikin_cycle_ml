"""HA fixture matrix: alert delivery and safe Quiet Hours return, never live controls."""

from dataclasses import asdict, replace
from datetime import datetime
from types import SimpleNamespace
from unittest.mock import AsyncMock
from zoneinfo import ZoneInfo

import pytest
from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.daikin_cycle_ml import coordinator as co
from custom_components.daikin_cycle_ml.const import ALERT_GROUP_MAP, DOMAIN
from custom_components.daikin_cycle_ml.engine.notification_engine import BINARY_ALERT_MAP
from custom_components.daikin_cycle_ml.native_actions import plan
from custom_components.daikin_cycle_ml.native_fleet import State, execute
from custom_components.daikin_cycle_ml.native_notification_center import Entry
from custom_components.daikin_cycle_ml.native_profiles import MILD, SCHEDULE
from custom_components.daikin_cycle_ml.native_provider import Blocked
from homeassistant.helpers.storage import Store
from homeassistant.util import dt as dt_util
from tests.test_1086_fleet import make
from tests.test_1086_profiles import native
from tests.test_coordinator_alerts import _bare_coord

ZONE = ZoneInfo("Europe/Brussels")
STAMP = datetime(2027, 1, 7, 23, 0, tzinfo=ZONE).timestamp()


def actual_alert_coord(hass, options):
    c = _bare_coord(
        {"persistent_enabled": False, "notify_service": "notify.fixture_alert", **options}
    )
    entry = MockConfigEntry(domain=DOMAIN, title="Fixture pump", options=c.options)
    entry.add_to_hass(hass)
    c.entry = entry
    c.hass = hass
    c.db = None
    c._alert_store = None
    c._notify_fail_streak = 0
    c._notify_fail_target = ""
    c._notify_fail_logged = set()
    c._rollups_7d_ts = STAMP
    c._build_alert_context = lambda snap: {}
    c._boiler_kwargs_for_alerts = dict
    c._resolve_cop_sample_mode = lambda *args: "heating"
    delivered = []

    async def notify(call):
        delivered.append(call.data["message"])

    hass.services.async_register("notify", "fixture_alert", notify)
    return c, delivered


@pytest.mark.parametrize("alert_type", sorted(BINARY_ALERT_MAP))
@pytest.mark.parametrize(
    "policy", ["normal", "per_alert_off", "group_off", "quiet", "recent_repeat"]
)
async def test_every_binary_alert_actual_delivery_policy(hass, monkeypatch, alert_type, policy):
    await hass.config.async_set_time_zone("Europe/Brussels")
    monkeypatch.setattr(co, "time", SimpleNamespace(time=lambda: STAMP))
    opts = {}
    if policy == "per_alert_off":
        opts[f"alert_enabled_{alert_type}"] = False
    if policy == "group_off":
        opts[f"alert_group_{ALERT_GROUP_MAP[alert_type]}"] = False
    if policy == "quiet":
        opts.update(quiet_hours_enabled=True, quiet_hours_start="22:00", quiet_hours_end="07:00")
    c, delivered = actual_alert_coord(hass, opts)
    c._alert_binary_states = lambda snap: {alert_type: True}
    if policy == "recent_repeat":
        c._last_alert_sent[alert_type] = STAMP - 1
    await c._async_dispatch_alerts(co.DataSnapshot())
    await hass.async_block_till_done()
    allowed = policy == "normal" or (
        policy == "quiet" and BINARY_ALERT_MAP[alert_type][1] == "critical"
    )
    assert len(delivered) == int(allowed)


@pytest.mark.parametrize(
    "params",
    [
        {"cop": float("nan"), "samples_today": 100},
        {"cop": -float("inf"), "samples_today": 100},
        {"cop": False, "samples_today": 100},
        {"cop": 1.0, "samples_today": "100"},
        {"cop": 1.0, "samples_today": float("nan")},
        {"cop": 1.0, "samples_today": 100},
    ],
)
async def test_standalone_cop_alert_rejects_malformed_measurements(hass, params):
    c, delivered = actual_alert_coord(hass, {})
    await c._maybe_notify_cop_low(STAMP, params)
    await hass.async_block_till_done()
    assert len(delivered) == int(params == {"cop": 1.0, "samples_today": 100})


@pytest.mark.parametrize(
    "key,value",
    [
        ("betrouwbaarheid", float("nan")),
        ("besparing_cop_pct", float("inf")),
        ("comfort_impact", float("nan")),
        pytest.param("comfort_impact", "unknown", id="unknown-impact"),
        pytest.param("besparing_cop_pct", 10**400, id="out-of-range-savings"),
        ("betrouwbaarheid", True),
        ("besparing_cop_pct", 12.0),
    ],
)
async def test_standalone_curve_alert_rejects_malformed_model_evidence(hass, key, value):
    c, delivered = actual_alert_coord(hass, {})
    advice = {
        "state": "lower_lwt",
        "step_c": 2,
        "betrouwbaarheid": 0.99,
        "besparing_cop_pct": 12.0,
        "comfort_impact": 0.0,
        "samples": 50,
    }
    advice[key] = value
    await c._maybe_notify_stooklijn(STAMP, advice)
    await hass.async_block_till_done()
    assert len(delivered) == int(key == "besparing_cop_pct" and value == 12.0)


@pytest.mark.parametrize("bad", [None, [], ["invalid"], "wrong shape"])
async def test_invalid_alert_dedup_store_shape_recovers_without_raising(hass, bad):
    c, _ = actual_alert_coord(hass, {})
    store = Store(hass, co.ALERT_STORE_VERSION, f"{co.ALERT_STORE_KEY}.{c.entry.entry_id}")
    await store.async_save({"data": {"last_sent": bad}})
    await c.async_setup_alert_persistence()
    assert c._last_alert_sent == {}


@pytest.mark.parametrize("mode", ["act", "ask"])
@pytest.mark.parametrize(
    "bad_frame", [{"room_c": None}, {"outdoor_c": None}, {"room_c": "unknown"}]
)
async def test_explicit_stop_can_restore_held_quiet_selector_without_room_telemetry(
    hass, tmp_path, monkeypatch, mode, bad_frame
):
    monkeypatch.setattr(dt_util, "as_local", lambda utc: utc.astimezone(ZONE))
    site = await make(hass, tmp_path, MILD)
    item = native(SCHEDULE, quiet_hours="22:00-06:00", target_temp=20)
    frame = replace(site.live.conditions.frame, observed=STAMP, elapsed_minutes=90)
    conditions = replace(site.live.conditions, frame=frame)
    (change,) = plan(item, conditions, STAMP)
    state = State(
        "site", phase="standalone", changes=[asdict(change)], count=1, held_since=STAMP - 1800
    )
    port = AsyncMock()
    held = replace(conditions, readings=(change.after,), frame=replace(frame, **bad_frame))
    live = replace(
        site.live,
        conditions=held,
        legacy="standalone",
        mode=mode,
        rollback=True,
        stopping=True,
        permitted=False,
    )
    assert await execute(live, item, state, port, STAMP, AsyncMock()) == "returning"
    port.send.assert_awaited_once_with(*change.service(True))


@pytest.mark.parametrize("mode", ["advise", "plan", "ask", "act"])
async def test_native_queued_notice_obeys_quiet_at_actual_delivery(hass, monkeypatch, mode):
    from custom_components.daikin_cycle_ml import native_notification_center as module
    from tests.test_1725_notification_policy import _center

    center, delivered = _center(hass, monkeypatch)
    await hass.config.async_set_time_zone("Europe/Brussels")
    hass.config_entries.async_update_entry(
        center.entry,
        options={
            **center.entry.options,
            "quiet_hours_enabled": True,
            "quiet_hours_start": "22:00",
            "quiet_hours_end": "07:00",
        },
    )
    before = datetime(2027, 1, 7, 21, 59, 59, tzinfo=ZONE).timestamp()
    clock = [before]
    monkeypatch.setattr(module, "time", SimpleNamespace(time=lambda: clock[0]))

    async def delayed(*args):
        clock[0] = before + 2
        return "/dashboard/heating"

    monkeypatch.setattr(module.native_notification_link, "link", delayed)
    notice = Entry(
        mode, "confirmed" if mode == "act" else "proposed", before, feature="smart_hot_water"
    )
    try:
        # A local mock notify service is the only destination.
        await center.send(notice, "", False)
        await hass.async_block_till_done()
        assert bool(delivered) is (mode in ("ask", "act"))
        if mode in ("advise", "plan"):
            assert notice.channels["quiet_hours"] == "suppressed"
    finally:
        center.close()


@pytest.mark.parametrize("alert_type", ["short_run", "source_stale"])
@pytest.mark.parametrize("changed", ["clock", "switch"])
async def test_alert_policy_rechecked_after_history_write(hass, monkeypatch, alert_type, changed):
    await hass.config.async_set_time_zone("Europe/Brussels")
    before = datetime(2027, 1, 7, 21, 59, 59, tzinfo=ZONE).timestamp()
    clock = [before]
    monkeypatch.setattr(co, "time", SimpleNamespace(time=lambda: clock[0]))
    c, delivered = actual_alert_coord(
        hass,
        {"quiet_hours_enabled": True, "quiet_hours_start": "22:00", "quiet_hours_end": "07:00"},
    )
    c._alert_binary_states = lambda snap: {alert_type: True}

    async def delayed(*args):
        if changed == "clock":
            clock[0] += 2
        else:
            c.options[f"alert_enabled_{alert_type}"] = False

    c._record_detected_alert = delayed
    await c._async_dispatch_alerts(co.DataSnapshot())
    await hass.async_block_till_done()
    assert bool(delivered) == (changed == "clock" and BINARY_ALERT_MAP[alert_type][1] == "critical")


async def test_alert_store_keeps_valid_timestamp_but_rejects_bool(hass):
    c, _ = actual_alert_coord(hass, {})
    store = Store(hass, co.ALERT_STORE_VERSION, f"{co.ALERT_STORE_KEY}.{c.entry.entry_id}")
    await store.async_save(
        {"data": {"last_sent": {"cop_low": STAMP, "short_run": True, "short_off": "wrong"}}}
    )
    await c.async_setup_alert_persistence()
    assert c._last_alert_sent == {"cop_low": STAMP}


@pytest.mark.parametrize("reason", ["reserve", "readback", "stale"])
async def test_missing_telemetry_does_not_weaken_selector_return_gates(
    hass, tmp_path, monkeypatch, reason
):
    monkeypatch.setattr(dt_util, "as_local", lambda utc: utc.astimezone(ZONE))
    site = await make(hass, tmp_path, MILD)
    item = native(SCHEDULE, quiet_hours="22:00-06:00", target_temp=20)
    frame = replace(site.live.conditions.frame, observed=STAMP, elapsed_minutes=90)
    conditions = replace(site.live.conditions, frame=frame)
    (change,) = plan(item, conditions, STAMP)
    state = State(
        "site", phase="standalone", changes=[asdict(change)], count=1, held_since=STAMP - 1800
    )
    port = AsyncMock()
    held = replace(conditions, readings=(change.after,), frame=replace(frame, room_c=None))
    live = replace(
        site.live,
        conditions=held,
        legacy="standalone",
        mode="act",
        rollback=True,
        stopping=True,
        permitted=False,
    )
    if reason == "reserve":
        live = replace(live, reserve=0)
        expected = "return_reserve"
    elif reason == "readback":
        live = replace(live, proven=False)
        expected = "cloud_check"
    else:
        live = replace(
            live,
            rollback=False,
            stopping=False,
            conditions=replace(held, frame=replace(held.frame, observed=STAMP - 3600)),
        )
        expected = "protected"
    with pytest.raises(Blocked, match=expected):
        await execute(live, item, state, port, STAMP, AsyncMock())
    port.send.assert_not_awaited()


@pytest.mark.parametrize(
    "channel", ["mobile_failed", "mobile_then_telegram", "telegram_then_notify", "notify_failed"]
)
async def test_quiet_boundary_does_not_send_another_channel_or_fallback(hass, monkeypatch, channel):
    from custom_components.daikin_cycle_ml import native_notification_center as module
    from tests.test_1725_notification_policy import _center

    center, delivered = _center(hass, monkeypatch)
    await hass.config.async_set_time_zone("Europe/Brussels")
    before = datetime(2027, 1, 7, 21, 59, 59, tzinfo=ZONE).timestamp()
    clock = [before]
    monkeypatch.setattr(module, "time", SimpleNamespace(time=lambda: clock[0]))
    monkeypatch.setattr(
        module.native_notification_link, "link", AsyncMock(return_value="/dashboard/heating")
    )
    opts = {"quiet_hours_enabled": True, "quiet_hours_start": "22:00", "quiet_hours_end": "07:00"}
    if channel.startswith("mobile"):
        opts["native_notify_mobile"] = "notify.fixture_notices"
    if channel in ("mobile_then_telegram", "telegram_then_notify"):
        opts.update(
            native_notify_telegram_event="event.fixture_telegram", native_notify_telegram_chat=123
        )
    hass.config_entries.async_update_entry(center.entry, options={**center.entry.options, **opts})
    center.settings = module.Settings.read(center.entry.options)

    async def delayed(*args):
        clock[0] = before + 2
        return not channel.endswith("failed")

    monkeypatch.setattr(center.channels, "async_send", AsyncMock(side_effect=delayed))
    if channel == "notify_failed":
        monkeypatch.setattr(module, "async_send_notification", AsyncMock(side_effect=delayed))
    notice = Entry("advise", "proposed", before, feature="smart_hot_water")
    try:
        await center.send(notice, "", False)
        await hass.async_block_till_done()
        assert delivered == []
        assert notice.channels["quiet_hours"] == "suppressed"
        assert "home_assistant" not in notice.channels
        if channel != "notify_failed":
            center.channels.async_send.assert_awaited_once()
        expected = (
            "mobile"
            if channel.startswith("mobile")
            else "telegram"
            if channel.startswith("telegram")
            else "notify"
        )
        assert notice.channels[expected] == ("failed" if channel.endswith("failed") else "sent")
    finally:
        center.close()
