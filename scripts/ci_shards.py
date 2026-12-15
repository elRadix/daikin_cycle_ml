"""Whole-file pytest shards and the fail-closed combined coverage audit.

Load with pytest -p scripts.ci_shards. The pytest controller records actual
setup reports (including skips); each worker must agree on full collection.
The manifest is consumed only after a successful pytest invocation.
"""
from __future__ import annotations

import argparse
from collections import Counter
import json
import os
from pathlib import Path
import shutil
from typing import Any

import pytest


def assign(files: dict[str, int], weights: dict[str, int], count: int) -> list[list[str]]:
    """Longest estimated file first, with stable path and shard tie breaks."""
    if count < 1 or len(files) < count:
        raise ValueError("not enough collected files for requested shards")
    bins: list[list[str]] = [[] for _ in range(count)]
    loads = [0] * count
    estimates = {p: weights.get(p, 100 * n) for p, n in files.items()}
    for path in sorted(files, key=lambda p: (-estimates[p], p)):
        index = min(range(count), key=lambda i: (loads[i], i))
        bins[index].append(path)
        loads[index] += estimates[path]
    return bins


class Audit:
    """Registered only in sharded CI, on workers and their controller."""

    def __init__(self) -> None:
        self.index = int(os.environ["DCM_SHARD_INDEX"])
        self.count = int(os.environ["DCM_SHARD_COUNT"])
        if not 0 <= self.index < self.count:
            raise ValueError("invalid shard index")
        path = Path("tests/ci_file_durations.json")
        self.weights = json.loads(path.read_text(encoding="utf-8")) if path.exists() else {}
        if not isinstance(self.weights, dict) or any(
            type(n) is not int or n <= 0 for n in self.weights.values()
        ):
            raise ValueError("invalid CI duration weights")
        self.observed: Counter[str] = Counter()
        self.timings: Counter[str] = Counter()
        self.collections: list[dict[str, Any]] = []

    @pytest.hookimpl(trylast=True)
    def pytest_collection_modifyitems(self, session: Any, config: Any, items: list[Any]) -> None:
        entries = {item.nodeid: item.path.relative_to(config.rootpath).as_posix() for item in items}
        if len(entries) != len(items):
            raise pytest.UsageError("duplicate pytest node IDs in collection")
        paths = assign(dict(Counter(entries.values())), self.weights, self.count)
        selected = set(paths[self.index])
        keep = [item for item in items if entries[item.nodeid] in selected]
        dropped = [item for item in items if entries[item.nodeid] not in selected]
        if dropped:
            config.hook.pytest_deselected(items=dropped)
        items[:] = keep
        result = {"all": entries, "selected": [item.nodeid for item in keep]}
        if hasattr(config, "workeroutput"):
            config.workeroutput["dcm_shard"] = result
        else:
            self.collections.append(result)

    @pytest.hookimpl(optionalhook=True)
    def pytest_testnodedown(self, node: Any, error: Any) -> None:
        if not error and "dcm_shard" in node.workeroutput:
            self.collections.append(node.workeroutput["dcm_shard"])

    def pytest_runtest_logreport(self, report: Any) -> None:
        if report.when == "setup":
            self.observed[report.nodeid] += 1
        self.timings[report.nodeid] += round(report.duration * 1000)

    def pytest_sessionfinish(self, session: Any, exitstatus: int) -> None:
        if hasattr(session.config, "workeroutput") or exitstatus != 0:
            return
        if not self.collections or any(d != self.collections[0] for d in self.collections):
            raise pytest.UsageError("pytest workers disagree on collection")
        plan = self.collections[0]
        if Counter(plan["selected"]) != self.observed:
            raise pytest.UsageError("not every assigned test was attempted exactly once")
        timings: Counter[str] = Counter()
        for node, ms in self.timings.items():
            timings[plan["all"][node]] += ms
        out = Path(os.environ["DCM_SHARD_MANIFEST"])
        out.write_text(json.dumps({
            **plan, "executed": dict(self.observed), "timings_ms": dict(timings),
            "index": self.index, "count": self.count,
            "revision": os.environ["DCM_SHARD_REVISION"],
        }, sort_keys=True), encoding="utf-8")


def pytest_configure(config: Any) -> None:
    config.pluginmanager.register(Audit(), "dcm-shard-audit")


def verify(manifests: list[dict[str, Any]], count: int, revision: str) -> dict[str, int]:
    if len(manifests) != count or sorted(m["index"] for m in manifests) != list(range(count)):
        raise ValueError("unexpected set of shard IDs")
    entries = manifests[0]["all"]
    if not entries:
        raise ValueError("empty full collection")
    seen: Counter[str] = Counter()
    seen_files: set[str] = set()
    durations: dict[str, int] = {}
    for manifest in manifests:
        if manifest["revision"] != revision or manifest["count"] != count or manifest["all"] != entries:
            raise ValueError("shard revision, size or full collection differs")
        selected = Counter(manifest["selected"])
        if not selected or any(n != 1 for n in selected.values()) or selected != Counter(manifest["executed"]):
            raise ValueError("selected and attempted tests differ")
        files = {entries[node] for node in selected}
        if seen_files & files:
            raise ValueError("test file was split across shards")
        seen_files.update(files)
        seen.update(selected)
        if set(manifest["timings_ms"]) != files:
            raise ValueError("timings do not match test files")
        durations.update({p: max(1, int(ms)) for p, ms in manifest["timings_ms"].items()})
    if seen != Counter({node: 1 for node in entries}):
        raise ValueError("shards do not cover the full suite exactly once")
    return durations


def stage(root: Path, count: int, revision: str, dest: Path) -> None:
    from coverage import CoverageData  # pylint: disable=import-outside-toplevel

    folders = [root / f"ci-coverage-shard-{i}" for i in range(count)]
    if not root.is_dir() or set(root.iterdir()) != set(folders):
        raise ValueError("missing or unexpected shard artifacts")
    manifests = []
    for i, folder in enumerate(folders):
        manifest = json.loads((folder / "manifest.json").read_text(encoding="utf-8"))
        if manifest["index"] != i:
            raise ValueError(f"mismatched manifest identity: shard {i}")
        manifests.append(manifest)
    timings = verify(manifests, count, revision)
    dest.mkdir()
    for i, folder in enumerate(folders):
        path = folder / "coverage-data"
        data = CoverageData(basename=str(path))
        data.read()
        files = data.measured_files()
        if not path.is_file() or not data.has_arcs() or not files:
            raise ValueError(f"missing or invalid branch coverage data: shard {i}")
        if any(not f.startswith("custom_components/daikin_cycle_ml/") or ".." in Path(f).parts for f in files):
            raise ValueError(f"unexpected coverage source paths: shard {i}")
        shutil.copyfile(path, dest / f".coverage.shard-{i}")
    (dest / "ci_file_durations.json").write_text(json.dumps(timings, indent=2, sort_keys=True) + "\n",
                                                encoding="utf-8")
    print(f"Verified {len(manifests[0]['all'])} pytest items across {count} shards.")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("artifacts", type=Path)
    parser.add_argument("shards", type=int)
    parser.add_argument("revision")
    parser.add_argument("stage", type=Path)
    args = parser.parse_args()
    stage(args.artifacts, args.shards, args.revision, args.stage)
