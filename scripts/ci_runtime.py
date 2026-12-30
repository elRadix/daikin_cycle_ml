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
    }


def main() -> None:
    observed = identity()
    expected = {key: os.environ[f"DCM_CI_EXPECTED_{key}"] for key in observed}
    if observed != expected:
        raise SystemExit(f"CI runtime mismatch: observed={observed}, expected={expected}")
    print(f"Verified CI runtime: {observed}")


if __name__ == "__main__":
    main()
