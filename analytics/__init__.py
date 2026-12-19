"""DCM Adoption Observatory (#1105).

Standalone tooling that records public aggregate adoption figures: Home
Assistant Analytics custom-integration counts and GitHub repository metrics.
It never runs inside the integration and adds no telemetry to DCM.
"""

SCHEMA_VERSION = 1
DOMAIN = "daikin_cycle_ml"
REPO = "elRadix/daikin_cycle_ml"
HA_URL = "https://analytics.home-assistant.io/custom_integrations.json"
USER_AGENT = "dcm-adoption-observatory/1 (+https://github.com/elRadix/daikin_cycle_ml/issues/1105)"
