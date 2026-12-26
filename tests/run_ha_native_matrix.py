"""Run in a dedicated Python 3.14 environment. See NC_DEVICE_REPORTS.md."""

import json
import os
import sys
from importlib.metadata import version
from pathlib import Path

# HA must initialize its httpx2 alias before pytest plugins import httpx.
import homeassistant.components.logger as logger


# PHCC 0.13.375 imports a removed private cleanup hook for its set_log_level
# fixture. This suite does not use it. Fail loudly if that ever changes.
def unsupported_logger_fixture(*args):
    raise RuntimeError("The logger fixture needs an updated HA test plugin")


if not hasattr(logger, "_clear_logger_overwrites"):
    logger._clear_logger_overwrites = unsupported_logger_fixture

import pytest


class Collector:
    def __init__(self):
        self.results = {}

    @pytest.fixture
    def matrix_results(self):
        return self.results


def main():
    report = Path(sys.argv[1])
    ha = version("homeassistant")
    assert ha == os.environ.get("DCM_EXPECTED_HA", "2026.12.2") and version("daikin-onecta") == "0.7.11"
    collector = Collector()
    code = pytest.main(["--no-cov", "--tb=short", "tests/ha_native_matrix.py"], plugins=[collector])
    if code:
        return code
    results = collector.results
    from tests.ha_upstream_devices import PINS

    assert set(results) == {"onecta", "p1p2", "espaltherma_v2"}
    for backend, group in results.items():
        assert set(group) == {"supervised", "autonomous", "removal"}
        print(backend, {key: value["status"] for key, value in group.items()})
    with report.open("x", encoding="utf-8") as file:
        json.dump(
            dict(simulation=True, homeassistant=ha, revisions=PINS, results=results), file, indent=2
        )
    return 0


if __name__ == "__main__":
    sys.exit(main())
