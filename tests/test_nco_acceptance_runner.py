"""Verify the software acceptance gate using real pytest collection reports."""
import os
from pathlib import Path
import subprocess
import sys

import pytest


@pytest.mark.parametrize("kind", ["pass", "runtime skip", "collection skip", "missing fresh", "missing migration"])
def test_acceptance_rejects_skipped_scenarios(tmp_path, kind):
    tests = tmp_path / "tests"
    tests.mkdir()
    (tests / "__init__.py").touch()
    runner = Path(__file__).with_name("run_nco_acceptance.py").read_text()
    (tests / "run_nco_acceptance.py").write_text(runner)
    (tests / "run_ha_native_matrix.py").write_text("import pytest\n")
    (tests / "test_1355_routes.py").write_text(
        "import pytest\n"
        "ROOM, PRICE = 'room', 'price'\n"
        "ROUTES = [(str(i), 'backend', 'role') for i in range(12)]\n"
        "ROUTES += [(ROOM, str(i), 'switch') for i in range(3)]\n"
        "ROUTES += [(PRICE, str(i), 'offset') for i in range(3)]\n"
        "@pytest.mark.parametrize('name,backend,role', ROUTES)\n"
        "@pytest.mark.parametrize('mode', ['ask', 'act'])\n"
        "@pytest.mark.parametrize('timeout', [None, 'sending', 'returning', 'native'])\n"
        "def test_route(name, backend, role, mode, timeout): pass\n"
    )
    # Keep the fake collection independent of the runner's required-case logic.
    cases = [(str(i), "backend", "role", "none") for i in range(12)]
    cases.extend(("price", str(i), "offset", rate) for i in range(3) for rate in ("fixed", "dynamic"))
    if kind == "missing fresh":
        cases.pop()
    (tests / "test_1355_fresh.py").write_text(
        "import pytest\n"
        f"@pytest.mark.parametrize('name,backend,role,tariff', {cases!r})\n"
        "def test_fresh_drills(name, backend, role, tariff): pass\n"
    )
    imported = [(str(i), "backend", "role") for i in range(12)]
    imported += [("room", str(i), "switch") for i in range(3)]
    imported += [("price", str(i), "offset") for i in range(3)]
    if kind != "missing migration":
        imported.append(("learning_phase_guard", "ha", "pause"))
    (tests / "test_1355_migrated.py").write_text(
        "import pytest\n"
        f"@pytest.mark.parametrize('name,backend,role', {imported!r})\n"
        "def test_migrated_drills(name, backend, role): pass\n"
        "@pytest.mark.parametrize('backend', ['0', '1', '2'])\n"
        "@pytest.mark.parametrize('role', ['offset'])\n"
        "def test_migrated_fixed(backend, role): pass\n"
    )
    backends = ["onecta", "espaltherma_v2", "p1p2"]
    (tests / "test_native_function_act.py").write_text(
        "import pytest\n"
        "@pytest.mark.parametrize('name', ['learning_phase_guard'])\n"
        f"@pytest.mark.parametrize('decision', {backends!r})\n"
        "def test_native_function(name, decision): pass\n"
    )
    (tests / "test_native_standalone_act.py").write_text(
        "import pytest\n"
        "@pytest.mark.parametrize('mode', ['drills'])\n"
        f"@pytest.mark.parametrize('backend', {backends!r})\n"
        "def test_fresh_act(backend, mode): pass\n"
    )
    for name in ("1086_live_routes", "1086_device_reports", "upgrade_takeover", "imported_recovery"):
        (tests / f"test_{name}.py").write_text("def test_case(): pass\n")
    probe = {
        "missing migration": "def test_probe(): pass\n",
        "missing fresh": "def test_probe(): pass\n",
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
    if kind == "missing fresh":
        assert result.returncode == 1, result.stdout[-3000:] + result.stderr
        assert "Incomplete fresh acceptance [('price', '2', 'offset', 'dynamic')]" in result.stdout
        return
    assert "Fresh simulations 24 cases" in result.stdout, result.stdout[-3000:] + result.stderr
    if kind == "missing migration":
        assert result.returncode == 1, result.stdout[-3000:] + result.stderr
        assert "Incomplete migration acceptance [('learning_phase_guard', 'ha', 'pause')]" in result.stdout
        return
    assert "Migration simulations 22 cases" in result.stdout
    assert "144 route cases" in result.stdout, result.stdout[-3000:] + result.stderr
    if kind == "pass":
        assert result.returncode == 0 and "Incomplete acceptance" not in result.stdout
    else:
        assert result.returncode == 1, result.stdout[-3000:] + result.stderr
        assert "Incomplete acceptance ['tests/test_probe.py" in result.stdout
