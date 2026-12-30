# Changelog · Reports card (native)

## [1.9.25] - Unreleased

### Fixed

- Settings fields are locked until the previous save and readback settle, so an accepted edit cannot be silently overwritten (#1936).
- A brief Home Assistant disconnect preserves unsaved settings for the same administrator and installation; a different account or installation clears the draft (#1937).

## [1.9.24] - Unreleased

### Fixed

- Historical reports are displayed from stored results without a rebuild or savings-ledger migration.
- Explain missing comparable function savings instead of presenting an unsupported split (#1887).

## [1.9.23] - Unreleased

### Changed

- Times always show 24 hours, also in English (#1912).

### Fixed

- Settings restore the saved checkbox values when cancelling and refresh translated settings; improved explanation-link contrast (#1911).
- Hybrid heat and COP are withheld when shared heat cannot be attributed reliably; electricity continues to be counted (#1910).

## [1.9.22] - Unreleased

### Changed

- Savings: three lines that add up, in kWh and money: by the DCM functions, outside the DCM functions and the whole heat pump. The Planner shows the same three (#1887).

## [1.9.21] - Unreleased

### Changed

- Savings always shows the saved kWh, with how certain it is. It said "No measurable difference" or "Collecting" before (#1885).

## [1.9.20] - Unreleased

### Changed

- Savings counts the heat that was not needed because the room stayed cooler while DCM controls the heating, on its own line (#1883).

## [1.9.19] - Unreleased

### Fixed

- The Solar tab shows the known days of a period with missing meter readings, with how many days that is (#1869).

## [1.9.18] - Unreleased

### Fixed

- Retain the requested date range in a slow report response even across midnight, refresh auxiliary solar and savings readings immediately, and represent gaps and fractional chart ticks accurately.
- Shared setup does not send settings while disconnected, does not clear a setting when number input is invalid, and hides savings when its source is unavailable.

## [1.9.17] - Unreleased

### Fixed

- Keep completed reports bound to their requested filters; expose loading while selecting another period. Negative-only graphs include zero and tabs support keyboard navigation.

## [1.9.16] - Unreleased

### Fixed

- Report requests use the entity's owning entry and withhold ambiguous data; changing the card configuration immediately fetches a new report.

- Bind settings and diagnostics to the selected DCM installation; do not guess when device membership is ambiguous.

## [1.9.15] - Unreleased

### Fixed

- *Savings*: judged days are counted as "with a function in control", "mixed" or "without control" (#1822).

## [1.9.14] - Unreleased

### Fixed

- *Solar*: "Saved on electricity" shows the amount again for days whose import and export prices were recorded in your
  currency, and names the number of days left out (#1814).

## [1.9.13] - Unreleased

### Added

- Polish: all texts of this card are now available in Polish (#1466).

## [1.9.12] - Unreleased

### Changed

- Texts speak of functions instead of blueprints where DCM itself is meant (#1578).

## [1.9.11] - Unreleased

### Fixed

- Compare shows the difference in °C or points for temperatures and shares,
  not a percentage of a percentage (#1557).
- Today's report says that the day is still running and is not judged
  against a full day (#1557).
- The badge shows whether DCM's own control is on, holds a confirmed change or
  waits for confirmation. It said "Manual control" (#1557).

## [1.9.10] - Unreleased

### Added

- German (de) texts for savings, solar, heat-pump-or-boiler and the new alert types; German entity names are recognised. (#1416)

### Fixed

- Leave visible gaps in Reports charts when no hourly or daily observation was recorded, instead of joining the surrounding measurements (#1502).
- Show that Reports is waiting for Home Assistant during a disconnect and
  retry immediately on reconnect, without accepting earlier replies.

## [1.9.5] - 2026-12-15

### Changed

- Match the Planner header and footer. Open setup and diagnostics from
  top-right Settings without changing the existing card actions (#1012).

## [1.9.4] - 2026-12-15

### Fixed

- Show missing solar meter coverage as unavailable, not zero measured
  generation or a zero green share. Recheck incomplete days when
  Recorder data returns (#959).

## [1.9.3] - 2026-12-14

### Fixed

- Explain why the report omitted heat when boiler heat could not be
  separated from heat-pump output (#759).

Merged from main (1.6.4) into the beta card.

## [1.9.2] - 2026-12-14

### Fixed

- Setup follows the selected heat pump. Changing it discards the old
  device's settings draft, and the Control badge no longer points at a
  different heat pump when the selected one has no Control sensor (#699).

Merged from main (1.6.3) into the beta card.

## [1.9.1] - 2026-12-13

### Fixed

- Day charts show the heat pump's local clock time, distinguish repeated
  autumn hours by UTC offset, and include late buckets in fractional-offset
  time zones (#677).
- Outdoor temperature extrema remain the coldest and warmest values when
  modes are combined (#677). Both from Reports card 1.6.2 on main.

## [1.9.0] - 2026-12-13

### Added

- Savings tab, hybrids only (#644): **Heat pump or boiler**. What a kWh of
  heat costs now from the heat pump and from the boiler, which one is
  cheaper and the break-even COP; for this week, month or year (the
  month for a day or a range) the share of the heat that came from the
  cheaper source and what running the dearer one cost, the heat and cost
  per source. Shown when the `heat_source_cost` sensor exists; a hint
  when the gas or electricity price is missing. EN / NL / FR / IT.
- The best switch-over temperature for your prices (#644 PR 3) and, when
  a P1/P2 bridge reads it, whether to lower or raise the unit's own
  switch-over (field setting C-03).

## [1.8.0] - 2026-12-13

### Added

- A green badge next to the savings badge in the header bar (#641): for
  example *☀ 42 % green this month*, the heat pump's electricity that came
  from your own solar (directly or through the battery). Shown when the
  `solar` sensor has a value. Tap it for the sensor; the Reports card's
  **Solar** tab has the details. EN / NL / FR / IT.
- **Solar** tab (#641): the share of the heat pump's electricity that was
  your own solar, straight from the panels, through the battery and from
  the grid, what was fed in and its value; per day own solar against the
  total, the best solar days, today's solar plan (forecast, used, spare
  and the boost window), whether the forecast learning is ready, the
  counting mode, and without a Solar boost blueprint what yesterday's
  exported solar could have done. The badge opens this tab.
- Savings tab: the green share of the same days (#639).
- `default_tab: solar`.

## [1.7.0] - 2026-12-12

### Added

- **Savings** tab (#639): the period's electricity against the frozen
  baseline of your own history at the same weather. *Collecting*, *No
  measurable difference* or the saved kWh and per cent with the
  confidence (a figure only at medium or high confidence); expected and
  used kWh, COP now and of the baseline, starts and backup-heater minutes
  avoided, the extra for a warmer room, the days under a blueprint, mixed
  or manual; per day the saving and the running total, the best and
  weakest day, the days not judged with the reason, the total since the
  baseline. Reads `get_report` and the `savings` sensor. EN / NL / FR / IT.
- A savings badge next to *Controlled by* in the header bar (#639): for
  example *📉 −8 % energy this month · COP +0.3*, against your own
  frozen baseline at the same weather. Shown only when the month (or else
  the season) is measured with medium or high confidence; orange when the
  heat pump used more. Tap it for the `savings` sensor; the Reports card's
  Savings tab has the details. EN / NL / FR / IT.

## [1.6.1] - 2026-12-05

### Fixed

- Events tab: backup-heater time during defrosts shows on its own line
  (*of which in defrosts*) and the graded *Backup heater share (outside
  defrosts)* leaves it out (#596): heating the water during a defrost is
  part of a normal defrost, not a reason to act. EN / NL / FR / IT.

## [1.6.0] - 2026-12-05

### Added

- A badge next to **⚙ Setup** says who controls the heat pump once an
  automation uses a Daikin Cycle ML blueprint (#574): 🤖 *Controlled by
  N blueprint(s)*, ✋ *Manual control*, orange when a blueprint needs a look
  or a setting it controls was changed by hand. Tap it for the Control
  sensor; the Efficiency card's Control tab has the details and the on / off
  switches.

## [1.5.1] - 2026-12-05

### Fixed

- Diagnostics **Download** (#572): the file is named
  `daikin_cycle_ml_diagnostics_<date>_<time>.json` (for example
  `..._2026-12-05_1430.json`). In the Home Assistant Android app it was
  saved under a random name; the app now gets the file with this name.

## [1.5.0] - 2026-12-05

### Added

- **Setup** tab (#588): versions, the status of every input the card
  needs with what to do when one is missing, the rules and numbers it
  judges by, its own Configure settings (an administrator can save them),
  links to the docs, a prefilled bug report and the diagnostics buttons
  (moved here from the bottom of the card). EN / NL / FR / IT.

## [1.4.1] - 2026-12-05

### Added

- **Heat loss & forecast** tab: a note when no weather forecast is set up (#585). Without one
  the rest of today and tomorrow are forecast from today's weather, which
  is 20-25 % off in a warming or cooling week. The note names a free source
  (Open-Meteo Enhanced: no account, no API key) and where to choose it
  (Configure → Home profile → Weather forecast). A weather entity that could
  not be read gets its own note. EN / NL / FR / IT.

## [1.4.0] - 2026-11-29

### Added

- **Heat loss & forecast** tab (#547) for every period:
  - the house's heat loss (W/K), the heat it needed against the heat
    delivered;
  - the expected electricity against the electricity used, with a line
    saying whether the heat pump was on, above or below expectation;
  - the day-ahead forecast with its error and hit rate.

  Per day it charts the electricity used (bars), expected and forecast
  (lines), and the heat loss per day. Days that could not be judged are
  listed with their reason. The Compare tab gets heat loss, electricity
  against expected and the forecast error. EN / NL / FR / IT.

## [1.3.0] - 2026-11-29

### Added

- **Date range**: a new period with two date pickers (*From* / *To*, by
  default the last 7 days); the report is built on the spot from the stored
  days and compared with the days just before it or the same dates last
  year.
- **Day**: a date picker instead of the list of days.

## [1.2.0] - 2026-11-29

### Added

- **Italian** (`language: it`, or Home Assistant in Italian), contributed
  by a user (#543). The visual editor offers *Italiano*; the card finds its
  entities when their IDs were created in Italian; the diagnostics
  download speaks Italian too.

## [1.1.1] - 2026-11-29

### Fixed

- Home Assistant 2026.8+ device registry: the card finds its heat pump's
  configuration entry through the device's `config_entry_id` first, the old
  `config_entries` list only as a fallback. The list is removed in Home
  Assistant 2027.8 and child devices never have it; the diagnostics
  download and the services the card calls keep working.

## [1.1.0] - 2026-11-29

### Added

- **Day** in the period drop-down: one day against the day before or the
  same date last year, with the hours of the day (running minutes and COP
  per hour, outdoor and water temperature per hour).
- **Why Good / Watch / Act**: the header badge is explained right under
  the controls (which metrics, by how much, against which period); the
  line and the badge open the verdicts on Overview.
- Sparklines of the last periods in the Overview tiles; charts on every
  tab: defrosts and backup heater per day (Events), starts and mean run
  per day, starts and quality over the last periods (Cycling), a
  coldest – warmest band with outdoor, leaving and return water
  (Temperatures).

### Changed

- Charts: gridlines with values and units, COP on its own right axis, the
  average as a dashed line, the period shown highlighted, readable labels
  (weekdays in a week, day numbers in a month, hours in a day).
- Phones: the period picker gets a full row and the tabs wrap instead of
  being cut off.

## [1.0.0] - 2026-11-28

### Added

- First version (#508): week, month, year and heating-season reports per
  mode (all, heating, hot water, cooling), read from the reports the
  integration stores for good.
- Drop-downs for the period type, the period (with ‹ › to step), the mode
  and the comparison (previous period, same period last year, none).
- Tabs: Overview (tiles with the change and a verdict per metric), Energy &
  COP (per mode, last 12 periods, per day, days left out of the COP),
  Temperatures (outdoor, leaving / return water, ΔT, flow, degree days),
  Cycling, Events & ML (backup heater, defrosts, alerts per type, ML
  anomalies) and Compare (side-by-side table and a chart of kWh per degree
  day and COP).
- English, Dutch and French; light and dark; visual editor; several heat
  pumps (choose one); Diagnostics for a bug report.
