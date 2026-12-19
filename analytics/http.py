"""Small HTTPS client: retries, bounded pagination, token only for the GitHub API."""
from __future__ import annotations

import json
import re
import time
import urllib.error
import urllib.request
from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Any

from . import USER_AGENT

GITHUB_API = "https://api.github.com"
MAX_PAGES = 20
RETRY_STATUS = {429, 500, 502, 503, 504}
FRESHNESS_HEADERS = ("etag", "last-modified", "age", "date", "cache-control")


class FetchError(Exception):
    """A source could not be read. `kind` is safe to publish (no URLs with tokens)."""

    def __init__(self, kind: str, status: int | None = None) -> None:
        super().__init__(kind if status is None else f"{kind} ({status})")
        self.kind = kind
        self.status = status


@dataclass
class Response:
    data: Any
    headers: dict[str, str]
    status: int


Opener = Callable[[urllib.request.Request, float], Any]


def _default_opener(request: urllib.request.Request, timeout: float) -> Any:
    return urllib.request.urlopen(request, timeout=timeout)  # https URLs built in this package


def next_link(header: str | None) -> str | None:
    """The rel="next" URL of a GitHub Link header."""
    for part in (header or "").split(","):
        match = re.match(r'\s*<([^>]+)>\s*;\s*rel="next"', part)
        if match:
            return match.group(1)
    return None


@dataclass
class Client:
    token: str | None = None
    opener: Opener = _default_opener
    sleep: Callable[[float], None] = time.sleep
    attempts: int = 3
    backoff_s: float = 2.0
    timeout_s: float = 30.0
    calls: list[str] = field(default_factory=list)

    def _request(self, url: str) -> urllib.request.Request:
        headers = {"User-Agent": USER_AGENT, "Accept": "application/json"}
        if url.startswith(GITHUB_API + "/"):
            headers["Accept"] = "application/vnd.github+json"
            headers["X-GitHub-Api-Version"] = "2022-11-28"
            if self.token:
                headers["Authorization"] = f"Bearer {self.token}"
        return urllib.request.Request(url, headers=headers)

    def get(self, url: str) -> Response:
        if not url.startswith("https://"):
            raise FetchError("insecure_url")
        last: FetchError = FetchError("unreachable")
        for attempt in range(self.attempts):
            if attempt:
                self.sleep(self.backoff_s * 2 ** (attempt - 1))
            self.calls.append(url)
            try:
                with self.opener(self._request(url), self.timeout_s) as resp:
                    body = resp.read()
                    headers = {k.lower(): v for k, v in resp.headers.items()}
                    status = int(getattr(resp, "status", 200))
            except urllib.error.HTTPError as err:
                remaining = err.headers.get("x-ratelimit-remaining") if err.headers else None
                if err.code == 403 and remaining == "0":
                    raise FetchError("rate_limited", 403) from None
                if err.code in RETRY_STATUS:
                    last = FetchError("http_error", err.code)
                    continue
                raise FetchError("http_error", err.code) from None
            except (urllib.error.URLError, TimeoutError, ConnectionError):
                last = FetchError("unreachable")
                continue
            try:
                data = json.loads(body.decode("utf-8"))
            except (UnicodeDecodeError, json.JSONDecodeError):
                raise FetchError("malformed_json") from None
            return Response(data, headers, status)
        raise last

    def get_pages(self, url: str) -> list[Any]:
        """All items of a paginated GitHub list, at most MAX_PAGES pages."""
        items: list[Any] = []
        page: str | None = url
        for _ in range(MAX_PAGES):
            if page is None:
                return items
            resp = self.get(page)
            if not isinstance(resp.data, list):
                raise FetchError("malformed_json")
            items.extend(resp.data)
            page = next_link(resp.headers.get("link"))
        if page is not None:
            raise FetchError("too_many_pages")
        return items


def freshness(headers: dict[str, str]) -> dict[str, str]:
    return {k: headers[k] for k in FRESHNESS_HEADERS if k in headers}
