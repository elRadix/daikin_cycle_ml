"""Build the pinned, entirely synthetic interactive demo alongside Adoption Pages."""
from __future__ import annotations

import argparse
import ast
import json
import re
import shutil
from pathlib import Path

HERE = Path(__file__).parent
RELEASES = {
    "stable": ("v1.44.0", "e54ae96dbc99517d4636edcfb90a29d0c22f8811", 5),
    "beta": ("v2.0.0-beta.19", "7aa394ed1c4e87973d596f2b70bcbaf2aa7cc1c2", 6),
}


def _assets(source: Path, tag: str, count: int) -> tuple[Path, list[str], list[str]]:
    component = source / "custom_components" / "daikin_cycle_ml"
    version = json.loads((component / "manifest.json").read_text(encoding="utf-8"))["version"]
    if f"v{version}" != tag:
        raise ValueError(f"Expected released {tag}, found {version}")
    folder = component / "frontend"
    tree = ast.parse((folder / "__init__.py").read_text(encoding="utf-8"))
    files = next(ast.literal_eval(node.value) for node in tree.body if isinstance(node, ast.Assign)
                 and any(isinstance(target, ast.Name) and target.id == "CARD_FILES" for target in node.targets))
    if not all(re.fullmatch(r"[a-z0-9-]+\.js", name) for name in files):
        raise ValueError("Invalid frontend module name")
    cards = [name.removesuffix(".js") for name in files if name.startswith("daikin-") and name.endswith("-card.js")]
    if len(cards) != count or len(set(cards)) != count or len(set(files)) != len(files):
        raise ValueError("Unexpected released card inventory")
    return folder, list(files), cards


def build_demo(site: Path, stable: Path, beta: Path) -> None:
    """Never clean the Pages root or adoption files; validate both release manifests first."""
    sources = {"stable": stable, "beta": beta}
    resolved = {key: _assets(sources[key], tag, count) for key, (tag, _, count) in RELEASES.items()}
    if "daikin-planner-card" not in resolved["beta"][2] or "daikin-planner-card" in resolved["stable"][2]:
        raise ValueError("Unexpected Planner channel")
    adoption = site / "adoption" / "index.html"
    if adoption.exists():
        page = adoption.read_text(encoding="utf-8")
        link = '<p><a href="../demo/">Explore the interactive DCM dashboard demos</a></p>'
        if link not in page:
            adoption.write_text(page.replace('</header>', link + '\n</header>', 1), encoding="utf-8")
    demo = site / "demo"
    demo.mkdir(parents=True, exist_ok=True)
    shutil.copyfile(HERE / "demo_site" / "index.html", demo / "index.html")
    shutil.copyfile(HERE / "demo_site" / "style.css", demo / "style.css")
    for key, (tag, sha, _) in RELEASES.items():
        folder, files, cards = resolved[key]
        if key == "beta":
            cards = ["daikin-planner-card", *[card for card in cards if card != "daikin-planner-card"]]
        dest = demo / key
        assets = dest / "assets"
        assets.mkdir(parents=True, exist_ok=True)
        for name in files:
            shutil.copyfile(folder / name, assets / name)
        for name in ("demo.js", "index-release.html"):
            shutil.copyfile(HERE / "demo_site" / name, dest / ("index.html" if name.startswith("index") else name))
        (dest / "release.json").write_text(json.dumps({"channel": key, "tag": tag, "commit": sha,
                                                      "modules": files, "cards": cards}, indent=2) + "\n", encoding="utf-8")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    for flag in ("site", "stable", "beta"):
        parser.add_argument(f"--{flag}", required=True, type=Path)
    args = parser.parse_args()
    build_demo(args.site, args.stable, args.beta)


if __name__ == "__main__":
    main()
