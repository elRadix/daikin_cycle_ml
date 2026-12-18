"""CI must exercise the browser suite. Only private replays and a dump tool are optional."""
import pytest


@pytest.hookimpl(tryfirst=True)
def pytest_runtest_logreport(report):
    if not report.skipped or hasattr(report, "wasxfail"):
        return
    path = report.nodeid.partition("::")[0]
    reason = str(report.longrepr).lower()
    if path == "tests/test_427_cards_live_states.py" and "fixture generator" in reason:
        return
    if path.startswith(("tests/test_v1197_", "tests/test_v1198_", "tests/test_v1199_", "tests/test_v2_")) and any(
        marker in reason for marker in ("fixture absent", "fixture missing", "snapshot missing")
    ):
        return
    report.outcome = "failed"
    report.longrepr = f"Unexpected CI skip for {report.nodeid}: {report.longrepr}"
