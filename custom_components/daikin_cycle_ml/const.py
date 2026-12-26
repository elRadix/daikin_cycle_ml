"""Constants for the Daikin Cycle ML integration."""
from __future__ import annotations

from typing import Any

# Monitoring-only codes from ESPAltherma data/as_numbers.json (f1fbfca4)
# Keep these variants distinct: shared firmware does not imply shared COP.
MONITORING_MODELS: dict[str, str] = {
    "ebla09da3v3": "ebla",
    "ebla09da3v3u": "ebla",
    "ebla09dav3": "ebla",
    "ebla09dav3u": "ebla",
    "ebla09daw1": "ebla",
    "ebla11da3v3": "ebla",
    "ebla11da3w1": "ebla",
    "ebla11dav3": "ebla",
    "ebla11daw1": "ebla",
    "ebla14da3v3": "ebla",
    "ebla14dav3": "ebla",
    "ebla14daw1": "ebla",
    "ebla16da3v3": "ebla",
    "ebla16da3v37": "ebla",
    "ebla16da3w1": "ebla",
    "ebla16da3w17": "ebla",
    "ebla16dav3": "ebla",
    "ebla16dav37": "ebla",
    "ebla16daw1": "ebla",
    "ebla16daw17": "ebla",
    "eblq011ca3v3": "eblq",
    "eblq011ca3w1": "eblq",
    "eblq014ca3v3": "eblq",
    "eblq014ca3w1": "eblq",
    "eblq016ca3v3": "eblq",
    "eblq016ca3w1": "eblq",
    "edla09da3w1": "edla",
    "edla09dav3": "edla",
    "edla09daw1": "edla",
    "edla11da3w1": "edla",
    "edla11dav3": "edla",
    "edla11daw1": "edla",
    "edla14da3w1": "edla",
    "edla14dav3": "edla",
    "edla14daw1": "edla",
    "edla16da3v3": "edla",
    "edla16da3w1": "edla",
    "edla16da3w17": "edla",
    "edla16dav3": "edla",
    "edla16dav37": "edla",
    "edla16daw1": "edla",
    "edla16daw17": "edla",
    "edlq011ca3v3": "edlq",
    "edlq011ca3w1": "edlq",
    "edlq011caw1": "edlq",
    "edlq014ca3v3": "edlq",
    "edlq014ca3w1": "edlq",
    "edlq014caw1": "edlq",
    "edlq016ca3v3": "edlq",
    "edlq016ca3w1": "edlq",
    "edlq016caw1": "edlq",
    "ejha04aav3": "ejha",
    "epra08eaw1": "epra",
    "epra10eaw1": "epra",
    "epra12eaw1": "epra",
    "epra14dbw17": "epra",
    "epra16daw17": "epra",
    "epra16dbw17": "epra",
    "epra18daw17": "epra",
    "epra18dbw17": "epra",
    "epsk06arv3": "epsk",
    "epsk08arv3": "epsk",
    "epsk10arv3": "epsk",
    "epsks04arv3": "epsks",
    "epsks06arv3": "epsks",
    "epsks07arv3": "epsks",
    "erga04dav3": "erga",
    "erga04dav3a": "erga",
    "erga06dav3": "erga",
    "erga06dav3a": "erga",
    "erga08dav3": "erga",
    "erga08dav3a": "erga",
    "erhq006bav3": "erhq",
    "erhq007bav3": "erhq",
    "erhq008bav3": "erhq",
    "erhq011bav3": "erhq",
    "erhq014bav3": "erhq",
    "erhq016bav3": "erhq",
    "erla03dav3": "erla",
    "erla11d2w18": "erla",
    "erla11daw18": "erla",
    "erla14d2w18": "erla",
    "erla14daw18": "erla",
    "erla16d2w18": "erla",
    "erla16daw1": "erla",
    "erla16daw18": "erla",
    "erlq004cav3": "erlq",
    "erlq006bav3": "erlq",
    "erlq006cav3": "erlq",
    "erlq007bav3": "erlq",
    "erlq008bav3": "erlq",
    "erlq008cav3": "erlq",
    "erlq011bav3": "erlq",
    "erlq011cav3": "erlq",
    "erlq014bav3": "erlq",
    "erlq014cav3": "erlq",
    "erlq016bav3": "erlq",
    "erlq016cav3": "erlq",
    "erra08eaw17": "erra",
    "erra10eaw17": "erra",
    "erra12eaw17": "erra",
    "egsah06da9w": "geo",
    "egsah06da9w2": "geo",
    "egsah06uda9w": "geo",
    "egsah06uda9w2": "geo",
    "egsah10da9w": "geo",
    "egsah10da9w2": "geo",
    "egsah10uda9w": "geo",
    "egsah10uda9w2": "geo",
    "egsax06da9w": "geo",
    "egsax06da9w2": "geo",
    "egsax06da9wg": "geo",
    "egsax06da9wg2": "geo",
    "egsax06uda9w": "geo",
    "egsax06uda9w2": "geo",
    "egsax10da9w": "geo",
    "egsax10da9w2": "geo",
    "egsax10da9wg": "geo",
    "egsax10da9wg2": "geo",
    "egsax10uda9w": "geo",
    "egsax10uda9w2": "geo",
    "egsqh10s18aa9w": "geo",
    "rgsqh10s18aa9w": "geo",
    "ehbh04ca3v": "lt",
    "ehbh04cb3v": "lt",
    "ehbh04cb3vu": "lt",
    "ehbh04cbv": "lt",
    "ehbh08ca3v": "lt",
    "ehbh08ca9w": "lt",
    "ehbh08cb3v": "lt",
    "ehbh08cb3vu": "lt",
    "ehbh08cb9w": "lt",
    "ehbh08cbv": "lt",
    "ehbh11cb3v": "lt",
    "ehbh11cb9w": "lt",
    "ehbh11cbv": "lt",
    "ehbh16ca3v": "lt",
    "ehbh16ca9w": "lt",
    "ehbh16cb3v": "lt",
    "ehbh16cb9w": "lt",
    "ehbh16cbv": "lt",
    "ehbx04ca3v": "lt",
    "ehbx04cb3v": "lt",
    "ehbx08ca3v": "lt",
    "ehbx08ca9w": "lt",
    "ehbx08cb3v": "lt",
    "ehbx08cb9w": "lt",
    "ehbx11cb3v": "lt",
    "ehbx11cb9w": "lt",
    "ehbx16ca3v": "lt",
    "ehbx16ca9w": "lt",
    "ehbx16cb3v": "lt",
    "ehbx16cb9w": "lt",
    "ehvh04s18cb3v": "lt",
    "ehvh04s18cb3vf": "lt",
    "ehvh04s18cbv": "lt",
    "ehvh04su18cb6w": "lt",
    "ehvh08s18cb3v": "lt",
    "ehvh08s18cb3vf": "lt",
    "ehvh08s18cbv": "lt",
    "ehvh08s26ca9w": "lt",
    "ehvh08s26cb9w": "lt",
    "ehvh08s26cbv": "lt",
    "ehvh08su18cb6w": "lt",
    "ehvh08su26cb6w": "lt",
    "ehvh11s18cb3v": "lt",
    "ehvh11s26cb9w": "lt",
    "ehvh11s26cbv": "lt",
    "ehvh11su26cb6w": "lt",
    "ehvh16s18ca3v": "lt",
    "ehvh16s18cb3v": "lt",
    "ehvh16s26ca9w": "lt",
    "ehvh16s26cb9w": "lt",
    "ehvh16s26cbv": "lt",
    "ehvh16su26cb6w": "lt",
    "ehvx04s18ca3v": "lt",
    "ehvx04s18cb3v": "lt",
    "ehvx08s18ca3v": "lt",
    "ehvx08s18cb3v": "lt",
    "ehvx08s26ca9w": "lt",
    "ehvx08s26cb9w": "lt",
    "ehvx11s18cb3v": "lt",
    "ehvx11s26cb9w": "lt",
    "ehvx16s18ca3v": "lt",
    "ehvx16s18cb3v": "lt",
    "ehvx16s26ca9w": "lt",
    "ehvx16s26cb9w": "lt",
    "ehvz04s18cb3v": "lt",
    "ehvz08s18cb3v": "lt",
    "ehvz16s18cb3v": "lt",
    "rhbh04ca3v": "lt",
    "rhbh04cb3v": "lt",
    "rhbh08ca9w": "lt",
    "rhbh08cb9w": "lt",
    "rhbh11cb9w": "lt",
    "rhbh16ca9w": "lt",
    "rhbh16cb9w": "lt",
    "rhbx04ca3v": "lt",
    "rhbx04cb3v": "lt",
    "rhbx08ca9w": "lt",
    "rhbx08cb9w": "lt",
    "rhbx11cb9w": "lt",
    "rhbx16ca9w": "lt",
    "rhbx16cb9w": "lt",
    "sppmultihybrid05": "multi",
    "sppmultihybrid08": "multi",
    "ewsah06da9w": "ws",
    "ewsah06da9w2": "ws",
    "ewsah06uda9w": "ws",
    "ewsah06uda9w2": "ws",
    "ewsax06da9w": "ws",
    "ewsax06da9w2": "ws",
    "ewsax06uda9w": "ws",
    "ewsax06uda9w2": "ws",
}

MONITORING_ALIASES: dict[str, str] = {
    "epsk06av3": "epsk06arv3",
    "epsk08av3": "epsk08arv3",
    "epsk10av3": "epsk10arv3",
    "epsks04av3": "epsks04arv3",
    "epsks06av3": "epsks06arv3",
    "epsks07av3": "epsks07arv3",
    "ejha04av3": "ejha04aav3",
    "ehfh03s18da3v": "erla03dav3",
    "ehfh03s18dj3v": "erla03dav3",
    "ehfz03s18da3v": "erla03dav3",
    "ehfz03s18dj3v": "erla03dav3",
    "edla09da3v3": "edla09d3v3",
    "edla11da3v3": "edla11d3v3",
    "edla14da3v3": "edla14d3v3",
    "edla16da3v37": "edla16d3v3",
}

DOMAIN = "daikin_cycle_ml"
NAME = "Daikin Cycle ML"
VERSION = "2.0.0-beta.17"

# --- Coordinator ---
UPDATE_INTERVAL_SECONDS = 30

# R288: dt_s cap and warning threshold for energy accumulator.
ENERGY_DT_CAP_S = 300.0
# BUH within this long after a defrost belongs to the defrost (water recovery)
DEFROST_BUH_RECOVERY_S = 900.0
# R315 safety net: force-close runaway cycles (stuck pump signal, etc).
# 48h covers legitimate long modulating runs (weather-compensated
# Daikin units routinely exceed 18h in steady winter operation);
# still caps true runaway cycles that never report pump-off.
MAX_CYCLE_DURATION_S = 48 * 3600.0

# --- Sanity gates for cycle aggregates (#129, #124) ---
# COP: MIN+MAX in _collect_cycle_averages; Thermal: MAX only.
MIN_SAMPLES_FOR_AVG = 3
MAX_COP = 11.0
MAX_THERMAL_KW = 14.0
MIN_THERMAL_SAMPLES = 3  # v1.19.7 #12
"""Absolute maximum cycle duration before forced close (R315)."""
ENERGY_DT_WARN_S = 60.0
ENERGY_PERSIST_INTERVAL_S = 30.0

# v1.12.0 (#105): transient cycle classification thresholds
# A cycle is transient if: duration < TRANSIENT_MAX_DURATION_S
# OR (duration < TRANSIENT_NEAR_MAX_DURATION_S
#     AND dT_max < TRANSIENT_NEAR_MAX_DT_K
#     AND rps_max >= TRANSIENT_NEAR_MIN_RPS)
TRANSIENT_MAX_DURATION_S = 120
TRANSIENT_NEAR_MAX_DURATION_S = 300
TRANSIENT_NEAR_MAX_DT_K = 3.0
TRANSIENT_NEAR_MIN_RPS = 40.0

# --- Source sensor ---
SOURCE_SENSOR_ENTITY = "sensor.althermasensors"

# --- Defaults: cycle detection ---
DEFAULT_COMPRESSOR_RPS_THRESHOLD = 3
DEFAULT_FALLBACK_POWER_THRESHOLD_W = 200
DEFAULT_MAX_CYCLE_DURATION_MIN = int(MAX_CYCLE_DURATION_S // 60)

# --- Defaults: pendulum thresholds ---
DEFAULT_SHORT_RUN_MIN = 20
DEFAULT_SHORT_OFF_MIN = 5
DEFAULT_SHORT_CYCLING_WINDOW_MIN = 60
DEFAULT_SHORT_CYCLING_MIN_CYCLES = 3
DEFAULT_SHORT_CYCLE_RATIO = 50
DEFAULT_PENDULUM_CPH = 4
DEFAULT_PENDULUM_CPD = 40
DEFAULT_DHW_PENDULUM_CPH = 3
DEFAULT_DEFROST_INTERVAL_MIN = 30
DEFAULT_SETPOINT_OSC_THRESHOLD = 6

# --- Defaults: quality thresholds ---
DEFAULT_GOOD_RUN_MIN = 45
DEFAULT_GOOD_DT_K = 5.0
DEFAULT_GOOD_OFF_MIN = 20
DEFAULT_TARGET_CYCLES_PER_DAY = 8
DEFAULT_GOOD_CYCLE_RATIO = 60

# v1.4.1 BUG-3: score threshold for good-cycle counter.
GOOD_CYCLE_MIN_SCORE = 70

# --- Defaults: notifications ---
DEFAULT_PERSISTENT_ENABLED = True
DEFAULT_NOTIFY_SERVICE = ""
DEFAULT_QUIET_HOURS_ENABLED = False
DEFAULT_QUIET_HOURS_START = "22:00"
DEFAULT_QUIET_HOURS_END = "07:00"
DEFAULT_ALERT_AGGREGATION_MIN = 30
DEFAULT_ACTION_ADVICE_ENABLED = True
DEFAULT_RETENTION_ENABLED = True
DEFAULT_CYCLE_RETENTION_DAYS = 90
DEFAULT_ALERT_RETENTION_DAYS = 90
KMEANS_STALE_AFTER_DAYS = 14

# --- I6 (v1.9.0): energy_daily_anomaly ---
ENERGY_ANOMALY_SIGMA_THRESHOLD = 2.0
ENERGY_ANOMALY_FLOOR_KWH = 2.0  # electrical, absolute
ENERGY_ANOMALY_MIN_DAYS = 7
DEFAULT_VACUUM_ENABLED = True

# --- Model identifiers ---
MODEL_BASISPROFIEL = "basisprofiel"
MODEL_EPRA12EAV3 = "epra12eav3"
MODEL_EPRA08EAV3 = "epra08eav3"
MODEL_ERLA11DAV3 = "erla11dav3"
MODEL_CUSTOM = "custom"

MODEL_EPRA04EAV3 = "epra04eav3"
MODEL_EPRA06EAV3 = "epra06eav3"
MODEL_EPRA10EAV3 = "epra10eav3"
MODEL_EPRA11EAV3 = "epra11eav3"
MODEL_EPRA14EAV3 = "epra14eav3"
MODEL_EPRA14DAW17 = "epra14daw17"
# Altherma 3 H HT split, single-phase (V3), ETVH/ETVX/ETBH/ETSH16 indoor units
MODEL_EPRA14DAV3 = "epra14dav3"
MODEL_EPRA16DAV3 = "epra16dav3"
MODEL_EPRA18DAV3 = "epra18dav3"
MODEL_EPRA16EAV3 = "epra16eav3"
MODEL_ERLA04DAV3 = "erla04dav3"
MODEL_ERLA06DAV3 = "erla06dav3"
MODEL_ERLA08DAV3 = "erla08dav3"
MODEL_ERLA12DAV3 = "erla12dav3"
MODEL_ERLA14DAV3 = "erla14dav3"
MODEL_ERLA16DAV3 = "erla16dav3"
MODEL_ERGA04EAV3 = "erga04eav3"
MODEL_ERGA06EAV3 = "erga06eav3"
MODEL_ERGA08EAV3 = "erga08eav3"
MODEL_ERGA08EVH7 = "erga08evh7"
# #522: Altherma 3 R MT split (ELV/ELB/ELS indoor + ERRA08-12EV3 outdoor)
MODEL_ERRA08EAV3 = "erra08eav3"
MODEL_ERRA10EAV3 = "erra10eav3"
MODEL_ERRA12EAV3 = "erra12eav3"
MODEL_EPGA10DAV3 = "epga10dav3"
MODEL_EPGA11DAV3 = "epga11dav3"
MODEL_EPGA14DAV3 = "epga14dav3"
MODEL_EPGA16DAV3 = "epga16dav3"
MODEL_EDLA09D3V3 = "edla09d3v3"
MODEL_EDLA11D3V3 = "edla11d3v3"
MODEL_EDLA14D3V3 = "edla14d3v3"
MODEL_EDLA16D3V3 = "edla16d3v3"
# #533: Daikin Altherma 3 M low capacity monobloc, heating only (EDLA04-08E2V3 /
# E3V3: the E3V3 adds a 3 kW back-up heater)
MODEL_EDLA04EV3 = "edla04ev3"
MODEL_EDLA06EV3 = "edla06ev3"
MODEL_EDLA08EV3 = "edla08ev3"
MODEL_EBLA04EV3 = "ebla04ev3"
MODEL_EBLA06EV3 = "ebla06ev3"
MODEL_EBLA08EV3 = "ebla08ev3"
MODEL_EBLA09DA3W1 = "ebla09da3w1"
MODEL_EBLA14D3W1 = "ebla14d3w1"
MODEL_EDLQ05CV3 = "edlq05cv3"
MODEL_EDLQ07CV3 = "edlq07cv3"
MODEL_EDLQ11CV3 = "edlq11cv3"
MODEL_EDLQ14CV3 = "edlq14cv3"
MODEL_EDLQ16CV3 = "edlq16cv3"
MODEL_EPSK06AW1 = "epsk06aw1"
MODEL_EPSK08AW1 = "epsk08aw1"
MODEL_EPSK10AW1 = "epsk10aw1"
MODEL_EPSK12AW1 = "epsk12aw1"
MODEL_EPSK14AW1 = "epsk14aw1"
MODEL_EPRA18EAV3 = "epra18eav3"

# LT monobloc EBLQ CV3 (R-410A)
MODEL_EBLQ05CV3 = "eblq05cv3"
MODEL_EBLQ07CV3 = "eblq07cv3"
MODEL_EBLQ11CV3 = "eblq11cv3"
MODEL_EBLQ14CV3 = "eblq14cv3"
MODEL_EBLQ16CV3 = "eblq16cv3"
MODEL_EBLQ11CW1 = "eblq11cw1"
MODEL_EBLQ14CW1 = "eblq14cw1"
MODEL_EBLQ16CW1 = "eblq16cw1"

# HT split EKHBRD + ERRQ (R-410A, up to 80 C LWT)
MODEL_EKHBRD011 = "ekhbrd011"
MODEL_EKHBRD014 = "ekhbrd014"
MODEL_EKHBRD016 = "ekhbrd016"

# HT outdoor ERRQ-ERSQ (R-410A, up to 80 C LWT)
MODEL_ERRQ011 = "errq011"
MODEL_ERRQ014 = "errq014"
MODEL_ERRQ016 = "errq016"
MODEL_EVLQ05CV3 = "evlq05cv3"
MODEL_EVLQ08CV3 = "evlq08cv3"


MODEL_CHOICES = [
    MODEL_BASISPROFIEL,
    MODEL_EPRA04EAV3,
    MODEL_EPRA06EAV3,
    MODEL_EPRA08EAV3,
    MODEL_EPRA10EAV3,
    MODEL_EPRA11EAV3,
    MODEL_EPRA12EAV3,
    MODEL_EPRA14EAV3,
    MODEL_EPRA14DAW17,
    MODEL_EPRA14DAV3,
    MODEL_EPRA16DAV3,
    MODEL_EPRA18DAV3,
    MODEL_EPRA16EAV3,
    MODEL_ERLA04DAV3,
    MODEL_ERLA06DAV3,
    MODEL_ERLA08DAV3,
    MODEL_ERLA11DAV3,
    MODEL_ERLA12DAV3,
    MODEL_ERLA14DAV3,
    MODEL_ERLA16DAV3,
    MODEL_ERGA04EAV3,
    MODEL_ERGA06EAV3,
    MODEL_ERGA08EAV3,
    MODEL_ERGA08EVH7,
    MODEL_ERRA08EAV3,
    MODEL_ERRA10EAV3,
    MODEL_ERRA12EAV3,
    MODEL_EPGA10DAV3,
    MODEL_EPGA11DAV3,
    MODEL_EPGA14DAV3,
    MODEL_EPGA16DAV3,
    MODEL_EDLA09D3V3,
    MODEL_EDLA11D3V3,
    MODEL_EDLA14D3V3,
    MODEL_EDLA16D3V3,
    MODEL_EDLA04EV3,
    MODEL_EDLA06EV3,
    MODEL_EDLA08EV3,
    MODEL_EBLA04EV3,
    MODEL_EBLA06EV3,
    MODEL_EBLA08EV3,
    MODEL_EBLA09DA3W1,
    MODEL_EBLA14D3W1,
    MODEL_EDLQ05CV3,
    MODEL_EDLQ07CV3,
    MODEL_EDLQ11CV3,
    MODEL_EDLQ14CV3,
    MODEL_EDLQ16CV3,
    MODEL_EPSK06AW1,
    MODEL_EPSK08AW1,
    MODEL_EPSK10AW1,
    MODEL_EPSK12AW1,
    MODEL_EPSK14AW1,
    MODEL_EPRA18EAV3,
    MODEL_EBLQ05CV3,
    MODEL_EBLQ07CV3,
    MODEL_EBLQ11CV3,
    MODEL_EBLQ14CV3,
    MODEL_EBLQ16CV3,
    MODEL_EBLQ11CW1,
    MODEL_EBLQ14CW1,
    MODEL_EBLQ16CW1,
    MODEL_EKHBRD011,
    MODEL_EKHBRD014,
    MODEL_EKHBRD016,
    MODEL_ERRQ011,
    MODEL_ERRQ014,
    MODEL_ERRQ016,
    MODEL_EVLQ05CV3,
    MODEL_EVLQ08CV3,
    MODEL_CUSTOM,
    *MONITORING_MODELS,
]

MODEL_LABELS = {
    MODEL_BASISPROFIEL: "Basic profile (safe defaults)",
    MODEL_EPRA04EAV3: "Daikin Altherma 3 H MT - EPRA04EAV3",
    MODEL_EPRA06EAV3: "Daikin Altherma 3 H MT - EPRA06EAV3",
    MODEL_EPRA08EAV3: "Daikin Altherma 3 H MT - EPRA08EAV3",
    MODEL_EPRA10EAV3: "Daikin Altherma 3 H MT - EPRA10EAV3",
    MODEL_EPRA11EAV3: "Daikin Altherma 3 H MT - EPRA11EAV3",
    MODEL_EPRA12EAV3: "Daikin Altherma 3 H MT - EPRA12EAV3",
    MODEL_EPRA14EAV3: "Daikin Altherma 3 H MT - EPRA14EAV3",
    MODEL_EPRA14DAW17: "Daikin Altherma 3 H HT - EPRA14DAW17",
    MODEL_EPRA14DAV3: "Daikin Altherma 3 H HT - EPRA14DAV3",
    MODEL_EPRA16DAV3: "Daikin Altherma 3 H HT - EPRA16DAV3",
    MODEL_EPRA18DAV3: "Daikin Altherma 3 H HT - EPRA18DAV3",
    MODEL_EPRA16EAV3: "Daikin Altherma 3 H MT - EPRA16EAV3",
    MODEL_ERLA04DAV3: "Daikin Altherma 3 R - ERLA04DAV3",
    MODEL_ERLA06DAV3: "Daikin Altherma 3 R - ERLA06DAV3",
    MODEL_ERLA08DAV3: "Daikin Altherma 3 R - ERLA08DAV3",
    MODEL_ERLA11DAV3: "Daikin Altherma 3 R - ERLA11DAV3",
    MODEL_ERLA12DAV3: "Daikin Altherma 3 R - ERLA12DAV3",
    MODEL_ERLA14DAV3: "Daikin Altherma 3 R - ERLA14DAV3",
    MODEL_ERLA16DAV3: "Daikin Altherma 3 R - ERLA16DAV3",
    MODEL_ERGA04EAV3: "Daikin Altherma 3 R - ERGA04EAV3 (Split)",
    MODEL_ERGA06EAV3: "Daikin Altherma 3 R - ERGA06EAV3 (Split)",
    MODEL_ERGA08EAV3: "Daikin Altherma 3 R - ERGA08EAV3 (Split)",
    MODEL_ERGA08EVH7: "Daikin Altherma 3 R - ERGA08EVH7 (Split)",
    MODEL_ERRA08EAV3: "Daikin Altherma 3 R MT - ERRA08EAV3 (Split)",
    MODEL_ERRA10EAV3: "Daikin Altherma 3 R MT - ERRA10EAV3 (Split)",
    MODEL_ERRA12EAV3: "Daikin Altherma 3 R MT - ERRA12EAV3 (Split)",
    MODEL_EPGA10DAV3: "Daikin Altherma 3 R - EPGA10DAV3 (Split high capacity)",
    MODEL_EPGA11DAV3: "Daikin Altherma 3 R - EPGA11DAV3 (Split high capacity)",
    MODEL_EPGA14DAV3: "Daikin Altherma 3 R - EPGA14DAV3 (Split high capacity)",
    MODEL_EPGA16DAV3: "Daikin Altherma 3 R - EPGA16DAV3 (Split high capacity)",
    MODEL_EDLA09D3V3: "Daikin Altherma 3 H HT - EDLA09D3V3",
    MODEL_EDLA11D3V3: "Daikin Altherma 3 H HT - EDLA11D3V3",
    MODEL_EDLA14D3V3: "Daikin Altherma 3 H HT - EDLA14D3V3",
    MODEL_EDLA16D3V3: "Daikin Altherma 3 H HT - EDLA16D3V3",
    MODEL_EDLA04EV3: "Daikin Altherma 3 M - EDLA04EV3 (low capacity, E2V3 / E3V3)",
    MODEL_EDLA06EV3: "Daikin Altherma 3 M - EDLA06EV3 (low capacity, E2V3 / E3V3)",
    MODEL_EDLA08EV3: "Daikin Altherma 3 M - EDLA08EV3 (low capacity, E2V3 / E3V3)",
    MODEL_EBLA04EV3: "Daikin Altherma 3 H - EBLA04EV3",
    MODEL_EBLA06EV3: "Daikin Altherma 3 H - EBLA06EV3",
    MODEL_EBLA08EV3: "Daikin Altherma 3 H - EBLA08EV3",
    MODEL_EBLA09DA3W1: "Daikin Altherma 3 M - EBLA09DA3W1 (3-phase R32)",
    MODEL_EBLA14D3W1: "Daikin Altherma 3 M - EBLA14D3W1 (3-phase R32)",
    MODEL_EDLQ05CV3: "Daikin Altherma Monobloc - EDLQ05CV3",
    MODEL_EDLQ07CV3: "Daikin Altherma Monobloc - EDLQ07CV3",
    MODEL_EDLQ11CV3: "Daikin Altherma Monobloc - EDLQ11CV3",
    MODEL_EDLQ14CV3: "Daikin Altherma Monobloc - EDLQ14CV3",
    MODEL_EDLQ16CV3: "Daikin Altherma Monobloc - EDLQ16CV3",
    MODEL_EPSK06AW1: "Daikin Altherma 4 H - EPSK06AW1 (R290)",
    MODEL_EPSK08AW1: "Daikin Altherma 4 H - EPSK08AW1 (R290)",
    MODEL_EVLQ05CV3: "Daikin Altherma R Hybrid - EVLQ05CV3 (5kW)",
    MODEL_EVLQ08CV3: "Daikin Altherma R Hybrid - EVLQ08CV3 (8kW)",
    MODEL_EPSK10AW1: "Daikin Altherma 4 H - EPSK10AW1 (R290)",
    MODEL_EPSK12AW1: "Daikin Altherma 4 H - EPSK12AW1 (R290)",
    MODEL_EPSK14AW1: "Daikin Altherma 4 H - EPSK14AW1 (R290)",
    MODEL_EPRA18EAV3: "Daikin Altherma 3 H MT - EPRA18EAV3",
    MODEL_EBLQ05CV3: "Daikin Altherma Monobloc - EBLQ05CV3",
    MODEL_EBLQ07CV3: "Daikin Altherma Monobloc - EBLQ07CV3",
    MODEL_EBLQ11CV3: "Daikin Altherma Monobloc - EBLQ11CV3",
    MODEL_EBLQ14CV3: "Daikin Altherma Monobloc - EBLQ14CV3",
    MODEL_EBLQ16CV3: "Daikin Altherma Monobloc - EBLQ16CV3",
    MODEL_EBLQ11CW1: "Daikin Altherma Monobloc - EBLQ011CAW1 (3-phase)",
    MODEL_EBLQ14CW1: "Daikin Altherma Monobloc - EBLQ014CAW1 (3-phase)",
    MODEL_EBLQ16CW1: "Daikin Altherma Monobloc - EBLQ016CAW1 (3-phase)",
    MODEL_EKHBRD011: "Daikin Altherma HT - EKHBRD011 + ERRQ011",
    MODEL_EKHBRD014: "Daikin Altherma HT - EKHBRD014 + ERRQ014",
    MODEL_EKHBRD016: "Daikin Altherma HT - EKHBRD016 + ERRQ016",
    MODEL_ERRQ011: "Daikin Altherma HT outdoor - ERRQ011-ERSQ011",
    MODEL_ERRQ014: "Daikin Altherma HT outdoor - ERRQ014-ERSQ014",
    MODEL_ERRQ016: "Daikin Altherma HT outdoor - ERRQ016-ERSQ016",
    MODEL_CUSTOM: "Custom (own heat pump)",
    **{key: f"Daikin {key.upper()} (monitoring only)" for key in MONITORING_MODELS},
}

# --- Core attribute keys (fixed set, not user-selectable) ---
ATTR_COP = "COP"
ATTR_INV_FREQUENCY_RPS = "INV frequency (rps)"
# #615: the P1/P2 bridge's compressor on/off, for a bridge that publishes no
# compressor frequency (EVLQ hybrid): it starts and ends runs in its place.
ATTR_COMPRESSOR_ON_P1P2 = "Compressor on (P1/P2)"
ATTR_INV_FREQUENCY_2_RPS = "INV frequency 2 (rps)"
ATTR_OPERATION_MODE = "Operation Mode"
ATTR_IU_OPERATION_MODE = "I/U operation mode"
CONF_DHW_PRESENT = "dhw_present"
DHW_PRESENT_AUTO = "auto"
DHW_PRESENT_ALWAYS = "always"
DHW_PRESENT_NEVER = "never"

ATTR_3WAY_VALVE = "3way valve(On:DHW_Off:Space)"
ATTR_DEFROST_OPERATION = "Defrost Operation"
ATTR_LEAVING_WATER_AFTER_BUH = "Leaving water temp. after BUH (R2T)"
# Compressor-side supply temp, preferred by physics.dt_from_attrs
ATTR_LEAVING_WATER_BEFORE_BUH = "Leaving water temp. before BUH (R1T)"
ATTR_INLET_WATER_R4T = "Inlet water temp.(R4T)"
ATTR_DHW_TANK_TEMP = "DHW tank temp. (R5T)"
ATTR_OUTDOOR_AIR_R1T = "Outdoor air temp.(R1T)"
ATTR_FLOW_SENSOR = "Flow sensor (l/min)"
ATTR_INDOOR_AMBIENT_R1T = "Indoor ambient temp. (R1T)"
ATTR_WATER_PUMP_OPERATION = "Water pump operation"
ATTR_BUH_STEP1 = "BUH Step1"
ATTR_BUH_STEP2 = "BUH Step2"
ATTR_LW_SETPOINT = "LW setpoint (main)"
ATTR_TARGET_COND_TEMP = "Target Cond. Temp."
# Hybrid (EVLQ series) — optional, only present on ALTHERMA(HYBRID).h
ATTR_BOILER_OPERATION_DEMAND = "Boiler Operation Demand"
ATTR_BOILER_DHW_DEMAND = "Boiler DHW Demand"
ATTR_HYBRID_OP_MODE = "Hybrid Op. Mode"
# #288: ESPAltherma register 0x60 byte 11 (commented out by default). Its
# presence means the user enabled bivalent reporting on a non-EVLQ unit.
ATTR_BIVALENT_OPERATION = "Bivalent Operation"
ATTR_BE_COP = "BE COP"
R5T_DISCONNECTED_THRESHOLD = -20.0

CORE_ATTRIBUTES = [
    ATTR_INV_FREQUENCY_RPS,
    ATTR_OPERATION_MODE,
    ATTR_IU_OPERATION_MODE,
    ATTR_3WAY_VALVE,
    ATTR_DEFROST_OPERATION,
    ATTR_LEAVING_WATER_AFTER_BUH,
    ATTR_INLET_WATER_R4T,
    ATTR_OUTDOOR_AIR_R1T,
    ATTR_FLOW_SENSOR,
    ATTR_WATER_PUMP_OPERATION,
    ATTR_BUH_STEP1,
    ATTR_BUH_STEP2,
    ATTR_LW_SETPOINT,
]

# Legacy alias — kept for backwards-compatible imports.
OPTIONAL_ATTRIBUTES = [
    ATTR_INV_FREQUENCY_RPS,
    ATTR_BOILER_OPERATION_DEMAND,
    ATTR_BOILER_DHW_DEMAND,
    ATTR_HYBRID_OP_MODE,
]

# #435: structurally optional core labels. A unit without a DHW tank
# (e.g. EHBX wall-mounted + ERGA) has no 3-way valve; ESPAltherma then
# never publishes it. Absent = "no DHW", not a misconfiguration: it
# stays consumed (DHW detection) but never raises a repair, never counts
# against the wizard check and never freezes cycle detection.
STRUCTURALLY_OPTIONAL_ATTRIBUTES = [ATTR_3WAY_VALVE]

REQUIRED_ATTRIBUTES = [
    a for a in CORE_ATTRIBUTES
    if a not in OPTIONAL_ATTRIBUTES
    and a not in STRUCTURALLY_OPTIONAL_ATTRIBUTES
]

# #435: labels whose absence freezes cycle detection (the #109 guard for
# partial publishes after a restart). Only what the detector needs to
# open / close a run and classify its mode; BUH steps are tracked
# per-tick by _tick_buh_and_defrost and do not drive detection, so a
# model without a backup heater keeps detecting cycles.
# Discussion #454 (EDLA monobloc, ESPAltherma v1): "I/U operation mode"
# and "Water pump operation" are commented out in several ESPAltherma
# definitions. Both have a fallback in the detector ("Operation Mode"
# classifies the mode; a missing pump state never blocks a run), so their
# absence is reported (repair, wizard count) but does not freeze detection.
DETECTION_CRITICAL_ATTRIBUTES = [
    a for a in REQUIRED_ATTRIBUTES
    if a not in (
        ATTR_BUH_STEP1, ATTR_BUH_STEP2,
        ATTR_IU_OPERATION_MODE, ATTR_WATER_PUMP_OPERATION,
        # #189: the detector never reads the setpoint (setpoint tracking
        # does); Altherma HT outdoor definitions do not publish it
        ATTR_LW_SETPOINT,
    )
]

# --- v1.20.0 #281: consumed attributes (runtime transparency contract) ---
# CONSUMED_ATTRIBUTES is the operational contract between the attribute
# reader (monolithic) / v2 resolver (individual) and every downstream
# consumer: cycle detection, COP calculation, thermal power, DHW
# classification, stooklijn advice, hybrid analytics, comfort analysis.
#
# REQUIRED_ATTRIBUTES (11 since #435) is the STRICT repair-triggering subset.
# CONSUMED_ATTRIBUTES (22) is a SUPERSET of REQUIRED, so any required
# label is automatically also a consumed label. Missing consumed labels
# are surfaced via resolver.missing_consumed, coordinator INFO logs,
# binary_sensor.missing_attrs attributes, and diagnostics — never hidden.
#
# Missing consumed-but-not-required labels do NOT trigger a repair issue
# (a non-DHW model has no R5T; a non-BUH model has no BUH Step1/2 — both
# are legitimately absent, not a misconfiguration).
# v1.20.0 #281: ESPAltherma Stats synthetic labels (optional power-ups).
# Published by ESPAltherma as both monolithic attributes and v2 entities
# (sensor.espaltherma_stats_*). Used by the COP cascade to align with
# ESPAltherma's on-device computation. When missing (older firmware),
# COP falls back to the computed path. Surfaced via missing_consumed
# (transparency) but NOT via repair (no noise for users whose firmware
# doesn't publish Stats).
V2_STATS_CONSUMED_LABELS: list[str] = [
    "Stats: Heat output (kW)",                # V2_STATS_HEAT_KEY
    "Stats: Electrical input estimated (kW)", # V2_STATS_KEY
    "Stats: Electricalinput estimated (kW)",  # V2_STATS_KEY_TYPO (firmware typo)
]

CONSUMED_ATTRIBUTES: list[str] = [
    *CORE_ATTRIBUTES,
    ATTR_INV_FREQUENCY_2_RPS,
    ATTR_COP,
    ATTR_DHW_TANK_TEMP,
    ATTR_INDOOR_AMBIENT_R1T,
    ATTR_LEAVING_WATER_BEFORE_BUH,
    ATTR_TARGET_COND_TEMP,
    ATTR_BOILER_OPERATION_DEMAND,
    ATTR_BOILER_DHW_DEMAND,
    ATTR_HYBRID_OP_MODE,
    ATTR_BE_COP,
    *V2_STATS_CONSUMED_LABELS,
]
# (invariants validated at end of module via _validate_attribute_sets)

# Downstream feature impact per consumed label. Used by coordinator logs,
# binary_sensor attributes, and diagnostics so the user can see EXACTLY
# which capability is inactive when a label is missing.
CONSUMED_ATTRIBUTE_FEATURES: dict[str, str] = {
    ATTR_OPERATION_MODE: "mode_classification",
    ATTR_IU_OPERATION_MODE: "mode_classification",
    ATTR_3WAY_VALVE: "dhw_detection",
    ATTR_DEFROST_OPERATION: "defrost_tracking",
    ATTR_LEAVING_WATER_AFTER_BUH: "thermal_power",
    ATTR_INLET_WATER_R4T: "thermal_power",
    ATTR_OUTDOOR_AIR_R1T: "thermal_power",
    ATTR_FLOW_SENSOR: "thermal_power",
    ATTR_WATER_PUMP_OPERATION: "cycle_detection",
    ATTR_BUH_STEP1: "buh_detection",
    ATTR_BUH_STEP2: "buh_detection",
    ATTR_LW_SETPOINT: "setpoint_tracking",
    ATTR_INV_FREQUENCY_RPS: "cycle_detection",
    ATTR_INV_FREQUENCY_2_RPS: "cascade_detection",
    ATTR_COP: "cop_calculation",
    ATTR_DHW_TANK_TEMP: "dhw_classification",
    ATTR_INDOOR_AMBIENT_R1T: "comfort_analysis",
    ATTR_LEAVING_WATER_BEFORE_BUH: "thermal_power",
    ATTR_TARGET_COND_TEMP: "heating_curve_advice",
    ATTR_BOILER_OPERATION_DEMAND: "hybrid_analytics",
    ATTR_BOILER_DHW_DEMAND: "hybrid_analytics",
    ATTR_HYBRID_OP_MODE: "hybrid_classification",
    ATTR_BE_COP: "hybrid_efficiency",
    # v1.20.0 #281: ESPAltherma Stats power-ups (see V2_STATS_CONSUMED_LABELS)
    "Stats: Heat output (kW)": "cop_calculation_v2_stats",
    "Stats: Electrical input estimated (kW)": "electrical_power_v2_stats",
    "Stats: Electricalinput estimated (kW)": "electrical_power_v2_stats",
}
# (invariants validated at end of module via _validate_features_mapping)

# --- Config-flow attribute-mode ---
ATTRIBUTE_MODE_AUTO = "auto"
ATTRIBUTE_MODE_MANUAL = "manual"


# --- Operation-mode values (from ESPAltherma) ---
OP_MODE_FAN_ONLY = "Fan Only"
OP_MODE_HEATING = "Heating"
OP_MODE_COOLING = "Cooling"
OP_MODE_DHW = "DHW"

# Internal normalized mode strings (lowercase, match classify_mode())
MODE_HEATING = "heating"
MODE_COOLING = "cooling"
MODE_DHW = "dhw"
MODE_DEFROST = "defrost"
MODE_UNKNOWN = "unknown"

# --- Tracker states ---
STATE_IDLE = "idle"
STATE_RUNNING = "running"

# --- Notification IDs (fixed -> overwrite, no spam) ---
NOTIF_ID_PENDULUM_HOURLY = f"{DOMAIN}_pendulum_hourly"
NOTIF_ID_PENDULUM_DAILY = f"{DOMAIN}_pendulum_daily"
NOTIF_ID_SHORT_RUN = f"{DOMAIN}_short_run"
NOTIF_ID_SHORT_OFF = f"{DOMAIN}_short_off"
NOTIF_ID_SHORT_CYCLING_PATTERN = f"{DOMAIN}_short_cycling_pattern"
NOTIF_ID_ML_ANOMALY = f"{DOMAIN}_ml_anomaly"
NOTIF_ID_SETPOINT_OSC = f"{DOMAIN}_setpoint_osc"
NOTIF_ID_COP_DEGRADATION = f"{DOMAIN}_cop_degradation"
NOTIF_ID_DEFROST_EXCESSIVE = f"{DOMAIN}_defrost_excessive"
NOTIF_ID_BUH_EXCESSIVE = f"{DOMAIN}_buh_excessive"
NOTIF_ID_SOURCE_STALE = f"{DOMAIN}_source_stale"
NOTIF_ID_COP_PHYSICALLY_IMPOSSIBLE = f"{DOMAIN}_cop_physically_impossible"
NOTIF_ID_MISSING_ATTRIBUTES = f"{DOMAIN}_missing_attributes"
NOTIF_ID_DHW_PENDULUM = f"{DOMAIN}_dhw_pendulum"
NOTIF_ID_HIGH_CYCLE_RATE = f"{DOMAIN}_high_cycle_rate"
NOTIF_ID_COP_VS_DATASHEET_LOW = f"{DOMAIN}_cop_vs_datasheet_low"
NOTIF_ID_DB_RETENTION_WARNING = f"{DOMAIN}_db_retention_warning"
NOTIF_ID_KMEANS_RETRAIN_STALE = f"{DOMAIN}_kmeans_retrain_stale"
NOTIF_ID_ENERGY_DAILY_ANOMALY = f"{DOMAIN}_energy_daily_anomaly"
NOTIF_ID_BLUEPRINT_MANUAL_CHANGE = f"{DOMAIN}_blueprint_manual_change"
NOTIF_ID_BLUEPRINT_HUNTING = f"{DOMAIN}_blueprint_hunting"

# --- Brine exclusion (confirmed absent on EPRA12: always 0) ---
BRINE_ALWAYS_ZERO = True

# --- 12c: notifications v2 + status updates ---
# Emoji constants: source uses backslash-U escapes to stay ASCII-only.
EMOJI_CRITICAL = "\U0001F534"
EMOJI_WARNING = "\U0001F7E0"
EMOJI_WATCH = "\U0001F7E1"
EMOJI_INFO = "\U0001F535"
EMOJI_OK = "\U0001F7E2"
EMOJI_STATUS = "\U0001F4CA"
EMOJI_PENDULUM = "\U0001F501"
EMOJI_SHORT_RUN = "\u23F1"
EMOJI_SHORT_OFF = "\U0001F4A4"
EMOJI_ML_ANOMALY = "\U0001F9E0"
EMOJI_SETPOINT = "\U0001F3AF"
EMOJI_DHW_PENDULUM = "\U0001F6BF"
EMOJI_HIGH_CYCLE_RATE = "\U0001F504"
EMOJI_COP_VS_DATASHEET = "\U0001F4CA"

SEVERITY_EMOJI = {
    "critical": EMOJI_CRITICAL,
    "warning": EMOJI_WARNING,
    "warn": EMOJI_WARNING,
    "watch": EMOJI_WATCH,
    "info": EMOJI_INFO,
    "ok": EMOJI_OK,
    "normal": EMOJI_OK,
    "status": EMOJI_STATUS,
}

ALERT_TYPE_EMOJI = {
    "pendulum_hourly": EMOJI_PENDULUM,
    "pendulum_daily": EMOJI_PENDULUM,
    "short_run": EMOJI_SHORT_RUN,
    "short_off": EMOJI_SHORT_OFF,
    "ml_anomaly": EMOJI_ML_ANOMALY,
    "setpoint_osc": EMOJI_SETPOINT,
    "cop_degradation": "\U0001F4C9",
    "defrost_excessive": "\u2744\uFE0F",
    "buh_excessive": "\U0001F525",
    "source_stale": "\U0001F4E1",
    "cop_physically_impossible": "\U0001F9EA",
    "missing_attributes": "\u2753",
    "cop_low": "\U0001F4C9",
    "stooklijn_advies": "\U0001F4C9",
    "dhw_pendulum": EMOJI_DHW_PENDULUM,
    "high_cycle_rate": EMOJI_HIGH_CYCLE_RATE,
    "cop_vs_datasheet_low": EMOJI_COP_VS_DATASHEET,
    "db_retention_warning": "\U0001F5C4\uFE0F",
    "kmeans_retrain_stale": "\u2699\uFE0F",
    "energy_daily_anomaly": "\u26A1\uFE0F",
    "short_cycling_pattern": "🔄",
    "blueprint_manual_change": "\u270B",
    "blueprint_hunting": "\U0001F501",
}

# Status update (periodic summary) - opt-in, default off
DEFAULT_NOTIFY_EMOJI_ENABLED = True
DEFAULT_STATUS_UPDATE_ENABLED = False
DEFAULT_STATUS_UPDATE_INTERVAL_HOURS = 24
NOTIF_ID_STATUS = f"{DOMAIN}_status"

# --- 12a: adaptive thresholds ---
DEFAULT_ADAPTIVE_THRESHOLDS_ENABLED = False
DEFAULT_ADAPTIVE_MIN_SAMPLES = 20
ADAPTIVE_MIN_SAMPLES_LOWER_BOUND = 5
ADAPTIVE_MIN_SAMPLES_UPPER_BOUND = 500

# --- COP analysis (batch 14b) ---
COP_SENSOR_ENTITY = "sensor.altherma_global_cop"
DEFAULT_COP_SAMPLE_INTERVAL_SECONDS = 600
# Real cadence of cop_samples rows while the compressor runs (#508 energy estimates)
COP_SAMPLE_INTERVAL_S = 300.0
DEFAULT_COP_RETENTION_DAYS = 365
DEFAULT_MODEL_STATE_RETENTION_DAYS = 400

# v1.4.2
COP_ROLLUP_WINDOW_HOURS = 720
DEFAULT_COP_ANALYSIS_DAYS = 30
DEFAULT_COMFORT_MIN_C = 20.0
DEFAULT_SEASON_START_MONTH = 10

# ---------- v1.6.0-C5: BUH step power by model ----------
# Daikin Altherma service handbook: BUH is 3kW step1 + 3kW or 6kW step2.
# Fallback (3.0, 3.0) underestimates EPRA/ERLA 11-16 with step2=6kW.
BUH_STEP_KW_BY_MODEL: dict[str, tuple[float, float]] = {
    "EPRA04": (3.0, 3.0),
    "EPRA06": (3.0, 3.0),
    "EPRA08": (3.0, 3.0),
    "EPRA11": (3.0, 6.0),
    "EPRA12": (3.0, 6.0),
    "EPRA14": (3.0, 6.0),
    "EPRA16": (3.0, 6.0),
    "ERLA04": (3.0, 3.0),
    "ERLA06": (3.0, 3.0),
    "ERLA08": (3.0, 3.0),
    "ERLA11": (3.0, 6.0),
    "ERLA12": (3.0, 6.0),
    "ERLA14": (3.0, 6.0),
    "ERLA16": (3.0, 6.0),
}
BUH_STEP_KW_DEFAULT: tuple[float, float] = (3.0, 3.0)


def buh_step_kw_for_model(model: str | None) -> tuple[float, float]:
    """Return (step1_kw, step2_kw) for a model key, fallback (3.0, 3.0)."""
    if not model:
        return BUH_STEP_KW_DEFAULT
    return BUH_STEP_KW_BY_MODEL.get(str(model).upper(), BUH_STEP_KW_DEFAULT)


def configured_buh_kw(value: Any, default: float) -> float:
    """A configured zero is a valid rating. Only a missing value takes the model default."""
    return default if value is None else float(value)


DEFAULT_COMFORT_MAX_C = 24.0
K_EMIT_DEFAULT = 0.20
LWT_STEP_MIN = 1.0
LWT_STEP_MAX = 3.0
LWT_TRACKING_TOLERANCE = 1.5
COMFORT_TOLERANCE = 1.0
# Tweakers feedback: the room counts as on its setpoint within 0.5 K (the
# efficiency card's "comfortable" band). Raising the curve is only advised
# below that band, lowering it only when the room is not below it.
ROOM_OK_K = 0.5
DEFAULT_INDOOR_TEMP_SENSOR: str | None = None
DEFAULT_COP_AVG_LOOKBACK_DAYS = 1

# --- FEAT-2: live thermal power cascade ---
# Empirical coefficient for EPRA12 air-water, nominal ~0.20 kW/rps.
# To be re-verified against real power-sensor data in heating season.
RPS_KW_FACTOR = 0.20
WATER_SPECIFIC_HEAT_KJ_KG_K = 4.186
WATER_DENSITY_KG_L = 1.0
ADAPTIVE_SHORT_RUN_PERCENTILE = 20
ADAPTIVE_GOOD_OFF_PERCENTILE = 50
ADAPTIVE_TARGET_CPD_PERCENTILE = 50
ADAPTIVE_MIN_RUN_MIN = 2
ADAPTIVE_MAX_RUN_MIN = 240
ADAPTIVE_MIN_OFF_MIN = 0
ADAPTIVE_MAX_OFF_MIN = 240
ADAPTIVE_MIN_TARGET_CPD = 1
ADAPTIVE_MAX_TARGET_CPD = 100

# model_state key for adaptive thresholds persistence
MODEL_STATE_ADAPTIVE = "adaptive_thresholds"
# #415: off-time samples relearned once with off_s from the cycle start
OFF_RELEARN_MARKER = "data_migration_off_s_relearn_completed"
# #443: ML v2 relearn (baseline replay, adaptive runs, k-means retrain,
# co-fire COP repair) done once; rerun when the stored ML version differs.
ML_V2_RELEARN_MARKER = "data_migration_ml_v2_completed"
# #508: period reports built once from all history kept so far
REPORTS_BACKFILL_MARKER = "data_migration_reports_v1_completed"
# #495 PR 2: building day values rebuilt from history once
# v2 (#583): run once more, for the day the update was installed (its
# rebuilt values were lost at its next build) and to judge the days again
BUILDING_REBUILD_MARKER = "data_migration_building_v2_completed"
BUILDING_MIDNIGHT_REPAIR_MARKER = "data_migration_building_midnight_heat_v1_completed"
BUILDING_HEAT_GAPS_MARKER = "data_migration_building_heat_gaps_v1_completed"  # #1566
BUILDING_ROOM_STATS_MARKER = "data_migration_building_room_stats_v3_completed"
# #495 home profile (Configure -> Home profile, PR 5)
CONF_FLOOR_AREA_M2 = "floor_area_m2"
CONF_DESIGN_TEMP_C = "design_temp_c"
CONF_REF_INDOOR_C = "ref_indoor_c"
# the room temperature wanted (thermostat target, input_number, number or sensor):
# for leaving-water control without a Daikin room thermostat
CONF_ROOM_SETPOINT_ENTITY = "room_setpoint_entity"
CONF_ROOM_SETPOINT_C = "room_setpoint_c"      # a fixed target, for a home without such an entity
CONF_HOME_TYPE = "home_type"
CONF_BUILD_PERIOD = "build_period"
CONF_HEATING_SYSTEM = "heating_system"
CONF_SCREED_CM = "screed_thickness_cm"
CONF_FLOOR_HEATING_AREA_M2 = "floor_heating_area_m2"   # #655: the floor with pipes only
CONF_CALC_HEAT_LOSS_W = "calc_heat_loss_w"
CONF_OUTDOOR_SENSOR = "outdoor_sensor_entity"
CONF_ROOM_SOURCE = "room_source"
CONF_WEATHER_ENTITY = "weather_entity"   # #547 A PR 4: hourly forecast for the heat forecast
ROOM_SOURCES = ("auto", "sensor", "unit", "combined")
# #596: forecast-aware trim advice, opt-in (off by default); "advise" = shadow mode
CONF_LWT_TRIM_FORECAST = "lwt_trim_forecast"
LWT_TRIM_FORECAST_MODES = ("off", "advise", "follow")
HOME_TYPES = ("unknown", "detached", "semi_detached", "terraced", "apartment", "bungalow")
BUILD_PERIODS = ("unknown", "before_1975", "1975_1995", "1996_2014", "2015_later", "renovated")
HEATING_SYSTEMS = ("unknown", "underfloor", "radiators", "mixed", "fan_coils")
HOME_PROFILE_KEYS = (CONF_FLOOR_AREA_M2, CONF_HOME_TYPE, CONF_BUILD_PERIOD, CONF_HEATING_SYSTEM,
                     CONF_SCREED_CM, CONF_FLOOR_HEATING_AREA_M2, CONF_DESIGN_TEMP_C, CONF_REF_INDOOR_C,
                     CONF_CALC_HEAT_LOSS_W, CONF_OUTDOOR_SENSOR, CONF_ROOM_SOURCE, CONF_WEATHER_ENTITY)
DETECTOR_STATE_KEY = "cycle_detector_state"
# #417: persist a running cycle at least this often (restore keeps samples)
DETECTOR_PERSIST_S = 900.0
# #423: longest the tick waits for the accumulator write (rest in background)
PERSIST_TICK_BUDGET_S = 2.0
# Give a normal checkpoint 50 ms before handing it off to the background.
PERSIST_INLINE_GRACE_S = 0.05
# #515: ticks the read-only DB refreshes may skip while that write is pending
DB_BUSY_MAX_SKIPS = 10
# #515: longest one database refresh may hold the tick (rest in background)
REFRESH_TICK_BUDGET_S = 2.0

DEFAULT_SETPOINT_OSC_WINDOW_MIN = 30

DEFAULT_SETPOINT_OSC_MIN_DELTA = 0.5

# --- Batch 22: notification language + alert groups + setpoint_osc options ---
LANG_EN = "en"
LANG_NL = "nl"
LANG_FR = "fr"
LANG_IT = "it"
LANG_DE = "de"
LANG_PL = "pl"
NOTIFICATION_LANGUAGES = [LANG_EN, LANG_NL, LANG_FR, LANG_IT, LANG_DE, LANG_PL]
# #463: "auto" = the Home Assistant language (en / nl / fr / it / de / pl, else English)
LANG_AUTO = "auto"
# #463: English for everyone unless the user picks a language; "auto"
# (Home Assistant language) is an option the user chooses.
DEFAULT_NOTIFICATION_LANGUAGE = "en"

ALERT_GROUP_PENDULUM = "pendulum"
ALERT_GROUP_SHORT_CYCLE = "short_cycle"
ALERT_GROUP_ML = "ml"
ALERT_GROUP_SETPOINT = "setpoint"
ALERT_GROUP_COP_STOOKLIJN = "cop_stooklijn"
ALERT_GROUP_COMPONENT_HEALTH = "component_health"
ALERT_GROUP_DATA_QUALITY = "data_quality"

ALERT_GROUPS = [
    ALERT_GROUP_PENDULUM,
    ALERT_GROUP_SHORT_CYCLE,
    ALERT_GROUP_ML,
    ALERT_GROUP_SETPOINT,
    ALERT_GROUP_COP_STOOKLIJN,
    ALERT_GROUP_COMPONENT_HEALTH,
    ALERT_GROUP_DATA_QUALITY,
]

ALERT_GROUP_MAP = {
    "pendulum_hourly": ALERT_GROUP_PENDULUM,
    "pendulum_daily": ALERT_GROUP_PENDULUM,
    "short_run": ALERT_GROUP_SHORT_CYCLE,
    "short_off": ALERT_GROUP_SHORT_CYCLE,
    "ml_anomaly": ALERT_GROUP_ML,
    "setpoint_osc": ALERT_GROUP_SETPOINT,
    "cop_low": ALERT_GROUP_COP_STOOKLIJN,
    "stooklijn_advies": ALERT_GROUP_COP_STOOKLIJN,
    "cop_degradation": ALERT_GROUP_COP_STOOKLIJN,
    "defrost_excessive": ALERT_GROUP_COMPONENT_HEALTH,
    "buh_excessive": ALERT_GROUP_COMPONENT_HEALTH,
    "dhw_standing_loss": ALERT_GROUP_COMPONENT_HEALTH,
    "source_stale": ALERT_GROUP_DATA_QUALITY,
    "cop_physically_impossible": ALERT_GROUP_DATA_QUALITY,
    # v1.19.9 #645: 3 pre-existing alerts had BINARY_ALERT_MAP entry
    # but no group mapping -- caught by alert_storm_grouping fuzz test.
    "db_retention_warning": ALERT_GROUP_COMPONENT_HEALTH,
    "energy_daily_anomaly": ALERT_GROUP_ML,
    "kmeans_retrain_stale": ALERT_GROUP_ML,
    "missing_attributes": ALERT_GROUP_DATA_QUALITY,
    "dhw_pendulum": ALERT_GROUP_PENDULUM,
    "high_cycle_rate": ALERT_GROUP_SHORT_CYCLE,
    "cop_vs_datasheet_low": ALERT_GROUP_COP_STOOKLIJN,
    "short_cycling_pattern": "short_cycle",
    # #574: official blueprints write setpoints
    "blueprint_manual_change": ALERT_GROUP_SETPOINT,
    "blueprint_hunting": ALERT_GROUP_SETPOINT,
}

# Alert thresholds (PR C: unify magic numbers)
COP_LOW_THRESHOLD = 2.5
COP_LOW_MIN_SAMPLES = 3
STOOKLIJN_MIN_CONFIDENCE = 0.7
STOOKLIJN_MIN_SAVINGS_PCT = 5.0

# Demo fixture for OptionsFlow test emitters (rendered delta below threshold)
TEST_ALERT_DELTA = 0.1

# --- PR E: P1 alert thresholds (v1.9.0) ---
COP_DEGRADATION_WEEK_PCT_THRESHOLD = -15.0
DEFROST_7D_COUNT_THRESHOLD_DEFAULT = 30
BUH_7D_RATIO_THRESHOLD_DEFAULT = 0.15

# --- PR F: P2 alert thresholds (v1.9.0) ---
COP_VS_DATASHEET_LOW_PCT = -10.0
# #415: the low alert judges a rolling mean of steady heating, not a tick
# (run start / stop ramps and defrost dip far below the datasheet).
STEADY_RUN_S = 900
COP_DS_WINDOW_S = 3600
COP_DS_MIN_SAMPLES = 20
HIGH_CYCLE_RATE_MULTIPLIER = 1.5

# Stooklijn advice state -> display label (Batch 39c)
STOOKLIJN_STATE_LABEL_EN = {
    "keep": "Keep current LWT",
    "lower_lwt": "Lower LWT by {step} \u00b0C",
    "raise_lwt": "Raise LWT by {step} \u00b0C",
    "no_data": "No data",
    "unknown": "Unknown",
    "behoud": "Keep current LWT",
    "verlaag_lwt": "Lower LWT by {step} \u00b0C",
    "verhoog_lwt": "Raise LWT by {step} \u00b0C",
    "verlaag_lwt_2c": "Lower LWT by 2 \u00b0C",
    "verhoog_lwt_2c": "Raise LWT by 2 \u00b0C",
    "geen_data": "No data",
}

STOOKLIJN_STATE_LABEL_NL = {
    "keep": "Behoud huidige LWT",
    "lower_lwt": "Verlaag LWT met {step} \u00b0C",
    "raise_lwt": "Verhoog LWT met {step} \u00b0C",
    "no_data": "Geen data",
    "unknown": "Onbekend",
    "behoud": "Behoud huidige LWT",
    "verlaag_lwt": "Verlaag LWT met {step} \u00b0C",
    "verhoog_lwt": "Verhoog LWT met {step} \u00b0C",
    "verlaag_lwt_2c": "Verlaag LWT met 2 \u00b0C",
    "verhoog_lwt_2c": "Verhoog LWT met 2 \u00b0C",
    "geen_data": "Geen data",
}

STOOKLIJN_STATE_LABEL = STOOKLIJN_STATE_LABEL_EN
STOOKLIJN_STATE_LABEL_FR = {
    "keep": "Garder le départ d'eau actuel",
    "lower_lwt": "Baisser le départ d'eau de {step} °C",
    "raise_lwt": "Monter le départ d'eau de {step} °C",
    "no_data": "Pas de données",
    "unknown": "Inconnu",
    "behoud": "Garder le départ d'eau actuel",
    "verlaag_lwt": "Baisser le départ d'eau de {step} °C",
    "verhoog_lwt": "Monter le départ d'eau de {step} °C",
    "verlaag_lwt_2c": "Baisser le départ d'eau de 2 °C",
    "verhoog_lwt_2c": "Monter le départ d'eau de 2 °C",
    "geen_data": "Pas de données",
}
STOOKLIJN_STATE_LABEL_IT = {
    "keep": "Mantieni la mandata attuale",
    "lower_lwt": "Abbassa la mandata di {step} °C",
    "raise_lwt": "Alza la mandata di {step} °C",
    "no_data": "Nessun dato",
    "unknown": "Sconosciuto",
    "behoud": "Mantieni la mandata attuale",
    "verlaag_lwt": "Abbassa la mandata di {step} °C",
    "verhoog_lwt": "Alza la mandata di {step} °C",
    "verlaag_lwt_2c": "Abbassa la mandata di 2 °C",
    "verhoog_lwt_2c": "Alza la mandata di 2 °C",
    "geen_data": "Nessun dato",
}
STOOKLIJN_STATE_LABEL_DE = {
    "keep": "Aktuellen Vorlauf beibehalten",
    "lower_lwt": "Vorlauf um {step} \u00b0C senken",
    "raise_lwt": "Vorlauf um {step} \u00b0C anheben",
    "no_data": "Keine Daten",
    "unknown": "Unbekannt",
    "behoud": "Aktuellen Vorlauf beibehalten",
    "verlaag_lwt": "Vorlauf um {step} \u00b0C senken",
    "verhoog_lwt": "Vorlauf um {step} \u00b0C anheben",
    "verlaag_lwt_2c": "Vorlauf um 2 \u00b0C senken",
    "verhoog_lwt_2c": "Vorlauf um 2 \u00b0C anheben",
    "geen_data": "Keine Daten",
}

STOOKLIJN_STATE_LABEL_PL = {
    "keep": "Zachowaj bieżącą temperaturę zasilania",
    "lower_lwt": "Obniż temperaturę zasilania o {step} °C",
    "raise_lwt": "Podnieś temperaturę zasilania o {step} °C",
    "no_data": "Brak danych",
    "unknown": "Nieznany",
    "behoud": "Zachowaj bieżącą temperaturę zasilania",
    "verlaag_lwt": "Obniż temperaturę zasilania o {step} °C",
    "verhoog_lwt": "Podnieś temperaturę zasilania o {step} °C",
    "verlaag_lwt_2c": "Obniż temperaturę zasilania o 2 °C",
    "verhoog_lwt_2c": "Podnieś temperaturę zasilania o 2 °C",
    "geen_data": "Brak danych",
}

# --- B6: cop_hourly REST API + curve sensor ---
COP_HOURLY_API_URL = "/api/daikin_cycle_ml/cop_hourly"
COP_HOURLY_API_DEFAULT_DAYS = 30
COP_HOURLY_API_MAX_DAYS = 365
COP_CURVE_RECENT_HOURS = 48
COP_CURVE_RECENT_MAX_POINTS = 96

# --- C4: weather-normalized COP degradation (v1.6.0) ---
DEGRADATION_WINDOW_DAYS = 7
DEGRADATION_BASELINE_DAYS = 30
DEGRADATION_MIN_HOURS_PER_BIN = 6
DEGRADATION_THRESHOLD_PCT = -8.0
DEGRADATION_CRITICAL_PCT = -15.0
DEGRADATION_MIN_DAYS = 3
DEGRADATION_EXCLUSION_SKEW_MAX = 0.15
DEGRADATION_MIN_SAMPLES_1BIN = 200
DEGRADATION_MIN_SAMPLES_2BIN = 100
DEGRADATION_MIN_SAMPLES_3BIN = 80
DEGRADATION_LWT_SHIFT_C = 5.0
DEGRADATION_MIN_HOURS_FIT = 10
DEGRADATION_MIN_SPREAD_C = 5.0
DEGRADATION_REFRESH_THROTTLE_S = 300.0
OUTDOOR_BINS: tuple[tuple[float, float, str], ...] = (
    (-25.0, -10.0, "very_cold"),
    (-10.0,   0.0, "cold"),
    (  0.0,   5.0, "cool"),
    (  5.0,  10.0, "mild"),
    ( 10.0,  15.0, "warm"),
    ( 15.0,  25.0, "hot"),
)
OUTDOOR_BINS_ORDER: tuple[str, ...] = tuple(b[2] for b in OUTDOOR_BINS)

# v1.7.0: one-time guard for daily_summary backfill
DAILY_SUMMARY_BACKFILL_KEY = "daily_summary_backfilled_v1_7_0"

# v1.7.0: live daily summary rollup toggle
OPTION_DAILY_SUMMARY_LIVE_ENABLED = "daily_summary_live_enabled"

# --- ESPAltherma v2 source type (#281) ---
SOURCE_TYPE_MONOLITHIC = "monolithic"
SOURCE_TYPE_INDIVIDUAL = "individual"
SOURCE_TYPE_AUTO = "auto"
# #512: P1/P2 MQTT bridge (no ESPAltherma): one entity per value
SOURCE_TYPE_P1P2 = "p1p2"
CONF_P1P2_MAP = "p1p2_map"          # role -> entity_id (engine/p1p2.py ROLES)
CONF_P1P2_PREFIX = "p1p2_prefix"    # preferred prefix when several bridges
P1P2_REDETECT_S = 600.0             # without a saved map: detect again every 10 min
SOURCE_TYPE_DEFAULT = SOURCE_TYPE_MONOLITHIC

CONF_SOURCE_TYPE = "source_type"
CONF_INDIVIDUAL_PREFIX = "individual_prefix"
CONF_INDIVIDUAL_MAP = "individual_map"

DEFAULT_INDIVIDUAL_PREFIX = "sensor.espaltherma_"

# v1.7.0: default for the live daily summary rollup toggle
DEFAULT_DAILY_SUMMARY_LIVE_ENABLED = True

# --- PR D: alert dedup persistence (v1.9.0) ---
ALERT_STORE_KEY = "daikin_cycle_ml.alerts"
ALERT_STORE_VERSION = 1
ALERT_STORE_SAVE_DELAY = 5.0
ALERT_DEDUP_OPTION_PREFIX = "alert_agg_"
ALERT_DEDUP_OPTION_SUFFIX = "_min"
ALERT_DEDUP_DEFAULTS: dict[str, int] = {
    "pendulum_hourly": 60,
    "pendulum_daily": 1440,
    "short_run": 30,
    "short_off": 30,
    "ml_anomaly": 60,
    "setpoint_osc": 30,
    "cop_low": 30,
    "stooklijn_advies": 10080,
    "cop_degradation": 1440,
    "defrost_excessive": 1440,
    "buh_excessive": 1440,
    "source_stale": 60,
    "cop_physically_impossible": 1440,
    # #454: a setup gap that lasts until the ESPAltherma definition changes;
    # the repair issue shows it all the time, the alert once a day
    "missing_attributes": 1440,
    "dhw_pendulum": 60,
    "high_cycle_rate": 60,
    "cop_vs_datasheet_low": 1440,
    "db_retention_warning": 1440,
    "kmeans_retrain_stale": 1440,
    "energy_daily_anomaly": 1440,
    "short_cycling_pattern": 60,
    "blueprint_manual_change": 360,
    "blueprint_hunting": 1440,
}


# v1.10.0 #75 — per-entry DB file migration
DB_FILENAME = "daikin_cycle_ml.db"
DB_FILENAME_TEMPLATE = "daikin_cycle_ml_{entry_id}.db"
DB_LEGACY_MARKER_FILENAME = ".daikin_cycle_ml_v1100_migrated"

# v1.14.0 raomin-aligned electrical input cascade (Discussion #599)
SUPPLY_PHASES_DEFAULT = 1
SUPPLY_PHASES_ALLOWED = (1, 3)
BUH_STEP1_KW_DEFAULT = 3.0
BUH_STEP2_KW_DEFAULT = 3.0
ELECTRICAL_OFFSET_W_V1 = 100.0
VOLTAGE_NOMINAL_V = 230.0
V2_STATS_KEY = "Stats: Electrical input estimated (kW)"
V2_STATS_HEAT_KEY = "Stats: Heat output (kW)"
# Some ESPAltherma v2.0 betas published this key with a typo; 2.0.0 spells it
# correctly. Both spellings are read, for boards still on such a beta.
V2_STATS_KEY_TYPO = "Stats: Electricalinput estimated (kW)"
INV_PRIMARY_CURRENT_KEY = "INV primary current (A)"
BUH_STEP1_KEY = "BUH Step1"
BUH_STEP2_KEY = "BUH Step2"
V2_STATS_HYSTERESIS_S = 300.0


# === v1.13.2 model families + aliases ===

MODEL_FAMILIES: dict[str, str] = {
    "epra": "Altherma 3 H MT / HT",
    "erla": "Altherma 3 R",
    "erga": "Altherma 3 R Split",
    "erra": "Altherma 3 R MT (Split)",
    "epga": "Altherma 3 H",
    "edla": "Altherma 3 monobloc (EDLA04-08 M low capacity, EDLA09-16 H HT)",
    "ebla": "Altherma 3 M",
    "eblq": "Altherma 3 M (Monobloc)",
    "edlq": "Altherma 3 (Monobloc)",
    "epsk": "Altherma 4 H",
    "epsks": "Altherma 4 H compact",
    "geo": "Altherma ground source (GEO2 / GEO3)",
    "ws": "Altherma water source",
    "lt": "Altherma legacy LT / Bizone indoor units",
    "erlq": "Altherma LT ERLQ",
    "erhq": "Altherma LT ERHQ",
    "ejha": "Altherma H Hybrid",
    "multi": "Altherma Multi Hybrid",
    "ekhbrd": "Altherma HT (Hydrobox)",
    "errq": "Altherma HT (Split)",
    "evlq": "Altherma R Hybrid",
}

MODEL_ALIASES: dict[str, str] = {
    **MONITORING_ALIASES,
    # #397: exact catalogue codes, keeping phase variants distinct.
    "eblq05cav3": MODEL_EBLQ05CV3,
    "edlq05cav3": MODEL_EDLQ05CV3,
    "eblq07cav3": MODEL_EBLQ07CV3,
    "edlq07cav3": MODEL_EDLQ07CV3,
    "eblq011cav3": MODEL_EBLQ11CV3,
    "edlq011cav3": MODEL_EDLQ11CV3,
    "eblq011caw1": MODEL_EBLQ11CW1,
    "eblq011cw1": MODEL_EBLQ11CW1,
    "eblq014cav3": MODEL_EBLQ14CV3,
    "edlq014cav3": MODEL_EDLQ14CV3,
    "eblq014caw1": MODEL_EBLQ14CW1,
    "eblq014cw1": MODEL_EBLQ14CW1,
    "eblq016cav3": MODEL_EBLQ16CV3,
    "edlq016cav3": MODEL_EDLQ16CV3,
    "eblq016caw1": MODEL_EBLQ16CW1,
    "eblq016cw1": MODEL_EBLQ16CW1,
    "epsk08arw1": MODEL_EPSK08AW1,
    "epsk10arw1": MODEL_EPSK10AW1,
    "ebla14da3w1": MODEL_EBLA14D3W1,  # Daikin EU product-table code (#670)
    MODEL_ERGA08EVH7: MODEL_ERGA08EAV3,
    "ehyhbh05av32": MODEL_EVLQ05CV3,
    "ehyhbh08av32": MODEL_EVLQ08CV3,
    "ehyhbx08av3": MODEL_EVLQ08CV3,
    # #369: indoor-unit / kit codes from ESPAltherma beta data/as_numbers.json
    # (definition "Altherma(Hybrid)") and the EVLQ CAV3 outdoor variant.
    "evlq05cav3": MODEL_EVLQ05CV3,
    "ehyhbh05aav3": MODEL_EVLQ05CV3,
    "ehyhbh05afv3": MODEL_EVLQ05CV3,
    "ehyhbh05aav3u": MODEL_EVLQ05CV3,
    "rhyhbh05aav3": MODEL_EVLQ05CV3,
    "chyhbh05aav3": MODEL_EVLQ05CV3,
    "chyhbh05afv3": MODEL_EVLQ05CV3,
    "evlq08cav3": MODEL_EVLQ08CV3,
    "ehyhbh08aav3": MODEL_EVLQ08CV3,
    "ehyhbh08afv3": MODEL_EVLQ08CV3,
    "ehyhbh08aav3u": MODEL_EVLQ08CV3,
    "ehyhbx08aav3": MODEL_EVLQ08CV3,
    "ehyhbx08afv3": MODEL_EVLQ08CV3,
    "rhyhbh08aav3": MODEL_EVLQ08CV3,
    "rhyhbx08aav3": MODEL_EVLQ08CV3,
    "chyhbh08aav3": MODEL_EVLQ08CV3,
    "chyhbh08afv3": MODEL_EVLQ08CV3,
    # #288: ERGA E "EVH"/"EVH7" variants (e.g. ERGA06EVH on the #288
    # bivalent install); Daikin ERGA-EVH tables list the EAV3 performance.
    "erga04evh": MODEL_ERGA04EAV3,
    "erga06evh": MODEL_ERGA06EAV3,
    "erga08evh": MODEL_ERGA08EAV3,
    "erga04evh7": MODEL_ERGA04EAV3,
    "erga06evh7": MODEL_ERGA06EAV3,
    "erg04eav3": MODEL_ERGA04EAV3,
    "erg06eav3": MODEL_ERGA06EAV3,
    "erg08eav3": MODEL_ERGA08EAV3,
    # #522: catalogue name ERRA08-12EV3 (ERRA08EAV37 resolves by prefix)
    "erra08ev3": MODEL_ERRA08EAV3,
    "erra10ev3": MODEL_ERRA10EAV3,
    "erra12ev3": MODEL_ERRA12EAV3,
}


def model_display(model: str) -> str:
    """Readable model name (wizard, entry title, device): the label without
    the brand ("Altherma 3 R - ERGA06EAV3"), else the key as given."""
    label = MODEL_LABELS.get(model)
    if not label:
        return str(model)
    return label[len("Daikin "):] if label.startswith("Daikin ") else label


def resolve_model_key(model_code: str) -> str:
    """Resolve a commercial-name alias to its base technical model code."""
    return MODEL_ALIASES.get(model_code, model_code)


def family_for_model(model_code: str) -> str:
    """Return the family prefix (e.g. 'erga') for a model code or alias."""
    key = resolve_model_key(model_code) if model_code else ''
    if not key or key in (MODEL_BASISPROFIEL, MODEL_CUSTOM):
        return key if key else MODEL_BASISPROFIEL
    if key in MONITORING_MODELS:
        return MONITORING_MODELS[key]
    i = 0
    while i < len(key) and key[i].isalpha():
        i += 1
    prefix = key[:i].lower()
    return prefix if prefix in MODEL_FAMILIES else MODEL_BASISPROFIEL


def models_in_family(family: str) -> list[str]:
    """Return ordered list of MODEL_CHOICES entries whose family matches."""
    if family in (MODEL_BASISPROFIEL, MODEL_CUSTOM):
        return [family]
    return [m for m in MODEL_CHOICES if family_for_model(m) == family]


# --- v1.20.0 #281 attribute-set invariants ---
# Kept as callable functions (not just inline ifs) so the guard logic is
# reachable in tests: monkeypatch the module-level constants, call the
# validator directly, expect RuntimeError. Enforces the transparency
# contract at import time without hiding behaviour behind # pragma.


def _validate_attribute_sets() -> None:
    """REQUIRED ⊆ CONSUMED ⊆ unique. Fails loud on drift."""
    if len(CONSUMED_ATTRIBUTES) != len(set(CONSUMED_ATTRIBUTES)):
        raise RuntimeError(
            "CONSUMED_ATTRIBUTES has duplicates: " + repr(CONSUMED_ATTRIBUTES)
        )
    if not set(REQUIRED_ATTRIBUTES).issubset(set(CONSUMED_ATTRIBUTES)):
        raise RuntimeError(
            "REQUIRED_ATTRIBUTES must be a subset of CONSUMED_ATTRIBUTES; "
            "missing: " + repr(set(REQUIRED_ATTRIBUTES) - set(CONSUMED_ATTRIBUTES))
        )


def _validate_features_mapping() -> None:
    """CONSUMED_ATTRIBUTE_FEATURES covers exactly CONSUMED_ATTRIBUTES."""
    if set(CONSUMED_ATTRIBUTE_FEATURES.keys()) != set(CONSUMED_ATTRIBUTES):
        raise RuntimeError(
            "CONSUMED_ATTRIBUTE_FEATURES must map every CONSUMED_ATTRIBUTE. "
            "Missing: " + repr(set(CONSUMED_ATTRIBUTES) - set(CONSUMED_ATTRIBUTE_FEATURES.keys())) +
            ". Extra: " + repr(set(CONSUMED_ATTRIBUTE_FEATURES) - set(CONSUMED_ATTRIBUTES)) + "."
        )


_validate_attribute_sets()
_validate_features_mapping()

# --- #308: tolerant "is-on" helper --------------------------------------
# ESPAltherma v1 reports bool; v2 (#281) reports str or int.
# Every defrost / BUH / COP-during-defrost path must interpret these the same.

_ON_STRINGS = frozenset({"on", "true", "1", "yes", "open", "active"})


def tolerant_on(raw: Any) -> bool:
    """#308: interpret a raw attribute value as on/off.

    Accepts bool, int, float and string payloads so defrost and BUH
    detection keep working across ESPAltherma v1 (bool) and v2 (str/int).
    """
    if raw is None:
        return False
    if isinstance(raw, bool):
        return raw
    if isinstance(raw, (int, float)):
        return raw != 0
    if isinstance(raw, str):
        return raw.strip().lower() in _ON_STRINGS
    return False


# #672: the house plan's comfort band (Planner card v2.0 Settings tab)
CONF_PLAN_PREHEAT_K = "plan_preheat_k"     # may preheat up to target + this (K); default day_plan.BAND_HI_K
CONF_PLAN_COAST_K = "plan_coast_k"         # may let the room cool to target - this (K); default day_plan.BAND_LO_K
