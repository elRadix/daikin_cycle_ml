"""Signed Comfort Trim trial and unattended control on espaltherma. Kept as a separate CI scheduling unit."""

import pytest

from tests.test_1086_device_reports import check_signed_trim, check_supervised_signed_trial
from tests.test_1086_live_provider import V2, blueprint, real_reload  # noqa: F401

BACKEND = V2


@pytest.fixture(autouse=True)
def real_loop_clock(hass, monkeypatch, freezer):
    """Advance signed device timestamps without jumping asyncio deadlines."""
    from freezegun.api import real_monotonic

    monkeypatch.setattr(hass.loop, "time", real_monotonic)


@blueprint.HASS
@pytest.mark.usefixtures("real_reload")
@pytest.mark.parametrize("mode,signal", [("act", "release"), ("act", "rollback"), ("ask", "release")])
async def test_trim(hass, tmp_path, monkeypatch, freezer, hass_admin_user, mode, signal):
    await check_signed_trim(hass, tmp_path, monkeypatch, freezer, hass_admin_user, BACKEND, mode, signal)


@blueprint.HASS
@pytest.mark.usefixtures("real_reload")
@pytest.mark.parametrize("mode", ["ask", "act"])
async def test_supervised_signed_trial(hass, tmp_path, monkeypatch, freezer, mode):
    await check_supervised_signed_trial(hass, tmp_path, monkeypatch, freezer, BACKEND, mode)
