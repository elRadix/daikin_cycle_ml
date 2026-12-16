"""#1173: characterize synthetic very-low-output hydraulic readings."""

from __future__ import annotations

import shutil
from datetime import datetime

import pytest

from tests.test_efficiency_native_card import _case, _run, _set

pytestmark = pytest.mark.skipif(not shutil.which("node"), reason="node not installed")

FLOW_LMIN = 6.5
DELTA_K = 1.6
# In this fixture only, treat the readings as simultaneous. This is derived
# water-side output, not a separate thermal meter or a minimum-flow rating.
THERMAL_KW = 4.186 * FLOW_LMIN * DELTA_K / 60
SYNTHETIC_CONFIGURED_LIMIT_LMIN = 7


def _sample(
    *,
    heating: bool = False,
    with_limit: bool = False,
    active: str | None = None,
    recent_defrost: bool = False,
) -> dict:
    config = {"target_dt": 5}
    if with_limit:
        config["min_flow"] = SYNTHETIC_CONFIGURED_LIMIT_LMIN
    sample = _case("nl", history={}, config=config)
    _set(sample, "thermal_power_live", state=str(THERMAL_KW), input_rps=8,
         input_flow_lmin=FLOW_LMIN, input_dt_k=DELTA_K, lwt_c=30)
    for role in ("defrost_active", "dhw_active", "buh_active"):
        _set(sample, role, state="on" if role == active else "off")
    _set(sample, "current_cycle", state="heating" if heating else "unknown", started_at=None)
    if recent_defrost:
        now = datetime.fromisoformat(sample["now"]).timestamp()
        _set(sample, "defrost_count_today", last_defrost_ts=now - 7 * 60)
    return sample


def test_synthetic_very_low_output_is_not_evidence_of_excess_flow():
    out = _run({
        "mode_unknown": _sample(),
        "heating": _sample(heating=True),
        "heating_limit": _sample(heating=True, with_limit=True),
        "mode_unknown_limit": _sample(with_limit=True),
        "backup_heat": _sample(heating=True, active="buh_active"),
        "backup_heat_limit": _sample(heating=True, with_limit=True, active="buh_active"),
        "defrost": _sample(heating=True, active="defrost_active"),
        "defrost_limit": _sample(heating=True, with_limit=True, active="defrost_active"),
        "recent_defrost_limit": _sample(heating=True, with_limit=True, recent_defrost=True),
    })["cases"]
    for name in ("mode_unknown", "mode_unknown_limit", "backup_heat"):
        assert out[name]["v"]["water"] == ["info", "w_dt_observed"], name
        assert out[name]["v"]["hydraulics"] == ["info", "h_observed"], name
    assert out["heating"]["v"]["water"] == ["info", "w_dt_low"]
    assert out["heating"]["v"]["hydraulics"] == ["info", "h_observed"]
    assert out["heating_limit"]["v"]["water"] == ["info", "w_dt_flow_limit"]
    for name in ("heating_limit", "backup_heat_limit", "recent_defrost_limit"):
        assert out[name]["v"]["hydraulics"] == ["bad", "h_below_min"], name
    for name in ("backup_heat_limit", "recent_defrost_limit"):
        assert out[name]["v"]["water"] == ["info", "w_dt_observed"], name
    for name in ("defrost", "defrost_limit"):
        assert out[name]["v"]["water"] == ["info", "w_defrost"], name
        assert out[name]["v"]["hydraulics"] == ["info", "h_observed"], name
    for result in out.values():
        for tab in result["html"].values():
            assert 'data-dx="flow_high"' not in tab
            assert 'data-dx="flow_low"' not in tab
