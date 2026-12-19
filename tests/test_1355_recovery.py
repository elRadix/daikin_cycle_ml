"""Interrupt each ownership operation on either side of the external effect."""
from contextlib import closing
from dataclasses import replace
import sqlite3

import pytest

from custom_components.daikin_cycle_ml.native_archive import offline_config, recover
from custom_components.daikin_cycle_ml.native_fleet import obligations
from tests.test_1086_fleet import CASES, CURVE, Installation, make

EDITS = (
    ("disable", "disabling", "native"),
    ("remove_disabled", "deleting", "removed"),
    ("recreate_disabled", "recreating", "handback_pending"),
    ("enable", "enabling", "restored"),
)


@pytest.mark.parametrize("name", CASES)
@pytest.mark.parametrize("delivered", [False, True])
async def test_reopen_each_edit(hass, tmp_path, name, delivered):
    site = await make(hass, tmp_path, name)
    def snapshot():
        with closing(sqlite3.connect(site.journal.path)) as db:
            args = db, site.journal.entry, site.live.scope
            return recover(*args)["original"], offline_config(*args)

    original, expanded = await hass.async_add_executor_job(snapshot)
    assert original == site.original
    for index, (action, pending, confirmed) in enumerate(EDITS):
        operation = site.legacy
        log = []

        async def interrupt(kind, archive):
            assert kind == action
            log.append(archive)
            if delivered:
                await operation(kind, archive)
            raise OSError("process interrupted")

        site.legacy = interrupt
        assert await site.run(cleanup=index > 0, rollback=index >= 2) == "recovery_required"
        assert len(log) == 1 and not site.calls
        assert (await hass.async_add_executor_job(obligations, site.journal))[name] == pending
        restart = Installation(hass, replace(site.journal), site.item, site.original, site.live)
        assert await restart.run(independent=False) == "unqualified"
        if not delivered:
            # Unknown delivery must never reissue an edit. Simulate a delayed
            # completion from the existing owner after the process restart.
            assert await restart.run(independent=True) == "handoff_unconfirmed"
            assert await restart.run() == "handoff_unconfirmed"
            assert not restart.history
            await operation(action, log[0])
            restart.live = site.live
        assert await restart.run(independent=True) == confirmed
        assert not restart.calls and not restart.history
        assert site.history == [action]
        if action == "recreate_disabled":
            saved, _ = await hass.async_add_executor_job(snapshot)
            assert saved == original
            expected = dict(expanded)
            if name != CURVE:
                expected["initial_state"] = False
            assert site.recreated.keys() == expected.keys()
            for field in ("alias", "id", "initial_state"):
                assert site.recreated.get(field) == expected.get(field)
        site = restart
    assert await site.run() == "restored"
    assert not site.calls and not site.history


@pytest.mark.parametrize("timeout", [False, True])
async def test_uncertain_command_stays_in_recovery(hass, tmp_path, timeout):
    site = await make(hass, tmp_path)
    await site.start()
    assert await site.run() == "sending"
    if timeout:
        site.now += 121
        c = site.live.conditions
        assert await site.run(conditions=replace(c, frame=replace(c.frame, observed=site.now))) == "readback_timeout"
    else:
        site.observe("cool")
        assert await site.run() == "recovery"
    phases = await hass.async_add_executor_job(obligations, replace(site.journal))
    assert phases[site.item.feature] == "recovery"
    assert await site.run(rollback=True) == "recovery_required"
    assert len(site.calls) == 1 and site.history == ["disable"]
