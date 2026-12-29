"""Passive curve-residual observation never becomes independent control feedback."""
from dataclasses import replace
from datetime import UTC, datetime
from types import SimpleNamespace

import pytest

from custom_components.daikin_cycle_ml import native_offset_shadow as shadow
from custom_components.daikin_cycle_ml.engine.offset_shadow import Curve, Monitor, Sample, evaluate
from homeassistant.helpers import entity_registry as er
from tests.test_1474_options import options
from tests.test_1651_onecta_first import site

CURVE = Curve(-15, 20, 45, 28, 20, 60)


def reading(ts, offset, *, outdoor=3, curve=CURVE, **kwargs):
    water = curve.cold_water + (curve.mild_water - curve.cold_water) * (outdoor-curve.cold_out)/(curve.mild_out-curve.cold_out) + offset
    return replace(Sample(ts, ts, ts, outdoor, water, offset, curve), **kwargs)


def spans(step=1):
    return tuple(reading(t, 0) for t in (820, 880, 940)), tuple(reading(t, step) for t in (1060, 1120, 1180))


@pytest.mark.parametrize("step", [-1, 1])
def test_minute_reports_and_return(step):
    before, after = spans(step)
    assert evaluate(before, after, 1000) == "correlated"
    restored = tuple(reading(t, 0) for t in (1300, 1360, 1420))
    assert evaluate(after, restored, 1240) == "correlated"
    monitor = Monitor()
    for point in before:
        monitor.feed(point, 700)
    for point in after:
        monitor.feed(point, 1000)
        monitor.feed(point, 1000)  # repeated scans are not fresh evidence
    assert monitor.correlated == 1 and monitor.unconfirmed == 0
    for point in restored:
        monitor.feed(point, 1240)
    assert monitor.correlated == 2


@pytest.mark.parametrize("curve", [Curve(4, 3, 45, 28, 20, 60), Curve(-15, 20, 28, 45, 20, 60),
                                   Curve(-15, 20, 45, 28, 29, 60), Curve(-15, float('nan'), 45, 28, 20, 60),
                                   Curve(-41, 20, 45, 28, 20, 60), Curve(-15, 41, 45, 28, 20, 60),
                                   Curve(-15, 20, 45, 28, 9, 60), Curve(-15, 20, 45, 28, 20, 81)])
def test_invalid_curve(curve):
    assert not curve.valid() and curve.residual(3, 33) is None


@pytest.mark.parametrize("kwargs", [dict(outdoor=-14), dict(outdoor=19), dict(water=21), dict(water=59),
                                     dict(at=float('nan')), dict(offset=float('inf')), dict(clear=False),
                                     dict(outdoor_at=800), dict(water_at=800), dict(outdoor_at=1001),
                                     dict(water_at=1001), dict(outdoor_at=950), dict(water=float('nan'))])
def test_invalid_sample(kwargs):
    point = replace(reading(1000, 0), **kwargs)
    assert point.residual() is None


def test_curve_near_limit():
    narrow = Curve(-15, 20, 22, 20, 20, 60)
    assert narrow.residual(18, 30) is None


def test_negative_cases_and_curve_shift():
    before, after = spans()
    assert evaluate(before[:2], after, 1000) == "unconfirmed"
    assert evaluate(before, after[:2], 1000) == "unconfirmed"
    assert evaluate(before, after, float('nan')) == "unconfirmed"
    assert evaluate(before, tuple(reading(t, 2) for t in (1060,1120,1180)), 1000) == "unconfirmed"
    shifted = replace(CURVE, cold_water=CURVE.cold_water+1, mild_water=CURVE.mild_water+1)
    assert evaluate(before, tuple(reading(t, 1, curve=shifted) for t in (1060,1120,1180)), 1000) == "unconfirmed"
    # The curve changes but the number does not. No transition to score.
    monitor = Monitor()
    for point in (*before, *tuple(reading(t, 0, curve=shifted) for t in (1060,1120,1180))):
        monitor.feed(point, 700)
    assert monitor.correlated == monitor.unconfirmed == 0
    # A cached pre-command water/outdoor value, a late or duplicate report,
    # an unchanged physical target and incorrect absolute baseline all fail.
    for invalid in [replace(after[0], water_at=940), replace(after[0], outdoor_at=940),
                    replace(after[0], at=1301), replace(after[0], water=before[-1].water),
                    replace(after[0], offset=-1), replace(after[0], clear=False)]:
        assert evaluate(before, (invalid,*after[1:]), 1000) == "unconfirmed"
    assert evaluate(before, (after[0], after[0], after[-1]), 1000) == "unconfirmed"
    assert evaluate((replace(before[0], at=1001), *before[1:]), after, 1000) == "unconfirmed"
    assert evaluate((replace(before[0], offset=1), *before[1:]), after, 1000) == "unconfirmed"
    assert evaluate((replace(before[0], water=before[0].water+1), *before[1:]), after, 1000) == "unconfirmed"
    assert evaluate((replace(before[0], water=before[0].water-.2), replace(before[1], water=before[1].water+.2), before[2]), after, 1000) == "unconfirmed"
    assert evaluate(before, (replace(after[0], water=after[0].water-.2), replace(after[1], water=after[1].water+.2), after[2]), 1000) == "unconfirmed"
    assert evaluate(tuple(replace(p, water=p.water-.2) for p in before), tuple(replace(p, water=p.water+.2) for p in after), 1000) == "unconfirmed"


def test_rapid_reversal_and_missing_or_late():
    before, after = spans()
    monitor = Monitor()
    for point in before:
        monitor.feed(point, 700)
    monitor.feed(replace(after[0], outdoor_at=990, water_at=990), 1000)
    assert not monitor.after
    monitor.feed(after[0], 1000)
    monitor.feed(reading(1100, 0), 1090)
    assert monitor.correlated == 0 and monitor.unconfirmed == 1
    monitor.feed("defrost", 1090)
    assert monitor.unconfirmed == 2 and monitor.status == "defrost"
    monitor.feed(reading(1100, 0, outdoor=19), 1090)
    assert monitor.status == "limits"
    for point in before:
        monitor.feed(point, 700)
    monitor.feed(reading(1360, 1), 1000)
    assert monitor.unconfirmed == 3
    monitor.reset()
    assert monitor.unconfirmed == 3


async def test_real_registry_capture_and_stale(hass, monkeypatch):
    s = await site(hass, monkeypatch)
    registry = er.async_get(hass)
    origin = registry.async_get(s.own)
    # Existing fixture creates two ESP devices with identical identifiers only
    # in name; use the actual configured source device, not a name match.
    config = hass.config_entries.async_get_entry(origin.config_entry_id)
    mode = registry.async_get_or_create('sensor','mqtt','espaltherma_operation_mode', config_entry=config, device_id=origin.device_id).entity_id
    configured = registry.async_get_or_create('sensor', 'mqtt', 'espaltherma_iu_operation_mode', config_entry=config, device_id=origin.device_id).entity_id
    hass.states.async_set(configured, 'Heating + DHW')  # selectable mode is not actual activity
    out = registry.async_get_or_create('sensor','mqtt','espaltherma_r1toutdoor_air_temp', config_entry=config, device_id=origin.device_id).entity_id
    water = registry.async_get_or_create('sensor','mqtt','espaltherma_lw_setpoint_main', config_entry=config, device_id=origin.device_id).entity_id
    defrost = registry.async_get_or_create('binary_sensor','mqtt','espaltherma_defrost_operation', config_entry=config, device_id=origin.device_id).entity_id
    quiet = registry.async_get_or_create('binary_sensor','mqtt','espaltherma_low_noise_control', config_entry=config, device_id=origin.device_id).entity_id
    for key, value, attrs in [(mode,'Heating',{}),(out,'3',{'unit_of_measurement':'°C'}),(water,'36',{'unit_of_measurement':'°C'}),(defrost,'off',{}),(quiet,'off',{}),(s.offset,'0',{'unit_of_measurement':'K'})]:
        hass.states.async_set(key,value,attrs)
    binding = shadow.bind(hass,s.entry,s.offset)
    assert binding is not None
    settings = {'target':s.offset,'signature':binding.signature, **dict(zip(shadow.FIELDS,[-15,20,45,28,20,60]))}
    now = hass.states.get(water).last_reported.timestamp()+.1
    result, stamp = shadow.sample(hass,s.entry,settings,now)
    assert result is not None and stamp <= now
    assert shadow.sample(hass,s.entry,settings,now+121)[0] == "stale"
    saved_mode = hass.states.get(binding.wd)
    hass.states.async_set(binding.wd, 'fixed')
    assert shadow.sample(hass,s.entry,settings,now+1)[0] == "onecta"
    hass.states.async_set(binding.wd, saved_mode.state)
    target_row = registry.async_get(s.offset)
    cloud_config = hass.config_entries.async_get_entry(target_row.config_entry_id)
    extra_mode = registry.async_get_or_create('sensor','daikin_onecta','duplicate_climateControlMainZone_setpointMode', config_entry=cloud_config, device_id=target_row.device_id, translation_key='setpointmode').entity_id
    assert shadow.bind(hass,s.entry,s.offset) is None
    registry.async_remove(extra_mode)
    assert shadow.sample(hass,s.entry,{**settings,'signature':'bad'},now)[0] == "pairing"
    hass.states.async_set(mode, 'DHW')
    assert shadow.sample(hass,s.entry,settings,now+1)[0] == "not_heating"
    hass.states.async_set(mode, 'Heating')
    hass.states.async_set(defrost,'on')
    assert shadow.sample(hass,s.entry,settings,now+1)[0] == "defrost"
    hass.states.async_set(water, '36', {})
    assert shadow.sample(hass,s.entry,settings,now+1)[0] == "incomplete"
    assert shadow.bind(hass,s.entry,s.climate) is None
    flow = options(hass, s.entry)
    old_options = dict(s.entry.options)
    hass.config_entries.async_update_entry(s.entry, options={**old_options, shadow.KEY: 'malformed'})
    assert (await flow.async_step_offset_shadow())["step_id"] == "offset_shadow"
    hass.config_entries.async_update_entry(s.entry, options=old_options)
    form = await flow.async_step_offset_shadow()
    assert form["step_id"] == "offset_shadow"
    values = {**settings, "enabled": True, "same_pump": True}
    bad = await flow.async_step_offset_shadow({**values, "same_pump": False})
    assert bad["errors"]["base"] == "offset_shadow_inputs"
    bad = await flow.async_step_offset_shadow({**values, "mild_out": None})
    assert bad["errors"]["base"] == "offset_shadow_inputs"
    good = await flow.async_step_offset_shadow(values)
    assert good["data"][shadow.KEY]["signature"] == binding.signature
    hass.config_entries.async_update_entry(s.entry, options=good["data"])
    ticks, stops, unloads = [], [], []
    def track(_hass, fn, interval, **_kwargs):
        assert interval.total_seconds() == 10
        ticks.append(fn)
        return lambda: stops.append(True)
    monkeypatch.setattr(shadow, "async_track_time_interval", track)
    entry = SimpleNamespace(options=good["data"], entry_id=s.entry.entry_id, async_on_unload=unloads.append)
    original_sample = shadow.sample
    monkeypatch.setattr(shadow, "sample", lambda *_: ("stale", now))
    shadow.setup(hass, entry)
    assert shadow.status(hass,s.entry) == ('waiting',0,0)
    ticks[0](datetime.now(UTC))
    assert shadow.status(hass,s.entry) == ('stale',0,0)
    hass.config_entries.async_update_entry(s.entry, options=good["data"])
    placeholders = (await flow.async_step_offset_shadow())["description_placeholders"]
    assert placeholders["status"] == "No recent ESPAltherma reading"
    unloads[0]()
    assert stops == [True] and shadow.status(hass,s.entry) == ('disabled',0,0)
    disabled = await flow.async_step_offset_shadow({"enabled": False})
    assert shadow.KEY not in disabled["data"]
    # Different-device combined source is not borrowed while the separate
    # source is configured, even if its defrost bit is newer.
    cloud_packet = s.device('Other ESPAltherma', 'ESP32')
    packet = s.role(cloud_packet, 'sensor', 'espaltherma', 'combined_shadow', 'Online')
    attrs = {'R1T-Outdoor air temp.':3, 'LW setpoint (main)':36, 'Operation Mode':'Heating',
             'Defrost Operation':'OFF', 'Low noise control':'OFF', 'I/U operation mode':'Heating + DHW'}
    hass.states.async_set(packet,'Online',attrs)
    assert shadow.bind(hass,s.entry,s.offset).local.get('packet') is None
    old = dict(s.entry.data)
    hass.config_entries.async_update_entry(s.entry,data={**old,'source_sensor':packet,'source_type':'monolithic'})
    combined = shadow.bind(hass,s.entry,s.offset)
    assert combined is not None and combined.local == {'packet':packet}
    combined_cfg = {**settings,'signature':combined.signature}
    result, _ = original_sample(hass,s.entry,combined_cfg,now+1)
    assert result is not None and result.water_at == result.outdoor_at
    for bad, why in (({'Defrost Operation':'ON'}, 'defrost'), ({'Defrost Operation':'1'}, 'defrost'),
                     ({'Operation Mode':'DHW'}, 'not_heating'), ({'Outdoor air temp.(R1T)':3}, 'incomplete'),
                     ({'LW setpoint (main)':'invalid'}, 'incomplete')):
        hass.states.async_set(packet,'Online',{**attrs,**bad})
        assert original_sample(hass,s.entry,combined_cfg,now+1)[0] == why
    without = {k: v for k, v in attrs.items() if k not in ('Low noise control', 'Defrost Operation')}
    hass.states.async_set(packet,'Online',without)
    assert original_sample(hass,s.entry,combined_cfg,now+1)[0] == 'incomplete'      # defrost itself stays required
    # Quiet mode is optional and no condition (#1439). A firmware may send 0 and 1.
    hass.states.async_set(packet,'Online',{**without, 'Silent Mode':'ON', 'Defrost Operation':'0'})
    assert original_sample(hass,s.entry,combined_cfg,now+1)[0].water == 36
    hass.states.async_set(packet,'Online',{**attrs,'retained':True})
    assert original_sample(hass,s.entry,combined_cfg,now+1)[0] == 'stale'
    hass.states.async_set(packet,'Online',attrs)
    assert original_sample(hass,s.entry,combined_cfg,now+121)[0] == 'stale'
    hass.config_entries.async_update_entry(s.entry,data=old)
    registry.async_remove(quiet)
    assert shadow.bind(hass,s.entry,s.offset) == binding       # an installation without this reading
    registry.async_remove(defrost)
    assert shadow.bind(hass,s.entry,s.offset) is None
    assert (await flow.async_step_offset_shadow(values))["errors"]["base"] == "offset_shadow_inputs"
    assert shadow.status(hass,s.entry) == ('disabled',0,0)
    shadow.setup(hass,SimpleNamespace(options={},entry_id=s.entry.entry_id))
    assert shadow.status(hass,s.entry) == ('disabled',0,0)


def test_invalid_curve_settings():
    with pytest.raises(ValueError):
        shadow.curve_from(dict.fromkeys(shadow.FIELDS, 1))


def test_a_step_as_reported_from_the_field():
    """One step down and back up (#1439): the setpoint follows within 40 seconds, so one report still shows the old one."""
    curve = Curve(-10, 15, 33, 27, 25, 37)

    def at(ts, offset, water):
        return Sample(ts, ts, ts, 10.0, water, offset, curve)
    monitor = Monitor()
    for ts in (820, 880, 940):
        monitor.feed(at(ts, -1, 27.1), 700)
    for ts, water in ((1015, 27.1), (1060, 26.1), (1120, 26.1), (1180, 26.1)):
        monitor.feed(at(ts, -2, water), 1000)
    assert (monitor.status, monitor.correlated, monitor.unconfirmed) == ("correlated", 1, 0)
    for ts in range(1240, 1900, 60):
        monitor.feed(at(ts, -2, 26.1), 1000)
    for ts, water in ((1915, 26.1), (1960, 27.1), (2020, 27.1), (2080, 27.1)):
        monitor.feed(at(ts, -1, water), 1900)
    assert (monitor.correlated, monitor.unconfirmed) == (2, 0)
    # A setpoint that never moves stays unconfirmed when the window ends.
    monitor = Monitor()
    for ts in (820, 880, 940):
        monitor.feed(at(ts, -1, 27.1), 700)
    for ts in (1060, 1120, 1180, 1240, 1301):
        monitor.feed(at(ts, -2, 27.1), 1000)
    assert (monitor.status, monitor.correlated, monitor.unconfirmed) == ("unconfirmed", 0, 1)
