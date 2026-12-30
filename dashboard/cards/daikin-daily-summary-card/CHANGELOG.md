# Changelog — Daily Summary Card (native)

## [1.9.11] - Unreleased

### Fixed

- Settings fields are locked until the previous save and readback settle, so an accepted edit cannot be silently overwritten (#1936).
- A brief Home Assistant disconnect preserves unsaved settings for the same administrator and installation; a different account or installation clears the draft (#1937).
- Setup follows a registry-only installation rebind immediately, even when sensor timestamps do not change (#1938).

## [1.9.10] - Unreleased

### Changed

- Times always show 24 hours, also in English (#1912).

### Fixed

- Historical quality charts retain separate compressor runs when stored evidence confirms a real stop; short gaps alone no longer inflate qualified current scores.
- Settings restore saved checkbox values when cancelling and refresh translated settings after a language change. Status, quality and alert colors have clearer contrast (#1911).
- Hybrids: heat and COP exclude periods without reliable evidence of boiler-off operation, while electricity readings are retained (#1910).
- Defrost details consistently use 24-hour time (#1912).

## [1.9.9] - Unreleased

### Changed

- Today: the line against your baseline says that it is about the whole heat pump (#1887).

## [1.9.8] - Unreleased

### Changed

- The saving of this month is always shown, with ≈ while it is still uncertain (#1885).

## [1.9.7] - Unreleased

### Fixed

- COP today is the heat divided by the electricity shown next to it, as in Reports (#1881).
- Settings: no "default null" for a setting without a default (#1881).

## [1.9.6] - Unreleased

### Fixed

- "Why today?" no longer asks to compare a normal number of defrosts, or the backup heater when it only ran during a
  defrost; the Efficiency card calls these normal too (#1875).

## [1.9.5] - Unreleased

### Fixed

- Bind settings and diagnostics to the selected DCM installation; do not guess when device membership is ambiguous.

## [1.9.4] - Unreleased

- Show learned reversal/icing evidence, measured event energy and recovery, validation status and advisory timing review where available without adding entities (#1523).

## [1.9.3] - Unreleased

### Added

- Polish: all texts of this card are now available in Polish (#1466).

## [1.9.2] - Unreleased

### Fixed

- Today's alerts follow the language of the card, also the details. Details of
  alerts from before this update stay in the language they were written in, and
  the card says so (#1579).

## [1.9.1] - Unreleased

### Changed

- Texts speak of functions instead of blueprints where DCM itself is meant (#1578).

## [1.9.0] - Unreleased

### Added

- Today tab: today's green share, the part of the heat pump's electricity
  that came from your solar panels, directly or through the battery (#1574).

### Changed

- Cycles tab: a run that began the day before or is still going is shown as a
  light part of the bar, and as the number after the plus. A day with one
  long heating run no longer looks like a day without heating. The legend
  names it per mode and a note under the chart explains it (#1574).
- Duration tab: one block per run with its duration inside, light for the one still
  running, the total on top; tap a day for whole cycles. Average and longest cycle are for whole cycles, no longer cut at
  midnight. Runtime per day has a 24-hour scale (#1574).
- Today tab: starts say when they come from the heat pump's own counter (#1574).

### Fixed

- Quality tab: the line and the average are back. Days from before the change
  of the scoring rule are converted to the current rule (#1574).
- Today tab: a pulse of a minute around a mode change is no longer counted as
  a cycle, like on the other tabs (#1574).

## [1.8.2] - Unreleased

### Fixed

- Alert titles follow the language of the card, not the language of your
  notifications (#1557).
- The badge shows whether DCM's own control is on, holds a confirmed change or
  waits for confirmation. It said "Manual control" (#1557).

## [1.8.1] - Unreleased

### Fixed

- Explain why the live defrost total is unknown when its selected counter drops during the same day. The card does not show stale counter values in this state (#1458).

## [1.8.0] - Unreleased

### Added

- Explain up to three observations about backup heat, defrost and low quality, with a follow-up check for each (#1474).
- Give long tile labels more room on phones and translate the Dutch backup heater label (#1474).

## [1.7.10] - Unreleased

### Fixed

- Count actual defrost starts by date, including an observed zero, instead of mixing them with heating-run flags (#1446).

## [1.7.9] - Unreleased

### Fixed

- Show the equipment count and the DCM-observed defrost count when they differ.
  A reported zero is distinct from a missing count.

## [1.7.8] - Unreleased

### Added

- German (de) entity names, including the savings sensor, are recognised. (#1416)

## [1.7.7] - Unreleased

### Fixed

- The savings line says "yesterday" by Home Assistant's calendar, not the
  browser's. A browser in another time zone showed a date instead (#1385).

## [1.7.6] - 2026-12-17

### Fixed

- Explain missing hybrid phase observations without claiming that heating
  stopped. Show measured compressor time as a confirmed minimum (#1138).

## [1.7.5] - 2026-12-17

### Fixed

- Honor Home Assistant duration units for the Today runtime and backup-heater
  tiles (#1048).

## [1.7.4] - 2026-12-17

### Fixed

- Distinguish scores calculated with different heating ΔT rules (#1173).

## [1.7.3] - 2026-12-15

### Changed

- Match the Planner header, showing the heat-pump model on its own
  subtitle line and opening the existing setup panel from the header.
  Footer badges, diagnostics and the version stay in the shared footer.

## [1.7.2] - 2026-12-15

### Added

- The hybrid Today view shows a chronological runtime bar for each
  observed heating session on supported P1/P2 or ESPAltherma setups.
  Open a row to see heat-pump, combined, gas, defrost and unknown
  periods. Unrecorded historical phase details are not estimated (#998).

- On supported hybrid systems, the **Today** tab separates measured
  compressor-on time and verified starts from the recorded heating
  episodes. Phase rows show heat pump, combined heat pump and boiler,
  boiler, defrost, and unknown time. Missing or out-of-date observations
  are shown as unknown rather than zero (#995).

## [1.7.1] - 2026-12-15

### Fixed

- Label average and longest run segments accurately when compressor runs
  cross midnight, without changing daily runtime totals or quality (#992).
- Round displayed duration before splitting hours and minutes, so
  1 hour 59 minutes 59 seconds displays as 2 h, not 1 h 60 (#992).

## [1.7.0] - 2026-12-13

### Added

- A green badge next to the savings badge in the header bar (#641): for
  example *☀ 42 % green this month*, the heat pump's electricity that came
  from your own solar (directly or through the battery). Shown when the
  `solar` sensor has a value. Tap it for the sensor; the Reports card's
  **Solar** tab has the details. EN / NL / FR / IT.

## [1.6.0] - 2026-12-12

### Added

- A savings badge next to *Controlled by* in the header bar (#639): for
  example *📉 −8 % energy this month · COP +0.3*, against your own
  frozen baseline at the same weather. Shown only when the month (or else
  the season) is measured with medium or high confidence; orange when the
  heat pump used more. Tap it for the `savings` sensor; the Reports card's
  Savings tab has the details. EN / NL / FR / IT.
- Today tab: one line against your savings baseline (#639): *Against your
  baseline: yesterday −10.2 % (1.5 kWh less), this month −8.0 %*. Today
  is judged once the day is finalised, so the line names the last judged
  day; the month shows its figure at medium or high confidence, otherwise
  *no measurable difference* or *still collecting*.

## [1.5.1] - 2026-12-07

### Fixed

- **Quality** tab (#648): a day covered only by a run that started on an
  earlier day (a heat pump running for days without stopping) showed no
  score. It now shows that run's score as an open, dashed point and in the
  day details ("run from an earlier day"). The period average and the
  good / mid / low day counts still count each cycle once, on its start
  day.

## [1.5.0] - 2026-12-05

### Added

- A badge next to **⚙ Setup** says who controls the heat pump once an
  automation uses a Daikin Cycle ML blueprint (#574): 🤖 *Controlled by
  N blueprint(s)*, ✋ *Manual control*, orange when a blueprint needs a look
  or a setting it controls was changed by hand. Tap it for the Control
  sensor; the Efficiency card's Control tab has the details and the on / off
  switches.

## [1.4.1] - 2026-12-05

### Fixed

- Diagnostics **Download** (#572): the file is named
  `daikin_cycle_ml_diagnostics_<date>_<time>.json` (for example
  `..._2026-12-05_1430.json`). In the Home Assistant Android app it was
  saved under a random name; the app now gets the file with this name.

## [1.4.0] - 2026-12-05

### Added

- **Setup** tab (#588): versions, the status of every input the card
  needs with what to do when one is missing, the rules and numbers it
  judges by, its own Configure settings (an administrator can save them),
  links to the docs, a prefilled bug report and the diagnostics buttons
  (moved here from the bottom of the card). EN / NL / FR / IT.

## [1.3.0] - 2026-11-29

### Added

- **Italian** (`language: it`, or Home Assistant in Italian), contributed
  by a user (#543). The visual editor offers *Italiano*; the card finds its
  entities when their IDs were created in Italian; the diagnostics
  download speaks Italian too.

## [1.2.1] - 2026-11-29

### Fixed

- Home Assistant 2026.8+ device registry: the card finds its heat pump's
  configuration entry through the device's `config_entry_id` first, the old
  `config_entries` list only as a fallback. The list is removed in Home
  Assistant 2027.8 and child devices never have it; the diagnostics
  download and the services the card calls keep working.

## [1.2.0] - 2026-11-22

### Added

- **Diagnostics for a bug report** at the bottom of the card: *Download*
  saves `daikin_cycle_ml_diagnostics.json`, *Copy* puts it on the
  clipboard to paste into an issue. It is the same file as Home Assistant's
  "Download diagnostics" for the heat pump this card shows, without the list
  of every other custom integration Home Assistant adds. Needs an
  administrator account (as Home Assistant's own download).

## [1.1.2] - 2026-11-22

### Fixed

- With several heat pumps on one Home Assistant (one Daikin Cycle ML
  entry each) and no `device_id` in the card, each sensor was looked up on
  its own, so one card could mix two heat pumps. All sensors now come from
  one heat pump (the first one found); `device_id` picks another.

## [1.1.1] - 2026-11-22

### Fixed

- The page no longer jumps back to the top when a sensor updates: the
  card updates only what changed instead of drawing itself again from
  scratch, so the scroll position, the focus and the open view stay
  (#488).

## [1.1.0] — 2026-11-21

### Fixed
- On a wide desktop card the charts were scaled up, with large text and
  thick bars; they are now drawn at the card's own width (#466)
- The Today tiles (starts, runtime, backup heater, defrosts) showed
  ESPAltherma counters that had not reset since the ESP started (531 h
  "today"). The integration now detects this and shows its own counts
  (#466, integration fix)

### Changed
- Trends show the last day's value and the range of the period next to
  each sparkline (#466)

## [1.0.1] — 2026-11-21

### Fixed
- A run that started on an earlier day shows the weekday in "since"
  (was the time only: "since 08:54 AM" for a run open since yesterday)
- Charts with a maximum of 1 (Cycles, Events) showed the axis labels
  0 / 1 / 1; each label now appears once
- The live score of an open run now shows on every update (integration
  fix, #435)

## [1.0.0] — 2026-11-19

### Added
- First native Lovelace card of Daikin Cycle ML,
  `type: custom:daikin-daily-summary-card`. The integration serves and
  loads it: no HACS frontend cards (button-card, stack-in-card,
  card-mod) and no Lovelace resource needed
- Tabs: **Today** (live run with mode, duration and live score; cycles,
  starts, runtime, COP, quality, backup heater and defrosts of today;
  today's alerts, #425), **Overview**, **Quality**, **Cycles**,
  **Duration**, **Events**; 7 / 15 / 30 days
- Tap a day (chart or best / worst day) for its details per mode
- Visual editor (heat pump, title, first tab, days, tabs, language,
  explanations) and an entry in the card picker
- English, Dutch, French; light and dark theme from Home Assistant
- Entities found through the entity registry: any language, several heat
  pumps (`device_id`)
- Same figures as the other cards: quality = average of all cycles
  (#436), average run = runtime / runs on the day

### Docs
- README in the layout of the other cards (what it shows, requirements,
  installation, options, tabs, day details, entities, examples,
  troubleshooting), animated tab tour (`showcase.gif`), screenshots of
  every tab, Dutch, French and dark theme; featured on the main README
