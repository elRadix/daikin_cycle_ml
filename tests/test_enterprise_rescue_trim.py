"""Rescue must preserve durable obligations and retry after journal faults."""
import sqlite3

import pytest

from custom_components.daikin_cycle_ml import native_trim_self as own
from custom_components.daikin_cycle_ml.native_autonomy import Mandate
from tests.test_1653_trim_self_checked import blueprint, home, real_reload  # noqa:F401

@blueprint.HASS
@pytest.mark.usefixtures("real_reload")
async def test_trim_rescue_journal_write_failure_retries(home, monkeypatch):
    h = await home()
    before = h.offset
    await h.allow()
    await h.later(30, h.sent()[0])
    row = await h.row()
    assert row.phase == "held"
    h.runtime.trim_checked = 0
    cls = type(h.runtime.journal)
    advance = cls.advance

    async def busy(*args, **kwargs):
        raise sqlite3.OperationalError("database is locked")

    monkeypatch.setattr(cls, "advance", busy)
    assert not await own.rescue(h.runtime)
    assert h.runtime.trim_checked == 0
    assert (await h.row()).phase == "held" and not Mandate.load(await h.row()).stopping
    assert h.sent() == [h.offset]
    monkeypatch.setattr(cls, "advance", advance)
    assert await own.rescue(h.runtime)
    assert (await h.row()).phase == "returning" and h.sent()[1:] == [before]
