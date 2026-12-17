#!/usr/bin/env bash
# Offline fixture simulation only. The full CI suite separately enforces coverage.
set -euo pipefail
cd "$(dirname "$0")/.."
export TZ=UTC
python -m pytest -o addopts="-q --timeout=120" --no-cov -rs --tb=short \
  tests/test_108{6,7}_*.py tests/test_574_blueprints.py tests/test_970_971_curve_sync.py \
  tests/test_{diagnostics_corpus,corpus_native_cards,427_cards_live_states}.py \
  tests/test_v2_ha_lifecycle_e2e.py tests/test_1104_esp_source_alert.py tests/test_1160_p1p2_source_alert.py \
  tests/test_{room_start_stop_shutdown_replay,p1p2_hybrid_template}.py \
  tests/test_{512,605,629,631,632,639,641,642,643,644,645,646,651,652,653,655,656,657,658,659,661,730}_*.py \
  tests/test_{814,818,894}_*.py tests/test_beta2_dhw_*.py \
  tests/test_heat_arrival_replay.py tests/test_995_measured_hybrid_activity.py \
  tests/test_1006_planner_automation.py tests/test_1006_planner_control.py
