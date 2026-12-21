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
        self.fresh = {}
        self.migrated = {}

    def pytest_collection_finish(self, session):
        self.selected = {item.nodeid for item in session.items}
        for item in session.items:
            params = getattr(getattr(item, "callspec", None), "params", {})
            if item.nodeid.startswith("tests/test_1355_migrated.py::test_migrated_drills["):
                self.migrated[item.nodeid] = tuple(params[k] for k in ("name", "backend", "role"))
            if item.nodeid.startswith("tests/test_1355_migrated.py::test_migrated_fixed["):
                self.migrated[item.nodeid] = ("fixed", params["backend"], params["role"])
            if item.nodeid.startswith("tests/test_1355_fresh.py::test_fresh_drills["):
                self.fresh[item.nodeid] = tuple(params[k] for k in ("name", "backend", "role", "tariff"))
            if item.nodeid.startswith("tests/test_native_standalone_act.py::test_fresh_act[") and params["mode"] == "drills":
                self.fresh[item.nodeid] = ("trim", params["backend"])
            if item.nodeid.startswith("tests/test_native_function_act.py::test_native_function[") and params["name"] == "learning_phase_guard":
                self.fresh[item.nodeid] = ("guard", params["decision"])
            if item.nodeid.startswith("tests/test_1355_routes.py::test_native_feedback["):
                self.routes[item.nodeid] = (*[params[k] for k in ("name", "backend", "role", "mode")],
                                            "native-" + str(params["timeout"]))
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
    from tests.test_1355_routes import PRICE, ROOM, ROUTES

    quiet = ("quiet_hours", "p1p2", "quiet_mode")
    expected = {(name, backend, role, tariff)
                for name, backend, role in ROUTES if (name, role) != (ROOM, "switch")
                for tariff in (("fixed", "dynamic") if name == PRICE else ("none",))}
    expected.add((*quiet, "none"))
    expected.update((feature, backend) for feature in ("trim", "guard")
                    for backend in ("onecta", "espaltherma_v2", "p1p2"))
    fresh = {case for key, case in evidence.fresh.items() if key in evidence.passed}
    if expected != fresh or len(fresh) < 25:
        print("Incomplete fresh acceptance", sorted(expected ^ fresh))
        return 1
    print("Fresh simulations", len(fresh), "cases x 3 cycles, restart / stale / outage / override / stop")


    expected_migrated = set(ROUTES) | {("learning_phase_guard", "ha", "pause")}
    expected_migrated.update(("fixed", b, r) for n, b, r in ROUTES if n == PRICE)
    migrated = {case for key, case in evidence.migrated.items() if key in evidence.passed}
    if expected_migrated != migrated or len(migrated) < 22:
        print("Incomplete migration acceptance", sorted(expected_migrated ^ migrated))
        return 1
    print("Migration simulations", len(migrated), "cases x 3 cycles including separately authorized fixed timing")
    print("Imported Comfort Trim is checked separately by the EPRA acceptance runner")

    required = {(*route, mode, scenario) for route in ROUTES for mode in ("ask", "act")
                for scenario in (None, "sending", "returning", "native")}
    required.update((*route, mode, "native-" + failure)
                    for route in [*ROUTES, quiet] if (route[0], route[2]) != (ROOM, "switch")
                    for mode in ("ask", "act") for failure in ("sending", "returning"))
    required.update((*quiet, mode, "native-None") for mode in ("ask", "act"))
    observed = {case for key, case in evidence.routes.items() if key in evidence.passed}
    routes = len(observed)
    if required - observed:
        print("Missing route scenarios", sorted(map(str, required - observed)))
        return 1
    print("Simulated acceptance", len(evidence.passed), "passed,", routes, "route cases")
    if missing or evidence.skipped or routes < 210:
        print("Incomplete acceptance", sorted(missing | evidence.skipped))
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
