# Changelog · Performance card (native)

## [1.12.5] - Unreleased

### Fixed

- Settings fields are locked until the previous save and readback settle, so an accepted edit cannot be silently overwritten (#1936).
- A brief Home Assistant disconnect preserves unsaved settings for the same administrator and installation; a different account or installation clears the draft (#1937).

## [1.12.4] - Unreleased

### Fixed

- Settings restore saved checkbox values when cancelling and refresh translated settings after a language change; improve button and link contrast (#1911).
- Datasheet references use the exact model and valid COP points; invalid extremes no longer crash the reference calculation (#1910).
- Settings: no "default null" for a setting without a default (#1881).

## [1.12.3] - Unreleased

### Fixed

- Do not clear valid model profile fields when an incomplete number is entered; show measured cooling COP without a heating datasheet comparison.

## [1.12.2] - Unreleased

### Fixed

- Show unknown backup-heater state as unknown; withhold heating-capacity comparisons during negative thermal output.

## [1.12.1] - Unreleased

### Fixed

- Model-profile writes require a resolved entry and explicit administrator; old connection feedback cannot overwrite the current draft. Unknown model data-source labels remain escaped text instead of raw HTML attributes.

- Bind settings and diagnostics to the selected DCM installation; do not guess when device membership is ambiguous.

## [1.12.0] - Unreleased

### Added

- Says when the water has been far above its target for 10 minutes. The rooms may
  take less heat than the heat pump makes: check the fan coils and valves (#1632).

## [1.11.1] - Unreleased

### Added

- Polish: all texts of this card are now available in Polish (#1466).

## [1.11.0] - Unreleased

### Added

- Compare what the house needs on a cold day with what the heat pump can give.
- Say it when a manual compressor speed contradicts your own runs.

### Changed

- Show the backup heater instead of the static load.
- Name the source of the heat and the COP separately in the model profile, and show a calculated COP where the profile has none.

### Fixed

- Work out the maximum electrical power for the current weather and water temperature.
- Raise the other maximum-heat points when your own measurements show a higher maximum.
- Say that a hot-water run heats the tank, instead of comparing it with the house (#1568).

## [1.10.0] - Unreleased

### Added

- Explain how to compare steady heating with the displayed performance reference (#1474).

## [1.9.3] - 2026-12-20

### Fixed

- Show recent instrument readings independently while DCM waits for a complete measurement.

## [1.9.2] - Unreleased

### Added

- German (de) texts for settings and the live-data notes. (#1416)

## [1.9.1] - 2026-12-15

### Changed

- Match the Planner header and footer. Open setup and diagnostics from
  top-right Settings without changing the existing card actions (#1012).

## [1.9.0] - 2026-12-13

### Added

- A green badge next to the savings badge in the header bar (#641): for
  example *☀ 42 % green this month*, the heat pump's electricity that came
  from your own solar (directly or through the battery). Shown when the
  `solar` sensor has a value. Tap it for the sensor; the Reports card's
  **Solar** tab has the details. EN / NL / FR / IT.

## [1.8.0] - 2026-12-12

### Added

- A savings badge next to *Controlled by* in the header bar (#639): for
  example *📉 −8 % energy this month · COP +0.3*, against your own
  frozen baseline at the same weather. Shown only when the month (or else
  the season) is measured with medium or high confidence; orange when the
  heat pump used more. Tap it for the `savings` sensor; the Reports card's
  Savings tab has the details. EN / NL / FR / IT.

## [1.7.2] - 2026-12-06

### Fixed

- *At its limit* is judged on the last hour of settled heating, no longer
  on one reading (#623). A run's warm-up (on the reviewed installation half
  the runs needed 14 minutes or more, one in ten an hour) and the water
  after a defrost show *Near its limit*: the water is on its way, not short
  of capacity. The card reads the integration's window
  (`thermal_power_live` attribute `lwt_tracking`); an older integration
  falls back to the run age and the last defrost.

## [1.7.1] - 2026-12-05

### Fixed

- The backup heater during a defrost and while the water recovers (up to
  35 minutes after the defrost started) shows *Defrost*, not *Backup heater
  on* (#596): part of a normal defrost, not a capacity problem.

## [1.7.0] - 2026-12-05

### Added

- A badge next to **⚙ Setup** says who controls the heat pump once an
  automation uses a Daikin Cycle ML blueprint (#574): 🤖 *Controlled by
  N blueprint(s)*, ✋ *Manual control*, orange when a blueprint needs a look
  or a setting it controls was changed by hand. Tap it for the Control
  sensor; the Efficiency card's Control tab has the details and the on / off
  switches.

## [1.6.1] - 2026-12-05

### Fixed

- Diagnostics **Download** (#572): the file is named
  `daikin_cycle_ml_diagnostics_<date>_<time>.json` (for example
  `..._2026-12-05_1430.json`). In the Home Assistant Android app it was
  saved under a random name; the app now gets the file with this name.

## [1.6.0] - 2026-12-05

### Added

- **Setup** tab (#588): versions, the status of every input the card
  needs with what to do when one is missing, the rules and numbers it
  judges by, its own Configure settings (an administrator can save them),
  links to the docs, a prefilled bug report and the diagnostics buttons
  (moved here from the bottom of the card). EN / NL / FR / IT.

## [1.5.0] - 2026-11-29

### Added

- **Italian** (`language: it`, or Home Assistant in Italian), contributed
  by a user (#543). The visual editor offers *Italiano*; the card finds its
  entities when their IDs were created in Italian; the diagnostics
  download speaks Italian too.
- Italian loads, profile and verdict texts; numbers in the Italian format (`5,2`).

## [1.4.1] - 2026-11-29

### Fixed

- Home Assistant 2026.8+ device registry: the card finds its heat pump's
  configuration entry through the device's `config_entry_id` first, the old
  `config_entries` list only as a fallback. The list is removed in Home
  Assistant 2027.8 and child devices never have it; the diagnostics
  download and the services the card calls keep working.

## [1.4.0] - 2026-11-28

### Added

- **House line** (#495): once the integration has measured the heat loss
  of the house, the card shows what the house needs at today's outdoor
  temperature next to what the heat pump gives now.

## [1.3.0] - 2026-11-22

### Added

- **Diagnostics for a bug report** at the bottom of the card: *Download*
  saves `daikin_cycle_ml_diagnostics.json`, *Copy* puts it on the
  clipboard to paste into an issue. It is the same file as Home Assistant's
  "Download diagnostics" for the heat pump this card shows, without the list
  of every other custom integration Home Assistant adds. Needs an
  administrator account (as Home Assistant's own download).

## [1.2.2] - 2026-11-22

### Fixed

- With several heat pumps on one Home Assistant (one Daikin Cycle ML
  entry each) and no `device_id` in the card, each sensor was looked up on
  its own, so one card could mix two heat pumps. All sensors now come from
  one heat pump (the first one found); `device_id` picks another.
- With more than one Daikin Cycle ML entry, saving the model profile from
  the card failed ("3 Daikin Cycle ML integrations are set up: choose one
  with entry_id"). The card now names the entry of the heat pump it shows.

## [1.2.1] - 2026-11-22

### Fixed

- The page no longer jumps back to the top when a sensor updates: the
  card updates only what changed instead of drawing itself again from
  scratch, so the scroll position, the focus and the open view stay
  (#488).
- A number typed in the profile table is no longer wiped by a sensor
  update; the add-point row empties after the point is saved.
- The compressor dial showed 0 % at 8 rps under a learned minimum of
  10.4 rps: it now runs from 0 rps to the maximum (8 of 62 rps = 13 %)
  (#491).
- "Compressor minimum" only accepted 10 or 11 when its value was 10.4:
  every profile field takes decimals (#491).
- The add-point row has examples (−7, 35, kW, COP) and a line that says
  what to fill in (#491).

## [1.2.0] - 2026-11-21

### Fixed

- An EPRA12 at -1 °C / 30 °C making 5.7 kW at 36 rps showed 104 %, "NO
  HEADROOM" and "the backup heater has to help". Daikin's datasheet
  capacities are rating points, not the maximum: the maximum heat is now
  estimated from Daikin's maximum at A7/W35 (else the nominal kW), with
  the datasheet and learned capacities as a minimum, for every model
  (#478). The same case now shows about 62 % and 3.5 kW in reserve.
- "At its limit" only when the water stays more than 2 K below its target
  at a confirmed top speed; the backup heater comes from its own signal
  ("backup heater on while the heat pump has reserve").
- Heat above the maximum raises the maximum to what the unit does.

### Changed

- Dials: **Capacity used**, **Electrical power** (against Daikin's maximum
  power input where published), **COP vs rating point**; the learned
  compressor maximum reads "highest speed seen so far"; source chip
  **Estimate** in the model profile; reserve instead of headroom.
- Three README images: phone, model profile, dark.

## [1.1.0] - 2026-11-21

### Added

- Maximum heat learned from your own runs at full speed for conditions
  the datasheet does not list: the thermal dial says "Learned from your
  runs at full speed", the profile shows the Learned chip with the
  number of samples (#473).

### Changed

- Every datasheet capacity is the maximum heat, also on the Hydrosplit
  EPRA; the nominal kW is only used when the datasheet has no capacity
  (#473).

## [1.0.1] - 2026-11-21

### Fixed

- The maximum heat comes from the datasheet when it lists full-capacity
  points (ERLA, EDLA, ERGA, EBLA, EBLQ, EVLQ), otherwise from the nominal
  kW at A7/W35, so the thermal and electrical dials work without typing
  anything (integration fix, #467). On a part-load datasheet (Hydrosplit
  EPRA) the thermal dial says it compares against the nominal capacity.
- Compressor dial without a known speed range shows only the speed.

## [1.0.0] - 2026-11-21

### Added

- First version (#467): thermal load, compressor speed and electrical
  load against the limits of the model chosen in setup at the current
  outdoor and water temperature; COP against the datasheet; headroom
  before the backup heater; verdict.
- Model profile on the card: fill in or adjust the maximum heat and spec
  COP per point and the compressor range, saved in the integration
  (service `set_model_profile`) and used everywhere; source per value.
- English, Dutch and French; dark mode; phone, tablet and desktop widths
  (tested at 360 to 1920 px).
