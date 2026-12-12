# Changelog: Smart hot water (boost)

## [1.0.0] - 2026-12-12

- First version (#642 PR 2): a boost in a warmer slot before the reheats
  of the next 24 h (Onecta schedule or learned pattern, forecast,
  hot-water COP of own runs). Onecta water heater *performance*, P1/P2 DHW
  boost switch, ESPAltherma hot-water target (+5 K, re-sent every 2
  minutes) or powerful switch, or only a message. Stops when the tank is
  near its setpoint, during a defrost and at the capacity limit. Advise /
  Ask / Act with the #653 act gate.
