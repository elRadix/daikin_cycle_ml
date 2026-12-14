"""Model nameplate metadata; no performance ratings inferred from codes."""
from __future__ import annotations

import re
from collections.abc import Mapping
from typing import Any

# Only outdoor equipment codes. Indoor 3V/6V/9W suffixes describe
# auxiliary heaters, not the outdoor compressor supply.
_OUTDOOR = re.compile(
    r"^(?:EPRA|EPSKS?|ERGA|ERRA|ERLA|EPGA|EBLA|EDLA|EBLQ|EDLQ|"
    r"ERLQ|ERHQ|EVLQ|EJHA)\d{2,3}[A-Z0-9]*?(V3|W1)[0-9A-Z]*$"
)
_CYLINDER = re.compile(
    r"^(?:[ER][HTABL][VFS][HXZ]B?|EPV[XZ]|EGSQH|RGSQH)\d{2}"
    r"S(?:U)?(18|23|26)(?=[A-Z]|$)"
)
_EXTERNAL = re.compile(r"^(?:EKHW[SPET][A-Z]?|CKHWSU?)(90|120|150|180|200|230|250|260|300)(?=[A-Z]|$)")
_ECH2O = re.compile(r"^(?:[ER][HTABL]S[HX]B?)\d{2}P(?:30|50)(?=[A-Z]|$)")


def _codes(value: Any) -> list[str]:
    return re.findall(r"[A-Z0-9]+", str(value or "").upper())


def model_supply_phases(model: Any) -> int | None:
    """Outdoor nameplate supply only; unknown/indoor-only codes return None."""
    for code in _codes(model):
        match = _OUTDOOR.fullmatch(code)
        if match:
            return 3 if match.group(1) == "W1" else 1
    return None


def effective_supply_phases(options: Mapping[str, Any], model: Any = None) -> int:
    """Explicit installation setting wins, otherwise use exact model or legacy default."""
    explicit = options.get("supply_phases")
    if str(explicit) in ("1", "3"):
        return int(str(explicit))
    return model_supply_phases(model or options.get("model")) or 1


def cylinder_litres(*values: Any) -> int | None:
    """Conventional cylinder nominal litres; conflicting codes remain unknown.

    ECH2O P30/P50 stores heating water rather than 300/500 L potable DHW.
    A truncated S3 is not assumed to be S23. External tanks need a nameplate.
    """
    volumes: set[int] = set()
    for value in values:
        for code in _codes(value):
            if _ECH2O.match(code):
                continue
            match = _CYLINDER.match(code)
            if match:
                volumes.add(int(match.group(1)) * 10)
            match = _EXTERNAL.match(code)
            if match:
                volumes.add(int(match.group(1)))
    return next(iter(volumes)) if len(volumes) == 1 else None
