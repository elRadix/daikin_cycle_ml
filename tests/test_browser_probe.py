"""Browser module availability cache cannot bypass the actual browser runner."""
from types import SimpleNamespace
from tests import browser_probe


def test_probe_reuses_only_an_unchanged_loader_environment(monkeypatch, tmp_path):
    browser_probe._import_playwright.cache_clear()
    calls = []
    executable = ["/example/node"]
    def run(command, **kwargs):
        calls.append((command, kwargs))
        return SimpleNamespace(returncode=0)
    monkeypatch.setattr(browser_probe.shutil, "which", lambda _: executable[0])
    monkeypatch.setattr(browser_probe.subprocess, "run", run)
    monkeypatch.delenv("NODE_PATH", raising=False)
    monkeypatch.delenv("NODE_OPTIONS", raising=False)
    for _ in range(150):
        assert browser_probe.playwright_available()
    assert len(calls) == 1
    monkeypatch.setenv("NODE_PATH", "/new/modules")
    assert browser_probe.playwright_available()
    monkeypatch.setenv("NODE_OPTIONS", "--require /wrapper")
    assert browser_probe.playwright_available()
    monkeypatch.chdir(tmp_path)
    assert browser_probe.playwright_available()
    executable[0] = "/other/node"
    assert browser_probe.playwright_available()
    assert len(calls) == 5
    assert all(call[0][1:] == ["-e", "require('playwright')"] for call in calls)
    browser_probe._import_playwright.cache_clear()


def test_missing_node_and_failed_import_are_not_claimed_available(monkeypatch):
    browser_probe._import_playwright.cache_clear()
    monkeypatch.setattr(browser_probe.shutil, "which", lambda _: None)
    assert not browser_probe.playwright_available()
    monkeypatch.setattr(browser_probe.shutil, "which", lambda _: "/example/node")
    monkeypatch.setattr(browser_probe.subprocess, "run", lambda *a, **k: SimpleNamespace(returncode=1))
    assert not browser_probe.playwright_available()
    browser_probe._import_playwright.cache_clear()
