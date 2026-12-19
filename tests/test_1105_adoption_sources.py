"""#1105 Adoption Observatory: sources, validation and the HTTP client."""
from __future__ import annotations

import email.message
import io
import json
import urllib.error
import urllib.parse
from pathlib import Path

import pytest

from analytics import DOMAIN, USER_AGENT, github_source, ha_source, versions
from analytics.http import MAX_PAGES, Client, FetchError, next_link

ROOT = Path(__file__).resolve().parent.parent
COHORT = json.loads((ROOT / "analytics" / "cohort.json").read_text())["domains"]
API = "https://api.github.com"
REPO = "elRadix/daikin_cycle_ml"
OPEN_Q = f"{API}/search/issues?q={urllib.parse.quote(f'repo:{REPO} is:issue is:open')}&per_page=1"
CLOSED_Q = f"{API}/search/issues?q={urllib.parse.quote(f'repo:{REPO} is:issue is:closed')}&per_page=1"


class FakeResp:
    def __init__(self, data, headers=None, status=200, raw=None):
        self.body = raw if raw is not None else json.dumps(data).encode()
        msg = email.message.Message()
        for k, v in (headers or {}).items():
            msg[k] = v
        self.headers = msg
        self.status = status

    def read(self):
        return self.body

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False


def http_error(url, code, headers=None):
    msg = email.message.Message()
    for k, v in (headers or {}).items():
        msg[k] = v
    return urllib.error.HTTPError(url, code, "x", msg, io.BytesIO(b""))


class Router:
    """url -> list of responses/exceptions, consumed in order (last one repeats)."""

    def __init__(self, routes):
        self.routes = {k: v if isinstance(v, list) else [v] for k, v in routes.items()}
        self.requests = []

    def __call__(self, request, timeout):
        self.requests.append(request)
        queue = self.routes.get(request.full_url)
        if queue is None:
            raise http_error(request.full_url, 404)
        item = queue.pop(0) if len(queue) > 1 else queue[0]
        if isinstance(item, BaseException):
            raise item
        return item


def client(routes, token=None):
    router = Router(routes)
    return Client(token=token, opener=router, sleep=lambda s: None), router


def ha_payload(**extra):
    data = {DOMAIN: {"total": 40, "versions": {"1.40.3": 23, "1.40.1": 7, "1.40.4": 4, "1.40.2": 3,
                                                "2.0.0-beta.3": 2, "1.38.0": 1}},
            "daikin_onecta": {"total": 8454, "versions": {"4.0": 8454}},
            "daikin": {"total": 24, "versions": {"1": 24}},
            "my_daikin_thing": {"total": 3, "versions": {"0.1": 3}},
            "unrelated": {"total": 9, "versions": {"1": 9}}}
    data.update(extra)
    return data


def gh_routes(**over):
    routes = {
        f"{API}/repos/{REPO}": FakeResp({"stargazers_count": 27, "forks_count": 3, "subscribers_count": 4}),
        OPEN_Q: FakeResp({"total_count": 64}),
        CLOSED_Q: FakeResp({"total_count": 404}),
        f"{API}/repos/{REPO}/contributors?per_page=100&anon=0": FakeResp(
            [{"login": "a", "type": "User"}, {"login": "dependabot[bot]", "type": "User"},
             {"login": "b", "type": "Bot"}]),
        f"{API}/repos/{REPO}/releases?per_page=100": FakeResp([
            {"id": 1, "tag_name": "v1.41.0", "published_at": "2026-12-15T10:00:00Z", "prerelease": False,
             "assets": [{"id": 11, "name": "dcm.zip", "download_count": 5}, {"id": "x", "download_count": 1}]},
            {"id": 2, "tag_name": "v2.0.0-beta.4", "published_at": "2026-12-15T11:00:00Z", "prerelease": True,
             "assets": []},
            {"id": 3, "tag_name": "v9", "draft": True, "published_at": None},
        ]),
    }
    routes.update(over)
    return routes


def test_baseline_matches_the_verified_issue_figures():
    base = json.loads((ROOT / "analytics" / "baseline" / "2026-12-15.json").read_text())
    assert base["provenance"] == "manual" and base["retrieved_utc"] is None
    dom = base["ha"]["domain"]
    assert dom["total"] == 40 == sum(dom["versions"].values())
    assert base["ha"]["cohort"]["daikin_onecta"] == 8454 and len(base["ha"]["cohort"]) == 17
    assert sorted(base["ha"]["cohort"]) == sorted(COHORT)


def test_every_baseline_is_a_consistent_manual_observation():
    files = sorted((ROOT / "analytics" / "baseline").glob("*.json"))
    assert [f.stem for f in files] == ["2026-12-15", "2026-12-17", "2026-12-18"]
    for path in files:
        base = json.loads(path.read_text())
        assert base["provenance"] == "manual" and base["date"] == path.stem and base["schema"] == 1
        assert base["retrieved_utc"] is None or base["retrieved_utc"].startswith(base["date"])
        assert not ha_source.validate_entry(base["ha"]["domain"])
        assert sorted(base["ha"]["cohort"]) == sorted(COHORT)
        assert base["ha"]["cohort"][DOMAIN] == base["ha"]["domain"]["total"]
    c = json.loads(files[-1].read_text())["ha"]
    assert c["domain"]["versions"]["1.41.0"] == 30 and c["cohort"]["daikin_onecta"] == 8537


@pytest.mark.parametrize(("version", "chan"), [
    ("1.40.3", "stable"), ("2.0.0-beta.3", "prerelease"), ("2.0.0b1", "prerelease"),
    ("2.0.0rc1", "prerelease"), ("abc", "unknown"), ("", "unknown")])
def test_version_channel(version, chan):
    assert versions.channel(version) == chan


def test_version_order_and_safety():
    keys = ["2.0.0", "2.0.0-beta.3", "1.40.10", "1.40.9", "junk"]
    assert sorted(keys, key=versions.sort_key) == ["junk", "1.40.9", "1.40.10", "2.0.0-beta.3", "2.0.0"]
    assert versions.safe("<script>") == "<invalid>" and versions.safe(3) == "<invalid>"
    assert versions.from_tag("v1.41.0") == "1.41.0" and versions.from_tag("1.0") == "1.0"


def test_ha_extract_cohort_missing_and_discovery():
    out = ha_source.extract(ha_payload(), COHORT)
    assert out["status"] == "ok" and out["domain"]["total"] == 40
    assert out["cohort"] == {"daikin_onecta": 8454, "daikin": 24, DOMAIN: 40}
    assert "daikin_br" in out["cohort_missing"] and DOMAIN not in out["cohort_missing"]
    assert out["discovered"] == {"my_daikin_thing": 3}


@pytest.mark.parametrize(("entry", "problem"), [
    ({"total": 41, "versions": {"1": 40}}, "versions_do_not_sum_to_total"),
    ({"total": True, "versions": {}}, "total_not_count"),
    ({"total": 1, "versions": {"1": -1}}, "version_count_not_count"),
    ({"total": 1, "versions": []}, "versions_not_object"),
    ([], "entry_not_object")])
def test_ha_quarantines_an_inconsistent_entry(entry, problem):
    out = ha_source.extract(ha_payload(**{DOMAIN: entry}), COHORT)
    assert out["status"] == "quarantined" and problem in out["problems"] and "domain" not in out


def test_ha_missing_domain_and_malformed_payload():
    data = ha_payload()
    del data[DOMAIN]
    assert ha_source.extract(data, COHORT)["status"] == "missing_domain"
    assert ha_source.extract([], COHORT)["status"] == "malformed"
    bad = ha_payload(daikin_br={"total": 5, "versions": {"1": 4}})
    assert "daikin_br" in ha_source.extract(bad, COHORT)["cohort_missing"]


def test_ha_merges_unsafe_version_keys():
    out = ha_source.extract(ha_payload(**{DOMAIN: {"total": 3, "versions": {"<b>": 1, "<i>": 1, "1.0.0": 1}}}), COHORT)
    assert out["domain"]["versions"] == {"<invalid>": 2, "1.0.0": 1}


def test_ha_collect_records_freshness_and_never_raises():
    url = "https://example.test/ci.json"
    c, _ = client({url: FakeResp(ha_payload(), {"ETag": "W/1", "Age": "30", "Set-Cookie": "x"})})
    record, raw = ha_source.collect(c, COHORT, url)
    assert record["status"] == "ok" and record["freshness"] == {"etag": "W/1", "age": "30"}
    assert raw[DOMAIN]["total"] == 40
    c, _ = client({url: http_error(url, 404)})
    record, raw = ha_source.collect(c, COHORT, url)
    assert record == {"status": "error", "error": "http_error", "http_status": 404, "source": url} and raw is None


def test_client_retries_then_succeeds_with_backoff():
    url = "https://example.test/a"
    sleeps = []
    router = Router({url: [http_error(url, 503), urllib.error.URLError("down"), FakeResp({"ok": 1})]})
    c = Client(opener=router, sleep=sleeps.append)
    assert c.get(url).data == {"ok": 1} and sleeps == [2.0, 4.0]


def test_client_gives_up_and_reports_kinds():
    url = "https://example.test/a"
    c, _ = client({url: http_error(url, 502)})
    with pytest.raises(FetchError) as err:
        c.get(url)
    assert err.value.kind == "http_error" and err.value.status == 502
    c, _ = client({url: TimeoutError()})
    with pytest.raises(FetchError, match="unreachable"):
        c.get(url)
    c, _ = client({url: FakeResp(None, raw=b"{not json")})
    with pytest.raises(FetchError, match="malformed_json"):
        c.get(url)
    c, _ = client({url: http_error(url, 403, {"x-ratelimit-remaining": "0"})})
    with pytest.raises(FetchError, match="rate_limited"):
        c.get(url)
    c, router = client({url: http_error(url, 403)})
    with pytest.raises(FetchError, match="http_error"):
        c.get(url)
    assert len(router.requests) == 1  # a plain 403 is not retried
    with pytest.raises(FetchError, match="insecure_url"):
        c.get("http://example.test/a")


def test_token_is_sent_only_to_the_github_api():
    ha = "https://analytics.example.test/x.json"
    c, router = client({ha: FakeResp({}), f"{API}/repos/x": FakeResp({})}, token="secret")
    c.get(ha)
    c.get(f"{API}/repos/x")
    first, second = router.requests
    assert first.get_header("Authorization") is None and first.get_header("User-agent") == USER_AGENT
    assert second.get_header("Authorization") == "Bearer secret"
    assert second.get_header("X-github-api-version") == "2022-11-28"


def test_pagination_follows_link_and_is_bounded():
    page = f"{API}/list?page="
    routes = {page + "1": FakeResp([1, 2], {"Link": f'<{page}2>; rel="next", <{page}3>; rel="last"'}),
              page + "2": FakeResp([3])}
    c, _ = client(routes)
    assert c.get_pages(page + "1") == [1, 2, 3]
    loop = {page + "1": FakeResp([1], {"Link": f'<{page}1>; rel="next"'})}
    c, router = client(loop)
    with pytest.raises(FetchError, match="too_many_pages"):
        c.get_pages(page + "1")
    assert len(router.requests) == MAX_PAGES
    c, _ = client({page + "1": FakeResp({"not": "a list"})})
    with pytest.raises(FetchError, match="malformed_json"):
        c.get_pages(page + "1")
    assert next_link(None) is None and next_link('<a>; rel="prev"') is None


def test_github_collect_counts_releases_and_bots():
    c, _ = client(gh_routes())
    out = github_source.collect(c, REPO)
    assert out["status"] == "ok" and out["errors"] == {} and out["traffic_status"] == "not_configured"
    assert (out["stars"], out["forks"], out["open_issues"], out["closed_issues"]) == (27, 3, 64, 404)
    assert out["contributors"] == {"humans": 1, "bots": 2}
    assert [r["tag"] for r in out["releases"]] == ["v1.41.0", "v2.0.0-beta.4"]
    assert out["releases"][0]["assets"] == [{"id": 11, "name": "dcm.zip", "downloads": 5}]


def test_github_partial_and_error_status():
    c, _ = client(gh_routes(**{OPEN_Q: http_error(OPEN_Q, 422)}))
    out = github_source.collect(c, REPO)
    assert out["status"] == "partial" and out["errors"] == {"open_issues": "http_error"} and out["stars"] == 27
    repo_url = f"{API}/repos/{REPO}"
    c, _ = client({repo_url: http_error(repo_url, 404)})
    out = github_source.collect(c, REPO)
    assert out["status"] == "error" and {"repo", "open_issues", "closed_issues"} <= set(out["errors"])
    c, _ = client(gh_routes(**{repo_url: FakeResp({"stargazers_count": "many"}), OPEN_Q: FakeResp({})}))
    out = github_source.collect(c, REPO)
    assert out["errors"] == {"repo": "malformed_json", "open_issues": "malformed_json"} and out["status"] == "partial"


def test_github_traffic_needs_its_own_client():
    views = f"{API}/repos/{REPO}/traffic/views"
    clones = f"{API}/repos/{REPO}/traffic/clones"
    row = {"timestamp": "2026-12-18T00:00:00Z", "count": 9, "uniques": 4}
    t, router = client({views: FakeResp({"views": [row, {"timestamp": 1, "count": 1, "uniques": 1}]}),
                        clones: FakeResp({"clones": [row]})}, token="traffic")
    c, _ = client(gh_routes())
    out = github_source.collect(c, REPO, t)
    assert out["traffic_status"] == "ok"
    assert out["traffic"]["views"] == [{"date": "2026-12-18", "count": 9, "uniques": 4}]
    assert all(r.get_header("Authorization") == "Bearer traffic" for r in router.requests)
    t, _ = client({views: http_error(views, 403)})
    out = github_source.collect(c, REPO, t)
    assert out["traffic_status"] == "error" and out["errors"]["traffic"] == "http_error"
    t, _ = client({views: FakeResp({"views": "x"})})
    assert github_source.collect(c, REPO, t)["traffic_status"] == "error"
