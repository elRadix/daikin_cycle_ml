#!/usr/bin/env bash
# Real solver and HA Core, isolated from the host and the LAN.
set -euo pipefail
# Compatibility workflow supplies an independently version-checked official digest.
# Existing release CI still uses its original pinned image.
HA=${DCM_HA_IMAGE:-ghcr.io/home-assistant/home-assistant:2026.12.2@sha256:03c0f60f78b6957be16883a996aca11ba3b8bb9cdde4110e6f926a85cdcb2c6d}
PAIR_DIR=$(mktemp -d)
server=
cleanup() {
  if [[ -n "$server" ]]; then
    docker rm -f "$server" >/dev/null || true
  fi
  rm -rf "$PAIR_DIR"
}
trap cleanup EXIT
openssl req -x509 -newkey rsa:2048 -nodes -days 1 -subj /CN=localhost -addext subjectAltName=IP:127.0.0.1 -keyout "$PAIR_DIR/server.key" -out "$PAIR_DIR/server.crt" 2>/dev/null
openssl rand -hex 32 > "$PAIR_DIR/token"
python3 -m pip install --no-deps --target "$PAIR_DIR/deps" aiosqlite==0.22.1
# The oldest supported release and the newest one on PyPI, so a new release is tested by itself.
LATEST=$(python3 -c 'import json,urllib.request as u; print(json.load(u.urlopen("https://pypi.org/pypi/emhass/json", timeout=30))["info"]["version"])')
EMHASS_VERSIONS="0.20.0 $LATEST"
for version in $EMHASS_VERSIONS; do
docker build --build-arg "EMHASS_VERSION=$version" -t "dcm-emhass:$version" - <<'DOCKER'
FROM python:3.13-slim
RUN apt-get update && apt-get install -y --no-install-recommends libgomp1 && rm -rf /var/lib/apt/lists/*
ARG EMHASS_VERSION
RUN pip install --no-cache-dir "emhass==$EMHASS_VERSION" hypercorn==0.18.0
DOCKER
done
docker pull "$HA"
common=(--cap-drop ALL --user "$(id -u):$(id -g)" -e HOME=/tmp -e PAIR_DIR=/pair
        -v "$PAIR_DIR:/pair:ro" -v "$PWD:/work:ro" -w /work --entrypoint python3)
mkdir "$PAIR_DIR/replay"
for version in $EMHASS_VERSIONS; do
for variant in "" plain; do
server=$(docker run -e EMHASS_PLAIN="$variant" -d --network none "${common[@]}" "dcm-emhass:$version" -B tests/emhass_live_server.py)
docker run --rm -e PUMP_REPLAY=/result/plan.json -v "$PAIR_DIR/replay:/result" -e EMHASS_PLAIN="$variant" --network "container:$server" "${common[@]}" -e PYTHONPATH=/work:/pair/deps "$HA" -B tests/ha_emhass_pair.py || {
  docker logs --tail 60 "$server"
  exit 1
}
docker rm -f "$server" >/dev/null
server=
done
done

# The optional compatibility run tests the real solver pair on the selected
# image; the unchanged mandatory CI also runs the pinned replay/acceptance suite.
[[ "${DCM_HA_PAIR_ONLY:-0}" == 1 ]] && exit 0

# Replay the real optimization against registered HA entities and mock drivers.
docker build -t dcm-nco-replay -f - tests <<'DOCKER'
FROM python:3.14
COPY ha-native-overrides.txt /overrides.txt
RUN pip install uv && uv pip install --system --override /overrides.txt \
    pytest-homeassistant-custom-component==0.13.375 daikin-onecta==0.7.11 aiosqlite hypothesis
DOCKER
docker run --rm --network none --cap-drop ALL --user "$(id -u):$(id -g)" \
  -e HOME=/tmp -e TZ=UTC -e PUMP_REPLAY=/result/plan.json -v "$PAIR_DIR/replay:/result:ro" \
  -v "$PWD:/work:ro" -w /work dcm-nco-replay python -B -c \
  'from tests.run_ha_native_matrix import pytest; raise SystemExit(pytest.main())' \
  -p no:cacheprovider --timeout=180 --tb=short \
  -o addopts="" -q tests/test_emhass_loop.py

# Exercise the release candidate with HA Core in a clean process. The
# simulated routes must work without the solver or a mounted replay file.
# Includes fresh-install cycles and recovery drills for all nine control goals.
docker run --rm --network none --cap-drop ALL --user "$(id -u):$(id -g)" \
  -e HOME=/tmp -e TZ=UTC -v "$PWD:/work:ro" -w /work dcm-nco-replay \
  python -B -m tests.run_nco_acceptance tests/test_1338_native_pairing.py tests/test_1086_field_recovery.py \
    tests/test_1047_reference_ratings.py tests/test_1086_fleet.py

# Use the same pinned upstream drivers as the HA native matrix. Fetch only
# source on the host. The test container cannot contact a gateway or LAN.
upstream="$PAIR_DIR/upstream"
while read -r project revision; do
  target="$upstream/${project##*/}"
  git init -q "$target"
  git -C "$target" fetch -q --depth=1 "https://github.com/$project.git" "$revision"
  git -C "$target" checkout -q --detach FETCH_HEAD
done <<'REVISIONS'
Arnold-n/P1P2MQTT 56fa520da628e480125ab091a955b59ac53c95c3
raomin/ESPAltherma d3ac89fe3a645a58c79ea2fb9980742c1d5e1ecc
jwillemsen/daikin_onecta dc31c53823226a28fa588366d0af4187f7c32e50
REVISIONS
docker run --rm --network none --cap-drop ALL --user "$(id -u):$(id -g)" \
  -e HOME=/tmp -e TZ=UTC -e NCO_UPSTREAM=/upstream -v "$upstream:/upstream:ro" \
  -v "$PWD:/work:ro" -w /work dcm-nco-replay python -B -m tests.run_epra_acceptance
