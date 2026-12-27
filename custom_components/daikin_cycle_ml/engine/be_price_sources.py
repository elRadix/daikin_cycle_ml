"""Registry-bound Belgian Electricity Prices contracts (upstream 901941dd)."""
from __future__ import annotations

from collections.abc import Mapping, Sequence
from typing import Any

DOMAIN = "be_electricity_prices"
PROVIDER = "Belgian Electricity Prices"
ROLES = {"current_price": "import_price", "injection_price": "export_price"}


def role(platform: Any, key: Any, unique_id: Any, entry_id: Any) -> str | None:
    """Only upstream's canonical registry identity proves a price role."""
    if (platform != DOMAIN or not isinstance(key, str) or key not in ROLES
            or not isinstance(entry_id, str) or not entry_id
            or unique_id != f"{entry_id}_{key}"):
        return None
    return ROLES[key]


def contracts(entities: Sequence[Mapping[str, Any]]) -> list[dict[str, Any]]:
    """One explicit choice per registered contract/device, rejecting duplicates."""
    groups: dict[tuple[str, str], list[Mapping[str, Any]]] = {}
    for row in entities:
        entry, device = row.get("config_entry_id"), row.get("device_id")
        if (row.get("platform") == DOMAIN and isinstance(entry, str) and entry
                and isinstance(device, str) and device and row.get("contract_device") is True
                and str(row.get("entity_id", "")).startswith("sensor.")):
            groups.setdefault((entry, device), []).append(row)
    result = []
    for group in groups.values():
        imports = [r for r in group if _role(r) == "import_price"]
        exports = [r for r in group if _role(r) == "export_price"]
        if len(imports) != 1 or len(exports) > 1:
            continue
        row = imports[0]
        result.append({"import_entity": row["entity_id"], "export_entity": exports[0]["entity_id"] if exports else None,
                       "name": row.get("device_name") or row["entity_id"], "supplier": row.get("supplier")})
    return sorted(result, key=lambda x: (str(x["name"]), x["import_entity"]))


def _role(row: Mapping[str, Any]) -> str | None:
    return role(row.get("platform"), row.get("translation_key"), row.get("unique_id"), row.get("config_entry_id"))


def resolve(lines: dict[str, dict[str, Any]], entities: Sequence[Mapping[str, Any]]) -> None:
    """Validate selected roles; never borrow an injection tariff from another contract.

    Energy dashboard and explicit overrides select imports.  We only associate
    injection with that same contract when there is no explicit competing source.
    """
    by_id = {r["entity_id"]: r for r in entities if r.get("platform") == DOMAIN}
    if not by_id:
        return
    pairs = contracts(entities)
    imp, exp = lines["import_price"], lines["export_price"]
    import_id, export_id = imp.get("entity"), exp.get("entity")
    pair = next((p for p in pairs if p["import_entity"] == import_id), None)
    if import_id in by_id:
        if pair is None:
            lines["import_price"] = {"status": "missing", "from": imp.get("from"), "provider_domain": DOMAIN}
        else:
            imp.update(kind="dynamic", provider=PROVIDER, provider_domain=DOMAIN, all_in=True)
    if export_id in by_id:
        if pair is None or pair["export_entity"] != export_id:
            lines["export_price"] = {"status": "missing", "from": exp.get("from"), "provider_domain": DOMAIN}
        else:
            exp.update(provider=PROVIDER, provider_domain=DOMAIN)
    elif pair and pair["export_entity"] and exp["status"] == "missing":
        lines["export_price"] = {"status": "found", "from": "integration", "kind": "entity",
                                 "entity": pair["export_entity"], "provider": PROVIDER, "provider_domain": DOMAIN}
