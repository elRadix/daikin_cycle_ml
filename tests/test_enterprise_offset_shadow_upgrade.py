"""Preserve an exact legacy passive association when quiet telemetry becomes optional."""

import json
from datetime import datetime
from pathlib import Path

import pytest

from custom_components.daikin_cycle_ml import native_offset_shadow as shadow
from custom_components.daikin_cycle_ml.engine.offset_shadow import Sample
from homeassistant.core import Context
from homeassistant.helpers import entity_registry as er
from tests.test_1651_onecta_first import site


@pytest.mark.parametrize("with_quiet", [True, False])
async def test_offset_shadow_upgrade_exact_legacy_binding(hass, monkeypatch, with_quiet):
    fixture = await site(hass, monkeypatch)
    registry = er.async_get(hass)
    origin = registry.async_get(fixture.own)
    config = hass.config_entries.async_get_entry(origin.config_entry_id)

    def sensor(domain, uid, value, attrs=None):
        entity = registry.async_get_or_create(
            domain,
            "mqtt",
            uid,
            config_entry=config,
            device_id=origin.device_id,
        ).entity_id
        hass.states.async_set(entity, value, attrs or {})
        return entity

    sensor("sensor", "espaltherma_operation_mode", "Heating")
    outdoor = sensor(
        "sensor", "espaltherma_r1toutdoor_air_temp", "3", {"unit_of_measurement": "°C"}
    )
    water = sensor("sensor", "espaltherma_lw_setpoint_main", "36", {"unit_of_measurement": "°C"})
    sensor("binary_sensor", "espaltherma_defrost_operation", "off")
    quiet = sensor("binary_sensor", "espaltherma_low_noise_control", "off")
    hass.states.async_set(fixture.offset, "0", {"unit_of_measurement": "K"})

    # The 772ba543 implementation included this exact entity at the end of the
    # fingerprint. Reintroduce its mapping only when making the legacy receipt.
    with monkeypatch.context() as legacy:
        legacy.setitem(shadow._LOCAL, "quiet", ("binary_sensor", {"espaltherma_low_noise_control"}))
        old = shadow.bind(hass, fixture.entry, fixture.offset)
    new = shadow.bind(hass, fixture.entry, fixture.offset)
    assert old is not None and new is not None and old.signature != new.signature
    settings = {
        "enabled": True,
        "target": fixture.offset,
        "signature": old.signature,
        **dict(zip(shadow.FIELDS, [-15, 20, 45, 28, 20, 60])),
    }
    hass.config_entries.async_update_entry(
        fixture.entry, options={**fixture.entry.options, shadow.KEY: settings}
    )
    if not with_quiet:
        registry.async_remove(quiet)
    else:
        hass.states.async_set(quiet, "unavailable")  # no quiet report is required now
    now = max(hass.states.get(water).last_reported.timestamp(), datetime.now().timestamp()) + 0.1
    result, _ = shadow.sample(hass, fixture.entry, fixture.entry.options[shadow.KEY], now)
    if with_quiet:
        assert isinstance(result, Sample)
    else:
        # Without the original entity identity the old receipt cannot be proved.
        assert result == "pairing"
    current = {**settings, "signature": new.signature}
    assert isinstance(shadow.sample(hass, fixture.entry, current, now)[0], Sample)
    assert (
        shadow.sample(hass, fixture.entry, {**current, "signature": "foreign"}, now)[0] == "pairing"
    )
    assert shadow.sample(hass, fixture.entry, {**current, "signature": None}, now)[0] == "pairing"
    if with_quiet:
        duplicate = sensor("binary_sensor", "ESPALTHERMA_LOW_NOISE_CONTROL", "off")
        assert shadow.sample(hass, fixture.entry, settings, now + 1)[0] == "pairing"
        assert isinstance(shadow.sample(hass, fixture.entry, current, now + 1)[0], Sample)
        registry.async_remove(duplicate)
        assert isinstance(shadow.sample(hass, fixture.entry, settings, now + 1)[0], Sample)
        registry.async_remove(quiet)
        other = fixture.device("Other ESP", "foreign-esp")
        fixture.role(other, "binary_sensor", "espaltherma_low_noise_control", "remote_quiet", "off")
        assert shadow.sample(hass, fixture.entry, settings, now + 1)[0] == "pairing"
        assert isinstance(shadow.sample(hass, fixture.entry, current, now + 1)[0], Sample)
        sensor("binary_sensor", "ESPALTHERMA_LOW_NOISE_CONTROL", "off")
        assert shadow.sample(hass, fixture.entry, settings, now + 1)[0] == "pairing"
    hass.states.async_set(
        outdoor,
        "3",
        {"unit_of_measurement": "°C"},
        context=Context(user_id="manual"),
        force_update=True,
    )
    assert shadow.sample(hass, fixture.entry, current, now + 1)[0] == "stale"


@pytest.mark.parametrize("language", ["en", "nl", "de", "fr", "it", "pl"])
def test_all_passive_shadow_reason_labels_exist(language):
    base = Path(__file__).parents[1] / "custom_components/daikin_cycle_ml"
    template = json.loads((base / "strings.json").read_text())["common"]
    labels = json.loads((base / "translations" / f"{language}.json").read_text())["common"]
    for reason in (
        "disabled",
        "waiting",
        "correlated",
        "unconfirmed",
        "pairing",
        "onecta",
        "stale",
        "incomplete",
        "not_heating",
        "defrost",
        "limits",
    ):
        key = f"offset_shadow_{reason}"
        assert template[key] and labels[key] and labels[key] != reason
