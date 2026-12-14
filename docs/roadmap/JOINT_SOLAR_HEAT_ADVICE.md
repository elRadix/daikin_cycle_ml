# Joint space heat and DHW advice

This is the bounded, read-only planning and replay core for beta issue #894.
It returns one next action in an ordered recommendation. It cannot change
Home Assistant, queue requests, acquire an actuator, or replace a normal
schedule itself. The one-off request queue and device readiness are separate.

Inputs must already establish:

- Fresh tank reserve, useful-energy conversion, covered weekday/weekend
  demand (including genuinely observed quiet days), standing loss, a reserve
  buffer and the next plausible replenishment boundary. Sparse histories
  should withhold the candidate, not become zero draws.
- A supported real DHW target with its temperature-specific COP and useful
  delivery bound for the whole candidate window. These facts are not inferred
  from an enable switch. The recommendation considers cumulative demand and
  chooses the lowest supported target that supplies the equivalent reserve.
- A calibrated room headroom and lag estimate, proving heat delivered now
  survives long enough to displace the same later load. It cannot boost an
  already comfortable room just to spend surplus. Space preheat needs usable
  remaining PV after house and battery allocations, no predicted increase
  in electrical energy, and a cheaper equal-comfort comparison.
- Absolute, non-overlapping forecast windows with residual PV and buy/sell
  rates. Export foregone is counted as a cost; missing PV/price stays
  unknown. Do not feed stale numbers back as a zero-cost estimate.
- Verified protections, native and manual run state, plus any active hold,
  minimum run and rest settings. The caller must fail closed on missing
  state, disinfection, cooling, unsafe equipment state or unclear
  ownership. An active reheat prevents a new recommendation until a fresh
  reserve measurement is available; elapsed slot time is not completion.

In replay, each plan starts with the same known reserve. Held-out draw events
are not used to select the plan. Simulated heat delivery is bounded by the
planned heat quantity and target, so unexpected draws cannot create heat.
Native and single-purpose schedules are provided explicitly, including the
normal delayed room block for like-for-like comparison where supported.
Replay reports estimated electricity, import, residual export, energy cost,
starts/mode changes and unserved or buffered hot-water demand separately.
Backup energy remains unknown, and the room displacement estimate is not a
measured comfort outcome.

The tests cover synthetic scenarios. The live Planner attaches a withheld reason
only for recognized tank and solar setups. This reason does not replace the
existing Planner timeline or present a joint schedule. Connecting the core
to qualified live signals, validating held-out public data for matched comparison, verifying
device-specific actuator behavior, and benchmarking comfort or savings on a
real installation remain separate. No runtime owner or new action is enabled.
