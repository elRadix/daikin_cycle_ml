"""Issue #1160: sanitized diagnostic role schema, synthetic HA event timing."""

import json
from datetime import datetime
from pathlib import Path
from unittest.mock import AsyncMock

import pytest
import yaml
from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.daikin_cycle_ml.binary_sensor import _is_source_stale
from custom_components.daikin_cycle_ml.const import SOURCE_TYPE_MONOLITHIC, SOURCE_TYPE_P1P2
from custom_components.daikin_cycle_ml.coordinator import DataSnapshot, _AlertDelivery
from custom_components.daikin_cycle_ml.engine.status_report import build_rich_alert
from homeassistant.const import STATE_UNAVAILABLE, STATE_UNKNOWN
from homeassistant.core import HomeAssistant
from homeassistant.helpers import device_registry as dr
from homeassistant.helpers import entity_registry as er
from tests.test_coordinator_alerts import _bare_coord

ROOT = Path(__file__).parent.parent
CORPUS = ROOT / "tests" / "fixtures" / "diagnostics"
DOC = json.loads(next(CORPUS.glob("edla04ev3_1_41_0_*_undated.json")).read_text())


def _setup(hass: HomeAssistant, cut: str = "same"):
    mqtt = MockConfigEntry(domain="other" if cut == "foreign-domain" else "mqtt")
    mqtt.add_to_hass(hass)
    peer = MockConfigEntry(domain="mqtt")
    peer.add_to_hass(hass)
    devices, registry = dr.async_get(hass), er.async_get(hass)
    primary = devices.async_get_or_create(config_entry_id=mqtt.entry_id, identifiers={("mqtt", "primary")})
    foreign = devices.async_get_or_create(config_entry_id=peer.entry_id, identifiers={("mqtt", "foreign")})
    ids = list(DOC["source_resolution"]["mapping"].values())
    for i, eid in enumerate(ids):
        if i == 0 and cut == "unregistered":
            continue
        alternate = i == 0 and cut == "other-device"
        device = foreign if alternate else primary
        owner = peer if alternate or (i == 0 and cut == "other-config") else mqtt
        row = registry.async_get_or_create(
            "sensor", "other" if i == 0 and cut == "other-platform" else "mqtt",
            f"synthetic-{i}", suggested_object_id=eid.split(".", 1)[1], config_entry=owner,
            device_id=None if i == 0 and cut == "no-device" else device.id,
            disabled_by=er.RegistryEntryDisabler.USER if i == 0 and cut == "disabled" else None,
        )
        assert row.entity_id == eid
    c = _bare_coord()
    c.hass = hass
    c.source_type = SOURCE_TYPE_P1P2
    c.source_entity = None
    c.p1p2_map = dict(DOC["source_resolution"]["mapping"])
    c.p1p2_prefix = None
    c._source_resolution = {"mode": "p1p2", "mapping": c.p1p2_map}
    c._emit_alert = AsyncMock(return_value=_AlertDelivery(succeeded=True))
    c._record_detected_alert = AsyncMock()
    async def bounded_refresh(_label, task):
        await task

    c._bounded_refresh = bounded_refresh
    c._refresh_7d_rollups = AsyncMock(return_value=None)
    return c, ids


def _stage(hass, ids, value):
    for eid in ids:
        hass.states.async_set(eid, value)


def _clock():
    return datetime.now().timestamp()


def _sent(c):
    return [call.args[0] for call in c._emit_alert.await_args_list if call.args[0].alert_type == "source_stale"]


@pytest.mark.parametrize("source_only", [False, True])
async def test_quiet_p1p2_measurements_do_not_page_but_stay_stale(hass, freezer, source_only):
    c, ids = _setup(hass)
    _stage(hass, ids, "0")
    previous = _clock()
    fresh = DataSnapshot(last_success_ts=previous, source_entity_ids=tuple(ids))
    await c._async_dispatch_alerts(fresh, source_only=source_only)
    # Synthetic unchanged mapped HA values, not the reporter's MQTT packets.
    freezer.tick(180)
    snap = DataSnapshot(last_success_ts=previous, source_entity_ids=tuple(ids))
    assert _is_source_stale(snap, c)
    await c._async_dispatch_alerts(snap, source_only=source_only)
    assert not _sent(c), [alert.message for alert in _sent(c)]


@pytest.mark.parametrize("source_only", [False, True])
async def test_exact_unavailability_debounces_from_latest_transition_and_recovers(hass, freezer, source_only):
    c, ids = _setup(hass)
    _stage(hass, ids, "0")
    snap = DataSnapshot(last_success_ts=_clock())
    await c._async_dispatch_alerts(
        DataSnapshot(last_success_ts=snap.last_success_ts, source_entity_ids=tuple(ids)), source_only=source_only,
    )
    freezer.tick(300)
    _stage(hass, ids[:-1], STATE_UNAVAILABLE)
    freezer.tick(140)
    await c._async_dispatch_alerts(snap, source_only=source_only)
    assert not _sent(c)  # Partial availability is not an all-source outage.
    _stage(hass, ids[-1:], STATE_UNAVAILABLE)
    await c._async_dispatch_alerts(snap, source_only=source_only)
    assert not _sent(c)  # Old measurement age cannot skip the outage debounce.
    freezer.tick(121)
    c._emit_alert.return_value = _AlertDelivery(failed=frozenset({"persistent"}))
    await c._async_dispatch_alerts(snap, source_only=source_only)
    [alert] = _sent(c)
    assert alert.severity == "critical"
    assert "P1/P2 source unavailable in Home Assistant" in alert.message
    assert "ESPAltherma" not in alert.message and "monitoring is paused" not in alert.message
    assert "source_stale" in c._alert_retries
    freezer.tick(180)
    _stage(hass, ids[:1], STATE_UNKNOWN)
    await c._async_dispatch_alerts(snap, source_only=source_only)
    assert len(_sent(c)) == 1 and not c._alert_retries  # Unknown stops queued redelivery.
    _stage(hass, ids, "0")
    recovered = DataSnapshot(last_success_ts=_clock(), source_entity_ids=tuple(ids))
    assert not _is_source_stale(recovered, c)
    await c._async_dispatch_alerts(recovered, source_only=source_only)
    assert len(_sent(c)) == 1


@pytest.mark.parametrize("cut", [
    "unregistered", "other-device", "other-config", "other-platform", "no-device", "disabled",
    "foreign-domain", "automatic", "missing", "unknown", "cold", "wrong-mode", "single",
    "duplicate", "bad-map", "missing-map", "future", "mismatched-map",
])
async def test_unqualified_p1p2_source_does_not_page(hass, freezer, cut):
    c, ids = _setup(hass, cut)
    previous = _clock()
    _stage(hass, ids, "0")
    await c._async_dispatch_alerts(DataSnapshot(last_success_ts=previous, source_entity_ids=tuple(ids)), source_only=True)
    identity_should_pin = cut in {
        "automatic", "missing", "unknown", "cold", "wrong-mode", "single", "duplicate", "bad-map", "missing-map",
        "future", "mismatched-map", "future", "mismatched-map",
    }
    assert (getattr(c, "_p1p2_outage_scope", None) is not None) is identity_should_pin
    _stage(hass, ids, STATE_UNAVAILABLE)
    if cut == "automatic":
        c.p1p2_map = {}
    elif cut == "missing":
        hass.states.async_remove(ids[0])
    elif cut == "unknown":
        _stage(hass, ids[:1], STATE_UNKNOWN)
    elif cut == "cold":
        previous = 0
    elif cut == "future":
        previous += 1000
    elif cut == "mismatched-map":
        c._source_resolution["mapping"] = {"flow": ids[0], "outdoor": ids[1]}
    elif cut == "wrong-mode":
        c._source_resolution["mode"] = "monolithic"
    elif cut == "single":
        c._source_resolution["mapping"] = {"flow": ids[0]}
        c.p1p2_map = c._source_resolution["mapping"]
    elif cut == "duplicate":
        c._source_resolution["mapping"]["duplicate"] = ids[0]
    elif cut == "bad-map":
        c._source_resolution["mapping"]["bad"] = None
    elif cut == "missing-map":
        c._source_resolution.pop("mapping")
    freezer.tick(121)
    await c._async_dispatch_alerts(DataSnapshot(last_success_ts=previous), source_only=True)
    assert not _sent(c)


async def test_all_same_id_entities_rebound_mid_run_do_not_gain_outage_authority(hass, freezer):
    c, ids = _setup(hass)
    _stage(hass, ids, "0")
    previous = _clock()
    await c._async_dispatch_alerts(DataSnapshot(last_success_ts=previous, source_entity_ids=tuple(ids)), source_only=True)
    pinned = c._p1p2_outage_scope
    assert pinned is not None
    mqtt = MockConfigEntry(domain="mqtt")
    mqtt.add_to_hass(hass)
    device = dr.async_get(hass).async_get_or_create(config_entry_id=mqtt.entry_id, identifiers={("mqtt", "rebound")})
    registry = er.async_get(hass)
    for i, eid in enumerate(ids):
        registry.async_remove(eid)
        hass.states.async_remove(eid)
        row = registry.async_get_or_create(
            "sensor", "mqtt", f"rebound-{i}", suggested_object_id=eid.split(".", 1)[1],
            config_entry=mqtt, device_id=device.id,
        )
        assert row.entity_id == eid
    assert c._p1p2_outage_identity() != pinned and c._p1p2_outage_identity() is not None
    _stage(hass, ids, STATE_UNAVAILABLE)
    freezer.tick(121)
    await c._async_dispatch_alerts(DataSnapshot(last_success_ts=previous), source_only=True)
    assert not _sent(c) and c._p1p2_outage_scope == pinned


async def test_monolithic_outage_still_notifies_for_explicit_unavailability(hass, freezer):
    c, ids = _setup(hass)
    c.source_type = SOURCE_TYPE_MONOLITHIC
    c.source_entity = ids[0]
    _stage(hass, ids[:1], "0")
    snap = DataSnapshot(last_success_ts=_clock(), source_entity_ids=(ids[0],))
    await c._async_dispatch_alerts(snap, source_only=True)
    _stage(hass, ids[:1], STATE_UNAVAILABLE)
    freezer.tick(121)
    await c._async_dispatch_alerts(snap, source_only=True)
    [alert] = _sent(c)
    assert "ESPAltherma source unavailable in Home Assistant" in alert.message


async def test_p1p2_send_test_alert_uses_selected_source_copy(hass):
    c, _ = _setup(hass)
    c.data = DataSnapshot()
    message = await c.async_emit_test_alert("source_stale", ignore_filters=True)
    assert "P1/P2 source unavailable in Home Assistant" in message and "ESPAltherma" not in message
    assert _sent(c)[0].notif_id == "daikin_cycle_ml_test_source_stale"


@pytest.mark.parametrize("language, title", [
    ("en", "P1/P2 source unavailable"),
    ("nl", "P1/P2-bron niet beschikbaar"),
    ("fr", "Source P1/P2 indisponible"),
    ("it", "Sorgente P1/P2 non disponibile"),
])
def test_localized_p1p2_copy_and_bug_form(language, title):
    message = build_rich_alert("source_stale", "critical", {"source_type": "p1p2"}, language=language)
    assert title in message and "Home Assistant" in message and "ESPAltherma" not in message
    form = yaml.safe_load((ROOT / ".github/ISSUE_TEMPLATE/bug_report.yml").read_text())
    source = next(row for row in form["body"] if row.get("id") == "source_type")
    assert "P1/P2 MQTT bridge (P1P2MQTT)" in source["attributes"]["options"]
