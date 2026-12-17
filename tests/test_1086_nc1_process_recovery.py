"""Reconcile interruptions with no surviving in-memory owner or retry counter."""
import json
import subprocess
import sys
from dataclasses import asdict

import pytest

from tests.native_mock_trim_migration import FakeOwners, Rehearsal
from tests.test_1086_nc1_mock_trim_migration import EFFECTS, fixture, walk

# The child inherits no pending action. Only independent fake configuration
# and a committed journal are available in either process.
CHILD = """
import json
import os
import sys
from pathlib import Path
from tests.native_mock_trim_migration import Backup, FakeOwners, Interrupted, Rehearsal

path = Path(sys.argv[1])
config = path.with_suffix(".json")
backup, owners = json.loads(config.read_text())
world = FakeOwners(**owners)
model = Rehearsal(path, Backup(**backup), world)
try:
    model.advance(rollback=sys.argv[3] == 'rollback', cut=sys.argv[2])
except Interrupted:
    config.write_text(json.dumps([backup, vars(world)]))
    os._exit(73)
raise RuntimeError("expected interruption")
"""


@pytest.mark.parametrize("operation", EFFECTS)
@pytest.mark.parametrize("boundary", ["before", "after"])
def test_restart_after_hard_exit(tmp_path, operation, boundary):
    restart, world = fixture(tmp_path, qualified=True, mode="act", continuity=True)
    seed = restart()
    seed.prepare()
    reverse = operation in EFFECTS[3:]
    if reverse:
        walk(restart, "verify_removed")
        world.persisted_absent = True
        walk(restart, "removed")
    phase = dict(zip(EFFECTS, ("shadow", "disabled", "active", "removed", "fenced", "original_present")))
    walk(restart, phase[operation], rollback=reverse)
    config = seed.path.with_suffix(".json")
    config.write_text(json.dumps([asdict(seed.backup), vars(world)]))
    result = subprocess.run([sys.executable, "-c", CHILD, str(seed.path), f"{boundary}_{operation}",
                             "rollback" if reverse else "forward"], check=False, timeout=40)
    assert result.returncode == 73
    recovered = FakeOwners(**json.loads(config.read_text())[1])

    def reopen():
        return Rehearsal(seed.path, seed.backup, recovered)

    assert reopen().history()[-1] == "pending_" + operation
    if boundary == "before":
        expected = "cleanup_pending" if operation == "delete" else "paused"
        assert reopen().advance() == reopen().advance() == expected
        assert operation not in recovered.calls
        return
    if not reverse:
        walk(reopen, "verify_removed")
        assert recovered.original is None
        recovered.persisted_absent = True
        walk(reopen, "removed")
    walk(reopen, "restored", rollback=True)
    assert recovered.calls == list(EFFECTS)
    assert recovered.enabled and recovered.fenced and recovered.native == "off"
    assert recovered.original == seed.original
