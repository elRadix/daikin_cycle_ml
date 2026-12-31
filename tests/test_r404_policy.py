"""R404 policy: deterministic, API-free tests of the trusted workflow entry point."""
from __future__ import annotations

import copy
import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from scripts import check_r404 as policy, r404_release as release

REPO = "example/dcm"
HEAD = "a" * 40
BASE = "b" * 40
URL = "https://github.com/example/dcm/actions/runs/123"
CORE_OLD = "# Changelog\n\n## [Unreleased]\n\n### Fixed\n\n- Prior work.\n\n## [1.0.0]\n\n- History.\n"
CORE_NEW = CORE_OLD.replace("- Prior work.", "- New fix.\n- Prior work.")
NATIVE_OLD = "# Native changelog\n\n## [1.0.0] - Unreleased\n\n### Fixed\n\n- Prior.\n"
NATIVE_NEW = NATIVE_OLD.replace("## [1.0.0]", "## [1.0.1] - Unreleased\n\n### Fixed\n\n- Fixed.\n\n## [1.0.0]")
PRODUCT = "custom_components/daikin_cycle_ml/example.py"


def body(headings, related="Part of #42"):
    values = {heading: "Concrete evidence." for heading in headings}
    if headings == policy.PR_HEADINGS:
        values[headings[1]] = (
            "| Problem | Cause | Solution | Expected result |\n"
            "| --- | --- | --- | --- |\n"
            "| Broken | Cause | Fix | Works |"
        )
    values[headings[-1]] = related
    return "\n\n".join(f"## {heading}\n\n{values[heading]}" for heading in headings)


def linked(*, managed=True):
    return {"number": 42, "title": "[Bug][Beta] Example", "body": body(policy.ISSUE_HEADINGS),
            "author_association": "OWNER" if managed else "NONE",
            "labels": [{"name": "bug"}, {"name": "priority:p2"}]}


def file(path, status="modified", previous=None):
    row = {"filename": path, "status": status}
    if previous:
        row["previous_filename"] = previous
    return row


class FakeAPI:
    repo = REPO

    def __init__(self):
        self.row = {"number": 7, "state": "open", "title": "[Bug][Beta] Fix",
                    "body": body(policy.PR_HEADINGS),
                    "head": {"sha": HEAD, "repo": {"full_name": REPO}},
                    "base": {"sha": BASE, "ref": "beta", "repo": {"full_name": REPO}},
                    "labels": [{"name": "bug"}, {"name": "priority:p2"}], "changed_files": 2}
        self.inventory = [file(PRODUCT), file("CHANGELOG.md")]
        self.contents = {("CHANGELOG.md", "base"): CORE_OLD, ("CHANGELOG.md", "head"): CORE_NEW}
        self.issues = {42: linked()}
        self.statuses = []
        self.pr_reads = 0
        self.issue_reads = 0
        self.change_pr = None
        self.change_issue = None
        self.fail_pr = False

    def pr(self, number):
        assert number == 7
        self.pr_reads += 1
        if self.fail_pr:
            raise policy.PolicyError("GitHub API request failed.")
        row = copy.deepcopy(self.row)
        if self.change_pr and self.pr_reads >= 2:
            self.change_pr(row)
        return row

    def files(self, pr):
        return self.inventory

    def content(self, pr, path, side):
        return self.contents.get((path, side))

    def issue(self, number):
        self.issue_reads += 1
        result = copy.deepcopy(self.issues.get(number))
        if self.change_issue and self.issue_reads >= 2 and result:
            self.change_issue(result)
        return result

    def status(self, sha, state, description, url):
        self.statuses.append((sha, state, description, url))

    def event(self):
        return {"number": 7, "pull_request": copy.deepcopy(self.row)}

    def check(self):
        return policy.run(self, self.event(), URL)

    def set_files(self, *rows):
        self.inventory = list(rows)
        self.row["changed_files"] = len(rows)

    def native_card(self, name):
        version_file = policy.FRONTEND + name + ".js"
        changelog = policy.CARD_ROOT + name + "/CHANGELOG.md"
        readme = policy.CARD_ROOT + name + "/README.md"
        self.inventory.extend([file(version_file), file(changelog), file(readme)])
        self.contents.update({
            (version_file, "base"): 'const CARD_VERSION = "1.0.0";',
            (version_file, "head"): 'const CARD_VERSION = "1.0.1";',
            (changelog, "base"): NATIVE_OLD, (changelog, "head"): NATIVE_NEW,
            (readme, "base"): "Prior description", (readme, "head"): "New description",
        })
        self.row["changed_files"] = len(self.inventory)


class TestR404Policy(unittest.TestCase):
    def assert_status(self, api, expected):
        self.assertEqual([(h, s) for h, s, _, _ in api.statuses], [(HEAD, s) for s in expected])

    def test_valid_pr_main_entrypoint(self):
        api = FakeAPI()
        with tempfile.TemporaryDirectory() as temp:
            event = Path(temp) / "event.json"
            event.write_text(json.dumps(api.event()), encoding="utf-8")
            env = {"GITHUB_REPOSITORY": REPO, "GITHUB_EVENT_PATH": str(event),
                   "GITHUB_RUN_ID": "123", "GITHUB_API_URL": "https://api.github.com", "GH_TOKEN": "fixture"}
            with patch.dict(os.environ, env), patch.object(policy, "API", return_value=api):
                self.assertEqual(policy.main(), 0)
        self.assert_status(api, ["pending", "success"])
        self.assertEqual(api.statuses[-1][3], URL)

    def test_missing_core_changelog(self):
        api = FakeAPI()
        api.set_files(file(PRODUCT))
        self.assertEqual(api.check(), 1)
        self.assert_status(api, ["pending", "failure"])

    def test_history_rewrite_and_empty_changelog_entry(self):
        for state in (CORE_OLD.replace("History.", "Altered."), CORE_OLD.replace("### Fixed", "### Fixed\n"),
                      CORE_NEW.replace("Prior work.", "Changed existing.")):
            with self.subTest(state=state):
                api = FakeAPI()
                api.contents[("CHANGELOG.md", "head")] = state
                self.assertEqual(api.check(), 1)

    def test_wrong_headings_order_and_hidden_heading(self):
        examples = [
            body(policy.PR_HEADINGS[::-1]),
            body(policy.PR_HEADINGS).replace("## 🎯 Goal", "## Goal"),
            body(policy.PR_HEADINGS).replace("## 🎯 Goal", "<!-- ## 🎯 Goal -->"),
            body(policy.PR_HEADINGS).replace("## 🎯 Goal\n\nConcrete evidence.", "\x60\x60\x60\n## 🎯 Goal\n\x60\x60\x60"),
            body(policy.PR_HEADINGS).replace("## 🎯 Goal\n\nConcrete evidence.", "## 🎯 Goal\n<!-- placeholder -->"),
        ]
        for description in examples:
            with self.subTest(description=description[:30]):
                api = FakeAPI()
                api.row["body"] = description
                self.assertEqual(api.check(), 1)

    def test_wrong_table_or_empty_row(self):
        for text in ("| Problem | Solution | Cause | Expected result |",
                     "| Problem | Cause | Solution | Expected result |"):
            api = FakeAPI()
            api.row["body"] = body(policy.PR_HEADINGS).replace(
                "| Problem | Cause | Solution | Expected result |", text).replace("| Broken | Cause | Fix | Works |", "| | | | |")
            self.assertEqual(api.check(), 1)

    def test_wrong_label_and_metadata_recovery_same_head(self):
        api = FakeAPI()
        api.row["labels"] = [{"name": "enhancement"}]
        self.assertEqual(api.check(), 1)
        api.row["labels"] = [{"name": "bug"}, {"name": "priority:p2"}]
        api.pr_reads = api.issue_reads = 0
        self.assertEqual(api.check(), 0)
        self.assert_status(api, ["pending", "failure", "pending", "success"])

    def test_multiple_priorities_and_unknown_priority(self):
        for extra in ("priority:p1", "priority:p9", "enhancement"):
            api = FakeAPI()
            api.row["labels"].append({"name": extra})
            self.assertEqual(api.check(), 1)

    def test_docs_ci_and_test_only_changes_do_not_require_changelog(self):
        for changed in ("README.md", ".github/workflows/ci.yml", "scripts/check_r404.py",
                        "tests/test_r404_policy.py", "dashboard/cards/daikin-planner-card/README.md"):
            api = FakeAPI()
            api.set_files(file(changed))
            self.assertEqual(api.check(), 0, changed)

    def test_version_only_manifest_is_metadata_not_dependency_change(self):
        api = FakeAPI()
        path = "custom_components/daikin_cycle_ml/manifest.json"
        api.set_files(file(path))
        api.contents[(path, "base")] = '{"version":"1","requirements":["a"]}'
        api.contents[(path, "head")] = '{"version":"2","requirements":["a"]}'
        self.assertEqual(api.check(), 0)
        api.contents[(path, "head")] = '{"version":"2","requirements":["b"]}'
        api.pr_reads = api.issue_reads = 0
        self.assertEqual(api.check(), 1)

    def test_native_helper_needs_matching_card_changelog_readme_and_version(self):
        api = FakeAPI()
        api.set_files(file(policy.FRONTEND + "dcm-planner-water.js"), file("CHANGELOG.md"))
        self.assertEqual(api.check(), 1)
        api.native_card("daikin-planner-card")
        api.pr_reads = api.issue_reads = 0
        self.assertEqual(api.check(), 0)
        version = policy.FRONTEND + "daikin-planner-card.js"
        api.contents[(version, "head")] = 'const CARD_VERSION = "1.0.0";'
        api.pr_reads = api.issue_reads = 0
        self.assertEqual(api.check(), 1)

    def test_card_readme_real_change_and_matching_version(self):
        api = FakeAPI()
        api.native_card("daikin-efficiency-card")
        readme = policy.CARD_ROOT + "daikin-efficiency-card/README.md"
        api.contents[(readme, "head")] = "Prior description\n"
        self.assertEqual(api.check(), 1)
        api.contents[(readme, "head")] = "Updated description"
        self.assertEqual(api.check(), 0)
        changelog = policy.CARD_ROOT + "daikin-efficiency-card/CHANGELOG.md"
        api.contents[(changelog, "head")] = NATIVE_NEW.replace("1.0.1", "1.0.2")
        self.assertEqual(api.check(), 1)

    def test_shared_source_requires_all_affected_card_docs(self):
        api = FakeAPI()
        api.set_files(file(policy.FRONTEND + "dcm-setup.js"), file("CHANGELOG.md"))
        api.native_card("daikin-planner-card")
        self.assertEqual(api.check(), 1)
        for card in sorted(policy.NATIVE - {"planner"}):
            api.native_card(f"daikin-{card}-card")
        self.assertEqual(api.check(), 0)
        self.assertEqual(policy.card_owners(policy.FRONTEND + "dcm-defrost-learning.js"),
                         {"daikin-daily-summary-card", "daikin-efficiency-card", "daikin-planner-card"})
        self.assertEqual(policy.card_owners("tools/card_common.js"), policy.YAML_CARDS)

    def test_yaml_card_and_rename_previous_product_path(self):
        api = FakeAPI()
        path = policy.CARD_ROOT + "cop-energy/cop-energy.yaml"
        api.set_files(file(path), file("CHANGELOG.md"))
        self.assertEqual(api.check(), 1)
        changelog = policy.CARD_ROOT + "cop-energy/CHANGELOG.md"
        readme = policy.CARD_ROOT + "cop-energy/README.md"
        api.set_files(file(path), file("CHANGELOG.md"), file(changelog), file(readme))
        api.contents.update({(changelog, "base"): CORE_OLD, (changelog, "head"): CORE_NEW,
                             (readme, "base"): "Prior", (readme, "head"): "New"})
        self.assertEqual(api.check(), 0)
        api.set_files(file("docs/renamed.md", "renamed", PRODUCT))
        self.assertEqual(api.check(), 1)
        api.set_files(file(PRODUCT, "removed"))
        self.assertEqual(api.check(), 1)

    def test_public_issue_form_is_accepted_but_not_auto_closed(self):
        api = FakeAPI()
        api.issues[42] = linked(managed=False)
        api.issues[42]["body"] = "## Reporter details\nOrdinary public bug form."
        self.assertEqual(api.check(), 0)
        api.row["body"] = body(policy.PR_HEADINGS, "Fixes #42")
        self.assertEqual(api.check(), 1)

    def test_managed_issue_r404_and_label_correction(self):
        api = FakeAPI()
        api.issues[42]["body"] = policy.MANAGED + "\nWrong headings."
        self.assertEqual(api.check(), 1)
        api.issues[42]["body"] = policy.MANAGED + "\n" + body(policy.ISSUE_HEADINGS)
        api.issues[42]["labels"] = [{"name": "bug"}]
        self.assertEqual(api.check(), 1)
        api.issues[42]["labels"].append({"name": "priority:p2"})
        self.assertEqual(api.check(), 0)

    def test_missing_link_unknown_issue_and_pr_reference(self):
        for related in ("No issue.", "other/repo#42", "Part of #99"):
            api = FakeAPI()
            api.row["body"] = body(policy.PR_HEADINGS, related)
            self.assertEqual(api.check(), 1)
        api = FakeAPI()
        api.issues[42]["pull_request"] = {}
        self.assertEqual(api.check(), 1)
        api.issues[42].pop("pull_request")
        api.row["body"] = body(policy.PR_HEADINGS, "https://github.com/example/dcm/issues/42")
        self.assertEqual(api.check(), 0)

    def test_stale_head_or_metadata_never_success(self):
        for mutate in (lambda row: row["head"].update(sha="c" * 40),
                       lambda row: row.update(body="Edited body")):
            api = FakeAPI()
            api.change_pr = mutate
            self.assertEqual(api.check(), 1)
            self.assert_status(api, ["pending", "failure"])

    def test_linked_issue_edit_during_validation(self):
        api = FakeAPI()
        api.change_issue = lambda issue: issue.update(body="Edited")
        self.assertEqual(api.check(), 1)
        self.assert_status(api, ["pending", "failure"])

    def test_api_unavailable_fails_closed(self):
        api = FakeAPI()
        api.fail_pr = True
        self.assertEqual(api.check(), 1)
        self.assert_status(api, ["failure"])

    def test_api_pagination_incomplete_and_exact_status_payload(self):
        api = policy.API("https://api.github.com", "fixture", REPO)
        rows = [file(f"test/{i}") for i in range(101)]
        with patch.object(api, "request", side_effect=[rows[:100], rows[100:]]) as request:
            self.assertEqual(len(api.files({"changed_files": 101, "number": 7})), 101)
            self.assertEqual(request.call_count, 2)
        with patch.object(api, "request", side_effect=[rows[:100], []]):
            with self.assertRaises(policy.PolicyError):
                api.files({"changed_files": 101, "number": 7})
        with patch.object(api, "request", return_value={"state": "success", "context": policy.CONTEXT}) as request:
            api.status(HEAD, "success", "verified", URL)
            path, data = request.call_args.args
            self.assertEqual(path, f"/repos/{REPO}/statuses/{HEAD}")
            self.assertEqual(data["context"], policy.CONTEXT)
        with patch.object(api, "request", return_value={"state": "failure", "context": "wrong"}):
            with self.assertRaises(policy.PolicyError):
                api.status(HEAD, "success", "verified", URL)


    def test_trusted_base_change_does_not_publish_success(self):
        api = FakeAPI()
        original = api.event()
        api.row["base"]["sha"] = "c" * 40
        self.assertEqual(policy.run(api, original, URL), 1)
        self.assert_status(api, ["failure"])

    def test_last_metadata_read_catches_race_after_issue_read(self):
        api = FakeAPI()
        get = api.pr
        def late_change(number):
            row = get(number)
            if api.pr_reads >= 3:
                row["labels"] = []
            return row
        api.pr = late_change
        self.assertEqual(api.check(), 1)
        self.assert_status(api, ["pending", "failure"])

    def test_new_native_card_owner_and_registration_scope(self):
        self.assertEqual(policy.card_owners(policy.FRONTEND + "daikin-new-card.js"), {"daikin-new-card"})
        self.assertEqual(policy.card_owners(policy.FRONTEND + "__init__.py"), set())
        self.assertTrue(policy.product_path(policy.FRONTEND + "__init__.py"))

    def test_api_content_exact_fork_sha_and_no_redirect(self):
        api = policy.API("https://api.github.com", "fixture", REPO)
        pr = FakeAPI().row
        pr["head"]["repo"]["full_name"] = "fork/dcm"
        with patch.object(api, "request", return_value={"encoding": "base64", "content": "YWJj"}) as request:
            self.assertEqual(api.content(pr, "file with space.py", "head"), "abc")
            self.assertEqual(request.call_args.args[0], f"/repos/fork/dcm/contents/file%20with%20space.py?ref={HEAD}")
        self.assertIsNone(policy.NoRedirect().redirect_request(None, None, 302, "", {}, "https://other.invalid"))
        pr["head"]["sha"] = "untrusted/branch"
        with self.assertRaises(policy.PolicyError):
            api.content(pr, "file.py", "head")

    def test_workflow_uses_only_trusted_beta_and_is_independent_of_heavy_ci(self):
        workflow = (Path(__file__).resolve().parents[1] / ".github/workflows/r404-policy.yml").read_text()
        self.assertIn("pull_request_target:", workflow)
        self.assertIn("branches: [beta]", workflow)
        self.assertIn("edited, labeled, unlabeled", workflow)
        self.assertIn("ref: ${{ github.event.pull_request.base.sha || github.sha }}", workflow)
        self.assertIn("workflow_dispatch:", workflow)
        self.assertIn("github.ref == 'refs/heads/beta'", workflow)
        self.assertIn("persist-credentials: false", workflow)
        self.assertIn("scripts/check_r404.py", workflow)
        self.assertIn("scripts/r404_release.py", workflow)
        self.assertIn("python3 -m scripts.check_r404", workflow)
        self.assertIn("statuses: write", workflow)
        self.assertNotIn("contents: write", workflow)
        self.assertNotIn("pull-requests: write", workflow)
        self.assertNotIn("github.event.pull_request.head.sha", workflow)
        self.assertNotIn("pytest", workflow)
        self.assertNotIn("github.event.pull_request.body", workflow)


    def test_new_maintainer_issue_without_prefix_cannot_bypass(self):
        api = FakeAPI()
        issue = api.issues[42]
        issue.update(title="Unstructured maintainer issue", body="Wrong headings.",
                     created_at="2026-12-26T00:00:00Z")
        self.assertEqual(api.check(), 1)
        issue["created_at"] = "2026-12-25T23:59:59Z"
        self.assertEqual(api.check(), 0)  # legacy without a managed marker/prefix
        issue["body"] = policy.MANAGED + "\nWrong headings."
        self.assertEqual(api.check(), 1)  # explicit managed marker retained
        issue.update(author_association="NONE", created_at="2026-12-31T12:00:00Z")
        self.assertEqual(api.check(), 0)  # ordinary public reports stay compatible
        issue.update(author_association="OWNER", created_at="2026-12-31T12:00:00Z",
                     body=body(policy.ISSUE_HEADINGS))
        self.assertEqual(api.check(), 0)

    def release_api(self):
        api = FakeAPI()
        api.row.update(title="chore: release v2.0.0-beta.19", labels=[{"name": "chore"}, {"name": "priority:p2"}])
        api.set_files(*(file(path) for path in sorted(release.RELEASE_FILES)))
        old, new = "2.0.0-beta.18", "2.0.0-beta.19"
        values = {
            release.CONST: 'VERSION = "' + old + '"\nOTHER = 1\n',
            release.MANIFEST: '{\n  "version": "' + old + '",\n  "requirements": ["a"]\n}\n',
            release.PYPROJECT: '[project]\nversion = "' + old + '"\nrequires-python = ">=3.12"\n',
            release.README: 'Badge https://img.shields.io/badge/version-2.0.0--beta.18-orange.svg\nTests https://img.shields.io/badge/tests-100-brightgreen.svg\n',
        }
        for path, text in values.items():
            api.contents[(path, "base")] = text
            api.contents[(path, "head")] = text.replace(old, new).replace("2.0.0--beta.18", "2.0.0--beta.19").replace("tests-100-", "tests-101-")
        api.contents[(release.CHANGELOG, "base")] = CORE_OLD
        next_changelog = CORE_OLD.replace("## [Unreleased]\n", "## [Unreleased]\n\n## [2.0.0-beta.19] - 2027-01-01\n", 1)
        api.contents[(release.CHANGELOG, "head")] = next_changelog
        for side, version in (("base", old), ("head", new)):
            api.contents[(release.FORM, side)] = ("form\n" + release.BEGIN + f'        - "{version} (latest)"\n'
                + '        - "1.0.0"\n' + f'        - "{release.OLDER}"\n' + release.END + "footer\n")
        return api

    def test_strict_release_version_only_and_tests_notes(self):
        api = self.release_api()
        self.assertEqual(api.check(), 0)
        api.contents[(release.CHANGELOG, "head")] = api.contents[(release.CHANGELOG, "head")].replace(
            "## [1.0.0]", "### Tests\n\n- Added regression coverage.\n\n## [1.0.0]")
        self.assertEqual(api.check(), 0)

    def test_release_cannot_bypass_mixed_or_rewritten_content(self):
        api = self.release_api()
        api.inventory.append(file(PRODUCT))
        self.assertEqual(api.check(), 1)
        for path, before, after in (
            (release.CONST, "OTHER = 1", "OTHER = 2"),
            (release.MANIFEST, '["a"]', '["b"]'),
            (release.PYPROJECT, ">=3.12", ">=3.14"),
            (release.PYPROJECT, "beta.19", "beta.20"),
            (release.README, "Badge", "Rewritten badge prose"),
            (release.FORM, "footer", "Changed public form"),
            (release.CHANGELOG, "History.", "Altered history."),
            (release.CHANGELOG, "Prior work.", "Rewritten prior note."),
            (release.CHANGELOG, "2027-01-01", "2027-99-99"),
        ):
            with self.subTest(path=path, before=before):
                api = self.release_api()
                api.contents[(path, "head")] = api.contents[(path, "head")].replace(before, after)
                self.assertEqual(api.check(), 1)
        api = self.release_api()
        api.row["labels"] = [{"name": "enhancement"}, {"name": "priority:p2"}]
        self.assertEqual(api.check(), 1)

    def test_ordinary_pr_cannot_rewrite_or_release_core_changelog(self):
        api = self.release_api()
        api.row["title"] = "[Bug][Beta] Ordinary fix"
        api.row["labels"] = [{"name": "bug"}, {"name": "priority:p2"}]
        self.assertEqual(api.check(), 1)
        api.set_files(file("CHANGELOG.md"))
        self.assertEqual(api.check(), 1)  # even docs-only cannot rewrite history

    def test_release_version_order(self):
        self.assertLess(release.version_key("2.0.0-beta.18"), release.version_key("2.0.0-beta.19"))
        self.assertLess(release.version_key("2.0.0-beta.19"), release.version_key("2.0.0-rc.1"))
        self.assertLess(release.version_key("2.0.0-rc.1"), release.version_key("2.0.0"))


    def test_only_verified_release_may_link_previously_merged_pr(self):
        api = self.release_api()
        api.issues[42]["pull_request"] = {"merged_at": "2026-12-30T12:00:00Z"}
        api.row["body"] = body(policy.PR_HEADINGS, "https://github.com/example/dcm/pull/42")
        self.assertEqual(api.check(), 0)
        api.issues[42]["pull_request"]["merged_at"] = None
        self.assertEqual(api.check(), 1)
        api.issues[42]["pull_request"]["merged_at"] = "2026-12-30T12:00:00Z"
        api.inventory.append(file(PRODUCT))
        self.assertEqual(api.check(), 1)
        api = FakeAPI()
        api.issues[42]["pull_request"] = {"merged_at": "2026-12-30T12:00:00Z"}
        self.assertEqual(api.check(), 1)


    def test_manual_dispatch_uses_current_beta_and_exact_pr_head(self):
        api = FakeAPI()
        with tempfile.TemporaryDirectory() as temp:
            event = Path(temp) / "event.json"
            event.write_text(json.dumps({"inputs": {"pr_number": "7"}}), encoding="utf-8")
            env = {"GITHUB_REPOSITORY": REPO, "GITHUB_EVENT_PATH": str(event),
                   "GITHUB_EVENT_NAME": "workflow_dispatch", "GITHUB_REF": "refs/heads/beta",
                   "GITHUB_SHA": BASE, "GITHUB_RUN_ID": "123", "GITHUB_API_URL": "https://api.github.com",
                   "GH_TOKEN": "fixture"}
            with patch.dict(os.environ, env), patch.object(policy, "API", return_value=api):
                self.assertEqual(policy.main(), 0)
        self.assert_status(api, ["pending", "success"])

    def test_manual_dispatch_rejects_nonbeta_invalid_number_and_stale_base(self):
        for branch, number in (("refs/heads/main", "7"), ("refs/heads/beta", "7;echo nope")):
            api = FakeAPI()
            with tempfile.TemporaryDirectory() as temp:
                event = Path(temp) / "event.json"
                event.write_text(json.dumps({"inputs": {"pr_number": number}}), encoding="utf-8")
                env = {"GITHUB_REPOSITORY": REPO, "GITHUB_EVENT_PATH": str(event),
                       "GITHUB_EVENT_NAME": "workflow_dispatch", "GITHUB_REF": branch,
                       "GITHUB_SHA": BASE, "GITHUB_RUN_ID": "123", "GITHUB_API_URL": "https://api.github.com",
                       "GH_TOKEN": "fixture"}
                with patch.dict(os.environ, env), patch.object(policy, "API", return_value=api):
                    with self.assertRaises(policy.PolicyError):
                        policy.main()
                self.assertEqual(api.pr_reads, 0)
                self.assertEqual(api.statuses, [])
        api = FakeAPI()
        with tempfile.TemporaryDirectory() as temp:
            event = Path(temp) / "event.json"
            event.write_text(json.dumps({"inputs": {"pr_number": "7"}}), encoding="utf-8")
            env = {"GITHUB_REPOSITORY": REPO, "GITHUB_EVENT_PATH": str(event),
                   "GITHUB_EVENT_NAME": "workflow_dispatch", "GITHUB_REF": "refs/heads/beta",
                   "GITHUB_SHA": "c" * 40, "GITHUB_RUN_ID": "123", "GITHUB_API_URL": "https://api.github.com",
                   "GH_TOKEN": "fixture"}
            with patch.dict(os.environ, env), patch.object(policy, "API", return_value=api):
                self.assertEqual(policy.main(), 1)
        self.assert_status(api, ["failure"])


if __name__ == "__main__":
    unittest.main()

