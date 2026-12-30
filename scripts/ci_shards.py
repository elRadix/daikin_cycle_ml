"""Whole-file pytest shards and the fail-closed combined coverage audit.

Load with pytest -p scripts.ci_shards. The pytest controller records actual
setup reports (including skips); each worker must agree on full collection.
The manifest is consumed only after a successful pytest invocation.
"""
from __future__ import annotations

import argparse
from collections import Counter
from importlib.metadata import PackageNotFoundError, version
import json
import os
from pathlib import Path
import shutil
import sys
from typing import Any

import pytest


DEFAULT_MS_PER_ITEM = 100


def assign(files: dict[str, int], weights: dict[str, int], count: int) -> list[list[str]]:
    """Balance measured file costs, spreading uncertain new-file estimates."""
    if count < 1 or len(files) < count:
        raise ValueError("not enough collected files for requested shards")
    unknown = files.keys() - weights.keys()
    estimates = {p: weights.get(p, DEFAULT_MS_PER_ITEM * n) for p, n in files.items()}

    def pack(*, known_first: bool) -> tuple[list[list[str]], list[int], list[int]]:
        bins: list[list[str]] = [[] for _ in range(count)]
        loads = [0] * count
        uncertain = [0] * count
        unknown_files = [0] * count
        order = sorted(files, key=lambda p: (known_first and p in unknown, -estimates[p], p))
        for path in order:
            index = min(range(count), key=lambda i: (
                (loads[i], uncertain[i], unknown_files[i], i) if known_first else (loads[i], i)))
            bins[index].append(path)
            loads[index] += estimates[path]
            if path in unknown:
                uncertain[index] += estimates[path]
                unknown_files[index] += 1
        return bins, loads, uncertain

    # LPT is the baseline. Unprofiled tests may cost much more than their
    # fallback estimate; distribute that risk separately when it does not
    # materially increase estimated makespan (at most one fallback item).
    baseline, loads, uncertain = pack(known_first=False)
    if unknown and len(unknown) < len(files):
        alternate, alt_loads, alt_uncertain = pack(known_first=True)
        if (max(alt_loads) <= max(loads) + DEFAULT_MS_PER_ITEM
                and max(alt_uncertain) - min(alt_uncertain) < max(uncertain) - min(uncertain)):
            return alternate
    return baseline


RUNTIME_PACKAGES = {
    "ha": "homeassistant",
    "phcc": "pytest-homeassistant-custom-component",
    "coverage": "coverage",
    "habluetooth": "habluetooth",
}
RUNTIME_KEYS = ("python", *RUNTIME_PACKAGES)


def runtime_identity() -> dict[str, str]:
    """Record the environment that actually collected and ran the tests."""
    result = {"python": f"{sys.version_info.major}.{sys.version_info.minor}"}
    for key, distribution in RUNTIME_PACKAGES.items():
        try:
            result[key] = version(distribution)
        except PackageNotFoundError:
            result[key] = "not-installed"
    return result


def verify_runtime(manifests: list[dict[str, Any]]) -> None:
    """Compare observed receipts without installing HA in the combining job."""
    pins = {key: os.environ.get(f"DCM_CI_EXPECTED_{key.upper()}") for key in RUNTIME_KEYS}
    specified = any(value is not None for value in pins.values())
    if specified and not all(pins.values()):
        raise ValueError("all CI runtime pins must be specified together")
    if not specified and all("runtime" not in m for m in manifests):
        return  # Pre-receipt artifacts are accepted only without explicit pins.
    observed = manifests[0].get("runtime")
    if (not isinstance(observed, dict) or set(observed) != set(RUNTIME_KEYS)
            or any(not isinstance(value, str) or not value for value in observed.values())):
        raise ValueError("missing or invalid observed CI runtime receipt")
    if any(m.get("runtime") != observed for m in manifests):
        raise ValueError("shard CI runtime identities differ")
    if specified and observed != pins:
        raise ValueError("observed CI runtime does not match expected pins")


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
        result = {"all": entries, "selected": [item.nodeid for item in keep], "runtime": runtime_identity()}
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
        observed_runtime = runtime_identity()
        if plan.get("runtime", observed_runtime) != observed_runtime:
            raise pytest.UsageError("pytest controller and workers have different CI runtimes")
        verify_runtime([{"runtime": observed_runtime}])
        if Counter(plan["selected"]) != self.observed:
            raise pytest.UsageError("not every assigned test was attempted exactly once")
        timings: Counter[str] = Counter()
        for node, ms in self.timings.items():
            timings[plan["all"][node]] += ms
        out = Path(os.environ["DCM_SHARD_MANIFEST"])
        out.write_text(json.dumps({
            **plan, "executed": dict(self.observed), "timings_ms": dict(timings), "runtime": observed_runtime,
            "index": self.index, "count": self.count,
            "revision": os.environ["DCM_SHARD_REVISION"],
        }, sort_keys=True), encoding="utf-8")


def pytest_configure(config: Any) -> None:
    config.pluginmanager.register(Audit(), "dcm-shard-audit")


def verify(manifests: list[dict[str, Any]], count: int, revision: str) -> dict[str, int]:
    if len(manifests) != count or sorted(m["index"] for m in manifests) != list(range(count)):
        raise ValueError("unexpected set of shard IDs")
    verify_runtime(manifests)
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
        if any(type(ms) is not int or ms < 0 for ms in manifest["timings_ms"].values()):
            raise ValueError("invalid measured file duration")
        durations.update({p: max(1, ms) for p, ms in manifest["timings_ms"].items()})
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
