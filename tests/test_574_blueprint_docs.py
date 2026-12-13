"""#574: every blueprint has its own guide and changelog (docs/blueprints/<name>/),
the changelog's newest version is the one the blueprint reports, and the
guide's screenshots exist."""
from __future__ import annotations

import re
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
BP = sorted((ROOT / "blueprints").glob("*/daikin_cycle_ml/*.yaml"))
DOCS = ROOT / "docs" / "blueprints"


def test_every_blueprint_has_a_guide_and_a_changelog() -> None:
    assert len(BP) == 8                      # #642 PR 2: smart_hot_water; #641 PR 4: solar_boost; #643 PR 4: cheap_hours_preheat
    for path in BP:
        d = DOCS / path.stem
        readme, log = (d / "README.md").read_text(encoding="utf-8"), (d / "CHANGELOG.md").read_text(encoding="utf-8")
        assert f"blueprints%2F{path.parent.parent.name}%2Fdaikin_cycle_ml%2F{path.stem}.yaml" in readme, path.stem
        for sec in ("## Settings examples", "## Start and stop", "## Is it working?", "## Alerts", "## With other blueprints"):
            assert sec in readme, (path.stem, sec)
        version = re.search(r'bp_version: "([\d.]+)"', path.read_text(encoding="utf-8"))
        newest = re.search(r"^## \[([\d.]+)\]", log, re.M)
        assert newest and newest.group(1) == (version.group(1) if version else "1.1.0"), path.stem
        assert "## [1.0.0]" in log
        assert f"blueprints/{path.stem}/README.md" in (ROOT / "docs" / "BLUEPRINTS.md").read_text(encoding="utf-8")


def test_guide_links_and_images_resolve() -> None:
    for doc in [ROOT / "docs" / "BLUEPRINTS.md", *DOCS.glob("*/*.md")]:
        for link in re.findall(r"\]\(([^)#\s]+)(?:#[^)]*)?\)", doc.read_text(encoding="utf-8")):
            if not link.startswith("http"):
                assert (doc.parent / link).resolve().exists(), (doc.name, link)
    guide = (ROOT / "docs" / "BLUEPRINTS.md").read_text(encoding="utf-8")
    for sec in ("## Step by step: your first blueprint", "## Start, stop and switch", "## Monitoring and alerts", "## Best practice"):
        assert sec in guide
    assert "daikin_cycle_ml.set_blueprint_active" in guide and "blueprint_hunting" in guide and "blueprint_manual_change" in guide
