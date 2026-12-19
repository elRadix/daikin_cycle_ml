"""Network-isolated HA Core acceptance for EPRA12EAV3. Only synthetic observations."""

import json
import os
from importlib.metadata import version

from tests.run_ha_native_matrix import Collector, pytest


def main():
    os.environ["DCM_EPRA_ACCEPTANCE"] = "1"
    assert version("homeassistant") == "2026.12.2"
    collector = Collector()
    code = pytest.main(["-o", "addopts=", "-p", "no:cacheprovider", "--timeout=180", "--tb=short",
                        "-v", "tests/ha_native_matrix.py::test_control"], plugins=[collector])
    if code:
        return code
    assert set(collector.results) == {"onecta", "espaltherma_v2", "p1p2"}
    for backend, results in collector.results.items():
        assert set(results) == {"ask", "supervised", "autonomous"}
        ask, act = results["ask"], results["autonomous"]
        summary = dict(simulation=True, model=ask["model"], backend=backend, ha=version("homeassistant"),
                       unit=ask["unit"], ask=[ask["reading"], ask["requested"], ask["restored"]],
                       act=[[e["before"], e["requested"], e["restored"]] for e in act["events"]],
                       drills=sorted(act["drills"]), cycles=act["cycles"])
        print("EPRA acceptance", json.dumps(summary, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
