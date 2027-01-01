"""One static Pages artifact with independently pinned card bundles."""
from __future__ import annotations

import json
from pathlib import Path

import pytest
import yaml

from analytics.demo import RELEASES, build_demo

ROOT = Path(__file__).resolve().parents[1]


def _release(path: Path, tag: str, count: int) -> Path:
    comp = path / "custom_components" / "daikin_cycle_ml"
    front = comp / "frontend"
    front.mkdir(parents=True)
    (comp / "manifest.json").write_text(json.dumps({"version": tag[1:]}))
    files = [f"daikin-{name}-card.js" for name in ("daily-summary", "efficiency", "performance", "building", "reports")]
    if count == 6:
        files.append("daikin-planner-card.js")
    (front / "__init__.py").write_text(f"CARD_FILES = {tuple(files)!r}\n")
    for name in files:
        (front / name).write_text(f"// {tag}\n")
    return path


def test_demo_build_preserves_adoption_and_separate_versions(tmp_path: Path) -> None:
    site = tmp_path / "site"
    (site / "adoption").mkdir(parents=True)
    (site / "adoption" / "index.html").write_text("<header>Existing adoption</header>")
    (site / "adoption" / "history.json").write_text("historic data")
    sources = {k: _release(tmp_path / k, tag, count) for k, (tag, _, count) in RELEASES.items()}
    build_demo(site, **sources)
    assert (site / "adoption" / "history.json").read_text() == "historic data"
    assert "../demo/" in (site / "adoption" / "index.html").read_text()
    for key, (tag, sha, count) in RELEASES.items():
        demo = site / "demo" / key
        manifest = json.loads((demo / "release.json").read_text())
        assert manifest["commit"] == sha and manifest["tag"] == tag and len(manifest["cards"]) == count
        assert (demo / "assets" / "daikin-daily-summary-card.js").read_text() == f"// {tag}\n"
        assert (demo / "index.html").exists()
        assert (manifest["cards"][0] == "daikin-planner-card") == (key == "beta")
        assert ("daikin-planner-card" in manifest["cards"]) == (key == "beta")
    # Wrong release versions cannot be asserted even if an existing site is built.
    manifest_file = sources["beta"] / "custom_components/daikin_cycle_ml/manifest.json"
    manifest_file.write_text('{"version":"wrong"}')
    with pytest.raises(ValueError, match="Expected released"):
        build_demo(site, **sources)
    assert (site / "adoption" / "history.json").read_text() == "historic data"


def test_demo_workflow_uses_same_artifact_and_checked_release_pins() -> None:
    workflow = yaml.safe_load((ROOT / ".github/workflows/adoption-analytics.yml").read_text())
    collect, deploy = workflow["jobs"]["collect"], workflow["jobs"]["deploy"]
    steps = collect["steps"]
    for key, (_, sha, _) in RELEASES.items():
        checkout = next(step for step in steps if step.get("id") == f"{key}_demo")
        assert checkout["with"]["ref"] == sha and checkout["with"]["persist-credentials"] is False
    upload = next(step for step in steps if step.get("id") == "upload_pages")
    assert "build_demo.outcome == 'success'" in upload["if"]
    assert "smoke_demo.outcome == 'success'" in upload["if"]
    assert "pages_ready == 'true'" in deploy["if"]
    assert collect["if"] == "github.ref == 'refs/heads/main'"
    assert upload["with"]["path"] == "_site"
    assert len([step for step in steps if step.get("uses", "").startswith("actions/upload-pages-artifact@")]) == 1
