"""Check the real pytest exit code both locally and on xdist workers."""
import os
from pathlib import Path
import subprocess
import sys

import pytest


@pytest.mark.parametrize("workers", [[], ["-p", "xdist.plugin", "-n", "2", "--dist", "loadfile"]])
@pytest.mark.parametrize("collection", [False, True])
def test_unexpected_skips(tmp_path, workers, collection):
    tests = tmp_path / "tests"
    tests.mkdir()
    (tests / "test_ok.py").write_text("def test_ok(): pass\n")
    (tests / "test_v1197_migration_v26_execution.py").write_text(
        "import pytest\ndef test_migration_v26_real_fixture_replay(): pytest.skip('fixture missing')\n")
    bad = ("pytest.skip('UI fixture missing', allow_module_level=True)" if collection else
           "def test_ui(): pytest.skip('UI fixture missing')")
    (tests / "test_v2_probe.py").write_text("import pytest\n" + bad + "\n")
    env = dict(os.environ, PYTHONPATH=str(Path(__file__).resolve().parents[1]), PYTEST_ADDOPTS="",
               PYTEST_DISABLE_PLUGIN_AUTOLOAD="1")
    result = subprocess.run([sys.executable, "-m", "pytest", "-p", "scripts.ci_skips", "-rs", *workers],
                            cwd=tmp_path, env=env, capture_output=True, text=True, timeout=60, check=False)
    assert result.returncode in (1, 2), result.stdout
    assert "Unexpected CI skip for tests/test_v2_probe.py" in result.stdout
    assert "UI fixture missing" in result.stdout
    assert "Unexpected CI skip for tests/test_v1197" not in result.stdout
