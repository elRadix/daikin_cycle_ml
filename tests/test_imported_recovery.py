"""Imported actuator identity and durable handback on simulated equipment (#1355)."""
import asyncio
import multiprocessing
from dataclasses import replace

import pytest

from custom_components.daikin_cycle_ml.native_fleet import sweep
from custom_components.daikin_cycle_ml.native_journal import Journal
from custom_components.daikin_cycle_ml.native_profiles import HOT, PRICE, SUN
from tests.test_1086_fleet import CASES, make


@pytest.mark.parametrize("name", [SUN, PRICE, HOT])
@pytest.mark.parametrize("reference", ["", "number.other_pump"])
async def test_import_identity_before_disable(hass, tmp_path, name, reference):
    installation = await make(hass, tmp_path, name, settings={"control_entity": reference})
    if reference:
        assert await installation.run() == "unsupported_mapping"
        assert installation.live.legacy == "enabled"
        assert not installation.history and not installation.calls
    else:
        await installation.start()
        assert await installation.run() == "sending"
        assert installation.calls[0][1]["entity_id"] == CASES[name][3][0]


def check_pending(path, entry, profiles, name, live, now):
    """Start with only the on-disk database and unchanged device observations."""
    class Executor:
        async def async_add_executor_job(self, fn, *args):
            return await asyncio.to_thread(fn, *args)

    class ReadOnly:
        def read(self):
            return live

        async def send(self, *args):
            raise AssertionError("a pending return must never be replayed")

        async def legacy(self, *args):
            raise AssertionError("handback requires fresh confirmation")

    journal = Journal(Executor(), path, entry)
    result = asyncio.run(sweep(journal, profiles, {name: ReadOnly()}, now))
    assert result[name] == "waiting_readback"
    from custom_components.daikin_cycle_ml.native_acceptance import route_cycles
    with pytest.raises(ValueError, match="pending"):
        route_cycles(journal, name, live, 0)


def reopen(*args):
    worker = multiprocessing.get_context("spawn").Process(target=check_pending, args=args)
    worker.start()
    try:
        worker.join(60)
        assert worker.exitcode == 0
    finally:
        if worker.is_alive():
            worker.terminate()
            worker.join()
        worker.close()


@pytest.mark.parametrize("name", [PRICE, HOT, SUN])
async def test_named_target_return_across_process(hass, tmp_path, name):
    _, _, _, (target,), original, expected = CASES[name]
    s = await make(hass, tmp_path, name, settings={"control_entity": target})
    assert await s.run(independent=False) == "unqualified"
    assert not s.history and not s.calls
    s.live = replace(s.live, independent=True)
    await s.start()
    assert await s.run() == "sending"
    assert s.calls == [("number.set_value", {"entity_id": target, "value": expected[0]})]
    s.observe()
    assert await s.run() == "confirmed"
    assert await s.run() == "holding"
    assert await s.run(rollback=True) == "returning"
    assert s.calls[-1] == ("number.set_value", {"entity_id": target, "value": original[0]})
    assert s.history == ["disable"]
    await hass.async_add_executor_job(
        reopen, s.journal.path, s.journal.entry, s.profiles, name, s.live, s.now,
    )
    s.observe()
    assert await s.run() == "confirmed"
    assert await s.run() == "enabling"
    assert await s.run() == "restored"
    assert s.history == ["disable", "enable"]
    assert s.live.conditions.readings == original and len(s.calls) == 2


@pytest.mark.parametrize("name", CASES)
async def test_restart_after_first_dispatch_in_both_directions(hass, tmp_path, name):
    """A fresh HA-independent process sees the intent before any device reply."""
    s = await make(hass, tmp_path, name)
    initial = s.live.conditions.readings
    await s.start()
    for returning in (False, True):
        assert await s.run(rollback=returning) == ("returning" if returning else "sending")
        await hass.async_add_executor_job(
            reopen, s.journal.path, s.journal.entry, s.profiles, name, s.live, s.now,
        )
        assert await s.run() == "waiting_readback"
        assert s.history == ["disable"] and len(s.calls) == 1 + int(returning)
        s.observe()
        assert await s.run() == "confirmed"
    assert s.live.conditions.readings == initial
    assert await s.run() == "enabling"
    assert await s.run() == "restored"
    assert s.history == ["disable", "enable"] and len(s.calls) == 2
