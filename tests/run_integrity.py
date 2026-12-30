"""HA release simulation. A failed or skipped phase cannot issue a passing report."""

import json
import os
import sys
from importlib.metadata import version
from pathlib import Path

# Load HA's HTTP aliases and the same logger compatibility shim before pytest.
from tests.run_ha_native_matrix import pytest

RELEASES = ("previous", "v1.41.1", "v2.0.0-beta.8")
CANDIDATE_RELEASE = "previous"
INTEGRITY = "tests/ha_integrity.py"
CANDIDATE_FILES = (
    "tests/test_live_display.py",
    "tests/test_standalone_control.py",
    "tests/test_native_standalone_act.py",
    "tests/test_native_function_act.py",
)
CANDIDATE_RECEIPT = "candidate-regressions.json"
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


def evaluate(root, backend):
    seed, upgrade, restart = [
        json.loads((root / backend / f"{phase}.json").read_text())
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


def selected_files(release, phase):
    assert release in RELEASES and phase in ("seed", "upgrade", "restart")
    # These four suites create their own fresh HA entries and temporary stores.
    # Only ha_integrity consumes the database seeded by the historical release.
    return (INTEGRITY, *CANDIDATE_FILES) if (release, phase) == (CANDIDATE_RELEASE, "upgrade") else (INTEGRITY,)


class Evidence:
    """A skipped, missing or partially selected mandatory suite cannot attest."""

    def __init__(self):
        self.selected = set()
        self.passed = set()
        self.skipped = set()

    def pytest_collection_finish(self, session):
        self.selected = {item.nodeid for item in session.items}
        assert len(self.selected) == len(session.items)

    def pytest_deselected(self, items):
        self.skipped.update(item.nodeid for item in items)

    def pytest_collectreport(self, report):
        if report.skipped:
            self.skipped.add(report.nodeid)

    def pytest_runtest_logreport(self, report):
        if report.skipped:
            self.skipped.add(report.nodeid)
        if report.when == "call" and report.passed and not hasattr(report, "wasxfail"):
            self.passed.add(report.nodeid)

    def counts(self, files):
        assert not self.skipped and self.selected == self.passed, "Incomplete integrity tests"
        counts = {file: sum(node.split("::", 1)[0] == file for node in self.passed) for file in files}
        assert all(counts.values()) and sum(counts.values()) == len(self.passed), "Missing or unexpected integrity test file"
        return counts


def candidate_receipt(root):
    receipt = json.loads((root / CANDIDATE_RECEIPT).read_text())
    assert receipt["release"] == CANDIDATE_RELEASE and receipt["phase"] == "upgrade"
    assert receipt["status"] == "PASS"
    files = receipt["passed"]
    assert set(files) == set(CANDIDATE_FILES)
    assert all(type(count) is int and count > 0 for count in files.values())
    return receipt


def main():
    phase, release = os.environ["AUDIT_PHASE"], os.environ["AUDIT_RELEASE"]
    root = Path(os.environ["AUDIT_DIR"])
    assert __debug__ and phase in ("seed", "upgrade", "restart") and release in RELEASES
    assert version("homeassistant") == "2026.12.2" and version("daikin-onecta") == "0.7.11"
    files = selected_files(release, phase)
    evidence = Evidence()
    code = pytest.main(
        [
            "-p",
            "no:cacheprovider",
            "-o",
            "addopts=",
            "--timeout=180",
            "--tb=short",
            *files,
        ],
        plugins=[evidence],
    )
    if code:
        return code
    counts = evidence.counts(files)
    assert counts[INTEGRITY] == len(BACKENDS), "Incomplete historical backend matrix"
    if release == CANDIDATE_RELEASE and phase == "upgrade":
        # Fresh per-release audit storage is shared only with its own restart.
        # Exclusive creation also rejects accidental duplicate execution.
        with (root / CANDIDATE_RECEIPT).open("x", encoding="utf-8") as file:
            json.dump(dict(release=release, phase=phase, status="PASS",
                           passed={name: counts[name] for name in CANDIDATE_FILES}), file)
    if phase != "restart":
        return code
    from tests.ha_upstream_devices import PINS

    data = {backend: evaluate(root, backend) for backend in BACKENDS}
    report = dict(
        simulation=True,
        homeassistant=version("homeassistant"),
        revisions=PINS,
        release=release,
        backends=data,
        gates=dict.fromkeys(GATES, "PASS"),
        candidate_regressions=candidate_receipt(root) if release == CANDIDATE_RELEASE else {
            "covered_by": CANDIDATE_RELEASE, "phase": "upgrade",
        },
    )
    (root / "integrity.json").write_text(json.dumps(report, indent=2))
    print(json.dumps(report))
    return 0


if __name__ == "__main__":
    sys.exit(main())
