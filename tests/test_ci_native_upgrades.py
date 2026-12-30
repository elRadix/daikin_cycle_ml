"""Contract checks for beta native migration parallelism and the required build gate."""
from __future__ import annotations

import itertools
import os
import subprocess
from pathlib import Path

import pytest
import yaml

ROOT = Path(__file__).resolve().parents[1]
JOBS = yaml.safe_load((ROOT / ".github/workflows/ci.yml").read_text())["jobs"]
HELPER = ROOT / "scripts/ci_native_integrity.sh"
RELEASES = {
    "previous": "30d62eddd5784705880d345b7901c41f257b9ea2",
    "v1.41.1": "8ed7e7ed3542c4f4eca81f0c420ec4e259595615",
    "v2.0.0-beta.8": "5aa53fe98fbdd9562e09d137a5409fcf5c809476",
}
UPSTREAM = {
    "Arnold-n/P1P2MQTT": "56fa520da628e480125ab091a955b59ac53c95c3",
    "raomin/ESPAltherma": "d3ac89fe3a645a58c79ea2fb9980742c1d5e1ecc",
    "jwillemsen/daikin_onecta": "dc31c53823226a28fa588366d0af4187f7c32e50",
}


def test_parallel_matrix_has_every_release_and_keeps_signed_and_pylint_independent():
    signed, upgrades, lint, build = (JOBS[k] for k in ("ha-native-matrix", "ha-native-upgrades", "pylint", "build"))
    assert {signed["needs"], upgrades["needs"], lint["needs"]} == {"changes"}
    assert build["if"] == "${{ always() }}"
    assert set(build["needs"]) == {"changes", "pylint", "ha-native-matrix", "ha-native-upgrades"}
    assert len(build["steps"]) == 1
    assert upgrades["strategy"]["fail-fast"] is False
    assert "continue-on-error" not in upgrades
    entries = upgrades["strategy"]["matrix"]["include"]
    assert {entry["release"]: entry["ref"] for entry in entries} == RELEASES and len(entries) == 3
    assert "native_parallel == 'true'" in upgrades["if"]
    for job in (signed, upgrades):
        checkout = [step["with"] for step in job["steps"] if "repository" in step.get("with", {})]
        assert {step["repository"]: step["ref"] for step in checkout} == UPSTREAM
        assert all(step["persist-credentials"] is False for step in checkout)
    assert any(step.get("run") == "python -m tests.run_ha_native_matrix nco-simulation.json" for step in signed["steps"])
    assert {step["with"]["path"]: step["with"]["ref"] for step in signed["steps"]
            if step.get("with", {}).get("path") in RELEASES} == RELEASES
    for step in signed["steps"]:
        if step.get("with", {}).get("path") in RELEASES or "ci_native_integrity.sh" in step.get("run", "") or step.get("with", {}).get("name") == "reporting-integrity":
            assert step["if"] == "needs.changes.outputs.native_parallel == 'false'"
    artifact = upgrades["steps"][-1]["with"]
    assert artifact == {
        "name": "reporting-integrity-${{ matrix.release }}",
        "path": "${{ runner.temp }}/audit/${{ matrix.release }}/integrity.json",
        "if-no-files-found": "error",
    }


def test_required_build_gate_accepts_exactly_the_expected_results():
    gate = JOBS["build"]["steps"][0]["run"]
    # All legal routing tuples, and every failure/skipped/cancelled/missing result.
    # Run 4x4x4 status combinations plus malformed flags/changes separately.
    statuses = ("success", "failure", "cancelled", "skipped")
    for py, binding, split in itertools.product((False, True), repeat=3):
        expect = (
            "success" if py else "skipped",
            "success" if py or binding else "skipped",
            "success" if (py or binding) and split else "skipped",
        )
        for lint, signed, upgrades in itertools.product(statuses, repeat=3):
            env = dict(os.environ, CHANGES="success", PYTHON_CHANGED=str(py).lower(),
                       BINDING_CHANGED=str(binding).lower(), PARALLEL=str(split).lower(),
                       LINT=lint, SIGNED=signed, UPGRADES=upgrades)
            r = subprocess.run(["bash", "-e", "-c", gate], env=env, capture_output=True, check=False)
            assert (r.returncode == 0) == ((lint, signed, upgrades) == expect), env
    good = dict(os.environ, CHANGES="success", PYTHON_CHANGED="true", BINDING_CHANGED="true",
                PARALLEL="true", LINT="success", SIGNED="success", UPGRADES="success")
    for key in ("CHANGES", "PYTHON_CHANGED", "BINDING_CHANGED", "PARALLEL", "LINT", "SIGNED", "UPGRADES"):
        for bad in ("", "unexpected", "failure", "cancelled", "skipped"):
            r = subprocess.run(["bash", "-e", "-c", gate], env=good | {key: bad}, capture_output=True, check=False)
            assert r.returncode != 0, (key, bad)


@pytest.mark.parametrize("event,base,ref,parallel", [
    ("pull_request", "beta", "refs/pull/42/merge", "true"),
    ("pull_request", "main", "refs/pull/42/merge", "false"),
    ("workflow_dispatch", "", "refs/heads/beta", "true"),
    ("workflow_dispatch", "", "refs/heads/feature/beta-ci-shards-1055", "true"),
    ("workflow_dispatch", "", "refs/heads/main", "false"),
    ("schedule", "", "refs/heads/main", "false"),
])
def test_native_routing_is_independent_of_pytest_shard_count(tmp_path, event, base, ref, parallel):
    # Execute the actual route detector before GH API work; emulate only the
    # PR files metadata boundary, never send a real GitHub request.
    script = JOBS["changes"]["steps"][0]["run"].split("gh api", 1)[0]
    output = tmp_path / "output"
    r = subprocess.run(["bash", "-e", "-c", script], env=dict(
        os.environ, EVENT=event, BASE=base, REF=ref, PR="42" if event == "pull_request" else "",
        BENCHMARK_SHARDS="1", GITHUB_OUTPUT=str(output),
    ), capture_output=True, check=False)
    assert r.returncode == 0, r.stderr
    assert f"native_parallel={parallel}" in output.read_text().splitlines()


@pytest.mark.parametrize("release_group", [tuple(RELEASES), *[(r,) for r in RELEASES]])
def test_integrity_runner_phase_order_and_isolation(tmp_path, release_group):
    # A fake Docker executable records the actual argv and writes only the final
    # simulated report; no old integration is executed and no network is used.
    bindir, workspace, temp = (tmp_path / d for d in ("bin", "work", "runner"))
    for d in (bindir, workspace, temp):
        d.mkdir()
    docker = bindir / "docker"
    docker.write_text("""#!/usr/bin/env python3
import json, os, sys
from pathlib import Path
args = sys.argv[1:]
with open(os.environ["DOCKER_CALLS"], "a") as out:
    out.write(json.dumps(args) + "\\n")
if args[0] == "build":
    sys.stdin.read()
else:
    phase = next(a.split("=", 1)[1] for a in args if a.startswith("AUDIT_PHASE="))
    if phase == os.environ.get("FAIL_PHASE"):
        sys.exit(12)
    if phase == "restart" and not os.environ.get("NO_REPORT"):
        loc = next(a.removesuffix(":/audit") for a in args if a.endswith(":/audit"))
        (Path(loc) / "integrity.json").write_text("{}")
""", encoding="utf-8")
    docker.chmod(0o755)
    calls = tmp_path / "calls"
    env = dict(os.environ, PATH=str(bindir) + os.pathsep + os.environ["PATH"],
               DOCKER_CALLS=str(calls), RUNNER_TEMP=str(temp), GITHUB_WORKSPACE=str(workspace))
    r = subprocess.run(["bash", str(HELPER), *release_group], env=env, capture_output=True, check=False)
    assert r.returncode == 0, r.stderr
    import json
    log = [json.loads(line) for line in calls.read_text().splitlines()]
    assert log[0] == ["build", "-t", "ha-integrity", "-f", "-", "tests"]
    assert len(log) == 1 + 3 * len(release_group)
    for release, group in zip(release_group, (log[i:i + 3] for i in range(1, len(log), 3)), strict=True):
        for args, phase in zip(group, ("seed", "upgrade", "restart"), strict=True):
            assert f"AUDIT_PHASE={phase}" in args
            assert f"AUDIT_RELEASE={release}" in args
            assert f"{temp}/audit/{release}:/audit" in args
            assert f"{workspace}:/work:ro" in args
            assert (f"{workspace}/{release}/custom_components:/work/custom_components:ro" in args) == (phase == "seed")
            assert args[args.index("--network") + 1] == "none"
            assert args[args.index("--cap-drop") + 1] == "ALL"
            assert args[-4:] == ["python", "-B", "-m", "tests.run_integrity"]
        assert (temp / "audit" / release / "integrity.json").is_file()
    # Failed phase, missing final evidence, absent selection, invalid selection
    # and reuse of an old audit directory all fail instead of passing.
    for i, (args, updates) in enumerate((
        (("previous",), {"FAIL_PHASE": "upgrade"}),
        (("previous",), {"NO_REPORT": "1"}),
        ((), {}),
        (("moving-beta",), {}),
    )):
        fresh = temp / str(i)
        fresh.mkdir()
        failure_calls = tmp_path / f"failure-{i}"
        result = subprocess.run(["bash", str(HELPER), *args], env=env | {
            "RUNNER_TEMP": str(fresh), "DOCKER_CALLS": str(failure_calls),
        } | updates, capture_output=True, check=False)
        assert result.returncode != 0
        if updates.get("FAIL_PHASE"):
            failed = [json.loads(line) for line in failure_calls.read_text().splitlines()]
            assert len(failed) == 3 and "AUDIT_PHASE=upgrade" in failed[-1]
        elif not args or args == ("moving-beta",):
            assert not failure_calls.exists()
    assert subprocess.run(["bash", str(HELPER), *release_group], env=env, capture_output=True, check=False).returncode != 0
