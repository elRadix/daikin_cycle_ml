"""Verify the software acceptance gate using real pytest collection reports."""
import os
from pathlib import Path
import subprocess
import sys

import pytest


@pytest.mark.parametrize("kind", ["pass", "runtime skip", "collection skip"])
def test_acceptance_rejects_skipped_scenarios(tmp_path, kind):
    tests = tmp_path / "tests"
    tests.mkdir()
    (tests / "__init__.py").touch()
    runner = Path(__file__).with_name("run_nco_acceptance.py").read_text()
    (tests / "run_nco_acceptance.py").write_text(runner)
    (tests / "run_ha_native_matrix.py").write_text("import pytest\n")
    (tests / "test_1355_routes.py").write_text(
        "import pytest\n"
        "ROUTES = [(str(i), 'backend', 'role') for i in range(18)]\n"
        "@pytest.mark.parametrize('name,backend,role', ROUTES)\n"
        "@pytest.mark.parametrize('mode', ['ask', 'act'])\n"
        "@pytest.mark.parametrize('timeout', [None, 'sending', 'returning', 'native'])\n"
        "def test_route(name, backend, role, mode, timeout): pass\n"
    )
    for name in ("1086_live_routes", "1086_device_reports", "native_function_act",
                 "native_standalone_act", "upgrade_takeover", "imported_recovery"):
        (tests / f"test_{name}.py").write_text("def test_case(): pass\n")
    probe = {
        "pass": "def test_probe(): pass\n",
        "runtime skip": "import pytest\ndef test_probe(): pytest.skip('runtime unavailable')\n",
        "collection skip": "import pytest\npytest.skip('module unavailable', allow_module_level=True)\n",
    }
    (tests / "test_probe.py").write_text(probe[kind])

    result = subprocess.run(
        [sys.executable, "-m", "tests.run_nco_acceptance", "tests/test_probe.py"],
        cwd=tmp_path, env=os.environ | {
            "PYTEST_DISABLE_PLUGIN_AUTOLOAD": "1",
            "PYTEST_PLUGINS": "pytest_timeout",
            "PYTEST_ADDOPTS": "",
        }, capture_output=True, text=True, timeout=60, check=False,
    )
    assert "144 route cases" in result.stdout, result.stdout[-3000:] + result.stderr
    if kind == "pass":
        assert result.returncode == 0 and "Incomplete acceptance" not in result.stdout
    else:
        assert result.returncode == 1, result.stdout[-3000:] + result.stderr
        assert "Incomplete acceptance ['tests/test_probe.py" in result.stdout
