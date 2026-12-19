"""Home Assistant Analytics: public custom-integration counts."""
from __future__ import annotations

import re
from typing import Any

from . import DOMAIN, HA_URL
from .http import Client, FetchError, freshness
from .versions import safe

DOMAIN_KEY = re.compile(r"^[a-z0-9_]{1,64}$")


def _count(value: Any) -> bool:
    return isinstance(value, int) and not isinstance(value, bool) and value >= 0


def validate_entry(entry: Any) -> list[str]:
    """Problems with one domain entry; empty when it can be trusted."""
    if not isinstance(entry, dict):
        return ["entry_not_object"]
    problems = []
    total = entry.get("total")
    versions = entry.get("versions")
    if not _count(total):
        problems.append("total_not_count")
    if not isinstance(versions, dict):
        problems.append("versions_not_object")
    elif not all(_count(v) for v in versions.values()):
        problems.append("version_count_not_count")
    elif _count(total) and sum(versions.values()) != total:
        problems.append("versions_do_not_sum_to_total")
    return problems


def extract(payload: Any, cohort: list[str], domain: str = DOMAIN) -> dict[str, Any]:
    """The DCM entry, the curated cohort and discovered Daikin domains.

    status: ok, quarantined (DCM entry inconsistent), missing_domain, malformed.
    """
    if not isinstance(payload, dict):
        return {"status": "malformed", "problems": ["payload_not_object"]}
    out: dict[str, Any] = {"status": "ok", "domains_in_source": len(payload)}
    entry = payload.get(domain)
    if entry is None:
        out["status"] = "missing_domain"
    else:
        problems = validate_entry(entry)
        if problems:
            return {"status": "quarantined", "problems": problems, "domains_in_source": len(payload)}
        versions: dict[str, int] = {}
        for version, count in entry["versions"].items():
            key = safe(version)
            versions[key] = versions.get(key, 0) + count
        out["domain"] = {"total": entry["total"], "versions": versions}
    cohort_counts: dict[str, int] = {}
    missing = []
    for name in cohort:
        item = payload.get(name)
        if item is None:
            missing.append(name)
        elif not validate_entry(item):
            cohort_counts[name] = item["total"]
        else:
            missing.append(name)
    out["cohort"] = cohort_counts
    out["cohort_missing"] = missing
    out["discovered"] = {
        key: item["total"] for key, item in sorted(payload.items())
        if isinstance(key, str) and DOMAIN_KEY.match(key) and "daikin" in key.lower()
        and key not in cohort and not validate_entry(item)
    }
    return out


def collect(client: Client, cohort: list[str], url: str = HA_URL) -> tuple[dict[str, Any], Any]:
    """(source record, raw payload). Never raises: failures are a status."""
    try:
        resp = client.get(url)
    except FetchError as err:
        return {"status": "error", "error": err.kind, "http_status": err.status, "source": url}, None
    record = extract(resp.data, cohort)
    record["source"] = url
    record["freshness"] = freshness(resp.headers)
    return record, resp.data
