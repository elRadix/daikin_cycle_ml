"""Simulated eligible upgrade from installed YAML to one owned action and back."""

import json
import sqlite3
from contextlib import closing
from hashlib import sha256
from dataclasses import replace

import pytest

from custom_components.daikin_cycle_ml.engine.native_feature_inventory import inventory
from custom_components.daikin_cycle_ml.engine.native_heat_plan import coordinate, recheck
from tests.native_mock_trim_migration import Backup, FakeOwners, Interrupted, Rehearsal, _json
from tests.native_trim_replay import installation, replay
from tests.test_1086_nc4_plan import FRAME, TANK_NOW, WATER
from tests.test_1086_nc_hardware_replay import silent_bus  # noqa: F401
from tests.test_894_joint_heat_advice import OPTIONS, W


class Upgrade:
    """Reconstruct the journal at every boundary. No access to HA configuration."""

    def __init__(self, path, mode, *, managed=True, qualified=True, continuity=True):
        self.path = path
        self.installed, self.selected, self.sample = installation(mode)
        self.original = {"id": "bp", "alias": "Example", "description": "Original",
                         "use_blueprint": {"path": self.installed.path, "input": self.installed.inputs}}
        self.world = FakeOwners(_json(self.original), True, managed=managed,
                                qualified=qualified, continuity=continuity)
        self.backup = Backup.capture(self.installed, self.selected, self.original)

    def restart(self):
        return Rehearsal(self.path, self.backup, self.world)

    def advance(self, *, rollback=False, crash=None):
        for _ in range(24):
            before = self.restart().history()
            try:
                phase = self.restart().advance(rollback=rollback, cut=crash)
            except Interrupted:
                crash = None
                continue
            assert not (self.world.enabled and self.world.native != "off")
            if phase == "verify_removed":
                # A separate simulated reload observes persisted absence.
                assert self.world.original is None
                self.world.persisted_absent = True
            if self.restart().history() == before:
                return phase
        pytest.fail("unbounded replay")

    def claim(self, mode):
        """One synthetic proposal per upgrade. A restart cannot re-mint it."""
        token = sha256(f"{self.backup.digest}:{mode}:proposal-A".encode()).hexdigest()
        with closing(sqlite3.connect(self.path)) as db, db:
            db.execute("CREATE TABLE IF NOT EXISTS proposals(token TEXT PRIMARY KEY)")
            return db.execute("INSERT OR IGNORE INTO proposals VALUES (?)", (token,)).rowcount == 1

    async def tick(self, hass, folder, mode, fault):
        """Refuse an unqualified writer even if the simulator has a valid grant."""
        world = self.world
        phase = self.restart().history()[-1]
        if (phase not in ("removed", "cleanup_pending") or world.enabled or world.fenced
                or world.competing or world.native_hold or world.legacy_hold or world.native != mode
                or self.advance() != phase):
            return 0
        record = json.loads(self.backup.body)
        installed = replace(self.installed, blueprint=record["artifact"].encode(),
                            inputs=record["original"]["use_blueprint"]["input"])
        instance = inventory(self.selected.entry_id, installed.automation_id, installed.path,
                             installed.blueprint, installed.enabled, installed.inputs)
        assert instance.effective == "off" and dict(instance.inputs)["run_mode"] == mode
        instance = instance.associate(self.selected.entry_id, self.selected.zone_id,
                                      frozenset({("offset_entity", self.selected.target)}))
        assert instance is not None
        sample = self.sample
        if fault == "hot_water":
            frame = replace(FRAME, entry=self.selected.entry_id, zone=self.selected.zone_id)
            schedule = coordinate(frame, (instance, replace(WATER, entry=frame.entry)), now=0,
                                  tank=TANK_NOW, windows=W, options=OPTIONS, space=None,
                                  active_dhw=False, rest_s=300, min_run_s=1200)
            step = recheck(schedule, frame, 0)
            assert step and step.kind == "dhw"
            sample = replace(sample, dhw=True)
        from custom_components.daikin_cycle_ml.engine.native_trim_advice import offset_advice
        from custom_components.daikin_cycle_ml.engine.native_trim_preferences import preview_trim

        if offset_advice(preview_trim((installed,), self.selected), sample, sample.observed) is None:
            return 0
        if not await hass.async_add_executor_job(self.claim, mode):
            return 0
        world.native_hold = True
        calls, state = await replay(hass, folder, mode, fault, installation_data=(installed, self.selected, sample))
        world.native_hold = bool(state.in_flight)
        return calls


@pytest.mark.parametrize("mode", ["ask", "act"])
@pytest.mark.parametrize("managed,crash", [(False, None), (True, None), (True, "after_disable"),
                                            (True, "after_activate"), (True, "after_delete")])
@pytest.mark.usefixtures("silent_bus")
async def test_upgrade_round_trip(hass, tmp_path, mode, managed, crash):
    trial = Upgrade(tmp_path / "handoff.sqlite", mode, managed=managed)
    owners = trial.world
    assert trial.restart().prepare() == trial.restart().prepare() == ["shadow"]
    assert not await trial.tick(hass, tmp_path, mode, "exact")
    expected = "removed" if managed else "cleanup_pending"
    assert trial.advance(crash=crash) == expected
    assert not owners.enabled and owners.native == mode
    assert (owners.original is None) is managed
    assert trial.advance() == expected
    assert not await trial.tick(hass, tmp_path, mode, "hot_water")
    assert await trial.tick(hass, tmp_path, mode, "lost") == 2
    assert not owners.native_hold
    restarted = Upgrade(trial.path, mode, managed=managed)
    restarted.world = owners
    assert not await restarted.tick(hass, tmp_path, mode, "exact")
    assert trial.advance(rollback=True, crash="after_recreate" if managed else "after_enable") == "restored"
    assert owners.original == _json(trial.original) and owners.enabled and owners.native == "off"
    assert trial.advance() == "restored"
    assert owners.calls.count("activate") == owners.calls.count("enable") == 1
    assert owners.calls.count("delete") == owners.calls.count("recreate") == int(managed)
    assert not await trial.tick(hass, tmp_path, mode, "exact")


@pytest.mark.parametrize("fault", ["takeover", "unrestored", "contrary"])
@pytest.mark.usefixtures("silent_bus")
async def test_no_legacy_reactivation_during_unresolved_return(hass, tmp_path, fault):
    trial = Upgrade(tmp_path / "failure.sqlite", "act")
    trial.restart().prepare()
    assert trial.advance() == "removed"
    assert await trial.tick(hass, tmp_path, "act", fault) in (1, 2)
    assert trial.world.native_hold and trial.advance(rollback=True) == "paused"
    assert not trial.world.enabled and trial.world.native == "off" and trial.world.fenced
    assert not await trial.tick(hass, tmp_path, "act", "exact")
    assert "enable" not in trial.world.calls


@pytest.mark.parametrize("flag", ["qualified", "continuity", "can_enable", "can_disable"])
def test_unqualified_transfer_leaves_original_untouched(tmp_path, flag):
    trial = Upgrade(tmp_path / "ineligible.sqlite", "act")
    setattr(trial.world, flag, False)
    trial.restart().prepare()
    assert trial.advance() == "deferred"
    assert not trial.world.calls and trial.world.enabled and trial.world.original == _json(trial.original)
