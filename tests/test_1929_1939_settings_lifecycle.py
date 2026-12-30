"""Actual browser regressions for save/readback, source/actor and language settings lifecycle."""
from __future__ import annotations

import json
import os
import subprocess
from pathlib import Path

import pytest

from custom_components.daikin_cycle_ml.frontend import CARD_FILES
from tests.test_467_performance_card import _with_profile
from tests.test_495_building_card import _card_case as building_case
from tests.test_508_reports_card import _card_case as reports_case
from tests.test_508_reports_card import reports  # noqa: F401
from tests.test_588_setup_tab import LANGS, _responses
from tests.test_1006_planner_control import _fixture as planner_fixture
from tests.test_daily_summary_native_card import _fixture as daily_fixture
from tests.test_efficiency_native_card import _case as efficiency_case
from tests.test_native_cards_responsive import FRONT, _playwright

pytestmark = pytest.mark.skipif(not _playwright(), reason="node / playwright not installed")
HERE = Path(__file__).parent


def _run(script: str, fixture: Path, result: Path, extra: dict | None = None) -> None:
    env = {**os.environ, "CARD_FILTER": "", "DCM_SETTINGS_LAYOUT": "mixed",
           "DCM_OLD_LOCALE_SUCCESS": "", "DCM_LOCALE_ABA": "", **(extra or {})}
    proc = subprocess.run(
        ["node", str(HERE / script), str(fixture), str(FRONT), str(result)],
        env=env, text=True, capture_output=True, timeout=180, check=False,
    )
    assert proc.returncode == 0, proc.stdout + proc.stderr
    evidence = json.loads(result.read_text())
    assert len(evidence["mounts"]) == (1 if env["CARD_FILTER"] else 6)
    assert evidence["checks"]
    assert all(c["ok"] for c in evidence["checks"])
    assert not any(m.get("fixtureFailure") or m["errors"] or m["requests"] for m in evidence["mounts"])


async def test_card_save_readback_reconnect_rebind_and_first_save(hass, tmp_path, reports):  # noqa: F811
    # Reuse actual integration service responses and the existing synthetic
    # state fixtures, never a private diagnostic or installation's data.
    responses = await _responses(hass)
    cases = {
        "daily_summary": daily_fixture("en"),
        "efficiency": efficiency_case("en"),
        "performance": _with_profile(efficiency_case("en")),
        "building": building_case("en"),
        "reports": reports_case("en", reports["summary"]),
        "planner": planner_fixture(),
    }
    cards = []
    for name, case in cases.items():
        cards.append({
            "tag": "daikin-" + name.replace("_", "-") + "-card",
            "files": list(CARD_FILES), "c": case,
            "setup": {lang: responses[f"{lang}_{name}"]["data"] for lang in LANGS},
            "report": reports["month"] if name == "reports" else None,
        })
    fixture = tmp_path / "settings.json"
    fixture.write_text(json.dumps(cards, default=str))
    await hass.async_add_executor_job(
        _run, "card_settings_lifecycle_1936.cjs", fixture, tmp_path / "save.json",
    )
    # Both desktop mouse and real mobile touch trigger change/blur before
    # Save; the former above and the latter independently below.
    await hass.async_add_executor_job(
        _run, "card_settings_lifecycle_1936.cjs", fixture, tmp_path / "touch.json",
        {"CARD_FILTER": "planner", "DCM_SETTINGS_LAYOUT": "mobile"},
    )
    # Complete a newer locale successfully before old success or rejection.
    for old in ("error", "success", "aba"):
        await hass.async_add_executor_job(
            _run, "planner_locale_lifecycle_1929.cjs", fixture, tmp_path / f"locale-{old}.json",
            {"CARD_FILTER": "planner", "DCM_OLD_LOCALE_SUCCESS": "1" if old != "error" else "",
             "DCM_LOCALE_ABA": "1" if old == "aba" else ""},
        )
