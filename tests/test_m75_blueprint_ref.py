"""Keep recovery metadata branch-specific and v2 cards free of imports."""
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
    assert "/blob/${REF}/docs/CONTROL.md" in js and "/blob/main/" not in js
    assert "BP_SRC" not in js and "blueprint_import" not in js and "/blueprints/" not in js
