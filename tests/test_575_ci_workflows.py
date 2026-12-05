"""#575: the CI layout keeps the ruleset's required checks reachable.

Required contexts (ruleset protect-main): build, coverage, mypy, ruff,
Hassfest validation, HACS Action. A workflow skipped by a `paths` filter
never reports them and blocks the merge, so a required workflow filters
per job (a job skipped by `if:` counts as passed).
"""
from __future__ import annotations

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
    assert "if" not in cov
    full = next(s for s in cov["steps"] if s.get("name", "").startswith("Full suite"))
    assert "--cov-fail-under=100" in full["run"]
    assert ci["concurrency"]["cancel-in-progress"] == "${{ github.event_name == 'pull_request' }}"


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
