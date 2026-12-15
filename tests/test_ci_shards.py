"""Audit CI shard balancing and failure cases without a hosted runner."""
from copy import deepcopy

import pytest

from scripts.ci_shards import assign, verify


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
