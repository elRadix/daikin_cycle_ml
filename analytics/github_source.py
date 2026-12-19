"""GitHub repository metrics. Engagement and downloads, never installations."""
from __future__ import annotations

import urllib.parse
from collections.abc import Callable
from typing import Any

from .http import GITHUB_API, Client, FetchError


def _int(value: Any) -> int | None:
    return value if isinstance(value, int) and not isinstance(value, bool) and value >= 0 else None


def search_count(client: Client, query: str) -> int:
    url = f"{GITHUB_API}/search/issues?q={urllib.parse.quote(query)}&per_page=1"
    count = _int((client.get(url).data or {}).get("total_count"))
    if count is None:
        raise FetchError("malformed_json")
    return count


def _repo(client: Client, repo: str) -> dict[str, Any]:
    data = client.get(f"{GITHUB_API}/repos/{repo}").data
    if not isinstance(data, dict) or _int(data.get("stargazers_count")) is None:
        raise FetchError("malformed_json")
    return {
        "stars": data["stargazers_count"],
        "forks": _int(data.get("forks_count")),
        "watchers": _int(data.get("subscribers_count")),
    }


def is_bot(user: dict[str, Any]) -> bool:
    return user.get("type") == "Bot" or str(user.get("login", "")).endswith("[bot]")


def _contributors(client: Client, repo: str) -> dict[str, int]:
    users = client.get_pages(f"{GITHUB_API}/repos/{repo}/contributors?per_page=100&anon=0")
    bots = sum(1 for u in users if isinstance(u, dict) and is_bot(u))
    return {"humans": len(users) - bots, "bots": bots}


def _releases(client: Client, repo: str) -> list[dict[str, Any]]:
    out = []
    for rel in client.get_pages(f"{GITHUB_API}/repos/{repo}/releases?per_page=100"):
        if not isinstance(rel, dict) or rel.get("draft") or not rel.get("published_at"):
            continue
        assets = [
            {"id": a["id"], "name": str(a.get("name", "")), "downloads": a["download_count"]}
            for a in rel.get("assets") or []
            if isinstance(a, dict) and _int(a.get("id")) is not None and _int(a.get("download_count")) is not None
        ]
        out.append({
            "id": rel.get("id"), "tag": str(rel.get("tag_name", "")), "published_utc": rel["published_at"],
            "prerelease": bool(rel.get("prerelease")), "assets": assets,
        })
    return out


def _traffic(client: Client, repo: str) -> dict[str, list[dict[str, Any]]]:
    out: dict[str, list[dict[str, Any]]] = {}
    for kind in ("views", "clones"):
        data = client.get(f"{GITHUB_API}/repos/{repo}/traffic/{kind}").data
        rows = data.get(kind) if isinstance(data, dict) else None
        if not isinstance(rows, list):
            raise FetchError("malformed_json")
        out[kind] = [
            {"date": str(r["timestamp"])[:10], "count": r["count"], "uniques": r["uniques"]}
            for r in rows if isinstance(r, dict) and _int(r.get("count")) is not None
            and _int(r.get("uniques")) is not None and isinstance(r.get("timestamp"), str)
        ]
    return out


def collect(client: Client, repo: str, traffic_client: Client | None = None) -> dict[str, Any]:
    """status ok / partial / error, per-part errors listed. Never raises."""
    out: dict[str, Any] = {"status": "ok", "errors": {}}
    steps: tuple[tuple[str, Callable[[], Any]], ...] = (
        ("repo", lambda: _repo(client, repo)),
        ("open_issues", lambda: search_count(client, f"repo:{repo} is:issue is:open")),
        ("closed_issues", lambda: search_count(client, f"repo:{repo} is:issue is:closed")),
        ("contributors", lambda: _contributors(client, repo)),
        ("releases", lambda: _releases(client, repo)),
    )
    for name, step in steps:
        try:
            value = step()
        except FetchError as err:
            out["errors"][name] = err.kind
            continue
        if name == "repo":
            out.update(value)
        else:
            out[name] = value
    if out["errors"]:
        out["status"] = "error" if "repo" in out["errors"] and len(out["errors"]) >= 3 else "partial"
    if traffic_client is None:
        out["traffic_status"] = "not_configured"
    else:
        try:
            out["traffic"] = _traffic(traffic_client, repo)
            out["traffic_status"] = "ok"
        except FetchError as err:
            out["traffic_status"] = "error"
            out["errors"]["traffic"] = err.kind
    return out
