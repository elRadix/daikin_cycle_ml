"""Duration provenance is deliberately not a reconstruction of paired heat."""
from custom_components.daikin_cycle_ml.engine.daily_energy_eligibility import DayEvidence, abstention
from custom_components.daikin_cycle_ml.engine.energy_evidence import add, load


def test_equal_source_duration_marginals_do_not_identify_paired_intervals():
    # One history had overlapping observations; the other never had a pair.
    paired = add(add(None, 30, 86400, 60, "meter", "flow_dt"),
                 30, 86400, 120, "unverified", "unverified")
    disjoint = add(add(None, 30, 86400, 60, "meter", "unverified"),
                   30, 86400, 120, "unverified", "flow_dt")
    assert load(paired) == load(disjoint)
    # Even granting independent day and configuration declarations, retain
    # unknown paired coverage rather than promote either marginal total.
    proof = DayEvidence(
        bounds=(0, 86400), finalised=True, classification=((0, 86400),),
        heating=((30, 60), (90, 120)), gas_absent=True, buh_absent=True,
        confounders_absent=True, continuous_configuration=True, configuration_epoch="epoch",
    )
    assert abstention(proof, local_bounds=(0, 86400),
                      reference_epoch="epoch") == "incomplete_matched_meter_coverage"
