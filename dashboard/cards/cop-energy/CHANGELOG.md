# Changelog — COP & Energy Card

## [Unreleased]

### Fixed

- The model, family and refrigerant of an imported datasheet are shown as text, never as HTML. Paste the card again to get this (#1637).
- Show unavailable live electrical draw and COP as unknown. Keep reported zero and omit the power split when readings cannot support it (#1501).

## [1.1.1] - 2026-12-19

### Added

- German follows the Home Assistant language automatically. Set `lang_override: de` to select it explicitly.

## [1.1.0] — 2026-11-19

### Changed (all cards, #427)
- One header for every card: icon, title with the heat pump model, and
  a subtitle with family, power and refrigerant (button-card; the
  mushroom-template-card header and its Jinja are gone, mushroom is no
  longer needed)
- One `variables:` block in the header (`variables: &dcm`), reused by
  every part of the card (`variables: *dcm`): `lang_override`,
  `theme_override`, `show_help`. Variables on the outer stack-in-card
  never reached the cards
- One language rule: `lang_override`, then the HA UI language, then the
  integration language, then English (English, Dutch, French)
- One palette with dark mode: `theme_override: auto` follows the HA dark
  mode; dark backgrounds and light text, readable status colours
- Numbers use the decimal separator of the HA number format

### Changed
- `theme_override` now defaults to `auto` (was `light`) and takes the
  shared dark mode
### Fixed
- "Flow" translated (Debiet / Débit)

## [1.0.0]

Card as shipped before this changelog (see the main
[CHANGELOG](../../../CHANGELOG.md) for its history).
