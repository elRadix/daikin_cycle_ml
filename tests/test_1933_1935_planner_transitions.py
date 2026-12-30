"""Cross-component synthetic transition witnesses; no production traffic."""

from copy import deepcopy
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest

from custom_components.daikin_cycle_ml import emhass_bridge as api
from custom_components.daikin_cycle_ml import emhass_energy
from custom_components.daikin_cycle_ml import emhass_shared as sh
from custom_components.daikin_cycle_ml import plan_builder as pb
from tests.test_652_plan_builder import NOON, H, _wire, _with_history
from tests.test_877_emhass_bridge import T, clock, iso
from tests.test_emhass_duplicate_energy import monitor_fixture


@pytest.mark.parametrize(
    "change", ["unchanged", "renumber", "reverse_flows", "power", "storage", "second_read_failure"]
)
async def test_emhass_capture_requires_configuration_same_at_both_ends(
    hass, monkeypatch, freezer, change
):
    """New topology can race the first configuration read and a coherent RUN/PLAN/RUN."""
    config, cfg, run, packet = monitor_fixture()
    changed = deepcopy(config)
    if change == "renumber":
        changed["number_of_deferrable_loads"] += 1
    elif change == "reverse_flows":
        changed["heat_topology"]["flows"].reverse()
    elif change == "power":
        changed["heat_topology"]["sources"][0]["nominal_power"] = 700
    elif change == "storage":
        changed["heat_topology"]["storage"][0]["thermal_mass"] = 9
    current = config
    counts = {"config": 0, "run": 0, "plan": 0}

    async def request(_hass, _cfg, path, *args):
        nonlocal current
        if path == sh.CONFIG:
            counts["config"] += 1
            if change == "second_read_failure" and counts["config"] == 2:
                raise TimeoutError("second topology read")
            return deepcopy(current)
        if path == api.RUN:
            counts["run"] += 1
            # External config changed *before* generating/reading the plan.
            # The API's run/plan identity remains consistent throughout capture.
            if counts["run"] == 1:
                current = changed
            return deepcopy(run)
        assert path == api.PLAN
        counts["plan"] += 1
        return deepcopy(packet)

    monkeypatch.setattr(api, "request", request)
    clock(freezer, T - 20)
    obj = api.Bridge(hass, "sample", cfg)
    first = await obj.update(None)
    ctx = SimpleNamespace(emhass_active_bridge=obj, emhass_report=first)
    if change == "unchanged":
        assert first["status"] == "captured" and emhass_energy.read(ctx, T - 20).prices[0] == (
            float(T),
            0.30,
        )
    else:
        # Run the next-poll control even on the failing candidate.
        accepted = emhass_energy.read(ctx, T - 20)
        second = await obj.update(None)
        if change == "second_read_failure":
            assert second["status"] == "captured"
        else:
            assert second["status"] == "unavailable" and second["shared_status"] == "changed"
            assert first["shared_status"] == "changed"
        assert first["status"] == "unavailable" and not first["plan"] and accepted is None


@pytest.mark.parametrize(
    "change",
    [
        "unchanged",
        "source_removed",
        "ambiguous",
        "provider_replaced",
        "scope_flaps",
        "shared_source_removed",
    ],
)
async def test_late_pv_scope_switch_does_not_publish_old_forecast_as_new_source(
    hass, monkeypatch, change
):
    """Asynchronous snapshot should not mix PV from a prior installation with final config."""
    await hass.config.async_set_time_zone("Europe/Brussels")
    c = await _with_history(hass)
    hours = await _wire(hass, c, NOON, monkeypatch)
    original = pb.defrost_learning_view.async_apply
    if change == "shared_source_removed":
        # A valid independent EMHASS receipt is available as fallback, but
        # must not silently replace the invalidated input within this refresh.
        receipt = {"status": "captured", "validation": "monitored", "as_of": NOON}
        energy = {hours[0] + i * 1800: (0.25, 0.05, 2000.0, 500.0) for i in range(48)}
        c.emhass_active_bridge = SimpleNamespace(
            energy=energy, energy_report=receipt, closed=False, step=1800
        )
        c.emhass_report = receipt
    # The previously selected source also produced a cached DHW best time
    # and a solar heat-boost recommendation.
    c.dhw_schedule["move_plan"] = {
        "compare": {
            "usual_ts": hours[19],
            "best_ts": hours[13],
            "starts": [
                {"ts": hours[19], "cost": 0.7, "kwh": 2.4},
                {"ts": hours[13], "cost": 0.1, "kwh": 2.4},
            ],
        }
    }
    c.solar_plan = {
        "plan": {
            "ok": True,
            "start": hours[14],
            "end": hours[15],
            "boost_kwh": 1.0,
            "heat_kwh": 3.0,
            "extra_k": 0.5,
        }
    }
    changed = 0

    async def switched(*args):
        nonlocal changed
        changed += 1
        await original(*args)
        if change in ("source_removed", "shared_source_removed"):
            c.energy_setup["lines"]["solar"]["forecast_entries"] = []
        elif change == "ambiguous":
            c.energy_setup["lines"]["solar"]["forecast_scope_ambiguous"] = True
        elif change == "provider_replaced":
            c.energy_setup["lines"]["solar"]["forecast_entries"] = ["not-installed"]
        elif change == "scope_flaps":
            c.energy_setup["lines"]["solar"]["forecast_entries"] = [] if changed == 1 else ["fc1"]

    with monkeypatch.context() as mp:
        mp.setattr(pb.defrost_learning_view, "async_apply", switched)
        first = await pb.async_refresh(hass, c, now=NOON)
    if change == "unchanged":
        assert first["solar"][13]["kw"] == 3.0
        assert first["input_freshness"]["pv"]["status"] != "unavailable"
    else:
        # Either discard obsolete values or explicitly withdraw the source's
        # freshness/availability. A partial-but-valid old source is not new proof.
        assert c.room_plan is None
        second = await pb.async_refresh(hass, c, now=NOON)
        if change == "scope_flaps":
            assert second["solar"][13]["kw"] == 3.0
        elif change == "shared_source_removed":
            assert second["solar"][13]["kw"] == 2.0
        else:
            assert not any(r.get("kw") is not None for r in second["solar"])
        assert (
            not any(r.get("kw") is not None for r in first["solar"])
            or (first.get("input_freshness") or {}).get("pv", {}).get("status") == "unavailable"
        )
        assert changed == 2  # bounded rebuild, never loops during repeated source churn
        for view in (first, first["rolling"]):
            assert not any(
                a.get("green_kwh", 0) > 0
                or a.get("kind") == "solar_boost"
                or a.get("by") == "best_time"
                for a in view["actions"]
            )


@pytest.mark.parametrize("fail_checkpoint", [False, True])
async def test_emhass_generation_not_visible_before_its_own_report_publication(
    hass, monkeypatch, freezer, fail_checkpoint
):
    """The old accepted report cannot attest different new shared energy rows."""
    config, cfg, run, packet = monitor_fixture()
    changed = deepcopy(packet)
    changed["generated_at"] = iso(T + 10)
    next_run = run | {"timestamp": iso(T + 10)}
    for row in changed["plan"]:
        row.update(unit_load_cost=0.73, P_PV=3500.0)
    wire = AsyncMock(
        side_effect=[config, run, packet, run, config, config, next_run, changed, next_run, config]
    )
    monkeypatch.setattr(api, "request", wire)
    clock(freezer, T - 20)
    obj = api.Bridge(hass, "sample", cfg)
    first = await obj.update(None)
    ctx = SimpleNamespace(emhass_active_bridge=obj, emhass_report=first)
    assert first["status"] == "captured" and emhass_energy.read(ctx, T - 20).prices[0] == (
        float(T),
        0.30,
    )
    seen = []

    async def checkpoint():
        found = emhass_energy.read(ctx, T + 20)
        seen.append(None if found is None else found.prices[0][1])
        if fail_checkpoint:
            raise OSError("synthetic checkpoint failure")

    monkeypatch.setattr(obj.history, "flush", checkpoint)
    clock(freezer, T + 20)
    second = await obj.update(None)
    ctx.emhass_report = second
    qualified = emhass_energy.read(ctx, T + 20)
    if fail_checkpoint:
        assert second["status"] == "unavailable" and qualified is None
    else:
        assert second["status"] == "captured" and qualified.prices[0][1] == 0.73
        assert emhass_energy.read(ctx, T + 20 + emhass_energy.MAX_AGE_S + 1) is None
    assert seen in ([None], [0.30]), "new generation escaped using the previous report's receipt"
    ctx.emhass_report = first
    assert emhass_energy.read(ctx, T + 20) is None


@pytest.mark.parametrize("replacement", [0.0, -0.12, 0.41])
async def test_supplier_switch_next_day_recovers_without_reusing_old_tomorrow(
    hass, monkeypatch, replacement
):
    """Actual Planner transition, signed fixed fallback then new provider next day."""
    await hass.config.async_set_time_zone("Europe/Brussels")
    c = await _with_history(hass)
    hours = await _wire(hass, c, NOON, monkeypatch)
    from homeassistant.helpers import entity_registry as er

    other = (
        er.async_get(hass).async_get_or_create("sensor", "nordpool", "second_contract").entity_id
    )
    price = dict(c.energy_setup["lines"]["import_price"])
    first = await pb.async_refresh(hass, c, now=NOON)
    assert first["price"][13]["v"] == 0.17 and first["price_evidence"]["status"] == "confirmed"
    c.energy_setup["lines"]["import_price"] = {
        "number": replacement,
        "price_evidence": {
            "status": "confirmed",
            "currency": "EUR",
            "unit": "EUR/kWh",
            "confirmed_ts": NOON,
        },
    }
    second = await pb.async_refresh(hass, c, now=NOON)
    assert second["rolling"]["price_now"] == replacement
    assert all(r["v"] == replacement for r in second["outlook"]["price"])
    assert second["price_evidence"]["status"] == "confirmed"
    now = hours[-1] + H
    c.energy_setup["lines"]["import_price"] = {**price, "entity": other}
    # New provider is not available until its new-day forecast arrives.
    hass.states.async_set(other, "unavailable", {"unit_of_measurement": "EUR/kWh"})
    monkeypatch.setattr(pb, "time", SimpleNamespace(time=lambda: now))
    monkeypatch.setattr(pb, "_points", AsyncMock(return_value=[]))
    missing = await pb.async_refresh(hass, c, now=now)
    assert not missing["price_evidence"]["verified_price_ts"]
    assert missing["rolling"]["price_now"] is None
    assert all(r["v"] is None for r in missing["price"])
    rows = [
        {"start": iso(now + i * H), "end": iso(now + (i + 1) * H), "value": replacement + i / 100}
        for i in range(24)
    ]
    hass.states.async_set(
        other, str(replacement), {"unit_of_measurement": "EUR/kWh", "raw_today": rows}
    )
    recovered = await pb.async_refresh(hass, c, now=now)
    assert recovered["rolling"]["price_now"] == replacement
    assert [r["v"] for r in recovered["price"]] == pytest.approx(
        [replacement + i / 100 for i in range(24)]
    )
    assert recovered["price_evidence"]["status"] == "confirmed"
    assert all(r["v"] is None for r in recovered["outlook"]["price"])
