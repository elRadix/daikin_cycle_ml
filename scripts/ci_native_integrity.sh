#!/usr/bin/env bash
# Keep each migration's three phases sequential, reusing only its own audit directory.
set -euo pipefail
if [ "$#" -eq 0 ]; then
  echo "No historical release selected" >&2
  exit 1
fi
for release in "$@"; do
  case "$release" in
    previous|v1.41.1|v2.0.0-beta.8) ;;
    *) echo "Unknown historical release: $release" >&2; exit 1 ;;
  esac
done
mkdir "$RUNNER_TEMP/audit"
docker build -t ha-integrity -f - tests <<'DOCKER'
FROM python:3.14
COPY ha-native-overrides.txt /overrides.txt
RUN pip install uv && uv pip install --system --override /overrides.txt \
    pytest-homeassistant-custom-component==0.13.375 daikin-onecta==0.7.11 aiosqlite hypothesis
DOCKER
for release in "$@"; do
  echo "Testing installed release $release"
  mkdir "$RUNNER_TEMP/audit/$release"
  for phase in seed upgrade restart; do
    mounts=()
    if [ "$phase" = seed ]; then
      mounts=(-v "$GITHUB_WORKSPACE/$release/custom_components:/work/custom_components:ro")
    fi
    docker run --rm --network none --cap-drop ALL --user "$(id -u):$(id -g)" \
      -e HOME=/tmp -e TZ=UTC -e NCO_UPSTREAM=/work/upstream -e AUDIT_DIR=/audit \
      -e AUDIT_RELEASE="$release" -e AUDIT_PHASE="$phase" -v "$RUNNER_TEMP/audit/$release:/audit" \
      -v "$GITHUB_WORKSPACE:/work:ro" "${mounts[@]}" -w /work \
      ha-integrity python -B -m tests.run_integrity
  done
  # The restart's runner writes this only after all reporting gates pass.
  test -s "$RUNNER_TEMP/audit/$release/integrity.json"
done
