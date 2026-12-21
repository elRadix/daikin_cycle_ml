"""#1464 bug hunt: a P1/P2 review must not break unrelated native control.

Each test reproduces one finding and fails on the code before the fix:
a broken review stopped the whole scan, the review fingerprint used
per-tick source IDs, a review re-routed functions configured for another
route, the trim route was re-resolved differently than it was chosen, and
a review could be removed while native control still depended on it.
"""
from types import SimpleNamespace as NS

import pytest
from homeassistant.helpers import entity_registry as er

from custom_components.daikin_cycle_ml import native_p1p2_receipts as receipts
from custom_components.daikin_cycle_ml import native_routes, native_standalone
from custom_components.daikin_cycle_ml.engine.native_feature_inventory import FeatureCopy
from custom_components.daikin_cycle_ml.native_pairing import administer, reviewed_p1p2
from custom_components.daikin_cycle_ml.native_profiles import SUN
from custom_components.daikin_cycle_ml.native_provider import Blocked
from tests.test_1461_p1p2_review import confirm, site


def _item(s, **prefs):
    return FeatureCopy(s.entry.entry_id, "native." + SUN, SUN, "1.1.5", "fixture", True, frozenset(),
                       tuple({"dcm_sensor": s.cycle.entity_id, "method": "auto", **prefs}.items()), (), zone="main")


async def test_broken_review_blocks_only_the_p1p2_route(hass):
    s = site(hass)
    await confirm(hass, s)
    # The budget entity is disabled after the review: resolve() now fails.
    s.registry.async_update_entity(s.budget, disabled_by=er.RegistryEntryDisabler.USER)
    with pytest.raises(Blocked, match="missing_or_ambiguous_budget"):
        reviewed_p1p2(hass, s.entry)
    runtime = NS(hass=hass, entry=s.entry, raw_p1p2=None)
    await receipts.synchronize(runtime)          # raised before #1464: the whole scan stopped
    assert runtime.raw_p1p2 is None
    assert runtime.raw_p1p2_blocker == "missing_or_ambiguous_budget"


async def test_review_survives_a_tick_without_one_source(hass):
    s = site(hass)
    s.entry.runtime_data = NS(data=NS(source_entity_ids=(s.source,)))
    pair = await confirm(hass, s)
    # The coordinator rebuilds this every tick; a sensor can drop out or it can be None.
    s.entry.runtime_data.data.source_entity_ids = (s.source, s.readback)
    assert reviewed_p1p2(hass, s.entry) == pair
    s.entry.runtime_data.data.source_entity_ids = None
    assert reviewed_p1p2(hass, s.entry) == pair


async def test_review_does_not_capture_a_function_set_to_another_backend(hass, monkeypatch):
    s = site(hass)
    await confirm(hass, s)

    def reached(*_args):
        raise Blocked("reached_channels")

    monkeypatch.setattr(native_routes, "channels", reached)
    # Before #1464 the reviewed P1/P2 branch refused this with ambiguous_target
    # instead of resolving the function's own Onecta / room route.
    for prefs in (dict(backend="onecta"), dict(method="room"), dict(offset_entity="number.other")):
        with pytest.raises(Blocked, match="reached_channels"):
            native_routes._bind(hass, s.entry, s.cycle, _item(s, **prefs), "scope", s.coordinator, set())
    # An auto offset function still gets the reviewed route as a candidate.
    route = native_routes._bind(hass, s.entry, s.cycle, _item(s), "scope", s.coordinator, set())
    assert route.reviewed and route.targets == (s.target,)


def test_trim_route_is_re_resolved_the_way_it_was_chosen(monkeypatch):
    # The same target resolves to a reviewed route (native=True) or to the
    # installation-scoped one (native=False); only the latter was recorded.
    monkeypatch.setattr(native_standalone, "feedback", lambda _rt, _b, _t, *, native=False: "sensor.fb")
    monkeypatch.setattr(native_standalone, "resolve",
                        lambda _rt, _b, _t, _s, _c, *, native=False: ("reviewed" if native else "installation"))
    chosen = native_standalone.digest(repr("installation"))
    found = native_standalone.route(NS(), NS(), pinned=("onecta", "number.offset", chosen))
    assert found == ("onecta", "number.offset", chosen)
    # Without a recorded fingerprint the reviewed resolution still comes first.
    assert native_standalone.route(NS(), NS(), pinned=("onecta", "number.offset"))[2] \
        == native_standalone.digest(repr("reviewed"))
    # Neither matches: report the reviewed resolution; exclusive() then says binding_changed.
    assert native_standalone.route(NS(), NS(), pinned=("onecta", "number.offset", "other"))[2] \
        == native_standalone.digest(repr("reviewed"))

    def refused(*_args, native=False):
        raise Blocked("review_required" if native else "device_mismatch")

    monkeypatch.setattr(native_standalone, "resolve", refused)
    with pytest.raises(Blocked, match="review_required"):   # the first blocker is reported
        native_standalone.route(NS(), NS(), pinned=("onecta", "number.offset", chosen))


async def test_a_mandate_keeps_its_installation_route_after_a_review(hass, monkeypatch):
    s = site(hass)
    direct = native_routes.Route("onecta", "offset", ("number.offset",), ("sensor.offset",), "", "pinned")
    reviewed = native_routes.Route("p1p2", "offset", (s.target,), (s.readback,), s.budget, "new", True, "pair")
    outcome = {}

    def fake_bind(*_args, reviewed=True):
        result = outcome["reviewed" if reviewed else "direct"]
        if isinstance(result, Blocked):
            raise result
        return result

    monkeypatch.setattr(native_routes, "_bind", fake_bind)
    item = _item(s)
    # The review now wins the auto selection, but the old mandate stays put.
    outcome.update(reviewed=reviewed, direct=direct)
    assert native_routes.bind(hass, s.entry, s.cycle, item, "scope", s.coordinator, set(), pinned="pinned") == direct
    # A broken review (resolve fails) does not take the mandate down with it.
    outcome.update(reviewed=Blocked("review_required"))
    assert native_routes.bind(hass, s.entry, s.cycle, item, "scope", s.coordinator, set(), pinned="pinned") == direct
    # Any other route is still a changed binding, and an unrelated failure stays visible.
    outcome.update(reviewed=reviewed, direct=native_routes.Route("onecta", "offset", ("number.x",), ("sensor.x",), "", "other"))
    with pytest.raises(Blocked, match="binding_changed"):
        native_routes.bind(hass, s.entry, s.cycle, item, "scope", s.coordinator, set(), pinned="pinned")
    outcome.update(reviewed=Blocked("review_required"), direct=Blocked("device_mismatch"))
    with pytest.raises(Blocked, match="review_required"):
        native_routes.bind(hass, s.entry, s.cycle, item, "scope", s.coordinator, set(), pinned="pinned")


async def test_review_is_not_removed_while_native_control_uses_it(hass):
    s = site(hass)
    await confirm(hass, s)
    pick = {"backend": "p1p2", "operation": "heating_offset"}
    journal = NS(read=lambda: _row(None))
    s.entry.runtime_data = NS(control=NS(native=NS(provider=object(), transfer=None, reserved=False,
                                                   live=NS(field=NS(pins={})), journal=journal)))
    with pytest.raises(Blocked, match="route_in_use"):
        await administer(hass, s.entry, "admin", {"action": "remove", **pick})
    assert reviewed_p1p2(hass, s.entry) is not None
    # An open command in the journal counts too.
    s.entry.runtime_data.control.native.provider = None
    journal.read = lambda: _row(NS(autonomy="", command="send"))
    with pytest.raises(Blocked, match="route_in_use"):
        await administer(hass, s.entry, "admin", {"action": "remove", **pick})
    # Once native control is idle, the review can be removed.
    journal.read = lambda: _row(None)
    await administer(hass, s.entry, "admin", {"action": "remove", **pick})
    assert reviewed_p1p2(hass, s.entry) is None


async def _row(value):
    return value


async def test_one_bridge_serves_one_installation(hass):
    """#1462: two DCM installations cannot review the same P1/P2 bridge, and
    each keeps its own raw-receipt observer scope."""
    from pytest_homeassistant_custom_component.common import MockConfigEntry

    from custom_components.daikin_cycle_ml.const import DOMAIN

    s = site(hass)
    pair = await confirm(hass, s)
    other_source = s.role(s.device("other_ESPAltherma", "ESP32"), "sensor", "other_esp", "other_telemetry", "online")
    second = MockConfigEntry(domain=DOMAIN, data=dict(source_type="monolithic", source_sensor=other_source,
                                                      model="epra12eav3"))
    second.add_to_hass(hass)
    with pytest.raises(Blocked, match="another_installation_uses_route"):
        await administer(hass, second, "admin", {"action": "review", **s.pick})
    assert reviewed_p1p2(hass, second) is None and reviewed_p1p2(hass, s.entry) == pair
    # Observer scopes are per reviewed binding: a second receiver for the same
    # binding is refused instead of sharing (or hijacking) the first one.
    hass.data.setdefault(receipts.KEY, {})[pair.binding] = object()
    runtime = NS(hass=hass, entry=s.entry, raw_p1p2=None)
    with pytest.raises(Blocked, match="p1p2_receipt_scope_in_use"):
        await receipts.synchronize(runtime)
