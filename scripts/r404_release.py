"""Narrow release-only exception for the R404 changelog gate.

This validates data, not release authorization. No candidate code is executed.
"""
from __future__ import annotations

import datetime as dt
import re
from collections.abc import Callable

VERSION = r"(?:0|[1-9]\d*)\.(?:0|[1-9]\d*)\.(?:0|[1-9]\d*)(?:-(?:beta|rc)\.(?:0|[1-9]\d*))?"
RELEASE_TITLE = re.compile(r"chore: release v(" + VERSION + r")\Z")
CONST = "custom_components/daikin_cycle_ml/const.py"
MANIFEST = "custom_components/daikin_cycle_ml/manifest.json"
PYPROJECT = "pyproject.toml"
README = "README.md"
FORM = ".github/ISSUE_TEMPLATE/bug_report.yml"
CHANGELOG = "CHANGELOG.md"
RELEASE_FILES = {CONST, MANIFEST, PYPROJECT, README, FORM, CHANGELOG}
BEGIN = "        # VERSIONS:BEGIN (tools/sync_issue_template.py)\n"
END = "        # VERSIONS:END\n"
OLDER = "Older (type the exact version under Anything else)"


def version_key(version: str) -> tuple[int, int, int, int, int]:
    plain, sep, suffix = version.partition("-")
    major, minor, patch = (int(x) for x in plain.split("."))
    if not sep:
        return major, minor, patch, 2, 0
    stage, number = suffix.split(".")
    return major, minor, patch, {"beta": 0, "rc": 1}[stage], int(number)


def replace_version(old: str, new: str, pattern: str, target: str) -> str | None:
    """Accept only the one actual version token replacement, not other edits."""
    matches = list(re.finditer(pattern, old, re.M))
    if len(matches) != 1:
        return None
    match = matches[0]
    prior = match["version"]
    if re.fullmatch(VERSION, prior) is None:
        return None
    start, stop = match.span("version")
    return prior if new == old[:start] + target + old[stop:] else None


def readme_update(old: str, new: str, prior: str, target: str) -> bool:
    # Shields.io escapes a literal hyphen with a double hyphen.
    before = "badge/version-" + prior.replace("-", "--") + "-"
    after = "badge/version-" + target.replace("-", "--") + "-"
    if old.count(before) != 1:
        return False
    expected = old.replace(before, after)
    pattern = r"badge/tests-(\d+)-"
    if len(re.findall(pattern, expected)) != 1 or len(re.findall(pattern, new)) != 1:
        return False
    # Test count may change; nothing else in README may change in a release.
    return re.sub(pattern, "badge/tests-COUNT-", expected) == re.sub(pattern, "badge/tests-COUNT-", new)


def form_update(old: str, new: str, target: str, changelog: str) -> bool:
    if old.count(BEGIN) != 1 or old.count(END) != 1 or old.index(END) < old.index(BEGIN):
        return False
    # Mirror the trusted base sync_issue_template.py data calculation only.
    released = re.findall(r"^## \[(\d+\.\d+\.\d+)\]", changelog, re.M)
    previous = [v for v in released if v != target][:5]
    options = BEGIN + f'        - "{target} (latest)"\n' + "".join(
        f'        - "{v}"\n' for v in previous) + f'        - "{OLDER}"\n' + END
    return new == old[:old.index(BEGIN)] + options + old[old.index(END) + len(END):]


def trim_blank(lines: list[str]) -> list[str]:
    start, end = 0, len(lines)
    while start < end and not lines[start].strip():
        start += 1
    while end > start and not lines[end - 1].strip():
        end -= 1
    return lines[start:end]


def moved_release(old: str, new: str, target: str) -> bool:
    """Move existing Unreleased content as-is; permit only added Tests bullets."""
    a, b = old.splitlines(), new.splitlines()
    heading = "## [Unreleased]"
    if a.count(heading) != 1 or b.count(heading) != 1:
        return False
    ia, ib = a.index(heading), b.index(heading)
    if a[:ia + 1] != b[:ib + 1]:
        return False
    old_end = next((i for i in range(ia + 1, len(a)) if a[i].startswith("## ")), len(a))
    new_release = next((i for i in range(ib + 1, len(b)) if b[i].startswith("## ")), len(b))
    if new_release == len(b) or trim_blank(b[ib + 1:new_release]):
        return False
    match = re.fullmatch(r"## \[" + re.escape(target) + r"\] - (\d{4}-\d{2}-\d{2})", b[new_release])
    if not match:
        return False
    try:
        dt.date.fromisoformat(match[1])
    except ValueError:
        return False
    history = a[old_end:]
    if history and b[-len(history):] != history:
        return False
    end = len(b) - len(history)
    if end <= new_release:
        return False
    old_body = trim_blank(a[ia + 1:old_end])
    new_body = trim_blank(b[new_release + 1:end])
    if not old_body or any(line.startswith("## ") for line in new_body):
        return False
    cursor = 0
    section = ""
    for line in new_body:
        if cursor < len(old_body) and line == old_body[cursor]:
            cursor += 1
            if line.startswith("### "):
                section = line
        elif line == "### Tests":
            section = line
        elif line.strip() and (section != "### Tests" or not re.match(r"^[-*]\s+\S", line)):
            return False
    return cursor == len(old_body)


def validate_release(title: str, labels: set[str], paths: set[str], live: set[str],
                     read: Callable[[str, str], str | None]) -> list[str] | None:
    """None means ordinary PR, [] means verified strictly release-only PR."""
    match = RELEASE_TITLE.fullmatch(title)
    if not match:
        return None
    target = match[1]
    if paths != RELEASE_FILES or live != RELEASE_FILES:
        return ["Release PR must change only the six documented release files, with no deletion or rename."]
    if not {"chore", "priority:p2"} <= labels:
        return ["Release PR must have chore and priority:p2 labels."]
    content = {}
    for path in RELEASE_FILES:
        old, new = read(path, "base"), read(path, "head")
        if old is None or new is None:
            return ["Release PR is missing verifiable base/head content."]
        content[path] = old, new
    prior = [
        replace_version(*content[CONST], r'^VERSION\s*=\s*"(?P<version>[^"]+)"\s*$', target),
        replace_version(*content[MANIFEST], r'^\s*"version"\s*:\s*"(?P<version>[^"]+)"[,]?\s*$', target),
        replace_version(*content[PYPROJECT], r'^version\s*=\s*"(?P<version>[^"]+)"\s*$', target),
    ]
    first = prior[0]
    if first is None or prior != [first] * 3 or version_key(target) <= version_key(first):
        return ["Release PR must increase all three matching version fields and change nothing else in them."]
    if not moved_release(*content[CHANGELOG], target):
        return ["Release changelog must move Unreleased into the new dated version without rewriting history."]
    if not readme_update(*content[README], first, target):
        return ["Release README may update only the version and test-count badges."]
    if not form_update(*content[FORM], target, content[CHANGELOG][1]):
        return ["Release bug-report form may update only the generated version dropdown."]
    return []

