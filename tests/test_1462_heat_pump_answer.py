"""#1462: the heat pump's own answer on the bus, and what it proves about a water offset."""
from datetime import UTC, datetime
from zoneinfo import ZoneInfo

import pytest

from custom_components.daikin_cycle_ml.native_p1p2_receipts import Answer, decode, proven_step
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


def proves(answers, before, wanted):
    step = proven_step(answers)
    return step is not None and (step.before, step.wanted) == (before, wanted)


def series(*steps, every=10):
    """(from second, offset, water), one answer every ten seconds, the command at 0."""
    return [Answer(t, *next((o, w) for start, o, w in reversed(steps) if t >= start)) for t in range(-120, 61, every)]


@pytest.mark.parametrize("before,wanted,water,after", [(0, 1, 31, 32), (1, 0, 32, 31), (0, -1, 31, 30), (-1, 0, 30, 31)])
def test_the_recorded_changes_and_returns_are_proven(before, wanted, water, after):
    # 23 December: the offset first, the unit's own water target two seconds later.
    assert proves(series((-120, before, water), (1, wanted, water), (3, wanted, after)), before, wanted)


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
    assert not proves(series(*steps), 0, 1)


def test_a_restart_or_a_silent_bus_proves_nothing():
    good = series((-120, 0, 31), (1, 1, 32))
    assert proves(good, 0, 1)
    assert not proves([a for a in good if a.measured > 0], 0, 1)      # nothing seen before the change
    assert not proves([a for a in good if not -40 < a.measured <= 0], 0, 1)
    assert not proves(good[:14], 0, 1)                                # one answer is not enough


# Recorded on an EPRA12EAV3, 25 December: +1 K sent at 15:35:42, back to 0 at 15:38:10.
ZERO_27 = "4000141D000D0019001400000300000000001B002500001E"
PLUS_28 = "4000141D000D0019001400010300000000001C0025000048"
ZERO_28 = "4000141D000D0019001400000300000000001C00250000A8"       # received, not yet acted on


def recorded(start: str, *frames: tuple[str, int]) -> list[Answer]:
    """The recorded frames, each repeated on the bus's own two-second cycle for the given seconds."""
    zone, out = ZoneInfo("Europe/Brussels"), []
    at = datetime.fromisoformat(f"2026-12-25 {start}").replace(tzinfo=zone).timestamp()
    for frame, seconds in frames:
        for _ in range(0, seconds, 2):
            kind, row = decode(f"R {datetime.fromtimestamp(at, zone):%Y-%m-%d %H:%M:%S} T  0.024: {frame}", zone, at)
            assert kind == "answer"
            out.append(row)
            at += 2
    return out


def test_the_field_test_is_proven_both_ways():
    there = recorded("15:33:42", (ZERO_27, 122), (PLUS_28, 10))
    assert proves(there, 0, 1)
    back = recorded("15:36:10", (PLUS_28, 122), (ZERO_28, 2), (ZERO_27, 10))
    assert proves(back, 1, 0)
    assert not proves(back[:62], 1, 0)     # only received


def test_both_matching_answers_must_be_within_the_window():
    baseline = [Answer(t, 0, 27) for t in range(-120, 1, 10)]
    assert proves(baseline + [Answer(29, 1, 28), Answer(30, 1, 28)], 0, 1)
    assert not proves(baseline + [Answer(29, 1, 28), Answer(58, 1, 28)], 0, 1)


def test_contradiction_cannot_be_repaired_by_two_later_matching_answers():
    baseline = [Answer(t, 0, 27) for t in range(-120, 1, 10)]
    step = [Answer(2, 1, 28), Answer(4, 1, 28)]
    assert proves(baseline + step, 0, 1)
    assert not proves(baseline + step + [Answer(5, 1, 27), Answer(6, 1, 28), Answer(8, 1, 28)], 0, 1)
