"""#641 PR 2: the home's energy balance and the heat pump's green share.

Hour by hour, from the energy meters the Energy dashboard knows (kWh per
hour, Home Assistant's long-term statistics):

- house consumption = import + solar - export + battery out - battery in
  (never below the heat pump's own use);
- own solar used directly = solar - export - the part of it that charged
  the battery;
- the battery is tracked as a store with a green part: charging takes
  solar first (only the solar the house did not export), the rest is grid;
  discharging gives the store's green fraction at that moment;
- green available = direct solar + the battery's green discharge.

The heat pump's green kWh:

- ``proportional`` (default, #641 locked decision 4): the heat pump gets
  the house's green fraction, ``hp x min(1, green / house)``;
- ``hp_first``: the heat pump has the first claim, ``min(hp, green)``.

Without an import meter the house load is unknown: ``hp_first`` is used
and the block says so (``method``). Money only with a tariff: avoided
import at the import price minus the injection the heat pump took away
(its direct solar) at the export price. Pure: no Home Assistant import.
"""
from __future__ import annotations

from collections.abc import Iterable, Mapping, Sequence
from typing import Any

SOLAR_VERSION = 2
MODES = ("proportional", "hp_first")
MIN_HP_KWH = 0.1            # below this a day's green % is not shown
SERIES = ("hp", "solar", "import", "export", "b_in", "b_out")
SUMS = ("hp_kwh", "green_kwh", "direct_kwh", "battery_kwh", "solar_kwh", "export_kwh", "import_kwh",
        "house_kwh", "value")


def _num(x: Any) -> float | None:
    return float(x) if isinstance(x, (int, float)) and not isinstance(x, bool) else None


def store_empty() -> dict[str, float]:
    return {"kwh": 0.0, "green_kwh": 0.0}


def hour(row: Mapping[str, float], store: dict[str, float], mode: str, has_import: bool) -> dict[str, float]:
    """One hour: the heat pump's green kWh (``store`` is updated)."""
    def g(k: str) -> float:
        return max(0.0, float(row.get(k) or 0.0))
    hp, solar, imp, exp, b_in, b_out = (g(k) for k in SERIES)
    surplus = max(0.0, solar - exp)
    pv_charge = min(b_in, surplus)
    direct = surplus - pv_charge
    frac = store["green_kwh"] / store["kwh"] if store["kwh"] > 0 else 0.0
    out = min(b_out, store["kwh"]) if store["kwh"] > 0 else 0.0
    batt_green = out * frac
    store["kwh"] = max(0.0, store["kwh"] - out) + b_in
    store["green_kwh"] = min(store["kwh"], max(0.0, store["green_kwh"] - batt_green) + pv_charge)
    green = direct + batt_green
    house = max(hp, imp + solar - exp + b_out - b_in)
    if mode == "proportional" and has_import:
        hp_green = hp * min(1.0, green / house) if house > 0 else 0.0
    else:
        hp_green = min(hp, green)
    hp_direct = hp_green * direct / green if green > 0 else 0.0
    return {"hp": hp, "hp_green": hp_green, "hp_direct": hp_direct, "hp_battery": hp_green - hp_direct,
            "solar": solar, "export": exp, "import": imp, "house": house}


def allocate(hours: Sequence[float], series: Mapping[str, Mapping[float, float]], *, mode: str = "proportional",
             store: dict[str, float] | None = None) -> tuple[list[dict[str, float]], dict[str, float]]:
    """Every hour of ``hours`` in order; returns the rows and the store after."""
    st = dict(store) if store else store_empty()
    has_import = bool(series.get("import"))
    rows = []
    previous = None
    for h in hours:
        if previous is not None and h != previous + 3600:
            # Unobserved charge or discharge breaks continuity of the
            # modeled renewable stock. Never credit pre-gap energy.
            st = store_empty()
        previous = h
        r = hour({k: (series.get(k) or {}).get(h, 0.0) for k in SERIES}, st, mode, has_import)
        rows.append({"ts": h, **r})
    return rows, st


def value_of(green: float, direct: float, import_price: Any, export_price: Any) -> float | None:
    """What the green kWh saved: not bought, minus what the direct part would have earned."""
    ip, ep = _num(import_price), _num(export_price)
    return green * ip - direct * (ep or 0.0) if ip is not None else None


def priced_in(currency: str) -> dict[str, str]:
    """The evidence a card needs before it shows ``value`` as money."""
    return {"currency": currency, "currency_status": "confirmed"}


def day_block(rows: Iterable[Mapping[str, float]], *, mode: str, has_import: bool,
              import_price: Any = None, export_price: Any = None) -> dict[str, Any]:
    """One day from its hour rows (the heat pump's hours must be known)."""
    rows = list(rows)

    def s(k: str) -> float:
        return sum(float(r.get(k) or 0.0) for r in rows)
    hp, green, direct = s("hp"), s("hp_green"), s("hp_direct")
    value = value_of(green, direct, import_price, export_price)
    return {"v": SOLAR_VERSION, "method": mode if has_import else "hp_first",
            "hp_kwh": round(hp, 3), "green_kwh": round(green, 3), "direct_kwh": round(direct, 3),
            "battery_kwh": round(green - direct, 3), "solar_kwh": round(s("solar"), 3),
            "export_kwh": round(s("export"), 3), "import_kwh": round(s("import"), 3) if has_import else None,
            "house_kwh": round(s("house"), 3) if has_import else None,
            "green_pct": round(100.0 * green / hp, 1) if hp >= MIN_HP_KWH else None,
            "value": round(value, 2) if value is not None else None, "hours": len(rows)}


def unknown() -> dict[str, Any]:
    """Unavailable attribution, not measured zero."""
    return {"v": SOLAR_VERSION, "coverage_complete": False}


def complete(block: Mapping[str, Any]) -> bool:
    return block.get("v") == SOLAR_VERSION and block.get("coverage_complete", True) is True


def aggregate(blocks: Iterable[Mapping[str, Any]], *, expected_days: int = 0) -> dict[str, Any] | None:
    """A period from its day blocks; None without any. With days missing it
    holds the totals of the known days and says so (``coverage_complete``)."""
    recognized = [b for b in blocks if isinstance(b, Mapping) and b.get("v") in (1, SOLAR_VERSION)]
    if not recognized:
        return None
    blocks = [b for b in recognized if complete(b)]
    missing = max(len(recognized), expected_days) - len(blocks)
    out: dict[str, Any] = {**unknown(), "missing_days": missing} if missing else {"v": SOLAR_VERSION}
    if not blocks:
        return {**out, "days": 0}
    for k in SUMS:
        vals = [v for b in blocks if (v := _num(b.get(k))) is not None]
        out[k] = round(sum(vals), 2 if k == "value" else 3) if vals else None
    hp, green = out["hp_kwh"] or 0.0, out["green_kwh"] or 0.0
    out["green_pct"] = round(100.0 * green / hp, 1) if hp >= MIN_HP_KWH else None
    out["days"] = len(blocks)
    # Money of proven days only, and only in one currency; without proof the plain sum stays unlabelled.
    proven = [b for b in blocks if b.get("currency_status") == "confirmed" and _num(b.get("value")) is not None]
    if len(currencies := {b["currency"] for b in proven}) == 1:
        out.update(priced_in(currencies.pop()), value=round(sum(float(b["value"]) for b in proven), 2),
                   days_unpriced_currency=sum(bool(_num(b.get("value"))) for b in blocks if b not in proven))
    best = max(blocks, key=lambda b: _num(b.get("green_kwh")) or 0.0)
    out["best_day"] = best.get("day") if (_num(best.get("green_kwh")) or 0.0) > 0 else None
    return out


MISSED_MIN_KWH = 0.5        # below this the advice is not worth a line


def missed(block: Mapping[str, Any] | None, *, cap_kwh: float | None = None) -> dict[str, Any] | None:
    """#641 PR 5: the advice when no Solar boost blueprint runs. A day that
    exported solar while the heat pump took grid power: the solar a boost
    could have used is the smaller of the two, and no more than the heat
    the house can store (``cap_kwh``, electric kWh at 1 K); None when it is
    too small to mention."""
    if not isinstance(block, Mapping) or not complete(block):
        return None
    export, hp, green = _num(block.get("export_kwh")), _num(block.get("hp_kwh")), _num(block.get("green_kwh"))
    if export is None or hp is None:
        return None
    grid = max(0.0, hp - (green or 0.0))
    could = min(export, grid)
    if cap_kwh is not None and cap_kwh > 0:
        could = min(could, cap_kwh)
    if could < MISSED_MIN_KWH:
        return None
    return {"day": block.get("day"), "export_kwh": round(export, 1), "grid_kwh": round(grid, 1),
            "could_kwh": round(could, 1), "capped": cap_kwh is not None and cap_kwh > 0 and could >= cap_kwh}
