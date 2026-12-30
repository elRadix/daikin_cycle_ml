"""One independent candidate qualification, with three complete historical migrations."""
from __future__ import annotations

import json
from collections import Counter
from types import SimpleNamespace as NS

import pytest

from tests import run_integrity as runner


def test_each_historical_backend_registration_is_tested_and_candidate_files_run_once():
    selections = {(release, phase): runner.selected_files(release, phase)
                  for release in runner.RELEASES for phase in ("seed", "upgrade", "restart")}
    expected = Counter({runner.INTEGRITY: 9, **dict.fromkeys(runner.CANDIDATE_FILES, 1)})
    assert Counter(file for files in selections.values() for file in files) == expected
    assert selections["previous", "upgrade"] == (runner.INTEGRITY, *runner.CANDIDATE_FILES)
    with pytest.raises(AssertionError):
        runner.selected_files("moving-beta", "seed")
    with pytest.raises(AssertionError):
        runner.selected_files("previous", "skip")


def record_evidence(plugin, files):
    items = [NS(nodeid=f"{file}::test_{number}") for file in files
             for number in range(3 if file == runner.INTEGRITY else 1)]
    plugin.pytest_collection_finish(NS(items=items))
    for item in items:
        plugin.pytest_runtest_logreport(NS(nodeid=item.nodeid, when="call", passed=True, skipped=False))


@pytest.fixture
def simulated_run(tmp_path, monkeypatch):
    """Drive the exact entry point without invoking HA or an external test runner."""
    monkeypatch.setenv("AUDIT_DIR", str(tmp_path))
    monkeypatch.setenv("AUDIT_RELEASE", "previous")
    monkeypatch.setenv("AUDIT_PHASE", "upgrade")
    monkeypatch.setattr(runner, "version", lambda package: {
        "homeassistant": "2026.12.2", "daikin-onecta": "0.7.11",
    }[package])
    seen = []

    def pytest_main(args, plugins):
        files = [arg for arg in args if arg.startswith("tests/")]
        seen.append(tuple(files))
        record_evidence(plugins[0], files)
        return 0

    monkeypatch.setattr(runner.pytest, "main", pytest_main)
    monkeypatch.setattr(runner, "evaluate", lambda root, backend: {"backend": backend})
    return seen


def test_designated_upgrade_and_restart_require_fresh_candidate_evidence(tmp_path, simulated_run, monkeypatch):
    assert runner.main() == 0
    receipt = tmp_path / runner.CANDIDATE_RECEIPT
    assert json.loads(receipt.read_text()) == {
        "release": "previous", "phase": "upgrade", "status": "PASS",
        "passed": dict.fromkeys(runner.CANDIDATE_FILES, 1),
    }
    assert not (tmp_path / "integrity.json").exists()
    # Do not silently overwrite an earlier suite receipt.
    with pytest.raises(FileExistsError):
        runner.main()
    monkeypatch.setenv("AUDIT_PHASE", "restart")
    assert runner.main() == 0
    report = json.loads((tmp_path / "integrity.json").read_text())
    assert report["candidate_regressions"] == json.loads(receipt.read_text())
    assert set(report["gates"]) == set(runner.GATES) and len(report["gates"]) == 9
    assert set(report["backends"]) == set(runner.BACKENDS)
    assert simulated_run == [
        (runner.INTEGRITY, *runner.CANDIDATE_FILES),
        (runner.INTEGRITY, *runner.CANDIDATE_FILES),  # duplicate test attempt rejected
        (runner.INTEGRITY,),
    ]


@pytest.mark.parametrize("release", ["v1.41.1", "v2.0.0-beta.8"])
def test_other_releases_never_claim_local_candidate_pass(release, tmp_path, simulated_run, monkeypatch):
    monkeypatch.setenv("AUDIT_RELEASE", release)
    for phase in ("seed", "upgrade", "restart"):
        monkeypatch.setenv("AUDIT_PHASE", phase)
        assert runner.main() == 0
    report = json.loads((tmp_path / "integrity.json").read_text())
    assert report["release"] == release
    assert report["candidate_regressions"] == {"covered_by": "previous", "phase": "upgrade"}
    assert report["gates"] == dict.fromkeys(runner.GATES, "PASS")
    assert simulated_run == [(runner.INTEGRITY,)] * 3
    assert not (tmp_path / runner.CANDIDATE_RECEIPT).exists()


@pytest.mark.parametrize("bad", ["missing", "wrong_release", "wrong_phase", "wrong_status", "missing_file", "zero", "boolean"])
def test_restart_refuses_missing_or_invalid_candidate_receipt(bad, tmp_path, simulated_run, monkeypatch):
    monkeypatch.setenv("AUDIT_PHASE", "restart")
    receipt = {"release": "previous", "phase": "upgrade", "status": "PASS",
               "passed": dict.fromkeys(runner.CANDIDATE_FILES, 1)}
    if bad == "wrong_release":
        receipt["release"] = "v1.41.1"
    if bad == "wrong_phase":
        receipt["phase"] = "restart"
    if bad == "wrong_status":
        receipt["status"] = "FAIL"
    if bad == "missing_file":
        receipt["passed"].pop(runner.CANDIDATE_FILES[0])
    if bad in ("zero", "boolean"):
        receipt["passed"][runner.CANDIDATE_FILES[0]] = 0 if bad == "zero" else True
    if bad != "missing":
        (tmp_path / runner.CANDIDATE_RECEIPT).write_text(json.dumps(receipt))
    with pytest.raises((AssertionError, FileNotFoundError)):
        runner.main()
    assert not (tmp_path / "integrity.json").exists()


@pytest.mark.parametrize("failure", ["error_code", "skipped", "xfailed", "deselected", "missing_file", "missing_backend"])
def test_no_candidate_receipt_when_any_mandatory_evidence_is_incomplete(failure, tmp_path, simulated_run, monkeypatch):
    def incomplete(args, plugins):
        if failure == "error_code":
            return 1
        evidence = plugins[0]
        files = [file for file in args if file.startswith("tests/")]
        record_evidence(evidence, files)
        node = f"{runner.CANDIDATE_FILES[0]}::test_0"
        if failure == "skipped":
            evidence.pytest_collectreport(NS(skipped=True, nodeid=node))
        elif failure == "xfailed":
            evidence.passed.remove(node)
            evidence.pytest_runtest_logreport(NS(nodeid=node, when="call", passed=True, skipped=False, wasxfail=True))
        elif failure == "deselected":
            evidence.pytest_deselected([NS(nodeid=node)])
        else:
            missing = node if failure == "missing_file" else f"{runner.INTEGRITY}::test_0"
            evidence.selected.remove(missing)
            evidence.passed.remove(missing)
        return 0

    monkeypatch.setattr(runner.pytest, "main", incomplete)
    if failure == "error_code":
        assert runner.main() == 1
    else:
        with pytest.raises(AssertionError):
            runner.main()
    assert not (tmp_path / runner.CANDIDATE_RECEIPT).exists()
