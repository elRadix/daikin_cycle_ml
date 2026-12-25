"""#1462: the heat pump's own answer on the bus, and what it proves about a water offset."""
from datetime import UTC, datetime
from zoneinfo import ZoneInfo

import pytest

from custom_components.daikin_cycle_ml.native_p1p2_receipts import Answer, decode, proves
from tests.test_1462_p1p2_gateway import crc8

NOW = 1798000000


def answer(offset: int, whole: int, tenths: int = 0, *, extra: int = 2) -> str:
    raw = bytes.fromhex("400014") + bytes(8) + bytes([offset]) + bytes(6) + bytes([whole, tenths]) + bytes(extra)
    return f"R{datetime.fromtimestamp(NOW, UTC):%Y-%m-%d %H:%M:%S} T  0.041: {(raw + bytes([crc8(raw)])).hex().upper()}"


def test_the_answer_holds_the_offset_and_the_heat_pumps_own_water_target():
    utc = ZoneInfo("UTC")
    assert decode(answer(1, 32), utc, NOW) == ("answer", Answer(NOW, 1, 32.0))
    assert decode(answer(0x12, 27, 8), utc, NOW) == ("answer", Answer(NOW, -2, 27.8))
    good = answer(1, 32)
    for bad in (good[:-2] + ("00" if good[-2:] != "00" else "01"), good.replace(" T ", " P "), answer(1, 32, extra=8),
                answer(15, 32), answer(1, 0), answer(1, 32, 12), answer(1, 200)):
        assert decode(bad, utc, NOW) is None
    assert decode(good, utc, NOW + 31) is None


def series(*steps, every=10):
    """(from second, offset, water), one answer every ten seconds, the command at 0."""
    return [Answer(t, *next((o, w) for start, o, w in reversed(steps) if t >= start)) for t in range(-120, 61, every)]


@pytest.mark.parametrize("before,wanted,water,after", [(0, 1, 31, 32), (1, 0, 32, 31), (0, -1, 31, 30), (-1, 0, 30, 31)])
def test_the_recorded_changes_and_returns_are_proven(before, wanted, water, after):
    # 23 December: the offset first, the unit's own water target two seconds later.
    assert proves(series((-120, before, water), (1, wanted, water), (3, wanted, after)), 0, before, wanted)


@pytest.mark.parametrize("steps", [
    [(-120, 0, 31)],                                    # no answer
    [(-120, 0, 31), (1, 1, 31)],                        # received, not acted on
    [(-120, 0, 31), (1, 0, 32)],                        # only the weather
    [(-120, 0, 31), (1, 1, 32), (15, 1, 31)],           # it did not last
    [(-120, 0, 31), (1, 1, 33)],                        # weather and offset together: not clear
    [(-120, 0, 31), (1, 1, 31), (45, 1, 32)],           # too late, so it can be the weather
    [(-120, 0, 30), (-30, 0, 31), (1, 1, 32)],          # the target was already moving
    [(-120, 1, 32)],                                    # it already had this offset
])
def test_anything_less_clear_proves_nothing(steps):
    assert not proves(series(*steps), 0, 0, 1)


def test_a_restart_or_a_silent_bus_proves_nothing():
    good = series((-120, 0, 31), (1, 1, 32))
    assert proves(good, 0, 0, 1)
    assert not proves([a for a in good if a.measured > 0], 0, 0, 1)      # nothing seen before the change
    assert not proves([a for a in good if not -40 < a.measured <= 0], 0, 0, 1)
    assert not proves(good[:14], 0, 0, 1)                                # one answer is not enough
