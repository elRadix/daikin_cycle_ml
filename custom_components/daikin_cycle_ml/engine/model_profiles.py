"""Model-specific default profiles for Daikin Cycle ML."""
from __future__ import annotations

import logging
from typing import Any

from ..model_inventory import MONITORING_MODELS
from ..model_metadata import model_supply_phases
from ..const import (
    CORE_ATTRIBUTES,
    DEFAULT_COMPRESSOR_RPS_THRESHOLD,
    DEFAULT_DEFROST_INTERVAL_MIN,
    DEFAULT_DHW_PENDULUM_CPH,
    DEFAULT_FALLBACK_POWER_THRESHOLD_W,
    DEFAULT_GOOD_CYCLE_RATIO,
    DEFAULT_GOOD_DT_K,
    DEFAULT_GOOD_OFF_MIN,
    DEFAULT_GOOD_RUN_MIN,
    DEFAULT_MAX_CYCLE_DURATION_MIN,
    DEFAULT_PENDULUM_CPD,
    DEFAULT_PENDULUM_CPH,
    DEFAULT_SETPOINT_OSC_THRESHOLD,
    DEFAULT_SHORT_CYCLE_RATIO,
    DEFAULT_SHORT_OFF_MIN,
    DEFAULT_SHORT_RUN_MIN,
    DEFAULT_TARGET_CYCLES_PER_DAY,
    MODEL_BASISPROFIEL,
    MODEL_CUSTOM,
    MODEL_EBLA04EV3,
    MODEL_EBLA06EV3,
    MODEL_EBLA08EV3,
    MODEL_EBLA09DA3W1,
    MODEL_EBLA14D3W1,
    MODEL_EBLQ05CV3,
    MODEL_EBLQ07CV3,
    MODEL_EBLQ11CV3,
    MODEL_EBLQ14CV3,
    MODEL_EBLQ16CV3,
    MODEL_EBLQ11CW1,
    MODEL_EBLQ14CW1,
    MODEL_EBLQ16CW1,
    MODEL_EDLA04EV3,
    MODEL_EDLA06EV3,
    MODEL_EDLA08EV3,
    MODEL_EDLA09D3V3,
    MODEL_EDLA11D3V3,
    MODEL_EDLA14D3V3,
    MODEL_EDLA16D3V3,
    MODEL_EDLQ05CV3,
    MODEL_EDLQ07CV3,
    MODEL_EDLQ11CV3,
    MODEL_EDLQ14CV3,
    MODEL_EDLQ16CV3,
    MODEL_EKHBRD011,
    MODEL_EKHBRD014,
    MODEL_EKHBRD016,
    MODEL_EPGA10DAV3,
    MODEL_EPGA11DAV3,
    MODEL_EPGA14DAV3,
    MODEL_EPGA16DAV3,
    MODEL_EPRA04EAV3,
    MODEL_EPRA06EAV3,
    MODEL_EPRA08EAV3,
    MODEL_EPRA10EAV3,
    MODEL_EPRA11EAV3,
    MODEL_EPRA12EAV3,
    MODEL_EPRA14DAV3,
    MODEL_EPRA14DAW17,
    MODEL_EPRA14EAV3,
    MODEL_EPRA16DAV3,
    MODEL_EPRA16EAV3,
    MODEL_EPRA18DAV3,
    MODEL_EPRA18EAV3,
    MODEL_EPSK06AW1,
    MODEL_EPSK08AW1,
    MODEL_EPSK10AW1,
    MODEL_EPSK12AW1,
    MODEL_EPSK14AW1,
    MODEL_ERGA04EAV3,
    MODEL_ERGA06EAV3,
    MODEL_ERGA08EAV3,
    MODEL_ERRA08EAV3,
    MODEL_ERRA10EAV3,
    MODEL_ERRA12EAV3,
    MODEL_ERLA04DAV3,
    MODEL_ERLA06DAV3,
    MODEL_ERLA08DAV3,
    MODEL_ERLA11DAV3,
    MODEL_ERLA12DAV3,
    MODEL_ERLA14DAV3,
    MODEL_ERLA16DAV3,
    MODEL_ERRQ011,
    MODEL_ERRQ014,
    MODEL_ERRQ016,
    MODEL_EVLQ05CV3,
    MODEL_EVLQ08CV3,
)

_LOGGER = logging.getLogger(__name__)

_BASE: dict[str, Any] = {
    "expects_brine": False,
    "compressor_rps_threshold": DEFAULT_COMPRESSOR_RPS_THRESHOLD,
    "fallback_power_threshold_w": DEFAULT_FALLBACK_POWER_THRESHOLD_W,
    "max_cycle_duration_min": DEFAULT_MAX_CYCLE_DURATION_MIN,
    "timer_reconcile_on_start": True,
    "short_run_threshold_min": DEFAULT_SHORT_RUN_MIN,
    "short_off_threshold_min": DEFAULT_SHORT_OFF_MIN,
    "short_cycle_ratio_threshold": DEFAULT_SHORT_CYCLE_RATIO,
    "pendulum_cycles_per_hour": DEFAULT_PENDULUM_CPH,
    "pendulum_cycles_per_day": DEFAULT_PENDULUM_CPD,
    "dhw_pendulum_cycles_per_hour": DEFAULT_DHW_PENDULUM_CPH,
    "defrost_interval_min": DEFAULT_DEFROST_INTERVAL_MIN,
    "setpoint_oscillation_threshold": DEFAULT_SETPOINT_OSC_THRESHOLD,
    "good_run_threshold_min": DEFAULT_GOOD_RUN_MIN,
    "good_dt_threshold_k": DEFAULT_GOOD_DT_K,
    "good_off_threshold_min": DEFAULT_GOOD_OFF_MIN,
    "target_cycles_per_day": DEFAULT_TARGET_CYCLES_PER_DAY,
    "good_cycle_min_ratio": DEFAULT_GOOD_CYCLE_RATIO,
}

# #175: High-temperature profile for HT split (EKHBRD+ERRQ) and HT outdoor
# (ERRQ-ERSQ). HT units run with delta-T ~10 K (vs 5 K for LT) and reach
# up to 80 C LWT. Values are specification-driven (Daikin service manuals:
# cycle time 5-95 min, anti-recycling 20-95 min default 50). Tuning pending
# live HT field data (#127 RFI).
_HT_PROFILE: dict[str, Any] = {
    **_BASE,
    "max_cycle_duration_min": 300,
    "defrost_interval_min": 45,
    "good_dt_threshold_k": 10.0,
    "short_run_threshold_min": 30,
    "target_cycles_per_day": 5,
}

MODEL_PROFILES: dict[str, dict[str, Any]] = {
    MODEL_BASISPROFIEL: {**_BASE},
    MODEL_EPRA04EAV3: {**_BASE},
    MODEL_EPRA06EAV3: {**_BASE},
    MODEL_EPRA08EAV3: {**_BASE},
    MODEL_EPRA10EAV3: {**_BASE},
    MODEL_EPRA11EAV3: {**_BASE},
    MODEL_EPRA12EAV3: {**_BASE, "pendulum_cycles_per_day": 35},
    MODEL_EPRA14EAV3: {**_BASE},
    # R32 hydrosplit: do not inherit the older EKHBRD/ERRQ cascade profile.
    MODEL_EPRA14DAW17: {**_BASE},
    MODEL_EPRA14DAV3: {**_BASE},
    MODEL_EPRA16DAV3: {**_BASE},
    MODEL_EPRA18DAV3: {**_BASE},
    MODEL_EPRA16EAV3: {**_BASE},
    MODEL_ERLA04DAV3: {**_BASE},
    MODEL_ERLA06DAV3: {**_BASE},
    MODEL_ERLA08DAV3: {**_BASE},
    MODEL_ERLA11DAV3: {**_BASE},
    MODEL_ERLA12DAV3: {**_BASE},
    MODEL_ERLA14DAV3: {**_BASE},
    MODEL_ERLA16DAV3: {**_BASE},
    MODEL_ERGA04EAV3: {**_BASE},
    MODEL_ERGA06EAV3: {**_BASE},
    MODEL_ERGA08EAV3: {**_BASE},
    MODEL_ERRA08EAV3: {**_BASE},
    MODEL_ERRA10EAV3: {**_BASE},
    MODEL_ERRA12EAV3: {**_BASE},
    MODEL_EPGA10DAV3: {**_BASE},
    MODEL_EPGA11DAV3: {**_BASE},
    MODEL_EPGA14DAV3: {**_BASE},
    MODEL_EPGA16DAV3: {**_BASE},
    MODEL_EDLA09D3V3: {**_BASE},
    MODEL_EDLA11D3V3: {**_BASE},
    MODEL_EDLA14D3V3: {**_BASE},
    MODEL_EDLA16D3V3: {**_BASE},
    MODEL_EDLA04EV3: {**_BASE},
    MODEL_EDLA06EV3: {**_BASE},
    MODEL_EDLA08EV3: {**_BASE},
    MODEL_EBLA04EV3: {**_BASE},
    MODEL_EBLA06EV3: {**_BASE},
    MODEL_EBLA08EV3: {**_BASE},
    MODEL_EBLA09DA3W1: {**_BASE},
    MODEL_EBLA14D3W1: {**_BASE},
    MODEL_EDLQ05CV3: {**_BASE},
    MODEL_EDLQ07CV3: {**_BASE},
    MODEL_EDLQ11CV3: {**_BASE},
    MODEL_EDLQ14CV3: {**_BASE},
    MODEL_EDLQ16CV3: {**_BASE},
    MODEL_EPSK06AW1: {**_BASE},
    MODEL_EPSK08AW1: {**_BASE},
    MODEL_EPSK10AW1: {**_BASE},
    MODEL_EPSK12AW1: {**_BASE},
    MODEL_EPSK14AW1: {**_BASE},
    MODEL_EPRA18EAV3: {**_BASE},
    MODEL_EBLQ05CV3: {**_BASE},
    MODEL_EBLQ07CV3: {**_BASE},
    MODEL_EBLQ11CV3: {**_BASE},
    MODEL_EBLQ14CV3: {**_BASE},
    MODEL_EBLQ16CV3: {**_BASE},
    MODEL_EBLQ11CW1: {**_BASE},
    MODEL_EBLQ14CW1: {**_BASE},
    MODEL_EBLQ16CW1: {**_BASE},
    MODEL_EKHBRD011: {**_HT_PROFILE},
    MODEL_EKHBRD014: {**_HT_PROFILE},
    MODEL_EKHBRD016: {**_HT_PROFILE},
    MODEL_ERRQ011: {**_HT_PROFILE},
    MODEL_ERRQ014: {**_HT_PROFILE},
    MODEL_ERRQ016: {**_HT_PROFILE},
    MODEL_EVLQ05CV3: {**_BASE},
    MODEL_EVLQ08CV3: {**_BASE},
    MODEL_CUSTOM: {**_BASE},
    **{key: {**_BASE} for key in MONITORING_MODELS},
}


def get_profile(model: str) -> dict[str, Any]:
    """Return a copy of the profile for model (fallback: basisprofiel)."""
    from ..const import MODEL_ALIASES  # v1.13.2 alias resolution
    model = MODEL_ALIASES.get(model, model) if model else model
    profile = MODEL_PROFILES.get(model)
    if profile is None:
        _LOGGER.debug("Unknown model %r - using basisprofiel", model)
        profile = MODEL_PROFILES[MODEL_BASISPROFIEL]
    return dict(profile)


def expected_attributes(model: str) -> list[str]:
    """Required + recommended attribute keys for this model."""
    _ = get_profile(model)
    return list(CORE_ATTRIBUTES)


def defaults_for(model: str) -> dict[str, Any]:
    """Return option defaults dict (without the expects_brine flag)."""
    profile = get_profile(model)
    profile.pop("expects_brine", None)
    phases = model_supply_phases(model)
    if phases is not None:
        profile["supply_phases"] = str(phases)
    return profile
