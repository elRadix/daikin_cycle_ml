#!/usr/bin/env python3
"""Internal heat-arrival comparison harness (no live Home Assistant access)."""

from __future__ import annotations

import argparse
import json
from pathlib import Path
from runpy import run_path
from typing import Any, cast
from collections.abc import Callable

# Keep standalone regression tooling free of Home Assistant dependencies.
_MODEL = Path(__file__).resolve().parents[1] / "custom_components/daikin_cycle_ml/engine/heat_arrival.py"
compare_arrival = cast(Callable[[Any], dict[str, Any]], run_path(str(_MODEL))["compare_arrival"])

def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("input", type=Path, help="Local paired JSON evidence; no live Home Assistant access")
    args = parser.parse_args()
    print(json.dumps(compare_arrival(json.loads(args.input.read_text(encoding="utf-8"))), indent=2))


if __name__ == "__main__":
    main()
