"""NC1 synthetic failure matrix. No HA or equipment adapters are installed."""

import json
import sqlite3
from contextlib import closing
from dataclasses import replace
from hashlib import sha256

import pytest

from tests.native_mock_trim_migration import (
    Backup,
    FakeOwners,
    Interrupted,
    Rehearsal,
    Unverified,
    _json,
)
from tests.test_1086_nc1_trim_preferences import ARCHIVE, CURRENT, SELECTED, source

EFFECTS = ("disable", "activate", "delete", "fence", "recreate", "enable")


def fixture(tmp_path, *, mode="ask", enabled=True, artifact=CURRENT, **flags):
    inputs = {"dcm_sensor": SELECTED.dcm_sensor, "offset_entity": SELECTED.target,
              "last_step_helper": "input_datetime.steps", "min_offset": 0, "notify_steps": False}
    if mode is not None:
        inputs["run_mode"] = mode
    item = replace(source(inputs, artifact), enabled=enabled)
    selected = replace(SELECTED, verified_references=frozenset({("last_step_helper", "input_datetime.steps")}))
    config = {"alias": "Example · π", "description": "Original", "id": "bp",
              "use_blueprint": {"path": item.path, "input": inputs}}
    backup = Backup.capture(item, selected, config)
    world = FakeOwners(_json(config), enabled, **flags)
    path = tmp_path / "synthetic.db"

    def restart():
        return Rehearsal(path, backup, world)

    return restart, world


def walk(restart, target, **kwargs):
    for _ in range(16):
        model = restart()
        if model.history()[-1] == target:
            return
        model.advance(**kwargs)
        assert not (model.owners.enabled and model.owners.native != "off")
    pytest.fail(f"Did not reach {target}: {restart().history()}")


def test_one_exact_shadow_record_and_no_authority(tmp_path):
    restart, world = fixture(tmp_path, mode=None)
    assert restart().prepare() == restart().prepare() == ["shadow"]
    body = json.loads(restart().backup.body)
    assert body["schema"] == 1 and body["artifact"].encode() == CURRENT
    assert _json(body["original"]) == world.original
    preview = body["shadow"]
    assert preview["previously_enabled"] and preview["effective_mode"] == "off"
    assert preview["selection"]["verified_references"] == [["last_step_helper", "input_datetime.steps"]]
    assert preview["selection"]["binding"]["endpoint"]["device_id"] == SELECTED.binding.endpoint.device_id
    fields = {p["spec"]["name"]: p for p in preview["preferences"]}
    assert fields["min_offset"]["value"] == 0 and fields["notify_steps"]["value"] is False
    assert not fields["run_mode"]["explicit"] and preview["requested_mode"] == "act"
    assert restart().advance() == "deferred"
    assert restart().advance() == "deferred"
    assert world.enabled and world.native == "off" and world.fenced and not world.calls


@pytest.mark.parametrize("flags", [
    {"can_disable": False}, {"can_enable": False}, {"competing": True}, {"legacy_hold": True},
    {"native_hold": True}, {"running": True}, {"mode": "act"}, {"mode": None},
    {"artifact": ARCHIVE, "mode": None, "continuity": True},
])
def test_preconditions_defer_without_disabling(tmp_path, flags):
    restart, world = fixture(tmp_path, qualified=True, **flags)
    restart().prepare()
    assert restart().advance() == "deferred"
    assert world.enabled and world.fenced and not world.calls


@pytest.mark.parametrize("enabled", [False, True])
@pytest.mark.parametrize("mode", ["advise", "ask", "act"])
def test_restart_each_phase_preserves_exact_mode_and_restores_original(tmp_path, enabled, mode):
    restart, world = fixture(tmp_path, mode=mode, enabled=enabled, qualified=True, continuity=True)
    original = world.original
    restart().prepare()
    walk(restart, "verify_removed")
    assert world.original is None and not world.enabled
    assert world.native == (mode if enabled else "off")
    assert restart().advance() == "verify_removed"
    world.persisted_absent = True
    assert restart().advance() == restart().advance() == "removed"
    assert world.fenced is not enabled
    walk(restart, "restored", rollback=True)
    assert restart().advance() == "restored"
    assert world.native == "off" and world.fenced
    assert world.enabled is enabled and world.original == original
    assert world.calls == (list(EFFECTS) if enabled else ["delete", "recreate"])


@pytest.mark.parametrize("flag", ["can_delete", "managed", "can_recreate", "references_clear"])
def test_retain_disabled_if_no_supported_cleanup_or_recreation(tmp_path, flag):
    restart, world = fixture(tmp_path, qualified=True, **{flag: False})
    restart().prepare()
    walk(restart, "cleanup_pending")
    assert world.original and not world.enabled and world.native == "ask" and not world.fenced
    assert restart().advance() == "cleanup_pending"
    walk(restart, "restored", rollback=True)
    assert world.calls == ["disable", "activate", "fence", "enable"]


@pytest.mark.parametrize("operation", EFFECTS)
@pytest.mark.parametrize("cut", ["before", "after", "no_change"])
def test_process_loss_or_failed_operation_never_reissues(tmp_path, operation, cut):
    restart, world = fixture(tmp_path, qualified=True)
    restart().prepare()
    backward = operation in EFFECTS[3:]
    if backward:
        walk(restart, "verify_removed")
        world.persisted_absent = True
        walk(restart, "removed")
    phase = dict(zip(EFFECTS, ("shadow", "disabled", "active", "removed", "fenced", "original_present")))
    walk(restart, phase[operation], rollback=backward)
    world.apply = cut != "no_change"
    if cut == "no_change":
        assert restart().advance(rollback=backward) == "pending_" + operation
    else:
        with pytest.raises(Interrupted):
            restart().advance(rollback=backward, cut=cut + "_" + operation)
    assert restart().history()[-1] == "pending_" + operation
    world.apply = True
    if cut == "after":
        if not backward:
            walk(restart, "verify_removed")
            world.persisted_absent = True
            walk(restart, "removed")
        walk(restart, "restored", rollback=True)
        assert world.calls == list(EFFECTS)
    else:
        expected = "cleanup_pending" if operation == "delete" else "paused"
        assert restart().advance() == restart().advance() == expected
        assert world.fenced or expected == "cleanup_pending"
        assert world.calls.count(operation) == int(cut == "no_change")
    assert not (world.enabled and world.native != "off")


@pytest.mark.parametrize("phase,change", [
    ("disabled", "running"), ("disabled", "legacy_hold"), ("disabled", "competing"),
    ("active", "edit"), ("pending_delete", "edit"), ("verify_removed", "edit"),
    ("removed", "edit"), ("fenced", "native_hold"), ("fenced", "edit"),
    ("original_present", "edit"), ("original_present", "permission"),
    ("fenced", "permission"), ("active", "revoked"), ("removed", "revoked"),
])
def test_changes_at_boundaries_leave_recovery_obligation(tmp_path, phase, change):
    restart, world = fixture(tmp_path, qualified=True, mode="act", continuity=True)
    restart().prepare()
    backward = phase in ("fenced", "original_present")
    if phase == "removed" or backward:
        walk(restart, "verify_removed")
        world.persisted_absent = True
        walk(restart, "removed")
    walk(restart, phase, rollback=backward)
    if change == "edit":
        world.original = "manual edit"
    elif change == "permission":
        world.can_enable = world.can_recreate = False
    elif change == "revoked":
        world.continuity = False
    else:
        setattr(world, change, True)
    before = list(world.calls), world.original
    assert restart().advance() == restart().advance() == "paused"
    assert world.fenced and (world.calls, world.original) == before


def test_sticky_rollback_before_and_during_handoff(tmp_path):
    restart, world = fixture(tmp_path, qualified=True)
    restart().prepare()
    assert restart().advance(rollback=True) == "deferred"
    assert not world.calls
    sub = tmp_path / "second"
    sub.mkdir()
    restart, world = fixture(sub, qualified=True)
    restart().prepare()
    walk(restart, "pending_activate")
    assert restart().advance(rollback=True) == "active"
    assert world.fenced
    walk(restart, "restored")
    assert world.calls == ["disable", "activate", "fence", "enable"]


@pytest.mark.parametrize("sql", [
    "UPDATE backup SET body = '{}'",
    "UPDATE history SET phase = 'active' WHERE revision = 2",
    "DELETE FROM history WHERE revision = 3",
    "DELETE FROM backup",
])
def test_storage_damage_withholds_activation(tmp_path, sql):
    restart, world = fixture(tmp_path, qualified=True)
    restart().prepare()
    walk(restart, "disabled")
    with closing(sqlite3.connect(restart().path)) as db, db:
        db.execute(sql)
    with pytest.raises(Unverified):
        restart().advance()
    assert world.fenced and world.calls == ["disable"]


def test_unknown_version_unverified_identity_and_manual_changes(tmp_path):
    restart, world = fixture(tmp_path)
    backup = restart().backup
    original = json.loads(backup.body)
    with pytest.raises(Unverified):
        Backup.capture(source(), SELECTED, original["original"])
    with pytest.raises(TypeError):
        _json(object())
    original["schema"] = 2
    body = _json(original)
    with pytest.raises(Unverified):
        Rehearsal(restart().path, Backup(body, sha256(body.encode()).hexdigest()), world)
    world.enabled = False
    with pytest.raises(Unverified):
        restart().prepare()
    world.enabled = True
    restart().prepare()
    restart().history("unknown_phase")
    with pytest.raises(Unverified):
        restart().advance()
    with pytest.raises(Unverified):
        world.simulate("invalid", "", "")


def test_unknown_hold_or_lost_enable_permission_cannot_grant_cleanup(tmp_path):
    restart, world = fixture(tmp_path, qualified=True)
    restart().prepare()
    world.legacy_hold = None
    with pytest.raises(Unverified):
        restart().advance()
    assert world.enabled and world.fenced and not world.calls
    world.legacy_hold = False
    walk(restart, "active")
    world.can_enable = False
    assert restart().advance() == "cleanup_pending"
    assert world.original and not world.enabled and world.calls == ["disable", "activate"]


def test_record_failure_blocks_first_effect_and_stale_removal_proof(tmp_path):
    restart, world = fixture(tmp_path, qualified=True)
    restart().prepare()
    with closing(sqlite3.connect(restart().path)) as db, db:
        db.execute("""CREATE TRIGGER fail BEFORE INSERT ON history
                      BEGIN SELECT RAISE(ABORT, 'disk error'); END""")
    with pytest.raises(sqlite3.IntegrityError):
        restart().advance()
    assert restart().history() == ["shadow"] and not world.calls and world.fenced
    with closing(sqlite3.connect(restart().path)) as db, db:
        db.execute("DROP TRIGGER fail")
    world.persisted_absent = True
    walk(restart, "verify_removed")
    assert restart().advance() == "verify_removed"
    assert not world.persisted_absent


@pytest.mark.parametrize("confirmed_removed", [True, False])
def test_rollback_between_verified_delete_and_completion(tmp_path, confirmed_removed):
    restart, world = fixture(tmp_path, qualified=True, mode="act", continuity=True)
    restart().prepare()
    walk(restart, "verify_removed")
    assert world.calls == ["disable", "activate", "delete"]
    assert world.original is None and not world.enabled
    # The next process may receive rollback before it records the completed
    # deletion. Only independent, persisted absence authorizes recreation.
    world.persisted_absent = confirmed_removed
    model = restart()
    model.advance(rollback=True)
    assert world.fenced and not world.enabled
    if confirmed_removed:
        walk(restart, "restored")
        assert world.calls == list(EFFECTS)
        assert world.fenced and world.enabled and world.native == "off"
        assert world.original == model.original
    else:
        walk(restart, "paused")
        assert world.calls == ["disable", "activate", "delete", "fence"]
        assert world.fenced and not world.enabled and world.native == "off"
        assert world.original is None


def test_mock_delete_rollback_survives_abrupt_process_exit(tmp_path):
    """The journal and independently simulated configuration survive process loss."""
    import subprocess
    import sys

    child = r"""
import json
import os
import sys
from pathlib import Path
from tests.native_mock_trim_migration import FakeOwners, Interrupted, Rehearsal
from tests.test_1086_nc1_mock_trim_migration import fixture, walk

root, operation = Path(sys.argv[1]), sys.argv[2]
restart, owners = fixture(root, qualified=True, mode="act", continuity=True)
case = root / "fake_config.json"
if operation == "delete":
    restart().prepare()
    walk(restart, "active")
    try:
        restart().advance(cut="after_delete")
    except Interrupted:
        # The external fake store acknowledges the disappearance, independently
        # of the phase journal. Production deletion is never invoked.
        owners.persisted_absent = True
        case.write_text(json.dumps(vars(owners)), encoding="utf-8")
        os._exit(73)
    raise AssertionError("Delete interrupt was not reached")

owners = FakeOwners(**json.loads(case.read_text(encoding="utf-8")))
seed = restart()
def reopen():
    return Rehearsal(seed.path, seed.backup, owners)
assert reopen().history()[-1] == "pending_delete"
assert reopen().advance() == "verify_removed"
reopen().advance(rollback=True)
walk(reopen, "restored")
assert owners.original == seed.original and owners.enabled and owners.native == "off"
assert owners.fenced
assert owners.calls == ["disable", "activate", "delete", "fence", "recreate", "enable"]
"""
    ended = subprocess.run([sys.executable, "-c", child, str(tmp_path), "delete"], check=False, timeout=30)
    assert ended.returncode == 73
    subprocess.run([sys.executable, "-c", child, str(tmp_path), "rollback"], check=True, timeout=30)
