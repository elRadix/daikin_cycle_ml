"""HA software acceptance only. Never attest a physical device or grant permission."""
from importlib.metadata import version
from pathlib import Path
import sys

from tests.run_ha_native_matrix import pytest


class Evidence:
    def __init__(self):
        self.selected = set()
        self.passed = set()
        self.skipped = set()
        self.routes = {}

    def pytest_collection_finish(self, session):
        self.selected = {item.nodeid for item in session.items}
        for item in session.items:
            if item.nodeid.startswith("tests/test_1355_routes.py::test_route["):
                self.routes[item.nodeid] = tuple(item.callspec.params[key] for key in
                                                 ("name", "backend", "role", "mode", "timeout"))

    def pytest_collectreport(self, report):
        # Collection skips never produce a test item or a runtest report.
        if report.skipped:
            self.skipped.add(report.nodeid)

    def pytest_runtest_logreport(self, report):
        if report.skipped:
            self.skipped.add(report.nodeid)
        if report.when == "call" and report.passed and not hasattr(report, "wasxfail"):
            self.passed.add(report.nodeid)


def main():
    evidence = Evidence()
    files = sorted(str(path) for path in Path("tests").glob("test_1355_*.py"))
    files.extend(["tests/test_1086_live_routes.py", "tests/test_1086_device_reports.py",
                  "tests/test_native_function_act.py", "tests/test_native_standalone_act.py",
                  "tests/test_upgrade_takeover.py", "tests/test_imported_recovery.py"])
    files.extend(sys.argv[1:])
    print("Simulated equipment, HA", version("homeassistant"), flush=True)
    code = pytest.main(["-p", "no:cacheprovider", "--timeout=180", "--tb=short",
                        "-o", "addopts=", "-v", *files], plugins=[evidence])
    if code:
        return code
    missing = evidence.selected - evidence.passed
    from tests.test_1355_routes import ROUTES

    required = {(*route, mode, scenario) for route in ROUTES for mode in ("ask", "act")
                for scenario in (None, "sending", "returning", "native")}
    observed = {case for key, case in evidence.routes.items() if key in evidence.passed}
    routes = len(observed)
    if required - observed:
        print("Missing route scenarios", sorted(map(str, required - observed)))
        return 1
    print("Simulated acceptance", len(evidence.passed), "passed,", routes, "route cases")
    if missing or evidence.skipped or routes < 144:
        print("Incomplete acceptance", sorted(missing | evidence.skipped))
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
