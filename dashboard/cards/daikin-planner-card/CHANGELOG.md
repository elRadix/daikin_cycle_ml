# Changelog · Planner card (native)

## [1.0.0] - 2026-12-12

### Added

- First version (#652): today on one time axis. Lanes for the import price
  (cheap / normal / dear hours), solar forecast, outdoor temperature, hot
  water tank, the heat pump's planned power, today's runs and the plan.
  Measured before the now line, forecast and plan after it (dashed).
- Tap an hour for its values (price, sun, outside, tank, planned power and
  room temperature, runs, plan).
- Tiles: the next planned action with its saving, today's modelled saving,
  the price now and the cheapest hours left.
- Plan tab: every action (hot water moved to a cheaper hour, pre-heat,
  coast) with why, the expected saving and its basis (`modelled`), plus the
  cheap, dear, sunny and mild bands.
- Savings tab per blueprint (week, month, season, total), shown once a
  blueprint has a ledger.
- Setup tab with the energy inputs from the energy auto-detect (#658):
  import price, feed-in price, solar forecast and hot-water tank, where
  each was found, their settings (price sensors, tank litres) and links to
  the Energy dashboard settings and Configure → Energy.
- Diagnostics export, EN / NL / FR / IT, dark mode, a narrower
  timeline with larger labels on a phone.
