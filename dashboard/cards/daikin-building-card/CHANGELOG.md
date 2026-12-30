# Changelog · Building card (native)

## [1.12.17] - Unreleased

### Fixed

- Settings fields are locked until the previous save and readback settle, so an accepted edit cannot be silently overwritten (#1936).
- A brief Home Assistant disconnect preserves unsaved settings for the same administrator and installation; a different account or installation clears the draft (#1937).

## [1.12.16] - Unreleased

### Fixed

- Interactive diagram hotspots expose their measured values and keyboard-operable controls; heat-flow rows have larger touch targets.
- Settings restore saved checkbox values when cancelling and refresh translated settings after a language change; improve button, link and thermal-balance contrast (#1911).
- The measured peak is "19 % below" the calculation, no longer "-19 % below"; the room text leaves out an unknown solar gain (#1881).
- Settings: no "default null" for a setting without a default (#1881).

## [1.12.15] - Unreleased

### Fixed

- Live: the electricity used today is always shown. How much of the day is measured moved to the explanation behind a tap (#1879).

## [1.12.14] - Unreleased

### Fixed

- Thermal battery: with only radiators or fan coils the texts speak of the house, not of a floor (#1873).

## [1.12.13] - Unreleased

### Fixed

- Reject incomplete numeric input instead of silently clearing a saved building profile field.

## [Unreleased]

## [1.12.12] - Unreleased

### Fixed

- PV power uses the stated unit; unknown equipment status is not zero consumption. Keyboard tabs expose focus and linked panels.

## [1.12.11] - Unreleased

### Fixed

- The home-profile editor uses the entity's verified entry rather than the first device entry, withholds ambiguous saves, and retires drafts and pending messages on a disconnected session.

- Bind settings and diagnostics to the selected DCM installation; do not guess when device membership is ambiguous.

## [1.12.10] - Unreleased

### Fixed

- *Space heating · today so far*: the measured electricity and heat no longer disappear for the rest of the day after one missed report. They show from 90 % measured on, with that percentage (#1736).

## [1.12.9] - Unreleased

### Changed

- Space-heating-only day view: separate electricity, net heat and expected heat demand, independent heating-only today/tomorrow forecasts, no domestic hot-water or cooling totals in the building view. Unknown split or incomplete day coverage is withheld. The live building animation no longer shows tank or cooling flow as room heat (#1730).

## [1.12.8] - Unreleased

### Fixed

- Night picture with underfloor heating: the percentage of the thermal battery was pale text on a white label in the light theme. It now has the normal text colour (#1675).
- *Electricity today so far*: heating also has a number on the day of an update (#1675).

## [1.12.7] - Unreleased

### Changed

- A tank disinfection run or a day with many showers no longer reads as heating far above expected: *Electricity today so far* shows heating and hot water apart. The percentage judges heating only; hot water stands next to a normal day (#1663).

## [1.12.6] - Unreleased

### Added

- Polish: all texts of this card are now available in Polish (#1466).

## [1.12.5] - 2026-12-23

### Added

- Days left out now show *Heating was off* when the unit gave no heat all day.
  Before, they read *Heat measured less than 90 % of the day* (#1513).

## [1.12.4] - 2026-12-23

### Fixed

- Say "Hot water" instead of "Compressor off" while the heat goes to the tank (#1566).
- Show the steady nights as a lower limit of the heat loss, without the internal gains (#1566).

### Fixed

- Keep missing electrical draw distinct from reported zero in the solar popup; show a coverage percentage only when draw is positive (#1501).

## [1.12.3] - 2026-12-20

### Fixed

- Show recent instrument readings independently while DCM waits for a complete measurement.

## [1.12.2] - Unreleased

### Added

- German (de) texts for the house-loss guidance, area check and live heat balance. (#1416)

## [1.12.1] - 2026-12-17

### Fixed

- Keep Building Profile save feedback and drafts with their selected
  installation. Late responses no longer clear another save (#1058).

## [1.12.0] - 2026-12-17

### Added

- Profile explains which rooms count towards whole-home floor area and
  how cooler rooms affect comparisons between homes (#632).

## [1.11.1] - 2026-12-15

### Changed

- Match the Planner header and footer. Open setup and diagnostics from
  top-right Settings without changing the existing card actions (#1012).

## [1.11.0] - 2026-12-14

### Added

- Show a labeled datasheet turnover estimate on the Battery tab for
  verified ERLQ004/006/008CAV3 models until measured evidence is available.
  The estimate does not change automation thresholds (#631).

## [1.10.0] - 2026-12-14

### Changed

- Show the heated floor area used for peak load, with a Profile shortcut
  when the area or load density looks implausible. In that case the
  insulation class is hidden. Explain provisional and noisy heat-loss
  results in EN / NL / FR / IT (#632).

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

## [1.7.2] - 2026-12-12

### Added

- Thermal battery tab: **Your house cools 1 °C in about ... h** with the
  heating off, learned from night cooling (#655, appears after 3 nights;
  needs a room sensor).
- Radiator and mixed homes: **Keeps the room warm for** now comes from the
  whole house's stored heat (walls, floors, furniture) and the text says the
  house gives back its heat, not the floor; the Live tab pop-up too.

## [1.7.1] - 2026-12-12

### Added

- **Floor heating area** in the Profile tab (#655): only the floor with
  heating pipes, for a mixed house (radiators plus a heated kitchen floor)
  or a partly heated floor. Set, it replaces the heated floor area x the
  emitter share in the floor battery; 0 = not set.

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

## [1.5.2] - 2026-12-05

### Fixed

- **Profile** tab (#571): a saved profile is now used and shown again (the
  integration reloads after *Save*; it did not before). The tab is the
  Configure → Home profile form: the same eleven fields in its order, the
  *Weather forecast* included, under four headings (Home, Heating, Design
  and installer, Sensors and forecast). Empty number fields show the value
  used instead (design -7 °C, indoor 20 °C). EN / NL / FR / IT.
- **Overview** / **Heat loss**: a negative heat loss from a fit of a few
  days is no longer shown as the learning value.

## [1.5.1] - 2026-12-05

### Added

- **Live** tab, below *Today so far*: a note when no weather forecast is set up (#585). Without one
  the rest of today and tomorrow are forecast from today's weather, which
  is 20-25 % off in a warming or cooling week. The note names a free source
  (Open-Meteo Enhanced: no account, no API key) and where to choose it
  (Configure → Home profile → Weather forecast). A weather entity that could
  not be read gets its own note. EN / NL / FR / IT.

## [1.5.0] - 2026-11-29

### Added

- **Live** tab: a *Today so far* row (#547), with the electricity used
  against what the house and the weather called for by now (the bar and the
  expected mark, the difference in %), and the expected total for today and
  tomorrow. Tap it for the explanation: how it is computed, tomorrow's
  outdoor temperature, the forecast source and its confidence. Needs the
  Heat forecast sensor of Daikin Cycle ML.

## [1.4.0] - 2026-11-29

### Added

- **Live** tab (first and default): a cross-section of the house as it runs
  now. The outdoor unit (green while the sun covers it, compressor speed at
  the fan, model, ΔT and flow), the water to the heat emitters (underfloor
  loops in section with a pulse along them, radiators, fan coils, mixed, or
  two storeys with `upstairs`), heat loss through the roof and insulated
  walls, the floor battery, solar panels with the sun beaming to them
  (`pv_entity`), a gas boiler's chimney (hybrid unit or `boiler: on`) and a
  night sky after sunset (`night`). Every part, tile and bar opens an
  explanation (EN / NL / FR / IT), also with Enter. The tiles show the
  Overview's figures (heat loss ± uncertainty or learning, peak load, W/m²
  with the class).
- Options `emitters`, `upstairs`, `pv_entity`, `boiler`, `night` in the
  visual editor.

## [1.3.0] - 2026-11-29

### Added

- **Italian** (`language: it`, or Home Assistant in Italian), contributed
  by a user (#543). The visual editor offers *Italiano*; the card finds its
  entities when their IDs were created in Italian; the diagnostics
  download speaks Italian too.

## [1.2.2] - 2026-11-29

### Fixed

- Home Assistant 2026.8+ device registry: the card finds its heat pump's
  configuration entry through the device's `config_entry_id` first, the old
  `config_entries` list only as a fallback. The list is removed in Home
  Assistant 2027.8 and child devices never have it; the diagnostics
  download and the services the card calls keep working.

## [1.2.1] - 2026-11-28

### Fixed

- **Heat loss** tab: while the heat loss is learning, only the provisional
  value, the valid days and the days left out are shown (no gains, sun
  gain, r² or heating limit from a fit over a few days).
- **Overview**: *Per m²* with the floor area set says it waits for the
  measured heat loss instead of asking to set the area.
- **Degree days**: no *Same period last season* row in the first season.
- **Floor battery**: the "not ready" note says how many valid days are in.

## [1.2.0] - 2026-11-28

### Added

- **Profile** tab is a form: change the home profile on the card and save
  it (service `set_home_profile`), including the new *Outdoor sensor* and
  *Room temperature from*.
- **Heat loss** tab: days rebuilt from history are rings, days measured
  less than 95 % are paler (with a legend); the steady-night check next to
  the daily fit.
- **Degree days** tab: the same period last season, and this season's
  degree days against last season's.
- Every tab links to its section of the guide (docs/BUILDING.md).

### Changed

- **Thermal battery** tab: the turnover point is now the outdoor
  temperature where the lowest compressor speed gives more heat than the
  house needs (learned from your runs); the heating limit is shown next to
  it.

## [1.1.0] - 2026-11-28

### Added

- **Thermal battery** tab (#495): the heat stored in the screed of an
  underfloor system shown as a battery in the house, the live heat balance
  (heat pump in against what the house loses), how long the floor keeps the
  room warm, the turnover point and the state (charging, full, compressor
  off), with a sentence on what it means. Design from the #495 discussion.

## [1.0.0] - 2026-11-28

### Added

- First version (#495): the heat loss of the house measured from the heat
  pump's own data, the peak load at the design temperature, W/m² and the
  insulation class and the installer's calculation against the measured
  peak.
- Tabs: Overview, Heat loss (every valid day with the fitted line, the fit
  and the days left out), Degree days (today, yesterday, season, heat per
  degree day) and Profile.
- English, Dutch and French; light and dark; visual editor; several heat
  pumps (choose one); Diagnostics for a bug report.
