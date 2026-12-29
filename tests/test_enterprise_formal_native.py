"""Formal-model trace witnesses: local Home Assistant and SQLite; no equipment."""
from __future__ import annotations

import json

import pytest

from tests.test_1653_trim_self_checked import blueprint, home, real_reload  # noqa:F401


@blueprint.HASS
@pytest.mark.usefixtures("real_reload")
async def test_return_requires_observation_after_return_marker(hass, home):  # noqa:F811
    h = await home()
    target, sensor = h.target, h.sensor
    await h.allow()
    row = await h.row()
    assert row.phase == "sending"
    before = json.loads(row.command)["before"]
    assert h.offset == before
    stamps = [hass.states.get(x).last_reported.timestamp() for x in (target, sensor)]
    await h.do("stop_unattended")
    await h.scan()
    row = await h.row()
    assert [hass.states.get(x).last_reported.timestamp() for x in (target, sensor)] == stamps
    assert row.phase == "returning" and row.command  # no post-return reading
    assert h.sent()[1:] == [before]
    h.freezer.tick(1)
    await h.scan()
    assert (await h.row()).phase == "returning" and (await h.row()).command
    await h.later(30, before)
    assert (await h.row()).phase == "restored" and not (await h.row()).command


@blueprint.HASS
@pytest.mark.usefixtures("real_reload")
async def test_outward_readback_predates_command_after_clock_rollback(hass, home):  # noqa:F811
    h = await home()
    await h.allow()
    row = await h.row()
    wanted = h.sent()[0]
    sent = json.loads(row.command)["sent"]
    # A clock rollback gives new-looking matching values older timestamps than
    # their durable command. Restore the clock before the native scan.
    h.freezer.tick(-1)
    h.offset = wanted
    h.show()
    assert hass.states.get(h.sensor).last_reported.timestamp() < sent
    h.freezer.tick(2)
    await h.scan()
    assert (await h.row()).phase == "sending"
    await h.later(30, wanted)
    assert (await h.row()).phase == "held"


@blueprint.HASS
@pytest.mark.usefixtures("real_reload")
async def test_retained_return_report_is_not_fresh_confirmation(hass, home):  # noqa:F811
    h = await home()
    before = h.offset
    await h.allow()
    await h.later(30, h.sent()[0])
    assert (await h.row()).phase == "held"
    await h.do("stop_unattended")
    await h.scan()
    row = await h.row()
    assert row.phase == "returning"
    h.freezer.tick(30)
    h.offset = before
    h.show()
    feedback = hass.states.get(h.sensor)
    hass.states.async_set(h.sensor, feedback.state, {**feedback.attributes, "retained": True}, force_update=True)
    await h.scan()
    assert (await h.row()).phase == "returning" and (await h.row()).command
    await h.later(30, before)
    assert (await h.row()).phase == "restored" and not (await h.row()).command


@blueprint.HASS
@pytest.mark.usefixtures("real_reload")
async def test_peer_liveness_cannot_confirm_precommand_offset(hass, home):  # noqa:F811
    """A fresh flow report is not a new independent offset observation."""
    from homeassistant.helpers import entity_registry as er

    h = await home()
    await h.allow()
    before = h.offset
    await h.do("stop_unattended")
    await h.scan()
    assert (await h.row()).phase == "returning"
    registry = er.async_get(hass)
    feedback = registry.async_get(h.sensor)
    peer = registry.async_get_or_create("sensor", "mqtt", "fixture_flow",
        config_entry=hass.config_entries.async_get_entry(feedback.config_entry_id),
        device_id=feedback.device_id).entity_id
    original = hass.states.get(h.sensor).last_reported.timestamp()
    h.freezer.tick(121)
    hass.states.async_set(peer, "17", force_update=True)
    # The unchanged offset is current by peer liveness, but its own report
    # still predates the durable return.
    assert hass.states.get(h.sensor).last_reported.timestamp() == original
    await h.scan()
    assert (await h.row()).phase == "returning"
    await h.later(30, before)
    assert (await h.row()).phase == "restored"
