"""Read-only qualified reversal/icing projection on the existing native cards."""
from __future__ import annotations

import json
import shutil
import subprocess
from pathlib import Path

import pytest
from homeassistant.core import HomeAssistant

from tests.test_652_planner_card import _states
from tests.test_native_cards_responsive import _playwright

RUN = str(Path(__file__).with_name("defrost_learning_card.cjs"))


@pytest.mark.skipif(not shutil.which("node"), reason="node not installed")
def test_learning_projection_all_locales() -> None:
    result = subprocess.run(["node", RUN, "--node-only"], capture_output=True, text=True, timeout=30, check=False)
    assert result.returncode == 0, result.stderr


@pytest.mark.skipif(not _playwright(), reason="playwright not installed")
async def test_mounted_learning_projection(hass: HomeAssistant, monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    plan = await _states(hass, monkeypatch)
    result = subprocess.run(["node", RUN], input=json.dumps({"plan": plan, "shots": str(tmp_path)}),
                            capture_output=True, text=True, timeout=180, check=False)
    assert result.returncode == 0, result.stderr
    assert "36 mounted" in result.stdout
