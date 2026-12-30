"""Audit CI shard balancing and failure cases without a hosted runner."""
from copy import deepcopy

import pytest

from scripts.ci_shards import assign, verify


@pytest.fixture(autouse=True)
def independent_runtime_pins(monkeypatch):
    # The outer CI shard has real expected pins. These synthetic manifests
    # exercise their own pinned and unpinned cases independently.
    for key in ("PYTHON", "HA", "PHCC", "COVERAGE", "HABLUETOOTH"):
        monkeypatch.delenv(f"DCM_CI_EXPECTED_{key}", raising=False)


def test_longest_files_are_distributed_and_new_files_never_go_missing():
    files = {"tests/test_a.py": 2, "tests/test_b.py": 25, "tests/test_c.py": 1}
    weights = {"tests/test_a.py": 7000, "tests/test_deleted.py": 999999}
    assert assign(files, weights, 2) == [["tests/test_a.py"], ["tests/test_b.py", "tests/test_c.py"]]
    assert assign(dict(reversed(list(files.items()))), weights, 2) == assign(files, weights, 2)
    with pytest.raises(ValueError):
        assign(files, weights, 4)


def _manifests():
    all_tests = {"a::test_0": "a", "a::test_1": "a", "b::test_0": "b"}
    return [
        {"revision": "head", "count": 2, "index": i, "all": all_tests,
         "selected": chosen, "executed": dict.fromkeys(chosen, 1),
         "timings_ms": {all_tests[chosen[0]]: 100}}
        for i, chosen in enumerate((["a::test_0", "a::test_1"], ["b::test_0"]))
    ]


def test_audit_covers_every_test_and_fails_closed():
    good = _manifests()
    assert verify(good, 2, "head") == {"a": 100, "b": 100}
    for key, value in (("index", 0), ("revision", "stale"), ("count", 4), ("all", {"x": "b"}),
                       ("selected", []), ("executed", {"b::test_0": 2}), ("timings_ms", {})):
        broken = deepcopy(good)
        broken[1][key] = value
        with pytest.raises(ValueError):
            verify(broken, 2, "head")
    with pytest.raises(ValueError):
        verify(good[:1], 2, "head")
    missing = deepcopy(good)
    missing[0]["selected"].pop()
    del missing[0]["executed"]["a::test_1"]
    with pytest.raises(ValueError, match="full suite"):
        verify(missing, 2, "head")
    overlapped = deepcopy(good)
    overlapped[1].update(selected=["a::test_0"], executed={"a::test_0": 1}, timings_ms={"a": 100})
    with pytest.raises(ValueError, match="split"):
        verify(overlapped, 2, "head")


def test_staging_rejects_missing_or_statement_only_artifacts(tmp_path):
    import json

    from coverage import CoverageData
    from scripts.ci_shards import stage

    artifacts = tmp_path / "input"
    artifacts.mkdir()
    with pytest.raises(ValueError, match="missing or unexpected"):
        stage(artifacts, 2, "head", tmp_path / "missing")

    for manifest in _manifests():
        i = manifest["index"]
        folder = artifacts / f"ci-coverage-shard-{i}"
        folder.mkdir()
        (folder / "manifest.json").write_text(json.dumps(manifest), encoding="utf-8")
        data = CoverageData(basename=str(folder / "coverage-data"))
        if i == 0:
            data.add_arcs({"custom_components/daikin_cycle_ml/test.py": [(1, 2)]})
        else:
            data.add_lines({"custom_components/daikin_cycle_ml/test.py": [1]})
        data.write()

    with pytest.raises(ValueError, match="invalid branch coverage"):
        stage(artifacts, 2, "head", tmp_path / "statement")
    path = artifacts / "ci-coverage-shard-1" / "coverage-data"
    path.unlink()
    data = CoverageData(basename=str(path))
    data.add_arcs({"custom_components/daikin_cycle_ml/test.py": [(2, 3)]})
    data.write()
    valid = tmp_path / "valid"
    stage(artifacts, 2, "head", valid)
    assert sorted(p.name for p in valid.iterdir()) == [
        ".coverage.shard-0", ".coverage.shard-1", "ci_file_durations.json",
    ]


def test_unknown_file_cost_risk_is_spread_without_material_load_increase():
    # A mix of measured fast independent tests and unprofiled integration
    # files: ordinary LPT concentrates the unknown workload in one bin.
    files = {"a": 4, "b": 6, "c": 1, "d": 1, "e": 3, "f": 5, "g": 1, "h": 3, "i": 4}
    weights = {"a": 1200, "b": 200, "c": 800, "d": 1200}
    plan = assign(files, weights, 3)
    assert plan == [["a", "i"], ["d", "e", "h"], ["c", "b", "f", "g"]]
    assert plan == assign(dict(reversed(list(files.items()))), weights, 3)
    assert sorted(p for shard in plan for p in shard) == sorted(files)
    loads = [sum(weights.get(p, files[p] * 100) for p in shard) for shard in plan]
    assert max(loads) <= 1700 + 100


def test_a_large_unknown_file_cannot_make_the_known_first_plan_unreasonably_slower():
    files = {"a": 7, "b": 14, "c": 6, "d": 2, "e": 1, "f": 6, "g": 1, "h": 1, "i": 13}
    weights = {"a": 600, "b": 100, "c": 800, "d": 700}
    assert assign(files, weights, 3) == [["i", "b", "g"], ["c", "f", "h"], ["d", "a", "e"]]


@pytest.mark.parametrize("count", (4, 6, 8))
def test_shards_cover_all_collected_files_with_sparse_weights(count):
    files = {f"file{i:04}": i % 23 + 1 for i in range(107)}
    weights = {p: i * 271 + 1 for i, p in enumerate(files) if i % 3}
    plan = assign(files, weights, count)
    assert len(plan) == count and all(plan)
    assert sorted(p for shard in plan for p in shard) == sorted(files)
    assert assign(dict(reversed(list(files.items()))), dict(reversed(list(weights.items()))), count) == plan


def test_manifest_totals_setup_call_teardown_and_skips(monkeypatch, tmp_path):
    import json
    from types import SimpleNamespace
    from scripts.ci_shards import Audit

    monkeypatch.setenv("DCM_SHARD_INDEX", "0")
    monkeypatch.setenv("DCM_SHARD_COUNT", "1")
    monkeypatch.setenv("DCM_SHARD_REVISION", "exact")
    out = tmp_path / "manifest.json"
    monkeypatch.setenv("DCM_SHARD_MANIFEST", str(out))
    audit = Audit()
    nodes = {"a::normal": "a", "a::skipped": "a"}
    audit.collections.append({"all": nodes, "selected": list(nodes)})
    for phase, duration in (("setup", .01), ("call", .20), ("teardown", .03)):
        audit.pytest_runtest_logreport(SimpleNamespace(nodeid="a::normal", when=phase, duration=duration))
    for phase, duration in (("setup", .01), ("teardown", .02)):
        audit.pytest_runtest_logreport(SimpleNamespace(nodeid="a::skipped", when=phase, duration=duration))
    audit.pytest_sessionfinish(SimpleNamespace(config=SimpleNamespace()), 0)
    manifest = json.loads(out.read_text())
    assert manifest["executed"] == {"a::normal": 1, "a::skipped": 1}
    assert verify([manifest], 1, "exact") == {"a": 270}


@pytest.mark.parametrize("duration", [-1, "100", 3.5, True, None])
def test_bad_measured_durations_do_not_become_future_weights(duration):
    manifests = _manifests()
    manifests[0]["timings_ms"]["a"] = duration
    with pytest.raises(ValueError, match="invalid measured file duration"):
        verify(manifests, 2, "head")


def test_runtime_receipts_match_expected_pins_without_installed_ha(monkeypatch):
    # The combining job need not import HA or use the same Python patch version.
    expected = {"python": "3.14", "ha": "2026.10.4", "phcc": "0.13.375", "coverage": "7.16.2", "habluetooth": "9.0.0"}
    for key, value in expected.items():
        monkeypatch.setenv(f"DCM_CI_EXPECTED_{key.upper()}", value)
    manifests = _manifests()
    for manifest in manifests:
        manifest["runtime"] = dict(expected)
    assert verify(manifests, 2, "head") == {"a": 100, "b": 100}
    for key in expected:
        differing = deepcopy(manifests)
        differing[1]["runtime"][key] += ".different"
        with pytest.raises(ValueError, match="identities differ"):
            verify(differing, 2, "head")
        stale = deepcopy(manifests)
        for manifest in stale:
            manifest["runtime"][key] += ".different"
        with pytest.raises(ValueError, match="does not match expected"):
            verify(stale, 2, "head")
    missing = deepcopy(manifests)
    del missing[1]["runtime"]
    with pytest.raises(ValueError, match="identities differ"):
        verify(missing, 2, "head")
    with pytest.raises(ValueError, match="missing or invalid"):
        verify(_manifests(), 2, "head")
    monkeypatch.delenv("DCM_CI_EXPECTED_HA")
    with pytest.raises(ValueError, match="all CI runtime pins"):
        verify(manifests, 2, "head")


def test_runtime_receipts_remain_fail_closed_without_expected_pins(monkeypatch):
    from scripts.ci_shards import RUNTIME_KEYS
    for key in RUNTIME_KEYS:
        monkeypatch.delenv(f"DCM_CI_EXPECTED_{key.upper()}", raising=False)
    assert verify(_manifests(), 2, "head") == {"a": 100, "b": 100}
    observed = {"python": "3.14", "ha": "2026.10.4", "phcc": "0.13.375", "coverage": "7.16.2", "habluetooth": "9.0.0"}
    manifests = _manifests()
    for manifest in manifests:
        manifest["runtime"] = dict(observed)
    assert verify(manifests, 2, "head") == {"a": 100, "b": 100}
    manifests[1]["runtime"]["python"] = "3.13"
    with pytest.raises(ValueError, match="identities differ"):
        verify(manifests, 2, "head")
    manifests[0]["runtime"]["python"] = ""
    with pytest.raises(ValueError, match="missing or invalid"):
        verify(manifests, 2, "head")


def test_controller_cannot_publish_workers_from_a_different_runtime(monkeypatch, tmp_path):
    from types import SimpleNamespace
    from scripts.ci_shards import Audit, runtime_identity

    for key in ("PYTHON", "HA", "PHCC", "COVERAGE", "HABLUETOOTH"):
        monkeypatch.delenv(f"DCM_CI_EXPECTED_{key}", raising=False)
    monkeypatch.setenv("DCM_SHARD_INDEX", "0")
    monkeypatch.setenv("DCM_SHARD_COUNT", "1")
    monkeypatch.setenv("DCM_SHARD_REVISION", "exact")
    out = tmp_path / "manifest.json"
    monkeypatch.setenv("DCM_SHARD_MANIFEST", str(out))
    audit = Audit()
    runtime = {**runtime_identity(), "python": "different"}
    audit.collections.append({"all": {"a::normal": "a"}, "selected": ["a::normal"], "runtime": runtime})
    with pytest.raises(pytest.UsageError, match="controller and workers"):
        audit.pytest_sessionfinish(SimpleNamespace(config=SimpleNamespace()), 0)
    assert not out.exists()
