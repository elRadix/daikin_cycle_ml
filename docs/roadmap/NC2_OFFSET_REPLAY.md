# NC2 Comfort Trim simulation

The recorded Onecta 6.2.1 weather-dependent ETVX12S23EJ6V fixture
supplies a −2 K offset, the selector bounds and step. The clock, entry,
owner, subsequent temperatures, grants, device responses, readiness and
budget are synthetic. No runtime service calls the replay.

The read-only candidate in engine/native_trim_advice.py accepts a manual
fixed room target with an explicit Onecta number. It requires fresh steady
heating and checks the current offset, supported grid, water limits,
deadband, cooldown and reversal veto. Unsupported preferences abstain.
The test compares both directions, neutral demand, a water limit and
defrost against the installed 1.9.3 blueprint in advice mode.

Run the simulation from the repository root with
`pytest --no-cov tests/test_1086_nc2_trim.py`. The two test principals
exercise scoped Ask and opt-in Act. Neither is derived from imported mode.
Both use the same detached gateway, durable journal and independent fake
endpoint. A lost transport acknowledgement alone cannot cause a retry.
Only a fresh observation can confirm the step. Returning to the original
offset needs a separate permit and an earmarked budget. The journal
retains an unresolved return when the last observation disagrees.

No other offset, curve, cap or device is qualified. This test cannot
prove physical pairing, actual compressor response, the behavior of an
offline bridge, permission to transfer control or field recovery.
Keep native control Off and the existing automation unchanged.
