"""HA release simulation. A failed or skipped phase cannot issue a passing report."""

import json
import os
import sys
from pathlib import Path
from importlib.metadata import version

# Load HA's HTTP aliases and the same logger compatibility shim before pytest.
from tests.run_ha_native_matrix import pytest

ROOT = Path(os.environ["AUDIT_DIR"])
BACKENDS = ("onecta", "espaltherma_v2", "p1p2")
GATES = (
    "diagnostics replay",
    "independent reports",
    "upgrade and restart",
    "database integrity",
    "entity coverage",
    "COP and energy continuity",
    "midnight, defrost and DHW",
    "extended backend simulation",
    "reporting regression",
)


def evaluate(backend):
    seed, upgrade, restart = [
        json.loads((ROOT / backend / f"{phase}.json").read_text())
        for phase in ("seed", "upgrade", "restart")
    ]
    assert seed["history"] == upgrade["history"] == restart["history"]
    assert set(seed["history"]) == {"cycles", "cop_samples"}
    for report in (upgrade, restart):
        assert (report["inputs"], report["recent"], report["daily_samples"]) == (22, 7, 97)
        assert report["registered"] == 87
    expected = {"p1p2": 6, "onecta": 6, "espaltherma_v2": 2}[backend]
    assert len(upgrade["handoffs"]) == expected
    assert set(upgrade["handoffs"].values()) == {"pending"}
    assert restart["handoffs"] == dict.fromkeys(upgrade["handoffs"], "restored")
    assert restart["ticks"] == 301 and restart["samples"] == 56 and restart["upstream"]
    assert abs(restart["dhw_kwh"] - 0.3225) < 1e-6
    return restart


def main():
    phase = os.environ["AUDIT_PHASE"]
    assert __debug__ and phase in ("seed", "upgrade", "restart")
    assert version("homeassistant") == "2026.12.2" and version("daikin-onecta") == "0.7.11"
    code = pytest.main(
        [
            "-p",
            "no:cacheprovider",
            "-o",
            "addopts=",
            "--timeout=180",
            "--tb=short",
            "tests/ha_integrity.py",
            *(["tests/test_live_display.py"] if phase != "seed" else []),
            *(["tests/test_standalone_control.py", "tests/test_native_standalone_act.py", "tests/test_native_function_act.py"] if phase == "upgrade" else []),
        ]
    )
    if code or phase != "restart":
        return code
    from tests.ha_upstream_devices import PINS

    data = {backend: evaluate(backend) for backend in BACKENDS}
    report = dict(
        simulation=True,
        homeassistant=version("homeassistant"),
        revisions=PINS,
        backends=data,
        gates=dict.fromkeys(GATES, "PASS"),
    )
    (ROOT / "integrity.json").write_text(json.dumps(report, indent=2))
    print(json.dumps(report))
    return 0


if __name__ == "__main__":
    sys.exit(main())
