"""#1955: only an uninterrupted, steered morning may change the next warm-up."""
from datetime import datetime
from types import SimpleNamespace as NS

import pytest

from custom_components.daikin_cycle_ml import native_enrollment, native_room_night as night
from custom_components.daikin_cycle_ml.engine import control_tracker
from custom_components.daikin_cycle_ml.native_profiles import ROOM
from tests.test_1923_smarter_room import SET, SLOW, ZONE, brussels  # noqa: F401
from tests.test_1952_learning_morning import home  # noqa: F401


@pytest.mark.parametrize(
    ("stop_at", "withdrawal", "resume_at"),
    [
        (365, "advise", None),
        (390, "advise", None),
        (365, "off", 370),
        (365, "advise", 370),
        (440, "advise", None),
        (365, "manual", 370),
        (365, "schedule", 370),
        (365, "ready", 370),
        (365, "retarget", 370),
        (365, "retarget_active", None),
        (None, "pre_release", None),
        (None, "advise", None),
    ],
)
def test_authority_covers_the_entire_warm_up(monkeypatch, brussels, stop_at, withdrawal, resume_at):  # noqa: F811
    """Use actual enrollment mode, including the completion sample and resumption."""
    tracker = NS(state=control_tracker.new_state(), coordinator=NS(dhw_tank=NS(room=NS(learned=SLOW))))
    tracker.note = lambda key, value: tracker.state.__setitem__(key, value)
    # Start with earlier valid learning, which an abandoned morning must retain.
    tracker.note(night.WARM_KEY, {"shift": 10})
    monkeypatch.setattr(night, "observe", lambda *_: (("off",), 0))
    runtime = NS(tracker=tracker, hass=None, live=NS(routes={ROOM: object()}))
    row = {"values": {**SET, "follow_room_setpoint": False, "setpoint": 21.5},
           "effective": "advise", "enrolled": True, "mode": "act", "stopping": False}
    abandoned = []
    for t in range(345, 441, 5):
        stamp = datetime(2026, 12, 25, t // 60, t % 60, tzinfo=ZONE).timestamp()
        monkeypatch.setattr(night.time, "time", lambda: stamp)
        withdrawn = stop_at is not None and t >= stop_at and (resume_at is None or t < resume_at)
        row["effective"] = "off" if withdrawn and withdrawal == "off" else "advise"
        preference = withdrawal in ("schedule", "ready", "retarget_active")
        row["stopping"] = withdrawn and withdrawal != "manual" and not preference
        row["values"]["night_hours"] = "off" if withdrawn and withdrawal == "schedule" else SET["night_hours"]
        row["values"]["night_ready"] = not (withdrawn and withdrawal == "ready")
        retargeted = withdrawal == "retarget" and resume_at is not None and t >= resume_at
        retargeted = retargeted or withdrawal == "retarget_active" and withdrawn
        row["values"]["setpoint"] = 21.0 if withdrawal == "pre_release" and t >= 350 else 22.0 if retargeted else 21.5
        outcome = ("manual_takeover" if withdrawal == "manual" else "holding") if withdrawn and not preference else "monitoring"
        mode = native_enrollment.mode(row, outcome)
        assert mode == (row["effective"] if withdrawn and not preference else "act")
        night.update(runtime, {ROOM: row}, {ROOM: mode}, {
            "outdoor_c": 10, "room_c": row["values"]["setpoint"] if t == 440 else 20.5, "running": True,
            "mode": "heating", "heating": True,
        })
        if withdrawal == "pre_release" and t == 380:
            assert tracker.state[night.WARM_KEY]["goal"] == 21.0
        elif withdrawal != "pre_release" and t == 350:
            assert tracker.state[night.WARM_KEY]["goal"] == 21.5
        if withdrawn:
            abandoned.append(dict(tracker.state[night.WARM_KEY]))
    assert night.warm_shift(tracker) == (30 if stop_at is None else 10)
    if stop_at is not None:
        assert tracker.state[night.WARM_KEY] == {"shift": 10}
        assert all(row == {"shift": 10} for row in abandoned)
    else:
        assert tracker.state[night.WARM_KEY]["late"] == 20


def test_completed_learning_survives_stop_and_next_valid_morning(home):  # noqa: F811
    """The earlier completed receipt remains visible; a later valid morning can learn."""
    assert home.morning("25", "07:20")["last"] == {"goal": "07:00", "warm": "07:20"}
    assert home.shift() == 20
    receipt = dict(home.tracker.state[night.WARM_KEY])
    home.at("25T07:25", 21.5, acts="advise")
    assert home.tracker.state[night.WARM_KEY] == receipt
    # A subsequent interrupted morning cannot train, including after reload.
    home.at("26T05:35", 20.5)
    home.at("26T05:40", 20.5)
    assert "goal" in home.tracker.state[night.WARM_KEY]
    home.at("26T05:45", 20.5, acts="advise")
    home.tracker.state = control_tracker.normalize(home.tracker.state)
    home.at("26T05:46", 20.5)
    home.at("26T07:20", 21.5)
    assert home.tracker.state[night.WARM_KEY] == {"shift": 20}
    assert home.morning("27", "07:20", start="05:40")["last"]["warm"] == "07:20"
    assert home.shift() == 40
