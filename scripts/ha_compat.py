"""Resolve a real HA release channel; never mistake stable or nightly for beta."""

from __future__ import annotations

import argparse
import json
import re
from pathlib import Path
from typing import Any
from urllib.request import urlopen

CHANNELS = "https://raw.githubusercontent.com/home-assistant/version/master"
MACHINE = "generic-x86-64"
# Core calendar releases: YYYY.M.P and YYYY.M.PbN, independent of month/year.
# A .dev nightly, alias, or an OS-style release candidate is never a Core beta.
_RELEASE = r"([1-9][0-9]{3})\.([1-9]|1[0-2])\.(0|[1-9][0-9]*)"
STABLE = re.compile(_RELEASE + r"\Z")
PRERELEASE = re.compile(_RELEASE + r"b(0|[1-9][0-9]*)\Z")
IMAGE = "ghcr.io/home-assistant/home-assistant"


def channel_version(document: dict[str, Any], channel: str) -> str:
    """Check that the official channel document is valid and explicit."""
    if document.get("channel") != channel:
        raise ValueError(f"Expected {channel} channel")
    version = document["homeassistant"][MACHINE]
    if not isinstance(version, str) or not re.fullmatch(r"[0-9A-Za-z.]+", version):
        raise ValueError("Invalid Home Assistant version")
    return version


def _stable_release(stable: str) -> tuple[int, int, int]:
    """Require the official stable channel to name an exact final release."""
    match = STABLE.fullmatch(stable)
    if match is None:
        raise ValueError(f"Stable channel did not publish an exact release: {stable}")
    year, month, patch = (int(part) for part in match.groups())
    return year, month, patch


def select(beta: str, stable: str) -> tuple[str | None, str]:
    """Select a genuinely newer official beta; stable remains a separate lane."""
    released = _stable_release(stable)
    match = PRERELEASE.fullmatch(beta)
    if match is None:
        return None, "pending: official beta channel does not publish a prerelease"
    year, month, patch, _ = (int(part) for part in match.groups())
    if (year, month, patch) <= released:
        return None, "pending: official beta channel is not newer than stable"
    return beta, f"{year}.{month}-prerelease"


def matrix(beta: str, stable: str) -> list[dict[str, str]]:
    """Current stable for both branches, plus the newer beta when available."""
    year, month, _ = _stable_release(stable)
    target, lane = select(beta, stable)
    releases = [(stable, f"{year}.{month}-stable")]
    if target is not None:
        releases.append((target, lane))
    return [
        {"branch": branch, "version": version, "lane": name}
        for branch in ("main", "beta")
        for version, name in releases
    ]


def _validate_exact_version(version: str) -> None:
    if STABLE.fullmatch(version) is None and PRERELEASE.fullmatch(version) is None:
        raise ValueError(f"Not an exact Core stable or beta version: {version}")


def verified_version(expected: str, observed: str) -> None:
    """Fail instead of allowing an image/package mismatch to report success."""
    _validate_exact_version(expected)
    if expected != observed:
        raise ValueError(f"Expected Home Assistant {expected}, observed {observed}")


def pinned_image(version: str, repo_digest: str) -> str:
    """Accept only a digest from the expected official repository."""
    _validate_exact_version(version)
    prefix = IMAGE + "@"
    if not repo_digest.startswith(prefix) or not re.fullmatch(
        r"sha256:[0-9a-f]{64}", repo_digest.removeprefix(prefix)
    ):
        raise ValueError(f"Unexpected image digest: {repo_digest}")
    return f"{IMAGE}:{version}@{repo_digest.removeprefix(prefix)}"


def fetch(channel: str) -> str:
    """Read the public official version channel, with network errors visible."""
    with urlopen(f"{CHANNELS}/{channel}.json", timeout=30) as response:
        return channel_version(json.load(response), channel)


def main() -> None:
    """Workflow CLI for planning, image validation and actual version checking."""
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="command", required=True)
    plan = sub.add_parser("plan")
    plan.add_argument("--output", type=Path, required=True)
    plan.add_argument("--summary", type=Path, required=True)
    plan.add_argument("--main-revision", default="")
    plan.add_argument("--beta-revision", default="")
    pin = sub.add_parser("pin")
    pin.add_argument("version")
    pin.add_argument("digest")
    assert_version = sub.add_parser("assert-version")
    assert_version.add_argument("expected")
    assert_version.add_argument("observed")
    args = parser.parse_args()
    if args.command == "plan":
        beta, stable = fetch("beta"), fetch("stable")
        target, lane = select(beta, stable)
        revisions = {"main": args.main_revision, "beta": args.beta_revision}
        for revision in revisions.values():
            if revision and not re.fullmatch(r"[0-9a-f]{40}", revision):
                raise ValueError(f"Invalid DCM revision: {revision}")
        rows = [dict(row, revision=revisions[row["branch"]])
                for row in matrix(beta, stable) if revisions[row["branch"]]]
        pending = [branch for branch, revision in revisions.items() if not revision]
        with args.output.open("a", encoding="utf-8") as stream:
            print("matrix=" + json.dumps({"include": rows}), file=stream)
            print("ready=" + ("true" if rows else "false"), file=stream)
        summary = (
            f"Official beta: {beta}; stable: {stable}.\n\n"
            f"Stable target: {stable}.\n\n"
            f"Prerelease target: {target or 'not available'} ({lane}).\n\n"
            f"Branches awaiting compatibility harness merge: {', '.join(pending) or 'none'}.\n\n"
            "Only matrix rows that execute against the exact selected version and DCM commit count."
        )
        with args.summary.open("a", encoding="utf-8") as stream:
            print(summary, file=stream)
        print(summary)
    elif args.command == "pin":
        print(pinned_image(args.version, args.digest))
    else:
        verified_version(args.expected, args.observed)


if __name__ == "__main__":
    main()
