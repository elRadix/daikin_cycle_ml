"""Run Planner Settings with mocked Home Assistant WebSocket services."""
from pathlib import Path
import shutil
import subprocess

import pytest


@pytest.mark.skipif(shutil.which("node") is None, reason="Node.js is unavailable")
def test_planner_settings_state_stays_with_selected_entry():
    script = Path(__file__).with_name("planner_settings_entry_763.cjs")
    proc = subprocess.run(
        ["node", str(script), str(script.parent.parent)],
        capture_output=True, text=True, timeout=30, check=False,
    )
    assert proc.returncode == 0, proc.stdout + proc.stderr
