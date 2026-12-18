FROM ghcr.io/home-assistant/home-assistant:2026.12.2@sha256:03c0f60f78b6957be16883a996aca11ba3b8bb9cdde4110e6f926a85cdcb2c6d
USER root
COPY ha-native-overrides.txt /opt/ha-native-overrides.txt
RUN if command -v apk >/dev/null; then apk add --no-cache git g++ nodejs; \
    else apt-get update && apt-get install -y --no-install-recommends git g++ nodejs && rm -rf /var/lib/apt/lists/*; fi \
    && node --version \
    && uv venv --system-site-packages /opt/nc-lab \
    && UV_EXTRA_INDEX_URL= uv pip install --default-index https://pypi.org/simple --python /opt/nc-lab/bin/python --override /opt/ha-native-overrides.txt \
       pytest-homeassistant-custom-component==0.13.375 daikin-onecta==0.7.11 aiosqlite hypothesis \
    && /opt/nc-lab/bin/python -c 'from importlib.metadata import version; assert version("homeassistant") == "2026.12.2"; assert version("daikin-onecta") == "0.7.11"'
