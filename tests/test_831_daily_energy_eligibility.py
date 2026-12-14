"""Only explicit complete, time-matched evidence qualifies."""
from dataclasses import replace
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

import pytest

from custom_components.daikin_cycle_ml.engine.daily_energy_eligibility import DayEvidence, abstention


def _proof(lo=0., hi=24 * 3600.):
    return DayEvidence(bounds=(lo, hi), finalised=True, classification=((lo, hi),),
                       heating=((lo + 60, lo + 120),), electricity=((lo + 60, lo + 120),),
                       thermal=((lo + 60, lo + 120),), gas_absent=True, buh_absent=True,
                       confounders_absent=True, continuous_configuration=True, configuration_epoch="epoch")


@pytest.mark.parametrize(("zone", "day", "hours"), [
    ("Europe/Brussels", "2026-03-29", 23),
    ("Europe/Brussels", "2026-10-25", 25),
    ("Asia/Kolkata", "2026-10-25", 24),
])
def test_exact_local_day_and_fragmented_matching(zone, day, hours):
    start = datetime.fromisoformat(day).replace(tzinfo=ZoneInfo(zone))
    lo, hi = start.timestamp(), (start + timedelta(days=1)).timestamp()
    assert hi - lo == hours * 3600
    proof = replace(_proof(lo, hi), electricity=((lo+60, lo+90), (lo+90, lo+120)))
    assert abstention(proof, local_bounds=(lo, hi), reference_epoch="epoch") is None
    assert abstention(proof, local_bounds=(lo+3600, hi+3600),
                      reference_epoch="epoch") == "day_bounds_unverified"


@pytest.mark.parametrize(("change", "reason"), [
    ({"finalised": None}, "day_not_verified_final"),
    ({"bounds": None}, "day_bounds_unverified"),
    ({"bounds": (False, 86400)}, "day_bounds_unverified"),
    ({"finalised": 1}, "day_not_verified_final"),
    ({"gas_absent": None}, "gas_absence_unverified"),
    ({"gas_absent": False}, "gas_absence_unverified"),
    ({"buh_absent": False}, "backup_heat_absence_unverified"),
    ({"confounders_absent": None}, "confounding_heat_unverified"),
    ({"continuous_configuration": None}, "configuration_continuity_unverified"),
    ({"configuration_epoch": "changed"}, "configuration_continuity_unverified"),
    ({"classification": ((0, 100), (101, 86400))}, "incomplete_operating_coverage"),
    ({"classification": ((0, 500), (499, 86400))}, "incomplete_operating_coverage"),
    ({"classification": None}, "incomplete_operating_coverage"),
    ({"heating": None}, "unverified_heating_windows"),
    ({"heating": ()}, "no_observed_space_heating"),
    ({"electricity": ((61, 121),)}, "incomplete_matched_meter_coverage"),  # equal duration, wrong time
    ({"electricity": ((60, 90), (91, 120))}, "incomplete_matched_meter_coverage"),
    ({"electricity": ((60, 120), (121, 86500))}, "incomplete_matched_meter_coverage"),
    ({"electricity": ((-1, 120),)}, "incomplete_matched_meter_coverage"),
    ({"thermal": None}, "incomplete_matched_thermal_coverage"),
    ({"thermal": ((60, float("inf")),)}, "incomplete_matched_thermal_coverage"),
    ({"thermal": ((120, 60),)}, "incomplete_matched_thermal_coverage"),
])
def test_abstention(change, reason):
    assert abstention(replace(_proof(), **change), local_bounds=(0, 86400), reference_epoch="epoch") == reason


@pytest.mark.parametrize("epoch", [None, "", "  "])
def test_unknown_reference_epoch_is_not_proof(epoch):
    assert abstention(_proof(), local_bounds=(0, 86400),
                      reference_epoch=epoch) == "configuration_continuity_unverified"


def test_invalid_day_bounds():
    assert abstention(_proof(), local_bounds=(False, 86400), reference_epoch="epoch") == "day_bounds_unverified"
