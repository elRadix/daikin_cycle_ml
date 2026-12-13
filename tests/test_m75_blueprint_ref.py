"""M7.5: one blueprint source per branch.

The beta blueprints read act_ok and the season, which main (v1.40.2) does
not have. Three places say where a blueprint comes from and must agree:
the catalog behind the card's Update button, the source_url in each
blueprint file (Home Assistant's own Re-import uses it) and the card's
import / manual links. Before this test the catalog pointed at the version
tag (v1.40.2: no smart_hot_water / solar_boost / cheap_hours_preheat) and
the files and the card at main, so a beta tester's Re-import quietly put
the stable blueprint back.
"""
from __future__ import annotations

import re
from pathlib import Path

import yaml

from custom_components.daikin_cycle_ml.engine import blueprint_tuning as bt

ROOT = Path(__file__).resolve().parents[1]
CTRL = ROOT / "custom_components" / "daikin_cycle_ml" / "frontend" / "dcm-efficiency-control.js"


class _Loader(yaml.SafeLoader):
    """Accepts Home Assistant's !input tags."""


_Loader.add_constructor("!input", lambda loader, node: loader.construct_scalar(node))


def test_beta_serves_its_own_blueprints() -> None:
    assert bt.BLUEPRINT_REF == "beta"


def test_catalog_files_and_card_use_the_same_ref() -> None:
    cat = bt.catalog(bt.BLUEPRINT_REF)
    for bp, row in cat.items():
        assert f"/daikin_cycle_ml/{bt.BLUEPRINT_REF}/blueprints/" in row["url"]
        path = ROOT / "blueprints" / row["domain"] / "daikin_cycle_ml" / f"{bp}.yaml"
        meta = yaml.load(path.read_text(), Loader=_Loader)["blueprint"]   # noqa: S506 - safe loader subclass
        assert meta["source_url"] == bt.SOURCE_URL.format(ref=bt.BLUEPRINT_REF, domain=row["domain"], bp=bp)
    js = CTRL.read_text()
    assert re.search(r'const REF = "([^"]+)";', js).group(1) == bt.BLUEPRINT_REF   # type: ignore[union-attr]
    for const in ("GUIDE", "BP_SRC", "DOCS"):
        line = re.search(rf"const {const} = (.+);", js).group(1)                    # type: ignore[union-attr]
        assert "${REF}" in line and "/blob/main/" not in line, const
