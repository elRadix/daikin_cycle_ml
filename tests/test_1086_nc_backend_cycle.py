"""One fake selector per writable backend through the detached NC0 gateway."""
from dataclasses import replace

import pytest

from custom_components.daikin_cycle_ml.engine.native_trim_advice import offset_advice
from custom_components.daikin_cycle_ml.engine.native_trim_preferences import preview_trim
from tests.native_backend_replay import P12, V2, channel
from tests.native_mock_journal import RestorePhase
from tests.native_trim_replay import replay
from tests.test_1086_nc_hardware_replay import silent_bus  # noqa: F401


@pytest.mark.parametrize("backend", [P12, V2])
@pytest.mark.parametrize("mode", ["ask", "act"])
@pytest.mark.parametrize("cut", ["exact", "lost", "manual", "legacy", "sibling", "reserve", "off", "pause", "stale",
                                 "incomplete", "backtest", "early", "unscored", "defrost", "expired", "expired_return",
                                 "no_feedback", "contrary", "takeover", "spent", "unrestored"])
@pytest.mark.usefixtures("silent_bus")
async def test_gateway_cycle(hass, tmp_path, backend, mode, cut):
    data = channel(backend, mode)
    calls, state = await replay(hass, tmp_path, mode, cut, installation_data=data)
    if cut in ("exact", "lost"):
        assert calls == 2 and not state.in_flight
        (row,) = state.rows
        assert row.restore.phase is RestorePhase.RELEASED
        assert row.restore.released_reading.value == data[2].offset
        assert row.action.wanted.magnitude == (29.4 if backend == V2 else 0)
        assert row.action.wanted.unit is data[2].limits.unit
        assert row.marker_scope.binding == data[1].binding
    elif cut in ("no_feedback", "contrary", "takeover", "expired_return", "spent", "unrestored"):
        assert state.in_flight and calls == (2 if cut == "unrestored" else 1)
    else:
        assert calls == 0


@pytest.mark.parametrize("backend", [P12, V2])
def test_role_and_source_guards(backend):
    installed, selected, sample = channel(backend, "ask")
    plan = preview_trim((installed,), selected)
    other = channel(P12 if backend == V2 else V2, "ask")[2]
    assert offset_advice(plan, other, sample.observed) is None
    bad = ([{"bridge_budget": x} for x in (None, 19, 20, True, 101)] if backend == P12 else
           [{"ram_only": False}, {"outdoor_c": None}, {"outdoor_c": float("nan")}, {"outdoor_c": 90},
            {"offset": replace(sample.offset, magnitude=51)}])
    for change in bad:
        assert offset_advice(plan, replace(sample, **change), sample.observed) is None
    assert offset_advice(plan, replace(sample, room_c=22), sample.observed).magnitude == sample.offset.magnitude - 1


@pytest.mark.parametrize("backend", [P12, V2])
@pytest.mark.parametrize("room", [20, 22])
async def test_offline_trim_matches_installed_blueprint(hass, tmp_path, freezer, backend, room):
    """Only HA test doubles receive the reference blueprint's service requests."""
    from tests import test_574_blueprints as bp

    freezer.move_to("2026-12-10 09:01:15")
    installed, selected, sample = channel(backend, "act")
    sample = replace(sample, room_c=room)
    candidate = offset_advice(preview_trim((installed,), selected), sample, sample.observed)
    if backend == P12:
        hass.states.async_set(selected.target, "heat", {"temperature": sample.offset.magnitude})
        budget = "number.bridge0_bridge_write_budget"
        hass.states.async_set(budget, str(sample.bridge_budget))
        controls = bp._ctl(backends=[P12], p1p2={"lwt_offset": selected.target, "write_budget": budget})
        service, key = "climate.set_temperature", "temperature"
    else:
        hass.states.async_set(selected.target, str(sample.offset.magnitude))
        controls = bp._ctl(backends=[V2], espaltherma_v2={"lwt_target": selected.target})
        service, key = "number.set_value", "value"
    freezer.tick(14400)
    attrs = bp._automation_attrs(automation={"room_c": room, "lw_setpoint_c": sample.water_c,
                                            "outdoor_c": sample.outdoor_c}, controls=controls)
    calls = await bp._setup(hass, tmp_path, bp.TRIM, dict(installed.inputs), attrs)
    try:
        await bp._run(hass)
        assert [c.data[key] for c in calls[service]] == [candidate.magnitude]
        assert not calls["number.set_value" if backend == P12 else "climate.set_temperature"]
    finally:
        await bp._stop(hass)


@pytest.mark.parametrize("mode", ["ask", "act"])
def test_v1_never_inherits_a_writable_migration(mode):
    from tests.native_backend_replay import V1
    from tests.native_mock_trim_migration import Backup, Unverified

    for other in (P12, V2):
        installed, selected, _ = channel(other, mode)
        original = {"id": "bp", "use_blueprint": {"path": installed.path, "input": installed.inputs}}
        binding = replace(selected.binding, endpoint=replace(selected.binding.endpoint, backend=V1))
        with pytest.raises(Unverified):
            Backup.capture(installed, replace(selected, binding=binding), original)
