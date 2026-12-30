"""Fail closed if the actual test interpreter or installed package versions drift."""
from __future__ import annotations

import importlib.metadata
import os
import sys


def identity() -> dict[str, str]:
    return {
        "PYTHON": f"{sys.version_info.major}.{sys.version_info.minor}",
        "HA": importlib.metadata.version("homeassistant"),
        "PHCC": importlib.metadata.version("pytest-homeassistant-custom-component"),
        "COVERAGE": importlib.metadata.version("coverage"),
        "HABLUETOOTH": importlib.metadata.version("habluetooth"),
    }


def verify_fixture_api() -> None:
    """Catch the incompatible Bluetooth fixture before collecting 21,000 tests."""
    from habluetooth import util

    if not callable(getattr(util, "recover_adapter", None)):
        raise SystemExit("CI fixture API mismatch: habluetooth.util.recover_adapter missing")


def main() -> None:
    observed = identity()
    expected = {key: os.environ[f"DCM_CI_EXPECTED_{key}"] for key in observed}
    if observed != expected:
        raise SystemExit(f"CI runtime mismatch: observed={observed}, expected={expected}")
    verify_fixture_api()
    print(f"Verified CI runtime: {observed}")


if __name__ == "__main__":
    main()
