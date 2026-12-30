"""#575: the CI layout keeps the ruleset's required checks reachable.

Required contexts (ruleset protect-main): build, coverage, mypy, ruff,
Hassfest validation, HACS Action. A workflow skipped by a `paths` filter
never reports them and blocks the merge, so a required workflow filters
per job (a job skipped by `if:` counts as passed).
"""
from __future__ import annotations

import os
import re
import subprocess
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parent.parent
WF = ROOT / ".github" / "workflows"
REQUIRED = {"build", "coverage", "mypy", "ruff", "Hassfest validation", "HACS Action"}


def _load(name: str) -> dict:
    data = yaml.safe_load((WF / name).read_text())
    data["on"] = data.pop(True, data.get("on"))      # YAML 1.1 reads `on` as True
    return data


def _job_names(wf: dict) -> set[str]:
    return {j.get("name", k) for k, j in wf["jobs"].items()}


def test_every_required_context_is_a_pr_job_without_a_path_filter():
    found: set[str] = set()
    for f in sorted(WF.glob("*.yml")):
        wf = _load(f.name)
        pr = wf["on"].get("pull_request") if isinstance(wf["on"], dict) else None
        names = _job_names(wf) & REQUIRED
        if names:
            assert pr is not None, f.name
            assert not (pr or {}).get("paths") and not (pr or {}).get("paths-ignore"), f.name
            found |= names
    assert found == REQUIRED


def test_no_check_repeats_on_the_push_to_main():
    for f in sorted(WF.glob("*.yml")):
        on = _load(f.name)["on"]
        assert "push" not in on, f.name
        assert "workflow_dispatch" in on, f.name


def test_the_coverage_job_always_runs_and_the_gate_stays_at_100():
    ci = _load("ci.yml")
    cov = ci["jobs"]["coverage"]
    assert cov["name"] == "coverage" and "strategy" not in cov
    assert cov["if"] == "${{ always() }}"
    assert set(cov["needs"]) == {"changes", "test-shards"}
    full = next(s for s in cov["steps"] if s.get("name", "").startswith("Full suite"))
    combine = next(s for s in cov["steps"] if s.get("name", "").startswith("Verify the full test set"))
    assert "--cov-fail-under=100" in full["run"]
    assert "scripts/ci_shards.py" in combine["run"]
    assert "coverage combine" in combine["run"] and "coverage report --fail-under=100" in combine["run"]
    assert ci["jobs"]["test-shards"]["strategy"]["fail-fast"] is False
    assert "continue-on-error" not in ci["jobs"]["test-shards"]
    assert ci["concurrency"]["cancel-in-progress"] == "${{ github.event_name == 'pull_request' }}"


def test_coverage_gate_fails_closed_when_a_shard_is_missing_or_failed():
    steps = _load("ci.yml")["jobs"]["coverage"]["steps"]
    gate = next(step for step in steps if step.get("name") == "Require the expected test path")
    for changes, docs, count, shards, expected in (
        ("success", "true", "4", "skipped", True),
        ("success", "true", "6", "skipped", True),
        ("success", "true", "8", "skipped", True),
        ("success", "false", "0", "skipped", True),
        ("success", "false", "2", "success", True),
        ("success", "false", "4", "success", True),
        ("success", "false", "6", "success", True),
        ("success", "false", "8", "success", True),
        ("success", "false", "6", "failure", False),
        ("success", "false", "8", "skipped", False),
        ("success", "false", "7", "success", False),
        ("failure", "true", "4", "skipped", False),
        ("success", "", "4", "skipped", False),
        ("success", "false", "", "skipped", False),
        ("success", "false", "4", "skipped", False),
        ("success", "false", "4", "failure", False),
        ("success", "false", "4", "cancelled", False),
        ("success", "true", "4", "success", False),
    ):
        result = subprocess.run(
            ["bash", "-e", "-c", gate["run"]], capture_output=True, check=False,
            env={**os.environ, "CHANGES": changes, "DOCS": docs, "COUNT": count, "SHARDS": shards},
        )
        assert (result.returncode == 0) is expected, (changes, docs, count, shards)


def test_manual_benchmarks_do_not_change_main_or_the_schedule(tmp_path):
    run = _load("ci.yml")["jobs"]["changes"]["steps"][0]["run"]
    output = tmp_path / "output"
    for event, ref, requested, count in (
        ("workflow_dispatch", "refs/heads/beta", "1", 0),
        ("workflow_dispatch", "refs/heads/beta", "2", 2),
        ("workflow_dispatch", "refs/heads/feature/beta-ci-shards-1055", "4", 4),
        ("workflow_dispatch", "refs/heads/beta", "6", 6),
        ("workflow_dispatch", "refs/heads/beta", "8", 8),
        ("workflow_dispatch", "refs/heads/main", "4", 0),
        ("schedule", "refs/heads/main", "", 0),
    ):
        output.write_text("", encoding="utf-8")
        subprocess.run(["bash", "-e", "-c", run], check=True, env={
            **os.environ, "PR": "", "EVENT": event, "BASE": "", "REF": ref,
            "BENCHMARK_SHARDS": requested, "GITHUB_OUTPUT": str(output),
        })
        lines = output.read_text(encoding="utf-8").splitlines()
        assert f"shard_count={count}" in lines and "docs_only=false" in lines


def test_dashboard_yaml_and_cards_are_not_docs():
    run = _load("ci.yml")["jobs"]["changes"]["steps"][0]["run"]
    pattern = re.search(r"grep -qvE '([^']+)' files\.txt", run).group(1)
    docs = lambda f: re.search(pattern, f) is not None          # noqa: E731
    assert docs("README.md") and docs("docs/img/x.png") and docs("LICENSE")
    assert not docs("dashboard/cards/daily-summary/daily-summary.yaml")
    assert not docs("custom_components/daikin_cycle_ml/frontend/daikin-efficiency-card.js")


def test_a_docs_only_pr_still_runs_the_markdown_tests():
    out = subprocess.run(
        ["grep", "-lE", r"\.md\b|README|CHANGELOG", *map(str, sorted((ROOT / "tests").glob("test_*.py")))],
        capture_output=True, text=True, check=True,
    ).stdout.split()
    names = {Path(p).name for p in out}
    assert "test_575_ci_workflows.py" in names and len(names) >= 10


def test_beta_uses_six_shards_and_a_matched_runtime_without_duplicate_install():
    ci = _load("ci.yml")
    change = ci["jobs"]["changes"]["steps"][0]["run"]
    assert "ids='[0,1,2,3,4,5]'" in change and "count=6" in change
    shard = ci["jobs"]["test-shards"]
    cov = ci["jobs"]["coverage"]
    pins = dict(DCM_CI_EXPECTED_PYTHON="3.14", DCM_CI_EXPECTED_HA="2026.10.4",
                DCM_CI_EXPECTED_PHCC="0.13.375", DCM_CI_EXPECTED_COVERAGE="7.16.2",
                DCM_CI_EXPECTED_HABLUETOOTH="9.0.0")
    for job in (shard, cov):
        setup = next(step for step in job["steps"] if "actions/setup-python@" in step.get("uses", ""))
        assert setup["with"]["python-version"] == "3.14"
    install = next(step for step in shard["steps"] if step.get("name") == "Install test dependencies")
    run = next(step for step in shard["steps"] if step.get("name") == "Run and audit shard")
    combine = next(step for step in cov["steps"] if step.get("name", "").startswith("Verify the full test set"))
    for step in (install, run, combine):
        assert all(step["env"][key] == value for key, value in pins.items())
    heavy = next(step for step in cov["steps"] if step.get("name", "").startswith("Install matched test runtime"))
    light = next(step for step in cov["steps"] if step.get("name") == "Install coverage combiner only")
    assert heavy["if"] == "needs.test-shards.result != 'success'"
    assert light["if"] == "needs.test-shards.result == 'success'"
    assert "homeassistant" not in light["run"] and "requirements_test" not in light["run"]
    assert "coverage==7.16.2" in light["run"] and "python scripts/ci_runtime.py" in install["run"]
    assert "homeassistant==2026.10.4" in (ROOT / "requirements_ci_beta.txt").read_text()


def test_model_compat_retains_contract_checks_without_public_drift_issues():
    workflow = _load("model-compat.yml")
    assert "pull_request" in workflow["on"] and "workflow_dispatch" in workflow["on"]
    assert "schedule" not in workflow["on"] and set(workflow["jobs"]) == {"pr-gate"}
    assert "issues: write" not in (WF / "model-compat.yml").read_text()
    names = {step.get("name") for step in workflow["jobs"]["pr-gate"]["steps"]}
    assert {"Assert compatibility contract", "Assert model surface contract", "v2 catalog snapshot matches its pin"} <= names


def test_runtime_assertion_rejects_resolver_downgrade(monkeypatch, capsys):
    import pytest
    from scripts import ci_runtime

    pins = dict(PYTHON="3.14", HA="2026.10.4", PHCC="0.13.375", COVERAGE="7.16.2", HABLUETOOTH="9.0.0")
    for key, value in pins.items():
        monkeypatch.setenv(f"DCM_CI_EXPECTED_{key}", value)
    monkeypatch.setattr(ci_runtime, "identity", lambda: pins)
    monkeypatch.setattr(ci_runtime, "verify_fixture_api", lambda: None)
    ci_runtime.main()
    assert "Verified CI runtime" in capsys.readouterr().out
    monkeypatch.setattr(ci_runtime, "identity", lambda: pins | {"HA": "2026.2.3"})
    with pytest.raises(SystemExit, match="CI runtime mismatch"):
        ci_runtime.main()

def test_matched_constraints_and_bluetooth_fixture_preflight(monkeypatch):
    import pytest
    from habluetooth import util
    from scripts import ci_runtime

    ci = _load("ci.yml")
    for job in ("test-shards", "coverage"):
        install = next(s for s in ci["jobs"][job]["steps"]
                       if "uv pip install --system -r requirements_test.txt -r requirements_ci_beta.txt" in s.get("run", ""))
        assert "-c constraints_ci_beta.txt" in install["run"]
    assert "habluetooth==9.0.0" in (ROOT / "requirements_ci_beta.txt").read_text()
    assert "habluetooth==9.0.0" in (ROOT / "constraints_ci_beta.txt").read_text()
    ci_runtime.verify_fixture_api()
    monkeypatch.delattr(util, "recover_adapter")
    with pytest.raises(SystemExit, match="recover_adapter missing"):
        ci_runtime.verify_fixture_api()
