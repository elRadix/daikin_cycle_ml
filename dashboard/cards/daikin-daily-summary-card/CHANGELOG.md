# Changelog — Daily Summary Card (native)

## [1.5.9] - Unreleased

### Added

- Polish follows the Home Assistant language automatically. Set `language: pl` to select it explicitly.

### Fixed

- Today's alerts follow the language of the card, both the title and the
  details. Details of alerts from before this update stay in the language they
  were written in, and the card says so (#1579).
- Today no longer says "Compressor off" when the current cycle sensor is
  unavailable, unknown or missing. It shows "Compressor status unknown" in
  every language. An explicit idle state still shows "Compressor off" (#1799).

## [1.5.8] - 2026-12-20

### Fixed

- Count observed defrost starts on their actual dates instead of reusing
  a cross-midnight heating run's defrost flag (#1446).

## [1.5.7] - 2026-12-19

### Added

- German follows the Home Assistant language automatically. Set `language: de` to select it explicitly.

## [1.5.6] - 2026-12-16

### Fixed

- Keep individual quality scores visible without ranking or drawing a trend
  across different scoring rules (#1173).

## [1.5.5] - 2026-12-16

### Fixed

- The hybrid Today view explains that missing phase observations do not mean
  heating stopped (#1138).

## [1.5.4] - 2026-12-15

### Added

- The hybrid Today view shows a chronological runtime bar for each
  observed heating session on supported P1/P2 or ESPAltherma setups.
  Open a row to see heat-pump, combined, gas, defrost and unknown
  periods. Unrecorded historical phase details are not estimated (#998).

## [1.5.3] - 2026-12-15

### Added

- On supported hybrid systems, the **Today** tab separates measured
  compressor-on time and verified starts from the recorded heating
  episodes. Phase rows show heat pump, combined heat pump and boiler,
  boiler, defrost, and unknown time. Missing or out-of-date observations
  are shown as unknown rather than zero (#995).

## [1.5.2] - 2026-12-15

### Fixed

- Label average and longest run segments accurately when compressor runs
  cross midnight, without changing daily runtime totals or quality (#992).
- Round displayed duration before splitting hours and minutes, so
  1 hour 59 minutes 59 seconds displays as 2 h, not 1 h 60 (#992).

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
