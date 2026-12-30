"""Actual HA regression for shared actuator constraints and valid monetary inputs."""

from copy import deepcopy
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest

from custom_components.daikin_cycle_ml import (
    emhass_bridge,
    emhass_setup,
    emhass_shared,
    emhass_validation,
)
from tests.test_877_emhass_bridge import CFG, T, clock, iso, packets
from tests.test_emhass_shared import CONFIG, DATA, MODEL, _with_history, meter, start
from tests.test_real_emhass_single_compressor_lab import shared_config


@pytest.mark.parametrize(
    ("mutual", "cap", "powers", "accepted"),
    [
        (False, 3000, (1200, 1000), True),
        (True, 3000, (1200, 0), True),
        (True, 3000, (1200, 1000), False),
        (False, 2000, (1200, 1000), False),
    ],
)
async def test_live_emhass_respects_explicit_actuator_group_contract(
    hass, monkeypatch, mutual, cap, powers, accepted
):
    config, info = shared_config()
    graph = config["heat_topology"]
    graph["actuator_groups"] = [
        dict(flows=[["hp", "home"], ["hp", "dhw"]], mutual_exclusion=mutual, max_combined_power=cap)
    ]
    mapping = emhass_shared.discover(config, dhw=True) | dict(follow_room=True)
    cfg = CFG | dict(
        sync=False,
        heating_only_meter=False,
        shared=dict(
            mode="enrich", nco=True, mapping=mapping, digest=emhass_shared.fingerprint(config)
        ),
    )
    rows = [
        dict(
            timestamp=iso(T + i * 1800),
            P_deferrable0=powers[0],
            P_deferrable1=powers[1],
            predicted_temp_heater0=20.0,
            predicted_temp_heater1=48.0,
        )
        for i in range(3)
    ]
    run = dict(
        status="ok",
        timestamp=iso(T - 60),
        action="dayahead-optim",
        emhass_version="0.21.0",
        schema_version="1.2",
        infeasible=False,
        error_message=None,
    )
    dry = run | dict(dry_run=True, errors=[], plan=rows)
    packet = dict(status="ok", generated_at=iso(T - 60), emhass_schema_version="1.2", plan=rows)
    proof = emhass_validation.preview(dry, run["action"], cfg) | dict(previous=iso(T - 120))
    monkeypatch.setattr(
        emhass_validation,
        "store",
        lambda *_: SimpleNamespace(async_load=AsyncMock(return_value=proof)),
    )
    monkeypatch.setattr(emhass_bridge, "request", AsyncMock(side_effect=[run, packet, run, config]))
    monkeypatch.setattr(emhass_bridge, "time", SimpleNamespace(time=lambda: T - 20))
    obj = emhass_bridge.Bridge(hass, "sample", cfg)
    if accepted:
        await obj.capture(None, config)
        assert obj.validation == "matched"
    else:
        with pytest.raises(ValueError):
            await obj.capture(None, config)
        assert obj.validation != "matched"


@pytest.mark.parametrize("bad_key", ["P_Load", "P_PV"])
async def test_runtime_dry_run_never_claims_monetary_comparison_for_negative_demand_or_pv(
    hass, monkeypatch, freezer, bad_key
):
    coord = await _with_history(hass)
    entry = coord.entry
    meter(hass)
    clock(freezer, T - 60)
    run, packet = packets()
    for row in packet["plan"]:
        row.update(
            predicted_temp_heater3=20,
            predicted_temp_heater4=49,
            P_Load=500,
            P_PV=0,
            unit_load_cost=0.30,
            unit_prod_price=0.04,
            P_grid_pos=1700,
            P_grid_neg=0,
            P_deferrable3=row["P_deferrable0"],
            P_deferrable4=500,
        )
    wire = AsyncMock(side_effect=[CONFIG, run, packet, CONFIG])
    monkeypatch.setattr(emhass_bridge, "request", wire)
    monkeypatch.setattr(emhass_setup, "model", AsyncMock(return_value=MODEL))
    flow = hass.config_entries.options
    first = await start(hass, entry, "emhass_existing")
    assert (await flow.async_configure(first["flow_id"], user_input=DATA))[
        "step_id"
    ] == "emhass_review"
    assert (await flow.async_configure(first["flow_id"], user_input={}))["type"] == "create_entry"
    try:

        async def submit(rows):
            dry = run | dict(dry_run=True, errors=[], plan=rows)
            wire.side_effect = [CONFIG, {}, dry, dry, CONFIG]
            return await hass.services.async_call(
                "daikin_cycle_ml",
                "emhass_runtime",
                dict(
                    entry_id=entry.entry_id,
                    action="dayahead-optim",
                    payload={},
                    rollback=False,
                    compare=True,
                ),
                blocking=True,
                return_response=True,
            )

        valid = await submit(packet["plan"])
        assert valid["status"] == "ready" and "forecast_cost" in valid
        rows = deepcopy(packet["plan"])
        rows[0][bad_key] = -1000
        malformed = await submit(rows)
        assert malformed["status"] == "review" and "forecast_cost" not in malformed, (
            bad_key,
            malformed,
        )
    finally:
        await hass.config_entries.async_remove(entry.entry_id)


def _group(**changes):
    return (
        dict(flows=[["hp", "home"], ["hp", "dhw"]], mutual_exclusion=True, max_combined_power=3000)
        | changes
    )


@pytest.mark.parametrize(
    "groups",
    [
        None,
        {},
        [None],
        [{}],
        [_group(flows=[])],
        [_group(flows=["hp"])],
        [_group(flows=[["hp", 1]])],
        [_group(flows=[["hp", "unknown"]])],
        [_group(flows=[["hp", "home"], ["hp", "home"]])],
        [_group(mutual_exclusion="yes")],
        [_group(max_combined_power=True)],
        [_group(max_combined_power=0)],
        [_group(max_combined_power=float("nan"))],
        [dict(flows=[["hp", "home"]], mutual_exclusion=False)],
    ],
)
def test_unverifiable_groups_fail_closed_for_native(groups):
    config, info = shared_config()
    config["heat_topology"]["actuator_groups"] = groups
    with pytest.raises(ValueError, match="actuator group"):
        emhass_validation.require_shared_compressor_capacity(
            config, info, [dict(P_deferrable0=1200, P_deferrable1=0)]
        )
    # Passive monitoring retains the pre-existing non-controlling behavior.
    emhass_validation.require_shared_compressor_capacity(
        config, info | dict(nco=False), [dict(P_deferrable0=1200, P_deferrable1=0)]
    )


@pytest.mark.parametrize(
    "powers, accepted",
    [
        ((1999, 1), False),
        ((1999, 0.009), True),
        ((2000, 0.011), False),
        ((2000.009, 0), True),
        ((2000.011, 0), False),
        ((0, 0), True),
    ],
)
def test_group_roundoff_and_exclusive_capacity(powers, accepted):
    config, info = shared_config()
    config["heat_topology"]["actuator_groups"] = [_group(max_combined_power=2000)]
    rows = [dict(P_deferrable0=powers[0], P_deferrable1=powers[1])]
    if accepted:
        emhass_validation.require_shared_compressor_capacity(config, info, rows)
    else:
        with pytest.raises(ValueError, match="actuator group"):
            emhass_validation.require_shared_compressor_capacity(config, info, rows)


def test_group_bound_to_a_separate_electric_actuator():
    config, info = shared_config(separate=True)
    graph = config["heat_topology"]
    # A group for only the booster does not constrain the pump.
    graph["actuator_groups"] = [dict(flows=[["booster", "dhw"]], max_combined_power=1)]
    emhass_validation.require_shared_compressor_capacity(config, info, [dict(P_deferrable0=1500)])
    # Shared constraints explicitly linking separate actuators do count both.
    graph["actuator_groups"] = [_group(flows=[["hp", "home"], ["booster", "dhw"]])]
    for second in (None, float("inf"), -0.5):
        with pytest.raises(ValueError, match="group power"):
            emhass_validation.require_shared_compressor_capacity(
                config, info, [dict(P_deferrable0=1500, P_deferrable1=second)]
            )
    with pytest.raises(ValueError, match="mutual exclusion"):
        emhass_validation.require_shared_compressor_capacity(
            config, info, [dict(P_deferrable0=1500, P_deferrable1=1000)]
        )
    emhass_validation.require_shared_compressor_capacity(
        config,
        info,
        [dict(P_deferrable0=1500, P_deferrable1=0), dict(P_deferrable0=0, P_deferrable1=1000)],
    )


def test_ambiguous_group_flow_mapping_rejected():
    # A repeated source/target pair has no unique EMHASS column.
    config, info = shared_config()
    graph = config["heat_topology"]
    graph["flows"].append(deepcopy(graph["flows"][1]))
    graph["actuator_groups"] = [_group()]
    info["mapping"] = emhass_shared.discover(config, dhw=False)
    with pytest.raises(ValueError, match="ambiguous actuator group flows"):
        emhass_validation.require_shared_compressor_capacity(
            config, info, [dict(P_deferrable0=1500, P_deferrable1=0, P_deferrable2=0)]
        )


@pytest.mark.parametrize("import_rate,export_rate", [(-0.2, 0.1), (0.4, -0.1), (0.0, 0.0)])
def test_valid_nonnegative_magnitudes_preserve_signed_tariffs(import_rate, export_rate):
    a = [
        dict(
            timestamp=iso(T),
            unit_load_cost=import_rate,
            unit_prod_price=export_rate,
            P_Load=0,
            P_PV=500,
            P_grid_pos=0,
            P_grid_neg=-500,
        )
    ]
    b = [dict(a[0], P_grid_pos=1000, P_grid_neg=0)]
    assert emhass_validation.costs(a, b, 3600) == {
        "original": -0.5 * export_rate,
        "proposed": import_rate,
    }
