"""Trim a Daikin Onecta diagnostics file into a control fixture (#629).

Blueprint support reads Onecta's entities by platform, domain and
translation key (blueprint_support.detect_controls) and the states of
its controlmode / setpointmode sensors. This tool keeps exactly that from
the "Download diagnostics" file of the daikin_onecta integration:

- per enabled entity: its domain, translation key, state and the few
  attributes a control needs (range, step, HVAC modes, features);
- the domain is not in the file: it is derived from the attributes
  (``hvac_modes`` -> climate, ``operation_list`` -> water_heater,
  ``min/max/step`` -> number, an enum -> sensor, ...);
- the unit's controlMode / setpointMode characteristics and model codes.

Nothing personal is kept: no ids, names, addresses, schedules or
consumption. ``--note`` describes the install, never its owner.

Usage:
    python tools/ingest_onecta_diagnostics.py FILE NAME --note TEXT [--out DIR]
"""

from __future__ import annotations

import argparse
import json
from pathlib import Path
from typing import Any

OUT = Path(__file__).resolve().parents[1] / "tests" / "fixtures" / "onecta"
KEEP_ATTRS = ("min", "max", "step", "hvac_modes", "supported_features", "options", "device_class")
_BINARY = {"isholidaymodeactive", "isinemergencystate", "isinerrorstate", "isininstallerstate",
           "isinwarningstate", "isfirmwareupdatesupported", "ispowerfulmodeactive"}


def domain_of(key: str | None, attrs: dict[str, Any]) -> str:
    """The entity's domain, from what its attributes look like."""
    if "hvac_modes" in attrs:
        return "climate"
    if "operation_list" in attrs:
        return "water_heater"
    if "installed_version" in attrs:
        return "update"
    if {"min", "max", "step"} <= set(attrs):
        return "number"
    if "options" in attrs:
        return "sensor" if attrs.get("device_class") == "enum" else "select"
    if key in _BINARY:
        return "binary_sensor"
    if key == "refresh":
        return "button"
    return "sensor"


def trim(diag: dict[str, Any]) -> dict[str, Any]:
    data = diag.get("data") or {}
    ents = []
    for ent in (data.get("entities") or {}).values():
        if ent.get("disabled") or ent.get("translation_key") == "ipaddress" or ent.get("state") == "**REDACTED**":
            continue
        attrs = ent.get("attributes") or {}
        key = ent.get("translation_key")
        ents.append({"domain": domain_of(key, attrs), "translation_key": key, "state": ent.get("state"),
                     "attributes": {k: attrs[k] for k in KEEP_ATTRS if k in attrs}})
    unit: dict[str, Any] = {}
    for dev in data.get("devices") or []:
        for mp in dev.get("management_points") or []:
            kind = mp.get("management_point_type")
            chars = mp.get("characteristics") or {}
            if kind == "climateControl":
                for c in ("controlMode", "setpointMode"):
                    if c in chars:
                        unit[c] = (chars[c] or {}).get("value")
            if kind in ("gateway", "indoorUnitHydro") and isinstance(mp.get("model_info"), dict):
                unit[f"{kind}_model"] = mp["model_info"].get("value")
    onecta = (diag.get("integration_manifest") or {}).get("version")
    return {"onecta_version": onecta, "unit": unit, "entities": ents}


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("file")
    ap.add_argument("name", help="fixture name, e.g. room_thermostat_fixed")
    ap.add_argument("--note", required=True)
    ap.add_argument("--out", default=str(OUT))
    a = ap.parse_args(argv)
    res = {"note": a.note, **trim(json.loads(Path(a.file).read_text(encoding="utf-8")))}
    out = Path(a.out)
    out.mkdir(parents=True, exist_ok=True)
    path = out / f"{a.name}.json"
    path.write_text(json.dumps(res, indent=1, ensure_ascii=False) + "\n", encoding="utf-8")
    print(path)
    return 0


if __name__ == "__main__":  # pragma: no cover
    raise SystemExit(main())
