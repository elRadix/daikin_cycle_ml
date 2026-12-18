"""Allow only explicitly listed private replays and the opt-in fixture generator."""
from pathlib import Path

import pytest

_OPTIONAL = frozenset(Path(__file__).with_name("ci_optional_skips.txt").read_text(encoding="utf-8").splitlines())


def _fail(report):
    report.outcome = "failed"
    report.longrepr = f"Unexpected CI skip for {report.nodeid}: {report.longrepr}"


@pytest.hookimpl(wrapper=True)
def pytest_make_collect_report(collector):
    # Convert on the collecting worker, before xdist filters collection reports.
    report = yield
    if report.skipped:
        _fail(report)
    return report


@pytest.hookimpl(wrapper=True, tryfirst=True)
def pytest_runtest_makereport(item, call):
    report = yield
    if report.skipped and not hasattr(report, "wasxfail"):
        if f"{report.nodeid}|{report.longrepr[2]}" not in _OPTIONAL:
            _fail(report)
    return report
