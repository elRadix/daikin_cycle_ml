"""Shared pytest configuration for Daikin Cycle ML tests."""

from __future__ import annotations

import sys
from pathlib import Path

# CRITICAL: insert repo root BEFORE pytest_plugins triggers phcc,
# because phcc rewrites sys.path during plugin load and would
# otherwise drop the repo root (52b8g).
_ROOT = str(Path(__file__).resolve().parent.parent)
if _ROOT not in sys.path:
    sys.path.insert(0, _ROOT)

import pytest

pytest_plugins = ["pytest_homeassistant_custom_component"]


@pytest.fixture(autouse=True)
def auto_enable_custom_integrations(enable_custom_integrations):
    """Enable loading custom integrations in every test."""
    yield


@pytest.fixture(scope="session")
def _ha_writable_config_dir(tmp_path_factory):
    """Allocate writable HA storage under this pytest worker's temp root."""
    return str(tmp_path_factory.mktemp("ha-config"))


@pytest.fixture(autouse=True)
def _disable_options_reload(hass, _ha_writable_config_dir):
    """OptionsFlowWithReload triggers entry reload; skip in unit tests."""
    from unittest.mock import AsyncMock, patch

    # The plugin loads its bundled fixtures before this point. Only runtime
    # writes need isolation, including integration unload during teardown.
    hass.config.config_dir = _ha_writable_config_dir

    with (
        patch.object(
            hass.config_entries,
            "async_reload",
            new=AsyncMock(return_value=True),
        ),
        patch.object(
            hass.config_entries,
            "async_schedule_reload",
            new=lambda *a, **k: None,
        ),
    ):
        yield

@pytest.fixture
def patched_compat(monkeypatch):
    """v1.19.9 R647: shared fixture for build_compat_view patching."""
    import custom_components.daikin_cycle_ml.coordinator as coord_mod
    def _fake_build_compat(a):
        if isinstance(a, dict):
            return a.get("__test_attrs__", a)
        return {}
    monkeypatch.setattr(coord_mod, "build_compat_view", _fake_build_compat)


@pytest.fixture(autouse=True)
def _db_retry_waits_on_a_frozen_clock(request, monkeypatch):
    """#1572/#1917: frozen event-loop clocks cannot advance a DB retry timer.

    Let only the database retry pauses elapse in real time; keep all other
    frozen-clock behavior and actual SQLite contention unchanged.
    """
    if "freezer" not in request.fixturenames:
        return
    import asyncio
    import time

    try:
        from custom_components.daikin_cycle_ml.storage import dhw_samples
    except ImportError:  # the upgrade test starts from a release without it
        return

    async def pause(delay: float) -> None:
        await asyncio.to_thread(time.sleep, delay)

    monkeypatch.setattr(dhw_samples, "sleep", pause, raising=False)
    from custom_components.daikin_cycle_ml import coordinator, services_reports
    for module in (coordinator, services_reports):
        if hasattr(module, "_report_retry_sleep"):
            monkeypatch.setattr(module, "_report_retry_sleep", pause)


@pytest.fixture(autouse=True)
def _the_sun_shines(monkeypatch):
    """#1982: Solar boost measures the energy meters before it starts. Only its own tests have such meters."""
    from importlib.util import find_spec

    if find_spec("custom_components.daikin_cycle_ml.solar_now"):       # the upgrade tests start with an older version
        monkeypatch.setattr("custom_components.daikin_cycle_ml.solar_now.shines", lambda *_: True)


@pytest.fixture(autouse=True)
def mock_frontend_dependency(request):
    """Mark the frontend loaded for tests that set the integration up.

    manifest.json depends on ``frontend`` (the card is served and loaded
    by the integration); the test HA has no frontend package. Only tests
    that use ``hass`` are touched: requesting ``hass`` for every test
    would build a Home Assistant instance for each sync test too.
    """
    if "hass" not in request.fixturenames:
        return
    hass = request.getfixturevalue("hass")
    hass.config.components.add("frontend")
    hass.data.setdefault("frontend_extra_module_url", set())



@pytest.fixture
def at_noon():
    """Start the clock at today 12:00 local and let it run (#443).

    Tests that build cycles at "now - 1 h" and roll up "today" failed
    between 00:00 and 02:00 local: the cycle fell on yesterday. Use with
    ``pytestmark = pytest.mark.usefixtures("at_noon")``. ``tick=True``
    keeps the event loop and asyncio.sleep working.
    """
    import datetime as _dt

    from freezegun import freeze_time

    noon = _dt.datetime.now().replace(hour=12, minute=0, second=0, microsecond=0)
    with freeze_time(noon, tick=True) as frozen:
        yield frozen
