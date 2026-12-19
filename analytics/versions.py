"""Version strings as reported by Home Assistant and GitHub tags."""
from __future__ import annotations

import re

_VERSION = re.compile(r"^(\d+)\.(\d+)\.(\d+)(?:[-.]?((?:a|b|rc|alpha|beta|dev|pre)[.\-]?\d*))?$", re.I)
_SAFE = re.compile(r"^[0-9A-Za-z.+\-]{1,40}$")


def safe(version: object) -> str:
    """A version key that is safe to publish; anything else becomes "<invalid>"."""
    return version if isinstance(version, str) and _SAFE.match(version) else "<invalid>"


def channel(version: str) -> str:
    """stable, prerelease or unknown."""
    match = _VERSION.match(version or "")
    if not match:
        return "unknown"
    return "prerelease" if match.group(4) else "stable"


def sort_key(version: str) -> tuple[int, int, int, int, str]:
    """Newest last: 2.0.0-beta.3 < 2.0.0 < 2.0.1. Unknown versions sort first."""
    match = _VERSION.match(version or "")
    if not match:
        return (-1, 0, 0, 0, version or "")
    major, minor, patch = (int(match.group(i)) for i in (1, 2, 3))
    pre = match.group(4)
    return (major, minor, patch, 0 if pre else 1, pre or "")


def from_tag(tag: str) -> str:
    """Release tag -> version as Home Assistant reports it (v1.41.0 -> 1.41.0)."""
    return tag[1:] if tag[:1] in ("v", "V") else tag
