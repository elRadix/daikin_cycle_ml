"""A broken read-only checklist must not change actual admission decisions."""
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock

from custom_components.daikin_cycle_ml import native_enrollment as enrollment, native_routes
from custom_components.daikin_cycle_ml.native_profiles import SUN
from custom_components.daikin_cycle_ml.native_provider import Blocked


async def test_diagnostic_error_preserves_independent_feedback_gate(monkeypatch):
    runtime = SimpleNamespace(
        hass=SimpleNamespace(async_add_executor_job=AsyncMock(return_value={})),
        journal=object(), entry=object(), function_reviews={},
        tracker=SimpleNamespace(coordinator=object()), live=SimpleNamespace(field=SimpleNamespace(sources={})),
    )
    adapter = SimpleNamespace(item=object(), route_scope="reviewed", local=set())
    monkeypatch.setattr(enrollment, "NativeAdapter", Mock(return_value=adapter))
    checklist = Mock(side_effect=TypeError("malformed route checklist"))
    monkeypatch.setattr(native_routes, "route_options", checklist)
    read = Mock(side_effect=Blocked("qualification_required"))
    monkeypatch.setattr(enrollment.Adapter, "read", read)
    archive = {SUN: {"original": None, "current": {"mode": "act"}, "scope": "reviewed"}}
    view = {"profiles": {SUN: {"scope": "reviewed", "reason": ""}}, "revision": 7}
    ports, errors = {}, {}
    await enrollment.prepare(runtime, object(), archive, view, ports, errors, False)
    checklist.assert_called_once()
    read.assert_called_once_with(adapter)
    assert errors == {SUN: "qualification_required"}
    assert runtime.function_reviews[SUN] == {"revision": 7, "route_options": []}
    assert not ports and not runtime.enrolled
