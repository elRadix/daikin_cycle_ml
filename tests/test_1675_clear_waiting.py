"""#1675: a function that waits says why, in every card language."""
import json
import subprocess
from dataclasses import replace
from pathlib import Path

import pytest

from custom_components.daikin_cycle_ml.native_profiles import CATALOG, HOT, ROOM
from tests.test_1586_hot_water_gate import FRAME, NOW, _review

WORDS = Path("custom_components/daikin_cycle_ml/frontend/dcm-native-words.js")
WAITING = ("run_settling", "protected_or_stale", "defrost", "learning", "pause_dependents", "existing_owner",
           "conflicting_controllers", "defer_to_frost_protection", "turnover_risk")


@pytest.mark.parametrize("frame,auto,held,reason", [
    ({}, {"heating": True}, False, "run_settling"),                  # 13 of the 15 minutes, as in the field
    ({}, {"heating": False}, False, "protected_or_stale"),
    ({}, {"heating": True}, True, "protected_or_stale"),
    ({"manual": True}, {"heating": True}, False, "protected_or_stale"),
    ({"observed": NOW - 600}, {"heating": True}, False, "protected_or_stale"),
    ({"defrost": True}, {"heating": True, "defrost": True}, False, "defrost")])
def test_a_run_that_just_started_is_not_a_fault(frame, auto, held, reason):
    live = replace(FRAME, running=True, elapsed_minutes=13.5, **frame)
    assert _review(live, auto, held)["decisions"][ROOM] == reason
    if reason == "run_settling":
        assert _review(live, auto, held)["decisions"][HOT] == "review_schedule_move"       # hot water does not wait


def test_every_reason_has_words_in_every_language():
    codes = [*WAITING, *(f"deferred_for_{name}" for name in CATALOG if name not in ("learning_phase_guard", "p1p2_curve_sync"))]
    script = (f"globalThis.window = globalThis; {WORDS.read_text(encoding='utf-8')}; const out = [];"
              f"for (const l of ['en','nl','fr','it','de','pl']) for (const c of {json.dumps(codes)})"
              " if (!window.DcmNativeWords.code(l, c)) out.push(l + ' ' + c); console.log(JSON.stringify(out));")
    done = subprocess.run(["node", "-e", script], capture_output=True, text=True, check=True, timeout=30)
    assert json.loads(done.stdout) == []
