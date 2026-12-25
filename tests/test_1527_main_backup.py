"""#1527: main and backup controller in the options, and connecting an old report.

Live install, 2026-12-22 (ESPAltherma, P1/P2 bridge, Onecta): the hot-water
target and boost could not be selected because their last report was 5,400 s
old, and the saved P1/P2 connection was not shown anywhere.
"""
import json
from pathlib import Path
from unittest.mock import patch

import pytest
from homeassistant.components.water_heater import WaterHeaterEntityFeature

from custom_components.daikin_cycle_ml import native_controllers as nc
from custom_components.daikin_cycle_ml import native_pairing as np
from custom_components.daikin_cycle_ml.native_profiles import HOT, PRICE, SUN, TRIM
from custom_components.daikin_cycle_ml.native_provider import Blocked
from tests.test_1086_live_provider import call
from tests.test_1086_nc1_trim_shadow import blueprint, prepare, real_reload  # noqa: F401
from tests.test_1334_adapter_isolation import _device, _role
from tests.test_1338_native_pairing import _esp, _onecta, _setup
from tests.test_1461_p1p2_review import site
from tests.test_1463_route_fallback import review
from tests.test_1474_options import options

LANGUAGES = ["en", "nl", "fr", "it", "de", "pl"]


async def orders(hass, entry):
    rows = (await call(hass, entry, "read_profiles"))["profiles"]
    return {name: rows[name]["values"]["backend_order"] for name in (TRIM, SUN, PRICE, HOT)}


async def test_boost_with_an_old_report_can_be_connected_but_not_used(hass, freezer):
    s = site(hass)
    pump = s.device("ESPAltherma", "ESP32")
    switch = s.role(s.device("fixture_DHW"), "switch", "P1P2MQTT_fixture_S0_DHW_Boost_0", "boost", "off")
    bit = s.role(pump, "binary_sensor", "espaltherma_powerful_dhw_operation_onoff", "powerful", "off")
    pick = dict(backend="p1p2", operation="hot_water_boost", target=switch, feedback=bit)
    freezer.tick(5419)
    row, = np.review_candidates(hass, s.entry, "p1p2-hot_water_boost")
    assert row["selectable"] and row["reason"] == "stale" and row["age"] == pytest.approx(5419)
    await review(hass, s, pick)
    assert await nc.connections(hass, s.entry) == {"p1p2-hot_water_boost": ""}
    # Control still refuses the same old report, and accepts a new one.
    with pytest.raises(Blocked, match="untrusted_feedback"):
        np.reviewed_alternate(hass, s.entry, "p1p2", "hot_water_boost")
    hass.states.async_set(bit, "off", force_update=True)
    assert np.reviewed_alternate(hass, s.entry, "p1p2", "hot_water_boost")["can_write"] is False
    # Age is the only thing that is ignored: a wrong value or origin still blocks.
    for value, attrs, reason in (("on", {}, "mismatch"), ("off", {"assumed_state": True}, "untrusted"),
                                 ("unavailable", {}, "unavailable")):
        hass.states.async_set(bit, value, attrs)
        row, = np.review_candidates(hass, s.entry, "p1p2-hot_water_boost")
        assert not row["selectable"] and row["reason"] == reason
        assert await nc.connections(hass, s.entry) == {"p1p2-hot_water_boost": reason}


async def test_status_per_adapter(hass):
    entry, _, _ = _setup(hass)

    async def status(group, backend):
        return nc.adapter_status(hass, entry, await nc.connections(hass, entry), group, backend)

    assert await status("heating", "onecta") == "route_no_control"
    cloud, _, pick = _onecta(hass)
    assert await status("heating", "onecta") == "controller_found"
    offered = await np.administer(hass, entry, "me", {"action": "review", **pick})
    await np.administer(hass, entry, "me", {"action": "confirm", **pick, "same_physical_pump": True,
                                            "review_token": offered["review_token"]})
    assert await status("heating", "onecta") == "controller_connected"
    np._review(hass).saved[entry.entry_id]["onecta:heating_offset"]["binding"] = "other"
    await np._review(hass).store.async_save(np._review(hass).saved)
    assert await status("heating", "onecta") == "route_changed"
    _role(hass, cloud, "water_heater", "tank", state="heat_pump",
          supported_features=WaterHeaterEntityFeature.OPERATION_MODE)
    assert await status("water", "onecta") == "route_missing"
    _esp(hass)
    assert await status("water", "espaltherma_v2") == "controller_found"


@blueprint.HASS
async def test_choose_main_and_backup(hass, tmp_path, monkeypatch):
    # A home with all three adapters; which ones a home has is tested in test_1653.
    monkeypatch.setattr(nc, "present", lambda *_: list(nc.NAMES))
    entry, _, _ = await prepare(hass, tmp_path, standalone=True)
    flows = hass.config_entries.options
    before = dict(entry.options)
    try:
        assert set((await orders(hass, entry)).values()) == {"p1p2,onecta,espaltherma_v2"}
        start = await flows.async_init(entry.entry_id)

        async def submit(**fields):
            return await flows.async_configure(start["flow_id"], user_input=fields)

        page = await submit(next_step_id="controllers")
        info = page["description_placeholders"]
        assert page["type"] == "menu" and "controllers_remove" not in page["menu_options"]
        assert [line.split(" · ")[0] for line in info["heating"].splitlines()] == [
            "- **Main: Onecta**", "- **Backup: P1/P2**", "- **Last: ESPAltherma v2**",
            "- Automatic: DCM picks the best one for each function, and the next one when it is not available."]
        assert info["note"] == ""
        assert "picks the best one" in info["heating"]                                 # nobody chose yet (#1653)
        assert info["room"].startswith("- **Main: Onecta**")
        with patch.object(type(hass.services), "async_call", wraps=hass.services.async_call) as services:
            form = await submit(next_step_id="controllers_heating")
            assert form["data_schema"]({}) == {"main": "auto", "backup": "p1p2"}
            same = await submit(main="onecta", backup="onecta")
            assert same["errors"] == {"base": "controllers_same"}
            page = await submit(main="onecta", backup="espaltherma_v2")
            services.assert_not_called()
        assert page["step_id"] == "controllers"
        assert page["description_placeholders"]["heating"].startswith("- **Main: Onecta**")
        assert page["description_placeholders"]["water"].startswith("- **Main: Onecta**")     # its schedule
        heating = "onecta,espaltherma_v2,p1p2"
        assert await orders(hass, entry) == {TRIM: heating, SUN: heating, PRICE: heating,
                                             HOT: "p1p2,onecta,espaltherma_v2"}
        # Choosing starts nothing: every function keeps the mode it had.
        rows = (await call(hass, entry, "read_profiles"))["profiles"]
        assert not any(rows[name]["enrolled"] or rows[name]["mode"] != "off" for name in (TRIM, SUN, PRICE, HOT))

        form = await submit(next_step_id="controllers_water")
        page = await submit(main="onecta", backup="p1p2")
        assert (await orders(hass, entry))[HOT] == "onecta,p1p2,espaltherma_v2"
        # Saving the same choice again writes no new revision.
        revision = (await call(hass, entry, "read_profiles"))["revision"]
        await nc.choose(entry, "water", "onecta", "p1p2")
        assert (await call(hass, entry, "read_profiles"))["revision"] == revision

        # The order that used to be the default can still be a choice, and automatic can come back.
        await nc.choose(entry, "water", "p1p2", "onecta")
        assert (await orders(hass, entry))[HOT] == "p1p2,onecta"
        assert (await nc.orders(entry))["water"] == (["p1p2", "onecta", "espaltherma_v2"], False, False)
        await nc.choose(entry, "water", "auto")
        assert (await orders(hass, entry))[HOT] == "p1p2,onecta,espaltherma_v2"
        assert (await nc.orders(entry))["water"][2] is True

        # An order set per function in Planner shows as mixed until it is saved here.
        view = await call(hass, entry, "read_profiles")
        row = view["profiles"][SUN]
        await call(hass, entry, "save_profile", feature=SUN, mode=row["mode"], revision=view["revision"],
                   scope=row["scope"], values={**row["values"], "backend_order": "p1p2,onecta,espaltherma_v2"})
        assert (await nc.orders(entry))["heating"] == (heating.split(","), True, False)
        page = await submit(next_step_id="controllers_heating")
        assert "different orders" in page["description_placeholders"]["now"]
        flows.async_abort(start["flow_id"])
        assert dict(entry.options) == before
    finally:
        await hass.config_entries.async_unload(entry.entry_id)


@blueprint.HASS
async def test_enrolled_imported_or_changed_functions_are_not_changed(hass, tmp_path, monkeypatch):
    entry, _, _ = await prepare(hass, tmp_path, standalone=True)
    try:
        runtime = nc.native(entry)
        real = runtime.preferences
        saves = []
        for change, error in (({"enrolled": True}, "stop_unattended_first"), ({"stopping": True}, "stop_unattended_first"),
                              ({"reason": "binding_changed"}, "binding_changed"), ({"fields": {}}, "imported_functions")):
            async def preferences(request, change=change):
                if request["action"] != "read_profiles":
                    saves.append(request)
                view = await real(request)
                for name in (PRICE,) if "fields" not in change else (TRIM, SUN, PRICE):
                    view["profiles"][name].update(change)
                return view

            monkeypatch.setattr(runtime, "preferences", preferences)
            with pytest.raises(Blocked, match=error):
                await nc.choose(entry, "heating", "onecta", "p1p2")
            if "fields" in change:
                assert (await nc.orders(entry))["heating"] == (["onecta", "p1p2", "espaltherma_v2"], False, True)
            shown = await options(hass, entry).async_step_controllers_heating({"main": "onecta", "backup": "p1p2"})
            assert shown["errors"]["base"] == {"stop_unattended_first": "controllers_in_use",
                                               "binding_changed": "controllers_failed",
                                               "imported_functions": "controllers_imported"}[error]
        assert not saves                      # never half a group
    finally:
        await hass.config_entries.async_unload(entry.entry_id)


@pytest.mark.parametrize("language", LANGUAGES)
async def test_overview_without_a_running_controller_and_disconnect(hass, language, monkeypatch):
    entry, _, _ = _setup(hass)
    hass.config.language = language
    _, _, pick = _onecta(hass)
    flow = options(hass, entry)
    await flow.async_step_native_pairing({"route": "onecta-heating_offset", "target": pick["target"]})
    await flow.async_step_native_pairing_confirm({"same_physical_pump": True})
    page = await flow.async_step_controllers()
    assert page["menu_options"][-1] == "controllers_remove"
    info = page["description_placeholders"]
    root = Path(nc.__file__).parent / "translations"
    text = json.loads((root / f"{language}.json").read_text(encoding="utf-8"))
    assert info["note"] == text["common"]["controller_offline"]
    assert f'Onecta** · {text["common"]["controller_connected"]}' in info["heating"]
    assert "P1/P2" not in info["heating"]                                            # not in this home (#1653)
    assert info["water"] == "- " + text["common"]["controller_none"]
    steps = text["options"]["step"]
    assert page["menu_options"] == ["native_pairing", "controllers_remove"]          # one controller: no choice
    assert set(steps["controllers"]["menu_options"]) == {"controllers_" + g for g in nc.FUNCTIONS} | set(page["menu_options"])
    for step in ("controllers", "controllers_heating", "controllers_room", "controllers_water"):
        filled = steps[step]["description"].format(now="", **info)
        assert "{" not in filled
    failed = await flow.async_step_controllers_heating({"main": "onecta", "backup": "p1p2"})
    assert failed["errors"]["base"] == "controllers_failed"
    form = await flow.async_step_controllers_remove()
    assert form["data_schema"].schema["route"].config["options"] == ["onecta-heating_offset"]

    async def busy(_entry):
        return True

    with monkeypatch.context() as patched:
        patched.setattr(np, "_in_use", busy)
        held = await flow.async_step_controllers_remove({"route": "onecta-heating_offset"})
        assert held["errors"]["base"] == "controllers_in_use"
    page = await flow.async_step_controllers_remove({"route": "onecta-heating_offset"})
    assert page["step_id"] == "controllers" and "controllers_remove" not in page["menu_options"]
    assert not await nc.connections(hass, entry)
