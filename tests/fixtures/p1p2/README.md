# P1/P2 fixtures

`template_evlq08cv3_hybrid.json` is a synthetic Altherma R Hybrid bridge
template, not a diagnostics export or a replay of a household's history.
A reviewed diagnostic establishes the equipment family and the available
capabilities: a saved P1/P2 role map, trusted gas-boiler demand, compressor
on/off and speed, a defrost flag, flow and water/outdoor temperatures,
bridge power, and no DHW tank. The detector sees normalized bridge states.

The template uses invented entity names, dates, readings and intervals.
Its simulated sequence covers steady heat-pump operation, co-firing,
boiler-assisted defrost (including compressor off), recovery, and a
separate gas-only takeover. A simulated tank-valve flag and disconnected
probe test that a no-tank installation does not produce false DHW mode.
No uploaded export, site values, household timestamps or identifiers are
stored here. The test verifies integration behavior, not physical unit
timing, delivered heat, or field COP.
