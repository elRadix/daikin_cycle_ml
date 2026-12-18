"""Pump feedback can request one safe trim, never grant permission."""

import json
import os
from pathlib import Path
import time
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest
from homeassistant.helpers import device_registry as dr, entity_registry as er
from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.daikin_cycle_ml import emhass_loop as loop, emhass_setup as ui
from custom_components.daikin_cycle_ml import emhass_shared as shared, emhass_bridge as api
from tests.test_emhass_shared import DATA, CONFIG, MODEL, packets, _with_history, T, clock
from tests.test_emhass_wizard import ATTRS
from tests.test_1086_live_provider import P12, V2, call, pilot, blueprint, real_reload  # noqa: F401

POWER = "sensor.hp_watts"
W = dict(device_class="power", unit_of_measurement="W")
OPTIONS = {loop.LOOP: "r", ui.LINK: "r", shared.GUARD: "r"}


def install(hass):
    hw = MockConfigEntry(domain="hardware")
    hw.add_to_hass(hass)
    device = dr.async_get(hass).async_get_or_create(
        config_entry_id=hw.entry_id, identifiers={("hardware", "hp")}
    )
    for name in ("hp", "hp_watts"):
        er.async_get(hass).async_get_or_create(
            "sensor",
            "hardware",
            name,
            suggested_object_id=name,
            config_entry=hw,
            device_id=device.id,
        )
    hass.states.async_set("sensor.hp", "20", ATTRS)
    hass.states.async_set(POWER, "400", W)
    return loop.reading(hass, "sensor.hp", POWER, time.time())[0]


def matched(entry, now, watts=1200):
    return dict(
        status="captured",
        shared_status="ready",
        validation="matched",
        mapping=dict(entry_id=entry.entry_id, revision="r"),
        as_of=now,
        generated=now - 120,
        plan=[dict(start_utc=now - 90, end_utc=now + 1710, watts=watts, heating_watts=watts)],
    )


async def test_loop_wizard(hass, freezer, monkeypatch):
    coordinator = await _with_history(hass)
    entry = coordinator.entry
    clock(freezer, T)
    binding = install(hass)
    run, packet = packets()
    for slot in packet["plan"]:
        slot.update(
            P_deferrable3=1200,
            P_deferrable4=0,
            predicted_temp_heater3=20,
            predicted_temp_heater4=49,
            max_temp_heater3=22,
            max_temp_heater4=55,
            target_temp_heater4=54,
        )
    wire = AsyncMock(side_effect=[CONFIG, run, packet, CONFIG, CONFIG])
    monkeypatch.setattr(ui, "model", AsyncMock(return_value=MODEL))
    monkeypatch.setattr(api, "request", wire)
    form = ui.shared_form(hass, entry, {})
    assert not form(DATA)["closed_loop"]
    with pytest.raises(ValueError):
        await ui.review(hass, entry, DATA | dict(closed_loop=True))
    for changes in (dict(proactive=True), dict(execute_dhw=True, dhw=False)):
        with pytest.raises(ValueError):
            await ui.review(hass, entry, DATA | changes)
    cfg, _ = await ui.review(
        hass,
        entry,
        form(DATA | dict(closed_loop=True, power=POWER, proactive=True, execute_dhw=True)),
    )
    mapping = cfg["shared"]["mapping"]
    from custom_components.daikin_cycle_ml import emhass_validation as check

    sig = check.signature(packet["plan"], mapping)
    packet["plan"][0]["max_temp_heater4"] = 53
    assert check.signature(packet["plan"], mapping) != sig
    packet["plan"][0]["max_temp_heater4"] = None
    with pytest.raises(ValueError):
        check.signature(packet["plan"], mapping)
    packet["plan"][0]["max_temp_heater4"] = 55
    assert cfg["shared"]["binding"] == binding
    options = await ui.save(hass, entry, cfg)
    assert options[loop.DHW] == cfg["revision"]
    assert options[loop.LOOP] == options[shared.GUARD] == cfg["revision"]
    cfg["shared"]["binding"] = []
    with pytest.raises(ValueError):
        await ui.save(hass, entry, cfg)
    cfg["shared"]["binding"] = binding
    wire.side_effect = [CONFIG, run, packet, run]
    await check.store(hass, entry.entry_id).async_save(dict(
        revision=cfg["revision"], action=run["action"], issued=check._utc_epoch(run["timestamp"]),
        previous="", signature=sig,
    ))
    hass.data.setdefault(check.STATE, {})[entry.entry_id] = "pending"
    bridge = api.Bridge(hass, entry.entry_id, cfg)
    report = await bridge.update(None)
    assert report["feedback"] == dict(power=POWER, watts=400, step=0)
    assert report["plan"][0]["room_peak_c"] == 20
    assert report["plan"][0]["tank_limit_c"] == 54
    from copy import deepcopy
    ambiguous = deepcopy(CONFIG)
    ambiguous["heat_topology"]["storage"].append(dict(id="other"))
    ambiguous["heat_topology"]["flows"].append({"from":"hp","to":"other"})
    wire.side_effect = [ambiguous]
    with pytest.raises(ValueError, match="single tank"):
        await ui.review(hass, entry, DATA | dict(execute_dhw=True))


async def test_feedback_fencing(hass, freezer):
    binding = install(hass)
    entry = MockConfigEntry(domain="daikin_cycle_ml", options=OPTIONS)
    entry.add_to_hass(hass)
    now = time.time()
    report = matched(entry, now)
    slot = report["plan"][0]
    cfg = dict(meter="sensor.hp", revision="r", shared=dict(power=POWER, binding=binding))
    f = loop.Feedback()
    bridge = SimpleNamespace(feedback=f, cfg=cfg, closed=False)
    entry.runtime_data = SimpleNamespace(emhass_active_bridge=bridge, emhass_report=report)

    def current():
        return loop.current(hass, entry.entry_id)

    assert loop.demand(report, now, 1050, now) == loop.WAIT
    assert loop.demand(report, now, 1300, now) == loop.WAIT
    assert loop.demand(report, now, 500, now - 100) == loop.WAIT
    assert loop.demand(report | dict(plan=[]), now, 500, now) == loop.WAIT
    assert loop.demand(report | dict(plan=[slot, slot]), now, 500, now) == loop.WAIT
    assert loop.demand(report | dict(plan=[slot | dict(watts=1300)]), now, 500, now) == loop.WAIT
    for _ in range(2):
        f.observe(hass, cfg, report, now)
        assert current() == loop.WAIT
    freezer.tick(60)
    now = time.time()
    hass.states.async_set(POWER, "0.4", W | dict(unit_of_measurement="kW"))
    f.observe(hass, cfg, report, now)
    assert current().step == 1
    assert shared.permits(hass, entry.entry_id, 1) and not shared.permits(hass, entry.entry_id, -1)
    for patch in (
        dict(validation="pending"),
        dict(as_of=now - 121),
        dict(generated=now - 5),
        dict(mapping=dict(entry_id="other", revision="r")),
        dict(status="unavailable"),
    ):
        entry.runtime_data.emhass_report = report | patch
        assert current() == loop.WAIT
    entry.runtime_data.emhass_report = report
    bridge.closed = True
    assert current() == loop.WAIT
    bridge.closed = False
    hass.states.async_set(POWER, "1150", W)
    assert current() == loop.WAIT
    cfg["shared"]["binding"] = []
    f.observe(hass, cfg, report, now)
    assert report["feedback"]["watts"] is None
    for state, attrs in (("100", W | dict(restored=True)), ("nan", W), ("unavailable", W)):
        hass.states.async_set(POWER, state, attrs)
        assert current() == loop.WAIT
        f.observe(hass, cfg, report, now)
        assert report["feedback"]["step"] == 0
    assert loop.demand(matched(entry, now, 0), now, 400, now).step == -1
    assert loop.demand(matched(entry, now, 0), now, 0, now) == loop.WAIT


@blueprint.HASS
@pytest.mark.usefixtures("real_reload")
@pytest.mark.parametrize(
    ("backend", "coast", "preheat"),
    [(b, False, p) for b in (P12, V2, "onecta") for p in (False, True)] + [(P12, True, False)],
)
@pytest.mark.parametrize("mode", ["act", "ask"])
async def test_feedback_roundtrip(
    hass, tmp_path, monkeypatch, freezer, hass_admin_user, backend, mode, coast, preheat
):
    from tests import test_1086_nc1_trim_shadow as fixture
    from freezegun.api import real_monotonic

    # As in the native HA matrix, advancing device time must not fire real
    # asyncio timeouts. Keep device history inside the writable test root.
    monkeypatch.setattr(hass.loop, "time", real_monotonic)
    (tmp_path / ".storage").mkdir(exist_ok=True)

    monkeypatch.setattr(
        fixture,
        "MockConfigEntry",
        lambda **kw: MockConfigEntry(
            **kw, options=OPTIONS if kw["domain"] == "daikin_cycle_ml" else {}
        ),
    )
    entry, runtime, sensor, publish, writes, gate = await pilot(
        hass, tmp_path, monkeypatch, freezer, backend, mode
    )

    async def flush():
        runtime.schedule()
        await hass.async_block_till_done(wait_background_tasks=True)

    try:
        if backend != P12:
            er.async_get(hass).async_update_entity(
                sensor,
                translation_key=(
                    "lwt_target_feedback" if backend == V2 else "leaving_water_offset"
                ),
            )
        freezer.tick(-60)
        binding = install(hass)
        cfg = dict(meter="sensor.hp", revision="r", shared=dict(power=POWER, binding=binding))
        f = loop.Feedback()
        entry.runtime_data.emhass_active_bridge = SimpleNamespace(feedback=f, cfg=cfg, closed=False)
        now = time.time()
        report = matched(entry, now)
        if preheat and not coast:
            cycle = fixture.pa._cycle_states(hass)[entry.entry_id]
            attrs = dict(cycle.attributes)
            attrs["automation"] = dict(attrs["automation"], room_c=20.8)
            hass.states.async_set(cycle.entity_id, cycle.state, attrs)
            cfg["shared"]["mapping"] = dict(proactive=True)
            report["plan"][0].update(room_peak_c=21.1, room_ceiling_c=22)
        if coast:
            cycle = fixture.pa._cycle_states(hass)[entry.entry_id]
            attrs = dict(cycle.attributes)
            attrs["automation"] = dict(attrs["automation"], room_c=22)
            hass.states.async_set(cycle.entity_id, cycle.state, attrs)
            report = matched(entry, now, 0)
        elif path := os.getenv("PUMP_REPLAY"):
            # Align the synthetic HA clock with an actual clean heating slot.
            slot = max(
                (
                    s
                    for s in json.loads(Path(path).read_text())
                    if s["watts"] == s["heating_watts"]
                    and (not preheat or 20.7 <= s.get("room_peak_c", 99) <= 21.2)
                ),
                key=lambda s: s["watts"],
            )
            assert slot["watts"] > 150
            if preheat:
                report["plan"][0].update(
                    room_peak_c=slot["room_peak_c"], room_ceiling_c=slot["room_ceiling_c"]
                )
            report["plan"][0].update(
                watts=slot["watts"],
                heating_watts=slot["heating_watts"],
                end_utc=now - 90 + slot["end_utc"] - slot["start_utc"],
            )
        target = report["plan"][0]["watts"]
        hass.states.async_set(POWER, "600" if coast else "0", W)
        entry.runtime_data.emhass_report = report
        f.observe(hass, cfg, report, now)
        await flush()
        assert not writes
        freezer.tick(60)
        hass.states.async_set(POWER, "600" if coast else "0", W)
        f.observe(hass, cfg, report, time.time())
        await flush()
        view = runtime.status["commissioning"]
        assert view["state"] == "ready" and not writes, runtime.status
        if mode == "ask" and coast:
            # Even an identical change on a replacement solve needs new consent.
            report["generated"] += 1
            f.observe(hass, cfg, report, time.time())
            await flush()
            assert not writes and "ticket" not in runtime.status["commissioning"]
            # Replay a fresh pair for the new plan at the same HA decision time.
            freezer.tick(-50)
            hass.states.async_set(POWER, "605", W)
            f.observe(hass, cfg, report, time.time())
            freezer.tick(50)
            hass.states.async_set(POWER, "610", W)
            f.observe(hass, cfg, report, time.time())
            await flush()
            await call(
                hass,
                entry,
                "select_ask",
                ticket=view["ticket"],
                user=hass_admin_user.id,
                error="stale_proposal",
            )
            view = runtime.status["commissioning"]
        await call(hass, entry, "select_" + mode, ticket=view["ticket"], user=hass_admin_user.id)
        assert len(writes) == 1, runtime.status
        wanted = runtime.provider.wanted.magnitude
        assert wanted == view["baseline"] + (-1 if coast else 1)
        for _ in range(2):
            freezer.tick(2)
            publish(wanted)
            await flush()
        assert (await runtime.journal.read()).phase == "held", runtime.status
        if preheat and not coast:
            await flush()
            assert len(writes) == 1
            attrs["automation"] = dict(attrs["automation"], room_c=21.0)
            hass.states.async_set(cycle.entity_id, cycle.state, attrs)
        elif mode == "act" and backend == P12 and not coast:
            entry.runtime_data.emhass_report = None
        else:
            hass.states.async_set(POWER, str(target), W)
        await flush()
        if mode == "ask":
            assert len(writes) == 1
            await call(
                hass,
                entry,
                "ask_return",
                ticket=runtime.status["commissioning"]["ticket"],
                user=hass_admin_user.id,
            )
        assert len(writes) == 2, runtime.status
        for _ in range(2):
            freezer.tick(2)
            publish(view["baseline"])
            await flush()
        assert not (await runtime.journal.read()).command and len(writes) == 2
    finally:
        entry.runtime_data.emhass_active_bridge = None
        await hass.config_entries.async_unload(entry.entry_id)


def test_control_direction_and_comfort():
    from dataclasses import replace
    from tests.native_trim_replay import installation, preview_trim, offset_advice

    source, selection, sample = installation("act")
    plan = preview_trim((source,), selection)

    def step(direction, room):
        return offset_advice(
            plan, replace(sample, power_step=direction, room_c=room), sample.observed
        )

    warm = replace(sample, power_step=1, room_c=20.8, room_peak_c=21.1, room_ceiling_c=22)
    assert offset_advice(plan, warm, sample.observed)
    for unsafe in (
        dict(power_step=-1),
        dict(room_peak_c=21.3),
        dict(room_ceiling_c=20.8),
        dict(room_c=21),
        dict(room_c=21.1),
        dict(defrost=True),
        dict(dhw=True),
        dict(steady_heating=False),
        dict(room_peak_c=None),
    ):
        assert offset_advice(plan, replace(warm, **unsafe), sample.observed) is None
    assert step(0, 20) is None
    assert step(1, 21) is None
    assert step(1, 22) is None
    assert step(-1, 20) is None
    assert step(1, 20).magnitude == sample.offset.magnitude + 1


@pytest.mark.parametrize("mode", ["ask", "act"])
async def test_tank_execution(hass, tmp_path, freezer, mode):
    from tests.test_1086_live_routes import site, HOT, async_mock_service

    s = await site(hass, tmp_path, freezer, HOT, mode)
    s.runtime.entry.options = OPTIONS | {loop.DHW: "r"}
    coord = s.coordinator
    now = time.time()
    report = matched(s.runtime.entry, now)
    slot = report["plan"][0]
    slot.update(heating_watts=0, tank_watts=1200, tank_limit_c=54)
    if path := os.getenv("PUMP_REPLAY"):
        solved = next(
            row
            for row in json.loads(Path(path).read_text())
            if row["tank_watts"] >= 200 and row["heating_watts"] == 0
        )
        slot.update({key: solved[key] for key in ("watts", "tank_watts", "tank_limit_c")})
    mapping = dict(tank_load=3, other_hp_loads=[3], execute_dhw=True, step_seconds=1800)
    cfg = dict(revision="r", shared=dict(mode="enrich", mapping=mapping, nco=True))
    coord.emhass_active_bridge = SimpleNamespace(closed=False, cfg=cfg)
    coord.emhass_report = report
    # A qualified imported Extra route, no local boost request.
    auto = dict(s.cycle.attributes["automation"], dhw_boost={"want": False})
    hass.states.async_set("sensor.cycle", "ready", dict(s.cycle.attributes, automation=auto))
    s.cycle = hass.states.get("sensor.cycle")
    async_mock_service(hass, "automation", "turn_off")
    coord.emhass_report = None
    assert await s.scan() == "emhass_dhw_waiting"
    coord.emhass_report = report
    assert await s.scan() == "disabling"
    s.legacy("off")
    assert await s.scan() == "native"
    calls = async_mock_service(hass, "number", "set_value")

    def approve():
        msg = dict(feature=HOT, action="function_status")
        offer = s.owner.answer(msg)
        s.owner.answer(dict(feature=HOT, action="function_approve", ticket=offer["ticket"]))

    async def confirm(value):
        freezer.tick(1)
        coord.data.last_sample_ts = time.time()
        s.publish([value])
        assert await s.scan() == "confirmed"

    for patch in (
        dict(validation="pending"),
        dict(status="unavailable"),
        dict(as_of=now - 121),
        dict(plan=[]),
        dict(plan=[slot, slot]),
        dict(plan=[dict(slot, heating_watts=400)]),
        dict(plan=[dict(slot, tank_limit_c=80)]),
        dict(plan=[dict(slot, watts=10, tank_watts=10)]),
    ):
        coord.emhass_report = report | patch
        assert await s.scan() == "emhass_dhw_waiting"
    coord.emhass_report = report
    s.runtime.entry.options[loop.DHW] = "changed"
    assert await s.scan() == "emhass_dhw_waiting"
    s.runtime.entry.options[loop.DHW] = "r"
    probe = coord.dhw_usage["comfort_plan"]
    probe["tank_c"] = 54
    assert await s.scan() == "emhass_dhw_satisfied"
    probe["tank_c"] = 40
    target = s.live.conditions.targets[0]
    hass.states.async_set(target, "51", dict(min=30, max=60, step=0))
    assert await s.scan() == "emhass_dhw_limits"
    s.publish([51])
    s.certify(disinfection_clear=False)
    assert await s.scan() == "idle"
    s.certify()
    assert not calls
    if mode == "ask":
        assert (await s.scan()).startswith("ask:")
        approve()
        report["generated"] += 1
        assert (await s.scan()).startswith("ask:")
        assert not calls
        approve()
    assert await s.scan() == "sending"
    assert calls[0].data["value"] == 54
    from custom_components.daikin_cycle_ml.native_device import enroll_trim, Blocked
    s.runtime.journal = s.journal
    with pytest.raises(Blocked, match="hot_water_pending"):
        await enroll_trim(s, "")
    assert await s.scan() == "waiting_readback"
    await confirm(54)
    assert await s.scan() == "holding"
    if mode == "ask":
        coord.emhass_report = None
        assert (await s.scan()).startswith("ask:")
        approve()
    else:
        probe["tank_c"] = 54
    assert await s.scan() == "returning"
    assert calls[1].data["value"] == 51
    await confirm(51)
    coord.emhass_report = report
    probe["tank_c"] = 40
    report["generated"] += 1
    assert await s.scan() == "already_applied"
    assert len(calls) == 2
