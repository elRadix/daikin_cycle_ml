#!/usr/bin/env python3
"""Trusted beta PR metadata gate. No PR-head checkout or execution."""
from __future__ import annotations

import base64
import datetime as dt
import json
import os
import re
import sys
import urllib.error
import urllib.parse
import urllib.request
from collections.abc import Callable
from typing import Any

if __package__:
    from . import r404_release
else:
    import r404_release

PR_HEADINGS = (
    "🎯 Goal", "🔧 What changed and why", "💡 Before and after",
    "✅ Testing and QA", "🚦 Limits and safety", "🔗 Related issues",
)
ISSUE_HEADINGS = (
    "🎯 Problem and impact", "🧪 How to reproduce", "🔧 Root cause and proposed solution",
    "💡 Before and after", "✅ Acceptance and verification", "🚦 Limits and safety",
    "🔗 Related issues",
)
TABLE = ("Problem", "Cause", "Solution", "Expected result")
CLASSIFICATIONS = {"bug", "enhancement", "chore", "documentation", "refactor",
                   "performance", "security", "dependencies", "test", "ci",
                   "investigation", "type:task"}
PRIORITIES = {"priority:p0", "priority:p1", "priority:p2", "priority:p3"}
MAINTAINERS = {"OWNER", "MEMBER", "COLLABORATOR"}
MANAGED = "<!-- dcm-r404-managed -->"
NATIVE = {"building", "daily-summary", "efficiency", "performance", "planner", "reports"}
YAML_CARDS = {"cop-energy", "daily-summary-tabbed", "daily-summary", "heating-curve",
              "lwt-fine-tuning", "pattern-analysis", "simple-card"}
FRONTEND = "custom_components/daikin_cycle_ml/frontend/"
CARD_ROOT = "dashboard/cards/"
SHA = re.compile(r"[0-9a-f]{40}\Z")
REPOSITORY = re.compile(r"[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+\Z")
CONTEXT = "DCM / R404 policy"
MAX_FILES = 3000
MAX_BODY = 65536
MAX_LINKS = 30
MAX_RESPONSE = 16 * 1024 * 1024

class PolicyError(Exception):
    """Fixed diagnostic only; never log API response/body/token."""


def visible(body: str) -> str:
    """Ignore template comments and code fences: examples aren't real headings."""
    if len(body) > MAX_BODY:
        raise PolicyError("Description exceeds the validation limit.")
    lines = re.sub(r"<!--[\s\S]*?(?:-->|$)", "", body).splitlines()
    out = []
    fence = None
    for line in lines:
        mark = re.match(r"^ {0,3}([~]{3,}|[\x60]{3,})(.*)$", line)
        if mark:
            marker = mark[1]
            if fence is None:
                fence = marker
            elif marker[0] == fence[0] and len(marker) >= len(fence) and not mark[2].strip():
                fence = None
            continue
        if fence is None:
            out.append(line)
    return "\n".join(out)


def sections(body: str, expected: tuple[str, ...]) -> dict[str, str] | None:
    result: dict[str, list[str]] = {}
    heading = None
    order = []
    for line in visible(body).splitlines():
        match = re.match(r"^##[ \t]+(.+?)\s*$", line)
        if match:
            heading = match[1]
            order.append(heading)
            result[heading] = []
        elif heading is not None:
            result[heading].append(line)
    if tuple(order) != expected or any(not "\n".join(result[h]).strip() for h in expected):
        return None
    return {h: "\n".join(result[h]).strip() for h in expected}


def has_table(text: str) -> bool:
    def cells(line: str) -> tuple[str, ...]:
        line = line.strip()
        if not line.startswith("|") or not line.endswith("|"):
            return ()
        return tuple(v.strip() for v in re.split(r"(?<!\\)\|", line[1:-1]))
    rows = text.splitlines()
    for i, line in enumerate(rows[:-2]):
        if cells(line) != TABLE:
            continue
        divider = cells(rows[i + 1])
        values = cells(rows[i + 2])
        if (len(divider) == len(TABLE) and all(re.fullmatch(r":?-{3,}:?", c) for c in divider)
                and len(values) == len(TABLE) and all(values)):
            return True
    return False


def labels(obj: dict[str, Any]) -> set[str]:
    return {str(row["name"]).lower() for row in obj.get("labels", [])}


def label_errors(obj: dict[str, Any]) -> list[str]:
    actual = labels(obj)
    chosen = actual & CLASSIFICATIONS
    priority = actual & PRIORITIES
    errors = []
    if len(chosen) != 1:
        errors.append("Choose exactly one classification label (bug, enhancement, chore, etc.).")
    if len(priority) != 1 or any(x.startswith("priority:") and x not in PRIORITIES for x in actual):
        errors.append("Choose exactly one valid priority:p0, p1, p2 or p3 label.")
    prefix = re.match(r"^\[(bug|enhancement|chore|investigation|documentation)\]", obj.get("title", ""), re.I)
    if prefix and prefix[1].lower() not in chosen:
        errors.append("Classification label must match the title's classification.")
    return errors


def local_issue_numbers(text: str, repo: str, allow_pull: bool = False) -> set[int]:
    plain = re.findall(r"(?<![\w/#])#([1-9]\d{0,8})\b", text)
    kind = r"(?:issues|pull)" if allow_pull else "issues"
    urls = re.findall(r"https://github\.com/" + re.escape(repo) + r"/" + kind + r"/([1-9]\d{0,8})\b", text, re.I)
    return {int(n) for n in plain + urls}


def managed_issue(issue: dict[str, Any]) -> bool:
    if issue.get("author_association") not in MAINTAINERS:
        return False
    if MANAGED in (issue.get("body") or "") or re.match(
            r"^\[(bug|enhancement|chore|investigation|documentation)\]\[beta\]", issue.get("title", ""), re.I):
        return True
    try:
        created = dt.datetime.fromisoformat(issue["created_at"])
        if created.tzinfo is None:
            return True
        return created.astimezone(dt.UTC).date() >= dt.date(2026, 12, 26)
    except (KeyError, TypeError, ValueError):
        return True  # missing maintainer creation date cannot bypass policy


def retained(old: list[str], new: list[str]) -> list[str] | None:
    """Linear, append-only subsequence check; return inserted lines."""
    index = 0
    inserted = []
    for line in new:
        if index < len(old) and line == old[index]:
            index += 1
        else:
            inserted.append(line)
    return inserted if index == len(old) else None


def unreleased(text: str) -> tuple[list[str], list[str], list[str]] | None:
    lines = text.splitlines()
    try:
        index = lines.index("## [Unreleased]")
    except ValueError:
        return None
    end = next((i for i in range(index + 1, len(lines)) if lines[i].startswith("## ")), len(lines))
    return lines[:index + 1], lines[index + 1:end], lines[end:]


def has_entry(lines: list[str]) -> bool:
    return any(re.match(r"^[-*]\s+\S", line) for line in lines)


def append_only_unreleased(old: str, new: str) -> bool:
    before, after = unreleased(old), unreleased(new)
    if before is None or after is None or before[0] != after[0] or before[2] != after[2]:
        return False
    added = retained(before[1], after[1])
    return added is not None and has_entry(added)


def card_version(text: str | None) -> tuple[int, int, int] | None:
    if text is None:
        return None
    match = re.search(r"\bconst\s+CARD_VERSION\s*=\s*['\"](\d+)\.(\d+)\.(\d+)['\"]", text)
    return (int(match[1]), int(match[2]), int(match[3])) if match else None


def native_changelog(old: str | None, new: str, version: tuple[int, int, int]) -> bool:
    lines = new.splitlines()
    first = next((i for i, line in enumerate(lines) if line.startswith("## ")), None)
    if first is None or lines[first] != f"## [{'.'.join(map(str, version))}] - Unreleased":
        return False
    end = next((i for i in range(first + 1, len(lines)) if lines[i].startswith("## ")), len(lines))
    return has_entry(lines[first + 1:end]) and (old is None or retained(old.splitlines(), lines) is not None)


def product_path(path: str) -> bool:
    docs = path.lower().endswith((".md", ".rst"))
    card_code = path.startswith(CARD_ROOT) and path.lower().endswith((".yaml", ".yml", ".js", ".css", ".json", ".html"))
    return (not docs and (path.startswith(("custom_components/daikin_cycle_ml/", "blueprints/"))
                          or card_code or path in {"hacs.json", "tools/card_common.js"}))


def card_owners(path: str) -> set[str]:
    if path == "tools/card_common.js":
        return set(YAML_CARDS)
    if path.startswith(CARD_ROOT) and product_path(path):
        return {path[len(CARD_ROOT):].split("/", 1)[0]}
    if not path.startswith(FRONTEND) or not product_path(path):
        return set()
    name = path[len(FRONTEND):]
    if not name.endswith((".js", ".css")):
        return set()  # registration/backend code is covered by the core changelog
    direct = re.fullmatch(r"daikin-([a-z0-9-]+)-card\.js", name)
    if direct:
        return {f"daikin-{direct[1]}-card"}
    for card in NATIVE:
        if name.startswith(f"dcm-{card}-"):
            return {f"daikin-{card}-card"}
    shared = {
        "dcm-defrost-learning.js": {"daily-summary", "efficiency", "planner"},
        "dcm-blueprint-manager.js": {"efficiency"},
        "dcm-native-words.js": {"planner"},
        "dcm-native-commission.js": {"planner"},
    }
    # The setup module and unknown new shared frontend code
    # conservatively affect all native cards unless ownership is made explicit.
    return {f"daikin-{card}-card" for card in shared.get(name, NATIVE)}


def changed_paths(files: list[dict[str, Any]]) -> set[str]:
    return {p for row in files for p in (row["filename"], row.get("previous_filename")) if p}


def version_only_manifest(path: str, read: Callable[[str, str], str | None]) -> bool:
    if path != "custom_components/daikin_cycle_ml/manifest.json":
        return False
    old, new = read(path, "base"), read(path, "head")
    if old is None or new is None:
        return False
    a, b = json.loads(old), json.loads(new)
    old_version, new_version = a.pop("version", None), b.pop("version", None)
    return old_version is not None and new_version is not None and old_version != new_version and a == b


def check_files(files: list[dict[str, Any]], read: Callable[[str, str], str | None]) -> list[str]:
    errors = []
    paths = changed_paths(files)
    live = {row["filename"] for row in files if row["status"] != "removed"}
    product = any(product_path(p) and not version_only_manifest(p, read) for p in paths)
    if product or "CHANGELOG.md" in paths:
        if "CHANGELOG.md" not in live:
            errors.append("Product code changed: add a core CHANGELOG.md Unreleased entry.")
        else:
            old, new = read("CHANGELOG.md", "base"), read("CHANGELOG.md", "head")
            if old is None or new is None or not append_only_unreleased(old, new):
                errors.append("Core changelog must add an Unreleased bullet without rewriting history.")
    owners = set().union(*(card_owners(p) for p in paths))
    for card in sorted(owners):
        changelog, readme = f"{CARD_ROOT}{card}/CHANGELOG.md", f"{CARD_ROOT}{card}/README.md"
        if not {changelog, readme} <= live:
            errors.append(f"Card {card}: change both its CHANGELOG.md and README.md.")
        if readme in live:
            prior_readme, current_readme = read(readme, "base"), read(readme, "head")
            if current_readme is None or not current_readme.strip() or current_readme.strip() == (prior_readme or "").strip():
                errors.append(f"Card {card}: README must have an actual content update.")
        if changelog not in live:
            continue
        old, new = read(changelog, "base"), read(changelog, "head")
        if new is None:
            errors.append(f"Card {card}: changelog is unavailable.")
            continue
        if card.startswith("daikin-"):
            version_file = FRONTEND + card + ".js"
            prior, current = card_version(read(version_file, "base")), card_version(read(version_file, "head"))
            if current is None or (prior is not None and current <= prior) or version_file not in live:
                errors.append(f"Card {card}: bump CARD_VERSION in the actual native card.")
            elif not native_changelog(old, new, current):
                errors.append(f"Card {card}: add matching version and entry without rewriting history.")
        elif old is None:
            part = unreleased(new)
            if part is None or not has_entry(part[1]):
                errors.append(f"Card {card}: add a meaningful Unreleased changelog entry.")
        elif not append_only_unreleased(old, new):
            errors.append(f"Card {card}: add an Unreleased bullet without rewriting history.")
    return errors


def check_pr(pr: dict[str, Any], files: list[dict[str, Any]], repo: str,
             issue: Callable[[int], dict[str, Any] | None],
             read: Callable[[str, str], str | None]) -> tuple[list[str], dict[int, tuple[Any, ...]]]:
    errors = label_errors(pr)
    release = r404_release.validate_release(pr.get("title", ""), labels(pr), changed_paths(files),
                                           {row["filename"] for row in files if row["status"] != "removed"}, read)
    verified_release = release == []
    body = pr.get("body") or ""
    parsed = sections(body, PR_HEADINGS)
    snapshots = {}
    valid = 0
    if parsed is None:
        errors.append("Use exactly the six R404 PR headings, in order, with content under each.")
    else:
        if not has_table(parsed[PR_HEADINGS[1]]):
            errors.append("Use the Problem / Cause / Solution / Expected result table with a completed row.")
        numbers = local_issue_numbers(parsed[PR_HEADINGS[-1]], repo, verified_release)
        if len(numbers) > MAX_LINKS:
            errors.append("Too many linked references to validate safely.")
        else:
            for number in sorted(numbers):
                linked = issue(number)
                if linked is None:
                    continue
                if "pull_request" in linked:
                    if verified_release and number != pr["number"] and linked["pull_request"].get("merged_at"):
                        valid += 1
                        snapshots[number] = issue_fingerprint(linked)
                    continue
                valid += 1
                snapshots[number] = issue_fingerprint(linked)
                if managed_issue(linked):
                    if sections(linked.get("body") or "", ISSUE_HEADINGS) is None:
                        errors.append(f"Managed issue #{number}: use the seven R404 issue headings.")
                    if label_errors(linked):
                        errors.append(f"Managed issue #{number}: correct classification and priority labels.")
                elif linked.get("author_association") not in MAINTAINERS:
                    if re.search(r"\b(?:fix(?:es|ed)?|clos(?:e|es|ed)|resolv(?:e|es|ed))\s+"
                                 r"(?:https://github\.com/" + re.escape(repo) + r"/issues/|#)"
                                 + str(number) + r"\b", visible(body), re.I):
                        errors.append(f"User-reported issue #{number}: use Part of, not an auto-closing keyword.")
            if not valid:
                errors.append("Related issues must link a real local issue or, for verified releases only, a merged local PR.")
    errors.extend(check_files(files, read) if release is None else release)
    return errors, snapshots


def issue_fingerprint(issue: dict[str, Any]) -> tuple[Any, ...]:
    return (issue.get("title"), issue.get("body"), tuple(sorted(labels(issue))),
            issue.get("author_association"), issue.get("created_at"), (issue.get("pull_request") or {}).get("merged_at"))


def fingerprint(pr: dict[str, Any]) -> tuple[Any, ...]:
    return (pr["head"]["sha"], pr["base"]["sha"], pr["base"]["ref"], pr.get("state"),
            pr["head"]["repo"]["full_name"], pr["base"]["repo"]["full_name"],
            pr.get("title"), pr.get("body"), tuple(sorted(labels(pr))), pr.get("changed_files"))


class NoRedirect(urllib.request.HTTPRedirectHandler):
    """Never forward the Actions bearer token to a redirected endpoint."""

    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


class API:
    def __init__(self, base: str, token: str, repo: str) -> None:
        if base.rstrip("/") != "https://api.github.com" or not token or not REPOSITORY.fullmatch(repo):
            raise PolicyError("Invalid trusted GitHub API environment.")
        self.base, self.token, self.repo = base.rstrip("/"), token, repo
        self.opener = urllib.request.build_opener(NoRedirect())

    def request(self, path: str, data: dict[str, Any] | None = None, *, missing: bool = False) -> Any:
        request = urllib.request.Request(self.base + path, data=json.dumps(data).encode() if data is not None else None,
            headers={"Authorization": f"Bearer {self.token}", "Accept": "application/vnd.github+json",
                     "X-GitHub-Api-Version": "2022-11-28", "Content-Type": "application/json"})
        try:
            with self.opener.open(request, timeout=20) as response:
                raw = response.read(MAX_RESPONSE + 1)
        except urllib.error.HTTPError as error:
            if error.code == 404 and missing:
                return None
            raise PolicyError(f"GitHub API request failed (HTTP {error.code}).") from None
        except (OSError, ValueError):
            raise PolicyError("GitHub API request failed.") from None
        if len(raw) > MAX_RESPONSE:
            raise PolicyError("GitHub API response exceeds safe limit.")
        return json.loads(raw)

    def pr(self, number: int) -> dict[str, Any]:
        return self.request(f"/repos/{self.repo}/pulls/{number}")

    def files(self, pr: dict[str, Any]) -> list[dict[str, Any]]:
        count, number = pr["changed_files"], pr["number"]
        if not 0 < count <= MAX_FILES:
            raise PolicyError("Changed-file inventory is empty or exceeds GitHub's 3000-file limit.")
        rows = []
        for page in range(1, (count + 99) // 100 + 1):
            rows.extend(self.request(f"/repos/{self.repo}/pulls/{number}/files?per_page=100&page={page}"))
        if len(rows) != count or len({row["filename"] for row in rows}) != count:
            raise PolicyError("Changed-file inventory changed or is incomplete.")
        return rows

    def issue(self, number: int) -> dict[str, Any] | None:
        return self.request(f"/repos/{self.repo}/issues/{number}", missing=True)

    def content(self, pr: dict[str, Any], path: str, side: str) -> str | None:
        ref = pr[side]["sha"]
        source = pr[side]["repo"]["full_name"]
        if not SHA.fullmatch(ref) or not REPOSITORY.fullmatch(source):
            raise PolicyError("Unexpected immutable content location.")
        target = urllib.parse.quote(path, safe="/")
        data = self.request(f"/repos/{source}/contents/{target}?ref={ref}", missing=True)
        if data is None:
            return None
        if not isinstance(data, dict) or data.get("encoding") != "base64":
            raise PolicyError("Required file content is unavailable or too large.")
        return base64.b64decode(data["content"]).decode("utf-8")

    def status(self, sha: str, state: str, description: str, url: str) -> None:
        if not SHA.fullmatch(sha) or state not in {"pending", "success", "failure"}:
            raise PolicyError("Invalid PR-head status destination.")
        result = self.request(f"/repos/{self.repo}/statuses/{sha}",
                              {"state": state, "context": CONTEXT, "description": description, "target_url": url})
        if not isinstance(result, dict) or result.get("context") != CONTEXT or result.get("state") != state:
            raise PolicyError("GitHub did not confirm the expected status context and state.")


def run(api: API, event: dict[str, Any], url: str) -> int:
    number = event["number"]
    original = event["pull_request"]
    if type(number) is not int or number < 1:
        raise PolicyError("Invalid pull request number.")
    head = original["head"]["sha"]
    if (not SHA.fullmatch(head) or original["base"]["ref"] != "beta"
            or original["base"]["repo"]["full_name"].lower() != api.repo.lower()):
        raise PolicyError("Expected a beta pull request with a full head SHA.")
    try:
        pr = api.pr(number)
        if pr["base"]["repo"]["full_name"].lower() != api.repo.lower():
            raise PolicyError("Unexpected PR base repository.")
        if pr["base"]["ref"] != "beta" or pr["state"] != "open":
            print("R404: PR no longer targets open beta; no status published.")
            return 0
        head = pr["head"]["sha"]
        if pr["base"]["sha"] != original["base"]["sha"]:
            raise PolicyError("Trusted workflow base changed; validate on a fresh PR event.")
        api.status(head, "pending", "Checking current R404 metadata and changed files", url)
        saved = fingerprint(pr)
        cache: dict[tuple[str, str], str | None] = {}

        def read(path: str, side: str) -> str | None:
            key = path, side
            if key not in cache:
                cache[key] = api.content(pr, path, side)
            return cache[key]

        errors, snapshots = check_pr(pr, api.files(pr), api.repo, api.issue, read)
        if fingerprint(api.pr(number)) != saved:
            raise PolicyError("PR head or metadata changed during validation; run against the current PR.")
        for issue_number, snapshot in snapshots.items():
            current = api.issue(issue_number)
            if current is None or issue_fingerprint(current) != snapshot:
                raise PolicyError("Linked issue metadata changed during validation; rerun the policy check.")
        if fingerprint(api.pr(number)) != saved:
            raise PolicyError("PR head or metadata changed before status publication.")
        for error in errors:
            # Paths and labels are untrusted; escape all control characters.
            print("R404: " + json.dumps(error, ensure_ascii=True))
        api.status(head, "failure" if errors else "success",
                   "R404 policy needs corrections (see log)" if errors else "R404 metadata and changelog verified", url)
        return int(bool(errors))
    except (PolicyError, KeyError, TypeError, ValueError, UnicodeError) as error:
        # Never publish success if API state is unverified. Do not print raw API
        # bodies, credentials or attacker-controlled exception strings.
        message = str(error) if isinstance(error, PolicyError) else "Invalid or incomplete GitHub API data."
        print("R404: " + message)
        try:
            api.status(head, "failure", "R404 policy could not verify PR (see log)", url)
        except (PolicyError, KeyError, TypeError, ValueError):
            print("R404: Could not publish failure status; workflow failed closed.")
        return 1


def main() -> int:
    repo = os.environ["GITHUB_REPOSITORY"]
    with open(os.environ["GITHUB_EVENT_PATH"], encoding="utf-8") as handle:
        event = json.load(handle)
    run_id = os.environ["GITHUB_RUN_ID"]
    if not run_id.isdecimal():
        raise PolicyError("Invalid workflow run identity.")
    url = f"https://github.com/{repo}/actions/runs/{run_id}"
    api = API(os.environ["GITHUB_API_URL"], os.environ["GH_TOKEN"], repo)
    if os.environ.get("GITHUB_EVENT_NAME") == "workflow_dispatch":
        number = event.get("inputs", {}).get("pr_number", "")
        if os.environ.get("GITHUB_REF") != "refs/heads/beta" or not re.fullmatch(r"[1-9]\d{0,8}", number):
            raise PolicyError("Manual dispatch requires beta and a numeric PR number.")
        pr = api.pr(int(number))
        # The selected beta commit is the trusted validator, not a PR head.
        pr["base"]["sha"] = os.environ["GITHUB_SHA"]
        event = {"number": int(number), "pull_request": pr}
    return run(api, event, url)

if __name__ == "__main__":
    sys.exit(main())

