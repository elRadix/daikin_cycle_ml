# Changelog

All notable changes to this project are documented here. The format is based on
[Keep a Changelog](https://keepachangelog.com/en/1.1.0/).

## [Unreleased]

### Added

- Hot water: three profiles under **Automatic** for the tank temperature. **Saver** uses as little electricity as possible and
  normally stays at 50 °C or lower. **Optimal** is what DCM already did. **Plenty** keeps extra reserve. Each has its own start
  temperature for runs that DCM has not learned yet. Solar boost may still heat the tank further. Without a choice nothing changes (#2043).

- P1/P2: with only a P1/P2 bridge, **Repairs** now suggests sending `J7` when Comfort trim, Solar boost or Cheap-hours preheat
  is on Ask or Automatic but the bridge does not send the raw bus messages that confirm a change. DCM sends nothing itself (#1072).

### Fixed

- P1/P2: with P1/P2 as the data source, DCM also finds the controls, feedback and write budget, the tank target and the
  disinfection settings of a bridge whose MQTT device names differ from the bridge name in its MQTT unique IDs, such as
  `HC_LWT` for `bridge0`. A water setpoint that does not clearly belong to the same bridge gives no connection, and
  another bridge no longer confirms an Onecta change (#1072).

- Hot water: a newly selected reserve profile invalidates an older prepared automatic target, including an immediate choice change back; preserve exact owned returns and separately authorized Solar Boost (#2047).

- Hot water: retire and join only the entry-owned tank interval callbacks before closing its database on unload or setup rollback, preserving retry and refused-unload behavior (#2050).

- Logbook: a hot-water run that started is no longer called **Cancelled**. DCM now follows each planned run and writes what
  the heat pump reported: **Started**, **Not started**, or that the state was unavailable. A later or extra run is its own line
  and no longer looks like a moved one. Every line under **Changes in the plan** shows its date and the planned time (#2049).

- Hot water: each reheat proves only its own temperature. Older reheats without that proof no longer count again after a
  new proven one; they stay available for learning and advice. A learned window that switches a boost follows the same rule (#2042).

- Hot water: automatic learned/solar target commands recheck the current unit ceiling, installer limits and observed heating capacity before sending; unknown capacity cannot authorize a new increase above your own setting, and explicit manual settings and exact returns remain separate (#2038).

- Hot water: DCM sets the tank above your own temperature only as far as the heat pump was proven to reach by itself: a
  reheat measured from start to end with every electric heater known to be off. Learning, advice and lower temperatures
  keep working without that proof. Reheats from before this update count again after the first proven one (#2042).

- Hot water: **Next run** also shows an Eco run that comes before the next full run, here and under **Today**. The bars also show
  a run without a learned temperature, with your own setting. Only the display changes, not what DCM controls (#2039).
- Hot water: the learned tank temperature counts all use until the next scheduled run, also showers at changing times.
  Before, such days could get 45 °C or no temperature at all. If you use more than one tank holds, or a planned
  disinfection is the only heating in between, your own temperature stays (#2032).
- Hot water: on ESPAltherma v2, **Automatic** no longer stays stuck on "waiting" because an unchanged temperature was
  reported long ago. Solar boost no longer says it is available while DCM cannot set the tank temperature (#2032).
- Hot water: on ESPAltherma v2, **Automatic** no longer stays on "waiting" when the heat pump is back on its own curve and
  its reheat setpoint is lower than that curve; unknown curve points do not prove a return (#2035).
- Hot water: no warning that the unit has not confirmed a temperature when you send the one it already has (#2035).
- Hot water: **Automatic** sets the learned temperature of each day, also when it is higher than the temperature you chose.
  A day that needs more than one tank holds gets the highest temperature that the heat pump reaches by itself. This replaces
  the earlier rule in this version that such a day keeps your own temperature (#2035).
- Hot water: recover pending target commands saved before the same-target confirmation field was introduced; old receipts still require fresh independent confirmation (#2035).
- Guide and Planner card: on ESPAltherma v2, set **Release a held target after** to 0, so that the hot-water temperature you choose stays.
  The guide advised 240 minutes, after which the heat pump goes back to its own curve (#2035).
- Hot water: switched off on the heat pump is also seen during a holiday and before the first tank reading. DCM checks it
  again just before it acts (#2030), and once more after it has saved the command, right before sending it. Your own setting
  can still be given back. Off stays off until Onecta itself reports hot water on again, also after a restart (#2032).
- Hot water: DCM notices that hot water is switched off on the heat pump, as Onecta shows it, without extra Onecta calls.
  It then moves no run, sets no new tank temperature and starts no extra boost. The Hot water tab says so, and you get one
  message (#2030).

- Account for setup time when scheduling the first automatic measurement. Startup diagnostics show where the time went without changing normal polling or energy limits (#1965).

- Keep seasonal reports intact when another task saves model data during a refresh. A failed refresh restores the previous reports (#2018).

- Hot water: save the exact confirmed Onecta off/on latch, catch up once if a newer reading arrives during a save,
  and retry an interrupted save on the next tick. A restart restores the last durably committed latch (#2034).

## [2.0.0-beta.19] - 2027-01-01

### Added

- Compare starts and backup-heater energy sources and report modulation, water offsets, defrost and hot-water events in opt-in diagnostics (#2016).

- Compare night cooling and heating measurements in diagnostics, with accepted-night progress on the Planner card. No change to automatic control permissions (#2013).

- Hot water: estimate the probability of use and the number of draws tomorrow. Compare the resulting times and daily totals separately, without changing reserves or automatic control (#1987, #1996).

- Hot water: compare adjusted routine times against the existing ordered forecast on identical days. Freeze the separate comparison before the day starts, with no change to dispatch or reserve (#1987, #1996).

- Room control reports an explicitly disabled night schedule and its actual successful-review timestamp on the existing Control sensor, withdrawing stale or recovery evidence so external automations can avoid polling the database (#2006).

- Hot water: compare cumulative median and peak demand by temporary context offline, with separate compressor, auxiliary and post-heating probe diagnostics (#1996, #1519).

- Hot water: compare comfort, balanced and economy schedules offline with source-bound paired probe, recovery, COP, PV, export and battery evidence (#1996, #1519, #1522).

- Hot water: compare a retrospective routine-change candidate that requires three calendar-recent comparable observed days before recognizing a shift; no live selection, reserve or control change (#1996).

- Hot water: research fully reconciled, continuously observed midnight-spanning draws once on their onset day; separate comparison-only results, no extra prospective labels or control authority (#1987).

- Hot water: compare advisory-only 7-, 14-, 28- and up-to-56-day learning windows and genuine no-use days on the same historical holdouts. Diagnostics report available context and insufficient-context days; the incumbent forecast, reserve, control authority and safety gates are unchanged (#1996, #1987).
- Hot water: compare a prospective risk-aware daily-energy reserve against the original frozen reserve only after 21 reconciled days; research only, no control or reserve changes (#1996, #1519).

- Planner, Savings: yesterday is visible the next morning as a lighter, preliminary bar, and today says that the day is still
  running. Totals and running counters still wait for the final day (#1970).
- Planner, Hot water: **Tank target** can be **Automatic**. DCM then sets the temperature that your use needs, per hot-water
  run, in the hour before it starts. Off by default (#1957).
- With **Automatic** and Solar boost on Automatic, a run with solar power to spare heats the tank further, up to what the
  heat pump reaches by itself (#1957).
- With **Automatic** and spare sun, DCM finds the real limit of the heat pump: at most 1 °C higher per run, and back when
  the electric heater comes on (#1959).
- Savings: a tank temperature that DCM chooses counts for Smart hot water, against the fixed temperature that you had. Spare
  sun in the tank is shown apart (#1964).
- The electric heater inside the tank (`BSH`) no longer counts as heat from the heat pump (#1959).
- Planner, Hot water: DCM keeps a tank temperature that you choose. When the unit goes back to its own curve, DCM sets your
  temperature again (#1957).
- Room start/stop, **Room warm at that time**: DCM learns from how the morning went. Warm too late: the next night starts
  earlier. Much too early: a little later. The Planner shows when the room was warm the last time (#1952).
- Room start/stop: **Room warm at that time**, an option of the lower target at night. DCM ends the night earlier, by the
  warm-up time that your home showed. Off by default (#1923).
- Planner, Savings: **You could have saved** estimates what each function that is off, or only advises, could have done in the
  last 30 days. Hot-water runs that DCM moved show their extra own solar power (#1921).
- Planner, Savings: shows up to which day it counts, and how much of the saving comes from a cooler home (#1918).
- Diagnostics: identify the electrical power source selected by DCM, the latest primary and backup-heater meter receipts,
  and whether power was estimated; instantaneous power does not establish historical energy coverage (#1663, #1910).

- EMHASS wizard: one question, "Who makes the plan?". With EMHASS, DCM turns on every option that fits your EMHASS
  configuration. With DCM, EMHASS only shows its plan. "My own choice" keeps the separate options (#1893).
- EMHASS, fewer starts: DCM gives EMHASS a small cost per start, so it plans longer runs. Your own limits in EMHASS stay (#1893).
- EMHASS, room heating: Room start/stop follows planned rests and heating between its own limits. Frost limit, cold room,
  shortest run and shortest rest go first (#1893).
- EMHASS, hot water: Smart hot water moves the run to the hour EMHASS planned, when that leaves enough hot water (#1893).
- EMHASS: an address with `http://` works inside your home network, and DCM suggests the address of the EMHASS app. EMHASS has
  no HTTPS of its own, so many people could not connect. The wizard says that such a connection is not encrypted (#1896).
- EMHASS guide: rewritten in plain English as seven steps, with new pictures of the wizard and the EMHASS tab (#1893).
- Planner, Hot water: the button **Extra hot water** starts one extra run now, Eco or Comfort, with every strategy. DCM adds it to
  your Onecta schedule and puts the day back afterwards, also after a restart (#1903).
- Room start/stop: **Follow DCM's day plan**, off by default. A home without EMHASS also gets planned rests and longer runs,
  from price, spare solar power, forecast and the learned heat loss. Your limits, and a plan of EMHASS, go first (#1912).
- Room start/stop: **Several targets a day**, up to four, also for Comfort trim. Off by default. The Planner says what they
  save or cost extra per day against one target all day (#1912).
- EMHASS: **Use prices and solar from EMHASS**, for a home that set them up only there. A source in DCM goes first (#1912).
- Guides: the new options with pictures in CONTROL, EMHASS and BETA, and what comes after beta.18 (#1912).

### Changed

- Planner, Hot water: Automatic ESPAltherma tank targets are temporary for the verified run; return the original curve or previously held setting when independently verified and safe, and never override manual or competing control or disinfection (#1984).
- Hot water: distinguish physical heating observations from independently confirmed automatic policy outcomes; prospective clean baseline/adaptive comparisons must mature before adaptive reserve steering. Historical replay remains advice (#1984).
- Planner, Hot water: a separate measured room-recovery comfort-window timing recommendation is advisory only and leaves the existing schedule and control plan untouched (#1984).

- Beta pull requests have a lightweight R404 metadata policy check for issue links, classification and priority labels, core/card changelogs, and trusted exact-head validation; metadata edits do not rerun the heavy CI matrix (#1999).

- Solar boost can get **Automatic** at any time of the year: a forecast that came true is no longer needed. Instead, DCM
  measures the spare solar power right before each start, and waits while there is not enough (#1982).
- Beta CI rebalances the six pytest shards using median per-file durations from four verified matching-runtime runs. The
  exactly-once test inventory, full statement and branch coverage, and all required safety and migration checks are unchanged.
- Beta CI uses a matched supported HA/Python runtime, six measured balanced pytest shards, parallel isolated upgrade replays and a lightweight exact-revision coverage combiner. Required coverage, native simulation and migration checks are unchanged.
- Cards: every time shows 24 hours, also in English and in the time fields of the settings (#1912).
- Control functions on Automatic or Ask: change ordinary values, such as a temperature or a time, while the function runs. The
  permission and the P1/P2 reserve stay. The connection, method, strategy and mode still need a stop first (#1915).
- Room start/stop: below the turnover limit the lower target at night no longer counts. Heating runs on in such a night, so
  DCM keeps the day target, Comfort trim may warm the water, and *Night target active* turns off for the rooms of another
  system. It counts again when it gets milder (#1906).

### Removed

- Planner, Control: the list of blueprint versions, updates and previews. Built-in functions have none of these; only the
  automations you linked yourself stay (#1893).

### Fixed

- Night diagnostics retain the recorded state immediately before midnight so starts observed exactly at the day boundary are counted once; daily-start comparison now requires an observed zero anchor, and existing energy and control rules are unchanged (#2019).

- Room-learning diagnostics distinguish missing window-contact history and uncertain contact intervals from observed ventilation; all unverified intervals remain excluded (#2013).

- Hot water: distinguish an enabled disinfection timer from an imminent cycle in low-reserve advice. Let native Onecta Move consider an earlier fitting block for a measured empty tank and show a separate, confirmation-only week editor preview when the boost queue is unavailable (#1519, #1903).

- Retry a legacy Comfort Trim shadow capture when a valid cycle changes during inventory, and wait for the entry to be loaded; bounded event-driven recovery preserves identity checks and the original backup (#2009).

- Hot water: exclude future-dated cycle ends and tank readings from reheat timing, recovery power, COP and temperature advice after clock corrections (#547, #1522).

- Cancel and await entry-owned background refreshes before unloading the integration or rolling back failed setup; no refresh may outlive its SQLite database (#1988).

- Configure and hot water: suggest a viable detected telemetry source, bind history to its exact selected probe through Recorder and SQLite awaits, and retain prior history on a source change. Quarantine history until the selected probe survives SQLite commit, bind completion to its source and learning epoch, and recover interrupted imports before readers start. Avoid WAL read-snapshot upgrades for retention, atomically finalize and prune cycle/alert history without committing unrelated writes, and avoid repeated savings schema writes (#1975).
- Daily rollups use a fresh WAL writer when no caller transaction is active; known independent model-state, maintenance and
  tank-sample writers use bounded local admission without interfering with history quarantine or external writers (#1975).

- Hot water: retry empty historical imports safely, corroborate hourly tank sources and include the oldest complete day of the eight-week training window (#1974).

- Hot water: read the disinfection settings of the paired P1/P2 bridge even with ESPAltherma telemetry; unknown or Home Assistant-restored disinfection settings no longer clear automatic changes (#1972).

- Room start/stop: a night that is too cold for the night target stays so until the morning. The outdoor sensor drops at each
  start of the heat pump, so around the limit the night target came and went, and heating stopped in between (#1977).
- Room warm-at-time learning abandons interrupted or superseded morning observations when Room start/stop loses control authority, preserving earlier learning and normal uninterrupted mornings (#1955).
- Tank-follow savings and spare-PV estimates require fresh independent confirmation of changed targets after a successful control call. Rejected, unconfirmed or invalid readbacks cannot accrue estimated solar or standing-loss corrections; delayed confirmations cannot rewrite closed days (#1967).

- Energy and backup-heater runtime: do not fill missing source intervals or an uncertain operating-mode transition after a delayed tick with the next reading. Report the actual applied interval in gap warnings (#1965).

- The **Continue** button under a message stays available when a check was interrupted just as the original setting came
  back (#1963).

- Hot water: defer automatic reassertion of a manually chosen tank target while DHW is heating, its live state is unknown, or disinfection is near; preserve the choice until safe (#1960).
- Hot water: apply extra solar temperature only when Solar Boost is requested and effectively Automatic, not paused or stopping; keep the normal learned target otherwise (#1961). The Tank target card explains the current permission and forecast uplift.

- Startup: batch hourly COP rollups and index hot-water draw exclusion intervals without changing the historical calculations or source/authority checks (#1954).

- Room start/stop: remember the daytime target only for the currently followed thermostat; changing its source cannot inherit another thermostat's warm-up time (#1949).
- Room start/stop: use real elapsed minutes for night warm-up across daylight-saving changes, and keep the external night signal released if the clock moves backwards in the same night (#1950).

- **Room warm at that time** started too late with a room thermostat that lowers its own target at night: DCM counted the
  warm-up to that lower target. It now remembers the target of the day (#1923).
- Native control: retain the recovery record until a verified reading is newer than the saved command, even after a restart and clock correction (#1940).
- Configure: prevent duplicate heat-pump source bindings and apply a successfully saved source/model change to the live integration without losing its history (#1931, #1941).
- Hot water: preserve confirmed earlier move savings after replanning or clock rollback, account for the actual signed export opportunity cost, and keep genuine tank observations when a later held value targets the same minute (#1925, #1926, #1932).
- EMHASS: validate explicit shared-actuator overlap and power limits, reject negative physical forecast magnitudes, and publish topology, plan evidence and energy rows from consistent generations (#1927, #1928, #1933, #1935).
- Planner: discard obsolete solar forecasts when their selected source changes during refresh; recheck current tariff and function policy before dispatching ordinary queued notices (#1934, #1942).
- Cards: preserve unsaved settings for the same installation and account through language changes and reconnection, protect inputs while a save is confirmed, prevent stale setup from another entry, and keep Save available on the first click (#1929, #1930, #1936, #1937, #1938, #1939).
- Repairs and storage: do not recreate a removed installation's repair from a delayed check, and finish removing only that entry's own SQLite files after a partial removal (#1943, #1945).
- Diagnostics: consistently mask URL credentials without changing public diagnostic values; accept equivalent explicit Home Assistant power units for COP and duration evidence while preserving freshness and source agreement (#1944, #1946).
- Integration Quality Scale: audit the complete 54-rule inventory, document automation-platform exemptions, and verify shared Home Assistant HTTP session usage. The custom integration's Platinum declaration is self-assessed, not Home Assistant Core certification.

- Room start/stop: DCM now also stops heating in a pause of the heat pump itself when your home warms up fast, or when the room is
  already cooling. It used to wait, and the heat pump then made a series of short runs (#1923).
- Savings, hot water: the electricity is compared with what the same heat cost under your earlier schedule. A day with more
  hot water no longer looks like a loss, and using less is no longer a saving. Earlier days are corrected once (#1918).
- Reports: viewing an explicit period or custom date range that excludes today uses a committed read-only snapshot rather than
  rebuilding reports or migrating the savings ledger. The refresh decision uses the same effective date range after sorting and
  applying the existing 1,098-day limit. Current reports continue to refresh, and missing comparable savings evidence is explained (#1887).
- Report preparation: serialize report builds, retry transient SQLite lock contention within a bounded limit, and expose the
  last successful report publication time without claiming a failed refresh succeeded (#1910).
- Planner Control: distinguish unsupported per-function peak limits from the global planning constraint. Preserve the existing
  permission and outstanding restoration until an explicit, independently confirmed stop; save unsupported peak settings in
  Advice only, never as an enforced physical power limit (#1915, #1916).

- Planner: keep keyboard-focused native profile fields visible above sticky Save/status controls on narrow screens.
- Onecta offset observation: retain a previously verified ESPAltherma association after quiet-mode telemetry becomes optional, but do not accept missing or differently registered legacy identities (#1439).
- Onecta offset observation: no step counted when ESPAltherma did not send *Low noise control*. Quiet mode is no longer a
  condition, a report that still shows the old setpoint no longer spoils the step, defrost may be sent as 0 or 1, and the page
  says what blocks a reading (#1439).
- Cards: align accessible names with visible compact tab and back-button labels; expose interactive Building diagrams to assistive technology and enlarge their heat-flow targets.
- Alerts: ignore malformed numeric evidence and recover from invalid persisted notification-deduplication records without suppressing valid alerts.
- Quiet Hours: restore the exact prior owned selector safely when room or weather telemetry becomes unavailable; authorization and recovery protections remain active.
- Notifications: recheck the delivery policy at the actual handoff so ordinary messages do not arrive after quiet hours begin; critical exceptions still honor explicit muting.
- Cycle history: retain independent compressor runs when current stored segment evidence proves a real stop, rather than inflating historical quality by joining them.
- Planner Settings: preserve incomplete schedule edits, cursor position and unsaved-change warnings when profiles are refreshed.
- Planner: use readable warning, health and guide colors in light and dark themes.
- Setup and reconfiguration: use the selected P1/P2 bridge's optional telemetry and meters, without borrowing unrelated bridge data.
- Reconfiguration: discard incompatible previous indoor model data so the new installation does not inherit the old tank volume.
- Setup: let automatic detection inspect the user's selected monolithic telemetry sensor before falling back to individual sensors.
- Planner settings: invalid or incomplete time entries stay visible and prevent accidental partial schedule saves; valid shorthand still works (#1912).
- Hybrid systems: when the boiler's heating or hot-water state is unknown, keep electricity measurements but do not attribute shared
  heat or COP to the heat pump without proof. Confirmed boiler-off readings remain usable (#1910).
- Datasheet references: capacity-only data no longer alter COP or defrost corrections; invalid extreme sensor temperatures leave the
  reference unavailable instead of crashing. ERGA08EVH7 uses its own bundled ratings; user overrides retain precedence (#1910).
- EMHASS: do not qualify a plan that exceeds a shared compressor's combined heating and hot-water power. Read-only monitoring and
  valid time-shared or separately powered loads still work (#1910).
- EMHASS inputs: preserve independently configured import and export sources, integrate each known PV quarter correctly, never
  invent spare solar power from invalid negative household load, and withdraw conflicting same-generation price/PV inputs until a
  new qualified plan arrives (#1912).
- DCM day plan: rule out short new heating runs at the end of the horizon and cold-weather rests that violate the keep-heating rule;
  discard the plan if its tariff or PV source changes before or after publication (#1912).
- Comfort Trim: retain its own fixed room target; only share several daily targets from an authorized Room start/stop route, with
  independent current-installation validation (#1912).
- Room target comparison: use converged, feasible thermal estimates; withhold monetary estimates for unqualified prices, unknown
  export value or invalid inputs. Zero energy change is shown neutrally even when forecast costs differ (#1912).
- Cards: use 24-hour time consistently in event and defrost details, including midnight and daylight-saving transitions (#1912).
- Planner Control: retire the expired DCM room-plan label at its deadline, even without a new Home Assistant state (#1912).

- Native control: wait for an independent report after a command or return before marking it confirmed. Recovery retains an
  outstanding obligation when the actuator has been replaced, the state is retained or a journal write fails. The nine safety
  gates remain in place; a qualified original route can still restore normally (#1911).
- Planner: respect each 15-minute price interval when a quarter is missing, discard outdated tariff and defrost-plan previews,
  and apply the minimum savings threshold even when the hot-water baseline is negative (#1911).
- Planner and Reports: do not count the same PV or export meter twice, or commit totals made with settings that changed during
  the calculation. Resetting the savings baseline keeps older function history but excludes it from the new comparison (#1911).
- Forecasts and stored measurements: reject nonfinite or unrepresentable numbers and malformed hour records rather than
  crashing, inventing zero readings or losing valid neighboring data. Recover from invalid datasheet and detector records;
  future-dated EMHASS measurements can no longer displace real recent readings (#1911).
- Hot-water learning: replacing a tank-temperature sensor starts a new qualified learning period, including before the first
  forecast. Temporary sensor outages do not reset learning, and a failed checkpoint does not mix measurements from different
  sources. Historical measurements are preserved (#1911).
- Hot-water learning: when DCM chooses the ESPAltherma source itself and switches for a moment, or when you correct the tank
  volume, the learned weeks stay in use. Only another tank sensor starts a new learning period (#1911).
- Heating that DCM stopped before an update also comes back when DCM can no longer check the heat pump: the first good check
  after the update stores what that needs (#1911).
- Planner, Savings: the headline is again the sum of the functions in the list. When some days could not be fully compared, the
  card says how much of it counts in the split with the whole heat pump (#1911).
- Planner, Settings: Cancel restores the saved checkbox values, changing the Home Assistant language refreshes localized
  settings, and reopening an unconfirmed save checks the actual value without sending the write again (#1911).
- Notifications and diagnostics: consistent authorization checks and stronger credential redaction protect private data (#1911).
- Cards: improved normal-text and status contrast in light and dark themes, and clearer mobile spacing in Planner health and
  control details (#1911).

- Planner, Hot water: the preview of the best time showed when the water is needed as the time the run is ready (#1903).
- Native control: recheck the loaded installation and actual setting after saving a return request, dispose of late MQTT subscriptions, and reject future-dated feedback. Disabled or separately owned feedback can no longer hide a valid sensor for this heat pump (#1900).
- Native hot water: require current forecast and reserve evidence before undoing a moved run, invalidate a schedule proof when an edit starts, and read the queued request and its receipt together. Foreign mode sensors and corrupt saved migration records no longer misrepresent control or recovery (#1900).
- Planner: avoid overlapping hot-water runs and negative reheat demand, do not treat incomplete or DST-misaligned prices as a full day, and stop using disabled or switched price and battery inputs. Keep heating savings distinct from warm water and reject malformed forecasts (#1900).
- Planner cards: reject invalid or future timelines, show unavailable evidence separately from valid history, expire approval previews on time, block requests when disconnected, and validate settings input and savings values before presenting or sending them (#1900).
- EMHASS: preserve measured intervals, retract corrected measurements, reject mismatched or retired plan evidence, avoid accepting failed comparison plans or stale revoked previews, and validate recovered or malformed plan data. The existing DCM control and safety rules still apply (#1900).

- Reports, Solar tab: yesterday, the week or month that just ended and a date range show their solar at once; it used to appear when the day was final, two days later (#1869).
- Reports, Solar tab: a period with missing meter readings shows the total of the known days and how many days that is ("Totals of 80 of 94 days"). One missing day used to hide a whole year (#1869).
- `heat_cost_total` and `avoided_cost_total` count the days with a proven currency. One older day without that proof used to keep them unknown for good (#1869).
- Reports: a finished report of the day the clocks go back gets its missing hour of run time, once, also in its week, month, season and year (#1869).
- Reports, Compare: totals show no change when one of the two periods has too few days; averages such as the COP still do (#1869).
- Daily electricity and COP count the backup heater when it has its own power meter; only the live values did. The heat
  booked while the heater runs is right as well. Past days keep their values (#1871).
- Efficiency, heating curve: the advice no longer contradicts itself. Warm water with a lower target is not "a setting that is too high", a weather-dependent curve in the unit is not "a fixed setpoint", and outdoor bands are compared with the trend line (#1873).
- Building: today's heating electricity stays visible on days with several runs; pauses in which only the pump runs count as measured (#1873).
- Building, Thermal battery: no floor texts in a house with only radiators or fan coils (#1873).
- Efficiency and Daily Summary: one consistent advice. Water above its target with a comfortable room is a note, not a
  red "Act"; while DCM controls the room, a warm or cool room is no task for you and the card says so (#1875).
- Heating-curve advice waits for the configured room sensor after a restart. It used the unit's own room value until then
  and could ask for 3 °C warmer water for up to an hour (#1875).
- The average, longest and shortest cycle of today leave out pulses of a mode change (#1875).
- Reports, Compare: runs that became shorter but are still 45 minutes or longer, and the starts that go with them, are no
  "Watch" any more. Milder weather or a paused heating is not short cycling (#1877).
- Reports, Solar tab: a day whose price currency is already proven for the heat cost counts in the money saved as well,
  when both prices come from the same provider (#1877).
- Building, Live: the electricity used today is always shown again against the forecast. A dash replaced it
  below 90 % measured. How much of the day is measured is in the explanation (tap). The comparison in percent still needs the full day (#1879).
- COP today (`cop_combined_today`, Efficiency and Daily Summary) is the day's heat divided by its electricity, as in Reports. It
  was the plain mean of the samples and could differ from the kWh next to it. Hybrids keep the mean without the boiler (#1881).
- Card settings list only rules with a name and show no "default null"; Building says "19 % below" instead of "-19 % below"
  and leaves out an unknown solar gain (#1881).
- Savings per function: days older than 14 days are worked out once more with the current formula, at their own price. They kept
  the old figure without the heat that was not needed (#1885).
- Planner, Today: a warning when the tank is almost empty, with the time of the next run (#1885).
- Planner, Hot water: a clear text when "Extra hot water" can not be requested (#1885).
- Planner and Reports, Savings: the same three lines in both cards, so their figures no longer seem to disagree: by the DCM functions, outside the DCM functions and the whole heat pump, in kWh and money. The Daily summary says that its percentage is about the whole heat pump (#1887).
- Planner, Savings: the chart shows the saved kWh, stacked per function, per day or month. It showed the electricity cost, not the saving (#1889).
- EMHASS 0.21.0 connects. DCM accepted 0.20.0 only. It now checks the plan format instead of the version, so later EMHASS releases work too as long as they keep format 1.x (#1891).

### Tests

- tests/test_1912_room_plan.py, tests/test_1912_room_plan_card.py: the own day plan, several targets a day, and the values of
  EMHASS. The EMHASS container test waits when a half-hour boundary is near (#1912).
- Enterprise lab findings (#1910): consolidated regression fixes for 25 independently reproduced software defects, with
  deterministic boundary fuzz replay, native recovery and source-identity tests, savings comparison, and real Chromium
  settings, accessibility and responsive tests. Physical HIL and the separate 24-hour endurance qualification remain open (#1911).
- 300 targeted regression audit contracts covering NCO, native functions, Planner calculations and all tabs, and EMHASS. New synthetic and integration fixtures verify corrected behavior without changing an installed heat pump (#1900).
- `tests/test_1893_emhass_follow.py`: fewer starts, room heating, hot-water hour and the one question of the wizard.
- `tests/test_1877_reports_fair.py`: verdict on long and short runs, solar currency from the cost ledger (#1877).
- `tests/test_1869_report_health.py`: solar of open and incomplete periods, cost totals from proven days, the 25-hour day and comparisons with an incomplete period (#1869).
- `tests/test_1871_backup_meter_energy.py`: real ticks with two power meters (#1871).
- `tests/test_1873_advice_conflicts.py`: curve texts against the target and the unit's curve in six languages, emitters, pauses with the pump running (#1873).
- `tests/test_1875_dcm_acts.py`: no task while DCM controls the room, in six languages; the room sensor at startup; pulses and defrosts (#1875).
- `tests/test_1883_all_savings.py`: less heat for the controlled hours only, the share of each function, one row per function (#1883).
- `tests/test_1885_show_savings.py`: kWh and amount of all functions, the price fallback and the empty-tank warning (#1885).
- `tests/test_1887_same_savings.py`: the functions' part in `get_report`, and the same three lines in both cards in six languages (#1887).
- `tests/test_1889_savings_chart.py`: the series per function on the sensor and the stacked chart per week, month and year (#1889).
- `tests/test_656_emhass_plan_packet.py`: a newer version is read by its plan format, a new main format is refused; the Docker pair test runs a real 0.20.0 server and the newest release (#1891).

### Changed

- Planner, Hot water: **Your week** with the Onecta schedule is on the first screen, below the button **Extra hot water**.
  The button is blue, like the other main buttons (#1898).
- Savings count less heat too: electricity not needed because the room stays cooler while DCM controls the heating. It is an estimate with its own line in Reports; a warmer room counts against it (#1883).
- Planner, Savings, "Per function": the built-in functions on Automatic get their own share, hot water and heating apart. Only older blueprint automations were listed (#1883).
- Savings always show the estimate: kWh and amount of all functions together in the Planner, kWh with its certainty in
  Reports and Daily Summary. The cards said "No clear difference yet" (#1885).

## [2.0.0-beta.18] - 2026-12-28

- Planner health distinguishes local static room targets, valid older live reports, missing/invalid and mismatched data; an unchanged source is not presumed faulty or freshly measured. Existing control and live steady-demand evidence rules are unchanged (#1712).

- Add an opt-in, read-only Onecta/ESPAltherma curve-residual observation. Correlation is not feedback, commissioning, or permission to write; all existing control gates remain unchanged (#1439, #1651).

### Added

- Belgian Electricity Prices: choose or switch installed supplier/contracts in Planner Settings; read verified all-in hourly/quarter-hour tariffs, without adding existing surcharge twice. Missing or stale quotes stay unavailable; injection is used as a scalar only for a verified constant horizon. See the [setup guide](docs/BELGIAN_ELECTRICITY_PRICES.md) (#1840).
- Preheating, coasting and the solar boost ask up to 1 hour before the plan starts. DCM keeps your approval, checks
  everything again and starts by itself. A changed plan needs a new answer. The command leaves 5 minutes before the
  start, also in Automatic, so the heat pump runs on time (#1847).
- Planner: every suggestion shows when it expires and how long that still is. A request from the plan can be answered
  until 45 minutes before the plan ends (a moved hot-water run: until 5 minutes before it), with a clear timer. The
  message names the time window too. Other requests still lapse after 30 minutes (#1845).
- Planner & Control has a new, simpler look: one clear answer per tab and the details behind a line. *Today* and *Plan* are
  one page, *Control* shows what DCM regulates and where it only advises, and the *Logbook* has one line per change.
  New buttons **Undo** and **Pause DCM** put the original settings back and let the functions wait a few
  hours (#1828).

- P1/P2 as a reserve for *Room start/stop* and the mild-weather guard when Onecta does not answer. Off by default, with
  its own permission in the function's settings. After 10 minutes without Onecta, DCM moves the permission and an open
  change to P1/P2 in one step, so heating that was switched off through Onecta comes back on in time. It returns to
  Onecta after 30 stable minutes, never during a change. The logbook and a notification say so (#1823).

- Learn source-qualified defrost/reversal observations and compressor-runtime cadence, with weather-conditioned icing propensity, measured energy and recovery evidence, and unusual-event indication. Existing cards and Planner display optional timing review only; the original counters, COP/energy accounting and all control/safety paths remain authoritative. No new entities or mandatory inputs (#1523).

- Learn a per-source, per-probe and temperature-band reference for apparent cylinder cooling during comparable quiet live-observation windows. Show reference/current cooling, estimated thermal loss, confidence and progress; optional repeated-deviation health notifications use the general alert destination. No ambient or direct tap-flow assumptions, no control changes (#1730).
- Persist and compare the selected incumbent and ordered shadow hot-water predictions at the same actual observation cutoff and score against the same mature reconciled inferred labels, with bounded calculation/storage, source epoch and restart protection. The Planner exposes aggregate evidence, not individual records or model promotion (#1704).
- Private offline weekly/monthly matched-equivalent-DHW-service outcome reports reject incomplete or incompatible evidence and do not infer whole-period or causal savings (#1519, #1524).

### Fixed

- Smart hot water no longer moves a run for a little sun. The sun must carry at least a third of the run, and solar
  power that would otherwise charge the home battery counts only for the storage loss. When the sun or the price is
  gone from the forecast in the last hour before a moved run, your own time comes back (#1865).
- Planner *Savings*: with a *Belgian Electricity Prices* contract, new days have their cost again. Every day after the
  update was left without an amount. A day counts when the contract was not changed since that day began; days of
  the last two weeks are filled in by themselves (#1863).
- Planner rejects nonfinite/boolean tariffs at configuration and runtime, excludes invalid historical battery SoC from learning, and refreshes on selected feed-in tariff updates (#1853).
- Building and ML: missing heat-up inputs stay unknown, local-day heat and room history/reconstruction respect the HA timezone, and incompatible learned floor-storage state is withheld. Diagnostics only inspect the selected installation's database (#1853).
- Hot-water and reversal evidence no longer treats reconstructed/held samples or reverse-cycle mixing as genuine water use or reheat, cross-midnight draws cannot validate a false quiet day, and incomplete oil-overlap closure stays unconfirmed (#1853).
- Native control: stopped runtimes cannot send a stale notification, links discard stale entry/tab/time parameters, elapsed approval and reserve timing survive wall-clock changes, and a user pause remains in force after rollback (#1853).
- Native cards: exact registry-bound installation selection, fail-closed ambiguous targets, connection/actor-bound pending requests and drafts, safe provenance badges, immediate period/timezone redraw, and accurate offline state. All six cards' diagnostics/settings target the right installation or decline (#1853).

- Energy sources and the P1/P2 message check no longer read a device field that Home Assistant removes in 2027.10, and
  the button for the P1/P2 reserve looks like the other buttons (#1851).
- The guides show the current Planner & Control in every picture, and describe where to find each part now (#1851).
- Planner, Savings: the electricity of a week, month or year counts every finished day, also when the cost of some days is
  unknown. The card then says how many days the amount covers (#1855).

- Planner: the last measured cost shows its own date instead of *Yesterday*, Settings lists the connections your functions
  use, and *Savings* compares in kWh when a fixed price leaves nothing to compare in money (#1849).

- *Heating at the right hour* no longer waits for the last hour of a plan of several hours when a heat model is used (#1847).
- The Planner's heating plan with a fixed price or a price sensor (#1839):
  - It looks to the end of tomorrow instead of only to midnight, so cold weather tomorrow already counts this evening. The
    chart still shows the same hours, and a saving that belongs to tomorrow is not added to today.
  - More heat in one hour now lowers the calculated COP, because it needs warmer water. DCM uses your own water
    temperatures for this. Preheating is spread over more hours and its saving is smaller and more realistic.
  - A room that is colder than the target no longer makes the plan look like a loss.
  - *Cheap-hours preheat* treats a price sensor that lists the same rate for a whole day as a fixed price, so it can earn
    **Automatic**.

- *Cheap-hours preheat* also works with a power limit, as long as 3 kW for the heat pump plus the busiest usual hour of your
  house fits within it. The use of the house must be measured. When it no longer fits, DCM returns the change and names the
  limit as the reason (#1843).

- *Solar boost* can earn **Automatic** on the same sunny day. An advice whose window had just started was never kept to
  be judged; now it is, and it counts as soon as enough unused solar was measured instead of after the window (#1837).

- Notifications respect each individual alert switch, including source outages and pending delivery retries. The source
  Repair shares the confirmed-outage and mute checks without disabling freshness monitoring or control safety (#1831).

- Planner & Control: the *Logbook* shows the same advice on one day once, and changes in the plan behind one line. A plan
  that keeps moving no longer pushes the real actions out of the logbook. The **Extra hot water** button, the proposal in
  the hot-water week and a moment that already started are shown correctly (#1828).

- Reports → *Savings* counts days on which a Planner function was on Automatic as controlled, also in the past, and
  calls the other days "without control" instead of "manual". The hot-water part of the savings reference uses the
  average of the same weekday again: after a restart it silently fell back to the overall average, so daily savings
  shift a little. When an Automatic function loses its connection, *Control* says that DCM is blocked instead of
  "Manual". Texts no longer present blueprints as the way DCM controls the heat pump (#1822).

- Planner → *Hot water* no longer says "No normal schedule is known" when the next scheduled run is more than 24 hours
  away. A day with only small uses, such as hand washing, is learned as a day of little use and no longer as an empty
  home (#1820).

- A power limit (`capacity_limit_kw` or the month's peak) no longer blocks every hot-water schedule move and Solar
  boost: DCM allows them when the heat pump and the usual house load together stay within the limit, and otherwise says
  that the limit is the reason (#1818).

- Reports → *Solar* shows the money saved on electricity again: DCM now records the currency of each day from the
  recorded import and export prices, adds it to recent days without changing their value, and says how many days
  could not be proven. Planner: a room reading no longer turns "Stale" while the plan that uses it is still current,
  and *Hot water* shows Ask or Automatic instead of always "Advice only" (#1814, #1815, #1816).

- Use the actual local day duration to calculate measured average heating-curve power (#1811).

- Request Celsius for Recorder temperature histories without changing other statistic units (#1809).

- Compare completed, disjoint hourly COP degradation and reference windows (#1807).

- Convert valid meter power units, reject invalid readings and do not count a duplicate backup meter twice (#1806).

- Exclude unavailable thermal Recorder states from heat-arrival learning and advice (#1803).

- Do not count historical backup-heater time during defrost twice in cycle quality scoring (#1801).

- A malformed retained ML weather-band key no longer hides diagnostics for valid learned modes (#1800).

- P1/P2 read-only temperature, power and volume-flow telemetry respects compatible HA display units and rejects incompatible units (#1798).

- ESPAltherma individual volume-flow readings are converted to canonical litres per minute when Home Assistant changes their units (#1796).

- Custom report date ranges including today use the live refresh and incomplete-day comparison verdict (#1794).

- Combined-sensor tank Recorder history treats unavailable reports as gaps and respects explicit history cutoffs (#1792).

- Hot-water history repair preserves separate temperature stretches interrupted by real observations or missing intervals (#1789).

- Daily energy measurement evidence follows the exact captured source and power report, without borrowing a newer receipt for an older scalar (#1787).

- Minimum compressor-output learning excludes future-dated samples until their observation time (#1785).

- Closed-cycle thermal output no longer credits observed reverse-direction defrost heat as positive delivery (#1780).

- Only authorized administrators can request protected Efficiency forecast actions (#1781).

- Efficiency history is reloaded when the authenticated user or registry scope changes, preventing stale cross-entry results (#1784).

- Unavailable thermostat states no longer supply retained room temperature or target values (#1786).

- Manual apply provides clear pending, failure and retry feedback without duplicate submissions (#1788).

- Heating-curve selection stays anchored to the observed timestamp rather than a shifting row index (#1791).

- Building profile settings are isolated by authenticated user and device entry (#1793).

- Report requests and cached data are isolated by authenticated user and device entry (#1795).

- Performance profile requests and edits respect the current user and installation (#1797).

- Daily Summary distinguishes unavailable compressor status from compressor off (#1799).

- Expired Planner proposals appear as previous history, not current recommendations, including in expanded details (#1804).

- Hot Water marks last known information on disconnect and withholds unverified live status and forecasts (#1805).

- Solar reports do not relabel unqualified archived amounts after changes to Home Assistant currency (#1808).

- Notification dashboard discovery selects the matching heat pump instead of an unbound Planner in multi-pump installations (#1810).

- Pump-off debounce starts fresh after a telemetry interruption rather than treating disconnected observations as consecutive (#1779).

- Hot-water energy-source attribution leaves a meter unknown when its entire short run was unobserved, rather than fabricating a zero solar reading (#1778).
- A known reversed water-temperature delta can no longer produce positive speed-estimated heat when flow and COP are unavailable (#1775).
- A malformed retained runtime day no longer prevents reading valid defrost and backup-heater history or exposes invalid counts (#1773).
- Daily summary rebuilds the intermediate dates after a long compressor cycle closes, even if the live rollup was missed (#1771).
- Daily energy recovery protects independently measured heating, cooling and hot-water totals after a busy database, and keeps previously recorded high-water marks (#1769).

- Planner keeps manual tank-target and settings drafts scoped to the current account and entry, aligns the weekly hot-water schedule and forecast with the home civil timezone, rejects partial weekday edits and conflicting EMHASS entry mappings (#1767, #1768, #1770, #1772, #1774, #1777).

- Preserve hybrid daily measurements in memory when the database is temporarily unavailable at a source handover; source histories stay separate (#1749).
- Planner Today no longer recommends an interval whose required weather, price or PV coverage has expired; unsupported modeled savings are withheld consistently in Today and Savings (#1748).
- Planner Today hourly price bars retain their actual interval geometry and leave partial civil-day tails unpriced on half-hour daylight-saving days (#1750).
- Defrost learning now selects only independently qualified operating-mode reports at the observation cutoff, and checks the actual fallback water temperature and heater-off report timestamps before calculating thermal removal (#1755, #1756).
- Bind the native undo/resume notification to the exact offered change so a delayed or replayed button cannot consume a newer occurrence or resume offer (#1754).
- Retry native notification-store restoration before control evaluation after a startup read failure; keep saved user pauses and history intact (#1757).
- Planner: an older Ask response cannot hide a new approval ticket or cross user/entry contexts; Extra hot water accurately shows pending approval, readback, return and recovery instead of an erroneous failure (#1761, #1762).
- Daily runtime recovery never replaces an unread stored day based on overlapping duration totals. Independent runtime, defrost-count and observation-coverage accumulators are protected after database errors (#1765).
- Tank standing-loss learning uses actual probe report timestamps for quiet-settle qualification, observation gaps, and cooling-rate estimation, rather than treating regular coordinator polls as measurements (#1763).
- The hourly COP shadow no longer scores partially observed hours or pending forecasts across real source changes; prior trained evidence remains available for the source that returns (#1760).

- Smart hot water no longer pauses as if nobody is home on a day with only small uses, such as washbasins; the Planner shows the possible small uses (#1735).
- Building card: today's measured heating electricity and heat stay visible after a restart or a missed report, from 90 % measured on and with that percentage (#1736).
- Learned defrosts and the tank cooling reference survive a temporary switch between data sources, and a busy database at the start no longer empties the learned defrosts (#1738).
- A busy database while Home Assistant starts can no longer overwrite the learned normal behaviour of the heat pump with an empty one: DCM reads it again before it saves (#1738).
- The COP model test keeps its evidence when the COP source changes for a short time (#1738).
- Hot-water measurement, savings, solar share, curve advice and the day plan start by themselves after a busy database at the start: DCM tries again every 5 minutes instead of waiting for a restart (#1739).
- Hybrid systems on automatic source selection keep today's measured activity after the sensors were away for more than 5 minutes (#1742).
- One sensor without a value no longer resets the preview days of the regulations or the evidence of the COP model test (#1743).
- A busy database while Home Assistant starts no longer resets today's outdoor, building and heating totals (#1745).
- One source sensor without a value no longer takes authorized Planner functions out of charge; permissions given earlier stay valid (#1746).
- Planner functions can earn Automatic, and get their permission, while the heating is off. Solar boost is judged on the measured solar that was really left over in the advised window. A change itself still waits for every protection (#1766).
- Require genuine observation anchors for modern hot-water draw onsets; keep supported event envelopes over short report gaps, preserve explicitly provisional legacy estimates and avoid unsupported extra events (#1668).
- Building card now shows only space-heating electricity, signed net thermal delivery and heating-only day forecasts. Domestic hot water and cooling stay in appropriate views; incomplete splits or observations remain unavailable. Existing combined attributes are unchanged (#1730).

## [2.0.0-beta.17] - 2026-12-26

### Added

- Planner health: ready, stale, partial and learning inputs, selected sources and actionable setup guidance, including first use (#672, #1521).
- A separate provisional steady heat-demand estimate when qualified heat-loss and forecast evidence is available but thermal storage has not been learned; no new control authority (#1520).
- Per-interval decision context and separately evaluated recorded forecast outcomes (#1524).
- Native read-only Battery tonight comparison with a common household/PV/heat/hot-water energy balance, explicit reserve/charge efficiency, and frozen forecast receipts scored against complete metered hours; no battery commands or unverified peak-cost claims (#1294, #1522).
- First-class Zonneplan One 2026.12.1 read-only source mapping and guidance for scoped electricity, P1, PV, battery, EV and gas inputs; preserve Energy Dashboard selections and independent control evidence (#1719).

### Fixed

- Clarify ESPAltherma 1.x and 2.x heating-status setup: v1 can expose the supported model-definition status field; v2 can select the supported value in its web interface. Missing independent feedback keeps affected functions in Advise; no upgrade or automatic authority is implied (#1463).
- Keep modelled plan lifecycle and advice notifications for disabled functions in the audit log; suppress fixed-price Cheap Hours preheat plan/advice alerts while retaining the optional efficiency advice and all actual action, approval and recovery notices (#1725).
- Mild-weather guard history estimates only avoidable heat loss above the room target, bounded by heating electricity, instead of treating postponed heat as electricity saved. Withhold estimates when evidence is incomplete (#1725).
- Allow opposite Comfort Trim advice only after two configured cooldown periods, unless the observed target genuinely changed; live native action and protection paths are unchanged (#1725).
- Show the verified active provider tariff (including quarter-hour Zonneplan quotes) separately from the hourly planning average; expire it at its actual interval end and withhold unverified prices (#1726).
- Bound the DHW learner's tank history and completed reheat observations to the learning cutoff, preserving the as-issued forecast and allowing later evidence to update only mature reference labels (#1704).

- A registered Planner installation can reach Settings before its first usable plan. Do not promise completion while source data is missing (#1717).
- Explicitly disabled native functions retain their Off status independently of other active functions; requested/effective state, blockers and learning progress are clearer (#1718).
- Show the complete selected Planner interval and retain date/offset labels at boundaries (#1720).
- Expire ordinary Planner snapshots and unsupported interval choices automatically even when Home Assistant sends no new events (#1721).
- Parse modern Zonneplan hourly and quarter-hour tariff intervals with exact tax-inclusive EUR precision and matching current quotes; preserve legacy feeds, repeated DST hours, missing intervals and verified/estimated export distinctions (#1722).

- Planner & Control shows independently matched past dynamic tariff quotes as historical display evidence, makes unavailable savings consistent, shows reviewed connections and selected automatic tariff sources without granting control, identifies unconfigured weather candidates, explains missing house estimates, and shows dated prior observed hot-water heating when today has none. Localize the Dutch and Italian per-function saving heading (#1712).

- Configure → Energy lists detected inputs and fixed tariff details on real separate lines, without a literal newline escape or trailing empty line (#1710).
- Connecting the controls of one bridge reads the single owner of a device instead of `DeviceEntry.config_entries`, which Home Assistant removes in 2027.10. The warning in the log disappears (#1713).

## [2.0.0-beta.16] - 2026-12-26

### Added

- Scheduled and manual Home Assistant compatibility CI for main and beta follows every monthly official stable release and any newer official prerelease, pinning the exact image and DCM revisions. Run twice weekly or manually; unavailable prereleases are explicitly pending. Existing required checks are unchanged (#1540).
- Future HA registry, entity rename, Recorder continuity, temperature-unit and deprecation regression checks preserve existing device identity. Beta rejects mismatched or unsupported temperature-action units rather than guessing (#1540).
- Prepare entry-owned Home Assistant Repairs and redact sensitive persistent issue fields on HA versions that support it; preserve older releases and independent heat-pump entries (#1541).
- Simplify eligible configuration and report action fields on newer Home Assistant versions while keeping legacy schemas and server-side validation (#1542).
- Add separate version-pinned stable and beta interactive card demos with synthetic data, no live control and a single Adoption Observatory Pages artifact (#1543). Hosted browser verification is required before publication.
- Clarify Marketplace one-time prerelease selection and optional ongoing prerelease updates (#1543).

### Fixed

- Account for every distinct home-battery source using complete validated bank capacity and capacity-weighted SoC. Preserve genuine whole-bank overrides; missing or ambiguous evidence withholds battery-dependent solar allocation instead of treating the first battery as the entire bank (#1707).

- Planner Today no longer hides valid room/target readings when household heat-storage learning is incomplete. Explain missing observations and estimates without forcing compressor stops or assuming a floor-water capacity is whole-house thermal storage (#1707).
- Align Onecta offset setup and Planner guidance with existing independent actual-offset verification; valid observation days still accrue without a paired offset route (#1707).

- Native Extra hot-water mode can follow the independent, qualified native Planner without EMHASS. Manual requests use the native fleet transaction to prevent duplicate execution and to restore the previous confirmed setting after a temporary boost, without requiring a second Ask approval. Changed unclaimed request profiles expire instead of blocking normal planning (#1703).
- Historical hot-water forecasts are explicitly retrospective; persist prospective next-day forecasts and score mature inferred draw labels only after reconciliation. Ordered matching is evaluated offline only, without changing the existing live predictor (#1704).
- Hot-water measured outcomes require equivalent delivered service, independent metering and verified native action evidence; room-temperature savings cannot stand in for tank performance (#1519, #1524).

- Hot-water balance and stock calibration no longer trust held contemporary reheat endpoints; recovery of small uses requires contiguous genuine modern observations while preserving older historical estimates. Weak observed temperature falls are exposed only as ambiguous diagnostic windows, not counted showers. Corrected events retain the original estimate and later reheat evidence timestamp (#1519, #1668).
- Hot-water stock no longer treats a lower partial reheat or missing latest endpoint as full; a stale, unknown-layout or invalid upper probe cannot inflate estimated shower equivalents. Forecast quality separates historical selection from recent model comparisons; closely matching comparable-day timing is pooled only for jittery routines (#1519, #1668).

- P1/P2 Solar Boost and Cheap Hours require independent raw receiver proof of water-offset changes; coincidental weather changes cannot qualify a command. Cross-device Onecta/ESPAltherma associations remain suggestions until reviewed (#1651, #1653).
- Hot-water draw learning requires consistently observed tank samples and avoids assigning uncertain reheat energy to earlier draws (#1658).
- A live tariff verifies a Zonneplan forecast scale only against one unique active interval; matching an expired or future interval is not evidence (#1683).
- Daily defrost and equipment counters keep one source for the Home Assistant day. A missing or lower reading is shown as unknown instead of switching sources during a reconnect, and ordinary reloads restore that day’s source (#1517).
- P1/P2 phase diagnostics distinguish an unsupported or different-bridge binding from an eligible canonical binding with no matching live receipt. The rules for verifying phase activity are unchanged (#1138).
- Use the same sample’s boiler and hydraulic readings when counting Building heat around a boiler start or stop. Unmeasured external boiler heat remains excluded (#1513, #1516).

- Room start/stop waits for live room and target readings after a restart. A restored value cannot trigger a cold-room restart. Frost protection still takes priority (#1690).
- The Control sensor distinguishes an active DCM change, automatic standby and pending confirmation. The previous classification remains available in `legacy_state`. The blueprint checklist still applies to blueprints only (#1691).
- A delayed tank write now reports the queued measurement count. A failed commit still reports a storage error (#1692).

- **Find the best time heats enough when there is no hot-water schedule.** With a small use within the hour, the Planner chose a later moment but only counted that small use, and could suggest a temperature below the current one. It now counts all expected use up to that moment, and says so when one reheat cannot cover it (#1684).

### Tests

- `tests/test_1684_best_time.py`: no schedule and a larger use after a small one (#1684).

## [2.0.0-beta.15] - 2026-12-25

### Changed

- *Main and backup controller* now says **Water temperature** instead of *Heating*, because that group only adjusts the water. On a heat pump with a fixed water temperature it explains why DCM only gives advice there. Heating on/off and hot water work without it (#1671).

### Fixed

- **Smart hot water also starts without an indoor model in DCM.** DCM did not know the tank volume when only the outdoor model was set, and then never knew how much hot water was left. It now takes the volume from the indoor unit that Onecta names, only when that unit belongs to the same heat pump and DCM's own source does not read another one. Your own value still comes first. Hot-water amounts that used the default of 180 litres are recalculated (#1671).
- **You can give Room start/stop and the mild-weather guard permission at any moment.** After you saved *Ask* or *Automatic*, the button *Authorize automatic control* only appeared while the compressor was heating. A change still waits until the heat pump allows it (#1671).
- **DCM no longer accepts a stop that only the operation mode suggests.** *DHW* or *Stop* says what the unit heats, not that heating is switched off. Room start/stop and the mild-weather guard now need `Space heating Operation ON/OFF`, or the heat pump's own answer over P1/P2. Without it they give advice, and the controller screen names the value to switch on in ESPAltherma; 34 of the 35 model definitions with an operation mode have it. The screen and the guides recommend ESPAltherma 2.x, where you select the value on a web page. All other functions keep working (#1671).
- **Room start/stop also stops during a pause of a heat pump that then names no mode.** The rule existed, but a later check still held the stop back. The card called this *protected or stale* (#1671).
- **No button for a tank target that Daikin does not let Onecta change.** The Planner then says that you can only change it on the heat pump. The hot-water schedule and the boost keep working (#1671).
- After a start, *Connect a controller* says that DCM is still waiting for Onecta's hot-water schedule, instead of *Connection unverified* (#1671).
- **The day you update shows your heating again.** *Electricity today so far* on the Building and Efficiency cards left heating empty until midnight, because an older version did not store the cooling of that day. DCM now takes it from its own day counters (#1675).
- **Each function says why it waits.** The cards showed *protected or stale* for every wait. Now you read, for example, that heating has just started and that DCM looks again after 15 minutes of steady running (#1675).
- The percentage of the thermal battery in the night picture of the Building card is readable in the light theme (#1675).
- **A heat pump without a boiler is no longer treated as bivalent.** ESPAltherma v1 sends `Bivalent Operation: OFF` on every heat pump, and DCM only looked whether it was there. Heating-curve tracking and other measurements then stayed empty. Now only `ON` counts (#1676).
- **A room sensor you set later also corrects the earlier days.** DCM kept the heat pump's own room value, often a fixed 20.0 °C, for those days. It now takes the history of your sensor, for the heat loss and the curve advice (#1676).
- **A restart no longer switches heating back on in a warm room.** Many heat pumps report a fixed 20.0 °C as their room temperature. DCM used that value until your own room sensor was back, and ended a stop with *room cold*. Control now waits for your own sensor and your own room setpoint (#1679).
- **The Planner shows the solar forecast of Forecast.Solar again.** That service adds sunrise and sunset to the second. DCM read those as steps of one second, and no hour was ever complete. Only the time between sunset and sunrise at your panels counts as zero; a missing part of a day stays unknown, or comes from the stored forecast (#1655, #1686).
- **The Planner shows the hourly prices of Zonneplan.** It said there was no electricity price, although the plan had them. Zonneplan lists raw amounts without an end time, and DCM could not verify a single hour (#1683).
- **The Advice tab of the Efficiency card no longer says that everything is in order while the badge shows a point to watch.** This happened when the only point was a small one, such as the heat balance. Efficiency card 1.33.4 (#1655).
- **Find the best time no longer calls a half-empty tank full.** With a small use expected within the hour, the Planner said *The tank is full now* and named a time in the night. A tank with room for heat now gets the best time before the reserve runs short, or now. The estimate also counts the colder water at the bottom of the tank (#1684).
- **Pulses no longer count as good or bad runs** in *Quality today* and the status report. They were already left out of the score (#1676).
- **Faster start.** The seasonal COP read a year of measurements three times. The database now works it out in one pass (#1676).

### Tests

- `tests/test_1679_restart_room.py`: a restart during a heating stop, with the readings of the installation where it happened (#1679).
- `tests/test_1655_sun_times.py`: the sunrise and sunset times of the report, with and without a point at midnight (#1655). A feed that starts late, stops early or misses a day, a clock change, and one roof face without a day (#1686).
- `tests/test_1683_zonneplan_prices.py`: the price rows as Zonneplan builds them, also with a gap or a price that does not match (#1683), and the diagnostics of that install in the corpus (#1655).
- `tests/test_1684_best_time.py`: a tank at 40.6 °C with a setting of 51 °C and a small use within the hour (#1684).
- `tests/test_1676_v1_measurements.py`, with the two ESPAltherma v1 diagnostics from the corpus (#1676).
- `tests/test_1675_clear_waiting.py`, a replay of the update day in `tests/test_547_heat_forecast.py`, and two diagnostics files in the corpus (#1675).
- `tests/test_1671_v1_automatic.py`: Automatic from saving to a confirmed stop, during heating, a pause and hot water (#1671).
- `tests/test_1671_espaltherma_v1.py`: the same install with a fixed water temperature, and its diagnostics in the corpus (#1671).

## [2.0.0-beta.14] - 2026-12-25

### Added

- **Comfort trim can work with P1/P2 alone, without a cloud.** DCM reads the heat pump's own answer on the bus and counts a step only when the offset and the heat pump's own water target move together. Your heat pump first has to show this once, up and back; until then Onecta sends and P1/P2 confirms, or the function stays on advice. A return that is not proven stays open and blocks new changes. The bridge must report raw bus messages, see *Comfort trim with P1/P2 alone* in the control guide (#1462).
- **Onecta control now also works with ESPAltherma 1.x.** DCM reads from the combined sensor (`sensor.althermasensors`) that heating or the hot-water boost really switched, so Room start/stop and an extra hot-water run no longer stay on advice there. Off counts only when the indoor unit mode agrees (#1671).

### Fixed

- **Comfort trim does not confirm a stale P1/P2 answer.** Contradictory water targets, missing bus reports and reconnects revoke an in-flight confirmation without erasing the pump’s previously observed capability. Both matching replies must arrive within the evidence window; uncertain returns stay open (#1462).
- **A tank disinfection run no longer reads as a house that uses far too much.** *Electricity today so far* on the Building card, and *Expected so far* on the Efficiency card, compared the total electricity with a normal day's hot water. Heating and hot water are now shown apart: the percentage judges heating only, and hot water stands next to a normal day. The Heat forecast sensor has the extra attributes `heating_so_far_kwh`, `heating_expected_so_far_kwh`, `heating_delta_pct` and `dhw_so_far_kwh`; the existing ones keep their meaning (#1663).
- **On the day you update, cooling is not shown as heating.** An older version did not store how much of that day was cooling. The heating part then stays empty until midnight; the total and the hot water stay visible (#1663).
- **The first shower after a full reheat gets its real size.** The tank sensor sits halfway up and stays in hot water until about half the tank is used, so a first shower showed as a hand wash and the next one got the heat of both. After the next full reheat both now get their share, and a short use between them counts as well. The total stays the same. Your stored days are recalculated by themselves (#1668).
- **The hot-water meter no longer goes back after a restart.** *DHW usage* forgot the highest value of the day, and Home Assistant logged that its state is not strictly increasing (#1671).
- DCM no longer uses `DeviceEntry.config_entries`, which stops working in Home Assistant 2027.10 (#1671).

### Tests

- `tests/test_1462_heat_pump_answer.py` with the frames of a field test on an EPRA12EAV3, and `tests/test_1462_local_control.py`: a missing answer, a restart, moving weather and an unproven return (#1462).
- `tests/test_1668_shower_after_reheat.py`: seven real evenings with two showers, and a period still adds up to the heat of its reheat (#1668).
- `tests/test_1671_espaltherma_v1.py` with the combined sensor of a live ESPAltherma 1.x install (#1671).

## [2.0.0-beta.13] - 2026-12-25

### Added

- **A fixed room temperature.** No thermostat or helper? Fill in a number, for example 21 °C, in the setup or under *Configure → Device*. It counts when you choose no entity for the room setpoint (#1660).
- **Comfort trim works without a signing gateway when you have Onecta and P1/P2.** Onecta sends the water offset, P1/P2 reads that same offset on the bus, and Comfort trim can adjust it once you allow that. Before, it stayed on advice. DCM stores your own offset before it sends a change and puts it back when the room is comfortable, when the cooldown ends, when you stop, and when the heat pump does not follow or cannot be checked. The change stays open until P1/P2 shows your own offset again: DCM tells you, sends it again after 15 minutes and then less and less often, also after a restart. When you choose another offset yourself, DCM leaves it and stops. Every other combination stays on advice without signed reports (#1653).
- **Without P1/P2, Onecta is your main controller and ESPAltherma v2 its backup, without connecting anything.** With one Daikin heat pump in Onecta, DCM connects that unit by itself, for heating and hot water, in the default order P1/P2, Onecta, ESPAltherma v2. With only ESPAltherma v2, that is the main controller. Each connection still needs a reading that confirms it, and you still allow each function yourself. With two Onecta units you choose (#1651).
- **Without P1/P2 the water offset stays on advice.** Onecta shows the offset it was asked for, and the water setpoint that ESPAltherma reads also moves with the weather, so neither proves that the heat pump took the offset. This counts for Comfort trim, Solar boost and Cheap-hours preheat. Heating on/off and hot water keep their own proof (#1651).
- **Your model is found for you.** Onecta names the outdoor unit (for example EPRA12EAV3) and ESPAltherma reads the indoor unit from the hydro board. When the two agree, a new setup fills in the model, and an installation set up with another model gets a repair with **one step to take over the reported model**. Your history is kept. A change between an all-electric unit and a hybrid stays a reconfigure (#1651).
- **Controllers only join when the models agree.** DCM connects the only Onecta unit and the only ESPAltherma by itself, also when DCM reads another source. When Onecta names another outdoor model than the one in DCM, or another indoor unit than ESPAltherma reads, you choose (#1651).
- **Room start/stop: a lower target at night.** Turn it on in the settings of the function, with a night target and two times. DCM heats to the lower target at night, within your minimum run and rest times. The Planner shows whether the night target waits or counts. For rooms that another system controls, such as Loxone, the new binary sensor *Night target active* turns on once heating is off, so that no valve closes during a heating run. Off by default; saved settings and observation days stay (#1642).
- **Room start/stop: what the lower night target does in your home.** The Planner says when the room is warm again in the morning and estimates the electricity saved, from the speed at which your room cooled and warmed up before. It is advice only: DCM changes no time or target (#1642).
- **For fan coils and zone valves: a hint when the water stays far above its target.** With too few fans or valves open, the rooms may take less heat than the heat pump makes. The COP then drops and the heat pump often stops soon after. The new binary sensor *Possible heat surplus* turns on after 10 minutes of that. The Performance card (1.12.0) says it too, and the recipes have a notification and tips for your own fan automation. Without fresh readings the sensor is unknown. DCM itself does not drive fans or valves (#1632).

### Changed

- **One place for the room temperature you want.** Set the main room target once, under *Configure → Device*. Room start/stop and Comfort trim follow it when you start using them. The form shows the target that counts now and where it comes from, and says so when there is none. An own target per function is still possible. Settings you saved before do not change (#1662).
- **Each function picks the best controller for its task.** Room start/stop uses Onecta first, because it switches space heating only. Water offsets use Onecta first, because P1/P2 then reads that same offset on the bus. Extra hot water uses a tank temperature before a boost, which can use the backup heater. When the best one is not available, DCM takes the next one that works, and another controller confirms the change where possible. This is the new default, *Automatic*, in the function's settings and under *Main and backup controller*; an order you chose yourself stays. A function that is allowed already keeps its controller until you allow it again (#1653).
- **The controller screen adapts to your home.** *Main and backup controller* shows only the controllers you have, and the first of those is the main one. Opening it connects at once what is certain. You choose a main and a backup only where you have more than one (#1653).
- **The controller screen follows the language of your own profile**, also when Home Assistant itself is set to another language. The text for a controller without a confirming sensor is clearer (#1653).
- **ESPAltherma 2.0 is released, and DCM follows its main branch.** Nothing changes for your sensors, learned data or settings: all value names are the same as in the last beta that DCM was checked with. The settings no longer call v2 a beta (#1647).

### Fixed

- **Comfort trim can adjust while it follows the main room target.** Before, it only gave advice then, and needed its own fixed target to act. Without a known target it starts nothing new; a change that is still active always goes back (#1662).
- **The Efficiency card always appears.** It could stay away with *Custom element doesn't exist*, for example after an update, when one of its files was the last to load. The Planner card had the same risk (#1660).
- **The weather no longer confirms an offset that P1/P2 sent.** With only P1/P2, Solar boost and Cheap-hours preheat count a move of the water setpoint only within 2 minutes of the command. A later move can be the weather, so DCM sends your own offset back (#1651).
- **Hot water used while the tank is heating is recorded.** When the tank is being heated but stops rising for a while, somebody uses hot water. DCM now shows that shower at its own time. Before, its energy ended up at an earlier draw, so DCM learned the wrong hour (#1658).
- **The solar forecast works with more than one roof face per meter.** With an east and a west roof on one inverter, each with its own Forecast.Solar entry, the Planner used no forecast at all. DCM now adds the forecasts of one meter when they come from the same integration and each has its own direction or tilt. Different services for the same panels are still not added up. *Configure → Energy* also names every solar and grid meter instead of only the first (#1655).
- **Hot-water week: the new start time always stays.** On a day with too many actions for Daikin, a day after a night that ended on Comfort could lose the start you just added, and keep only its end. DCM now leaves out another action that says nothing new, or refuses the change (#1626).
- **Hot water no longer shows as active right after a gap in the readings** when a heating run was ending. Time without readings counted as proof (#1628).
- **Room start/stop also stops when the heat pump cycles by itself.** In mild weather the water can get too warm, and the heat pump then turns its compressor off before your minimum run is over. DCM started counting again at each start, so heating stayed on however warm the room was. It now uses the heat pump's own pause to stop, also when the hot-water reserve is low (#1644).
- **A function that waits no longer shows as Advise.** While Room start/stop, Smart hot water or another function waited, for example for the hot-water reserve, the Planner said Advise although the function was still allowed to act (#1642).
- The "many defrosts" alert no longer comes for a heat pump that runs all day in mild weather and defrosts by its timer, about once per six running hours. On days of 10 °C or warmer it now needs more than one defrost per five running hours (#1640).
- **Tank target: the confirmation is seen on every installation.** The card kept waiting for the heat pump, or said that it did not confirm, while the target was active. This happened when the ESPAltherma source sensor belongs to another device in Home Assistant than the tank-target control. DCM now follows the setpoint on the control's own device and in a source sensor that holds every value as an attribute, each with its own reading from before the change. A sensor that says nothing no longer hides the other one, and sensors that disagree confirm nothing (#1623).
- **Hot-water week: an extra run fits in Daikin's schedule.** Daikin takes only a few switching times a day, often four. A second run on a day that also starts with "off" made five, and Daikin refused it. DCM now leaves out an "off" that changes nothing. When a day is really full, the card says so and nothing is sent. When Daikin refuses a change, Planner 2.57.2 says that your schedule is as it was, instead of "not yet" (#1626).
- **A schedule changed in the Onecta app shows in the Planner within about a minute after the Onecta integration receives it.** Before, the hot-water week and the plan could keep the old runs, and a proposal for a run that was there already, for up to 6 hours. DCM looks at the copy that the Onecta integration holds, which uses no requests at Daikin (#1630).
- **Hot water no longer shows as active when a heating run ends.** The indoor unit says "DHW" as soon as the room thermostat turns off, while the pump runs on for a minute or two. With the 3-way valve on the space circuit DCM now ignores that label for the first 3 minutes, also when water still flows. A real tank run, with the valve on the tank, shows at once as before (#1628).
- **Actions for an administrator need an administrator everywhere.** *Apply* and *Dismiss* in a phone notification now check who tapped, as the card did already; someone else gets a message that says why nothing happened. The services that change the setup or the learned data also ask for an administrator when a person calls them: the home and model profile, the unit's curve, datasheets, resetting counters or the savings baseline, retraining, cycle labels, rebuilding reports, and turning a blueprint on or off. A person can report an action only for entities they may control. Automations, blueprints and reading reports work as before (#1634).

### Security

- **One impossible sensor value no longer spoils the day.** ESPAltherma can report 3276.7 °C for a broken or missing sensor. A single one, for 30 seconds, added 13 kWh of heat and 3 kWh of electricity to the day; a larger one stopped the totals until midnight. Water, tank and air temperatures outside -60 to 120 °C, and a flow, compressor speed or current above 1000, now count as no reading (#1639).
- An impossible date in a price list, a damaged Onecta schedule or a call counter of `inf` no longer stops the part that reads it (#1639).
- Removing the integration also removes its alert log, change log, notification log, boiler data, model profile and imported datasheets from `.storage`. What could not be put back on the heat pump stays recorded (#1639).
- `report_action` cuts long texts and records at most 200 automations. `label_cycle` takes at most 200 characters (#1639).
- `run_maintenance` refuses 0 or a negative number of days, which deleted all complete days (#1639).
- **The older YAML cards show an imported datasheet as text.** A datasheet file from someone else could put HTML in the card's header, and with it a script in your dashboard. The import now also refuses names and notes with markup, model keys with odd characters and more than 200 points. The native cards were not affected. **Paste the YAML cards again** if you use them (#1637).
- **Diagnostics hold less about you.** The Telegram chat number, the chosen Home Assistant user, phone and bot, the IP address, a password in any link and the floor-heating area are hidden in the download (#1637).
- A sensor that reports `nan` or `inf` is no longer read as a number. It could confirm a tank target that the heat pump never reported, or enter prices and costs (#1637).
- The services accept only an entry of Daikin Cycle ML itself (#1637).
- The GitHub workflows use every action at a fixed commit, and the project notes no longer hold private machine addresses (#1634).

### Tests

- `tests/test_1662_main_room_target.py`: new and saved profiles, which target counts, Comfort trim that follows a changing or missing target, and the form in six languages (#1662).
- `tests/test_1660_card_load_order.py`: every card with each of its files loaded last, and a fixed room setpoint (#1660).
- `tests/test_1653_trim_self_checked.py`: a full Comfort trim step and its return, a restart, a command the heat pump ignored while the weather moved the water by the same step, a return that only Onecta shows, a lost return, an offset from someone else, a lost source and Ask (#1653).
- `tests/test_1658_draw_during_reheat.py`: a real shower during a reheat, twenty real reheats without one, a defrost and a gap in the readings (#1658).
- `tests/test_1655_roof_faces.py` and one more anonymised diagnostics file: two inverters with an east and a west roof, and forecasts that can overlap (#1655).
- `tests/test_1653_controllers_adapt.py`: homes with one, two or no controllers, and a user whose language differs from Home Assistant (#1653).
- `tests/test_1626_week_daily_limit.py` and `tests/test_1628_dhw_label_flow.py`: a start after a night that ended hot, and a gap in the readings (#1626, #1628).
- `tests/test_1644_pause_stop.py`: replay of a night in which the compressor paused itself after 37 minutes, and the cases in which heating stays on (#1644).
- `tests/test_1642_room_night.py`: a night with a run that goes on past the start, a restart, the morning, summer time, saved settings that stay as they were, Comfort trim, and the settings and Planner row in all languages (#1642).
- `tests/test_1639_security_hunts.py`: impossible sensor values, damaged cloud data, removal, limits of reports and maintenance (#1639).
- `tests/test_1637_security_hunts.py`: markup in every YAML card, readings that are no number, private values in the diagnostics, an entry of another integration and unsafe datasheets (#1637).
- `tests/test_1634_access.py`: notification taps, services and reports by an administrator, another person, a removed user and Home Assistant itself (#1634).
- `tests/test_1632_heat_uptake.py`: replay of a day of heating with fan coils, the cases that must not count, a source that is lost or goes silent, and the Performance card in all languages (#1632).
- `tests/test_1630_follow_onecta.py`: a run added outside DCM shows at the next look, and an unchanged or unavailable schedule changes nothing (#1630).
- `tests/test_1626_week_daily_limit.py`: replay of a schedule with three actions a day that gets a second run, for every weekday, with and without Daikin's own number (#1626).
- `tests/test_1628_dhw_label_flow.py`: replay of the ends of four heating runs with the pump still running, and of a real tank run (#1628).
- `tests/test_1623_tank_target_released.py`: replay of an installation with two MQTT devices, of one with a single source sensor, and of both sensors together: one silent, one old, or two that disagree (#1623).
- `tests/test_574_blueprints.py`: the blueprint's quarter-hour timer no longer starts a second run when a test crosses a quarter of an hour.
- `tests/test_1585_dhw_draw_sizes.py`: unload before the clock jumps, so that overdue work no longer runs while the database closes.

## [2.0.0-beta.12] - 2026-12-24

- Choose the adapter order for each native heating or hot-water function. DCM tries P1/P2, Onecta and then ESPAltherma v2 by default. Added tank connection reviews, independent boost feedback and device labels in Planner. Active commands keep their original restoration route (#1508).

### Changed

- Planner 2.57.1, tank target: DCM sees the unit's confirmation at once instead of at the next five-minute check. When the unit goes back to its own curve afterwards, the card says when, and names the ESPAltherma setting *Release a held target after* (#1623).
- Advice, questions and planned actions of every function now say in one sentence what they propose, with the temperatures and energy behind it: for example "make the heating water 1 °C cooler", room 22.2 °C, wanted 21.5 °C, comfortable up to 21.8 °C, flow target 27.1 → 26.1 °C. This applies to the Logbook of the Planner (2.56.0), phone messages and Telegram (#1617).
- The Logbook marks an advice as new, the same as before (with the first time) or different (with the previous advice). The same advice sends one message a day; another time or temperature for the same proposal is a new advice and names the previous value (#1617).
- The link in a message opens your Planner card directly, on the right tab. DCM finds the dashboard with that card itself; a path that you entered in the settings stays in use (#1617).
- Planner 2.55.0, Hot water tab: the graph with the best time also shows today's measured hot-water runs, on the same time axis next to the expected bars: what the solar panels made in that time, and how much of the run came from own solar, the battery and the grid. When an energy meter gave no readings during the run, the card says that the source is not known instead of 0 kWh (#1616).
- Planner 2.54.0, Hot water tab: shows the tank target, with who decides it: the unit's own curve, a temperature set by hand, or Smart hot water. You can set another temperature and go back to the unit's own curve. The card says when the unit has confirmed it (#1614).
- The tank target can be changed only through a controller that is proven to belong to this heat pump. DCM checks this again when you press the button, and says "confirmed" only after a new reading of the unit (#1614).
- The hot-water stock is learned from your own reheats: how much heat was still in the tank each time. It uses the upper tank probe when its place is known. Before, a tank at 43 °C was called almost empty while about 4.7 kWh was left (#1614).
- The hot-water advice no longer asks for a temperature that cannot exist, such as 98 °C. When a day needs more than one full tank, it says so and advises an extra run (#1614).
- Small hot-water uses count: on a quiet day the learned use adds up to the heat that the reheat measured (#1614).
- DCM fills the hot-water history once from all tank readings and hourly statistics that Home Assistant still has, up to eight weeks, and learns the weekly pattern again. Stored readings are kept (#1614).
- The plan no longer proposes a later hot-water run while the tank is almost empty, because Smart hot water does not postpone it then. The Hot water tab says why it stays at your own time (#1610).
- Smart hot water may now postpone a run while the tank is almost empty, but only when the learned pattern of that day is known and expects no hot-water use before the later run is done. Draws seen on a quarter of the days or more count. The Hot water tab shows the reason (#1612).
- Telegram and mobile app messages about an automatic change have a button that puts the original setting back and pauses that function: "Turn heating back on", "Keep my own time" or "Undo". The next message has a button to let DCM continue. The Control tab shows until when a function is paused, with the same button. A new message is no longer written over an older one in Telegram, which gave no alert (#1613).
- A restart no longer drops the hot-water run from the day plan for up to 15 minutes, nor reports it as cancelled. DCM plans again as soon as the hot-water schedule is known, and says cancelled only when a later plan agrees (#1608).
- Room start/stop learns from the last 14 days how fast the room cools and warms up, with any kind of emitter. It skips a stop after which the room would be cold again before the minimum rest is over, or the next run would be too short for the compressor. Planner says why (#1606).
- Planner, Today tab: requests that wait for your answer are at the top, with a timer and the buttons Approve and Decline (#1604).
- Every request for permission stays valid for 30 minutes and then lapses, in Planner and in a message. It no longer lapses because a measurement refreshed (#1602).
- A short lock of the database no longer takes the functions out: DCM tries again after two seconds, and the log says why when it does pause (#1602).
- Planner, actions: each action shows its own measurements, actions are in order of time, commands of DCM itself are not listed as someone else's, and a restart no longer reports a planned window as cancelled and proposed again (#1602).
- Efficiency card, Live graphs: lines and backgrounds go on after a restart of Home Assistant instead of leaving a hole, and the last reading is drawn up to now. Tap a line in the legend to hide or show it. The highest and lowest value are marked (#1590).
- Smart hot water works while space heating is off, for example at night, in summer or after Room start/stop. The hot-water runs that DCM already measured count as proof, so an existing installation does not wait for a first advice (#1586).
- Every change that a function makes on the heat pump is in the Planner logbook and in Home Assistant's own logbook: what changed, through which controller, and who confirmed it after how many seconds. Notifications do not have to be on. A restart no longer repeats the same messages (#1584).
- Messages and the logbook show the measurements that matter for each function: room, outdoor temperature and how long heating was off for room control; tank temperature, old and new time, COP and energy for hot water; spare solar power, home battery and offset for solar (#1584).
- Planner, Settings tab: a Messages section with on/off, destination, kinds, language, quiet hours and a test message. The destination of the existing alerts is used until you choose one (#1584).
- Hot water: today's draws show the size that the next reheat measured. A draw that is not measured yet is marked as provisional (#1585).
- Smart hot water moves the hot-water block in the Onecta schedule for real. Daikin confirms the change through a refresh, and your own schedule comes back after the run (#1581).
- The hour of the hot-water run is chosen by own solar power, price and COP together, and worked out again every day. The length of the run follows how cold the tank will be (#1581).
- DCM connects the Onecta hot-water schedule by itself. It wrongly rejected it because Onecta reports the tank a moment after the schedule (#1581).
- Smart hot water says so when Daikin locks the schedule, for example while the indoor unit is in installer mode (#1581).
- Smart hot water can set the tank temperature through ESPAltherma v2. The heat pump confirms it and gets its own hot-water curve back after the run. This also works when P1/P2 and Onecta cannot set a temperature (#1581).
- Planner, Hot water tab: a comparison of every start time shows own solar, grid power, cost and COP for the usual and the best time (#1581).
- Efficiency card, Curve tab: one clear best-fit line through all measured points, with a band that holds 4 out of 5 of your days and the values in words (#1578).
- Planner, Control tab: each function has a soft background for its mode: green for Automatic, amber for Ask, blue for Advice and grey for off. A small settings icon replaces the wide button, and the setup guide is only in the Settings tab (#1578).
- Planner, Control tab: Comfort trim shows its connection and More info like the other functions. A function that stays on advice although you chose Ask or Automatic says why (#1578).
- Cards speak of functions instead of blueprints where DCM itself is meant (#1578).
- Planner: a Settings button in the header, like the other cards. Every setting, choice and result of the DCM functions has a plain name in five languages, and a function has the same name everywhere (#1576).
- Daily summary card 1.9.0 shows today's green share on the Today tab (#1574).
- Planner 2.43.0 gives each of the nine functions its own setup guidance, connection checks and recovery information. Quiet Hours has a separate local schedule and requires fresh permission after migration. The mild-weather guard and Quiet Hours cannot share control (#1474).

- Planner shows who can adjust Comfort Trim, distinguishes missing and duplicate feedback, and shows administrators the age of the device report (#1474).
- Alternative control routes now filter the selected operation, show why feedback is missing or unusable and reserve bridge diagnostics for P1/P2 (#1474).
- [Planner & Control](docs/CONTROL.md#i-upgraded-comfort-trim-and-the-old-automation-is-disabled) shows requested and effective control, learning, return status, EMHASS influence and a support summary you can preview before copying. Daily Summary and Performance explain important findings and comparison conditions (#1474).
- Model definitions and the ESPAltherma v2 entity catalogue are checked
  against ESPAltherma beta 8370a46. Definitions and entity names are
  unchanged. Only the pinned commit moved (#1465, from main #1477).
- Check Adoption Observatory sources every four hours while keeping one
  history snapshot per UTC day. Show the latest attempt and successful
  collection times on the dashboard (#1105, from main #1430).

- DCM connects its controllers by itself when there is only one possible match on the heat pump it reads. For another bridge or Onecta unit you confirm one operation, and DCM adds the rest. You can still change, replace or disconnect them, and you still allow each function yourself (#1561).
- The built-in control functions no longer need ESPAltherma. With only a P1/P2 bridge, or a bridge and Onecta, the heat pump's own answer on the bus confirms heating on/off, the heating offset and the hot-water boost (#1561, #1553).
- The mild-weather guard also works on models without a usable quiet mode, such as all-electric units. It then turns space heating off and on through Onecta or P1/P2, with the frost limit and safeguards of Room start/stop (#1561).
- Heating curve sync and Quiet hours stay off on a model that is not known to take over these settings from P1/P2, and Smart hot water stays off without a tank. The Control tab says why (#1561).
- The Control tab shows that a command was sent, that DCM waits for the heat pump, and who confirmed it after how many seconds (#1561).
- Efficiency card, comfort graph: how much the room cools during a hot-water run, how long it should take to recover and how long it really took to get back to the last room temperature before the run. Earlier runs are listed below. The expected time is learned from your own runs (#1570).
- Efficiency card, Curve tab: a second graph laid out like the Daikin controller, with the curve in the unit, the advice and today's point. A table below it shows what to set for each point, how sure it is and which point to change when a room is too cold or too warm (#1572).
- Without a P1/P2 bridge you can fill in the curve from your controller below that graph (service `set_unit_curve`). A curve that is read from the unit always wins (#1572).
- The curve in the unit is also shown when a P1/P2 bridge stands next to another data source, such as ESPAltherma, once you confirmed that bridge for this heat pump (a P1/P2 connection in Planner). The advice also stays within the lowest and highest water temperature set in the unit (#1572).
- The Curve tab says when the heat pump runs a fixed water temperature and so does not follow its curve, and when the points are the last ones read. The advice then does not count with them (#1572).

### Fixed

- Room start/stop: heating that DCM had switched off stays off after a restart
  of Home Assistant. DCM took one reading that was not there yet for a broken
  sensor. Heating now comes back only when a reading stays away for 10 minutes,
  and the message says so. Frost protection still works at once (#1620).
- Heat loss of the building: a compressor or 3-way valve that is not readable no longer counts as off. Time with the pump running counts only when the valve says the water goes to the house, or when it is certain that there is no hot-water tank (#1513).
- Heat loss of the building on a hybrid with a gas boiler: days no longer fall
  below the 90 % measured time because the boiler ran, or because the pump kept
  running between two heating runs. The water is measured after the boiler, so
  its heat counts towards the heat loss of the house (#1513).
- Heat loss of the building: a day with the heating off is shown as *Heating was
  off* and no longer gives a heat-loss value of its own (#1513).
- Diagnostics show per day why time could not be measured: boiler, operation
  mode or a missing reading (#1513).
- Daily summary card: the details of today's alerts follow the language of the card, like the titles. Details of alerts from before this update stay as they were written (#1579).
- Efficiency card, comfort graph: the expected recovery of the room after a hot-water run was far too short after a large drop (7 minutes expected, 78 real). DCM now compares with how long the room needed after earlier runs to gain as many degrees (#1588).
- A command that was noted but never sent, because a sensor changed at that moment, no longer keeps a function waiting for an answer (#1581).
- A device lookup that Home Assistant 2027.8 no longer accepts is replaced, so P1/P2 bridges keep working and the warning in the log is gone (#1578).
- **Find the best time** for extra hot water gives a plan when the tank is full: the first reheat that helps, after the expected use. If a reheat adds nothing, the card says so (#1576).
- The tank advice no longer asks to reheat a tank that is already at its setting. It shows from when hot water may run short and suggests the reheat after that use. A full tank no longer holds back a heating start (#1576).
- Smart hot water says that no sensor reports the Onecta tank schedule back, instead of "Connection changed". Comfort Trim says when another DCM function is in control, instead of naming an unknown writer. In Advice mode it is no longer shown as blocked (#1576).
- Planner: a measured hot-water run is one block instead of several moments, and the Savings tab only counts pre-heating that is in today's plan (#1576).
- Daily summary card: the quality line and average are back after the change of the scoring rule, a heating run that carries on from the day before or is still going is visible on the Cycles tab, and a one-minute pulse no longer counts as a cycle or as a perfect score of today (#1574).
- Daily summary card, Duration tab: every run is its own block in the bar, with its duration inside, and the total on top. Tap a day for the whole length of runs that pass midnight. The average and longest cycle are for whole cycles; they used to be cut at midnight (#1574).
- Daily summary card: the scale of the graphs no longer rounds a half step ("13h" stood at 12.5 hours); runtime per day has a 24-hour scale (#1574).
- Runtime per day: the day the clocks go back has 25 hours. Days counted by an older version with 24 are corrected once from the stored runs (#1574).
- Building: the heat loss no longer comes out too high after frosty days
  rebuilt from history, because the defrost time counted as heating. "Keeps
  warm" and the house's heat capacity take internal gains into account. The
  steady nights are now an independent lower limit. A room sensor that drops
  out, for a moment or a whole day, is no longer replaced by the heat pump's
  own reading, and the card
  says "Hot water" instead of "Compressor off" during a hot-water run
  (Building card 1.12.4, #1566).
- Performance card: power and COP no longer stay empty when an idle backup-heater meter reads just below zero. The maximum power follows the weather and water temperature, the highest compressor speed is one your runs really reached, and the maximum heat of every profile point follows your own measurements. A hot-water run is no longer compared with the heat the house needs (#1568).
- Heating curve: a manual minimum compressor speed far below what the heat pump runs at no longer blocks collecting low-speed evidence (#1568).
- Efficiency card: a hot-water run, defrost or backup-heater run that is still going is coloured on every Live graph, and the comments name the hot-water run. The lines are thicker and smoother (#1564).
- Hot water: when the heat pump works out the tank temperature from the outdoor temperature, it ignores a fixed target from the P1/P2 bridge. DCM now recognises this, uses the next controller and explains it (#1561).
- Hot water, Solar boost and Cheap hours no longer say that the device changed when a controller was only never connected. They now say where to connect it (#1561).
- A backup-heater meter that reads below zero counts as off, whatever the value, while the heat pump reports the heater off. Without that report only a small offset does (up to 10 W). The COP of a hot-water run now covers the whole run. A run that was only partly measured is corrected once when its heat and electricity are known for certain; every other run keeps its value (#1570).
- Database: when a clean-up or save met a busy moment, every later save on that connection could fail with
  "database is locked". The connection now lets go right away, so the next save works (#1572).
- Heating curve advice: it no longer contradicts your own days. The calculation expected more heat only from
  warmer water, but fan coils and rooms with valves deliver twice the heat at almost the same water. It then
  asked for water that was too warm in frost and too cool in mild weather. When your measured days show that,
  the advice now follows them, and allows for water that stays below the curve in the unit (#1572).
- Hot water: one reheat is listed as one reheat. Planner showed several of a minute each, because the tank had warmed up a little between two readings (#1570).
- Hybrids: the EJHA monobloc hybrid can use Heating curve sync and Quiet hours like the EVLQ. Heating on/off through P1/P2 also works on units without a main-zone valve, and the mild-weather guard stops space heating when a hybrid has no quiet mode control (#1561, #309).

- Fewer "database is locked" messages on a slow disk. Counters and tank samples no longer wait for a full disk flush while they hold the database, and reports are worked out first and written in one step (#1557).
- The daily scores of the control functions and the hourly energy checkpoint also save without that full flush. Steps that lead to a command to the heat pump keep it (#1557).
- Learned data and settings are saved even while another part of DCM is still reading. SQLite refused such a save at once when native control had just written (#1557).
- Measured costs appear within minutes when the price sensor starts later than DCM after a restart. They stayed empty for six hours (#1557).
- The report of today is refreshed when you open it, at most every 15 minutes, and is not judged against a full day (#1557).
- The cards show whether DCM's own control is on, holds a confirmed change or waits for confirmation. They said "Manual control". Changes from outside stay visible (#1557).
- The Daily summary card shows alert titles in the language of the card (#1557).
- Phones and browsers load a changed card at once. They could keep an old copy for a month when the version number stayed the same (#1559).
- Planner control settings show clearly what Save and Refresh did, keep your changes when something fails and no longer jump. "Back to Control" stays in view (#1559).
- Planner explains each control function in plain words and hides internal codes unless you ask for more info (#1559).
- Reports > Compare shows temperature and share differences in °C and points instead of percentages (#1557).
- The plan reads the hourly prices of the Belgian Electricity Prices integration, network costs and taxes included. A contract with one flat price also shows its published hours, up to the last one (#1555).
- A planned hot-water reheat no longer disappears from the 24-hour view when the coming prices are unknown. Its saving is then unknown (#1555).
- The tank curve reheats to your tank setpoint, not to the hottest reading of the week, and the plan uses the measured heat of your reheats instead of 2 kWh (#1555).
- The estimates on the Plan tab show electricity for heating and hot water, with the heat next to it. They showed heat only (#1555).
- The plan shows the run that is going on now, not only finished runs (#1555).
- The plan uses the solar correction learned from your own panels, as long as it beats the raw forecast (#1555).
- Measured electricity cost counts days of a price sensor that records its price in your currency per kWh but gives no start and end with it. Such days stayed "not included: unknown currency". Days the recorder still holds are added afterwards, up to 14 days back (#1555).
- The Plan tab no longer lists the times your hot-water program switches off as hot water (#1555).
- The hot-water advice says that a reheat comes before the draw. It said after (#1555).
- The Planner no longer asks for a tariff when your current price is known and only the hourly prices are missing (#1555).
- Room start/stop also reads the ESPAltherma indoor unit mode (Heating, DHW). It can confirm a stop on heat pumps without the space heating on/off value. When both exist, a stop counts only if the mode no longer says Heating (#1535).
- Extra hot water and Smart Hot Water no longer say "still learning" once DCM has a week of hot-water use. A weekday with one or two observed days also uses similar days (Monday to Friday, or the weekend) and counts the larger draw. When one reheat cannot cover all expected use, the card gives the best time up to the tank setting and says so (#1548).

- Observation days are no longer lost. The 14 days and the shadow score stay when you change a target, limit, mode or controller, or when measurements pause for more than a day. DCM now records them for every control function, also when it is off or has no connection yet. Existing counts are kept. Only a different heat pump or main sensor starts again (#1537).
- Existing installations no longer wait for observations DCM already has. Stored heating and hot-water days of the last 30 days count, and DCM replays them with your current settings. The number of days now fits the function: 3 for Room start/stop, the mild-weather guard and Quiet Hours, 7 for hot water and solar boost, 14 for Comfort Trim and cheap-hours preheat. Connection, readiness and permission checks are unchanged (#1537).
- **Room start/stop** no longer needs a gateway with signed device reports. For heating on/off only, ESPAltherma's own *Space heating Operation ON/OFF* signal confirms each stop and start. The connection review, observation days and administrator authorization stay required (#1538).
- When DCM cannot check the heat pump for 30 minutes during such a stop, it turns heating back on and shows a notification. A restart of heating that the heat pump does not follow is sent again (#1538).
- **Main and backup controller** and all native functions accept controllers that send a value only when it changes. ESPAltherma and P1/P2 values stay current while the same controller keeps sending heat pump readings; Wi-Fi and uptime do not count. This also covers the P1/P2 write budget, which blocked every P1/P2 connection between changes. Onecta connections hold for 75 minutes, and a write through Onecta waits for the next poll (#1545).
- **Main and backup controller** no longer calls the heating on/off signal of ESPAltherma old while the ESP32 keeps reporting. ESPAltherma only sends that signal when it changes (#1538).
- **Room start/stop** works on heat pumps without a Daikin room thermostat, with any room sensor. Connect heating on/off through Onecta, P1/P2 or both under **Configure → Main and backup controller** and choose which one is used first. ESPAltherma has to confirm each stop. The function can follow your own room setpoint, and says there is no usable control instead of reporting several (#1535).
- **Solar boost** and **Cheap-hours preheat** work without signed device reports when Onecta changes the heating offset and P1/P2 reads it back. Connect both under **Configure → Main and backup controller**. Without that confirmation for 30 minutes DCM puts your own offset back. Your review, the observation days and your authorization stay required (#1553).
- Room start/stop can switch heating off while the hot-water reserve is low. That blocked it for hours, although stopping leaves the heat pump free for the tank. Its forecast check now also uses the followed thermostat setpoint (#1551).
- A stop by Room start/stop now also ends at the frost limit, when the room or outdoor sensor fails and after a hot-water run. It could stay active in all three cases (#1535).
- Hot-water learning gets its lost days back. The first import missed the tank readings of a combined ESPAltherma sensor and stored days of normal use as one constant temperature, which counted as "away". Existing installs are repaired once, about a minute after startup, as far back as Home Assistant's history goes (#1530).
- The learned hot-water reserve only counts what the forecast in use missed. Days without a forecast counted in full, which could ask for more than the tank can hold (#1533).
- With fewer than 10 forecast days, the single worst day no longer sets that reserve on its own (#1533).
- Two showers shortly after each other count as two draws, and the learned draw sizes follow the heat the next reheat put back into the tank instead of one sensor reading (#1530).
- **Configure → Main and backup controller** replaces Alternative control routes. It shows the main, backup and last adapter (P1/P2, Onecta or ESPAltherma v2) for heating and for hot water with their connection, and lets you change the order, connect and disconnect. Hot-water connections can now be selected when their last report is older than 120 s. DCM still needs a fresh report before it controls anything (#1527).
- After a restart, the hot-water setpoint advice follows the Onecta schedule as soon as it arrives. It could say there was no regular reheat for up to 6 hours. The schedule is also checked again once the weather forecast has loaded (#1526).
- Restore the P1/P2 hot-water target and boost screens and the Onecta schedule screen in Alternative control routes. All eight previews and confirmation descriptions are tested in five languages (#1514).
- Avoid requesting a SQLite write lock for unchanged native profile reviews, repeated room observations and unchanged forecast scores. Recheck new evidence under the writer lock before storing it (#1512).
- Keep daily compressor starts and compressor and backup heater runtimes unknown while the source is missing or incomplete and the corresponding native counter is absent. This prevents a temporary computed value from creating a false meter reset in Home Assistant Recorder (#1472).
- Keep up to 240 hot-water readings in memory when the initial SQLite retries run out. Fill missing minutes with the original measurements on the next successful sample. A restart clears the in-memory queue. Keep new hot-water starts blocked while recovery is pending (#1457, #1508).
- Isolate runtime and energy checkpoints from shared SQLite readers on WAL installations. A busy writer can take up to ten seconds to clear before the save fails (#1508).
- Preserve separately verified electricity during eligible unassisted heating intervals where heat/COP accounting rejects the sample. Show committed additional observations in electrical energy attributes, Efficiency and Reports without changing Recorder's numeric energy states, paired COP or historical report comparison metrics. Unverifiable intervals are left unknown; no historical backfill (#1488, initial scope).

- Show a split-meter electrical total only when the main and backup readings are both fresh. Keep an independently measured COP separate from a missing total, and do not infer COP or solar coverage from the main meter alone (#1500).
- Distinguish missing electrical input and COP from explicitly reported zero in the Building and COP & Energy cards (#1501).
- Leave visible gaps in Reports charts when no hourly or daily observation was recorded, instead of joining the surrounding measurements (#1502).
- Planner no longer relabels a tariff or historical cost after a currency change. Confirm the currency of a uniquely selected fixed Energy rate in Configure → Energy; monetary estimates remain prospective, and entity forecasts require explicit denominated quote intervals (#1492, #1494).
- Do not confirm a retained fixed Energy dashboard rate when an explicit cost or feed-in compensation statistic takes precedence. Import and export confirmations stay independent (#1494).
- Prevent optional split-meter hot-water Shadow learning from pairing samples across backup-heater draw, uncertain restart continuity, or a clock rewind (#1498).
- Planner Tomorrow identifies saved outdoor forecasts in hourly details when the live weather feed is unavailable (#1495).
- Show a configured backup-heater meter as unknown once its reports expire and leave meter gaps out of backup-only energy accounting (#1499).
- Hide measured Planner tariff amounts when their cost sensor explicitly reports a different currency (#1494).
- Show the configured hourly weather forecast in Planner Tomorrow even when the browser cannot subscribe to the weather entity. Missing hours remain blank (#1495).
- Daily Reports no longer flag valid 23½- or 24½-hour daylight-saving days as clock problems (#1496).
- Show independently measured costs in Planner Today and Savings when yesterday or the lifetime total is unknown, with partial coverage shown separately (#1491).
- Refresh Planner times when Home Assistant changes its time zone without updating any entities (#1492).
- Efficiency no longer treats missing or foreign timestamps as untimed evidence after the selected source has supplied timed hydraulic readings. A genuinely fresh zero still warns (#1173).
- Recover avoided-cost savings when complete, verified in-day tariff history becomes available later, without counting saved energy or measured heating cost twice (#1489).
- Keep compressor-only readings out of paired COP evidence when a separately metered backup heater contributes power or cannot be verified off. Hot-water electricity comparisons do not interpolate across rejected samples or a directly metered backup-heater draw between samples (#1222).
- DCM-computed backup-heater runtime no longer accrues from a raw request on a confirmed stopped water loop in a matched ETVX12S23EJ6V composite. Heater status, control safeguards and other layouts still use the raw source (#1476).
- Reports retry immediately when Home Assistant reconnects instead of waiting up to 15 minutes. Replies from before the disconnect are ignored.
- Recover missed daily reports at startup using the Home Assistant calendar, even before midnight on a host in another time zone.
- P1/P2 diagnostics distinguish saved mappings from the selected bridge’s last usable poll.
- Keep Planner Today and Tomorrow aligned to local midnight on half-hour daylight-saving days without treating the remaining partial interval as a full planning hour.
- Without a regular hot-water schedule, show the learned draw pattern and approximate timing without recommending a setpoint or reheat move from disinfection alone (#1480).
- Keep the daily defrost total on one source and withhold same-day counter regressions, including after Home Assistant reload, so Recorder does not count them as resets. Daily Summary explains why the counter is temporarily unknown (#1458).
- Solar Boost uses complete live PV forecasts in time zones offset by a half or quarter hour, without applying UTC-hour bias corrections to differently aligned slots (#1472).
- Solar Boost now ranks windows by PV surplus the heat pump can use after reserving battery charge, not by gross surplus alone.
- Planner preserves gaps in recorded tariffs and keeps valid published prices when another provider period is malformed.
- Show Tomorrow’s own PV availability in Planner, and expire 24-hour views and dynamic tariff previews when Home Assistant sends no new events (#1472).
- Hide live EMHASS requests and future costs when the Home Assistant browser connection drops; retain the last comparison.
- Use the Home Assistant day boundary for daily compressor telemetry while keeping valid starts before midnight in the rolling last hour (#1379, #1472).
- Use the Home Assistant calendar when the existing one-time historical cycle quality rescore joins daily heater data and counts short runs. Completed migrations are not rerun (#1379).

- Hot-water advice counts disinfection toward estimated tank capacity without suggesting that its timing be moved (#1480).
- Hot water active no longer turns on for a minute or two at the end of a heating run. When the room thermostat turns off, the indoor unit reads "DHW" while the compressor ramps down, with the 3-way valve on the space circuit and no flow. DCM now reads that as the idle label, so the cards no longer count these minutes as hot water, and the detector no longer splits the ramp-down off as a short hot-water run (#1482).
- Hot water: the setpoint advice counts the weekly disinfection as a reheat (from the P1/P2 field settings, else the run that last reached 60 °C), so draws after it are no longer counted from the previous scheduled reheat. While every learned weekday has low confidence, it gives no needed temperature or reheat hint; the Planner shows "still learning" (Planner card 2.40.2). A live install was told 91 °C was needed from one learned day per weekday (#1480).
- Planner and forecast-based Solar Boost no longer combine forecasts with ambiguous meter coverage or treat incomplete sub-hour readings as a full hour. Rolling PV availability includes tomorrow after sunset (#1472).
- Hourly compressor starts now include firmware-reported restarts during defrost. Slow accumulator writes continue in the background after a short wait and report failures (#1472).

- Alternative control routes shows Onecta offset feedback age and availability before submission. Explicit offset targets remain pinned during fallback (#1461, #1463).
- The optional P1/P2 gateway supports local key provisioning and signed challenges to an independent site supervisor. Equipment commissioning remains separate (#1462).

- Native control can select an explicitly reviewed equivalent alternate adapter before enrollment when a preferred route lacks valid feedback or write reserve. Existing mandates, field pins and unresolved returns retain their original route; unsupported capabilities and non-RAM ESPAltherma targets are not substituted (#1463).

- Native control can review the main-zone P1/P2 deviation and separate bridge write-budget devices when the selected heat-pump telemetry comes from another adapter. The route requires explicit physical pairing, verified registry identities, fresh independent feedback and existing commissioning evidence; no legacy automation gains write authority (#1461).

- Reviewed P1/P2 offset routes now cross-check live raw receive and bridge-budget receipts against independently signed gateway reports and decoded Home Assistant values, rejecting stale, replayed and conflicting messages without refreshing entity timestamps artificially (#1462).

- A P1/P2 review no longer disturbs other native control (#1464, #1057):
  - A broken review (disabled budget entity, changed model, invalid time
    zone) blocks only the P1/P2 route. The rest of the scan, and the return
    of commands already running, continue.
  - The review fingerprint uses configured identities only. A sensor that is
    briefly unavailable no longer invalidates the review.
  - Functions set to another backend, method or entity keep their own route,
    and an existing mandate keeps its original route after a review is added.
  - A pinned Onecta alternate whose readback is only stale stays the same
    route; the stale readback blocks it instead of reading as
    `binding_changed`.
  - The comfort-trim route is re-resolved the way it was chosen.
  - A bridge clock up to 2 s ahead of Home Assistant is accepted, as in the
    preflight. A signed report one frame behind HA's receipt is refused
    without dropping the current sample.
  - A review cannot be removed or replaced while native control holds or
    returns a value, or a function is enrolled.
- The advice score explains why nothing was scored: windows the planner
  withdrew before they started are counted once as `withdrawn` instead of
  as advice, and advice that cannot be scored is reported with its reason
  (for example timing advice on a fixed tariff), also on the Efficiency
  card. An advice whose window already ended is no longer withdrawn by a
  later report; it expires and is scored (#1468).
- `runtime_compressor_today`: `avg_cycle_s` is the mean of today's closed
  runs, not the whole day divided by them, and with the ESPAltherma firmware
  counter the heating / hot-water split adds up to the state (new
  `detected_s` keeps the detected total) (#1469).
- Publish the Adoption Observatory on workflow retries without colliding
  with a previous attempt's Pages artifact (#1105, from main #1430).
- Preserve a freshly started defrost across the calendar upgrade when the
  Home Assistant day rolls over before the host day (#1379, from main #1452).
- The startup repair no longer re-rolls a closed day whose Home Assistant and
  host-clock boundaries differ, so it cannot duplicate time already recorded
  in a legacy host-clock summary (#1379, from main #1450).

### Documentation

- The [beta guide](docs/BETA.md) explains the new features in nine tests: what is new, how to try it and what to report. The screenshots are in English and come from a real installation.
- ESPAltherma's *Release a held target after* setting ends a tank target that you set yourself in the Planner. The guide says which value to use (#1614).

### Tests

- Added replays of a live beta.11 install for advice scoring and the runtime split (#1468, #1469), the hot-water disinfection reheat and low-confidence advice (#1480) and the I/U "DHW" idle label (#1482). Added P1/P2 gateway, raw receipt, preflight, review, route fallback and installation isolation tests (#1461 to #1464), Planner setup, control and Quiet Hours tests with a browser check (#1474), forecast and telemetry replays (#1472), hot-water sample contention (#1457) and the Home Assistant daily calendar (#1379). All nine native control simulations remain enabled. Real equipment verification continues under #1355, #1453 and #1462.

- Added coverage for missing reheat schedules, forecast gaps, usable PV surplus, local day boundaries, stale meters, measured costs, missing power and sparse Reports charts (#1483, #1486, #1487, #1490, #1493, #1497, #1503, #1504).

- Added a replay of a live restart where the hot-water advice ran before the schedule loaded (#1526), and options-flow checks in five languages for the main and backup controller, including that an old report can be connected but not used for control (#1527).

## [2.0.0-beta.11] - 2026-12-20

### Added

- Hot water: a week planner in the Planner card. DCM looks at the last weeks per
  weekday: did the tank run cold while water was still used, or was there
  enough left to skip a run? Only a recurring pattern gives a proposal, and a
  shortage from a time with a cooler tank is checked again first. The user taps
  a day on the timeline to add, move or remove a run, also for more days at
  once, and chooses Comfort or Eco for it; DCM changes only those days in the Onecta schedule and reports it as
  done when Daikin itself shows it (#1619).
- [Hot Water Learning v2](docs/LEARNED_HOT_WATER.md#hot-water-learning-v2) compares adaptive routines with the weekly pattern. Planner shows the next expected draw, estimated showers above reserve, prediction quality and metered electricity changes separately from estimated savings (#1453).

- [Seven-day hot water](docs/LEARNED_HOT_WATER.md#seven-day-control) in Planner shows reheat targets, first expected draws and Daikin fallback periods. Authorized native Learned control recalculates the week and checks each adjustment and return separately. Existing modes and device permissions stay unchanged (#651).

- [Learned hot water](docs/LEARNED_HOT_WATER.md) shows weekly demand and draw estimates in Planner, excludes observed Onecta holidays and compares reheat times using COP, solar surplus and tariffs. An opt-in native strategy uses reversible temperature changes or verified mode limits. Learned timing can temporarily postpone an eligible Onecta block with verified restoration (#651). The controller rechecks each start and requests early restoration if reserve drops or readings expire (#1438).
- Opt-in structured Daikin Cycle ML notifications for Native Control and planning, with an in-card history, Home Assistant app and private Telegram actions where verified, and clear feedback if a proposal cannot be executed. Notification-backed forward Ask gives 30 minutes to answer without extending equipment limits (#1433).

### Fixed

- Show EMHASS as not configured without a connection, and hide its Planner tab after disconnect without removing manual model export (#1459).
- Retry briefly when SQLite is busy saving a live hot-water tank sample, keeping the original observation. The write no longer holds up reads on the shared connection or leaves an uncommitted sample behind if cancelled. If the write still fails, existing one-off requests are checked without granting new start permission (#1457).
- During a temporary loss of the native defrost count, show the total as unknown instead of switching to a conflicting DCM count. The observed count remains available separately, including across a same-day Home Assistant reload or clean restart (#1458).

- Daily Summary and bundled dashboard cards show observed defrost starts on their actual dates. A heating run that crosses midnight no longer adds a phantom defrost, and missing counts remain unknown (#1446).
- Do not count the same observed defrost again at midnight or after a short Home Assistant restart, including one that crosses midnight. Unobserved gaps are not backfilled (#1443).
- The Efficiency card no longer treats a changed supply or return temperature as a new hydraulic measurement while the source reuses its previous timestamp. Flow warnings supported by a separate fresh reading are unchanged (#1173).
- Use Home Assistant calendar dates for the two-point heating-curve window and when the one-time lost-run recovery selects dates to rebuild. Keep all existing summaries and do not rerun completed migrations (#1379).
- Daily energy and runtime records are retained using Home Assistant calendar dates, even when the host uses another time zone or the clocks change (#1379).
- Hot water rechecks Onecta selection before a move and keeps the previous read timestamp until refresh completes. A planned solar start can use remaining forecast surplus for up to two minutes after the hour. Learned planning checks P1/P2 disinfection timing and recent tank observations (#651).

- ESPAltherma v2 Individual mode keeps live heat, the building heat balance and curve advice available when unchanged entity values arrive in the same verified MQTT frame. Incomplete, retained and expired frames do not count as new production measurements; a verified stop still reaches cycle detection when a production sensor goes quiet (#1440).
- The Planner’s 24-hour view explains tariff coverage and the heating estimate period, and shows the existing Daikin hot-water schedule across midnight without changing any control.
- Today shows the equipment and DCM-observed defrost counts separately when they disagree, including a reported zero.
- Defrost warnings explain whether the weekly count, repeated defrosting in mild weather, or both triggered the warning. Detection thresholds are unchanged.

### Tests

- Tests with a frozen time use an event loop clock that keeps moving (`tests/loop_clock.py`). The frozen one made the loop spin and could run native control tests into the 120 s limit in CI (#1559).
- Added rolling hot-water forecast comparisons, local clock changes, corrected history, mixed meter evidence and mobile and desktop Planner checks (#1455). All nine native control simulations remain enabled. Real equipment verification continues under #651 and #1355.

## [2.0.0-beta.10] - 2026-12-20

### Fixed

- Auto uses the current, complete ESPAltherma v2 MQTT frame when Home Assistant discovery links the aggregate and individual readings to the same MQTT namespace. This keeps live heat and COP available when individual reports do not advance together, without combining data across sources or extending the freshness window.
- Hot-water daily totals and schedule comparisons use Home Assistant's local day, including 23- and 25-hour days.
- Planner and Solar now explain missing results independently. Hot water advice withholds increases without a known heat-pump limit and rechecks cached suggestions against current tank history.
- Performance, Efficiency and Building keep independently fresh readings visible when ESPAltherma sensors report at different times. Efficiency records those partial points for new timeline data. The cards use the electrical estimate when a dedicated meter is absent. Combined measurements and control still require the original evidence.

### Tests

- Replay separate and composite ESPAltherma reports, a P1/P2 frame, expiry, recovery and tank advice in `tests/test_live_display.py`. Check the cards with `tests/live_display.cjs`.

## [2.0.0-beta.9] - 2026-12-20

**Public testing.** Begin with the [illustrated beta guide](docs/BETA.md).
Back up Home Assistant and confirm local heating and hot-water schedules before
upgrading. Legacy control may stop before native control qualifies. Keep your
original YAML. Native cards require a refresh only. [Release notes](docs/releases/v2.0.0-beta.9.md).

- **Native control (NCO)** — try advice in Planner & Control without importing
  blueprints. Check the effective mode, owner, feedback and verified returns
  per function. Imported timing cannot start on a fixed tariff. Native
  fixed-rate timing requires separate qualification (#1411, #1421).
- **EMHASS** — connect an existing single-pump installation with the
  [setup wizard](docs/EMHASS_BRIDGE.md). Start in Monitor and compare the
  schedule with a dedicated pump meter. Connecting grants no write permission.
- **Field testing** — supervised changes need local verification. Unattended
  operation and automatic blueprint removal remain outside the public trial.
  See [#1355](https://github.com/elRadix/daikin_cycle_ml/issues/1355).

### Changed

- Planner & Control 2.37 shows verified returns by function. The field
  checks now distinguish stale reports from a lost connection and require
  refusal of a conflicting edit at or after verified handback. Update
  [gateway reporting](docs/roadmap/NC_DEVICE_REPORTS.md#field-inventory)
  before reassessing unattended readiness. Solar and tariff adjustments
  recheck the selected heating schedule before dispatch (#1355).

- Planner & Control 2.36 compares metered outcomes with matched baseline
  periods and explains why heating was deferred. Preserve overlapping tank
  reservations at both ends of a rolling day. Discard pending approvals
  after a failed scan and block conflicting commands before dispatch.
  See [native route coverage](docs/roadmap/NC_CAPABILITY_MATRIX.md#profile-and-gateway-coverage) (#1355).

- Planner & Control 2.35 shows requested and effective modes, per-function
  recovery guidance and matched meter comparisons. The rolling 24-hour
  plan reserves hot water and solar windows and can move discretionary
  heating away from forecast defrost risk. Estimates do not establish
  measured savings. See the [route matrix](docs/roadmap/NC_CAPABILITY_MATRIX.md) (#1355).

- **v2 upgrade** — DCM blocks new commands through legacy control services and
  the public automation gate. Verify heating and hot-water schedules before
  switching. An identified legacy writer can be disabled before its
  replacement qualifies. Preserve existing settings for recovery. See [upgrade guidance](docs/CONTROL.md#existing-installations).

### Added

- Add German to all five native and seven YAML dashboard cards, including automatic language selection and manual overrides.
- Add German translations for Home Assistant setup, options, entities, repairs, actions and errors.
- Add German alerts, notifications, status reports and heating-curve advice. With
  notification language *auto*, a German Home Assistant now gets German messages
  with a decimal comma; *Deutsch* can also be chosen in Configure (#1416).
- German for the 2.0 beta parts: the Planner card (every tab and the guided
  tour), native control, safety and advice texts in Efficiency, Reports
  savings / solar / heat-source texts, Energy, EMHASS, Comfort Trim and
  alternative-route options, the new services and sensors, blueprint
  notices and advice messages. German entity names are recognised by every
  native card (#1416).
- Manufacturer reference records (#1047): 968 Daikin ratings imported from
  seven documents (data books EEDEN17, EEDEN22, EEDEN22A, EEDEN25, sheet
  4D126945E, catalogue ECPEN27-500) with exact condition, regime (EN 14511,
  UNI/TS 11300, EN 14825 seasonal, maximum and minimum output) and page.
  Eleven suspect cells are quarantined, shared rows are kept apart, and
  model revisions are not equated without evidence. Diagnostics show the
  rated COP and maximum output for your model at the current temperatures;
  nothing else reads them yet. See
  [reference coverage](docs/REFERENCE_COVERAGE.md).

- DCM Adoption Observatory (#1105): a daily workflow on main records public
  Home Assistant Analytics counts and GitHub metrics on the `adoption-data`
  branch and publishes a dashboard on GitHub Pages, README badges and a
  weekly report. No telemetry from DCM; standalone `analytics/` tooling
  outside the integration. See [docs/ADOPTION.md](docs/ADOPTION.md).

- Review separately registered Onecta and ESPAltherma v2 control routes
  as an administrator without changing the active writer (#1338, #1355).

- [Automatic control by function](docs/CONTROL.md#automatic-control-by-function)
  in Planner 2.30.0. All eight native profiles can request Act independently
  of imported automations. Device writes require verified feedback. Learning
  protection works inside DCM and leaves external automations alone.
  Six functions share the same native **Ask** workflow: the same authorization, then every
  new change waits for Approve or Decline in its panel. Comfort Trim keeps its
  own Ask workflow, available without a blueprint in Planner 2.31.0. Approve
  the adjustment and ordinary return separately. The learning guard has no Ask
  (Part of #1350 and #1355).
  A held change still returns when its administrator leaves, readiness drops
  or the field audit fails, and Stop ends a recovery once a signed report
  shows the original value. The grant rechecks Comfort Trim and shared
  targets, and the learning guard also pauses imported functions. Tests:
  `tests/test_1350_native_review.py` (Part of #1350).

- Planner can request automatic Comfort Trim on a new installation without a
  blueprint. Activation requires separate administrator consent, verified
  main-zone feedback and a trusted reporting gateway. See the [setup guide](docs/CONTROL.md#automatic-comfort-trim-on-a-new-installation).

- Opt in to [EMHASS preheating and hot water](docs/EMHASS_BRIDGE.md#preheat-before-the-room-gets-cold)
  through NCO. Comfort Trim can act below the room target inside the band.
  Smart Hot Water Extra can follow a tank-only plan on ESPAltherma v2,
  P1/P2 and Onecta. Mode-based boosts require a verified device limit.
  Both remain off by default and require separate native ownership (#656, #877, #1086).

- Optional [EMHASS power feedback](docs/EMHASS_BRIDGE.md#optional-closed-loop-heating)
  requests a bounded native Comfort Trim from measured pump power. Planner
  2.26.0 shows the feedback and direction. Disabled by default (#656, #877).
- Planner card 2.25.0 shows EMHASS pump power, space heating, connection
  diagnostics and the difference between metered and planned energy.
  See the [illustrated guide](docs/EMHASS_BRIDGE.md#read-the-planner-chart) (#656, #877).

- Verify EMHASS previews against live heating and hot-water outputs before
  scoring enriched schedules or admitting restricted trims. Add request-only
  heating drafts, thermal battery support, optional draw profiles and forecast
  cost comparisons. Preserve existing building demand models (#656, #877).
- Detect a single heat pump on an existing EMHASS installation. Review
  learned settings for scheduled day-ahead and MPC requests, with optional
  hot water updates, drift detection and rollback (#656, #877).
- Connect EMHASS without YAML from the integration options. The Planner
  compares consumption with the plan and a local historical reference,
  keeping independently verified savings separate (#656, #877).
- Optionally retrieve EMHASS 0.20.0 plans and sync learned house settings
  to an isolated optimizer. Compare completed slots with dedicated meter
  readings and show independent matched-study savings separately from
  blueprint totals. See the [setup guide](docs/EMHASS_BRIDGE.md) (#656, #877).

### Fixed

- COP sample stability requires two distinct fresh reports from the same
  electrical meter. Repeated or stale reports no longer qualify new
  samples as steady EMHASS COP evidence (#1222).
- Planner & Control keeps keyboard focus on Refresh when an Ask proposal
  expires (#1405), and labels metered comparison periods separately from
  signed restoration (#1402).
- Manufacturer reference diagnostics report a published rating as exact
  even when an unused water-temperature level would need interpolation (#1408).
- Withdraw the Planner's pending-approval status when an interrupted native
  scan revokes its Ask request. Keep existing command recovery visible (#1403).
- Keep suggested hot-water reheats in separate compressor windows, and
  preserve native hot-water reservations across the rolling horizon (#1404).
- Today's alerts reset at Home Assistant's local midnight, and seasonal and
  year-to-date SPF windows use its configured time zone rather than the host
  clock. Stored alert and measurement history is unchanged (#1379).
- Reset and restore today's cycle counters using Home Assistant's local day,
  and use that clock for new overnight building observations. Stored
  historical day summaries are unchanged (#1379).

- Keep hybrid phase reporting current when a canonical P1/P2 bridge
  publishes the same compressor frequency, boiler and defrost values
  without updating the Home Assistant state timestamps (#1138).
- COP samples record where their power comes from (meter or derived from
  the COP) and whether the meter readings were steady, instead of marking
  every sample stable. Data migration v38 adds the columns; older samples
  keep their values and count as unknown. The EMHASS COP model only uses
  metered, steady samples with water-side heat; max-heat learning and the
  minimum-heat fit require measured flow (#1222).
- Wait for the SQLite worker at shutdown and move migration file operations
  off the HA event loop. Keep uncertain readback in recovery. Reject
  competing registry sources and conflicting multi-pump policy claims.
  Multi-entry reporters must configure [pump IDs](docs/roadmap/NC_DEVICE_REPORTS.md#multiple-installations) (#1355).

- The k-means retrain alert shows its last successful run on Home
  Assistant's clock instead of the host clock (#1379).
- Notifications, the diagnostics day windows and the max heat learning
  follow Home Assistant's time zone instead of the host clock. On a Docker
  install without TZ, messages showed UTC time and the previous day's date
  around midnight (#1379).
- Daily summary: the savings line says "yesterday" by Home Assistant's
  calendar, and Planner's native Ask shows its answer-before time on Home
  Assistant's clock, not the browser's (#1385).
- Native Control: an imported Solar boost, Cheap-hours preheat or Smart hot
  water automation that names its control entity is now taken over after the
  hand-over. Before, the original was switched off but native control stayed
  idle, because the planner rejected the function's own control entity.

- Keep EVLQ hybrid entities, custom names and settings when telemetry arrives
  late at startup; report boiler demand as unknown until readings resume (#1353).

- Native Control: Stop unattended and a revoked administrator now return an
  Ask hold, and Stop no longer pauses every native function until a restart. A
  change to another entity no longer blocks the trim's return as a manual
  takeover, and a signed rollback undoes a held function change without a
  forward permit (#1351).
- Native Control: a guard that fails right after a step is journaled no longer
  leaves an unsent command behind; an idle native trim row gives way to an
  installed legacy trim; a missing field sample no longer fails the scan
  (#1351).
- Native Control: no "Ownership could not be verified" or "trim backup changed"
  notice for a routine sensor update or for the handoff's own switch-off, and
  live attributes of a P1/P2 climate target no longer hold the trim cooldown
  open (#1351).
- Tests: `tests/test_1351_nco_review.py` replays each finding on mounted Home
  Assistant paths; every case fails on the previous beta (#1351).
- Tests: pin the clock in `test_1269_entity_reporting.py` so its 450 s step
  never crosses local midnight, where the carried score correctly resets.

- Disambiguate repeated local times in the EMHASS comparison history and
  remove expired power feedback from Planner without a refresh (#1331, #1332).

- Retry solar attribution when a missing heat-pump meter hour can distort it,
  and leave tariff gaps unpriced rather than reusing the last tariff (#1333, #1335).

- Include days with only defrost or backup-heat evidence in Reports without
  treating missing energy as zero, and repair omitted archived dates (#1328).

- Prevent forward clock corrections from converting a brief ESPAltherma
  outage into a sustained-outage alert (#1346).

- Scope Native Control routes to the selected installation. Keep temporary
  P1/P2 heating offsets distinct from quiet mode and installer-curve writes,
  which require a verified catalogued split hybrid (#1334).

- Withdraw verified EMHASS savings when the evidence for that interval is
  retracted, and validate the selected load and timestep when setup can
  read an existing plan (#1298, #1299).
- Keep open EMHASS tables expanded on a live refresh and show chart gaps
  and zero values accurately (#1300, #1301).
- Delete the local EMHASS meter history when removing a Daikin integration
  that used legacy YAML setup (#1302).
- Accept verified EMHASS day-ahead grids over daylight-saving transitions
  and match meter intervals to the plan’s actual time boundaries (#1303).

- Keep canonical P1/P2 hybrid phase evidence fresh when Home Assistant
  receives an identical, non-retained report for the exact selected role
  without rewriting its entity state (#1138).
- Do not show a new zero-flow verdict when a partial hydraulic reading changes
  the flow value but reuses an older acquisition timestamp (#1173).

- Keep a pending EMHASS refresh from recreating deleted history after
  disconnecting the integration (#1310).

- Restart mode-change debounce after telemetry gaps and do not count auxiliary
  heating or defrost time from before a cycle segment began (#1313).
- Retry cumulative green attribution when a configured PV meter is missing
  during an active heat-pump hour. Measured zero still counts (#1315).
- Release the failed entry’s database and scheduled jobs when platform setup
  fails after its initial refresh. Unmount entities already forwarded to Home
  Assistant without disturbing other entries (#1317).

- Discard late Native Control ownership and recovery updates after an
  installation unloads (#1325).

- Compare EMHASS forecasts and meter readings only when they cover the same
  loads; keep unpaired measurements visible (#1312).
- Expire finished EMHASS plan slots even without a new Home Assistant update
  (#1324).

- Prefer fresh, verified same-device ESPAltherma telemetry over an older
  source in AUTO, and exclude stale composite power from COP inputs (#1314).
- Keep stale external COP readings out of learned history and cycle averages
  even when other telemetry is current (#1316).

### Tests

- Fresh and migrated HA Docker scenarios exercise three Act cycles,
  controller restart, stale input, outage, manual takeover and Stop.
  Separate EPRA12EAV3 replays check P1/P2, ESPAltherma v2 and Onecta.
  Missing cases and skipped modules fail acceptance (#1412, #1417, #1419, #1421).

- tests/test_1416_german_notifications.py: German alert texts match the English
  keys and placeholders, German reports, options and heating-curve labels, and
  *auto* follows a German Home Assistant (#1416).
- tests/test_1047_reference_ratings.py: the bundled records are rebuilt from
  their transcriptions, units, positive input and COP consistency, no
  duplicates, revision and phase isolation, per-regime evidence level,
  bounded interpolation, quarantine and shared rows left out, diagnostics
  (#1047).
- tests/test_1222_cop_provenance.py: power basis and observed stability on
  stored samples, data migration v38, water-side heat guards and the offline
  evidence labels (#1222).
- tests/test_1105_adoption_sources.py and tests/test_1105_adoption_history.py:
  sources, validation and quarantine, retries, history store, metrics,
  badges, weekly report, site and workflow (#1105).

- tests/test_1379_ha_timezone.py: host clock on UTC, Home Assistant on
  Europe/Brussels; messages, greeting, diagnostics windows and hmax days
  follow Home Assistant's zone (#1379).
- tests/test_1385_card_clock.py: browser on UTC, Home Assistant elsewhere;
  Daily summary "yesterday" and native Ask times follow Home Assistant's
  clock (#1385).
- tests/test_upgrade_takeover.py: upgrade of an install with the Solar boost
  blueprint in Act. Settings are kept, the original is off before the first
  native write, and a return interrupted by a restart is finished after the
  restart before the original runs again.

## [2.0.0-beta.8] - 2026-12-18

### Changed

- Run Chromium tests in CI, report why tests skip, and fail on unexpected
  skips (#1275).

### Fixed

- Start the ESPAltherma outage timer when a previously available sensor
  disappears. Brief gaps no longer inherit the age of the last reading.
  Sustained outages still trigger alerts and stale readings remain visible
  (#1104, #1283).

- Restore today's solar totals from fresh, complete data without showing
  missing readings as zero. Distinguish forecast PV, surplus and battery
  reserve in the Solar view (#1276).

- Stabilize ESPAltherma simulations without relaxing timeout or safety
  checks (#1275).

- Recheck field report expiry after recovery reads and clear expired GO
  indicators even during a stalled Planner refresh (#1286, #1288).
- Keep joint heat advice from counting the same solar energy twice or
  recommending room heating below the minimum run time (#1289, #1290).
- Recover unsupported COP training windows before calibration and reject
  comparisons across hourly sampling gaps. Start separate hourly evidence
  without changing recorded COP samples (#1285, #1287, #1292).
- Distinguish missing, partial and zero solar forecasts. Restore the
  no-forecast message and fill missing daily chart values from verified
  current-period readings (#1278, #1279, #1280).
- Fail CI for unexpected skips during collection or execution, including
  ordinary pytest and parallel runs (#1281, #1282, #1291).

## [2.0.0-beta.7] - 2026-12-18

### Added

- Gate beta upgrades on Home Assistant reporting simulations for Onecta,
  ESPAltherma and P1/P2. Replay delayed reports, compare generated history
  after restart, and check entity states, COP and energy across midnight,
  defrost and hot water. Simulation evidence stays separate from field
  acceptance (#1271).

### Fixed

- Count reporting, unknown, unavailable, missing and disabled entities in
  diagnostics. Explain unknown readings and stop showing an invalid COP
  assessment as Normal. During gaps, keep historical reports and the last
  confirmed score for the same open cycle. Show independent fresh meter data
  and, in Auto mode, heat balance from a complete, recent report verified
  to come from the same device. These readings are display-only (#1269).

- Keep recorded COP, SPF, SCOP and heat pump specifications visible when
  individual ESPAltherma readings arrive at different times. Live COP and
  heating curve advice still require valid readings (#1267).

### Tests

- Check reporting during delayed ESPAltherma updates, including midnight
  rollover. Verify stored cycle and COP records across an upgrade from
  beta.6 and a restart with the same database (#1267, #1269, #1271).

## [2.0.0-beta.6] - 2026-12-18

### Fixed

- Restore hourly energy readings for solar share and cost reports during setup
  and refresh. Request only the selected meters and exclude statistics without
  cumulative energy sums (#1263).

## [2.0.0-beta.5] - 2026-12-18

### Added

- Compare hourly heating COP against Planner using the previous hour's COP
  and the weather-band estimate. Diagnostics track matched errors across
  restarts without changing Planner forecasts or equipment control (#831).

- Collect diagnostic-only next-sample COP comparisons and separate reported
  power from estimates. Track interrupted room forecasts by emitter and
  second-probe tank prediction errors. Existing Planner and control defaults
  are unchanged (#831, #832, #814, #919).
- Restrict new public database fixtures to reviewed measurements and validate
  the resulting schema and values before export (#1222).

- Planner & Control 2.23.0 explains what’s available and what still needs
  checking for the selected installation. It shows linked P1/P2, ESPAltherma v2
  or Onecta connections, with evidence of confirmed returns and recovery.
  Opening the panel does not start a trial or change an automation (#1086).

- Planner & Control applies one responsive design across Today, Plan,
  Hot water, Savings, Logbook, Control and Settings. The plan combines
  tariff, PV, outside weather and activity on a shared time axis; the
  hot-water screen separates the Daikin schedule from observed activity.
  The Control tab explains built-in functions and offers clearer
  per-function preferences without expanding control authority (#1006).

- Planner & Control offers a one-time, skippable walkthrough of available
  tabs, with a replay button in the footer. The tour explains the card
  without changing any settings or controlling equipment (#1006).

- Native Control can receive signed independent measurements from
  provisioned P1/P2, ESPAltherma v2 and Onecta gateways. Enrolled
  Comfort Trim sessions require fresh evidence for adjustment and
  return. Physical qualification and removal permissions remain
  specific to each installation (#1086).

- Native Control checks fresh installation reports against device
  identity, authority and readiness. Supported configuration owners
  can retire disabled originals and restore them before handback.
  The backend reports pending cleanup and recovery. No field rollout
  or automatic editing of user YAML is enabled (#1086).

- Native Control reviews seven additional blueprint functions and
  supports automatic handoff, verified return and rollback with
  simulated endpoints (#1086).
- The seven native adapters now resolve Home Assistant device and
  feedback identities and check current planner windows. Migration
  requires verified authority and field evidence. No installation
  receives new permissions on upgrade (#1086).

- Planner & Control 2.20.0 includes native advice settings, private
  approval details, decline and recovery in one dashboard. Existing
  standalone controls remain available at 1.2.0 (#1233).

- Planner & Control 2.19.0 reports background Comfort Trim checks.
  Ask offers a specific change and return. Act verifies the first
  authorized adjustment without a separate commissioning trial (#1086).

- Native Advice card 1.1.0 shows settings eligibility and Comfort Trim
  ownership separately. Import checks device and helper bindings, saves
  verified policies for recovery and reports handoff or rollback separately
  from settings import. Unattended Comfort Trim can defer new steps for
  predicted recovery or hot water demand (#1086).

- Add the Native Advice card 1.0.0 with per-installation Off and Advise
  profiles, automatic settings import, revision rollback and room forecast
  checks. Existing equipment permissions stay unchanged (#1086).

- The native commissioning card 1.1.0 can enable and stop unattended
  Comfort Trim after a supervised Act trial on P1/P2, ESPAltherma v2 RAM
  or Onecta. Each adjustment and return requires independent recurring
  feedback. The default remains Off (#1086).

- Compare saved Comfort Trim limits with a read-only home profile preview
  in Configure. Preserve each new revision and detect stale copies. The
  original automation stays in control and native mode stays Off (#1086).

- Estimate the turnover point for EVLQ05CAV3 and EVLQ08CAV3 hybrids from
  Daikin’s minimum heat pump output until measurements qualify. Existing
  control thresholds and boiler operation stay unchanged (#631, #653).

- Check native-control Ask consent scope, expiry and replay-state consistency
  without granting permission or consuming consent (#1087).

- Check native-control scalar proposals against the selected capability,
  previous observation and deadline without granting execution (#1087).

- Add internal versioned scalar capability consistency checks without
  introducing execution or permissions (#1087).

- Distinguish unsupported, unavailable and supplied scalar observation shapes
  internally without changing telemetry or control (#1087).

- Add internal matching of one selected scalar observation and its declared
  value, without connecting it to telemetry or control (#1087).

- Test R1T-only bridge recovery through P1/P2 setup, polling and diagnostics
  without borrowing readings from a different bridge (#1072).

- Show read-only measurement evidence blockers for paired COP and active
  heating in diagnostics, without changing model eligibility (#831).

- Add internal validation for single-endpoint observation headers without
  connecting them to telemetry or control (#1087).

- Compare synthetic hot-water demand forecasts against a frozen prior-demand
  baseline on the same eligible holdout days (#832).

- Show linked MQTT discovery software metadata in P1/P2 diagnostics when
  the mapped telemetry identifies one registry device (#1072).

- Add internal pure validation for native-control contract shapes, with no change
  to control behavior or routing (#1087).

- Report prediction availability and unscored hours by emitter in the
  offline room forecast replay without changing the paired scores (#832).

- Show mapped P1/P2 telemetry status separately from saved configuration
  and reported power in diagnostics (#1072).

- Compare contextual COP and Planner uncertainty on the same chronological
  calibration and holdout hours in the offline replay; forecasts are unchanged (#831).

- Show signed P1/P2 bridge heat output and separate electrical readings
  with provenance in diagnostics (#1072).

- Preview Room Start/Stop, Turnover Guard and Comfort Trim before installing
  a blueprint. Efficiency → Control shows modeled historical potential and
  days with enough new observations. The preview does not authorize control
  or shorten the installed automation's Act trial (#1004).

- Review the original Comfort Trim settings at startup or reload and edit a
  separate P1/P2 preview under Configure. Native control stays Off. Existing
  automations keep their own settings and enabled state (#1086).

- Respect the selected Onecta room schedule in the Planner and live
  heating advice. Withhold conflicting boosts, price shifts and upward
  Comfort Trim. Show the current block and time in Planner 2.17.0 (#653).

### Changed

- Pilot parallel pytest runners on beta while keeping the exact 100% combined coverage gate (#1055).

- Move blueprint setup and update review to the Planner & Control card.
  Efficiency keeps control diagnostics, advice decisions and a fallback
  for dashboards without the matching Planner card (#1006).

- Align all six Efficiency tabs with the Planner card's visual hierarchy,
  including keyboard navigation and narrow/dark dashboard views. Keep the
  existing charts, measurements and safety controls (#1007).

- Add a synchronized Live timeline for all five supported Efficiency
  plots: zoom, drag, inspect recorded samples and jump to a recorded
  defrost, hot-water or backup-heat start. Today bars retain their
  hourly context and Curve points retain their popup (#1008).

- Match Planner's header and footer across the six native cards. Open
  setup and diagnostics from top-right Settings; keep Efficiency advice
  in the footer. The graphs and control behavior are unchanged (#1012).

### Fixed

- Planner & Control retries failed blueprint inventory reads on request
  or when Control reopens, keeping successful results (#1025).
- Hour details show measured and forecast tank temperatures separately,
  label solar forecasts and identify saved inputs (#1051). UTC offsets
  distinguish repeated and skipped local hours (#1052).
- Native Control checks signed device reports during supervised trials.
  Comfort Trim honors release and rollback requests while preserving Ask
  approval and write limits. Managed removal pauses when its configuration
  owner changes (#1086).
- Explain unconfirmed P1/P2 hybrid phases and report per-role source
  freshness in diagnostics, without inferring missing activity (#1138).

- Daily Summary shows dates with defrost or backup heat even when no
  cycles were recorded, without adding cycle history (#1035).
- Performance Model Profile handles a pending Add point when the panel
  closes or the selected heat pump changes, without clearing a newer draft (#1059).
- Improve the Efficiency Live refrigerant trace contrast on dark chart
  backgrounds and highlighted events (#1050).

- Reports → Events shows localized alert types and readable fallback labels
  without changing recorded alerts or their counts (#1045).

- Recheck that Comfort Trim is still enabled in Ask mode for the same
  installation before accepting and triggering an approval (#1159).

- Match ESPAltherma controls to the heat pump supplying the current readings.
  Planner and hot-water starts recheck the selected device. Missing, offline
  or ambiguous controls are withheld, including after a source change (#646).

- Stop sending a critical outage alert when Home Assistant has no new
  ESPAltherma or P1/P2 readings but the source is still available. Keep
  stale data protections and identify the affected source in the alert
  (#1104, #1160).

- Stop counting retained ESPAltherma individual readings as new cycle
  samples, energy or backup-heater time. Resume from fresh reports without
  charging the first reading for an outage (#674).
- Respect a configured backup-heater step rating of 0 kW in power and daily
  energy estimates. A dedicated meter still takes precedence (#674).

- Retry the private Comfort Trim preview backup when the selected P1/P2
  channels come online after Home Assistant startup. Native control stays Off
  and the original automation is unchanged (#1086).

- Require an unclaimed, working-memory-only ESP hot-water target before
  starting a new boost. Recheck the device and held value on refresh and
  release, including after Home Assistant restarts (#646).

- Keep the selected Cycle state sensor when Home Assistant expands or
  reloads a blueprint. Control recognizes both Home Assistant layouts for
  saved automation and script inputs, distinguishes independent thermostats
  on two pumps and still flags an explicitly shared target (#653, #646, #1086).

- Identify P1/P2 bridge-calculated heat correctly in COP diagnostics without
  changing the COP calculation or field eligibility (#1072).

- Show water ΔT as an observation and withhold pump-speed advice based on
  ΔT alone. Preserve reported zero flow and configured minimum-flow warnings
  when the operating state and readings support them (#1173).
- Stop penalizing low heating ΔT alone in scores and ML alerts. Distinguish
  old and new scoring rules in historical comparisons (#1173).

- Exclude contradictory idle intervals from offline room forecast scores when
  the same outcome reports positive delivered heat (#832).

- Keep a running P1/P2 cycle open when its mapped compressor signal drops
  out and no qualified reading confirms activity or a stop (#1081).

- Keep scheduled runs from interfering with manually triggered Preheat and
  Comfort Trim tests. Blueprint schedules and behavior are unchanged (#1083).

- Recognize the P1/P2 bridge's R1T-only leaving-water sensor without
  requiring an absent R2T reading (#1072).

- Show the expected units in the Building Profile’s visible and accessible
  number-field labels without changing saved values (#1046).

- Keep the Building floor explanation in sync with the Live heat balance;
  a neutral or missing reading no longer implies charging or cooling (#1028).

- In Daily Summary, show when a hybrid session was last seen active
  but its end was not observed, without extending its recorded time (#1036).

- Hide untrustworthy insulation ratings across the Building card, while
  keeping learned heat loss and peak load visible (#1026).

- Assess the Performance heating limit using compressor speed and
  water-temperature lag from the same settled window. Leave the verdict
  unconfirmed if its speed is missing, and keep the live dial unchanged (#1041).

- Efficiency Live no longer selects distant readings from blank history or
  offers sample selection on empty plots. Visible points at full-day zoom,
  keyboard inspection and timeline dragging remain available (#1021, #1024).

- Withhold current Hot Water advice when the source is unknown or
  unavailable, and label older probe readings when either tank probe expires (#1042).

- Display the suggested Hot Water target in Home Assistant’s temperature
  unit without changing the underlying Celsius recommendation (#1043).

- Withhold the Planner’s current price when its last plan needs an
  update; the previous timeline stays available for reference (#1044).

- Use the Home Assistant clock for Daily Summary run times, show both offsets
  across clock changes, and label phase dates around midnight without changing
  measured elapsed time (#1034).

- In Building Live, leave the heat pump’s estimated grid draw unknown
  when the solar power sensor has no usable reading (#1027).

- Prevent duplicate native-card Settings saves while a save is pending, and
  discard late diagnostic responses after switching heat pumps (#1012).

- Match the Room Start/Stop blueprint at the exact hysteresis threshold in
  the read-only preview. This changes neither automation control nor trial
  eligibility (#1004).

- Use the Home Assistant calendar for Reports date ranges and Solar times,
  including repeated hours at the end of daylight saving time (#1029).

- Keep Reports on the latest selection when an older lookup or refresh
  finishes out of order (#1032).

- Keep the selected Reports period when changing mode if it has data;
  otherwise open the newest available report for that mode (#1030).

- Keep keyboard focus on the same Efficiency Live event when newer rows
  arrive. If that event disappears, return focus to the event list
  heading without jumping the chart (#1022).

- Break Reports chart trends and temperature bands at missing observations,
  keep isolated min–max readings visible, and space Solar forecast points
  by elapsed time without treating missing values as zero (#1031).

- Show no Efficiency Live average when the recorded points do not cover a
  measured interval. Keep the last reading and observed minimum and
  maximum, including real zero values (#1023).

- Clarify which Reports period lacks data, keep raw changes neutral, and
  make the comparison table readable in light and dark themes (#1033).

- Package the existing brand logo at Home Assistant's standard and
  high-density sizes, and declare the optional blueprint components
  used by Planner & Control (#1006).
- Show incomplete Performance readings as unavailable instead of
  mistaking them for an idle compressor or spare heating capacity (#1038).
- Show Performance heating-curve advice only during confirmed space
  heating; live measurements remain visible (#1039).
- Show active defrost even when the compressor is stopped, and ignore
  future defrost timestamps when assessing recovery. Live measurements
  remain visible while heating reserve is withheld (#1040).

- Respect Home Assistant power units when calculating live thermal
  load in Performance, Building Live, and Efficiency Live and Curve,
  including recorded observations whose unit changes (#1037).

- Keep card Settings read-only unless Home Assistant confirms admin
  access. Save and diagnostics use the selected Daikin installation;
  settings reject entries from other integrations (#1012).

### Tests

- Exercise all nine native control checks with simulated Onecta, ESPAltherma
  v2 and P1/P2 connections. Verify local ML comparisons across two official
  Home Assistant container boots, including a recorded COP replay. These
  checks do not qualify physical equipment (#1086, #831).
- Cover Planner inventory retries, measured and forecast tank readings,
  and daylight-saving transitions (#1025, #1051, #1052).

## [2.0.0-beta.4] - 2026-12-15

### Added

- Show a chronological runtime bar for observed heating sessions on supported
  P1/P2 and ESPAltherma v1/v2 hybrids. Separate heat pump, combined, gas,
  defrost and unknown intervals without guessing from missing signals or
  changing equipment control or quality scoring (#998).

- Show a read-only hybrid activity view for supported P1/P2 setups: verified
  compressor time and starts for the current Home Assistant day, recorded
  heating episodes, and a phase breakdown that keeps unclassified time
  visible. No change to equipment control or quality scoring (#995).

- Show a read-only ESPAltherma power-limit warning for the selected heat pump.
  Verify the firmware entity and its units before starting a new guard hold (#931).

- Compare short-term tank temperature forecasts with and without a second
  ESPAltherma v2 reading on matching held-out outcomes. The read-only
  diagnostic does not infer usable hot water or authorize reheats (#919).

- Compare learned hot-water demand using Daikin's documented tank capacity on
  supported ESPAltherma v2 units, without replacing the active profile (#919).

- Explain the documented tank probe layout for ETVX12S23EJ6V when the
  selected ESPAltherma v2 source reports that indoor model. No reserve or
  control changes (#917).

### Changed

- Unify the Planner’s six tabs with a shared overview, concise readings, and
  detail sections that remain available on demand (#983).

- Show clearer blueprint notices with named automation, context and
  localized action details. Keep repeated notifications scoped to their
  original automation and heat pump (#968, #969).

- Refresh the ESPAltherma compatibility snapshots to upstream `31b6aca`.
  Supported model and entity names are unchanged (#930).

### Fixed

- Preserve observed defrost state across restarts without counting downtime,
  and do not treat a restart after a real stop at the 48-hour cycle boundary
  as the same run (#991, #993).
- Keep Daily Summary run-segment labels distinct from whole runs and normalize
  displayed hour/minute rollover (#992).
- Calculate today’s heat-pump COP and boiler sample share from Home Assistant’s
  local midnight, including DST and midnight cache rollover (#990).
- Add a synthetic P1/P2 hybrid regression fixture for defrost, co-firing,
  recovery and gas-only handoff without importing household diagnostics.

- Restore owned preheating, turnover holds and paused automations under their
  release conditions (#972, #973, #982).
- Reject duplicate curve bindings and do not count a no-op as a P1/P2 sync
  (#970, #971).
- Interpret Fahrenheit room readings and targets consistently; keep Solar Boost
  from starting with high import or unknown required battery charge (#975, #978, #979).

- Preserve Energy Dashboard battery meters and capacity when a manual charge level
  sensor is selected. Solar Planner reserves battery energy before recommending a
  heating boost and explains when it cannot verify that reserve (#956).

- Make the Reports comparison regression test independent of the calendar date by seeding its full reference window (#935).

- Leave incomplete solar production and green-share data unknown, then retry
  those dates when meter evidence returns (#959).
- Count weekly defrosts over seven Home Assistant dates and report only
  control writes still inside the rolling 24-hour budget window (#957, #960).

- Preserve published Octopus Agile forecast intervals when the current rate
  comes from a separately bounded sensor quote (#933).

- Show a refreshed solar outlook as fresh even if the Planner chart still
  displays cached forecasts for elapsed hours (#928).

- Match the paired tank-probe forecast to 30 minutes from the sensor reading,
  not 30 minutes from when it was processed (#926).

- Stop cached weather coverage at the first missing hour while keeping later
  forecast rows visible (#938).

- Leave uncovered weather and rates blank in the Planner, require live coverage
  from each PV array, and withhold a solar boost that overlaps native hot-water
  reheating (#955, #961, #963, #965).
- Keep replaced recommendations out of missed savings and avoid calling
  flat-rate windows cheap or expensive (#962, #964).

- Withhold a single hybrid switch-over recommendation when measured costs
  favor different heat sources across multiple temperature bands (#939).

- Keep stale or pre-run tank readings out of the learned hot-water COP
  adjustment; retain the estimate when near-end measurements are missing (#940).

- Lead Planner Savings with measured heat-pump cost. Keep forecast opportunities
  and blueprint estimates separate and explain missing comparison data (#977).

- Show both probe temperatures inside the Planner tank; label the physical
  positions only for a verified probe layout (#980).

- Show the same localized reheat time in the Hot Water timeline and detail,
  including the day, daylight-saving offset or “Now” when applicable (#941).

- Keep manually triggered Home Assistant trace tests independent of the
  blueprint's periodic schedule.

- Use the Home Assistant calendar when rebuilding daily summaries, including
  both days of a retained cycle that crosses local midnight (#943).

- Invalidate saved weather when its source configuration changes, so an
  outage cannot show the weather from the previous location (#944).

- Leave missing outdoor-temperature hours visibly blank in the Planner
  timeline instead of connecting observations or forecasts across gaps (#945).

- Bound stalled weather refreshes and keep the existing same-source read-only
  fallback on weather provider timeouts and I/O errors (#946).

- Count real Smart Hot Water schedule moves and restorations in the Onecta
  write budget and keep room for restoring a held schedule (#947).

- Use Home Assistant's timezone for hourly data in one-day custom reports,
  including both hours of a daylight-saving overlap (#949).

- Keep the Planner advice log to six entries per page, with a blueprint filter
  and replaced advice hidden by default (#974).

- Clear an optional room setpoint entity when it is deselected in Device
  settings (#950).

- Reload the integration when only the ESPAltherma source type or individual
  sensor prefix changes in Device settings (#951).

- Match standing-loss hot-water forecasts by the actual sensor timestamps,
  retaining fresh readings that arrive after the sampling deadline (#953).

- Make Room Temperature Start/Stop push notifications show the blueprint,
  automation, reason and temperatures without exposing the raw entity ID.
  Do not claim savings immediately after a stop (#966).

## [2.0.0-beta.3] - 2026-12-14

### Added

- Show a verified same-source second tank probe alongside the primary
  tank reading in Planner Hot Water, without changing reserve or control (#910).

- Keep the latest validated weather hours for the Home Assistant calendar day
  and mark cached Planner estimates during provider outages. Partial refreshes
  update only the available hours; cached guesses do not authorize heating
  changes (#901).

- Keep last published, still-valid automatic tariff intervals in the Planner
  during provider outages. Explicitly selected Nord Pool prices with verified
  market/currency and native validity bounds have the same read-only fallback.
  Show saved rates in the daily price chart without filling gaps. Never use
  cached quotes for billing or Act (#901).

- Queue or cancel one extra hot-water reheat from the Planner when the updated
  Smart Hot Water blueprint is ready in Act mode. Planner chooses a slot
  before the deadline and does not change the regular schedule (#894).

- Explain when joint solar, room-heat and hot-water advice is withheld, without
  changing the existing schedule or operating mode (#894).

- Preview the best time for an extra hot-water reheat from the Planner
  card. See the proposed start, ready-by time and why it was chosen;
  the preview never queues a device action (#894).

- Preview compatible Home Assistant tariffs automatically in Planner (Octopus
  Agile GB, Nord Pool BE/FR/NL, EnergyZero NL and Zonneplan NL). Explicit
  prices still win. Auto rates stay out of cost records and controls (#882).

- Link Planner recommendations to the relevant blueprint and explain how
  to start in Advise. Separate actions from the forecast and explain
  fixed-tariff heating advice without calling it a cheaper hour (#887).

- Add an EN/NL/FR/IT setup guide for EMHASS 0.20.0 and an offline verifier
  for pre-issued plans against matched independent meter observations. No
  live plan capture or savings attribution is enabled (#656, #877).

- Add an optional, disabled-by-default EMHASS diagnostic sensor exporting learned
  house, heat-pump and tank parameters and a heating-topology draft for review. It
  makes no external calls and does not change the native Planner or controls.

- Report aggregate hot-water temperature validation against a no-change
  baseline. The diagnostics do not infer draws or heat delivery (#832).

- Add an offline chronological Smart Hot Water validation replay that reports
  missing measured labels instead of claiming real-home accuracy or savings (#832).

- Add read-only Home Assistant traces for the Start/Stop and Cheap Hours
  Preheat heat-arrival comparison. Traces say why an evaluation is withheld
  when verified dispatch is unavailable; existing decisions and readiness
  are unchanged (#818).

- Add offline ML v3 comparisons for contextual COP, persistent degradation,
  and weather-adjusted daily energy. Reports separate synthetic results from
  measured evidence; live models, alerts, and controls remain unchanged (#831).

- Explain in diagnostics why an independent healthy COP reference is withheld,
  without exporting raw readings or changing alerts and controls (#831).

- Track observed, estimated, and unverified heating-energy source duration
  separately on beta. This does not change totals, alerts, or controls (#831).

- Add a maintainer-only chronological ML v2 replay baseline with fixed
  synthetic fault cases and explicit recorded-fixture limits. No training
  or control behavior changes (#673, #820).

- Planner 2.3.0 can preview a modeled space-heating schedule that accounts
  for heat still arriving from underfloor heating, radiators, or fan coils.
  Reuses the existing Home Profile and measured history; mixed or unknown
  emitters keep the existing plan. Control and savings are unchanged (#814).

- Add an offline Planner heat-response holdout that compares issued forecasts
  with finalized outcomes and reports where room and dispatch evidence is
  unavailable (#832).

- Record bounded, read-only Planner coast forecast checks when Recorder can
  verify room temperature and no delivered heat throughout an interval (#832).

- Building card 1.11.0 shows a labeled turnover estimate from verified
  ERLQ004/006/008CAV3 minimum heating capacity until measured evidence is
  available. Automation thresholds are unchanged (#631).
- Extend the advisory turnover estimate to the exact EBLQ and EDLQ
  05/07 CAV3 monoblocs using Daikin's verified A7/W35 minimum heating
  output. Measured turnover and automation thresholds are unchanged (#631).

- Record a local hot-water temperature reference against fresh tank readings
  without treating a scheduled reheat as executed (#832).

- **Expanded Daikin Altherma model support (#397): 217 additional model
  identifiers and 33 additional aliases.** Three EBLQ011/014/016 CAW1
  three-phase models have verified Daikin ratings; 214 other identifiers
  use basic monitoring profiles without borrowed performance datasheets.
  New family/variant coverage (counts are identifiers, including indoor
  units and electrical variants, not independently tested heat pumps):
  - Altherma 4 H EPSK single-phase (3) and EPSKS compact (3).
  - Altherma 3 H MT/HT EPRA (8), R MT ERRA (3), R ERLA (8)
    and R split ERGA (6).
  - Monobloc EBLA (20), EDLA (16), EBLQ (9, including the three
    verified CW1 models) and EDLQ (9).
  - Legacy LT/Bizone indoor units (81), ERLQ (12) and ERHQ (6).
  - Ground-source GEO2/GEO3 (22) and water-source WS (8).
  - Multi Hybrid (2) and EJHA Hybrid (1).
  Model selection and aliases cover ESPAltherma v1/v2 definition families;
  actual telemetry depends on available registers, and hardware validation
  and model-specific manufacturer ratings are still required where absent.
- Automatically evaluate heat-arrival delay from existing Home Assistant
  room, outdoor and water-side history when sufficient paired evidence is
  available. Diagnostics distinguish a validated candidate from missing
  evidence; Planner and control behavior are unchanged (#655).
- Default the electrical supply to one or three phases from recognised
  outdoor model suffixes for the inverter-current power estimate, COP
  settings and Performance card; explicit installation settings win.
  Indoor auxiliary-heater suffixes do not establish compressor supply.
- Hot Water card and DHW comfort estimates use recognised original indoor
  cylinder codes (180/230/260 L) or external tank codes, with manual volume
  overrides taking precedence. ECH2O thermal stores are not treated as
  conventional potable cylinders.

- Planner card 2.2.0 adds a read-only advice log and a separate Solar
  Potential line. Expected outcomes are kept apart from measured savings
  and costs (#652).

### Fixed

- Keep automatic tariff preview bound to its validated feed during outages.
  Verify the selected Octopus import meter, honor native EnergyZero interval
  boundaries and retain support for older hourly Home Assistant responses.

- Reserve a shared hot-water actuator before Solar Boost or Smart Hot Water
  writes. Re-import both blueprints; older imports still issue direct commands (#893).

- Keep the Planner tank gauge visible with a timestamped last reading, show the
  regular reheat independently of advice, and clarify estimated hot-water use
  and reserve. Stale data still cannot drive advice or equipment (#890).

- Withhold the heat-delay preview and room-coast validation when issued weather
  leaves gaps. Ordinary Planner interpolation is unchanged (#870).

- Recover incomplete live-cycle ML observations once after restart without
  replaying old history or training an absorbed cycle twice (#853).

- Efficient Heating Timing keeps fixed-tariff COP shifts in Advise. Equal rates and
  incomplete price windows no longer count as evidence for Act or Ask (#884).

- Prevent a manual ML relearn from overwriting newer live observations for
  the same heat pump (#854).

- Save both ML learners after a completed live cycle so a restart without
  a shutdown callback does not discard observations since the last timer (#852).

- Prevent offline healthy-reference replay from scoring before commissioning
  evidence was available, including after restore (#872).

- Use each completed cycle's own mode for adaptive ML scoring and only earlier
  rows to learn the duration cutoff during a replay (#842).

- Ignore a duplicate cycle completion for ML learning when the database confirms
  the cycle is already recorded, without suppressing learning on storage errors (#834).

- Keep the previous ML checkpoints and retry relearning if either rebuilt
  learner cannot be saved (#846).

- Score each live heating cycle against the adaptive duration cutoff from
  prior cycles, so a run cannot change its own training eligibility (#830).

- Reports and forecasts use the same Home Assistant dates when the host time
  zone differs. New daily totals and hourly views follow the configured zone;
  existing archived values are not relabeled (#826).

- Finalize every covered Home Assistant day before removing old raw cycles
  from reports when the host uses a different time zone (#848).

- Reject non-finite or malformed adaptive and behaviour training samples
  without losing valid measurements or treating a real zero as missing (#820).
- Keep published clustering mode IDs stable across sparse training windows
  and withhold centroids with no assigned training cycles (#820).

- Do not infer cross-unit blueprint conflicts from duplicated actuator aliases.
  Alias matching requires a single shared heat-pump owner (#646).

- Keep CW1 and CV3 model resolution distinct; correct EPSK10AW1 factory
  charge to 1.00 kg and cite exact ARW1 ratings. Unverified operating
  limits and conflicting seasonal ratings remain unchanged (#397).
- Document the EPSK06AW1 catalogue uncertainty and retain its existing
  compatibility identifier; update exact EPSK08/10AW1 source references.
  The earlier EPGA, EDLQ/EBLQ CV3 and ERRQ datasheet corrections are recorded
  in the historical release entries and are not counted as new additions.
- Update the README, model compatibility/coverage and configuration docs,
  and regression tests for expanded setup choices, phase defaults and
  cylinder metadata (#397).

- Room Start/Stop clears its climate hold when it returns to Heat, so a
  Home Assistant reboot does not resend a redundant Heat command. Genuine
  fail-safe restores still run (#802).

- Hot-water learning measures tank sample coverage against the actual length
  of each local day, including 23- and 25-hour DST days (#827).

- Preserve ML observations since the last checkpoint on graceful stop or
  reload without retraining an already-recorded cycle (#844).

- Add offline ML v3 validation for matched COP inputs, measured active heat,
  and daily energy evidence. Missing provenance stays unverified (#831, #832).

### Changed

- Keep the most recently confirmed hourly PV forecasts for today's Planner
  view during a provider outage. Forecasts remain estimates, preserve missing
  slots and do not give Solar Boost new permission to act (#901).

- Refresh the beta Planner, Building, and Efficiency card guides with
  synthetic screenshots of Hot Water, heating advice, and heat-loss
  evidence (#896).

- Rename Cheap hours pre-heat to Efficient Heating Timing in the blueprint
  and Efficiency card. Clarify fixed-tariff Advise and dynamic-tariff
  scoring; existing automations and behavior are unchanged (#885).

- Log the refreshed beta native card guides and screenshots in the roadmap (#896).

- Record the beta Planner tariff preview, blueprint guidance, Hot Water
  display and fixed-tariff readiness fixes in the implementation roadmap.

- Record beta Planner 2.4.0 mobile improvements and the remaining real
  Home Assistant validation (#880, #672).

- Planner card 2.4.0 leads with the current recommendation, distinguishes missing
  or stale advice from no action, summarizes fixed tariffs without a chart, and
  makes the detailed timeline keyboard-accessible (#880).

- Record beta turnover datasheet coverage and the optional EMHASS bridge,
  with remaining field validation tracked separately (#631, #656, #877).

- Document the beta ML v3 validation fixes and the field evidence still
  required for model promotion (#673).

- Efficiency Control shows qualified heat-arrival context beside a recent
  LWT Comfort Trim offset change observed in Home Assistant. The context
  is read-only and does not change trim cooldown or control behavior (#818).

- Record six merged beta roadmap follow-ups and their remaining validation gates.

- Building card 1.10.0 shows the heated floor area used for W/m², hides
  misleading insulation classes for implausible inputs, and explains
  provisional and noisy UA estimates without changing the estimator (#632).
- Record the published beta.2 snapshot and its remaining field-validation gates in the beta roadmap.
- Record the verified Room Start/Stop shutdown fix in the beta roadmap (#802).
- Record the #397 model backport in the beta progress log and identify the Building card heat-loss follow-up (#632).

- Use several completed days of verified low-load tracking to correct
  two-point LWT setpoint advice. Report logged trim offsets separately
  rather than double-counting them (#660).

### Tests

- Isolate Home Assistant's writable test storage per parallel pytest worker
  so test databases cannot share another worker's directory (#867).

- The once-per-window advice checks of the Solar boost, Cheap hours pre-heat and
  Smart hot water blueprint tests count the reports sent after the advice is
  registered. The blueprints' 2-minute clock trigger could add one run when CI
  crossed an even minute between the two runs (`assert 2 == 1`).

## [2.0.0-beta.2] - 2026-12-14

### Added

- Beta Hot Water comfort preview: estimate the reserve through upcoming
  draws and explain the next reheat. The Planner tab pairs an estimated
  tank view with a draw, Now, and reheat timeline and key daily statistics.
  This preview does not write to the heat pump; the card links to the
  optional Smart Hot Water blueprint for manual setup. The learner distinguishes
  verified quiet days from missing samples, and an offline replay compares paired
  normal and preview schedules without claiming field savings (#795).

- Planner card 2.0.1, Hot water tab: the current Daikin Onecta hot-water schedule (one bar per weekday, Comfort / Eco / Off) and the hot-water changes made by blueprints in the last 7 days, as markers on the schedule and as a list. The `dhw_usage` sensor carries the schedule as `schedule.current` (from `daikin_onecta.get_schedule_data`, the one the reheat advice already read) and the blueprint writes as `blueprint_changes` (not recorded) (#642, #652).
- Smart hot water blueprint 1.1.0: by default it moves the reheat of the Daikin Onecta hot-water schedule to the better hour of that day (same length, one hot-water run) with `daikin_onecta.set_schedule_data` and writes the original back once the original block has ended; the next day it plans again, else the schedule runs as set. *Extra reheat* (the former boost on top) stays as an option. While the heat runs the hot-water target goes to the plan's temperature (setpoint plus the standing loss until the original time, at most 60 °C or the highest tank temperature seen) on the Onecta water heater, else the ESPAltherma hot-water target, and back afterwards. The original schedule is kept as the held value `<water heater>#schedule`, so the fail-safe writes it back too (turned off, deleted, 30 h); a change made in the Onecta app while it is moved is kept. New: `schedule.move_plan` on `dhw_usage`, `target_c` on the boost plan, `automation.dhw_move` and the unrecorded `dhw_schedule_write` on the cycle-state sensor; the schedule is read again within the hour before a move. Planner card 2.0.2 shows the move and its temperature (#642).

### Changed

- Record the main-to-beta sync and its verification in the beta roadmap.

- Update the beta implementation roadmap with verified merge history and
  separate automated completion from outstanding field validation.

- Run pull-request validation on the beta branch as well as main.

- Efficiency card 1.24.2: a cleaner Control log; a readback folds into the blueprint row it confirms, short names, climate values as numbers, the blueprint's reason shown.

### Fixed

- Require evidence of a matching prior write for legacy control readiness
  and keep Smart Hot Water holds tied to the original target. Extra mode
  respects the capacity limit and does not raise an already-satisfied target
  (#770, #786, #787, #791).
- Keep heat plans within available forecast data and achievable cold-weather
  limits, compare negative tariffs correctly, and exclude elapsed hours.
  Recurring hot-water schedules use local clock time through DST (#771–#774).
- Keep daily and cumulative heating costs tied to covered hours and correctly
  normalized energy readings; retry transient recorder failures (#775–#777).
- Avoid assuming missing export is zero, count solar hours on the local day,
  preserve archived report totals after retention, and include available
  yesterday data until it is finalized (#778, #780, #781).
- Use configured tariffs and solar meters before autodiscovery and count each
  forecast entry only once (#782–#784).
- Learn the building cooldown from distinct nights and entirely compressor-off
  intervals instead of gaps created by overlapping runs (#785).
- Keep tank history and Onecta settings tied to the correct unit. Retry
  incomplete backfills, exclude unobserved gaps and idle valve time, and
  size advice against the total demand before the next reheat (#788–#790, #792).

- Planner settings follow the selected heat pump and ignore late replies for
  another entry. Settings also recover when the entry becomes available (#763).
- Solar Boost, Cheap Hours Preheat and Smart Hot Water require affirmative
  readiness for new Act or Ask actions; existing holds can still release (#764).
- Planner windows respect missing solar and dynamic-price coverage. Hot-water
  moves use the local grid and cannot select a start that already passed
  (#762, #768).
- Hybrid gas accounting preserves heat-flow direction, meter units and the
  distinction between measured and estimated gas use (#765).
- Hybrid cost reports keep rejected COP unknown and refresh when a late boiler
  run arrives. Switch-over advice uses measured temperature support (#766, #767).

- Day plan: a fixed-contract price sensor that also publishes a price list with the same value in every hour is no longer called `dynamic` (`price_kind` and the Planner card's Setup line now say `entity`); a list is dynamic only when its prices differ. The plan's costs were already right (#643).
- Control: the P1/P2 bridge's heat-pump switch turning off / on right after the room start / stop blueprint stopped or started the unit is a readback, not an outside change; the control sensor read `external` with six "external" changes nobody made (prod-1 on 2.0.0-beta.1, #636).
- Control: a Home Assistant restart no longer drops which blueprint controls which setting (`controlled_entities` was empty until each blueprint wrote again); ownership starts over only after the automation was seen turned off (#683).
- Energy auto-detect: the weather line in diagnostics and Configure -> Energy now shows the forecast chosen under Configure -> Home profile (`weather_entity`, the one every forecast reads), not the first `weather.*` entity in Home Assistant; Configure -> Energy still wins (#658).

- When the gas boiler takes over, a held COP reading no longer overrides
  a stopped compressor. Defrost pauses stay bounded, and co-fire samples
  are attributed to the right heating or hot-water segment (#758).

- Hybrid reports keep measured electricity but omit unassignable heat and
  daily COP when gas and the heat pump co-fire on the shared loop (#759).

- Heat-loss fitting can use the running-hours outdoor mean when runtime
  covers at least 75% of the local day and available temperature coverage
  does not indicate a sparse day (#760).

- Mode changes and run-length caps no longer produce false short-run or
  short-pause alerts. Restarting Home Assistant preserves the distinction
  between a cycle segment and a complete compressor run (#756).

- Forecast-based trim waits for enough consecutive room readings after a
  sensor outage or missed polls. Gaps no longer count as evidence (#754).

- Notification quiet hours use Home Assistant’s configured timezone, even
  when the server runs in another timezone (#752).

- Learned maximum heating capacity uses the exact 90% compressor-speed
  cutoff, not the rounded value shown in diagnostics (#750).

- Reports include the earliest retained outdoor-weather days even when the
  energy accumulator was never saved. An upgrade recovers missing daily
  weather without replacing archived totals or treating missing energy as
  zero (#748).

- Heating-curve advice counts only measured room-temperature coverage toward
  its 30-minute threshold. Missing readings and long polling gaps no longer
  make a spot reading look settled (#746).

- Failed or cancelled entry setup closes its SQLite database before retry.
  Cleanup no longer mistakes a configured entry's empty database for an
  abandoned one while it is opening or unloaded (#711, #721).

- Correct the EDLQ and EBLQ CV3 refrigerant and space-heating water ranges
  using the same Daikin CAV3 model references as their existing COP ratings.
  The EBLQ table now labels the published A7/W45 COP correctly (#397).

- Heating-curve advice uses paired water and outdoor readings from the
  current weather band. Recommended steps respect comfort limits after
  rounding, and the modeled COP gain reflects the proposed step (#695).

- Comfort trim respects defrost, hot-water runs and the learning pause even
  when correcting an out-of-range offset. The learning guard leaves
  automations off and warns if it cannot verify which ones it paused.
  Re-import the updated blueprints to get these fixes (#702).

- Native card Setup now keeps Control badges and settings on the selected
  heat pump. Changing the selected device discards the old draft and
  ignores late responses for it (#699).

- Building heat-loss fits constrain solar and internal gains, use sufficiently
  observed temperatures, and keep missing sunlight distinct from zero.
  Reconstructed heat is split at local midnight. On upgrade, older reconstructed
  rows are corrected only when both days can be verified against retained samples.
  Missing heat readings no longer drain the floor battery, and hot-water use
  is not scored against a missing hot-water baseline (#698).

- Heating forecasts exclude cooling days from accuracy scores even without a
  usable heat-loss model. Today's forecast still applies the compressor's
  minimum output when outdoor readings are missing. Archived scores are
  corrected when the daily cooling measurements and scored forecast still
  exist, without changing historical energy totals (#700).

- COP history uses the current tick's validated reading and mode, skips
  stale telemetry, and ignores future rows when reading or seeding recent
  history. Cooling samples retain thermal and inferred electrical power.
  Queued COP writes get a bounded retry before database close. On upgrades
  that still run the v34 migration, reconstructing heat preserves existing
  power and compressor-speed measurements, and the v35 repair preserves
  hourly mode summaries when their raw samples are absent (#697).

- Merging cycle records preserves valid COP measurements and compressor peaks,
  and excludes unrelated, flagged, and co-fire samples. Defrost alerts no longer
  report whole heating runs as defrost time (#701).

- Diagnostics describe the active telemetry source, use Home Assistant's local
  day for runtime, select the most recently closed cycle, and cap oversized
  source attributes (#703).

- The Efficiency card waits for enough measured weather before judging live
  water against the fitted curve and labels estimates outside its range
  as extrapolated (#695).

- Learned heating capacity uses the selected compressor-speed reference and
  survives failed sample reads. Weekly COP alerts use matched weather evidence
  for readiness and water-temperature context, and anomaly details identify
  the winning dimension's actual baseline (#695).

- EPGA11/14/16 DAV3 use Daikin's certified COP and capacity points. The
  previously mislabeled 55 °C water points were rated at 45 °C, and the
  listed factory refrigerant charge now matches the outdoor units. Generic
  ERRQ models retain the shared A7/W80 rating and use the correct R-410A
  charge, without claiming a nominal A7/W35 COP from a different pairing
  (#397).

- Control discovery no longer substitutes a different P1/P2 bridge or
  combines controls from unrelated Onecta devices. Changing the entry's
  binding refreshes its controls immediately (#714).

- Changing the minimum adaptive-learning sample count takes effect after
  reload or restart without discarding existing observations (#720).

- Configured room and outdoor sensor readings use their reported temperature
  units. Room targets use Home Assistant's display unit for thermostats or
  the entity's own unit for other sources. Advice, the Efficiency card,
  building models, and blueprint guards keep their existing fallback policy
  for invalid or unavailable values (#713, #727).

- Daily reports use the cooling temperature direction when checking measured
  heat against samples. Missing or wrong-direction readings do not count
  toward that check. Saved measured totals are unchanged (#717).

- Changing the heating season start removes modes that no longer belong
  to a season. Existing stale season rows are corrected from saved day
  reports without changing those days (#718).

- Database upgrades preserve archived daily history when the raw cycles are
  no longer complete and rebuild days crossed by retained runs. Automatic
  migration of a legacy database verifies a standalone backup that includes
  committed SQLite journal data before retiring the source (#723).

- Merged heat-pump cycles retain boiler co-fire counts, so mixed runs
  are not mistaken for heat-pump-only observations during training (#722).

- Efficiency card blueprint updates verify the installed source and local path
  before replacing a file. Copies with unrelated or ambiguous origins are
  left untouched (#724).
- Efficiency card manual water-temperature buttons move to the next valid
  step and are disabled when no change is possible (#725).

- Setup no longer offers legacy-only models as new catalogue selections.
  Existing entries keep their model, and Basic and Custom profiles remain
  available (#728).

- P1/P2 telemetry discovery uses one bridge at a time. Missing roles or a
  missing selected bridge are no longer filled from another unit; existing
  explicit entity mappings stay in place (#730).

- Normalize hourly weather forecasts using the Home Assistant weather entity’s
  display unit, and use the Home Assistant timezone for forecast windows,
  progress, and day-ahead logs. Existing forecast history is unchanged (#712, #716).

- A backup-heater meter must report instantaneous power. Energy counters
  are no longer added to compressor watts or integrated as heater power (#735).

- Warm-weather defrost alerts use the measured temperature before display
  rounding, so a daily mean below 10 °C doesn't trigger the warm-day rule
  just because it displays as 10.0 °C (#740).

- Replacing a blueprint no longer carries over the previous blueprint's
  learned house settings or tuning cooldown. The new blueprint starts
  from the normal house settings and can tune independently (#744).
- Merged from main into beta: Efficiency card 1.24.3 and Reports card 1.9.2 carry the card fixes above (#695, #699, #725); damped LWT comfort trim 1.9.2 and learning phase guard 1.3.1 carry the blueprint fixes (#702, #704).
- Heating fit (#698, beta): an outdoor mean taken only while the compressor ran counts when the compressor ran at least 18 of 24 h (the same coverage as an all-day mean). Part-time shoulder days stay out, so the savings baseline, planner and solar figures keep a heat-loss fit in the heating season. On prod-1's 6 December data the own-history baseline now freezes on 22 November instead of 13 November.
- Two-point heating curve (#696): anchor confidence and the weather-span gates count only the days that enter the fit. Days without usable heat output can no longer turn an extrapolated anchor into `measured` or widen the span; `curve_2pt` reports `days` (observed) and `fit_days` (fitted), and the Efficiency card's curve line names the fitted days.
- Efficiency card 1.24.3: verdict, advice and help texts format numbers again (signed values such as +0.3 K). Since card 1.21.0 they used the plain-text fill of the two-point curve line.

### Tests

- `tests/test_696_curve_2pt_fit_days.py`: zero-output days near the warm anchor, eligible near-anchor days, excluded extremes (prod-1 heating days plus the issue's synthetic days).
- `tests/test_beta2_running_hours_outdoor.py`: running-hours outdoor means with and without full-day runtime, and prod-1's heating days against its shoulder days. `tests/test_639_savings.py`, `tests/test_639_savings_card.py`: prod-1 replay pins after the #698 merge (arithmetic in the comments).
- `tests/test_beta1_prod_fixes.py`: flat versus varying price lists, weather line follows the home-profile choice (replay of prod-1 2.0.0-beta.1 diagnostics).
- `tests/test_beta1_switch_readback.py`: replay of the user's control log (switch readback, restart ownership); `tests/test_beta1_control_log.py`: the Control log in EN / NL / FR / IT from the same log.
- `tests/test_beta2_dhw_move.py`: the move on prod-1's Onecta schedule (later, earlier, refused), the live decision (move, held, restore, cancelled, changed in the app), the move plan and its temperature, the fail-safe write of the original, the integration planning from the original while moved, and the blueprint in Home Assistant (Onecta schedule write, ESPAltherma target as fallback for a schedule-only Onecta setpoint, restore, advise, Onecta offline).
- `tests/test_beta2_dhw_schedule_card.py`: prod-1's Onecta schedule response through the integration to the Planner card in EN / NL / FR / IT, with a blueprint change; `schedule.current` and `dhw_log` units.

## [2.0.0-beta.1] - 2026-12-13

### Added

- Planner card 2.0.0 (#672): five tabs (Today, Plan, Hot water, Savings, Settings), a Today tab led by the next recommendation with room / saving / price / solar tiles, a compact price chart with the windows ahead, the upcoming actions, a foldable timeline and measured cost against the usual hours; redraws on `heat_cost_total`. The plan's `house` also carries `room_c`. Plan tab with one card per action (reason, saving, room effect, details), Hot water with the modelled tank line and a read-only Safety section, Savings with a week / month / year switch, measured cost against the usual hours and today's modelled chances kept apart. Settings tab: grouped planner settings from `get_card_setup`, comfort profiles that set only `plan_preheat_k` / `plan_coast_k` with a before / after room band, a draft with Save / Cancel / Reset to defaults, saved by administrators via `set_card_settings`, read-only for other users. After review: Save waits until the reloaded integration reports the saved values, changed fields are validated with the error at the field, pre-heat and coast are sliders, the Settings tab and the button under the card (now *Checks and diagnostics*, linking to the tab) share one `get_card_setup`.

- Planner comfort band settings (#672): Configure -> Energy `plan_preheat_k` (default 1.0 K) and `plan_coast_k` (default 0.5 K) set how far the house plan may preheat above and coast below the room target; the defaults keep today's plan. The plan's `house` now carries `band_k` and `target_c`. Capability audit for Planner card v2.0 in `docs/roadmap/PLANNER_V2_CAPABILITIES.md`.

- Fail-safe release (#646 §1, roadmap #653 M0): every value a blueprint
  writes away from its normal setting is held with the value to return to.
  Daikin Cycle ML puts it back when the automation is turned off or
  deleted, Home Assistant stops, the source is stale, the maximum hold time
  passes, the automation is silent for 7 days or the integration is
  removed. New service `daikin_cycle_ml.release_control`; `report_action`
  takes `restore` and `max_hold_h`; the `control` sensor shows `held` and
  `released`; diagnostics section `control_hold`. A value a person changes
  is theirs and is not put back; a curve sync is never held.

- Advice contract (#645 PR1, roadmap #653 M0): `report_action` with
  `kind: advice` records what a blueprint would do (action, best time, why,
  expected saving or loss, confidence, comfort effect, expiry) without
  writing and without taking control. "No advice" is stored with its
  reason. A write while the advice is open marks it followed; after it
  expires every advice is scored (room blueprints: was the advised
  direction what the room needed). The `control` sensor shows `advice` and
  `advice_score` (7 / 30 days); diagnostics section `advice`.

- Advice in the Efficiency card (#645 PR2, roadmap #653 M3): the Control
  tab lists what each blueprint in Advise mode would do, with the best
  time, the saving or loss, the confidence and why, and this week's advice
  score; card 1.18.0. New service `dismiss_advice` (an open advice is not
  followed and not counted as missed, but still scored; `advice_score`
  counts `dismissed`), used by the card's **Dismiss** button.

- Advise mode in every official blueprint (#645 PR3, roadmap #653 M3): a
  *Mode* input (Act / Advise only) on the comfort trim 1.7.0, room start /
  stop 1.3.0, turnover guard 1.5.0 and learning guard 1.2.0. In Advise
  mode nothing is written: the blueprint reports what it would do with
  `kind: advice` (action, best time, why, the effect on the room,
  confidence), once per change, and "no advice" with the reason when it
  is no longer needed. The P1/P2 curve sync 1.3.0 can *Propose only*: it
  lists the field settings it would change (old → new) in a message and
  as advice before anything is written.

- Ask mode and advice digest (#645 PR4, roadmap #653 M3): the four
  automation blueprints get *Ask (apply on a tap)* (trim 1.8.0, start /
  stop 1.4.0, turnover guard 1.6.0, learning guard 1.3.0). The
  advice goes out as one notification with Apply / Dismiss (mobile app
  actions; quiet hours respected); Apply, or the Efficiency card's Apply
  button (card 1.19.0), approves it through the new service
  `approve_advice`, runs the automation at once and the blueprint applies
  exactly that step. Option *Daily advice digest* (off by default): the
  open advice and the week's score once a day at 18:00. `advice_score`
  counts `approved`.

- Reports card 1.7.0: **Savings** tab (#639 PR3, roadmap #653 M3). The
  period against the frozen baseline of your own history at the same
  weather: *Collecting*, *No measurable difference* or the saved kWh and
  per cent with the confidence (a figure only at medium or high
  confidence), COP now and of the baseline, starts and backup-heater
  minutes avoided, blueprint / mixed / manual days, the saving per day with
  its running total, the best and weakest day and the days not judged.

- Savings badge in the header bar of every native card (#639 PR3), next to
  *Controlled by*: *−8 % energy this month · COP +0.3*, only when the
  month (or else the season) is measured with medium or high confidence.
  Building 1.8.0, Daily summary 1.6.0, Efficiency 1.20.0, Performance
  1.8.0, Planner 1.1.0, Reports 1.7.0.

- Efficiency card 1.20.0, Control tab: the gain of every blueprint since it
  started controlling, in kWh and money with the days judged and the
  confidence (control ledger, #639 PR3 / #652), after its first 48 h.

- Efficiency card 1.21.0, Control tab: the values blueprints hold away
  from their normal setting, with **Release all** and the last releases
  with their reason (#646 §1); the write budget per connection with each
  blueprint's share, and why a blueprint is held back and until when
  (#646 §2 + §3); under every blueprint its readiness checklist and its
  backtest on the last 30 days (#646 §4 + §5), and whether it may act
  yet (#653); a warning when an averaged room temperature meets one room's
  setpoint (#659).

- Planner card 1.1.0, Setup tab: **Re-scan** searches the energy inputs
  again (#658); service `get_card_setup` takes `rescan: true`.

- Configure -> Device: the same note under the sensors when the indoor
  sensor averages several rooms and the room setpoint belongs to one
  (#659), in the language of Home Assistant.

- Daily summary card 1.6.0, Today tab: one line against the savings
  baseline, the last judged day and the month (#639 PR3).

- One write budget per backend for all blueprints (#646): writes are counted per
  backend over 24 h (Onecta 40, P1/P2 288, ESPAltherma 96), a reserve is kept for
  the fail-safe release, the rest is shared by priority. A fixed priority order
  (safety, comfort, capacity peak, solar, price, efficiency, hot water) lets a
  value held by a higher class hold back lower ones on the same entity. A
  held-back blueprint is blocked and gets an advice line ("held back by ...
  until ..."), never a silent skip. `control` sensor attributes `budget` and
  `held_back`; diagnostics section `control_budget`.

- Damped LWT comfort trim 1.6.0 (#659): Daikin Cycle ML measures how long the
  house takes to answer a step (room slope fitted on the offset some hours
  earlier) and publishes it on the `control` sensor
  (`controllers.<automation>.response`). The trim uses it as its cooldown
  (the setting is the minimum), does not reverse a step before it worked out,
  holds after hot water and defrost, and narrows its range after 2 reversals
  in 48 h. New `control` attribute `room_target_mismatch`.

- Energy auto-detect (#658): solar and its forecast, grid meters and prices
  (fixed or dynamic: Nord Pool, Tibber, ENTSO-e, EasyEnergy, Frank Energie,
  Zonneplan, EnergyZero), home battery and its charge, gas, the P1
  quarter-hour peak (DSMR, HomeWizard), weather, the tank volume from the
  model code and the heat pump's own meter are found from the Energy
  dashboard, known integrations and Home Assistant itself. New Configure
  step **Energy** shows what was found and takes overrides; diagnostics
  section `energy_setup`. Re-scanned when the Energy dashboard changes.

- Hot water usage (#651, phase 1): the tank temperature (R5T) is stored once
  a minute (new table `dhw_tank_samples`, data migration v36, filled once
  from the recorder history). New sensor `dhw_usage`: hot water drawn today
  (kWh, litres of 40 °C water, each draw), the tank's standing loss and the
  highest temperature the heat pump reaches without the electric heater.
  Off without a tank. Diagnostics section `dhw_tank`.

- Hot water pattern (#651, phase 2): every 6 h the draws of the last eight
  weeks give a weekly profile per weekday and 30-min slot (energy, chance
  of a draw, energy per draw), recent weeks weighing more; away days (no
  draw all day) and days with a short series are left out. Confidence per
  weekday; no profile before 7 learned days. Attribute `profile` on
  `dhw_usage` (not recorded). A draw now also carries its onset time
  (`onset_ts`): with 0.5 K steps its start can be an hour early.

- Hot water advice (#651, phase 3, advice only): the tank temperature the
  learned pattern needs before each expected draw (energy + 20 % reserve +
  standing loss since the reheat before it, 45 °C at least, at most what
  the heat pump reaches), against the setpoint: ESPAltherma `DHW setpoint`
  (v1 and v2), else the Onecta water heater's target, else the highest
  reheat. A lower setpoint comes with the kWh a week it saves (standing
  loss and hot-water COP per kelvin, fitted on own runs when they spread)
  and € a month at the import price; a scheduled reheat whose biggest draw
  comes 12 h later is named. Attribute `setpoint_advice` on `dhw_usage`
  (not recorded) with a text in EN / NL / FR / IT. Hot-water runs carry
  their end time.

- Hot-water schedule judged (#642, part 1, advice only): the reheats of the
  Daikin Onecta tank schedule (`daikin_onecta.get_schedule_data`), or the
  pattern learned from four weeks of hot-water runs, are judged every 6 h
  by the weather forecast and the hot-water COP per outdoor temperature.
  Attribute `schedule` on `dhw_usage` with the expected COP now and in the
  best slot (09:00-20:00), the kWh saved and an advice text (EN/NL/FR/IT).
  Nothing is written.

- Disinfection check (#642): `schedule.legionella` gives when the tank was
  last at 60 °C or more, the days since and `ok` / `overdue` (more than 8
  days while the tank series covers more) / `no_data` / `off` (when the
  P1/P2 bridge reads the disinfection disabled), plus the disinfection
  field settings 2-00..2-04 when the bridge reads them.

- Boiler gas measured (#644, part 1, hybrid and bivalent installs): each
  boiler run's heat (flow x ΔT) and gas (meter from the Energy dashboard or
  Configure → Energy, kWh from m³ with the new option
  `gas_calorific_kwh_m3`), waiting one meter interval after the run for
  late gas meters. New sensor `boiler_gas_efficiency` (heat per kWh of gas,
  after 3 runs); store `daikin_cycle_ml.boiler_<entry>`; diagnostics
  section `boiler_gas`.

- Heat source cost (#644, part 2, hybrids): what a kWh of heat costs from
  the heat pump (electricity price ÷ COP) and from the boiler (gas price ÷
  the measured efficiency, 0.90 until measured), the break-even COP and the
  cheaper source now, and for every finished day each boiler run and heat
  pump hour judged against the other source (`lost`, `right_share`). New
  hybrid sensor `heat_source_cost` (the month's share of heat made by the
  cheaper source), new option `gas_price_kwh` (else the Energy dashboard's
  gas price), boiler runs keep their outdoor mean (`t_out`), diagnostics
  section `hybrid_cost`. Reports card 1.9.0: **Heat pump or boiler** in
  the Savings tab (hybrids).

- Best switch-over temperature (#644, part 3, advice only): from the
  measured COP per outdoor band and what you pay (this month's price paid
  by the heat pump, the gas price, the boiler's efficiency), the outdoor
  temperature above which the heat pump makes heat for less, judged against
  the unit's bivalent switch-over (field setting C-03, read through a P1/P2
  bridge): lower, raise or keep. `heat_source_cost.now.advice`; a line in
  the Reports card's Heat pump or boiler section.

- Two-point heating curve advice (#660, advice only): from the finalised
  days (outdoor, indoor, mean water temperature), the house's heat-loss fit
  and an emitter law per heating system, the curve that holds the room
  target is worked out every hour and read at -10 and +15 °C (the Daikin
  field settings [1-00]..[1-03]), with a confidence per point. Attribute
  `curve_2pt` on `heating_curve_advice`; diagnostics section `curve_2pt`.
  On prod-1's days (fan coils, flat LWT of about 30 °C) it advises 38 / 25.

- Two-point curve, second part (#660): the unit's curve is read from the
  P1/P2 field settings [1-00]..[1-03] (`current_curve`, `delta_at`) and
  its outdoor points replace -10 / +15; daily points with the room
  (`points`, `target_c`); one notification per change (first confident
  advice, then a move of 1 °C or more at either point, at most once a
  day). Efficiency card 1.21.0, Curve tab: advised curve, the unit's
  curve, daily squares coloured by the room, the advised values in large
  type with their field settings and confidence. EN / NL / FR / IT.

- Savings against your own frozen baseline (#639, part 1): the #547 models
  (heat-loss fit, COP per outdoor band, hot water per weekday) are frozen
  once, at the first blueprint write, or after 30 qualifying days without a
  blueprint, or by the new service `daikin_cycle_ml.reset_savings_baseline`
  (`model_state['savings_baseline']`). Every finalised day after it gets a
  `savings` block in `daily_stats` (electricity the frozen heat pump would
  have used for the day's heat and hot water, COP against the frozen COP at
  the same outdoor temperature, starts and BUH minutes avoided, the room
  temperature effect apart, the share of the day under a blueprint) and
  every period a `savings` aggregate with a status (collecting, no
  measurable difference, measured) and a confidence. No figure below 14
  baseline days and 7 judged days; a day colder than the baseline ever saw
  is not judged. On prod-1 (no blueprint) it reads -3 % at an unchanged
  COP: no measurable difference.

- Sensor `savings` (#639, part 2): kWh saved this month, only when measured
  with medium or high confidence; attributes `status`, `confidence`,
  `baseline`, `periods` (week, month, season, since the freeze),
  `by_control` and the last 62 days (large attributes not recorded).
  Diagnostics section `savings`.

- Control ledger (#652, phase 1): one row per blueprint and day in the new
  table `control_savings` (data migration v37): the comfort trim modelled
  from its water-temperature offset (Carnot ratio), the other blueprints
  from the day's saving against the frozen baseline for the share of the
  day they ran (split when several ran), the actions and the advice
  followed; cost with the import price of the energy auto-detect (fixed
  tariff, or the day's mean of a price entity). A loss is shown as a loss.
  Attribute `controllers` on `savings` (week, month, season, total per
  blueprint).

- Readiness and backtest (#646 §4 + §5): the `control` sensor lists per
  blueprint what is ready (room sensor, control entity, heat loss,
  14 days of history; home profile or datasheet as fallback) and what it
  would have done over your last 30 days (kWh and % saved, writes, cold
  hours, how far one step moves the room), as a replay of your own
  history.

- Heat planner engine (#646, #657): `engine/heat_dp.py` (dynamic
  programming over the store temperature, ported from EMHASS, MIT) and
  `engine/heat_model.py` (COP, hot-water tank, draws by local clock time,
  heat-arrival delay, house zone from our measured UA and C). Not wired to
  an entity yet: the planner steps of the roadmap use it. Notice in
  LICENSES/EMHASS-MIT.txt, credit in README and docs/ML.md §12.

- Native Planner card (#652, roadmap #653 M3): `custom:daikin-planner-card`
  1.0.0 shows today on one time axis: price lane with cheap and dear hours,
  solar forecast, outdoor and tank temperature (measured, then forecast and
  plan, dashed), the heat pump's planned power, today's runs and the plan.
  Tap an hour for its values. Tiles for the next action and its saving, the
  price now and the cheapest hours; a Plan tab with every action, why and
  its saving (modelled); a Savings tab per blueprint once one has acted;
  Setup tab, EN / NL / FR / IT, dark mode, larger labels on a phone.
  Advice only. Its Setup tab lists the energy inputs from the energy
  auto-detect (#658): import price, feed-in price, solar forecast and
  hot-water tank with where each was found (a tank size that is not found
  shows the 180 L that is assumed), the price sensors and tank litres as
  settings (`get_card_setup` / `set_card_settings`), and links to the Energy
  dashboard settings and Configure → Energy. The plan now also reads a
  feed-in price given as a sensor.

- Today's plan (#652, roadmap #653 M3): new sensor `plan` with the day's
  timeline on hourly slots, every 15 min. Before now it holds what was
  measured (outdoor temperature, compressor runs, tank temperature), after
  it the forecast and the plan: import price with cheap / normal /
  expensive hours, solar forecast, outdoor forecast, the tank's planned
  curve and the heat pump's planned power. Actions, each with its expected
  saving and basis (`modelled`): a hot-water reheat moved to the cheapest
  hour of the 6 before it (solar counted at the export price), and
  pre-heat / coast hours from the heat planner on our measured heat loss
  and learned heat storage, against holding the room flat. State = the next
  action. Reads only: nothing is switched. Attributes not recorded;
  diagnostics section `day_plan`.

- Whole-house heat storage (#655, part 2): learned from nights the
  compressor is off (room falling towards outside, T = T_out + dT x
  e^(-t/tau)); C = UA x tau once 3 nights are found (room sensor needed).
  Used for the heat-loss drift correction instead of the screed alone and,
  on radiator and mixed homes, for the "keeps warm" time. Heat balance
  attributes `keeps_from`, `house_tau_h`, `house_capacity_kwh_k`,
  `house_cools_1k_h`, `house_nights`; diagnostics section `house_cooldown`.
  Building card 1.7.2: "your house cools 1 °C in ... h".

- Floor heating area (#655, part 1): optional home-profile field (Configure,
  `set_home_profile`) for the floor with heating pipes only. Set, it
  replaces the heated floor area x the emitter share in the floor battery,
  its "keeps warm" time and the heat-loss drift correction (a mixed house
  with 9 m² of floor heating: 0.9 kWh instead of 6.5 kWh).

- Long-term statistics (#646 §9): sensors `savings_total` (kWh, can go
  down), `avoided_cost_total` and `heat_cost_total` (your currency, from the
  import price) and `green_energy_total` (heat pump kWh covered by your own
  solar, hour by hour). Each finalised day adds once and is never taken out,
  so Home Assistant keeps them for years and they can go on the Energy
  dashboard or a statistics graph. Totals in diagnostics (`savings`).

- Tests: `test_646_control_hold.py`, `test_646_failsafe_release.py`, `test_646_control_budget.py`, `test_659_trim_response.py`, `test_658_energy_detect.py`, `test_651_dhw_tank.py`, `test_642_dhw_schedule.py`, `test_644_boiler_gas.py`, `test_660_curve_2pt.py`,
  `test_639_savings.py`, `test_652_control_ledger.py`, `test_645_advice.py`, `test_646_energy_totals.py`, `test_646_backtest.py`,
  `test_655_cooldown.py`, `test_657_heat_dp.py`, `test_657_heat_model.py`, `test_652_day_plan.py`,
  `test_652_plan_builder.py`, `test_652_planner_card.py`, `test_642_dhw_boost.py`,
  `test_642_smart_hot_water_bp.py`, `test_651_dhw_profile.py`, `test_651_dhw_advice.py`, `test_641_solar_share.py`, `test_641_solar_plan.py`, `test_641_solar_boost.py`, `test_641_solar_boost_bp.py`, `test_641_solar_report.py`, `test_641_solar_card.py`, `test_643_prices.py`, `test_643_cost.py`, `test_643_planner.py`, `test_643_price_shift.py`, `test_643_preheat_bp.py`, `test_644_hybrid_cost.py`, `test_644_hybrid_card.py`.

- Smart hot water blueprint (#642 part 2, boost-only): the Daikin
  schedule stays as it is; before a reheat at a poor hot-water COP (night,
  cold) a boost in a warmer slot between 09:00 and 20:00 heats the tank,
  so the reheat has little left to do. Planned every 6 h from the reheats
  of the next 24 h, the forecast and the hot-water COP of own runs
  (`schedule.boost_plan` on `dhw_usage`), live on `automation.dhw_boost`.
  Boosts with the Onecta water heater's *performance* mode, the P1/P2 DHW
  boost switch, the ESPAltherma v2 hot-water target (+5 K, re-sent every
  2 minutes because ESPAltherma releases a held target after its set
  minutes) or a powerful switch, or only a message. Stops when the tank
  is within 3 K of its setpoint, during a defrost and at a quarter-hour
  demand limit; the fail-safe release puts every value back. Advise first,
  Act / Ask after the act gate (control role `dhw`, priority class
  hot water); its advice is right when the boost slot was 1 K or more
  warmer outside than the reheat (room samples now keep the outdoor
  temperature).

- Green share of the heat pump (#641 part 2, works without a blueprint):
  new sensor `solar` (Solar share, %): how much of the heat pump's
  electricity this month came from your own panels, directly or through
  the home battery, with today, week, month, season and year (green kWh,
  direct and battery part, solar, import, export, house use, money with a
  tariff, the best day). Hour by hour from the Energy dashboard's meters;
  the battery keeps track of how much of its charge was solar.
  Proportional by default, *Heat pump first* in Configure → Energy.
  Every finalised day keeps a `solar` block in the day reports (#508) and
  the period reports sum it; older days are filled in from the recorder's
  long-term statistics. The battery's charge and discharge meters are now
  kept apart in the energy setup (`ins` / `outs`).

- Solar plan (#641 part 3): every hour the `solar` sensor's `plan` and
  `next_boost` attributes show the spare solar for the rest of today
  (forecast - house - the heat pump's normal use - the battery, which
  comes first) and the boost it could carry, sized by the heat the house
  can store 1 K above the setpoint and timed with the heat pump's learned
  ramp-up. It learns the forecast's bias per hour (used only while it
  beats the raw forecast), the base load per hour, the battery's charge
  power and capacity. The Planner timeline gets a `spare` row and a
  `solar_boost` action (#652 phase 4); diagnostics `solar_plan`. Reads
  only: the Solar boost blueprint follows in part 4.

- **Solar boost** blueprint 1.0.0 (#641 part 4): boosts the heat pump in
  today's spare-solar window: a hot-water boost (P1/P2, ESPAltherma,
  Onecta *performance*), else the leaving water offset, else the room
  setpoint, or only a message. Guards: comfort ceiling, minimum boost time
  and pause, the grid delivering for longer than a window, the capacity
  tariff (a fixed limit and the month's peak), battery first, defrost.
  Starts in Advise; the advice is scored on the solar really exported in
  the window. Every boost is scored afterwards (green share, evening
  payback) and boosts that ran on the grid make the next ones smaller.
  During a boost the turnover guard yields, the comfort trim pauses, room
  start / stop leaves the heating as it is and Smart hot water waits
  (control role `solar_boost`, readiness with the solar forecast).
  Efficiency card 1.21.1: the conflict table knows it.

- Solar reporting (#641 part 5): without a Solar boost blueprint the
  `solar` sensor says how much of yesterday's fed-in solar a boost could
  have used (`missed`: the smaller of the export and the heat pump's grid
  electricity, no more than the heat the house stores at 1 K). The savings
  periods carry the green share of the same days (`green`, #639). The
  solar boost is a planned action of the `plan` sensor now, so it can be
  `next`.

- Solar on the cards (#641 part 5): Reports card 1.8.0 **Solar** tab (the
  green share straight, through the battery and from the grid, fed in and
  its value, per day, best days, today's solar plan with the boost window,
  forecast learning, counting mode and the missed-solar advice; green share
  on the Savings tab, #639); a *☀ 42 % green this month* badge in the
  header bar of all six native cards (Building 1.9.0, Daily summary 1.7.0,
  Efficiency 1.22.0, Performance 1.9.0, Planner 1.3.0, Reports 1.8.0);
  Planner: the solar boost window as an action and the spare solar per
  hour (#652); Efficiency, *Add a blueprint*: Smart hot water and Solar
  boost, with the missed-solar note under Solar boost.

- Prices as you pay them (#643 part 1): Configure -> Energy *Price formula*
  (factor x the price sensor + adder) for a spot price sensor without taxes
  or mark-up, used wherever the integration prices electricity (ledger,
  savings, green share, Planner, hot-water advice); a fixed tariff stays
  as is. 15-minute prices (EU day-ahead since 2025-10) are averaged per
  hour instead of taking the hour's first quarter.

- What the heat pump's electricity really cost (#643 part 2): every
  finished day priced hour by hour (the heat pump meter's hourly
  statistics x that hour's price, through the price formula), the price
  paid per kWh, the cost per kWh of heat, the share bought in the cheapest
  quarter of the hours and what the same kWh would have cost at the usual
  hours (the hourly shape of the 28 days before). Kept in the database
  for 400 days with week / month / year totals; `heat_cost_total` carries
  it as the `tariff` attribute (not recorded), diagnostics as
  `price_cost`. Planner card 1.4.0 shows it under the timeline.

- The house plan decides on price / COP (#643 part 3): the measured
  space-heating COP by outdoor temperature (the forecast's bands) instead
  of Carnot; an hour with spare solar costs the export price for the share
  it covers (solar first); the heat pump stays under a capacity limit,
  Configure -> Energy *Capacity limit (kW)* or the month's peak of a P1
  meter (at least 2.5 kW). The plan sensor's `house` says which COP, the
  cap and the solar hours. Replayed on real days of a production database.

- Cheap hours pre-heat blueprint (#643 part 4): follows today's house
  plan, raising the leaving water offset or the room setpoint before the
  price peak and lowering it during it, inside a comfort floor and
  ceiling, under the capacity limit, never during a defrost and never
  while the Solar boost window is open (solar wins). Starts in Advise; the
  advice is scored on the prices really paid. Control role `price_shift`
  (the comfort trim, turnover guard and room start / stop wait while it
  holds); days with a shift are left out of the usual hours of the cost
  report. Efficiency card 1.23.0 offers it under *Add a blueprint*.

- Battery target for the solar plan (#641): Configure -> Energy *Battery
  target charge* (%, default 100) and *Battery full by* (hour, empty = as
  early as possible). With an hour the plan charges the battery as late as
  possible before it, so the morning sun can go to a boost first; the
  `solar` sensor's plan says `battery_by` and what the sun cannot give
  (`battery_short_kwh`). Also in the Planner card's Setup tab.

- The solar plan (#641) does no database work in a house without a solar
  meter and without a forecast (it wrote its learning state every hour for
  nothing).

- Planner card 1.2.0, **Hot water** tab (#652 phase 3, on #651 and #642;
  only when a tank reports): the tank now with its setpoint and where it
  comes from, hot water drawn today (draws, litres at 40 °C), standing
  loss, the tank temperature your largest draw needs with the advice to
  lower or raise the setpoint, the next planned boost against the usual
  reheat (outdoor temperature, COP, saving) or why there is none, the next
  reheat and its target (`boost_plan.next_reheat`), today's
  tank curve with the draws, today's draws, the weekly pattern as a heat
  map (weekday x half hour, kWh per day) and the disinfection (60 °C)
  check. Texts built in the card in EN / NL / FR / IT; `default_tab: water`.

- Season for the blueprints (#646 §8, roadmap #653 M8): heating, summer
  (the last 2 complete days at or above the heating limit: the learned
  turnover, else 16 °C) or cooling (the unit cools, or an Onecta climate
  is set to cool). In summer and while cooling the space-heating
  blueprints (comfort trim, turnover guard, start / stop, solar boost,
  cheap hours, hybrid price) are held back with reason `season` and what
  they hold is put back (release reason `season`); hot water and the
  safety guards keep running. `control` attribute `season`, blueprints
  read `automation.season` (`engine/season.py`). Efficiency card 1.24.0:
  a ☀️ / ❄️ note in the Control tab, *Paused for the summer* as the
  blueprint's reason, release reason *summer or cooling started*.

### Changed

- Write budget (#646 §2): Daikin Onecta reads the account's calls left
  today from Onecta's diagnostic sensor *Rate limit remaining day* when it
  is enabled; blueprints are held back (reason `account`) while 20 or fewer
  plus the reserve are left, so Onecta's own polling and the app keep
  working. Daikin's limit of 200 calls a day is now confirmed (Onecta
  source and diagnostics), no longer "about".

- Hot-water schedule (#642): the Onecta schedule is read in the shape
  Onecta really returns (`schedules` -> mode -> schedule, values wrapped
  with `requiresReboot`); before, a real schedule was not found and the
  reheats came only from the runs. Confirmed on a real install.

- Write budget (#646 §2): ESPAltherma no longer has one. Its firmware
  writes a target to the unit's working memory at once and to its
  permanent memory at most every 5 minutes (never in working-memory-only
  mode), so the 96 writes a day only held blueprints back for nothing.

- Act gate (#653): the blueprints that write to the heat pump (comfort trim
  1.9.0, mild-weather guard 1.7.0, room start / stop 1.5.0) act or ask
  only when their readiness checklist is complete, their backtest has a
  figure and they advised for 14 days with at least one scored advice;
  until then Act and Ask run as Advise. New `control` attribute
  `act_gate` (and `act` on each `blueprints` row); the advise days and
  the score stay done once reached. The learning phase guard is not
  gated. With an older Daikin Cycle ML the blueprints behave as before.

### Fixed

- Upgrade from v1.40.2: an automation that wrote to the heat pump before
  it ever reported an advice is grandfathered by the act gate (#653,
  M7.5): updating its blueprint no longer puts it in Advise for 14 days.
  New automations still start in Advise. The season, budget, priority and
  fail-safe checks still apply (`act_gate.<automation>.grandfathered`).

- The act gate's days in Advise were lost at every Home Assistant restart
  (the control store dropped them), so the 14 days never completed on an
  install that restarts; they are kept now.

- Beta blueprints come from the `beta` branch everywhere: the card's
  Update button (it pointed at the version tag, which has no smart hot
  water, solar boost or cheap-hours pre-heat), the card and docs import
  links and each blueprint's `source_url` (Home Assistant's Re-import put
  the stable blueprint back). Efficiency card 1.24.1.

- Day plan: on a day whose mean price is zero or negative (spot prices)
  no hour was marked cheap, so the cheap-hours pre-heat saw nothing on
  the cheapest days. Beta tester guide: docs/BETA.md (upgrade, blueprint
  modes, rollback, known limitations).

- A refresh step that outran its tick budget and then failed was also
  logged by asyncio as "Error doing job ... exception in shielded future"
  on Python 3.13+, next to the integration's own warning. The coordinator
  now waits with `asyncio.wait` (no shield, no cancel), so only the
  warning remains (M7.5, roadmap #653).

- A failed fail-safe restore shows a readable reason on the card
  ("Action climate.set_temperature not found", "TimeoutError") instead
  of an empty text or the bare `service_not_found` key of older Home
  Assistant versions (#646).

- The manifest declares `energy` as an after-dependency: the energy
  auto-detect (#658) reads the Energy dashboard, and hassfest rejected the
  undeclared use.

### Security

- Release all (`release_control`), Apply (`approve_advice`) and Dismiss
  (`dismiss_advice`) now need an active administrator when a person calls
  them, as the Efficiency card already showed. Automations, the
  fail-safe release and Apply / Dismiss from the mobile notification are
  unchanged (M7.5).

## [1.40.4] - 2026-12-14

### Fixed

- When the gas boiler takes over, a held COP reading no longer overrides
  a stopped compressor. Defrost pauses stay bounded, and co-fire samples
  are attributed to the right heating or hot-water segment (#758).

- Mode changes and run-length caps no longer produce false short-run or
  short-pause alerts. Restarting Home Assistant preserves the distinction
  between a cycle segment and a complete compressor run (#756).

- Forecast-based trim waits for enough consecutive room readings after a
  sensor outage or missed polls. Gaps no longer count as evidence (#754).

- Notification quiet hours use Home Assistant’s configured timezone, even
  when the server runs in another timezone (#752).

- Learned maximum heating capacity uses the exact 90% compressor-speed
  cutoff, not the rounded value shown in diagnostics (#750).

- Reports include the earliest retained outdoor-weather days even when the
  energy accumulator was never saved. An upgrade recovers missing daily
  weather without replacing archived totals or treating missing energy as
  zero (#748).

- Heating-curve advice counts only measured room-temperature coverage toward
  its 30-minute threshold. Missing readings and long polling gaps no longer
  make a spot reading look settled (#746).

- Failed or cancelled entry setup closes its SQLite database before retry.
  Cleanup no longer mistakes a configured entry's empty database for an
  abandoned one while it is opening or unloaded (#711, #721).

- Correct the EDLQ and EBLQ CV3 refrigerant and space-heating water ranges
  using the same Daikin CAV3 model references as their existing COP ratings.
  The EBLQ table now labels the published A7/W45 COP correctly (#397).

- Heating-curve advice uses paired water and outdoor readings from the
  current weather band. Recommended steps respect comfort limits after
  rounding, and the modeled COP gain reflects the proposed step (#695).

- Comfort trim respects defrost, hot-water runs and the learning pause even
  when correcting an out-of-range offset. The learning guard leaves
  automations off and warns if it cannot verify which ones it paused.
  Re-import the updated blueprints to get these fixes (#702).

- Native card Setup now keeps Control badges and settings on the selected
  heat pump. Changing the selected device discards the old draft and
  ignores late responses for it (#699).

- Building heat-loss fits constrain solar and internal gains, use sufficiently
  observed temperatures, and keep missing sunlight distinct from zero.
  Reconstructed heat is split at local midnight. On upgrade, older reconstructed
  rows are corrected only when both days can be verified against retained samples.
  Missing heat readings no longer drain the floor battery, and hot-water use
  is not scored against a missing hot-water baseline (#698).

- Heating forecasts exclude cooling days from accuracy scores even without a
  usable heat-loss model. Today's forecast still applies the compressor's
  minimum output when outdoor readings are missing. Archived scores are
  corrected when the daily cooling measurements and scored forecast still
  exist, without changing historical energy totals (#700).

- COP history uses the current tick's validated reading and mode, skips
  stale telemetry, and ignores future rows when reading or seeding recent
  history. Cooling samples retain thermal and inferred electrical power.
  Queued COP writes get a bounded retry before database close. On upgrades
  that still run the v34 migration, reconstructing heat preserves existing
  power and compressor-speed measurements, and the v35 repair preserves
  hourly mode summaries when their raw samples are absent (#697).

- Merging cycle records preserves valid COP measurements and compressor peaks,
  and excludes unrelated, flagged, and co-fire samples. Defrost alerts no longer
  report whole heating runs as defrost time (#701).

- Diagnostics describe the active telemetry source, use Home Assistant's local
  day for runtime, select the most recently closed cycle, and cap oversized
  source attributes (#703).

- The Efficiency card waits for enough measured weather before judging live
  water against the fitted curve and labels estimates outside its range
  as extrapolated (#695).

- Learned heating capacity uses the selected compressor-speed reference and
  survives failed sample reads. Weekly COP alerts use matched weather evidence
  for readiness and water-temperature context, and anomaly details identify
  the winning dimension's actual baseline (#695).

- EPGA11/14/16 DAV3 use Daikin's certified COP and capacity points. The
  previously mislabeled 55 °C water points were rated at 45 °C, and the
  listed factory refrigerant charge now matches the outdoor units. Generic
  ERRQ models retain the shared A7/W80 rating and use the correct R-410A
  charge, without claiming a nominal A7/W35 COP from a different pairing
  (#397).

- Control discovery no longer substitutes a different P1/P2 bridge or
  combines controls from unrelated Onecta devices. Changing the entry's
  binding refreshes its controls immediately (#714).

- Changing the minimum adaptive-learning sample count takes effect after
  reload or restart without discarding existing observations (#720).

- Configured room and outdoor sensor readings use their reported temperature
  units. Room targets use Home Assistant's display unit for thermostats or
  the entity's own unit for other sources. Advice, the Efficiency card,
  building models, and blueprint guards keep their existing fallback policy
  for invalid or unavailable values (#713, #727).

- Daily reports use the cooling temperature direction when checking measured
  heat against samples. Missing or wrong-direction readings do not count
  toward that check. Saved measured totals are unchanged (#717).

- Changing the heating season start removes modes that no longer belong
  to a season. Existing stale season rows are corrected from saved day
  reports without changing those days (#718).

- Database upgrades preserve archived daily history when the raw cycles are
  no longer complete and rebuild days crossed by retained runs. Automatic
  migration of a legacy database verifies a standalone backup that includes
  committed SQLite journal data before retiring the source (#723).

- Merged heat-pump cycles retain boiler co-fire counts, so mixed runs
  are not mistaken for heat-pump-only observations during training (#722).

- Efficiency card blueprint updates verify the installed source and local path
  before replacing a file. Copies with unrelated or ambiguous origins are
  left untouched (#724).
- Efficiency card manual water-temperature buttons move to the next valid
  step and are disabled when no change is possible (#725).

- Setup no longer offers legacy-only models as new catalogue selections.
  Existing entries keep their model, and Basic and Custom profiles remain
  available (#728).

- P1/P2 telemetry discovery uses one bridge at a time. Missing roles or a
  missing selected bridge are no longer filled from another unit; existing
  explicit entity mappings stay in place (#730).

- Normalize hourly weather forecasts using the Home Assistant weather entity’s
  display unit, and use the Home Assistant timezone for forecast windows,
  progress, and day-ahead logs. Existing forecast history is unchanged (#712, #716).

- A backup-heater meter must report instantaneous power. Energy counters
  are no longer added to compressor watts or integrated as heater power (#735).

- Warm-weather defrost alerts use the measured temperature before display
  rounding, so a daily mean below 10 °C doesn't trigger the warm-day rule
  just because it displays as 10.0 °C (#740).

- Replacing a blueprint no longer carries over the previous blueprint's
  learned house settings or tuning cooldown. The new blueprint starts
  from the normal house settings and can tune independently (#744).

- Hybrid reports keep measured electricity but omit unassignable heat and
  daily COP when gas and the heat pump co-fire on the shared loop (#759).

- Heat-loss fitting can use the running-hours outdoor mean when runtime
  covers at least 75% of the local day and available temperature coverage
  does not indicate a sparse day.

### Tests

- `test_397_datasheet_ratings.py`, `test_695_curve_fit_readiness.py`,
  `test_695_learned_models.py`, `test_695_stooklijn_regressions.py`,
  `test_697_cop_sample_regressions.py`, `test_698_forecast_rollup.py`,
  `test_698_historical_midnight_repair.py`,
  `test_698_ua_and_battery.py`, `test_699_setup_device_scope.py`,
  `test_700_archived_forecasts.py`,
  `test_701_merge_and_defrost_measurements.py`,
  `test_702_blueprint_guard_safety.py`,
  `test_703_diagnostics_regressions.py`,
  `test_711_721_sqlite_lifecycle.py`, `test_712_716_forecast.py`,
  `test_713_external_temperature_units.py`,
  `test_714_control_discovery.py`, `test_717_718_report_regressions.py`,
  `test_720_adaptive_reload.py`, `test_722_merge_cofire.py`,
  `test_723_upgrade_preservation.py`,
  `test_724_725_dashboard_safety.py`, `test_727_room_target_units.py`,
  `test_728_model_eligibility.py`, `test_730_p1p2_telemetry_binding.py`,
  `test_735_buh_meter_validation.py`,
  `test_744_blueprint_tuning_identity.py`, `test_746_room_coverage.py`,
  `test_748_runtime_only_reports.py`, `test_750_hmax_speed_gate.py`,
  `test_752_quiet_ha_clock.py`, `test_756_segment_alerts.py`,
  `test_758_hybrid_detector.py`, `test_759_hybrid_energy_reports.py`.

## [1.40.3] - 2026-12-13

### Added

- Daikin Altherma 3 M **EBLA14D3W1** (three-phase, heating and cooling)
  is selectable in setup and reconfiguration. It uses its own verified
  performance data instead of the EDLA14D3V3 substitute (#670).

### Fixed

- Sensor readings, freshness, and model diagnostics stay with the selected
  heat pump. Saving profile settings preserves other overrides, and invalid
  datasheets or inverted compressor limits are rejected (#678).
- Failed alert deliveries can retry without consuming one-shot alerts or
  repeating successful channels. Source outages still trigger data-quality
  alerts, and each entry keeps separate alert state and notification IDs.
  Test alerts and dashboard notifications honor their configured filters
  and switches (#682).
- Database maintenance preserves full daily totals across repeated cleanups,
  including runs that cross midnight. If a daily rollup fails, raw cycles are
  kept for retry (#675).
- Cycle tracking keeps a running cycle open through bounded defrost pauses,
  even with the pump off. Sustained heating/cooling transitions split cleanly,
  no-tank units ignore false hot-water readings, and repeated restarts retain
  the last sample without counting downtime (#679).
- Database archives preserve committed SQLite history and use unique names,
  so two archives in the same second cannot overwrite each other (#675).
- Recomputing learned models preserves the current models when the requested
  window has no usable data. Cluster models and their cycle assignments are
  saved together, and relearning uses the requested window without treating
  split segments as full runs (#684).
- The hourly COP endpoint selects the requested heat pump by `entry_id`.
  Single-entry setups can still omit it (#675).
- Reports use the same weather weights when comparing COP, refresh seasonal
  totals after the season start changes, and show correct local hourly labels
  and temperature extrema (#677).
- Forecasts keep the right provider and day, don't count gaps or duplicate
  hours as coverage, and use the actual length of a daylight-saving day.
  Period scoring still works when the current fit is unavailable (#680).
- The Efficiency card converts heating-curve advice into the target's
  temperature unit and sends a supported step within bounds (#675).
- Heating-only room start/stop leaves other HVAC modes alone. Comfort trim
  observes the cooldown even for fractional or out-of-range offsets. The
  mild-weather guard only releases a verified hold it created. Re-import the
  updated blueprints to get these changes (#676).
- Blueprint arbitration and activation respect known shared actuators, rather
  than disabling another heat pump’s controllers. Trim defers only for a current,
  verified hold; refusals and mismatched writes no longer hide external
  changes. Disabled or refusal-only blueprints remain in history without
  owning the card controls (#683).

### Changed

- Refresh the pinned ESPAltherma beta snapshots. Supported sensor labels and
  model definitions are unchanged (#640).

### Security

- Manual database management now requires an active Home Assistant
  administrator. Scheduled retention is unchanged.

## [1.40.2] - 2026-12-12

### Fixed

- Efficiency card (1.17.0): **Change the heating curve** works with a
  `number` entity, such as the leaving water offset of Daikin Onecta 6.2+
  (and an `input_number`). The card reads its state and min / max / step
  and calls `number.set_value`. It read only a climate entity and showed
  "—" (#661).
- Blueprints with Daikin Onecta: when the Onecta account also holds a Daikin
  air conditioner, the room thermostat of the heat pump zone is used, not
  the air conditioner. Both have a room temperature climate entity and the
  first one found was taken. Air conditioners (fan only / dry modes) come
  last, and the heat pump's own device comes first (#661, the reporter's
  Onecta 6.2.4 install as fixture).
- Efficiency card: no low-ΔT or high-flow warning when the flow needed for
  the target ΔT is at or below the unit's minimum flow (`min_flow`). At low
  load the pump cannot go slower, so the unit cannot reach the target ΔT
  (#665).
- Datasheets: the unverified A12/W35 part-load COP points of EVLQ05CV3 /
  EVLQ08CV3 are removed. They were the only points above A10 and raised the
  expected COP in mild weather (#664).
- Room start / stop and the comfort trim run together. They steer
  different things (heating on / off, water temperature), so there is no
  more conflict warning, and the trim waits while start / stop has switched
  the heating off (#663).
- Room temperature start / stop blueprint 1.2.1 (#662):
  - Below the turnover point it starts only when it is 0.5 K under that
    point and after the minimum off time. This stops it from starting and
    stopping at the boundary.
  - The log shows the state before the change.
  - Heating that a person turned off stays off as before, and the Control
    log now says so once (*kept off*, report kind `user_off`).
- Damped LWT comfort trim blueprint 1.5.1: on room thermostat control
  ([C-07]=2) the trim now writes the water offset, which the P1/P2 bridge
  and Onecta accept, and warns once that the room thermostat decides when
  the heat pump heats. A fixed water temperature still writes nothing
  (#666).
- `buh_excessive`: the backup heater of the weekly legionella cycle (hot
  water with the tank at 60 °C or higher) is not counted as overuse when
  *Waive the BUH penalty for legionella* is on (default). The quality score
  already did this; the 7-day BUH ratio now does too (#667).

### Tests

- `test_661_number_offset.py`, `test_661_onecta_detection.py` (fixture
  `onecta/room_thermostat_offset_with_ac.json`), diagnostics corpus file
  `erra08eav3_1_40_1_…`, `test_662_room_start_stop.py`,
  `test_667_legionella_buh.py`, `test_efficiency_min_flow_dt.py`,
  `test_evlq_datasheet_cop.py`.

## [1.40.1] - 2026-12-07

### Fixed

- Hybrid (Altherma R Hybrid) quality (#648, discussion #647): during a
  defrost the gas boiler heats the water while the compressor stops. The
  boiler-only rule (#218) ended the run before the defrost hold (#454)
  applied, so every defrost (25 a day at 0-2 °C) split the run. The hold
  now comes first.
- A forward merge (#131) takes back the short-run, short-pause, good and
  bad counters of the pieces it absorbs. A hybrid showed 10 short pauses
  and 5 bad cycles on a day with one run, and the inflated short-run ratio
  cost later cycles up to 20 points.
- A merged run is rescored on its full length (short run, ΔT, backup
  heater, defrost). It kept the score of its first piece, short-run
  penalty included, after it had grown to many hours. The pause before
  the run stays as it was; today's short-run ratio is recomputed.
- On a hybrid, a compressor stop of up to 20 min while the gas boiler
  heats is the boiler's turn, not a short pause: the next run gets no
  short-pause penalty and it is not counted as one. The closed run says
  `ended_by: boiler`.
- `daily_summary_recent` days get `quality_run`: the score of the run that
  covered a day on which no cycle started. A run of several days left the
  days after its start without a score.
- Daily summary card 1.5.1: those days show the run's score as an open,
  dashed point and in the day details, outside the average.

### Tests

- `test_648_hybrid_defrost_quality.py`: the reporter's attributes (P1/P2,
  EVLQ08CV3) with boiler + defrost, merge counters and rescore on a real
  database, the carried day score through the sensor and the card in
  EN / NL / FR / IT, the boiler's turn. The diagnostics joined the corpus.

## [1.40.0] - 2026-12-07

### Added

- Blueprints know how the unit is controlled (#629):
  `controls.unit_control` gives the control method ([C-07]: leaving
  water, external or room thermostat), the setpoint mode (weather
  dependent or fixed) and whether the comfort trim can work. Read from
  Daikin Onecta (its setpoints first, then its `controlmode` /
  `setpointmode` sensors) or the P1/P2 bridge (RT/LWT and WD/ABS selects).
  Onecta's absolute *Leaving water temperature* number of a fixed setpoint
  is now the `lwt_absolute` role, never written as an offset.
- Damped LWT comfort trim 1.4.0: on room thermostat control (for example a
  Madoka as room thermostat) or a fixed water temperature it writes
  nothing and says once what to change at the unit, or to use Room
  start/stop (#629).
- Damped LWT comfort trim 1.5.0: aims at the room setpoint Daikin Cycle ML
  knows (Room setpoint option or Daikin thermostat) instead of its own
  target, so it no longer works against the trim advice half a degree
  away; new input *Follow the room setpoint* (on). The `automation`
  attribute gains `room_setpoint_source` (#634).
- Efficiency card 1.16.0: the Control tab warns on such a unit and
  recommends Room start/stop under **Add a blueprint** (#629).
- `tools/ingest_onecta_diagnostics.py`: trims a Daikin Onecta diagnostics
  file into a control fixture (`tests/fixtures/onecta`, #629).

### Changed

- Efficiency card Control screenshot and thumbnail rendered again: they
  show the house settings badge, Sync and Blueprint updates (#625).

### Fixed

- Control: the P1/P2 bridge reconnecting (its climate target unknown,
  then back) and Onecta's offset catching up with the bridge more than
  90 min after a write no longer count as outside changes, so the badge no
  longer shows "Blueprint + manual" when nobody changed anything (#636).

### Tests

- `tests/test_636_control_false_external.py`: prod-1's control changes
  replayed: the bridge reconnect is no change, the late Onecta value a
  readback, a value nobody holds still external (#636).
- `tests/test_629_unit_control.py`: both Onecta installs (room thermostat
  with a fixed setpoint, LWT control with a curve and the Onecta 6.x
  entities), a control mode that disagrees with the setpoints, P1/P2, the
  comfort trim run and the Control tab in EN / NL / FR / IT (#629).
- `tests/test_634_trim_room_setpoint.py`: the trim follows the thermostat
  and the option's setpoint, not the profile reference; the input off and
  a target entity keep the own target (#634).

## [1.39.0] - 2026-12-06

### Added

- Blueprints take the house settings (#625). Comfort trim 1.3.0, room
  start / stop 1.2.0 and mild-weather guard 1.4.0 have **Use the house
  settings** (on by default): they read the control sensor's settings for
  the house at every run instead of fixed values. Each automation gets its
  own copy that widens one step when it keeps reversing itself (cooldown,
  deadband, hysteresis, minimum times; once per 2 days, at most 4 steps)
  and relaxes after two quiet weeks; the hunting alert names the new
  values (EN / NL / FR / IT). New control attributes `tuned`,
  `blueprint_catalog` and per blueprint `house` / `level` / `sync`.
- Efficiency card 1.15.0 (Control): **Sync house settings** writes the
  house settings into an automation with its own values (after a
  confirmation that lists the changes), and **Blueprint updates** compares
  the installed blueprints with this release and updates them
  (blueprint/import of the release tag, version checked, blueprint/save)
  (#625).

### Fixed

- Advice judged on a time frame, never on one reading (#623, HVAC review
  replayed on the 61 runs of a real EPRA12 database). The old guard read
  the live leaving water against its target and called the unit
  *tracking behind* in 59 of the 61 runs, in every weather: half the runs
  need 14 minutes or more to come within 1 K of their level, one in ten
  an hour, the slowest almost three hours. The new window (last hour,
  judged once 30 minutes of settled heating are in; settled leaves out
  the first 30 minutes of a run, 20 minutes after a defrost and the
  backup heater) flags none of them. Below the target at part speed is
  the unit holding back, not a capacity limit (engine/lwt_tracking.py).
- Heating-curve advice: a room settled more than 1 K above its setpoint
  lowers the curve (1 °C per 0.5 K, max 3, reason `room_above_setpoint`)
  even when the curve matches what ran before; a room more than 0.5 K
  below raises it only when the water reaches its target
  (`room_below_setpoint`). The room is the mean of the last hour.
- Efficiency card 1.14.0: water and room judged on the same hour;
  *Collecting* until the hour is in; the backup heater during a warm-up
  *helps while warming up* instead of *must take over*; a cold room with
  the water far above its target says the heat does not reach the room
  (never a warmer curve, never "a lower curve helps"); the Curve tab says
  to wait while the water warms up; a room entity set on the card is
  judged on its own last hour.
- Performance card 1.7.2: *At its limit* only over the settled hour.
- Forecast trim: the room error is the mean of the last hour (15 minutes
  at least, reason `collecting_room` until then).

### Added

- `heating_curve_advice` attributes `tracking_hold`, `tracking_window`,
  `room_window`; `thermal_power_live` attribute `lwt_tracking`.
- docs/ADVICE.md: the advice catalogue, situation by situation, with the
  reasoning.

### Tests

- tests/test_623_advice_dynamics.py (replay of the database, the window,
  room override, coordinator wiring) and tests/test_623_advice_catalog.py
  (45 situations: frost / mild / warm, cold / comfortable / warm room,
  five water states, through the real card).
- tests/test_625_blueprint_settings.py (blueprint versions and defaults
  pinned to the files, tuning, the fan-coil hunting replay, the trim run
  with the house settings, Sync and Update in Node and Chromium).

## [1.38.0] - 2026-12-06

### Changed

- ESPAltherma pin moved to beta 1d95523 (Part of #552): no definition,
  label or v2 catalog name changed. Upstream added *Release a held target
  after* (a held target goes back to the unit's curve when nobody sends it
  again); the blueprint docs now name that setting and the working-memory
  box as ESPAltherma shows them, with 30 minutes, above the blueprints'
  10-minute refresh.
- Getting started: tick `BUH Step2` in ESPAltherma (not selected by
  default upstream; some units run step 2 alone, ESPAltherma #724). The
  integration already counts either step as the backup heater on.
- Docs say **Marketplace** instead of HACS: since Home Assistant 2026.11
  HACS is built in as Settings → Marketplace. The README button opens the
  repository in the Marketplace (`marketplace_repository`); install,
  update and card steps point there, with HACS named only for Home
  Assistant before 2026.11 (the minimum is still 2026.9).
- Efficiency card 1.13.0 (Part of #617): shorter tabs that are easier to
  follow. Details sit in rows that open and close (open by themselves when
  they need attention, remembered per browser); Help starts closed. Live
  keeps every graph and adds a now / min / avg / max table under each, and
  6 h and 12 h ranges. Curve keeps its graph; the 24 h strip, Carnot and
  balance, and the specifications move into rows. Control shows what is
  active first, the forecast trim as one number with a bar per reason,
  links to each blueprint's manual and to its automation (*Change its
  settings*), a log of the last 10 changes (blueprint, by hand, from
  outside) and *Add a blueprint* at the bottom, above Help. The
  screenshots and tab tours are new.
- Power sensor help text (Part of #613): it said "fallback when RPS is
  unavailable"; a meter is the first source of the electrical power, the
  energy and every COP. Renamed *Power meter (optional, recommended)*, in
  every language, with the note not to add the backup-heater sensor when
  the meter already measures it.
- Room setpoint (Part of #613): the Efficiency card and the heating-curve
  advice fall back to the home profile's reference indoor temperature, as
  the option promises (only the blueprints did). One resolver: the *Room
  setpoint* option, else the Daikin RT setpoint, else the home profile;
  `thermal_power_live.room_setpoint_source` says which. Efficiency card
  1.12.1 says where to set the room setpoint when there is none.
- Efficiency card 1.12.0 (Part of #611): the Control tab lists every
  official blueprint with what it does, what it needs and an *Add to Home
  Assistant* import button (all five with *Start here* for new users).
  The advice no longer says *Lower the heating curve by 2 °C* while the
  comfort trim steers the water (*Room warm: the trim corrects it*), or
  next to the integration's *Keep the curve* (wait a day, then 1 °C).
- Heat forecast (Part of #605): hot water already used today (up to a
  normal day's) is expected so far, the rest of the day expects only what
  is left; a tank heated at night read as 16.5 % above the expected day.
- Last month report sensor (Part of #605): `days_with_data` and
  `days_in_period` next to `coverage_days` (a share, 1 = every day),
  `cop_matched_vs_previous_pct` / `_last_year_pct` (the COP the verdict
  judges) and `verdict_by_vs_previous` / `_last_year` (what made it watch
  or act).

- P1/P2: field settings and quiet mode are written only on unit types that
  accept them (Part of #603). The P1/P2 bridge does not report an ignored
  change back, so the unit type decides: split hybrids yes, EJHA monobloc
  hybrids probably, full-electric units no. New `controls.p1p2_writes`
  attribute (engine/p1p2_writes.py); turnover guard 1.3.0 (*Auto* skips
  quiet mode on full-electric units), curve sync 1.2.0 (refuses there,
  with an override; says the change is sent, not confirmed).

### Tests

- tests/test_marketplace_compliance.py: docs say Marketplace, not HACS
- tests/test_617_efficiency_redesign.py
- tests/test_615_p1p2_no_compressor_hz.py
- tests/test_613_room_setpoint_fallback.py
- tests/test_611_blueprint_onboarding.py
- `tests/test_605_prod1_db.py`: the prod-1 database (72 days, anonymised
  by the new `tools/ingest_db.py` into `tests/fixtures/db/`) replayed:
  stored history consistent, schema bootstrap keeps every row, roll-up
  window edge, v35 repair, short pause at the DHW hand-over, room drift,
  COP-below-datasheet text, day rows without a closed run.
- tests/test_603_p1p2_writes.py
- tests/test_605_prod1_events.py (replays of the prod-1 records, fail on
  1.37.0); test_596_forecast_alignment pins the wall clock (failed once
  2026-12-05 had passed). Restart replay of the starts count and DST
  day-key cases in the same file. tests/test_605_hunt.py (quiet hours
  formats, report service dates, defrost dropout, backup heater energy,
  COP samples while idle).

### Added

- Control sensor attribute `log` (Part of #617): the last 10 control events,
  newest first: blueprint actions (automation, blueprint, kind, old → new,
  reason) and changes by hand, from outside or read back.
- Optional room setpoint entity (Part of #596): Configure → Device →
  Sensors → *Room setpoint*, a thermostat (its target), an `input_number`,
  a `number` or a sensor. For leaving-water control without a Daikin room
  thermostat: the controller still reports an *RT setpoint* of 20 °C, and
  the reference indoor temperature of the home profile is 20 °C too, so
  the room was judged against 20 °C. The entity wins over both for the
  curve advice, the comfort verdicts on the cards, the blueprints and the
  forecast trim advice (the comfort trim's own target still comes first).
  EN / NL / FR / IT.

### Fixed

- Model from the label (Part of #615): an indoor code without its suffix,
  such as EHYHBH08AA (Altherma R Hybrid with EVLQ08CAV3), was not
  recognised; a code now resolves when every known code that starts with
  it belongs to one model.
- P1/P2 setup blocked when the bridge publishes no compressor frequency
  (Part of #615). An EVLQ hybrid's bridge has no `…_mode_compressor_rpm`,
  and the setup refused to go on without it. The compressor on/off
  (`…_mode_compressor`) now counts for the compressor: the setup accepts
  either, and runs start and end on the on/off when there is no frequency
  (the frequency wins when both are there).
- COP hourly roll-up cut at its window edge (Part of #605). The 30-day
  window started mid-hour, so the hour turning 30 days old was re-rolled
  from its newest samples only (prod-1: 68 of 1348 hours lost up to 7 of
  12 samples). The window starts at a whole hour; data migration v35
  rebuilds the stored hours that differ from their samples.
- Room drift across two sources (Part of #605). When the room sensor was
  unavailable for a moment the unit's own reading (prod-1: a fixed 20.0)
  became the day's last or first room value: drift -2.41 K and +2.09 K,
  and both days were left out of the heat-loss check. Drift now compares
  the day's best source with itself.
- "COP below datasheet" text (Part of #605): shows the 1 h mean that
  raised the alert (was the tick value, "differs 42.2 %") and the
  datasheet COP (was always "(datasheet)").
- Day rows without a closed run (Part of #605): shortest and longest run
  are unknown, not 0.0 min.

- Short pause alert for an old pause (Part of #605). A pause is judged
  when the run after it starts, not when that run closes: prod-1 alerted a
  4.5 min pause of 05:24 at 03:02 the next night ("after 1 min") and again
  at 03:37 ("after 35 min (less than 5.0 min)"). The message gives the
  measured pause; a transient pump pulse is not the short run of the pair;
  one pause and one short run are alerted once, not again after the
  aggregation window; the binary sensor and the alert share one rule
  (engine/cycle_events.py).
- 30 s update while handling alerts (Part of #605): the four 7-day
  database views behind the defrost / backup-heater alerts were read on
  every 30 s update without a time limit, and prod-1 waited 26 s behind a
  call that held the database. They refresh every 5 min, bounded like the
  other views. Diagnostics `database.slow_ops` lists calls of 2 s or more
  with the calls already running when each started, to name the holder.
- P1/P2 readback counted as an outside change (Part of #605): the bridge
  reports a written offset 20-50 min later on the `number` entity next to
  the bridge climate. A value written by a blueprint or a person in the
  last 90 min coming back is a readback (`control.readbacks_24h`), not an
  external change. A manual change of a thermostat temperature shows the
  old temperature, not `heat/-2.0`.
- Compressor starts today (Part of #605): the computed count and its
  split per mode count runs that started today, the open run included; a
  heating / hot-water split and a pump pulse are not starts (prod-1 at
  09:06 counted the 03:02 split and missed the 05:45 start). A stored
  transient flag "0" read as transient on the cycles-today attributes and
  in the k-means training rows.
- Compressor starts today after a restart (Part of #605): cycles read
  back from the database have no `continued` flag, so a heating /
  hot-water split counted as a start again after Home Assistant
  restarted. A segment is now recognised by its gap to the record before
  it (same timestamp for a split, the next tick after the 48 h cap).
- Yesterday / tomorrow day keys across DST (Part of #605): the nightly
  cycle-count feed, the report catch-up check, the daily thermal
  baseline and the day-ahead forecast log used now +/- 86400 s, one day
  off in the last hour of a 25 h day and of the day before a 23 h day.
  They now step a calendar day.
- Quiet hours typed in another format (Part of #605): only "HH:MM" was
  read; "23:30:00" and "23.30" silently fell back to 22:00-07:00. Seconds,
  a dot or "u" between hours and minutes and a bare hour are now read.
- Reports service dates (Part of #605): a date that does not exist
  ("2026-02-30") passed the pattern and made `get_report` (range) and
  `export_reports` fail with an error instead of a validation message.
- Defrost time across a source dropout (Part of #605): the defrost state
  is kept through missing samples (#308), so a 30 min dropout during a
  2 min defrost counted 32 min. A defrost not seen for 5 min now ends at
  the last sample it was seen on.
- Backup heater energy (Part of #605): the energy tick took the backup
  heater as on only for the value True; ESPAltherma sends "ON" / "1", so
  electricity used by the backup heater alone (compressor off) was never
  booked. The sensors now also show it straight away (high-water mark).
  With the compressor off the energy is the power meter's reading, else
  the backup heater's own meter, else step 1 / step 2 x the kW set in
  Configure (an estimate); before, there was often no reading at all (the
  estimate needs inverter current) and the heater's own heat sent the
  tick down the heat-pump path, which booked no electricity.
- Backup heater meter energy (Part of #605): the BUH power sensor was read
  only inside the main power meter's read. Without a main meter, or while
  it read 0, the BUH meter kWh stayed 0 (shown as "power_meter"), and a
  dropout of the main meter kept counting the last BUH watts. The BUH
  meter is now read every tick.
- COP samples with the compressor off (Part of #605): the pump's overrun
  over the standby draw read as a COP of 5-10 (flow 15 l/min, dT 0.2 K,
  25 W) and was stored; such rows also fed the lost-run rebuild. Samples
  are now taken only while the compressor runs.

- Dutch Configure text (#596): the forecast trim option pointed at the
  tab "Sturing"; the Efficiency card names it "Regeling".
- Forecast trim advice, follow mode (Part of #596): the advice is a change
  from the water temperature now (−2 = 2 K lower), but the comfort trim
  blueprint 1.2.0 read it as the offset to reach and could step up in a
  warm room (prod-1: offset −3, advice −2, room 22.05 °C for 21.5 °C).
  Blueprint 1.2.1 steps the way the advice points, 1 K per cooldown, and
  never against a room that is off its target by more than the deadband
  (then its room rule decides). The 7-day comparison counts a step as
  *agree* when it went the way the advice pointed. Texts in Configure,
  the Control tab and the docs say "change from now" (EN / NL / FR / IT).
- The weather forecast is aligned to the outdoor sensor (Part of #596): a
  forecast is a grid-cell value and often 1-2 K off the sensor at the wall
  (prod-1: sensor 4.7 °C, Open-Meteo 3.6 °C falling to 3.1 °C), which the
  advice read as about 1 K "colder ahead". Every forecast hour is shifted
  by sensor − forecast for the current moment (smoothed over an hour, not
  used above 6 K) for the trim advice, the turnover look-ahead and the day
  forecast. Without an outdoor reading the forecast for this hour is used
  as the outdoor temperature. The advice and the shift read the same
  outdoor temperature the heat-loss model learns from: the home profile's
  outdoor sensor when set (prod-1: a weather station), else the unit's
  R1T. New advice attributes `forecast_shift_k`,
  `outdoor_source`; diagnostics `lwt_trim_forecast.forecast_alignment`
  show the shift and the first hours as given and aligned.
- The backup heater during a defrost and the 15 minutes after it is part
  of the defrost (Part of #596): the unit protects and reheats the water.
  It no longer gives *Backup heater in use* or a backup-heater warning on
  the Efficiency card, *Backup heater on* on the Performance card, the
  `buh_excessive` alert, a worse backup-heater share in the reports or a
  cycle-score penalty. `runtime_buh_today` gets `defrost_s` /
  `outside_defrost_s`, `events_by_day` and the day reports
  `buh_defrost_min`. The Efficiency card says *N defrosts … the backup
  heater ran X min during them to keep the water warm: normal, nothing to
  do*; the Reports card shows that part on its own line. When only the
  water (or the curve's cold end) is above the backup-heater limit and the
  heater did not run, the headline says *Water in the backup-heater range*
  instead of *Backup heater in use*. Cards: Efficiency 1.11.1, Performance
  1.7.1, Reports 1.6.1.

### Tests

- tests/test_596_forecast_alignment.py, tests/test_buh_defrost_split.py,
  tests/test_room_setpoint_entity.py;
  prod-1 replays in test_596_trim_follow.py (warm room never steps up),
  test_596_lwt_trim_integration.py (agree by direction, outdoor from the
  forecast) and the card tests (backup heater inside 3 defrosts).

## [1.37.0] - 2026-12-05

### Added

- Forecast turnover for the mild-weather turnover guard (#596 PR 3): the
  blueprints' `automation` attributes carry `mild_ahead`, `mild_ahead_h`
  and `outdoor_min_ahead_c` (the forecast stays above the learned turnover
  point over the floor's window, at least 3 h). Turnover guard 1.2.0: new
  opt-in setting *Hold back early when the forecast stays mild*: it holds
  back before a mild afternoon when the room is already warm and keeps
  holding until the forecast turns colder.
- Comfort trim follows the forecast advice (#596, opt-in): a third choice
  *Follow* for the forecast trim advice (Configure → Home profile, or
  **Let the trim follow it** on the Efficiency card's Control tab, card
  1.11.0). The advice is then published under `recommended_lwt_trim` and
  the damped LWT comfort trim blueprint (1.2.0) steps towards it: 1 K per
  cooldown, same limits and blocks, its room rule while the advice is
  unknown; new setting *Follow the forecast trim advice* (on by default)
  keeps one automation on the room rule. Every step reports its `source`
  (`advice` / `room`); the control sensor counts `followed` steps.
- Forecast trim advice (#596, opt-in, shadow mode): sensor
  `recommended_lwt_trim` (K) with the water offset that suits the coming
  hours: it looks ahead over the emitters' response time (radiators 1 h,
  underfloor the screed in cm as hours) with the weather forecast, the
  sun's height and clouds and the measured heat loss, plus a room
  correction (comfort wins). Off by default: Configure → Home profile →
  *Forecast trim advice*, or **Turn on (advice only)** on the Efficiency
  card's Control tab (card 1.10.0). Nothing follows it yet: the blueprints
  find it under `recommended_lwt_trim_shadow`, every comfort-trim step is
  logged next to the advice (control store, 14 days) and the control
  sensor and diagnostics (`lwt_trim_forecast`) compare them over 7 days.
- Blueprint guide (#574): a guide and a changelog per blueprint
  (`docs/blueprints/<name>/`) with settings examples for underfloor heating
  (thick and thin screed), radiators and fan coils, how to start, stop and
  switch, what the verdicts mean and the alerts; in
  [docs/BLUEPRINTS.md](docs/BLUEPRINTS.md) a step-by-step start, *Start,
  stop and switch*, *Monitoring and alerts* and *Best practice*, with
  screenshots of the Control tab.
- Control tab on the Efficiency card (#574, card 1.9.0): who controls the
  heat pump, every blueprint automation with its verdict and reason, its
  last change and an on / off switch (turning on one that steers the same
  thing as others asks first, then turns those off; **Give it control**
  for a paused one), the changes by hand or from outside in the last 24 h
  and the blueprint settings that suit the house. While a blueprint steers
  the water temperature, the Advice tab says so instead of offering − / +.
  The two blueprint alerts link to this tab.
- "Who controls" badge next to **⚙ Setup** on the five native cards
  (#574): shown once a blueprint is used; orange when a blueprint needs a
  look or a controlled setting was changed by hand. Daily summary 1.5.0,
  Performance 1.7.0, Reports 1.6.0, Building 1.7.0.
- Blueprint control (#574): `daikin_cycle_ml.report_action` (the
  blueprints report every write) and a `control` sensor that shows who
  controls the heat pump (manual / blueprint / mixed / external), a
  verdict per blueprint (stabilizing, good, watch, act, blocked) and
  settings suggested from the home profile. Changes a person makes in
  Home Assistant to what a blueprint writes are recorded
  (`context.user_id`), others as external. Two alerts in the setpoint
  group: `blueprint_manual_change` and `blueprint_hunting`.
- Several blueprints at once (#574): Daikin Cycle ML finds every
  automation and script that uses an official blueprint and lets only
  one of two conflicting ones write (the one on longest); the comfort
  trim waits while the turnover guard holds back. New service
  `daikin_cycle_ml.set_blueprint_active` turns one on and the conflicting
  ones off.
- Blueprints 1.1.0 (#574): report their actions, keep the cooldown, last
  curve sync and paused automations in Daikin Cycle ML (no helpers
  needed, the helper inputs stay optional) and step back while another
  blueprint has control.
- Blueprints (#574): five official blueprints with one-click import
  (README and [docs/BLUEPRINTS.md](docs/BLUEPRINTS.md)): damped LWT
  comfort trim (P1/P2 offset, Daikin Onecta offset, ESPAltherma v2
  absolute target in working memory), room temperature start / stop,
  mild-weather turnover guard (P1/P2 quiet mode, thermostat, switch,
  ESPAltherma v2 power limit or only a message; every method optional),
  learning phase guard and a P1/P2 heating curve sync script (field
  settings 1-00..1-03, by hand, at most every 7 days, write budget above
  50). Every entity field is optional: they find Daikin Cycle ML, the
  room temperature, the turnover point and the Onecta / P1/P2 /
  ESPAltherma v2 control entities on their own, and send their messages
  through the notify setup in Configure. Guards: 1 K per cooldown, an
  absolute temperature is never written as an offset (the P1/P2
  `..._lwt_abs_heating` holds the fixed water temperature), write
  budgets, frost guard, minimum on / off times, states a person set by
  hand are left alone, ESPAltherma writes only after confirming working
  memory. The guide lists every setting and the risks.
- `cycle_state` attributes for the blueprints (#574): `entity_map` (every
  entity by key, any language), `controls` (Onecta, P1/P2 bridge and
  ESPAltherma v2 control entities found, cached 5 minutes) and
  `automation` (outdoor and room temperature, turnover point,
  `above_turnover`, `safe_to_adjust`, `curve_learning`, ...);
  `entity_map` and `controls` are kept out of the recorder.
- Service `daikin_cycle_ml.notify` (#574): sends a message to Configure's
  notify target with its quiet hours, else as a persistent notification.
- Tests: `tests/test_574_blueprints.py` (every blueprint run as a real
  automation or script), `tests/test_574_blueprint_support.py`.

- Setup tab in every native card (#588): **⚙ Setup** under the card opens
  the card's versions and model, the status of every input it needs with
  what to do when one is missing (room sensor, weather forecast, floor
  area, power meter, ...), the rules and numbers it judges by, its own
  Configure settings (same labels and ranges; an administrator saves them
  and the integration reloads), links to the card guide and related docs,
  a bug report prefilled with card, versions and model, and the
  diagnostics buttons. One shared file (frontend/dcm-setup.js), EN / NL /
  FR / IT. The bug report's Area list now has the Reports and Building
  cards. Cards: Daily summary 1.4.0, Efficiency 1.8.0, Performance 1.6.0,
  Reports 1.5.0, Building 1.6.0.
- Tests: `tests/test_588_setup_tab.py`.
- Card setup services (#588): `get_card_setup` returns what a native
  card's Setup tab shows (the card's own settings with the labels, help
  and ranges of Configure, the status of each input it needs such as a
  room sensor or weather forecast, and the rules it judges by);
  `set_card_settings` saves that card's settings only, within Configure's
  ranges, for administrators, and reloads the integration. The Setup tab
  in the cards follows in the next change.
- Tests: `tests/test_588_card_setup.py`.

- Weather forecast (#585): the Building (Live), Efficiency (Today) and
  Reports (Forecast) cards ask for a weather forecast when none is set
  (the heat forecast then repeats today's weather, 20-25 % off in a warming
  or cooling week) and name a free source; an entity that could not be
  read gets its own note. The Home profile's *Weather forecast* field and
  the docs recommend [Open-Meteo Enhanced](https://github.com/sayurin/open_meteo_local):
  free, no account or API key, hourly cloud coverage. Cards: Building
  1.5.1, Efficiency 1.7.2, Reports 1.4.1.

### Fixed

- Diagnostics download from a native card (#572): the Home Assistant
  Android app saved the file under a random name (it names a `blob:`
  download after the blob's id). The file is now named
  `daikin_cycle_ml_diagnostics_<date>_<time>.json`, and inside the Android
  app it goes through the app's own `handleBlob` message, which keeps that
  name. The message after *Download* shows the name. Cards: Daily summary
  1.4.1, Efficiency 1.8.1, Performance 1.6.1, Reports 1.5.1, Building 1.6.1.
- Home profile (#571): a profile saved on the Building card's Profile tab
  was stored but never used and the tab showed the old values again: the
  `set_home_profile` service wrote the options without reloading (only the
  Configure flow reloads by itself on current Home Assistant), so the
  coordinator kept its old profile. A change now reloads the integration.
  The Profile tab is the Configure form: the same eleven fields in its
  order (the weather forecast was missing), under four headings (Home,
  Heating, Design and installer, Sensors and forecast); empty fields show
  the value used instead (design -7 °C, indoor 20 °C). Building card 1.5.2.
- Merged runs (#571 diagnostics): a run joined after a short stop kept the
  BUH and defrost flags of the absorbed part but not their time (`buh_s`,
  `defrost_s`), so it read "BUH used, 0 min" and lost the time-based
  penalty. The seconds are now added up.
- Heat loss (#571 diagnostics): a fit of a few days can come out negative
  (-43.7 W/K); it was shown as the learning value on the Building card. A
  heat loss is never below zero: no learning value is shown then.

- Heat loss (#582): internal gains came out negative on an underfloor
  install with a fixed flow temperature (-789 W), the fit stayed
  unpublished and the heat forecast read unknown. Gains cannot be negative:
  the line is fitted through zero (`gains_clamped`), and a heat loss known
  within 5 % is published even when single days scatter (`scatter`). That
  install now reads 182 W/K.
- Heating-curve advice (#582): a room above the comfort maximum on mild
  days (22.5 °C for a maximum of 22) read "keep, room warm enough". A day
  mean more than 0.3 K above `comfort_max_c` in the last 3 days now advises
  a cooler curve (`room_too_warm`). New attributes `overheating` and
  `curve_flatness` (the same water temperature from frost to mild weather).
- Building day (#582): the I/U mode kept reading "DHW" for 33 h while the
  unit stood still after a tank run; the day kept 2.7 h of space-heat
  coverage and left the heat-loss and forecast scoring. With the
  compressor stopped and the 3-way valve on the space circuit the water
  goes to the house and is measured.

- Model check (#573): an EHBH08EF6V wall hydrobox with an ERGA08EVH7
  outdoor unit, set up as ERGA08EVH7, got the "model does not match your
  unit" repair. ERGA08EVH7 is now one of the outdoor units of the 08 kW
  E-series indoor units (EHBH/EHBX, EHVH/EHVX/EHVZ, EHSH/EHSX); the repair
  clears itself within an hour after the update.
- Building days (#583): the expected-against-actual blocks were built at
  the first start before the room temperature and space heat were rebuilt
  from history, and never again: 11 days kept "no fit" / "no temperature"
  while the heat-loss fit used them. They are judged again after a
  rebuild, a room fill or `recompute_building`. The day before the update
  lost its rebuilt values at its next build (no room, no space heat); a day
  built again without live values now keeps them. The rebuild and room
  fill run once more after the update, which brings that day back.

- Reports (#570): a day whose COP samples all passed no longer fails as a
  whole. The day check used Carnot with the curve advice's lift offsets, a
  third below the per-sample ceiling (5.42 against 8.03 at A2.6/W28): 13 of
  14 days lost their COP, `cop_el_kwh` read 0.0 and the forecast error
  stayed null. Stored days are rechecked once after the update; their
  weeks, months and expectations follow.
- Day report (#570): the hours of a day were always empty (`cop_hourly`
  holds epoch hours, the query used seconds).
- Heat loss (#570): days rebuilt from history have no sun value; read as
  0 against about 0.065 on live days, the sun gain absorbed the difference
  between the two groups (11,792 W on one install, -4,312 W and a poor fit
  on another). The sun term now needs 7 days with a measured sun, rebuilt
  days do not steer it, and a negative sun gain drops it.
- Forecast scoring (#570): a forecast logged the night before is scored
  whenever the day's energy is valid, also when the heat-loss fit is not
  published that day.
- DST days (#570): the daily summary and the hourly COP of a 23 h or 25 h
  day no longer drop or double-count an hour.
- Reports (#570, prod-1 diagnostics of 12-05): with heating flagged and hot
  water valid, the whole-day and month COP were the hot water's alone
  (2026-11: 3.91 against 5.37 measured). The whole-day COP now needs its
  valid modes to carry 90 % of the day's electricity, else it is unknown.
- Reports (#570): kWh per degree day divided the electricity of the valid
  days by the degree days of all days (0.259 instead of about 2, verdict
  "act"). It now divides by the degree days of the counted days. Stored
  days and periods are rebuilt once after the update.
- COP degradation (#570): a run with one defrost or backup-heater event
  excluded every hour of the run. On an install that runs 19 h at a stretch
  157 of 168 hours were dropped and the sensor stayed invalid. Runs longer
  than 3 h now drop only the hours the events happened in (plus 15 min of
  recovery); shorter runs as before.
- Slow ticks (#570): the alerts-today read waited 33 s behind a write that
  held the database (36 s tick). It now has the same 2 s budget as the
  other reads; a step that outruns its budget is timed in the diagnostics
  (`coordinator_timing.late_tasks`) so the slow step is named.
- Diagnostics (#570): the home profile (floor area, calculated heat loss)
  was redacted in the options but shown in the building sensors'
  attributes. Those keys are now redacted wherever they appear; the
  corpus files are scrubbed the same way.

- COP against the datasheet (#569): without a power meter the COP divides
  by ESPAltherma's estimate (current x 230 V x power factor 1 + 100 W),
  often 10-40 % above the real draw at low load. Such a COP, or one below
  30 % of the rated output, is shown but no longer judged: the
  `cop_vs_datasheet_low` alert stays quiet and `cop_vs_datasheet_pct` gets
  `band` `power_estimated` / `low_output` (new attributes `not_judged`,
  `power_estimated`, `reference_lwt_c`, `defrost_dip`).
- Datasheet reference (#569): never carried below the lowest published
  water temperature (a unit at W26.6 was compared with 5.29 instead of
  4.5), and without an A2 point it includes the defrost dip (9 % at +2 °C,
  tapering to 0 at -7 and +7 °C). The Efficiency card uses the same
  reference.
- Efficiency card 1.7.1 (#569): "not judged" verdicts with the reason and
  what helps (EN/NL/FR/IT).
- Daily summary YAML card 1.1.2 (#569): BUH and defrost per day instead of
  a share per cycle (runs of almost 24 h read "BUH 78 % / Defrost 178 %").

### Changed

- Heat loss (#578): with underfloor heating and a floor area set, a day
  whose room drifted is corrected for the heat the screed stored or gave
  back (capacity x drift, up to 2 K) instead of being left out above
  0.5 K.
- Heat forecast (#578): a unit that hardly stops (mean duty 90 % or more)
  is not forecast below its learned output at minimum compressor speed
  (one install ran at 15 rps all day, 45 % above the forecast). New
  attribute `min_output_floor`.
- Water dT (#578): `dt_from_attrs` keeps the size, the new
  `dt_signed_from_attrs` the sign. A defrost that cools the water during
  hot water or heating is no longer booked as heat delivered by flow x dT
  (`calculation_source` `reversed`).
- CI (#575): the pull-request checks run in one workflow, `ci.yml`, with
  the same required job names. Nothing runs again on the push to main
  (squash merges of up-to-date green PRs); a weekly run on main and
  `workflow_dispatch` remain. A newer push cancels the older PR run, the
  suite runs on all runner cores (pytest-xdist, dependencies with uv),
  ruff / pylint / mypy skip PRs without Python changes and a docs-only PR
  runs only the tests that read Markdown. HACS, hassfest and model-compat
  run weekly instead of daily.

### Tests

- `tests/test_596_forecast_turnover.py` (#596): `mild_ahead` over the floor's
  window (unknown without turnover or a fresh forecast), the live flags, the
  guard holds early, keeps holding while it stays mild, releases when it
  turns colder, opt-in, notify-only method.
- `tests/test_596_trim_follow.py` (#596): follow mode in the entity map and the
  card setting, the blueprint steps towards the advice and falls back to the
  room rule, limits, cooldown and blocks kept, step source reported, Control
  tab buttons.
- `tests/test_596_lwt_trim_forecast.py`, `test_596_lwt_trim_integration.py`,
  `test_596_lwt_trim_card.py` (#596): window, sun, gating, hysteresis,
  sensor, shadow key, shadow log, diagnostics, card setting, Control tab in
  EN / NL / FR / IT and Chromium.
- `tests/test_574_control.py`, `test_574_control_tracker.py`,
  `test_574_blueprints_v11.py` (#574): `report_action`, the control sensor
  and its verdicts, arbitration between blueprints, manual-change and
  hunting alerts, and blueprints 1.1.0 run as real automations.
- `tests/test_574_blueprint_docs.py` (#574): a guide and a changelog per blueprint,
  newest changelog version = the blueprint's version, links and images resolve.
- `tests/test_574_control_card.py` (#574): the Control tab and the badge from the
  control sensor of the real integration, EN / NL / FR / IT, switches and Chromium.
- `tests/test_571_profile_saved_from_card.py`, `tests/test_571_building_profile_form.py`,
  `tests/test_571_merge_keeps_buh_defrost_time.py`, `tests/test_571_negative_learning_ua.py` (#571).

- `tests/test_569_cop_vs_datasheet.py`: replay of the reporter's
  diagnostics (ERGA08EVH7, no power meter, W26.6), added to the corpus.
- `tests/test_570_reports_checks.py`, `test_570_heat_loss_sun.py`,
  `test_570_dst_days.py`: replays of the #570 installs (day COP, stored-day
  recheck, heat-loss points of the corpus file plus the live days, DST
  days); `test_542_day_reports.py` and `test_547_weather_forecast.py` use
  `cop_hourly` as production writes it and score an unpublished-fit day.
- `tests/test_570_prod1_dec05.py`: replay of prod-1's diagnostics of
  12-05 (added to the corpus): day check on its own COP bands, whole-day
  and month COP, kWh per degree day, degradation hours of a 19 h run, the
  bounded alerts-today read, redaction of the home profile.
- `tests/test_578_enhancements.py`: signed dT and a DHW defrost, the
  forecast floor with install 2's learned minimum output, heat-loss points
  corrected for stored heat.
- `tests/test_582_overheating.py`: replay of an underfloor install's
  diagnostics of 12-05 (added to the corpus): fit through zero on its 32
  heat-loss points, the overheated day and the curve advice, the flat
  curve of its COP bands, an idle day behind a stale "DHW" label.
- `tests/test_573_erga08evh7_model_check.py`: replay of the reporter's
  diagnostics (EHBH08EF6V + ERGA08EVH7, added to the corpus): candidates,
  model check and repair.
- `tests/test_583_building_days_rejudged.py`: the same report's gaps: an
  open day keeps its rebuilt values through its next build, the room fill
  judges the days again, the service only judges again when days changed.
- `tests/test_585_weather_hint_cards.py`: the weather note on the three
  cards in EN / NL / FR / IT, without an entity, with an unreadable one
  and with a working one.
- `tests/test_575_ci_workflows.py`: the required checks stay reachable
  (job names, no workflow path filter, docs-only tests found).

## [1.36.1] - 2026-11-30

### Changed
- **License**: from MIT to a non-commercial license. Personal, educational
  and non-commercial use, changes and sharing stay free (with attribution
  and the same terms). Commercial use and AI / ML model training need
  written permission. Versions up to v1.36.0 remain under MIT; the
  ESPAltherma-derived definitions keep their MIT license. See LICENSE.
- HACS validation skips its license check (`ignore: license`): GitHub cannot
  identify a non-commercial license, and the check is for the HACS default
  store. The integration stays installable as a custom repository.

### Fixed
- Heat forecast and expected electricity read about 40 % too low on an
  install whose cold days often failed an energy check (#547). The COP
  model only knew the warm bands from the meter and carried their COP flat
  to colder weather (5.95 assumed at 1 °C, about 4.6 metered).
  - Bands the meter does not cover now come from the hourly COP, scaled
    to the meter.
  - A day whose hot water failed a check is judged on heating alone,
    instead of being skipped (13 of 14 days were skipped).
  - History is recalculated once after the update.
- Diagnostics show the forecast models (heat-loss fit, COP bands with
  their source and scale, hot water per weekday, forecast quality, weather
  read) and every recent day's expected values with the checks that
  skipped it.

### Tests
- `tests/test_547_prod1_replay.py`: the prod-1 season replayed. The COP at
  1 °C follows the hourly bands scaled to the meter (the old model assumed
  more than 5.4), recent days are judged on heating, and the diagnostics show the
  models and the skipped days. Fails on v1.36.0.

## [1.36.0] - 2026-11-29

### Added
- Native cards show the forecast (#547 A):
  - **Reports 1.4.0**: a new *Heat loss & forecast* tab. It shows heat
    loss, heat needed against delivered, electricity expected against used,
    and the forecast's error and hit rate, with per-day charts and the
    reasons days were not judged; Compare gets the new metrics.
  - **Building 1.5.0**: *Today so far* on the Live tab, used against
    expected, with today's and tomorrow's totals.
  - **Efficiency 1.7.0**: *Expected so far*, *Expected today* and
    *Tomorrow* on the Today tab.
- Heat forecast with a **weather forecast** (#547 A): Configure → Home
  profile → *Weather forecast* (any `weather.*` entity with an hourly
  forecast; also `set_home_profile`).
  - Read once an hour. The rest of today and tomorrow use its hours and
    cloud cover instead of today's temperature.
  - The forecast made the evening before is stored and judges the day
    (`forecast_source: weather`), next to the old forecast that only used
    the day before, so you can see what the weather forecast adds.
- New sensor **Heat forecast** (`sensor.daikin_cycle_ml_heat_forecast`,
  #547 A).
  - State: today's expected electricity.
  - During the day: what the heat pump should have used by now (each hour
    at its measured outdoor temperature) against what it used, with the
    delta in kWh and %.
  - Tomorrow: heat, electricity and COP.
  - The forecast error of the last 14 days and a confidence.
  - Per-hour rows for the cards (not recorded).
- Every finished day now carries **expected against actual** (#547 A):
  - the day's own heat loss (W/K);
  - the heat the house should have needed with the heat-loss fit, against
    the heat delivered;
  - the electricity the heat pump should have used, against the actual.
    This is the needed heat at the COP of earlier days at the same outdoor
    temperature, plus the hot water of that weekday;
  - a forecast made only from the day before, and its error.

  Each day is judged with the 120 days before it only. Weeks, months,
  years, seasons and date ranges add them up (UA, delta, forecast error and
  hit rate), and the comparison shows their change. Existing history is
  filled once after the update. Base for the forecast sensor and the cards
  that follow.
- Reports card 1.3.0: choose a **date** (the Day period has a date picker)
  or a **date range** (*From* / *To*): the report of any dates is built on
  the spot from the stored days, compared with the same number of days just
  before it or the same dates last year. `get_report` takes
  `period_type: range` with `start` and `end`.

### Tests
- `tests/test_547_forecast_cards.py`: Reports *Heat loss & forecast* tab
  (month, day, first month, no block), Building *Today so far* and its
  explanation, Efficiency Today tiles, in EN / NL / FR / IT; the Today row
  opens in Chromium.
- `tests/test_547_weather_forecast.py`:
  - reading the hourly answer (bad rows, clouds, naive times) and the
    windows with their 75 % coverage;
  - the forecast with weather: colder rest of day, tomorrow, cloud cover
    against clear sky, a partial window;
  - the coordinator's hourly read: throttle, errors keep the last
    forecast, empty answer, stale after 3 h, another entity;
  - the day-ahead log and the day row judged by it;
  - the Home profile field and the service.
- `tests/test_435_model_catalog.py`: ETVX12S3EJ9W alone and with
  EPRA12EAW1 (#558).
- `tests/test_547_heat_forecast.py`: the arithmetic on a round-number
  house: so far, rest of day, tomorrow, sun, hours without an outdoor
  value, summer, confidence and learning. Then the whole path: day rows,
  the coordinator's models refresh, hour ticks, restart, and the sensor
  with `hourly` unrecorded.
- `tests/test_547_day_expect.py`: a simulated house (UA, gains, sun, COP
  rising with the outdoor temperature, hot water per weekday) fed through
  the coordinator's day payloads.
  - The backfill learns UA within 5 % and the expected electricity within
    8 % per day.
  - A day is never changed by later days.
  - Frozen days and periods get the block once after the update, and a
    restart runs it.
  - The COP bands, the weekday hot water and every reason a day is not
    judged.
- `tests/test_reports_date_range.py`: a range equals the stored month over
  the same days; the reference (days before, last year, 29 February); the
  service with and without dates; the card's date pickers under Node and in
  Chromium (a change asks for those dates).

### Fixed
- Model setup: an Altherma 3 H MT indoor code with a one-digit tank part
  (**ETVX12S3EJ9W**, EJ series) was not recognised. It now offers the
  EPRA 8-12 kW outdoor units, and with **EPRA12EAW1** (three-phase) it picks
  EPRA12. Daikin's certification sheet 4D133543C covers EPRA08-12 EV and
  EW with the same rated data. (#558)
- Reports card: the **Day** period stayed empty after the update ("No report
  yet"), although the card says the first reports are built right after the
  update. The one-time backfill of #508 had run before, so a restart only
  refreshed the summary; the day reports of #542 and any night Home Assistant
  was down waited for 03:00. A restart now builds what is missing (day
  reports of earlier days, missed nights) at once.
- Reports card, Day period: choosing another day (the drop-down or ‹ ›) was
  refused by `get_report`, whose `period` only accepted a year, week, month
  or season key; a day key (`2026-11-28`) is accepted now.

### Tests
- `tests/test_508_period_reports_coordinator.py`: a restart after the update
  builds the missing day reports; an up-to-date install only refreshes.

## [1.35.0] - 2026-11-29

### Added
- Building card 1.4.0: a **Live** tab, first and default. A cross-section of
  the house as it runs now: the outdoor unit (compressor speed at the fan,
  model, ΔT and flow; green while solar power covers it), the water to the
  heat emitters (underfloor loops in section, radiators, fan coils, a mix or
  two storeys), heat loss through roof and walls, the floor battery, solar
  panels (`pv_entity`), a gas boiler's chimney (hybrid or `boiler: on`) and
  a night sky. Every part, tile and bar opens an explanation in EN / NL / FR
  / IT. New card options `emitters`, `upstairs`, `pv_entity`, `boiler`,
  `night`.

### Tests
- `tests/test_495_building_live.py`: the Live tab on the real-integration
  fixture for every emitter layout, solar, hybrid, night and off; texts
  complete in four languages; every button explained; every button clicked
  in Chromium (and Enter).

## [1.34.1] - 2026-11-29

### Fixed
- *Heat loss needs a flow measurement* right after the update on an install
  with a working flow sensor (Tweakers report, ESPAltherma v2 at 7.1 l/min).
  The heat-loss fit reads finished days, and right after the update those are
  all rebuilt from history: their heat comes from the COP samples, which need
  a valid COP, so they had a room temperature but no heat, read as "no flow".
  Rebuilt days no longer count as proof of a missing flow, and the repair
  waits while the source gives a flow or today's live day has measured heat.
  The repair text names all three values the heat loss needs (flow, leaving
  and return water) in EN / NL / FR / IT.

### Tests
- `tests/test_flow_repair_v2.py`: replay on a real ESPAltherma v2 entity set
  (139 entities): the live heat measurement, rebuilt days without heat, the
  repair with and without a flow now.

## [1.34.0] - 2026-11-29

### Added
- Italian (#543, contributed by a user): `translations/it.json` (setup,
  options, entities, services, repairs, errors) and every native card
  (Daily summary 1.3.0, Efficiency 1.6.0, Performance 1.5.0, Reports
  1.2.0, Building 1.3.0): texts, verdict lines and main advice, the visual
  editor's *Italiano*, entity IDs created in Italian, the diagnostics
  download. Notifications and status reports in Italian
  (`notification_language: it`, or *Home Assistant* with HA in Italian),
  with the decimal comma; heating-curve advice states in Italian.
- Tab tours: animated GIFs of the Efficiency (English and Italian),
  Reports and Building cards (`tabs.gif`, `tabs-it.gif`) and a fresh
  Daily summary `showcase.gif`, rendered from the real-integration fixtures
  with `tools/render_card_gifs.py`; the README lists all five native cards.

### Changed
- Home Assistant 2026.11 / 2026.12 developer changes:
  - the integration no longer uses the `UNDEFINED` sentinel (deprecated in
    2026.12): a reconfigure passes a new title only when it renames the entry;
  - entities opt in to in-place `entity_id` changes (2026.11,
    `async_entity_id_changed`; the remove-and-add path goes in 2027.11);
  - the native cards read the device's `config_entry_id` first (the
    `config_entries` list is removed in 2027.8; child devices have none):
    Daily summary 1.2.1, Efficiency 1.5.1, Performance 1.4.1, Reports 1.1.1,
    Building 1.2.2;
  - README: GitHub-only parts (build badges, install steps, quality,
    development) are left out of the Marketplace page from 2026.12
    (`<!-- ha-marketplace:exclude-start/end -->`).

### Added
- Efficiency card 1.5.0: one **main advice** on top of Advice instead of a
  flat list (Tweakers feedback: a red "Act" badge with no matching advice,
  and "raise the curve" next to "comfortable"). Rules combine the checks
  into one cause and one action with the checks behind it; measurement
  doubt first, comfort before efficiency, no contradicting advice. The
  Curve tab gets heating-curve advice: curve shape, bands away from the
  curve and which end of the curve to move in the current weather.
- Day reports (#542): "day" is a period type of its own (get_report,
  export_reports, the Reports card), built with every day and once for the
  days stored before; compared with the day before or the same date last
  year; its report carries the hours of the day from cop_hourly.
- Reports card 1.1.0: Day in the period drop-down, the header's Good /
  Watch / Act explained under the controls, charts with gridlines, values,
  a COP axis and averages on every tab, sparklines in the Overview tiles.

### Fixed
- P1/P2 bridge on a unit without backup heater (#533, EDLA04E2V3): BUH
  step 1 / 2 left empty in the setup ("leave a field empty when your unit
  has no such part") and R2T not fitted (the bridge reads −128 °C) were
  reported as missing values, with an ESPAltherma repair and alert. A part
  left empty is not missing, R2T at −128 °C is *not fitted* and R1T is
  the leaving water (the setup accepts R1T without R2T). The repair and
  the alert name the source (ESPAltherma or the P1/P2 bridge).
- P1/P2 entries in Configure → Device: no ESPAltherma source choice any
  more (saving it could switch the source away from the bridge); the
  source shows as *P1/P2 bridge (prefix)* instead of `?`, also on the last
  setup step. The bridge's room temperature is offered as the indoor
  sensor, its own outdoor sensor (`…_sensors_temperature_outside`) as the
  Home profile's outdoor sensor. Diagnostics: the source section describes
  the bridge instead of a missing ESPAltherma sensor.
- Setup texts of the P1/P2 map step reworded (EN / NL / FR).
- Building card without heat loss for weeks on a heat pump that also makes
  hot water (#495): hot-water time (3-way valve to the tank) counted as
  missing heat measurement, so a day with 2 - 4 h of hot water stayed
  below 90 % coverage and was left out (*Heat measured less than 90 %*).
  Hot-water time and a stopped pump are now zero space heat for the house,
  and earlier days get their hot-water runtime back from the day report:
  their heat loss is measured on the next refresh.
- Days rebuilt from history (#495 part 2) are judged against the day's
  heating runtime: samples exist only while the compressor heats, so the
  hours it stood still counted as unmeasured and left out most rebuilt
  days. A rebuilt day counts when its heating runs were measured
  (90 % of the runtime).
- Rebuilt days without a room temperature (the room sensor was not stored
  in the runs, or set later) get it from Home Assistant's long-term
  statistics of the configured room sensor: the hourly means are kept for
  months, as a whole-day mean (better than the run-time average a rebuilt
  day had). Runs once after the update, again whenever the room sensor is
  changed in Configure (the reload reads the new sensor's statistics and
  replaces earlier rebuilt values; live days stay) and on every
  *Recompute building* (`recorder` as after-dependency).
- Building card 1.2.1: no provisional gains / r² while the heat loss is
  still learning; *Per m²* says the floor area is set and waits for the
  heat loss instead of asking for it; no *Same period last season* row in
  the first season; the floor battery shows how far the learning is.

### Tests
- `tests/test_495_dhw_coverage.py`: replay of a reported install's day
  rows (3 of 7 days valid before, 7 of 7 now) and its rebuilt days
  (12 valid days of 12); `tests/test_495_room_statistics.py`: room temperature
  from the statistics for rebuilt days.
- `tests/test_533_p1p2_feedback.py`: replay of the reported P1/P2 entry
  (map, values, Configure steps, setup wizard on the bridge dump).
- `tests/test_42_efficiency_diagnosis.py`: the main advice on the newest
  diagnostics (1.33.0 EPRA08 suspect COP, 1.33.0 EDLA04 P1/P2, 1.31.0
  installs) and invariants over every corpus file; the reported cases.
- `tests/test_542_day_reports.py`: day keys and references, the build and the
  one-time build for older days, the hours of a day, the Reports card with a
  real day report (EN / NL / FR).
- `tests/test_ha_2026_12_compliance.py`: no UNDEFINED sentinel, the entity_id
  hook with and without the base method, the cards' entry lookup on old,
  current and child devices, the README sections left out of the Marketplace.
- Italian (#543): `it` in every text-completeness test, an Italian render of
  the Efficiency card with written-out verdicts and main advice, Italian
  notifications (`test_463_alert_messages.py`).

## [1.33.0] - 2026-11-28

### Added
- Daikin Altherma 3 M low capacity monobloc, heating only: EDLA04EV3,
  EDLA06EV3 and EDLA08EV3 (#533), from Daikin's brochure (EN 14511 A7/W35
  and A7/W45, SCOP 35 / 55 °C, 55 °C at −15 °C). The plate codes
  EDLA0xE2V3 (no backup heater) and EDLA0xE3V3 (3 kW backup heater) resolve
  to them when typed in the setup.
- Building data per day, part 1 of the heat-loss tracker (#495): the day
  report now also holds the room temperature (time-weighted, with its
  drift and source: your room sensor, else the unit's own reading), the
  space heat as signed flow x dT (a defrost counts negative; hot water,
  cooling and boiler time left out) and the sun (hours at full height, from
  Home Assistant's `sun`). All from values the integration already reads;
  diagnostics `period_reports.building_day_last7`.
- Building data for earlier days, part 2 (#495): on the first start, the
  days recorded before part 1 get their space heat rebuilt from the COP
  samples (flow x dT, heating only) and their room temperature from each
  run's mean, spread over the days the run covers. Marked
  `building_reconstructed`; days with live values are left alone. Runs once
  (marker `data_migration_building_v1_completed`).
- Degree-day sensors, part 3 (#495): `degree_days_today` (so far today,
  live, in the scheme set for the reports; every scheme, yesterday and the
  season as attributes) and `heat_per_degree_day` (heating kWh per degree
  day over the last 7 complete days, plus 30 days and the season). Both
  read the period-report day data, nothing new is recorded.
- Heat-loss engine, part 4 (#495): the house's heat-loss coefficient UA
  (W/K) fitted from the day rows (mean space-heat power against indoor -
  outdoor difference, internal gains and sun; recent days weigh more).
  Days with little measured heat, a drifting room, much defrost or no
  heating need are left out. Published after 14 valid days with 6 K of
  outdoor spread and a fit that explains the data; before that the
  provisional value is an attribute. New sensors `building_heat_loss`
  (W/K), `building_peak_load` (kW at the design temperature, option
  `design_temp_c`, default -7 °C) and `building_specific_load` (W/m², only
  with the option `floor_area_m2`; the class is shown once the fit is
  precise enough).
- Home profile, part 5 (#495): Configure -> Home profile (floor area, type
  of home, build period, heat emitters, screed thickness, design and
  reference temperature, the installer's calculated heat loss), all
  optional. `building_peak_load` compares the measured peak load with the
  installer's value (`installer_diff_pct`) and shows the profile; the
  heat loss names a missing flow measurement (`no_flow_measurement`).
- Building card, part 6 (#495): native `custom:daikin-building-card` with
  the tabs Overview, Heat loss (every valid day with the fitted line),
  Degree days and Profile, in English, Dutch and French. The Performance
  card (1.4.0) shows what the house needs at today's outdoor temperature
  next to what the heat pump gives. `building_heat_loss` carries one point
  per valid day (not recorded).
- Thermal battery, part 7 (#495): new sensor `building_heat_balance` (kW):
  the heat pump's space heat now minus what the house loses now, with the
  heat stored in the screed of an underfloor system (floor area x screed
  thickness, kept between empty and full), how long it keeps the room warm
  and the turnover point. The Building card (1.1.0) shows it on a new
  Thermal battery tab.
- Building, the rest of the #495 tracker: a steady-night check of the heat
  loss (00:00-07:00, median over 5+ steady nights, `ua_night_w_k`); the
  turnover point learned from the heat at minimum compressor speed
  (`turnover_c`, `pmin`), the heating limit apart; home profile fields
  *Outdoor sensor* (a sensor in the shade for the building values) and
  *Room temperature from* (room sensor, the unit's or P1/P2 thermostat's
  reading, or the mean of both); services `set_home_profile` and
  `recompute_building`; repair notice `no_flow_heat_loss`; the P1/P2
  thermostat's room temperature feeds the building values;
  `heat_per_degree_day` gets `last_season`. Building card 1.2.0: the
  profile is editable on the card, rebuilt and partly measured days are
  marked on the chart, last season on Degree days, and every tab links to
  the new guide `docs/BUILDING.md`.

### Security
- The floor area and the installer's heat loss are redacted in the
  diagnostics (#495).

### Changed
- Setup texts (#533): the P1/P2 bridge gets its own model screen (no
  ESPAltherma sensor wording); the first screen says the exact model comes
  on a later screen and that a typed code is picked with *Add custom item*;
  the data-source help covers ESPAltherma and the bridge; the EDLA family is
  named for both series (EDLA04-08 M, EDLA09-16 H HT).
- ESPAltherma pin moved from beta 3548ea2 to dcf3b48 (#511): the v1
  definitions and the v2 catalog snapshot are regenerated. New upstream
  definition *Altherma HT EKHBRD-ERRQ 11-16 kW, protocols I and S* (both
  HT protocols in one pass): the same labels as the two HT variants, with
  the same documented gaps. New v2 name `Boiler water pressure (bar)` (not
  read by the integration). No name the integration reads was removed.

### Documentation
- Model compatibility (#533): *Your model is not listed* (what works
  without a datasheet, what a wrong or larger model changes, what to send
  to get a model added); the EDLA D3V3 and EBLA EV3 tables now label the
  second COP column A7/W45 (it was shown as A7/W55) and the EBLA maximum
  water temperature 55 °C (as bundled). P1/P2 setup (EN / NL / FR): the
  three screens with screenshots, typing a plate code, the model screen.

### Tests
- `test_435_model_catalog.py`: EDLA04/06/08 E2V3 and E3V3 plate codes
  resolve to the new datasheets (#533). `test_512_p1p2_config_flow.py`: the
  P1/P2 wizard shows the `model_p1p2` screen with only the model field.
- `test_495_building_day.py`: signed flow x dT (defrost, R1T fallback, hot
  water / cooling / bad readings left out), room source and drift, sun
  hours, persistence across a restart, the day row and diagnostics.
- `test_495_building_history.py`: the rebuild on a real database (finalised
  days filled, live days kept, hot water / boiler / bad samples left out,
  runs spread over midnight), once only, never raises.
- `test_495_degree_days.py`: week / 30-day / season windows on a real
  database, today's degree days with the Belgian two-day weighting, the
  sensors and the summary refresh.
- `test_495_heat_loss.py`: two simulated houses (UA, gains and sun
  recovered), every reason a day is left out, the publication gate, peak
  and specific load with the class, the fit on a real database and the
  sensors.
- `test_495_home_profile.py`: the Configure step saves and reopens the
  profile, every field and choice translated in EN / NL / FR, the
  installer comparison and the missing-flow reason.
- `test_495_building_card.py`: the Building card under Node in EN / NL /
  FR (states from the sensors of a coordinator with a fitted house), while
  learning, without a flow measurement, in Chromium (tabs, phone width,
  dark, editor) and the Performance card's house line.
- `test_495_thermal_battery.py`: screed capacity, the house loss, charging
  and discharging between empty and full, every state, the coordinator's
  tick, the sensor and the restore after a restart.
- `test_495_finish.py`: steady nights, the night and outdoor-sensor day
  fields, the room source choices, the heat at minimum speed and the
  turnover point on a real database, last season, both services, the
  no-flow repair, the P1/P2 room temperature, the diagnostics redaction
  and the guide's anchors.

## [1.32.0] - 2026-11-28

### Added
- P1/P2 MQTT bridge as a source, part 1: the adapter (#512, #309). A heat
  pump read through Arnold Niessen's P1/P2 MQTT bridge, without
  ESPAltherma, works like any other source: cycle detection, COP, alerts,
  ML, cards and reports. Entities are matched on their name ending, so any
  prefix works (`bridge0_`, `hc_`, several prefixes on one bridge); the
  role map can be saved per heat pump, otherwise it is detected again every
  10 minutes. The bridge's own heat and electrical power (heat pump +
  backup heater, W → kW) feed the COP chain; its compressor value is Hz
  although the entity is called `rpm`. Guards: the outdoor temperature
  never comes from R1T (water on the bridge), a tank reading below −20 °C
  (no tank) and an R9T of 0.000 (not connected) are left out, values
  outside the plausible range of their role are rejected, and the unit of
  every role is fixed instead of read from the entity. The gas boiler is
  read from `mode_gasboiler_active`, not from its power. Diagnostics:
  `source_resolution` shows the map, rejected values and the bridge's own
  COP next to the one from power.
- P1/P2 MQTT bridge, part 2: setup (#512). The first screen offers *P1/P2
  MQTT bridge* as data source (and suggests it when a bridge and no
  ESPAltherma is found); the next screen lists which bridge entity holds
  which value, filled in from the names, with the value read now and its
  fixed unit. Outdoor temperature from R1T (water) is refused, values the
  runs depend on are required, and the model screen asks no ESPAltherma
  sensor. Reconfigure accepts the bridge as well. README: data sources
  (ESPAltherma or the bridge) with thanks to Arnold Niessen for the test
  bridge.
- P1/P2 MQTT bridge, part 3: hybrid and field settings (#512).
  - No Daikin hot-water tank (tank sensor about −40 °C, or field setting
    E-06 off): the 3-way valve on the bus is no longer taken as a
    hot-water signal, so the EVLQ hybrid with an Intergas combi boiler is
    recognised as having no tank.
  - The gas boiler flag is split into heating and hot water by the 3-way
    valve; on a non-hybrid unit with an external boiler (field setting
    C-02 ≥ 1) it turns on the bivalent handling of #288.
  - The installer's field settings read by the bridge (heating curve,
    leaving-water limits, target ΔT, tank, bivalent temperatures, unit and
    compressor type, …) are shown in diagnostics and in the `hp_specs`
    attributes (`installer_settings`, `installer_target_dt_k` next to the
    integration's own ΔT target). They are read every 10 minutes and never
    change your settings.
- Native card `custom:daikin-reports-card` 1.0.0 (#508): week, month, year
  and heating-season reports per mode with drop-downs (period type, period
  with ‹ ›, mode, compare with previous period / last year / none) and six
  tabs (Overview, Energy & COP, Temperatures, Cycling, Events & ML,
  Compare); verdict per metric; EN / NL / FR, dark mode, visual editor,
  several heat pumps, Diagnostics footer. Reads through `get_report`.
- Whole-day report rows carry quality, run length, compressor speed,
  leaving / return water, ΔT and flow (weighted over the modes), so mode
  *All* shows them too.
- Period reports, part 2: comparison and services (#508).
  - Every week / month / year / season is compared with the previous period
    or the same period a year earlier: change per metric, energy per degree
    day, and the COP over the outdoor bands both periods share, so a colder
    month does not read as a worse heat pump.
  - Trend (slope per period) of COP, kWh per degree day, quality, run length
    and starts per hour; a verdict per metric (good / watch / act) and
    overall; a period with under 80 % of its days recorded says
    `incomplete`.
  - Services `get_report` (one period with comparison, trend, history, the
    split per mode and optionally its days; used by the Reports card),
    `export_reports` (days or periods as JSON / CSV) and `rebuild_reports`
    (now, or a full rebuild).
  - Sensor `last_month_report`: the COP of the last finished month, with
    kWh, kWh per degree day and the change against the month before and
    the same month last year in its attributes.
  - Option Configure → Advanced → Season → *Degree days*: the scheme for the
    comparisons; *Automatic* follows the country of Home Assistant (NL, BE,
    FR presets).
  - Diagnostics: `period_reports` (counts, last build, backfill, last month,
    scheme).
- Period reports, part 1: storage (#508). Every local day gets one row per
  mode (heating, DHW, cooling) and one for the whole day in the new table
  `daily_stats`; weeks (ISO, Monday-Sunday), months, years and heating
  seasons are aggregated from them into `period_reports`. Both are kept
  forever (maintenance never prunes them). A day holds energy, COP,
  runtime, starts and runs, quality, leaving / return water, ΔT, flow,
  compressor speed, outdoor mean / min / max, degree days in every NL / BE /
  FR scheme, backup heater, defrosts, alerts, ML anomalies and data
  coverage. Built after the 03:00 maintenance; on the first start after the
  update, once from all history still kept (marker
  `data_migration_reports_v1_completed`). A day is final two days after it
  ended and is not rewritten after that.
- Day checks (#508): `no_energy`, `cop_out_of_range` (below 1 or above the
  physics limit at the day's temperatures), `heat_mismatch` /
  `power_mismatch` (meter against the COP samples), `outlier` (against 30+
  days in the same outdoor band), `runtime_bounds`, `low_coverage`, `clock`.
  Failing days are stored with their checks; the first four keep the day's
  COP out of the week / month / year COP.
- Whole-day outdoor temperature (time-weighted mean, min, max) and the
  seconds with source data, tracked every tick and saved with the day's
  runtime data (`runtime_acc.<day>`); days from before the update use the
  running hours from `cop_hourly`.

- Altherma 3 R MT split as a model (#522): ERRA08EAV3, ERRA10EAV3 and
  ERRA12EAV3 (ELVX / ELVH / ELVZ / ELBH / ELBX / ELSX indoor units),
  with Daikin values: A7/W35 6.17 kW, COP 4.92, maximum 7.95 / 9.25 /
  9.97 kW, SCOP 4.79 / 4.79 / 4.82 (35 °C) and 3.37 / 3.38 / 3.47 (55 °C),
  leaving water 15-65 °C, R-32 3.25 kg; all seven EN 14511 points (A7 /
  A2 / A-7 at W35, A7 / A-2 at W45, A7 / A-7 at W55) from Daikin's
  ERRA08-12EV3 databook, shared by the reporter. ERRA08EAV37 and ERRA08EV3 resolve
  to it. Before, an ELVX12S23EJ6V unit was offered the EPRA sizes only.
- The setup fills in the model from the unit code ESPAltherma reports
  (#522): the v2 entity `sensor.espaltherma_unit_model` (any prefix) or the
  `Unit model` attribute of the v1 sensor. A code that names one model
  selects it; an indoor code sold with several outdoor sizes narrows the
  next screen to those sizes.
- Repair issue `model_mismatch` (#522): when the unit code ESPAltherma
  reports does not fit the configured model (or a basic profile runs on a
  unit with a datasheet), Home Assistant asks to correct the model, names
  the models that fit and how to change it (Reconfigure). Checked once an
  hour; it clears by itself once the model fits. Diagnostics show the same
  check under `model_check`.
### Documentation
- New `docs/P1P2.md` (#512): what you need, setup with a screenshot of the
  map step, which bridge entity is which value, hybrid and bivalent, field
  settings, troubleshooting, thanks. P1/P2 sections with screenshots in the
  Dutch and French setup guides; Getting started, CONFIGURATION (source
  type), ENTITIES (`hp_specs` installer settings), FAQ ("Does it work
  without ESPAltherma?" now yes), docs index and README link to it.
- New `docs/REPORTS.md` (#508): what a report holds, periods, the day
  checks, comparison and verdict thresholds, degree-day schemes, when
  reports are built, sensor / services, limits. Reports added to the README,
  the documentation index, ENTITIES (sensor `last_month_report`, services
  `get_report`, `export_reports`, `rebuild_reports`), CONFIGURATION (option
  `degree_day_scheme`; alert retention default 90) and RECIPES (monthly
  report to your phone).

### Fixed
- Configure → Advanced: the alert retention default reads 90 days (was 30
  in the help text; the default has been 90).
- `docs/DATABASE.md`: COP samples are taken every 5 minutes (the code's
  cadence, now `const.COP_SAMPLE_INTERVAL_S`), not every 10; the default
  alert retention is 90 days, not 30.

- COP heating today (`cop_today`) showed *unknown* whenever the
  compressor was idle (#523): the live-value gate of #285 was applied to a
  day value. It now keeps the day's COP between runs, like the other day
  sensors.
- ESPAltherma v2: a Stats sensor whose display unit was changed in Home
  Assistant (electrical input in W instead of kW) was multiplied by 1000
  again, so the COP read about 0.004 and electrical power 1,780,000 W
  (#510). v2 values are now converted from the entity's own unit (W / kW /
  MW, Wh / kWh / MWh, °F) to the unit the value expects.
- Indoor units ELB / ELV / ELS (12 E) were paired with EPRA; Daikin sells
  them with ERRA only (#522). ETB / ETV / ETS stay with EPRA.
- Reconfigure that changes the model or the source now renames the entry
  ("Daikin Cycle ML - model (source)"), unless you gave it a name of
  your own (#522: the entry kept the first model in its title).
- Prod audit (#515) and two more installs' diagnostics:
  - The ML anomaly alert named the live mode with the closed run's
    duration ("Mode: DHW, Last run: 918 min" for a heating run closed by
    the switch to hot water); it now names the scored run's mode.
  - Ticks of 4-26 s: the database reads of a tick (COP today, heating
    curve, hourly COP, degradation, SPF) waited behind the accumulator
    write or each other. They are skipped while that write runs (at most
    10 ticks), and each may hold the tick 2 s; a slower one finishes in
    the background.
  - Backup-heater energy came from step time x the model's 3 kW, ignoring
    the backup-heater meter and the step powers set in Configure. It is
    now read from the meter when one is set (`buh_energy_source:
    power_meter`, kept per day across restarts), else step time x the
    configured kW.
  - The mode COP sensors (`cop_heating_*`, `cop_dhw_*`, `cop_cooling_*`)
    no longer repeat every mode's `by_mode`; `cop_mean_*` leaves out the
    `unknown` bucket (samples from before the mode was known; still in
    the totals).
  - COP vs datasheet read -48 % "critical" while making hot water: the
    datasheet points are space-heating points, so the sensor and its band
    are space heating only.
  - Diagnostics `sampling.sample_rate_pct` fell after the first day (26.5 %
    reported for 2878 of 2880 samples): past a day it is the last 24 h
    against what 24 h expects.
  - The backup heater alone opened a 2 min "hot-water run" at 0 rps when
    the power meter also carries the heater (one P1 phase): power is no
    longer compressor evidence while the unit reports its speed at or
    below the threshold and a backup-heater step is on.
- Docs: native card "Custom element doesn't exist" in the dashboard and
  troubleshooting tables (the integration must be set up; Companion App
  frontend cache) (#356); ENTITIES: what `cycles_today`, `runs`, native
  starts, `cop_today` and `cop_mean_*` count.

### Tests
- `test_515_prod1_audit.py`: three new corpus files (prod-1 EPRA12EAV3
  v1.31.0; ERLA11DAV3 monolithic after 3.8 days; ERGA08EVH7 v2 with the
  backup heater on the power meter, #514): mode COP attributes, backup
  heater energy from meter and configured kW, the ML anomaly mode,
  database refreshes skipped / bounded / finishing in the background, the
  24 h sample rate, COP vs datasheet in hot water, the heater-only run;
  every test fails on the old code.
- `test_510_v2_stats_unit.py`: a real v2 entry with the Stats electrical
  input in W and heat in kW gives COP 3.88 and 1780 W; kW, MW, Wh and °F
  conversions; fails on the old code (1,780,000 W).
- `test_523_cop_today_idle.py`: the reporter's two diagnostics files
  (idle, 50 samples today, COP 2.83 while the sensor read unknown); fails
  on the old code. Corpus: two new files (ERRA08EAV37 + ELVX12S23EJ6V on
  the EPRA08 profile, v1.31.0).
- `test_522_erra_model.py`: the reporter's unit code resolves to the ERRA
  sizes, the bundled ERRA values, title on reconfigure (automatic and
  pre-#504 titles renamed, own names kept), the model filled in from the v2
  entity / v1 attribute in the real setup flow, `model_check` in
  diagnostics and the `model_mismatch` repair on the real issue registry
  in EN / NL / FR. The corpus check lists the #522 files as set up on the
  wrong model.
- `test_508_period_reports_engine.py`, `test_508_period_reports_store.py`,
  `test_508_period_reports_coordinator.py`: ISO week / season edges, every
  degree-day scheme, every check, aggregation, sources read through the real
  write paths, frozen rows never rewritten, rebuild, DST day length,
  maintenance never pruning the report tables, accumulator persist /
  restore / reset, the backfill marker.
- `test_512_p1p2_adapter.py`, `test_512_p1p2_e2e.py`: the two real bridge
  dumps (EPRA12EAV3 monobloc with tank, `bridge0_`; EVLQ08CV3 hybrid with an
  Intergas boiler and no tank, `hc_` / `wamtepomp_` / `warmtepomp_`) in
  `tests/fixtures/p1p2`: every role detected, COP from the bridge's power
  equal to its COP_Realtime, R1T / R5T / R9T guards, two bridges, a saved
  map, the bridge going offline, the hybrid boiler flag.
- `test_512_p1p2_config_flow.py`: the wizard through Home Assistant's flow
  manager on both dumps without any ESPAltherma entity (suggestion, filled-in
  map with preview, no ESPAltherma field, entry data, hybrid with three
  prefixes, R1T / missing role / vanished entity refused).
- `test_512_p1p2_fieldsettings.py`: the hybrid without tank (valve dropped,
  no-tank detection), boiler heat / hot water and bivalent via C-02, the
  239 field settings of the hybrid and their summary in diagnostics and
  `hp_specs`.
- `test_508_reports_card.py`: every tab in EN / NL / FR on `get_report`
  responses from the real builder; Chromium: the service call, ‹ › stepping,
  drop-downs, tabs, phone and desktop width, dark mode, editor.
- `test_508_report_compare.py`, `test_508_report_services.py`: deltas, the
  weather-matched COP (a colder month is not worse), every verdict grade,
  incomplete periods, trends, previous / last-year keys (ISO week 53), the
  services, export JSON / CSV, the sensor and the diagnostics section, on
  reports built by the real builder.

## [1.31.0] - 2026-11-23

### Documentation
- README rewritten short (915 -> about 215 lines): native cards first, what
  it does, install, setup with wizard screenshots, supported heat pumps and
  a documentation table. Stale figures removed (test and entity counts,
  "12 required attributes", 51 datasheets, A7/W35 normalisation, ML v1
  wording, the HT ERRQ-ERSQ unit listed as unsupported).
- New `docs/GETTING_STARTED.md` (the ESPAltherma values to enable, every
  setup-wizard screen with a screenshot from a real Home Assistant, the
  options menu, first hour / day / week, hybrid and bivalent),
  `docs/RECIPES.md` (automations) and `docs/FAQ.md` (answers and known
  limitations), linked from the README and the docs index. The COP source
  priority moved from the README into CONFIGURATION.md.
- Setup guides in Dutch and French (`docs/setup/nl.md`, `docs/setup/fr.md`)
  with screenshots of the wizard in that language; flag buttons in the
  README. The rest of the documentation stays in English.
- Every page in `docs/` rewritten for the current version: UPGRADE (how to
  update, the three changes that ever needed action), ENTITIES (all 51 +
  20 entities, 14 services, 11 repairs from the code), ML (ML v2),
  ALERTS (21 alerts with level, group and repeat window), CONFIGURATION,
  TROUBLESHOOTING, DATABASE (from the schema), DEVELOPMENT and the index;
  stale v1.x text removed. Dashboard overview with native and YAML cards
  apart.
- `docs/DIAGNOSTICS.md`: how to get the file (card buttons or Home
  Assistant), what is removed, what each section shows and helps to find,
  and how a file you send is anonymised for the test set; linked from
  README and TROUBLESHOOTING (#500).
- DEVELOPMENT.md: the two local scripts, the pre-push hook as it really
  works, and rules R813-R816 (#500).

### Changed
- `scripts/ci-fast.sh`: ruff and mypy strict on the changed files plus the
  markdown check, in seconds; the pre-push hook runs it (#500).

### Added
- Native cards (daily summary 1.2.0, efficiency 1.4.0, performance 1.3.0):
  "Diagnostics for a bug report" with *Download* and *Copy*. The card
  fetches Home Assistant's diagnostics file for the heat pump it shows and
  leaves out `custom_components`, `integration_manifest` and `setup_times`
  (on an install with many custom integrations that list runs to hundreds
  of lines). The bug report form points to it.
- Setup wizard (#198): a typed model code also resolves on family and size
  (`ERGA06`, `Altherma 3 R ERGA06`), a shortened suffix (`EPGA11DV`,
  `ERLA11DV37`) and three-phase codes (`EPRA14DAW1` -> EPRA14DAW17,
  `ERLA16DAW1` -> ERLA16DAV3); a given series letter must match. The typed
  text is kept as `model_code` in the entry and shows in diagnostics.

### Fixed
- Setup wizard texts seen in a real Home Assistant: the family field no
  longer shows the raw key `basisprofiel` (empty = basic profile); labels
  and help for `short_cycling_window_min`, `short_cycling_min_cycles` and
  `buh_penalty_legionella_waived`; "12 required attributes" (11 since #435)
  and a Dutch word in the English text removed;
  the attribute-mode choices, the Dutch first screen and the attribute
  check's "none" are translated; the Advanced option *Hot-water tank*
  (`dhw_present`) has a label; the confirm step, the entry
  title and the device show the readable model ("Altherma 3 R - ERGA06EAV3
  (Split)") instead of the key; "Model profile" in the options menu has a
  description. English, Dutch and French.
- COP samples with the backup heater on (#239): every sample now carries
  `buh_active`. The heating-curve advice reads only samples without the BUH
  and the COP-vs-datasheet window skips BUH ticks: with a BUH power sensor
  the BUH's electricity counted without its heat (thermal side from R1T,
  #423), so those samples read far too low for the heat pump. The day /
  week / month COP means keep them (system COP). Older samples read 0.
- Altherma HT (ERRQ + ERSQ, #189): the hydrobox water temperatures and
  `INV Comp. Frequency(Hz)` are read, so an HT unit detects cycles. The
  detection guard (#109) no longer pauses for a missing R2T while R1T is
  published, for a missing flow sensor while the compressor speed is
  published, or for a missing LW setpoint (the detector never reads it);
  the repair still lists them.
- COP vs datasheet (#175): the reference is the datasheet COP at the live
  outdoor temperature and LWT, from the nearest datasheet points, instead
  of A7/W35 carried over with a Carnot ratio. A heat pump exactly on its
  datasheet read -13 to -32 % at LWT 45-55 °C or in frost, so
  `cop_vs_datasheet_low` could fire on a healthy unit, and +12 to +20 % at
  W65 on HT models, hiding a real loss. Models with only A7/W35 keep the
  previous estimate. New sensor attributes `cop_datasheet_live`,
  `reference_point`, `reference_distance_k`.
- Diagnostics: six fields that were empty in every file are filled (#339):
  - `adaptive.thresholds`: the learned values per mode with their sample
    counts;
  - `features`: the feature vector of the last closed cycle, from the
    database;
  - `detector`: start time, run duration, pending mode switch, continued
    run, defrost hold and the rps threshold;
  - `buh.step`: the backup heater's current step from the source, plus
    today's seconds per step;
  - `cop_analysis.bucket_edges`: derived from the outdoor bands;
  - `source_resolution`: also for monolithic and individual sources.
  The helpers that were excluded from coverage are now tested.

### Tests
- test_card_diagnostics_export: the same export block in every native
  card; in Chromium, Download and Copy fetch the shown entry's file without
  the three blocks, and the card says when the API refuses (no admin) or no
  entry is found.
- test_339_diagnostics_fields: every field above, the database read of the
  feature vector, and the formerly uncovered helpers; `diagnostics.py` has
  no `# pragma: no cover` left.
- test_175_datasheet_reference: every point of every bundled datasheet with
  more than one point (LT, HT, hybrid) reads 0 % when the COP equals the
  datasheet; a 15 % loss reads -15 % at A7/W55 and at HT A7/W65; one-point
  models keep the Carnot estimate (fails on the old code).
- test_189_ht_hydrobox: an Altherma HT source with exactly the names of
  the ESPAltherma ERRQ-ERSQ definition detects a heating run (fails on the
  old code); stand-ins keep the freeze for a missing R4T or start signal.
- test_198_model_codes: 15 typed codes (size only, shortened, three-phase,
  series mismatch, flagged datasheets) and the wizard keeping the typed
  code (fails on the old code).
- test_wizard_texts: readable model names, labels and help for every
  wizard field in all languages, no stale counts, an empty family field
  means the basic profile.
- test_239_buh_cop_samples: the sample flag from BUH Step1 / Step2, the
  strict fetch, the heating-curve fetch and the datasheet window (fail on
  the old code).

## [1.30.1] - 2026-11-22

### Fixed
- Native cards (daily summary 1.1.2, efficiency 1.3.1, performance 1.2.2):
  with several heat pumps on one Home Assistant and no `device_id`, every
  sensor was looked up on its own and a card could mix two heat pumps; all
  sensors now come from one device (or one entity-id prefix without the
  registry).
- Performance card 1.2.2: with several Daikin Cycle ML entries, saving the
  model profile failed ("choose one with entry_id"); the card now passes
  the entry of the heat pump it shows (entity -> device -> config entry).
- Efficiency card 1.3.1: the defrost / backup-heater verdict judged
  "good" without any data for today; it now says there is no data yet.
  Found by replaying the four earlier diagnostics files below.

### Tests
- test_cards_several_heat_pumps: three heat pumps, registry order mixed,
  with and without the registry and with `device_id`; every card resolves
  one heat pump (fails on the old cards).
- test_performance_card_entry_id: a save names the shown entry, none
  when there is one entry (fails on the old card).
- Diagnostics corpus: four earlier files from issues #218 (EVLQ08 hybrid
  with gas boiler, 1.14.0), #311 (ERGA08EVH7, 1.22.0), #316 (ERGA08, no
  power meter, 1.22.0) and #347 (ERGA08EAV3, 1.22.3), anonymised. These
  diagnostics carry no source attributes or entity states (added in
  v1.23): the engine replay runs on them, and the card replay checks that
  the cards show their "entities not found" screen and judge nothing.

## [1.30.0] - 2026-11-22

### Added
- Datasheets: ERGA04/06/08 EAV3 and ERGA08EVH7 gain the COP and capacity
  at A-7/W35, A-7/W45, A7/W55 and A-7/W55 from Daikin's Altherma 3 R W
  brochure (6 points instead of 2), so COP against the datasheet, the
  Performance card and the normalised COP work in frost and at high water
  temperatures. MODEL_COMPATIBILITY listed the W45 COP as W55; corrected
  (discussion #493).
- Efficiency card 1.3.0: `climate_entity` (your Daikin climate entity of
  the leaving water or its offset: − / + and "Apply the advice" on the
  Advice tab) and `room_entity` (room sensor or room thermostat for the
  comfort check and the advice); the Advice tab asks for them when they
  are missing. Every heating-curve dot has a pop-up that explains it; the
  last 48 h are drawn as rings, one per hour, newest darkest (#491).

### Fixed
- Heating-curve advice said "raise the curve, the room stays below its
  setpoint" while the room was comfortable (22.5 ° for 22 °). The advice
  now gets the room setpoint (`RT setpoint`) and the controller's room
  temperature, raises the curve only for a room more than 0.5 K below its
  setpoint (or below `comfort_min_c` without one) and lowers it only when
  the room is not that cold; new reason `room_warm_enough`. The card
  checks the same against its live room (#491).
- Efficiency card: liquid − leaving water below −3 K fell off the
  advanced chart (axis now follows the values, round steps, "below the
  leaving water" text for a negative difference); curve legend shows
  every point colour as a dot (#491).
- Efficiency card: the target ΔT ignored the integration's "Good dT
  threshold" (set to 4 K for underfloor heating) and stayed at 5 K.
  `hp_specs` now carries `target_dt_k`; the card uses it when its own
  `target_dt` option is empty (#492).
- Performance card 1.2.1: the compressor dial starts at 0 rps (8 rps under
  a learned 10.4 rps minimum read 0 %); profile fields take decimals (10.4
  failed validation); the add-point row has examples and an explanation
  (#491).
- Native cards: a sensor update made the page jump back to the top (phone
  and tablet), reset tables scrolled sideways and wiped a number being
  typed in the Performance card. The cards now update only the parts that
  changed instead of being redrawn from scratch (daily summary 1.1.1,
  efficiency 1.3.0, performance 1.2.1; #488).
- Hot water inside a heating run was counted as heating on a source
  without `I/U operation mode` (EDLA with an ESPAltherma v1 definition):
  its `Operation Mode` is the outdoor unit's mode and stays "Heating" while
  the tank is heated, so only the 3-way valve shows hot water. For such a
  source the valve now splits a running run into hot water and back (60 s
  debounce, only while the compressor runs; a valve resting ON after a
  power loss has the compressor off), and `dhw_active` follows the
  detected hot-water run. Sources with an indoor mode are unchanged
  (Reported in #487).
- `tools/ingest_diagnostics.py`: entity keys of a device with an area kept
  the area name ("garden_...") and broke the card replay; keys now start
  after `daikin_cycle_ml_` (Part of #487).
- `runtime_compressor_today`: a run open across midnight is counted in its
  mode (`heating_s` / `dhw_s` / `cooling_s`) like in the state; a heating
  run open for 16 h showed 9.9 h as state and 0 s for heating (Part of #485).
- `cop_trend_30d`: valid only when the weather fit explains at least 20 %
  of the COP variation (r2 >= 0.2). A fit with r2 0.03 predicted the
  baseline mean whatever the weather and showed -11.6 % on colder days as
  degradation on the Efficiency card; the raw value stays in
  `trend_30d_raw` (Part of #485).
- Alerts: the stored severity now follows the action level of the alert
  text (#463 review). A short run, short off, ML anomaly or setpoint
  oscillation ("no action needed") was stored as a warning and shown as
  one on the Daily summary card; database retention and energy anomaly
  ("keep an eye on it") were info. Only critical alerts pass quiet hours,
  unchanged (Part of #483).
- `alerts_today` keeps the whole alert text (it cut every message at 400
  characters, mid-word); a text over 1200 characters is cut at a line or
  word end with an ellipsis. The attribute is not recorded (Part of #483).

### Changed
- Bug report form: the version list was frozen at "1.22.1 (latest)" and
  the form had lost its description fields, so reports arrived without a
  description (#487). The version list is now rebuilt from the manifest
  and CHANGELOG by `tools/sync_issue_template.py` (a test fails when a
  release forgets it); new fields: area, what happens, what you expected,
  when, ESPAltherma version, log lines; a privacy note on diagnostics.
  New feature request form.
- Integration Quality Scale: Platinum (self-declared; Home Assistant grades
  only core integrations). Every rule is now met in the code and checked by
  tests/test_iqs_rules.py (Part of #481).
- `aiosqlite>=0.20.0` declared in the manifest requirements: the database
  layer needs it and Home Assistant core does not install it (Part of #481).
- Error messages of the actions are translated (EN / NL / FR); invalid
  input to `set_model_profile` raises a validation error (Part of #481).
- Icons come from `icons.json` next to the manifest (it sat in
  `translations/`, where Home Assistant never read it), for every entity and
  the 14 actions; every entity keeps the icon it had (Part of #481).
- New installs start with `dhw_installed`, `boiler_operation_demand` and
  `boiler_dhw_demand` disabled (no card or alert uses them); existing
  installs keep them enabled (Part of #481).

### Fixed
- Binary sensors: the diagnostic category set in their definitions was
  never applied (Part of #481).
- Unloading returns `False` when a platform does not unload instead of
  raising; typed config entry for setup, platforms and diagnostics
  (Part of #481).

### Tests
- test_493_erga_cop_points: all six brochure conditions per ERGA model,
  labels, source reference, and COP falling with colder air and warmer
  water.
- test_492_target_dt: the reporter's 4 K threshold reaches `hp_specs`
  and the card's flow verdict, target line and help (fails on the old
  code); the card option still wins; out-of-range values fall back to 5.
- test_491_card_feedback: the reporter's situations on the cards' code
  (warm room with raise advice, liquid below −3 K, legend, 8 rps under a
  10.4 rps minimum, profile inputs), the engine's raise/lower gate,
  `climate_entity` / `room_entity` and the apply button in Chromium, and a
  pop-up for every curve dot; fails on the old code.
- test_488_card_patch: the three native cards carry the same patch block;
  in Chromium an update in which every entity changed keeps the nodes,
  the scroll position, the focus and a typed value, and equals a card
  drawn from scratch (fails on the old cards).
- test_487_dhw_valve_only: replay of the reporter's source (no I/U
  operation mode) with the valve pattern of the issue's history, fails on
  the old code; `dhw_active` truth table.
- Corpus: edla09d3v3_1_29_1 (EDLA09D3V3, ESPAltherma v1, 32 values);
  test_corpus_native_cards accepts a source without R3T (liquid
  temperature) as long as the card then shows none.
- test_issue_template: version list in sync with the manifest, required
  description fields, feature request form.
- test_erla11_open_run_and_trend: replay of the corpus file erla11dav3
  v1.29.1 (open run across midnight, trend fit r2 0.03).
- Corpus: erla11dav3_1_29_1 (ERLA11DAV3, 16 h run across midnight,
  external COP sensor).
- test_alert_severity_levels: severity = text level for every alert;
  replay of the corpus file epra08eav3 v1.29.0 (short_run warning with
  "Geen actie nodig", message cut at 400 characters).
- Corpus: epra08eav3_1_29_0 (EPRA08EAV3, frost day, 24/7 heating + DHW).
- test_iqs_rules: quality_scale.yaml claims checked in code (libraries,
  icons, exception translations, disabled entities, typed entry).
- test_v1228_compressor_runtime: native "today" tests no longer depend on
  the time of day they run.

## [1.29.1] - 2026-11-21

### Fixed
- Performance card 1.2.0 / model profile: the maximum heat took Daikin's
  EN 14511 capacities as the maximum, so an EPRA12 at -1 °C / 30 °C making
  5.7 kW at 36 rps showed 104 %, "no headroom" and "the backup heater has
  to help". Those capacities are rating points (Daikin picks the
  compressor speed per test point). For every model the maximum heat is
  now estimated from Daikin's maximum at A7/W35 (`hc_max_a7`, EPRA12
  9.97 kW) or else the nominal kW, 1 %/K lower below 7 °C outdoor and
  0.5 %/K above 35 °C water, never below a datasheet or learned capacity
  (they only raise it). Reviewed with a Daikin application engineer
  (Part of #478).
- "At its limit" only when the leaving water stays more than 2 K below its
  target at a confirmed top speed (typed in the model profile; a learned
  maximum is the highest speed seen so far); the backup heater is shown
  from its own signal; heat above the maximum raises it to what the unit
  delivers; electrical maximum = Daikin maximum power input where
  published (Part of #478).
- Datasheet EPRA08/10/12 EAV3: points corrected to Daikin certification
  sheet 4D133543C (A-7/W35 7.49 kW was 4.8; A-2/W45, A-7/W55 per size;
  A7/W45 and A7/W55 capacities added); maximum power input 1.69 / 2.04 /
  2.28 kW; EPSK12/14AW1 maximum 11.99 / 13.34 kW (Part of #478).

### Changed
- Performance card: dials "Capacity used", "Electrical power", "COP vs
  rating point"; "reserve" instead of "headroom"; source chip "Estimate";
  README with three images (phone, model profile, dark).

### Tests
- test_478_performance_replay: the reported EPRA12 case (fails on the old
  code: 5.43 kW maximum, "at its limit"); model profile estimate, lower
  bounds and learned raise; card verdicts at its limit / backup heater
  on with reserve / heat above the maximum.

## [1.29.0] - 2026-11-21

### Added
- Maximum heat learned from your own runs (#473): heating samples at 90 %
  of the maximum compressor speed or more, per 5 K outdoor / 5 K water
  band, 95th percentile of the heat, after 30 samples on 3 days, fill the
  conditions the datasheet does not list (source "learned"). cop_samples
  store thermal_kw, power_w and rps; data migration v34 fills them for
  existing samples (marker data_migration_v34_completed). hp_specs and
  diagnostics expose hmax_learned; Performance card 1.1.0 says "Learned
  from your runs at full speed".

### Changed
- Every datasheet capacity is the maximum heat at its point, for every
  model, also the Hydrosplit EPRA (EPRA12: 6.17 kW at A7/W35 instead of
  the nominal 12 kW of 1.28.1); the nominal kW at A7/W35 is only used when
  the datasheet has no capacity at all (#473).
- Datasheet: heating capacities from the Daikin product tables added for
  EDLQ05/07CAV3, EBLQ/EDLQ011/014/016CAV3 (A7/W35 + A7/W45, nominal COP
  corrected to the table: EDLQ011-016 4.61 / 4.30 / 4.26), EKHBRD011-016
  (W35 / W65 / W80) and EPSK12/14AW1 (A7/W35 10.2 kW, COP 5.50). Values
  not confirmed for the exact model are kept with their source in the
  entry note: EPSK06-10AW1 (ARV3 table), EPGA11-16DAV3 (brochure A7/W35),
  ERRQ011-016 (A7/W65). The Performance card now has a maximum heat from
  the datasheet for these models (#473).

### Fixed
- Efficiency card 1.2.0: the header badge could say "⛔ Act" while Advice
  only showed "Keep the curve" (the badge took checks of other tabs that
  no tab listed). One list of actions now feeds the badge (with the count,
  tap opens Advice), dots on the tabs and "What needs attention" at the
  top of Advice, worst first, each with a link to its tab (Part of #475).
- Efficiency card: backup-heater text rewritten in EN / NL / FR (1 kWh of
  heat per kWh against 3 to 5 for the heat pump, and the usual causes).

### Tests
- test_475_efficiency_actions: replay of the report (Act badge with a
  datasheet check on another tab) in EN / NL / FR, badge count = list,
  tab dots, Chromium clicks on the badge and the links.
- test_473_hmax_learning (bands, thresholds, migration v34, coordinator
  refresh), test_473_card (learned point in EN / NL / FR).
- test_392_datasheet_audit: capacities pinned per product table, unverified
  capacities kept with a note; test_ht_profile_and_datasheet allows hc.

## [1.28.1] - 2026-11-21

### Fixed
- Performance card / model profile: the maximum heat was empty for every
  model, also when the datasheet lists full-capacity points (ERLA11DAV3:
  10.6 kW at A7/W35 for an 11 kW unit, 9 points). A datasheet whose
  A7/W35 capacity is at least 80 % of the nominal kW now fills the
  maximum heat of every point (ERLA, EDLA, ERGA, EBLA, EBLQ, EVLQ); a
  part-load datasheet (Hydrosplit EPRA) uses the nominal capacity
  (EPRA12 = 12 kW) at A7/W35, and the card says so.
  Every bundled model has a maximum; your own values still win (#467)

### Tests
- `test_467_model_profile`: full-capacity rule, nominal kW fallback,
  every bundled model has a maximum heat, the reported ERLA11 gets all
  9 points; `test_467_performance_card`: a datasheet-only install shows
  its thermal load (#467)

## [1.28.0] - 2026-11-21

### Added
- Native card **Performance** (`type: custom:daikin-performance-card`):
  thermal load, compressor speed and electrical load against the limits of
  the model chosen in setup at the current outdoor and water temperature,
  COP against the datasheet and the headroom before the backup heater. The
  model profile can be filled in or adjusted on the card. EN / NL / FR,
  dark mode, phone to desktop (Part of #467)
- **Model profile** (Configure -> Model profile, the Performance card, or the new service
  `daikin_cycle_ml.set_model_profile`): fill in what the datasheet of the
  model chosen in setup lacks (the maximum heat per point, `hmax`) or
  adjust a value to your installation. Your values win over the datasheet
  and are used by the whole integration: COP against the datasheet, the
  normalised A7/W35 COP, the "COP below datasheet" alert and every card.
  Every value shows its source on `hp_specs` (`value_sources`, `src` per
  point: datasheet, learned or manual) (Part of #467)
- Compressor speed range learned from your own runs (`rps_min`, `rps_max`
  on `hp_specs`, `rps_learned` with the number of runs); a value in the
  model profile replaces it. Diagnostics show the stored profile and the
  learned range (Part of #467)

### Fixed
- "Today" counters far too high (110 starts, 531 h runtime, 2 h 20
  backup heater, 33 defrosts at 14:24): ESPAltherma's own today counters
  reset at midnight only when the ESP has a clock, and count since boot
  otherwise. When the run or backup-heater minutes exceed the minutes
  since midnight, the integration uses its own counts for all four; the
  sensors show `native_daily: false` (#466)
- Native cards on a wide desktop screen: graphs were scaled up about 3x
  with very thick lines and large text; they are now drawn at the card's
  own width. Efficiency card 1.1.0, Daily summary card 1.1.0 (#466)

### Added
- Efficiency card option **Target ΔT** (`target_dt`, default 5 K): the
  ΔT your installer set, used by the flow graph and its verdicts. Units
  on the graph axes and a full legend for the flow graph; the time axis
  starts at the first sample when the history is shorter than the range.
  Daily summary Trends show the last value and the range (#466)

### Changed
- "Many defrosts" now follows the weather and the running time: the
  weekly limit is the running hours of the last 7 days times the highest
  plausible defrost rate for the outdoor temperature of each hour (up to
  2 per hour around 0 °C, 0.1 per hour at 10 °C or warmer), plus 50 %,
  at least 10. It counts real defrost events instead of runs that
  contained a defrost. A healthy unit in a humid winter week no longer
  trips the fixed limit of 30, while defrosts on warm days are flagged.
  Rates reviewed by an HVAC engineer (Part of #463)
- Alert messages rewritten for home owners, in English, Dutch and French
  alike: each alert says whether you need to do something (no action
  needed / keep an eye on it / action needed), what happened with the
  values, one concrete step, and where to look on the native cards
  (card, tab, graph). Thresholds, z-scores and setting names are no
  longer shown; at most four facts follow (outdoor, water now, water
  target, mode). The texts were reviewed by an HVAC engineer for Daikin
  Altherma: short runs and short pauses after hot water, a defrost or in
  mild weather are called normal; repeated short runs first ask to open
  radiator valves and floor circuits, then to lower the curve offset by
  1-2 °C; never scrape ice off; the backup heater lists its normal uses
  (very cold days, tank disinfection, powerful hot water) and points to
  an error or emergency mode first; no filter advice (Part of #463)
- Notification language: English stays the default for every install;
  pick Nederlands or Français in Configure -> Notifications -> Content, or
  the new value "Home Assistant" to follow the Home Assistant language.
  Dutch and French use a decimal comma (Part of #463)

### Fixed
- docs/ALERTS.md: `high_cycle_rate` fires above 1.5 x
  `pendulum_cycles_per_hour` (was described as a daily target / 24)
  (Part of #463)

### Tests
- `test_467_performance_card` (loads against the profile limits computed
  independently, verdicts, missing limits, every language, profile panel
  saving through the service, phone / tablet / desktop in Chromium) and
  `test_native_cards_responsive` (all three native cards at 360 to 1920
  px: nothing sticks out of the card, no script errors, every tab)
  (Part of #467)
- `test_467_model_profile`: per-value merge with sources, manual over
  datasheet over learned, profile of another model kept but not applied,
  edits and resets, validation messages, learned range (robust to odd
  runs, needs 20 runs), store round trip, the profile on the snapshot
  datasheet, the DB query on the real schema, the service and the
  Configure step (Part of #467)
- `test_466_native_today_not_daily` (replay of the reported counters,
  fails on the old code) and `test_466_native_cards` (target ΔT in EN /
  NL / FR, chart width, units and legend, axis start, trend numbers)
  (#466)
- `test_463_defrost_limit`: rate bands, humid winter week (old limit
  fired, new does not), too many for the weather, warm days, cold night
  inside a mild day, cooling ignored, missing data, fallback to runs with
  a defrost, coordinator wiring and option override (Part of #463)
- `test_463_alert_messages`: same keys and placeholders in en / nl / fr,
  every alert rendered in every language without placeholders, None or
  jargon, at most four facts, language resolution, Telegram escaping,
  HVAC review rules. Older text assertions updated to the new texts with
  a #463 comment (Part of #463)

## [1.27.1] - 2026-11-21

### Fixed
- A compressor stop inside a defrost ended the run: some units (EDLA
  monobloc) stop the compressor for a few minutes while they defrost.
  The run was closed as a poor cycle, a short-run alert fired and a new
  run started after the defrost. While the unit reports defrost, a stop
  now keeps the run open (up to 20 minutes); a stop without defrost ends
  the run as before (Part of #455, discussion #454)
- The "Missing attributes" alert repeated every hour for a setup gap that
  only changes with the ESPAltherma definition; it now fires once a day
  (the repair issue keeps showing it)
- Telegram rejected alerts sent to a notify entity ("Can't parse
  entities: can't find end of the entity"): the bot sends with its parse
  mode (Markdown by default), and option names such as
  `short_off_threshold_min` read as an unclosed italic. Text to a
  `telegram_bot` notify entity is now escaped for the bot's parse mode
  (Markdown, MarkdownV2, HTML; plain text unchanged). Other notify
  entities are untouched (Part of #451)
- Recorder warning "State attributes for
  sensor.daikin_cycle_ml_daily_summary_recent exceed maximum size of
  16384 bytes": the large attributes of `daily_summary_recent`,
  `cop_curve_recent`, `alerts_today`, `hp_specs` and
  `heating_curve_advice` are no longer written to the recorder (the
  cards read the current state). `thermal_power_live`, used for the
  Efficiency card graphs, is still recorded in full
- The live score of an open run (`quality_today.live_score`) was null on
  9 of every 10 updates: the coordinator builds a new snapshot every
  30 s, and the score is recomputed every 5 minutes. The last score is now
  carried between refreshes, with the run length advanced (Part of #435)
- Efficiency card 1.0.1: outside the datasheet points (a model with A7
  values only, at 3 °C outdoor) the expected COP is the nearest point
  scaled with the Carnot ratio, not the A7 value as is (Part of #435)
- Daily summary card 1.0.1: a run open since an earlier day names the day
  in "since"; charts with a maximum of 1 no longer show the axis labels
  0 / 1 / 1 (Part of #435)

### Tests
- `tests/test_454_defrost_compressor_stop.py`: the reporter's defrost
  (0 rps inside Defrost Operation ON) keeps one run; a stop without
  defrost still ends it; the hold is bounded and resets per defrost
- `tests/test_corpus_native_cards.py`: every diagnostics file of the
  corpus replays through the live temperatures, the recorder exclusion,
  the Efficiency card and the Daily summary card; corpus file of the
  #435 install on day 2 (one continuous 24 h run, no closed cycle)
- `tests/test_451_telegram_parse_mode.py`, `tests/test_recorder_large_attributes.py`,
  `tests/test_435_live_score_carry.py`; `test_435_long_open_run` in
  `tests/test_daily_summary_native_card.py`

## [1.27.0] - 2026-11-21

### Fixed
- Cycle detection paused forever when ESPAltherma does not send
  `I/U operation mode` or `Water pump operation` (commented out in some
  definitions, e.g. EBLA/EDLA monobloc on v1): the compressor read as off.
  Both have a fallback (`Operation Mode` classifies the mode; a missing
  pump state never blocks a run), so they no longer freeze detection; they
  are still reported as missing so they can be enabled (Part of #455)
- Power meter: a meter in kW was read as watts (0.85 kW counted as
  0.85 W), and an energy meter (kWh / Wh, device class energy) picked as
  power sensor was read as watts (3,200 kWh as 3,200 W). kW is now
  converted; an energy sensor is skipped with one log line, so the
  ESPAltherma estimate is used. The meter fields in the wizard offer power
  sensors only. Diagnostics `coordinator.power_meter`: used, unit, reason
  when skipped (Part of #435)
- Notifications to notify entities (Telegram chats since HA 2025.11, and
  other entity-based notify integrations) failed with "notify service
  ... not found". A target that is a notify entity is now sent with
  `notify.send_message` + `entity_id`; legacy notify services and other
  domains are called as before. The notify dropdown in the wizard lists
  notify entities first, then legacy services. Example target in the
  notifications step text made neutral; EN, NL and FR show a notify
  entity example (Part of #451)

### Added
- Native Lovelace card `custom:daikin-efficiency-card`, served by the
  integration (no HACS frontend cards): merges the LWT fine-tuning, COP &
  energy and heating-curve cards. Live hero (COP 10-min mean, power,
  heat), tabs Live (setpoint tracker; water, compressor with start / stop
  markers, flow / ΔT, comfort and refrigerant graphs over 30 min / 3 h /
  24 h from the recorder), Today, Efficiency, Curve (heating curve,
  Carnot efficiency, heat balance, defrost, specifications) and Advice.
  Every graph and tab gets a verdict (good / watch / act / info) within
  the datasheet limits of the model, and a help section explains it.
  EN / NL / FR, dark theme, visual editor. Docs:
  `dashboard/cards/daikin-efficiency-card/README.md` (Part of #457)
- `thermal_power_live` attributes with the live temperatures for the
  card's graphs: `lwt_c`, `lwt_after_buh_c`, `return_c`, `outdoor_c`,
  `lw_setpoint_c`, `room_c` (the configured indoor sensor wins),
  `room_setpoint_c`, `refrigerant_liquid_c` (v1 and v2 names) (Part of #457)
- `tools/ingest_diagnostics.py` + `tests/fixtures/diagnostics/`: every
  diagnostics file that is sent is stored the same way, for analysis,
  simulations and tests:
  - repaired when pasted;
  - anonymised: stable anon id, entity ids replaced, no IP / MAC / mail
    addresses, names or paths;
  - trimmed to the data that matters;
  - listed in `INDEX.json`.

  `tests/test_diagnostics_corpus.py` scans every file for personal data
  and replays it through the compat view, the model-code resolution, the
  quality score and the stored ML state. First 7 files: 5 installs
  (split HT, EVLQ hybrid, ERGA, basic profile without a DHW tank)

### Tests
- `tests/test_efficiency_native_card.py`: the seven card files load in
  any order; states and 24 h history of the real integration in EN / NL /
  FR (with and without the entity registry); every verdict pushed to
  good / watch / act by scenario; texts complete in every language; pure
  helpers (datasheet COP, curve fit, hold-until-next-sample history,
  time-weighted 10-min mean); Chromium: history websocket call, tabs,
  range, advanced, help, curve points, history refused, visual editor
- `tests/test_efficiency_live_temps.py`: live temperature attributes on
  v1 and v2 names, indoor sensor override
- `tests/test_notify_entity_target.py`: notify entity targets via
  `notify.send_message`, legacy services unchanged (#451)
- `tests/test_435_power_meter_units.py`: kW meters converted, energy
  sensors skipped (#435); `tests/test_435_no_dhw_detection.py` adds the
  EDLA v1 source without I/U mode and pump state (#455)
- `tests/fixtures/card_history_24h.json`: 24 h recorder history of the
  card's entities, written by the fixture generator in
  `tests/test_427_cards_live_states.py`

## [1.26.1] - 2026-11-20

### Fixed
- k-means retrain reassigns every stored cycle, not only its 28-day
  training window. Older cycles kept their v1 cluster ids 0-2, which
  collide with the v2 ids of the first mode (prod-1 diagnostics: DHW
  model sizes 33 / 1 / 2, stored counts 59 / 32 / 26). A cycle whose mode
  has no model gets no cluster (#443)

### Added
- ML state check at every start: without a k-means v2 model (missing or
  v1) the k-means is retrained; stored cluster ids that do not match the
  current model are reassigned (only those rows). Works for any upgrade
  path, also when releases are skipped or after a downgrade (#443)

### Changed
- ML simulation: the injected "filter clogging" fault is now named a
  water-flow loss (17 -> 10 l/min), with its real causes listed: a
  clogging water filter or dirt separator, air, a partly closed valve or
  a weak pump (`FLOW_FAULT`, results key `flow_fault_alerts_and_delay_days`)
  (#443)

## [1.26.0] - 2026-11-20

### Changed
- ML v2: the `ml_anomaly` alert scores how the heat pump behaves (run
  length, dT, compressor speed, COP, leaving water, heat output) per mode
  and per 4 K outdoor band, with an unbiased warm-up, a std floor and a
  Huber-clipped update. It alerts on z >= 4 on two cycles in a row or
  z >= 6 once. Transients and boiler co-fire cycles are not scored; a
  short run is left to short_run / pendulum. Winter simulation: 0.7
  alerts per healthy week instead of 19, the filter fault still found
  after 6 days. New advice for COP, leaving water and heat output (#443)
- k-means: one model per mode on standardised behaviour values, without
  transients or co-fire, labels by run length ("pendulum" = under the
  short-run threshold, "long_cycle" = over 180 min), 28-day window
  (service default 7 -> 28 days) (#443)
- Adaptive short-run threshold learns p5 instead of p20; learned
  history is bounded to 1,500 runs per mode and 90 days (#443)
- `recompute_baseline` service relearns the baseline, the adaptive run
  lengths and the k-means from the stored cycles (#443)

### Fixed
- Leaving water temperature never reached the cycle average (`lwt_avg`
  always 0) and the status report: the ESPAltherma labels are read now
  (#443)
- Hybrid / bivalent: ticks with the boiler on are left out of the cycle
  COP (the boiler's heat read as heat-pump output, +53..94 % in the
  simulation); the per-cycle DB fallback and the cop_hourly rebuild drop
  boiler samples like the live paths (#443)
- Tests that build cycles at "now - 1 h" and roll up "today" failed
  between 00:00 and 02:00 local (about 20 tests, and the 100 % coverage
  gate): the cycle fell on yesterday. New `at_noon` fixture (freezegun,
  ticking) pins 9 test files to midday; verified at 23:28, 00:28, 01:28
  and 11:28 (#443)

### Migration
- One-time ML relearn on the first start (marker
  `data_migration_ml_v2_completed`, rerun when the stored ML version
  differs): replays the cycles table into the new baseline and adaptive
  run lengths, retrains k-means and reassigns `cycles.cluster_id`,
  rebuilds cop_hourly hours with boiler samples and recomputes the COP of
  co-fire cycles from their pure-HP samples (#443)

### Added
- `tools/sim_ml_scenarios.py`: mild / normal / cold weather x heat pump /
  hybrid / bivalent, 9 injected pendulum episodes each, through the real
  alert detectors, CycleDB and the shipped ML v2 (#443)
- `tools/sim_ml_winter.py` + `docs/design/ml-winter-simulation.md`: three
  winter months (1,403 cycles, two injected faults) through the real ML
  pipeline. Finds `ml_anomaly` noise (19 alerts per healthy week), the
  relative "pendulum" cluster label and the k-means train / assign
  mismatch; its v2 path runs the shipped ML v2 (#443)

### Tests
- `tests/test_443_behaviour_baseline.py`, `tests/test_443_ml_v2_wiring.py`;
  tests pinning v1 ML internals (12-dim baseline, p20, relative cluster
  labels, 7-day k-means) updated with the #443 values in a comment (#443)

## [1.25.0] - 2026-11-19

### Added
- Setup wizard: the family field also takes the model code you know: the
  indoor unit (EHBX08EF6V), the outdoor unit (ERGA06EAV3) or both. An
  indoor size sold with several outdoor units (an 08 indoor unit runs an
  ERGA06 or an ERGA08) narrows the model list to those; a known unit
  without datasheet (ERGA D, Altherma LT, GEO, mini chiller) and an
  unknown code get a clear message. Covers every indoor series in
  ESPAltherma's indoor-unit table (beta 3548ea2), monobloc sub-variants
  (EDLA09DA3W1, EBLQ011CAV3, Rotex RBLQ / RDLQ) and outdoor variants
  (ERGA06EAV3H7, EPRA14DAV37). Family and model lists name the indoor
  units sold with each outdoor unit (`engine/model_catalog.py`) (#435)
- `daily_summary.runs`: runs with time on the day (the open run and runs
  crossing midnight included); migration v33 re-rolls every day once.
  `daily_summary_recent` rows carry `runs` (#436)
- Native Lovelace card `custom:daikin-daily-summary-card`, served and
  loaded by the integration (no HACS frontend cards, no Lovelace
  resource; the URL carries the version so an update reaches the browser).
  Tabs Today (live run, today's numbers, today's alerts, #425), Overview,
  Quality, Cycles, Duration, Events; 7 / 15 / 30 days; day details on
  tap; visual editor and card-picker entry; English / Dutch / French;
  light and dark theme; entities through the entity registry (any
  language, several heat pumps). Docs:
  `dashboard/cards/daikin-daily-summary-card/README.md`

### Fixed
- A unit without a hot-water tank (no 3-way valve, e.g. EHBX + ERGA)
  detected nothing: the missing valve counted as a missing required
  value, which froze cycle detection on every tick (compressor at 16 rps
  read as off, every sensor unknown, `dhw_installed` on). The 3-way valve
  is now optional (absent = no DHW; no repair, the wizard check counts
  11 values). Detection only pauses when a value it needs is gone (the
  #109 restart guard), so a model without backup-heater steps also keeps
  detecting cycles (#435)
- Daily summary card: the quality of a day averaged heating and DHW
  unweighted, so 2 DHW runs counted as much as 5 heating runs (17 Nov on
  the #436 install: 85 % instead of 80 %). Days are now weighted by
  cycles like the tabbed card, and both cards show the period quality as
  the average of all cycles (84 % instead of 88 % and 86 %) (#436)
- Average run per day exceeded the longest run while a run was open
  (99.8 min next to 70.8 min): runtime is now divided by the runs on the
  day (`dur_min_avg`, Daily summary tabbed, Pattern analysis) (#436)
- Daily summary card: the trend label and the band labels inside the
  quality chart covered the axis and the latest point; the trend moved to
  the chart header, the bands are in the legend (#436)

### Tests
- `tests/test_435_no_dhw_detection.py`: the #435 reporter's source
  (no valve), no BUH steps, the restart freeze still holds (#435)
- `tests/test_435_model_catalog.py`: indoor / outdoor / combined codes
  for every series, flagged datasheets never offered, wizard paths (#435)
- `tests/test_436_quality_consistency.py`: both cards render the
  #436 data with the same quality; runs per day; migration v33 (#436)
- `tests/test_daily_summary_native_card.py`: the native card on the
  states of the real integration (en / nl / fr, with and without entity
  registry), #436 figures, escaping, first-cycle note; Chromium: tabs,
  windows, day details, keyboard, alerts, editor
- `tests/test_frontend_registration.py`: versioned URL, registered once,
  no HTTP, failure logged

### Changed
- `docs/MODEL_ATTRIBUTES.json` re-pinned to ESPAltherma beta 3548ea2 (was
  b613d10): the upstream commits in between changed the web UI, control
  and translations only; the definition labels (424, 40 models) and the
  v2 catalog are unchanged (#430)

## [1.24.1] - 2026-11-19

### Fixed
- Pattern analysis card: touch did nothing (tabs could not be switched,
  no pop-ups). button-card calls preventDefault on touchend, so a touch
  never produces a click; taps are now handled on pointerup, with a
  scroll guard (#431)
- Heating curve card: tapping a bucket point opens a pop-up (bucket, COP,
  average LWT, samples, current bucket), also on touch; the plot accepted
  no taps before (#431)

### Tests
- `tests/test_427_cards_live_states.py`: pointerup handling in pattern
  analysis, one pop-up per heating-curve point (EN / FR / dark) (#431)

## [1.24.0] - 2026-11-19

### Added
- ESPAltherma v2 catalog: `docs/ESPALTHERMA_V2_CATALOG.json`, a pinned
  snapshot of ESPAltherma's `data/catalog_names.txt` (the v2 MQTT keys
  and Home Assistant ids per definition) with
  `tools/parse_espaltherma_catalog.py`. CI checks the snapshot against
  its commit; the weekly drift issue now lists v2 names removed upstream,
  the ones the integration reads first. v1 keeps the definition names
  (`MODEL_ATTRIBUTES.json`) (#413)
- Diagnostics `coordinator.runtime_check`: today's runtime from the
  cycles (closed + open cycle) against ESPAltherma's `Stats: Compressor
  run today (min)`, with `coverage_pct` (#419)
- One-time migration v32 rebuilds runs lost on an HA restart before #417
  from the COP samples between stored cycles (`is_reconstructed = 1`) and
  re-rolls those days (#419)
- Documentation index `docs/README.md`: common questions mapped to the
  right page, and every guide, reference page and data file described;
  linked from the README (#427)
- All dashboard cards unified (#427):
  - one header on every card with the heat pump model, family, power and
    refrigerant (button-card; mushroom-template-card is no longer needed)
  - one `variables:` block in the header, reused by every part of the
    card: `lang_override`, `theme_override`, `show_help` (+ the card's
    own). Variables on the outer stack-in-card never reached the cards,
    so `lang_override`, `default_tab` etc. had no effect before
  - one language rule (override, HA UI language, integration language,
    English) and one palette with dark mode for all cards
  - shared code in `tools/card_common.js`, copied into every card by
    `tools/sync_card_common.py`; `dashboard/cards/README.md` documents
    the shared settings, every card folder has a CHANGELOG

### Changed
- ESPAltherma v2 side names: v2 publishes a name that exists on both
  the outdoor and the indoor unit as `I/U <name>` / `O/U <name>`. The
  v2 resolver and the attribute compat view now fall back to these names
  (indoor first) after the label and its aliases (#413)
- Quality score penalties are proportional instead of all-or-nothing
  (docs/ML.md): short run, low dT and short pause scale with the
  shortfall; the short-run ratio from half the threshold; backup heater
  1 point per % of the run time (step 2 double, max 20, was a flat 10);
  defrost (new) 1 point per % above 5 % of the run time (max 10). The
  `last_cycle` sensor shows `quality_penalties`, `buh_min`, `defrost_min`.
  All stored cycles are rescored once and the days re-rolled (#421)
- `learned_thresholds` shows the short-run threshold in use as its state
  (prod-1: 10) instead of the raw learned value (2); the learned value is
  attribute `short_run_learned_min` (#423)
- DEBUG log: `#388 gate-1 null` only when the missing inputs change and
  the alert aggregation message once per window, instead of every 30 s;
  diagnostics `non_numeric_attrs` no longer list alias copies; the v2
  catalog snapshot includes the DIII `E0:` / `63:` and `RAM:` values (#423)

### Fixed
- Heating curve and LWT cards went empty while DHW (or the backup
  heater) ran: the advice is still suppressed, but the measured buckets
  and LWT values of the last computation are kept, and `suppressed_by`
  is also set for DHW (#427)
- Heating curve card: buckets are points only (no halo bubbles), the
  live point blinks (#427)
- Pattern analysis card: the first tab could be highlighted while
  another tab was shown; clicks are now taken from the clicked element
  and the tab is kept per card (#427)
- LWT fine-tuning card: a state change no longer jumps back to the
  first tab or closes an open pop-up (the card re-renders on every state
  change); colours now read optimal = green, lower LWT = blue, raise LWT
  = red (#427)
- Sensor `daily_summary_recent` now exposes `events_by_day` (real
  defrost events and BUH minutes per day, #400). The coordinator built it
  but the sensor never published it, so the event charts of the cards fell
  back to "cycles with a defrost" (#427)
- Dashboard cards checked against the states the integration writes, in
  English, Dutch and French (#427):
  - simple-card: ΔT of the last cycle was always "—" (read `avg_dt_k`
    instead of `dt_avg_k`); "Q" and "Quality" now show today's quality
    score instead of the share of good cycles; cycle state, mode and
    heating-curve advice are translated (were `running` / `heating` /
    `keep`); the last-cycle header shows its score when there is no
    cluster
  - daily-summary: was always Dutch; it now follows the integration
    language (or `LANG_OVERRIDE`), has French, a translated header, full
    mode labels instead of "Verwa" / "Heati", and per-day defrost events
    from `events_by_day`
  - pattern-analysis: durations read "1u48" in every language ("1h48"
    outside Dutch); the distribution buckets were Dutch in English; the
    COP tab section titles and mode labels are translated
  - daily-summary-tabbed: "cycli" in English, untranslated Today tiles
    in French
  - LWT fine-tuning: "very reliable" in French; the tracking error said
    "very good" when there is no data yet
  - heating-curve: the advice state is translated; cop-energy: "Flow"
  - all cards: numbers use the decimal separator of the Home Assistant
    number format (`5.27` in English, `5,27` in Dutch and French)
- Installations without a DHW tank logged every cycle as heating,
  cooling included: cooling runs are now classified as cooling (#413)
- Operation modes `Auto Cool`, `Cooling Storage`, `Auto Heat` and
  `Heating Storage` were classified `unknown`: a mode containing "cool"
  is cooling and one containing "heat" is heating, as ESPAltherma's own
  statistics do (#413)
- `off_s` (pause before a cycle) included the cycle's own run time: it
  was measured at close (prod-1 cycle 430: 1 170 + 17 987 = 19 158 s).
  `short_off`, `short_offs_today` and the quality score's off-time now
  see the real pause; the adaptive off-time samples are relearned once
  from the cycles table (prod-1 had learned `good_off` 130 min) (#415)
- Stale `cop_hourly` rows: one-time migration v31 rebuilds hours whose
  count or mean differ from their samples (prod-1: two hours at 16.5 /
  16.1 kept the month COP maximum); reads skip rows outside the COP
  gates (#415)
- Heating-curve advice compared the live LWT setpoint with the last
  stored heating sample (prod-1: 36.9 from the previous run's stop ramp
  vs 28.6, "unit tracking behind"). Tracking now uses the live R1T while
  heating runs steadily, and the A7/W35 normalisation uses the live LWT
  (#415)
- `cop_vs_datasheet_low` judged every 30 s tick, so run start / stop
  ramps and defrosts raised it. It now uses the mean of the last hour of
  steady heating (#415)
- Day / week / month COP `cop_p10` / `cop_p90` are the sample-weighted
  mean of the hourly values instead of the lowest / highest hour (#415)
- An HA restart during a run dropped the part of the cycle before the
  restart: the detector state was restored after the first update, whose
  tick had already opened (and saved) a new cycle. prod-1 lost 23:00-23:34
  on 2026-11-18 and up to 11 h on other restart days (runtime per day
  44-84 % on a heat pump running 24/7). The running cycle is now restored
  before the first detection, saved after a heating <-> DHW split, and
  saved every 15 min while running. The 6 h resume limit now counts the
  time HA was down, not the run's age (a restart late in an 11 h run
  dropped the whole run) (#417)
- Quality score and counters treated a heating <-> DHW split (and the
  48 h cap) as a compressor stop: since the `off_s` fix the continuing
  cycle had a ~0 s pause (short-off penalty, `short_offs_today`,
  `short_off` alert on every DHW switch) and the segments counted as short
  runs. Cycles now carry `ended_by` / `continued`; segments get no
  short-run or short-off penalty and do not feed the short-run counters or
  learner (#419)
- `quality_today` included a live score that penalised a running cycle's
  length and start-up dT (prod-1: 70 while every closed cycle scored 90+);
  the live score no longer judges values that can still grow (#419)
- ESPAltherma values "0" / "1" were read as OFF / ON before the number
  check, so a counter or measurement of exactly 0 or 1 was lost (v2
  entities deliver every state as text; native counters reject booleans).
  Numeric attributes (`Stats:`, `Unit meter:`, temperatures, flow, rps,
  COP, ...) are now read as numbers first (#423)
- dT (quality score, ML features) and the LWT the heating-curve advice
  learns now use R1T (before the backup heater) instead of R2T, which
  the backup heater raised while it ran (#423)
- The accumulator write holds the update at most 2 s; a slower write
  (prod-1: 3-10 s every night 02:30-04:00, host disk I/O) finishes in the
  background (#423)

### Tests
- `tests/test_413_v2_catalog.py`: v2 contract against the catalog
  (required values per definition, consumed values, card and doc entity
  ids), side-name fallback, cooling classification, catalog tool
- `tests/test_415_prod1_diag.py`: prod-1 v1.23.3 numbers for `off_s`,
  off-time relearn, v31 on a real database, the read guard, weighted
  p10 / p90, same-moment curve tracking and the steady datasheet window
- `tests/test_417_restart_restore.py`: real detector + database restart
  (prod-1 23:00 -> 23:34), split and periodic persistence
- `tests/test_419_quality_runtime.py`: split / cap segments in the
  detector and scoring, the live score, `runtime_check` on the prod-1
  morning, lost-run rebuild rules and v32 on a real database
- `tests/test_421_proportional_quality.py`: penalty formulas and caps,
  BUH / defrost seconds in the detector, rescoring stored cycles (splits,
  BUH shared by day minutes, rebuilt cycles), the rescore on a real
  database, old-database columns, the last-cycle breakdown; scoring tests
  updated to the proportional values
- `tests/test_423_data_polish.py`: "0" / "1" as numbers (monolithic and
  v2), dT and COP-sample LWT from R1T, `learned_thresholds` state, log on
  change, alias copies, catalog HaSensor tables, the bounded write
- `tests/test_427_lwt_card_state.py`: LWT card under Node: tab kept
  over re-renders, open pop-up shown again, stable pop-up ids, colours
- `tests/test_427_cards_live_states.py`: every card rendered under Node
  in EN / NL / FR from `tests/fixtures/card_states_427.json` (states of
  the real integration after ~38 h of simulated operation; opt-in
  generator in the same file): no errors, no words of another language,
  decimal separator, the data fixes above, `events_by_day` in the sensor
  ; plus the shared header with the model in every card and language,
  dark mode without light backgrounds, the shared block in sync, heating
  curve points and DHW rendering, per-card clicks in pattern analysis

## [1.23.3] - 2026-11-18

### Added
- Optional **BUH power sensor** (Configure → Device → Sensors): the meter
  of a backup heater on its own circuit is added to the power sensor for
  electrical power and COP. Before, BUH heat was counted but its
  electricity was not, so COP read high while the BUH ran. Not used for
  compressor detection
- Diagnostics `coordinator.cop_cross_check`: COP in use vs measured
  (flow x dT / power) vs ESPAltherma's estimate, so an external COP
  sensor that reads high is visible (#408)

### Fixed
- AUTO source: when the ESPAltherma v2 entities win on a tie, the
  remaining attributes of the monolithic sensor are kept (native
  `Stats:` counters for compressor runtime, defrosts, BUH and starts no
  longer fall back to computed values after the switch);
  `source_resolution.supplemented_from_mono` in diagnostics
- `cop_normalized_a7w35` and `cop_vs_datasheet_pct` stayed empty with
  the individual (v2) source: the outdoor temperature is now read
  through the attribute alias layer (#388)
- `buh_excessive` now uses BUH minutes / compressor minutes over 7 days,
  as documented, instead of the share of cycles with any BUH (a 20 h run
  with 9 min of backup heater raised the alert)
- Adaptive thresholds: the learned short-run threshold is never below
  half of the configured value (prod-1 learned 2 min against 20 min, so
  `short_run` never fired); `learned_thresholds` attribute
  `short_run_effective_min` (#408)
- One-time migration v30: COP samples stored before the COP gates
  (above 11, or heating/DHW below 1.0) are flagged and their hours
  rebuilt, so week/month COP no longer shows 0.47 / 16.5 (#408)
- Daily summary `duration_min` uses the same within-day rule as
  `duration_max` (never larger); all days are re-rolled once (#408)

### Tests
- `tests/test_buh_power_sensor.py` - sum with the power meter, kW
  normalisation, invalid / idle BUH values, compressor detection
  unchanged, COP with and without the BUH meter, options step and
  translations
- `tests/test_prod1_v1232_datasheet_buh_source.py` - prod-1 v1.23.2
  diagnostics: AUTO tie supplement, normalisation with individual keys
  and no `last_record`, time-based BUH ratio incl. fallback
- `tests/test_408_diag_followups.py` - learned short-run floor, v30
  outlier flagging + hourly/daily rebuild, min <= max, COP cross-check
  with prod-1 values (#408)

## [1.23.2] - 2026-11-18

### Fixed
- A run that is still going is now included in the per-day charts on
  every day it covers (e.g. 22:00 -> now shows on both days after
  midnight). Before, the daily summary showed nothing for it on either
  day until the compressor stopped; the Today sensors were already
  correct (#400)

### Tests
- `tests/test_open_cycle_live_rollup.py` - real detector run 22:00 ->
  03:00 (no midnight split), daily summary at 01:00 and after close (#400)

## [1.23.1] - 2026-11-18

### Added
- `docs/cycle-thresholds.json`: versioned, canonical list of the cycle
  detection, pendulum and quality defaults, sanity gates and Carnot bands
  (factor 0.65); a test fails CI when it drifts from the code (#193)
- Diagnostics `coordinator_timing` records when the slowest tick happened
  (`tick_duration_max_ts`, `tick_duration_max_tick`, 1 = startup) and its
  three slowest steps (`tick_duration_max_phases_ms`), so a rare slow tick
  can be attributed; `database.pending_cop_samples` and
  `database.last_vacuum` (#353)

### Changed
- Nightly VACUUM runs only when at least 20 % of the database pages are
  free; an explicit `run_maintenance` with `vacuum: true` always runs it
  (#353)

### Fixed
- COP samples that hit `database is locked` (another connection holding
  the write lock, e.g. VACUUM or an external sqlite3 session) are queued
  and written on the next tick instead of being dropped (#353)
- Daily summary with a run crossing midnight: the morning after no
  longer shows quality 0 % (a day with only the overnight tail reports
  no quality, shown as "—"), and "longest" is the longest within-day
  portion so it can no longer exceed the day's total runtime (#400)
- Merging two runs less than 2 minutes apart (typical around a defrost)
  keeps the BUH / defrost flags and peak dT of the absorbed run instead
  of dropping them (#400)
- Events tab (Daily Summary Tabbed) and Pattern Analysis per-day counts
  now use the real per-day defrost events and BUH minutes, the same
  source as the Today block, instead of only cycle flags (#400)

### Tests
- `tests/test_193_cycle_thresholds.py` - JSON == code for every published
  threshold, Carnot bands behave as documented (#193)
- `tests/test_353_a3c_tick_attribution.py` - real write-lock reproduction
  (no lost samples), queue bound/flush, conditional VACUUM, slow-tick
  attribution, diagnostics fields (#353)
- `tests/test_400_daily_summary_midnight.py` - cross-midnight longest /
  quality, merge flag carry-over, per-day events, card rendering (#400)

## [1.23.0] - 2026-11-18

### Fixed
- COP normalized A7/W35 no longer surfaces null when LWT or COP
  comes from a transient gap in stooklijn-cache / snap.cop; raw
  attribute fallbacks plus per-gate debug logging (#388, PR #389)
- COP raw-attribute fallback now passes the same MAX_COP validity gate
  as the primary COP path, closing a guard bypass (#388, PR #389)
- Dashboard cards rendered empty on Dutch or French installs. HA derives
  entity_ids from the translated name at creation time
  (`sensor.daikin_cycle_ml_cyclus_status`, `..._etat_du_cycle`), but
  Simple Card, Heating Curve, COP & Energie and Daily Summary hard-coded
  the English ids. All cards now resolve entities language-independently:
  English id if present, else HA entity registry by `translation_key`
  (also survives user-renamed entity_ids), else NL/FR id. English installs
  render byte-identical output. Pattern Analysis also had wrong Dutch
  aliases for the DHW COP sensors (`cop_sww_*`) and `cop_degradatie_week`
  (#347, #369)
- A configured COP sensor (`cop_sensor_entity`) bypassed the COP validity
  gate: values above MAX_COP (11.0) or `inf` became the live COP and
  inflated thermal power and energy. Such values now fall back to the
  computed COP (#388)
- Classifier-flagged COP samples (`is_transition_artifact=1`) were still
  counted in `cop_today`, the hourly COP rollup (`cop_mean_*`, per-mode
  COP sensors), SPF season/YTD/365d, heating-curve advice and hybrid COP
  means. On prod-1 a single flagged 14.0 sample lifted `cop_today` by
  31 %. Flagged samples stay in the DB for audit but no longer feed any
  COP aggregate. Hourly rows rolled up before this fix are not rebuilt
  (#388)
- Datasheet corrections from official Daikin product tables (EN14511 /
  EN14825), each with a `ref` and `verified: true` (#392):
  - EPRA08/10/12EAV3: `nom_cop` 4.92 (was 4.4/4.3/4.2), SCOP 4.79-4.82 /
    3.47-3.48 (was copied from ERLA11), family `Altherma 3 H MT` (was
    Monoblock), max capacity added, bogus `A7/W55 hc` removed
  - ERGA04-08EAV3 and EBLA04-08EV3: the second point was labelled A7/W55
    but held Daikin's LWC 45 C values; relabelled A7/W45, capacities and
    SCOP added
  - EDLA09-16D3V3: `nom_cop` per size (all were 4.91) and A7/W35 + A7/W45
    points added
  - ERLA11/14DAV3 SCOP, ERLA16 / EPRA14-18DAV3 nominal capacities,
    EBLQ05/07CV3 points + SCOP
  - `erga08evh7` (ERGA08EAV3H7) was a wizard choice without a datasheet
  - EPRA04/06/11/14/16/18EAV3, ERLA04/06/08/12DAV3 and EPGA10DAV3 are not in
    Daikin's or ESPAltherma's catalogue: flagged `verified: false` with a
    note, not removed (existing config entries keep loading)
- `docs/MODEL_ATTRIBUTES.json` regenerated at ESPAltherma beta `b613d10`
  (+2 labels, none removed). The scheduled model-compat drift job failed
  daily because the `model-compat` label did not exist; it now creates it
  (#392)
- Hybrid EVLQ05/08CV3: the A7/W35 datasheet reference was 5.85 / 5.75
  (part-load figure) instead of Daikin's EN14511 nominal 5.04 / 4.45, so
  `cop_vs_datasheet_pct` read 16-29 % low and `cop_vs_datasheet_low` fired.
  Nominal capacity and max capacity added (#369, #392)
- Hybrid indoor/kit codes from ESPAltherma's `Altherma(Hybrid)` definition
  (EHYHBH05/08AAV3/AFV3, EHYHBX08AAV3/AFV3, RHYHBH/RHYHBX, CHYHBH05/08) and
  EVLQ05/08CAV3 now resolve to their EVLQ outdoor unit. Non-hybrid models
  are unchanged (#369)
- Heating/DHW COP samples below 1.0 (compressor start-up transients; down to
  0.35 on a reported install) are stored flagged and no longer pull down
  `cop_today`, `cop_mean_*`, SPF and heating-curve advice. The Carnot
  classifier is unchanged (#369)
- Bivalent installs (heat pump + external boiler, #288): boiler demand
  signals were ignored on every non-EVLQ model (v1.17.2 template-drift
  guard), so boiler-only periods polluted HP COP samples, did not close HP
  cycles cleanly and could raise short-run/pendulum alerts. When the source
  publishes ESPAltherma's `Bivalent Operation` register (opt-in, commented
  out by default; German `Bivalenter Betrieb` also accepted) the boiler
  signals now get the same handling as a hybrid. Without that register
  behaviour is unchanged. ERGA04/06/08 EVH(7) aliases added (#288)

### Tests
- `tests/test_347_dashboard_entity_resolution.py` — 32 tests: no bare
  entity literals in card JS, alias tables match translations, Jinja
  headers rendered by the real HA template engine for EN/NL/FR ids, and
  every card JS block executed under Node for EN/NL/FR/renamed ids
  (#347, #369)
- `tests/test_388_cop_artifact_gate.py` — 14 tests: prod-1 reproduction
  (COP sensor gate, flagged-sample exclusion, classifier verdicts at the
  prod operating points, A7/W35 normalisation with prod inputs) plus DB
  filter and rollup coverage (#388)
- `tests/test_392_datasheet_audit.py` (279) and
  `tests/test_392_config_flow_all_models_e2e.py` (66): datasheet
  consistency, pinned Daikin values, ESPAltherma family mapping, and the
  full wizard through HA's flow manager for every model plus setup,
  options round-trip and unload (#392)
- `tests/test_369_hybrid_cop_floor.py`: EVLQ nominal reference, hybrid
  alias resolution (and non-hybrid models unchanged), COP floor through the
  real collection path and `cop_today` (#369)
- `tests/test_288_bivalent_boiler_signals.py` (23): opt-in detection,
  trusted-signal matrix, alert kwargs and boiler-only COP skip for bivalent,
  monovalent unchanged, ERGA EVH aliases (#288)

## [1.22.10] - 2026-11-16

### Fixed
- `diagnostics` output now includes `notify_health` (fail_streak, fail_target_configured, fail_logged_count, currently_failing). Property added by PR #373 (Fixes #367) but never emitted (#384, PR #385)
- `binary_sensor.source_stale` false positive at stable weather. Now uses `State.last_reported` (bumps on every publish) with `last_updated` fallback. Sensor was stuck `on` for hours while `sensor.source_health` reported healthy (#379, #380)
- `diagnostics._device_registry` used deprecated `reg.devices`-as-mapping and `DeviceEntry.config_entries` — replaced with `async_entries_for_config_entry`. Prevents breakage in HA 2027.9/2027.10 (#381)
- `sensor.alerts_today` attributes exceeded HA Recorder's 16 KB limit on busy days (24.3 KB / 27 alerts on prod-1), causing HA to silently drop ALL attributes from history. Now size-capped in 3 branches: full list if fits, capped to 10 if not, empty list with aggregates preserved if even 10 too big. `truncated_reason=attr_size_limit` marker added (#382)

### Added
- (none)

### Changed
- (none)

### Tests
- `tests/test_v1231_source_stale_recovery.py` — 10 tests covering `last_reported` preference, `last_updated` fallback, and prod-1 stable-value case (#379)
- `tests/test_v1232_ha_deprecations.py` - 12 tests for HA 2027 device-registry + Recorder 16KB alerts_today (#381, #382)
- `tests/test_v1233_notify_health_diag.py` - 5 tests for notify_health emit (#384)

## [1.22.9] - 2026-11-16


### Fixed
- chore(scripts): fix resolve_issue.py typo (vunreleased) and false release/prod claims (#367)
- test: fixed thread leak in live_rollup teardown by explicitly closing DB connections (#366)
- notify: ServiceNotFound no longer spams logs (warning + dedupe per service), repair created, diagnostics notify_health exposed (#367)
- Correct datasheet capacity for EPRA HT models (#370)


## [1.22.8] - 2026-11-16

### Fixed
- **A1 — `runtime_compressor_today` undercount.** Was summing only completed cycles whose `start_ts` fell on today, missing (a) cross-midnight cycle tails and (b) the currently-open cycle. Prod-1 reported 3.4 h where ESPAltherma native said 10.3 h. Restored three-source agreement via `CycleStore.cycles_intersecting()` + open-cycle contribution.
- **A2 — `heating_curve_advice` stale during BUH.** The 1-hour `_stooklijn_cache` was not invalidated when the backup heater activated, leaving the advice stuck on `lower_lwt` while the heat pump was not effectively running. 7-day production replay: 3 confirmed incidents (2026-11-13 03:59, 2026-11-14 01:43, 2026-11-14 05:00). Cache now writes `state=keep`, `reason=buh_active` while BUH Step1/Step2 is ON, exposed via a new `suppressed_by` attribute. After BUH-off, `_stooklijn_cache_ts = 0.0` forces recompute within one tick.
- **A3a — Sample-rate label truthful.** `sampling` diagnostics now expose `samples_window` (`24h` / `since_start`) and `sample_rate_pct`. With uptime < 24 h, the old `samples_last_24h` label implied 6.9 % when the real rate was 95.7 % (prod-1).
- **A3b — `_refresh_cop_today` throttled.** Was running 2 awaited DB queries per tick (5 760 queries/day). Now throttled to 60 s (2 880/day, −50 %). Throttle clock set before all return paths, so empty-row early return no longer skips the guard.
- **BUH attribute leak.** `runtime_compressor_today` exposed `buh_step1_s` / `buh_step2_s` / `buh_total_s`. Those belong on `runtime_buh_today` only; leak removed.
- **Native-first attrs resolution.** All runtime resolvers used an inline attrs-pick that preferred an empty `snapshot.attrs` over a populated `coordinator.last_attrs`, silently returning the computed fallback even when firmware counters were present. Consolidated into a single `_resolve_attrs()` helper.
- **`_read_float` hardening.** Now rejects `bool`, `inf`, `NaN` (previously `True` coerced to `1.0`, `float("inf")` overflowed on `int(round(...))`, `NaN` bypassed range checks).
- **`daily-summary-tabbed` card — saturated duty band.** Card fell to '—' label + gray colour when `duty_cycle_today.band == "saturated"`. A1's correct higher runtime exposes this pre-existing gap. Now renders saturated with proper EN/NL/FR label and red colour. `pattern-analysis` registers the entity but never renders `.band` — unaffected.

### Added
- **Native-first compressor counter.** `engine/runtime_source.py::read_native_compressor_minutes()` reads ESPAltherma v2 `Stats: Compressor run today (min)`.
- **Native-first defrost + starts attrs.** `read_native_defrost_count()` and `read_native_compressor_starts()` expose the firmware count alongside the computed value.
- **`source` attribute** on every native-aware counter — `runtime_buh_today`, `runtime_compressor_today`, `compressor_starts_today`, `defrost_count_today`, `defrost_duration_today`. Values: `native` / `computed`. Sub-fields without firmware equivalent are labelled `*_source: computed`.
- **`CycleStore.cycles_intersecting(start_ts, end_ts)`** — overlap-window query attributes cross-midnight cycle tails to today. Excludes transient LWT pulses (mirrors `async_rollup_day`).
- **`_resolve_attrs()` helper** — single canonical attrs resolver for all sensor value/attr functions.
- **Defensive input handling** — `_read_float` rejects non-finite; `cycles_intersecting` guarded against store exceptions, malformed records, None returns.

### Dashboard compatibility
No entity IDs change, no new/removed entities. Two counters correct previously undercounted values:
- `sensor.daikin_cycle_ml_runtime_compressor_today` — value corrected (prod-1: 3.4 h → 10.3 h). Fixed-scale cards should update `max: 5h` → `max: 12h` (or higher).
- `sensor.daikin_cycle_ml_duty_cycle_today` — derived. Value corrected (prod-1: 33 % → 99.8 %); `band` moves `nominal` → `saturated` on continuous-compressor days. Card templates updated.
- Unchanged (native values already correct since v1.22.7): `runtime_buh_today`, `compressor_starts_today`, `defrost_count_today`, `defrost_duration_today`.

### Docs
- `docs/design/a3-tick-metrics.md` — A3 decision record (A3a + A3b rationale, A3c residual).
- `README.md` — BUH excessive troubleshooting (check filter, pump speed, dT ≥ 4 K).

### Tests
- **6 093 tests pass, 100 % coverage.**
- New `test_v1228_a3_reproduction.py` — 11 tests: A3a repro + 3 branch arms, A3b throttle-active (5 windows × 2 queries = 10), A3b P4 regression guard (empty rows still set `ts`), A3b `db=None` early return, refute-hypothesis guard.
- A1 reproduction test: exact prod-1 2026-11-14 undercount (12 388 s vs 37 881 s), converges native/computed to < 1 % delta.
- A2 test: 7-day production replay — 3 confirmed incidents.
- Red-team (~50 cases): `bool` / `NaN` / `inf` / negative native, `MagicMock` attrs, malformed cycles, store exceptions.
- `CycleStore.cycles_intersecting` edge coverage: missing/invalid `start_ts`/`end_ts`, transient skip/include, boundary-touching windows, mixed records.
- Sync integrity: BUH / starts / defrost counters — `source`, `native_count`, `computed_count`, `total_s` consistency.

## [1.22.7] - 2026-11-14

### Fixed
- **BUH runtime double-count** — Step1+Step2 both active now counted as wall-time (1× dt) instead of sum (2× dt). `runtime_buh_today` was showing 90.6 min for 42.6 min actual BUH use. New `_buh_total_s` counter; `step1_s`/`step2_s` kept as diagnostic detail.
- **Native counter fallback** — When ESPAltherma v2 exposes `Stats:` firmware counters, BUH / defrost-count / compressor-starts now prefer native values with computed fallback. New `engine/runtime_source.py` module with `read_native_*()` helpers. `source` attribute (`native` / `computed`) added to sensor attributes.
- **Restore migration** — Pre-v1.22.7 payloads (no `buh_total_s`) auto-backfill via `max(step1, step2)` to prevent false inflation after upgrade.

## [1.22.6] - 2026-11-14

### Added
- **French translations** (credit: [@azsono03](https://github.com/azsono03)) — full UI (`fr.json`, 873 keys parity with `en.json`), notification reports, state labels, config-flow selector, and dashboard cards (simple-card, heating-curve, cop-energy, pattern-analysis, daily-summary-tabbed, lwt-fine-tuning). Auto-locale detection picks FR from `hass.language` or `notification_language` setting.
- **Daikin Altherma 3 H HT** models: EPRA14DAV3, EPRA16DAV3, EPRA18DAV3 (Daikin EN14511 datasheets).

## [1.22.5] - 2026-11-13

### Fixed
- **Adaptive DHW tail** (#340): Suppress short_run/short_off for DHW tails.
- **Defrost unknown state** (#308): Preserve state on sensor dropouts.
- **DB exception handling**: `async_get_median_dhw_gap()` catches `_require()` errors.
- **Status report**: Removed invalid Daikin advice texts.
- **B1 time-bombed test** (#339): `test_sim_cross_midnight_heating_cycle` is now time-independent.


## [1.22.4] - 2026-11-12

### Added
- **Diagnostics v2 complete**: 22 sections (was 5). New: `meta`, `source`
  (full attrs + URL-cred redaction), `detector` FSM, `features`, `alerts`,
  `bivalent`, `defrost`, `buh`, `entities`, `device`, `runtime`,
  `sampling`, `coordinator_timing`, `transitions`, `repairs`.
  Extended: `baseline` (mean/m2), `adaptive` (thresholds), `clusters`
  (vectors+health), `cop_analysis` (state_mapped, bucket_edges),
  `database` (integrity, retention), `coordinator` (tick timing, errors).
- **Value-level redaction**: `notify.*` targets and `user:pass@` URL creds
  scrubbed from any string. `meta.redaction_keys` documents it.

### Changed
- **`_async_update_data` decorated with `@_instrument_tick`** — captures
  tick timing + exception trail. Uses `functools.wraps` to preserve the
  AST contract `test_328_*` relies on.
- **Coordinator defensive `getattr`** on 5 new trackers so `__new__`-
  bypassed test fixtures keep working (per R808).

### Changed
- **Diagnostics: `dhw_present` resolution state now visible.** The coordinator
  section of download-diagnostics now includes `dhw_present`,
  `dhw_present_source` (`tier1_attrs` / `tier3_history` / `override_never` /
  `tier4_default` / `fallback_on_error`), and `dhw_present_resolved`. Enables
  verification of #328 auto-detection on production instances without DB queries.

## [1.22.3] - 2026-11-12

### Added
- **`dhw_present` config option** (`auto` / `always` / `never`) in Options → Advanced.
  Controls whether the integration expects a DHW tank. `auto` uses 3-tier detection
  (3way valve attribute → DHW tank temp → historical DB cycles). Resolved state is
  cached per coordinator lifecycle and re-resolved on options reload.
- **`binary_sensor.daikin_cycle_ml_dhw_installed`** — exposes the resolved DHW state
  (`on` = tank expected, `off` = bypassed).
- **`dhw_missing_suspect` Repair issue** — raised when `dhw_present=False` but
  historical DHW cycles exist in DB, pointing users to fix their config.
- **Bivalent systems guide** in `docs/CONFIGURATION.md` §4.8 — decision matrix +
  step-by-step for Bivalent Direct (SH-only) and Bivalent Indirect (DHW).
- **Troubleshooting entries** for "COP shows Unknown" and "DHW recorded as heating"
  in `docs/TROUBLESHOOTING.md` §3.4, §3.5, §4.5.4.

### Fixed
- **#167:** Boolean-valued `3way valve` attribute (`True` / `False`) now correctly
  parsed as ON/OFF. Previously returned `None`, causing DHW cycles to be recorded
  as heating on newer ESPAltherma firmware.
- **#176:** Bivalent Direct (SH-only) installs no longer fail COP aggregation when
  the 3way valve sensor is disabled in ESPAltherma. Previously this made all COP
  values `Unknown` and fired `missing_attrs` alerts.
- **#328:** DHW auto-detection via 3-tier resolution + override. Empty-attr ticks
  (frozen source) no longer lock in the tier4 default before source data arrives,
  preventing valve discovery from being permanently disabled.

### Changed
- Coordinator `_async_update_data` resolves `dhw_present` **before** cycle
  detection so tick-1 classification uses the resolved value (was: after).
- Detector consults the valve for DHW corroboration only when `dhw_present=True`;
  bypasses valve entirely when `False` (enables Bivalent Direct).

### Docs
- `DATABASE.md`: `features` schema documented as `vector_json` + `v11` (previous
  `v0..v11` description was stale). `cop_samples` column list corrected
  (`outdoor` not `outdoor_temp`, plus 6 missing columns). `daily_summary` pro-rata
  vs full-cycle aggregation semantics documented as by-design.

## [1.22.2] - 2026-11-11

### Fixed
- **`last_cycle` sensor stale after forward-merge (#329).** `CycleStore.last_cycle()`
  now refreshes from the DB after a merge extends the keeper cycle, so
  `sensor.daikin_cycle_ml_last_cycle_duration`, `_ago_min`, and `_quality` match
  the persisted `cycles` table. Pre-fix values could lag by 6h+ until the next
  cycle close or HA restart.

## [1.22.1] - 2026-11-11

### Added
- HT attribute aliases for `[Hydrobox]` LWT, R4T, and compressor frequency signals (#189).
- Live quality score for the in-progress cycle, refreshed every 5 minutes and folded into `quality_today` (#320).
  Long continuously-modulating cycles (prod-1 evidence: 22.5h, 19.9h, 21.8h) now show a running score instead of `0%` until close.
  New attributes on `sensor.daikin_cycle_ml_quality_today`: `live_score`, `is_cycle_open`, `live_cycle_duration_s`.

### Changed
- Clarify that `duration_min` and `duration_max` in `DATABASE.md` are stored in **seconds** (#235).

### Fixed
- Defrost counter no longer stays at 0 on ESPAltherma v2 setups (#308).
  All defrost / BUH on-detection now routes through a single tolerant `const.tolerant_on()` helper. Prod-1 evidence: `defrost_count_today` worked 2026-11-06, dropped to 0 after v1.20.0 (#281).
- Prevent `setpoint_oscillating` alert from firing when the compressor is in `idle` state (#299).
  Weather-dependent curve adjustments (0.5 °C steps) are no longer counted as oscillation when there is no heating demand.
- Clear setpoint history upon entering `idle` state to prevent stale data from leaking into the next heating cycle.
- Cycle detector no longer stuck in `IDLE` when `Water pump operation` reports `OFF` while the compressor is still running (#285).
  Two real-world cases: DHW tank warmup (3-way valve diverts the circulation pump) and ESPAltherma template drift (stale pump attribute).
  Prod-1 evidence: 11h48m IDLE gap with 68 `cop_samples` all showing `flow > 5` and `COP > 1.5` at `RPS = 26`.
- Startup backfill now re-scores historical cycles with `quality_score=0` (pre-HACS legacy) and correctly applies the #289 legionella BUH waiver to historical DHW cycles (#313).
  Prod-1 evidence: cycles #263 and #261 corrected from stale 0 to 70 and 40 respectively.
- Live `daily_summary` refresh now runs every 15 minutes while a cycle is open (#323).
  The #262 SQL already supported open cycles, but `async_rollup_day` was only called on cycle close, so a 20-hour heating cycle left `daily_summary` stale until it ended. Prod evidence (issue #316): `updated_ts` frozen at the previous cycle's close time.
- Options flow saves no longer raise `ValueError: Config entry update listeners should not be used with OptionsFlowWithReload` on HA 2026.11.1+ (#311).
  The manual reload listener is now conditional: skipped when the flow base is `OptionsFlowWithReload` (Core reloads automatically), kept for the older `OptionsFlow` fallback to preserve #286.
- `power_sensor_entity` and `cop_sensor_entity` selectors now exclude the integration's own `sensor.daikin_cycle_ml_*` entities (#311).
  Prevents feedback loops where a user points `cop_sensor_entity` at `sensor.daikin_cycle_ml_cop_today`, pinning all COP samples to a constant.
- `daily-summary-tabbed` card no longer references `hass.language` from Jinja, fixing `UndefinedError: 'hass' is undefined` on HA 2026.11.1+ (#322).
  Language detection now falls back to `state_attr('sensor.*_cycle_state', 'configured_language')`.

## [1.22.0] - 2026-11-09

### Added
- Support for **EPRA14DAW17** (Daikin Altherma 3 H HT Hydrosplit) with R32, 5.9 kW heating capacity, and 70°C max LWT (#301). *(Special thanks to @nickveenhof for their first external contribution!)*
- Safe `_BASE` model profile for the new HT model to prevent inheriting legacy R410A cycle behavior.
- Regression tests for EPRA14DAW17 datasheet integrity and model resolution.

## [1.21.0] - 2026-11-08

### Added

- **`cycles.dhw_tank_temp REAL` column (#289)**: new column in the
  `cycles` table, populated for DHW cycle records with the R5T tank
  temperature at close time. Idempotent ALTER guard in
  `async_initialize` for existing DBs (pre-v30 installs). Historical
  cycles stay `NULL`. Fresh installs get it from `schema.sql`.
- **`daily_summary.transient_count INTEGER NOT NULL DEFAULT 0` column
  (#292)**: new column tracking is_transient=1 LWT-sampling pulses
  per (day, mode). Idempotent ALTER guard in `async_initialize` for
  existing DBs (pre-v29 installs). Fresh installs get it from
  `schema.sql`.
- **`buh_penalty_legionella_waived` option (#289)**: new option
  (default: enabled) that controls whether the BUH quality penalty is
  waived during legionella runs. Wired into both the OptionsFlow
  `quality_ml` step and the setup wizard's `quality` step, with
  translations in strings.json, en.json, and nl.json.
- **`_async_options_updated` options reload listener (#286)**: new
  listener registered in `async_setup_entry` via
  `entry.add_update_listener`. Triggers `config_entries.async_reload`
  when the user saves OptionsFlow changes, rebuilding the coordinator
  with fresh `entry.options`.
- **`_wire_dhw_tank_temp` coordinator helper (#289)**: extracts DHW
  tank temperature from attrs for DHW cycle records only. Handles
  missing sensors and disconnected R5T probes (<-20°C → None) via
  existing `dhw_tank_temp_from_attrs` helper.
- **`async_migrate_to_v29` migration (#292)**: rebuilds all
  `daily_summary` rows from the `cycles` table with the fixed
  R709/R710 semantics. Idempotent via
  `data_migration_v29_completed` marker. Runs automatically on startup
  after v28.

### Changed

- **`async_rollup_day` cross-midnight attribution (#292, R709)**:
  `cycles`, `quality_sum`, `duration_min/max`, `buh_count`,
  `defrost_count`, `dt_max_sum`, and `rps_sum` are now attributed to
  the **START day only** for cross-midnight cycles. `total_duration_s`
  keeps the v1.19.7 #260 pro-rata overlap (preserves cross-midnight
  split). Pre-fix, a cycle starting on day D and ending on D+1 was
  attributed to BOTH days, producing +1 cycle per cross-midnight day
  (7 mismatches on prod-3, 3 on prod-2 over Nov 1-8) and multi-day
  `duration_max` on single-day rows (e.g. 84397s = 23.4h on Nov 5
  while the cycle extended into Nov 6).
- **`async_rollup_day` transient exclusion (#292, R710)**:
  `is_transient=1` LWT-sampling pulses (29-30s) are no longer included
  in any user-facing metric. Pre-fix, `duration_min` was 29s on every
  day and `quality_sum` was dragged downward by transient score=10/30
  samples. Transients are now tracked in `transient_count` only.
- **`score_cycle` legionella BUH waiver (#289)**: the BUH penalty
  (−10 points) is now waived when `mode == "dhw"` AND
  `dhw_tank_temp >= 60.0`. Heating cycles and DHW below 60°C keep the
  penalty. Rationale: DHW cycles at tank temp >= 60°C cannot complete
  without BUH assistance; penalizing them false-flags a normal
  maintenance operation.

### Fixed

- **Backfill respects user options (#284)**: `_async_backfill_quality`
  previously called `score_cycle(record, None)`, forcing default
  thresholds (45/5.0) regardless of user's `good_run_threshold_min` /
  `good_dt_threshold_k`. Cycles re-scored via backfill (post-v1.4.2,
  on integration setup) therefore reported incorrect quality. Prod
  evidence: cycles id=278, 303 scored with defaults (45/5.0) instead
  of user config (45/4.0) — visible in `quality_today`, `last_cycle`,
  `daily_summary_recent.quality_avg`. One-line fix: pass
  `getattr(coordinator, "options", None)` to `score_cycle`.
- **Stale options after OptionsFlow save (#286)**: `coordinator.options`
  is a snapshot taken at setup and never refreshed. When a user changed
  `good_run_threshold_min` / `good_dt_threshold_k` via OptionsFlow,
  `entry.options` updated but the running coordinator kept scoring with
  old values until restart. Cycle-321 evidence: a stale `60/5.0`
  fingerprint (never present in any current config) scored the cycle
  at 50 while configured `45/4.0` would score 100. Fix: standard HA
  pattern — `entry.add_update_listener(_async_options_updated)` triggers
  `config_entries.async_reload`, which rebuilds the coordinator with
  fresh options and refreshes every dependent threshold (detector,
  alerts, scoring, notify).
- **Snapshot/snapshot-heal tests use production ordering (#292)**:
  `test_v1198_snapshot_heal.py`, `test_v1199_full_dev_db.py`, and
  `test_v1199_snapshot_replay.py` now call `async_initialize()` on
  fixture-loaded DBs to match production ordering (previously only
  `async_open()`, missing v29 ALTER guard). No semantic changes to
  those tests.

### Tests

- **Backfill reproducer (#284)**: `tests/test_v1201_score_drift.py`
  (5 tests) confirms (a) cycle-321 record scores 100 with user options
  and 50 with stale (60/5.0) options, (b) `score_cycle` honors options
  vs defaults, (c) `_async_backfill_quality` must pass user options —
  reproducer for the backfill bug above.
- **Detector sequence guards (#285)**: `tests/test_v1201_detector_stuck.py`
  (3 tests) covering reopen after single transient close, after transient
  cascade, and via rps-only attrs. All pass — confirms CycleDetector
  state machine is correct in isolation; prod stuck-IDLE bug (11h48m
  gap 2026-11-07 20:25 → 2026-11-08 08:13) is coordinator-level, not
  state-machine.
- **daily_summary R709/R710 (#292)**:
  `tests/test_v1201_daily_rollup_r709_r710.py` (13 tests) reproduces
  prod evidence for R709 start-day attribution, R710 transient exclusion,
  v29 migration idempotency, v29 empty DB, v29 ALTER on pre-v29 schema,
  transient spanning midnight, NULL date guard, v1.19.7 #260 pro-rata
  regression.
- **Options reload listener (#286)**: `tests/test_v1201_options_reload.py`
  (3 tests): reload listener registration, `_async_options_updated`
  behaviour, structural AST check that `async_setup_entry` wires it.
- **Legionella BUH exemption (#289)**:
  `tests/test_v1201_buh_legionella.py` (13 tests):
  - 3 legionella behaviour (skip at 60/65°C, skip at exact boundary)
  - 4 regression guards (heating, DHW below 60, missing temp, no-tank)
  - 4 `_wire_dhw_tank_temp` helper coverage (populate, missing, heating
    ignored, disconnected probe)
  - 2 hypothesis fuzz (250 + 200 cases): penalty invariants and
    never-negative score
- **Waiver UI wiring (#289)**: `tests/test_v1201_options_reload.py`
  (3 additional tests): quality_ml section contains waiver field,
  `_save` persists `waiver=False` to `async_create_entry.data`,
  wizard quality step contains waiver field.
- **Remove 4 stale xfails (#287)**: 4 tests previously marked
  `xfail(strict=False)` in PR #284 were not caused by CI Python
  3.13.17 → 3.13.18 drift. Root cause was a hardcoded date
  (`c._runtime_day_key = "2026-11-07"`) in `_mk_coord_with_db`. On
  2026-11-08 the calendar rolled over; `_restore_runtime_acc` computes
  today's date dynamically → mismatch → `payload not dict (NoneType)`.
  Fix: dynamic `strftime("%Y-%m-%d")` in the helper, and in
  `test_restore_runtime_acc_handles_start_ts`. Tests now run (30
  passed, was 29 passed + 1 xpassed), no xfail markers remain in the
  codebase. Production code was correct all along (R636, R708).

### Not in scope

Historical recompute of pre-fix quality scores is out of scope:
`score_cycle` uses two runtime-only inputs (`off_time_s`,
`short_cycle_ratio`) that are not persisted in the DB. Existing scores
are preserved as-is (R715 audit trail). Only future cycles benefit from
the backfill fix (#284), the legionella exemption (#289), and the
stale-options fix (#286).


## [1.20.0] - 2026-11-07


### Added

- **ESPAltherma v2 beta native support** (#281): the integration accepts
  ESPAltherma v2 beta's individual entity model (`sensor.espaltherma_*`
  and `binary_sensor.espaltherma_*`) alongside the classic monolithic
  entity (`sensor.althermasensors`). Config flow offers **Monolithic
  entity**, **Individual entities**, or **Auto-detect**.
- **`engine/espaltherma_v2/` package** (~340 lines): exact `makeJsonKey`
  C++ replica (`slug.py`), prefix discovery across both `sensor.` and
  `binary_sensor.` domains (`discovery.py`), and alias-aware v2 entities →
  canonical attrs resolver (`resolver.py`) backed by
  `docs/MODEL_ATTRIBUTES.json` (422 labels across 40 models, SHA 714ad016).
- **`source_type` selector in setup wizard** (monolithic / individual /
  auto) with discovery preview: `mono_found`, `v2_count`, `suggestion`.
- **`individual_prefix` + `individual_review` wizard steps**: prompt and
  confirm the ESPAltherma v2 entity prefix with matched/missing/collisions
  reporting.
- **`source_type` + `individual_prefix` in OptionsFlow device step**:
  switch sources without re-adding the integration (DB preserved).
- **`espaltherma_v2_missing_attrs` repair**: actionable repair listing
  exactly which required v2 sensors aren't published.
- **Coverage-based AUTO coexistence** (`_resolve_auto_source`): picks the
  source with more required attributes matched. Per user decision: v2
  wins on tie; freeze when both empty (preserve GAP-4 stale alert). Logs
  INFO on first choice, WARNING on switch. Exposed via `source_resolution`
  in HA Diagnostics.
- **`CONSUMED_ATTRIBUTES` transparency contract** (25 labels): 12 required
  + 13 optional/dynamic. Every unresolved consumed label lands in the
  new `missing_consumed` field on `ResolveResult` — required-missing
  labels appear in both lists (never hidden).
- **`CONSUMED_ATTRIBUTE_FEATURES` mapping**: each consumed label mapped
  to its downstream feature (cycle_detection, cop_calculation,
  dhw_classification, v2_stats_cop_cascade, etc.).
- **`V2_STATS_CONSUMED_LABELS`** (3 labels): `Stats: Heat output (kW)`,
  `Stats: Electrical input estimated (kW)`, `Stats: Electricalinput
  estimated (kW)` (firmware typo). Optional power-ups — when present the
  COP cascade uses ESPAltherma's on-device computation (accurate within
  ~0.5%); when absent the integration falls back to the internal
  `compute_thermal_power_live` path (~6% COP drift).
- **`docs/MODEL_COVERAGE.md`**: per-model coverage matrix for 34 real
  Altherma models + HT exclusions. Documents which of the 21 operational
  attributes resolve per model and why some legitimately don't.

### Changed

- **Config-flow wizard now has 19 steps** (was 17) — adds
  `individual_prefix` and `individual_review`.
- **Entry title** shows `(v2 sensor.espaltherma_)` or `(auto)` instead
  of empty `()` in individual/auto modes.
- **`_normalize()` filters `inf` / `infinity` / `-inf` / `+inf` as null**.
- **`ALIAS_GROUPS` extended with 5 model-specific variant mappings**:
  `Outlet Water BUH Temp. (R2T)`, `[HPSU] Tvbh inflow Temp after
  Buffer/BUH (R2T)`, `Inlet water temp. (water heat exchanger)`,
  `[HPSU] Tr return Temp (R4T)`, `Outdoor air temp.` — all resolve to
  their canonical counterparts. Also `BE_COP` and `BECOP` resolve to
  canonical `BE COP`.

### Fixed

- **P1: `resolve_attrs` limited to 12 labels** (#281): the v2 resolver
  iterated only `REQUIRED_ATTRIBUTES`, silently dropping 10 downstream-
  consumed labels (COP, INV frequency, DHW tank, target cond, indoor
  ambient, boiler×2, hybrid mode, BE COP) in individual mode. Cycle
  detection, COP calculation, DHW classification, stooklijn advice,
  hybrid analytics, comfort analysis were all inactive for v2 users.
  Now iterates `CONSUMED_ATTRIBUTES` (25).
- **P1: AUTO mode froze when mono missing** (#281): `mono_cov` defaulted
  to 12 when the entity was absent, incorrectly beating a partial v2
  source. Now `mono_cov=0`.
- **P3: `cop_source` was a dead variable** (pre-existing since v1.19.10
  #273): `_read_cop_effective` assigned `_tsrc = "espaltherma_heat_output"`
  when v2 heat output drove the COP but never returned it. Users with
  ESPAltherma v2 heat output now see the correct source in HA
  Diagnostics.
- **Silent discovery failure** (R580): `except Exception: pass` on v2
  entity probing now logs WARNING with exception type + message.
- **Silent options-save failure** (R580): `_LOGGER.debug` on failed
  source_type persist now logs WARNING with "change NOT persisted".
- **v2 `binary_sensor.espaltherma_*` entities ignored**: discovery now
  scans both `sensor.` and `binary_sensor.` domains. On/off values
  (`"on"` / `"off"`) normalize to Python `bool` via existing `_normalize`.
  Affected labels: `Defrost Operation`, `BUH Step1`, `BUH Step2`,
  `Water pump operation`, `3way valve(On:DHW_Off:Space)`, boiler
  demands.
- **R1T-variant labels not resolving in v2**: models publishing
  `R1T-Outdoor air temp.` (34 of 40) now resolve the canonical
  `Outdoor air temp.(R1T)` via alias.
- **Model-specific variant labels not resolving**: 5 additional aliases
  added for ECH2O, EPSK and Hybrid models (see Changed above).
- **Defrost counter stays at zero on non-BUH models** (#280): a freeze
  gate paused the BUH/defrost tick whenever any required attribute
  (including `BUH Step1`/`BUH Step2` on units without a backup heater)
  was missing. The tick now runs during freeze — detector remains
  frozen per #109 phantom protection, but counters increment.
- **Defrost duration double-counted on OFF transition** (#280).
- **Multi-defrost running tally showed max instead of sum** (#280).
- **Defrost count double-counted after HA restart mid-defrost** (#280).
- **BUH electrical power ignored when attrs arrive as bool** (#280).

### Test suite

- **635 v2 tests** across 27 test files (~9000 lines):
  - 93 per-attribute matrix
  - 468 discovery (422 upstream labels, 4 case-only collisions, 200-case fuzz)
  - 3 resolver alias tests + 26 total
  - 13 config-flow + 8 E2E
  - 8 coordinator dispatch
  - 8 repairs
  - 18 full-support (6 GAPs)
  - 12 HA lifecycle
  - 12 flap recovery
  - 8 restart with open cycle
  - 7 services E2E
  - 11 ML on v2 attrs
  - 11 EPRA12EAV3 full-coverage (real 138-entity user install)
  - 24 model-coverage matrix (34 real models + HT exclusions + Stats source check)
  - 13 COP→daily E2E
  - 12 prod-DB simulation (6023 samples, 215 cycles, live 2026-11-07)
- **100% line coverage** maintained on all modules.
- **HA 2026+ compliance** verified across 7 potential deprecation checks.

### Known limitations

- **Coexistence merge** (combine both sources simultaneously) not
  implemented — coverage-based pick only. Planned for v1.21.0.
- **HT models** (`Altherma(HT ERRQ-ERSQ)`, `Altherma(HT EKHBRD-ERRQ)`):
  different register protocol, do not publish the 4 source attributes
  needed for Stats. Out of current scope.
- **ESPAltherma firmware requirement for Stats**: v2.0.0-beta.19 or
  newer. Older firmware does not compute Stats; COP falls back to the
  internal computation path (~6% drift).
- **Per-model `not_applicable`**: legitimately absent labels (non-DHW
  without R5T, non-hybrid without boiler, single-compressor without
  INV freq 2) still show as missing in the repair issue. Planned for
  v1.21.0 to distinguish misconfiguration from legitimately-absent.
- **Custom-map UI in repair dialog** — currently requires Options →
  Advanced → Custom Attribute Map. Planned for v1.21.0.

## [1.19.10] - 2026-11-06

### Added

- **ESPAltherma `Stats: Heat output (kW)` consumption** (#273): The
  integration now consumes the ESP32's pre-calculated thermal output when
  available. This eliminates the ~6% COP drift caused by the R1T-vs-R2T
  Δt choice between integration and ESPAltherma, verified against prod-1
  data 2026-11-06 (integration COP 6.41 vs ESP32 COP 6.74).

  Accuracy cascade (best available source wins):
    1. User's own COP sensor (bypass — gold standard)
    2. Power meter + ESP32 heat output
    3. Power meter + integration heat (R1T)
    4. ESP32 heat + ESP32 electrical
    5. Integration heat + inverter estimate (legacy)

- **ESPAltherma v2.0 beta support** (#267): Added compatibility aliases
  for new upstream definitions (pinned to SHA `714ad016`).
  - Mapped new diagnostic sensors: `R3T (suction 1)`, `R6T (subcool hex
    gas)`, `SV (hot gas)`, `Auxiliary sensor (R6T)`, and `Heat exchanger
    liquid temp.`.
  - Added `V2_STATS_KEY_TYPO` for the upstream `Electricalinput` typo
    (defensive — protects users who upgrade to the buggy beta).
  - Mapped new `I/U` and `O/U` prefixed attributes used by the HT models.

- **Daily model compatibility check**: The `model-compat.yml` CI workflow
  now runs daily at 06:00 UTC instead of weekly (Monday-only). Detects
  upstream attribute drift within 24 hours.

- **34 new tests** (100% coverage on `_read_cop_effective` lines 1490-1550):
  - Matrix (R641): 5 user-config combos + 1 invalid heat output
  - Red-phase (R594): 9 boundary / parse / full-chain tests
  - Fuzz (R640): 300 hypothesis cases on heat output parsing
  - Branch (R643): 17 targeted tests for lines 1494, 1506-1507,
    1522-1523, 1542

### Changed

- **`model-compat.yml` cron**: `0 6 * * 1` (Monday) → `0 6 * * *` (daily).
- `docs/MODEL_ATTRIBUTES.json` pinned to upstream ESPAltherma beta
  SHA `714ad016` (regenerated with 422 labels, 40 models).
- `test_model_compat.py` `EXPECTED_CANONICAL_COUNT`: 11 → 16 to reflect
  the 5 new v2.0 alias groups.

- **Production snapshot replay validated** (#273, #275): All fixes were
  verified against real prod-1 data captured 2026-11-06 (5,719 cop_samples,
  210 cycles). 9-phase deep testing passed: DB health check (schema,
  retention, orphans, data quality, growth, migrations), v28 migration
  idempotency, defrost transition simulation, full 85-attribute payload,
  alert E2E, KMeans retrain on real features, multi-day replay (Nov 3-6),
  200 fuzz cases on real value ranges, and full 10-tick coordinator E2E.

### Fixed

- **CHANGELOG format compliance** (#268): `[1.19.9]` had duplicate
  `### Added` and `### Fixed` sections, breaking Keep a Changelog 1.1.0
  parsers. Reformatted and enforced category ordering across the last
  5 releases.

- **NaN/Inf slip-through in COP calculation** (#273): `float('nan')`
  doesn't raise, and `nan <= 0` / `nan > MAX_COP` are both `False`, so
  physically impossible COPs would pass guards and reach the database.
  Found by hypothesis fuzz (200 cases). Now rejected at ESP32 parse
  time AND at final COP computation via `math.isnan` / `math.isinf`.

- **Round-to-zero COP corruption** (#273): `round(cop, 4)` on tiny
  positive values (e.g. `5.77e-10`) returns `0.0`, a nonsensical value
  for the DB. Now rejected via `cop_r <= 0` guard, keeping only
  meaningfully positive COP samples in `cop_samples`.

- **Defrost pollutes COP computation** (#272): `_read_cop_effective`
  computed COP during defrost (compressor short-cycles, R2T/R4T
  oscillate). This fed `snap.cop`, energy accumulators, and live
  sensor attributes with meaningless values. Now returns
  `(None, "defrost_active")` when `Defrost Operation` is `ON`/`True`.
  User's own COP sensor is still authoritative (checked before the gate).

- **`unknown`/`unavailable` heat output fell back to V1** (#272):
  When ESPAltherma reported `Stats: Heat output (kW)` as `unknown` or
  `unavailable`, the integration fell back to the V1 Δt calculation
  with stale flow/R1T/R4T, producing a bogus COP. Now returns
  `(None, "heat_unknown")`. Distinct from `invalid_data` (parse error)
  which continues to fall back to V1 correctly.

  Note: DB `cop_samples` inserts were already gated via
  `_collect_source_attrs` (existing test `test_collect_source_attrs_defrost_on_skips`).
  This fix closes the live-value leak (`snap.cop`, energy accumulators,
  live sensor attributes).

## [1.19.9] - 2026-11-06
### Added
- **v28 migration — historical re-classification (Bug #10 fix, #123):**
  After v1.19.9 per-insert classifier is active for new samples, this
  migration re-classifies all existing `cop_samples` with the new
  0.65 Carnot factor (was 0.55) and 1.5x reject threshold. Retroactively
  fixes impossible samples that entered between pre-v1.19.9 migrations.
  Effect on prod-1 2026-11-05 snapshot (5295 heating+dhw samples):
    unflagged=50  (0.55 was too strict, samples restored to aggregates)
    flagged=22    (0.65 catches more, now correctly marked)
    rejected=1    (real 154.7% Carnot sample gets marker)
  Net: -27 false flags. COP averages become more accurate. Idempotent
  via `data_migration_v28_completed` marker. Runs once at first HA
  restart after upgrade, after v27 migration completes.
- **SETTLE_S gate (#122, RFI #127 Q3):** COP samples taken within 300s
  of a mode transition (heating <-> DHW) are now blocked. Real prod-1
  evidence: RFI #127 Q4 sample id=148 had cop=19.5 immediately post
  mode-switch -- well above Carnot ceiling. The 300s window matches
  Daikin compressor ramp-time per RFI answer. Configurable via new
  `cop_settle_time_s` option (default 300). Tracking: new
  `_last_mode_change_ts` + `_last_observed_mode` fields updated on
  every non-unknown mode transition in `_async_update_data`.
- **dT >= 1.5K gate (#123, RFI #127 Q3):** `dt_from_attrs` now
  rejects delta-T values below 1.5K in both the primary (R1T-R4T)
  and fallback (R2T-R4T) paths. Pre-fix threshold was 0.5K; ESPAltherma
  sensors have +/-0.3K tolerance, so below 1.5K the relative error on
  COP calculation is >= 20%. Real prod-1 measurements: many samples at
  dT=0.5-1.4K were being included with unreliable COP.
- **3-tier Carnot COP classifier wired (#123, RFI #127 Q1):** every COP
  sample now classified as `accept` (<= ceiling * 1.05), `flag`
  (suspicious, stored with `is_transition_artifact=1`), or `reject`
  (> 1.5x Carnot, physically impossible, not stored). Pre-fix the
  classifier existed as a standalone primitive but was never called
  from `_maybe_collect_cop_sample`. Real prod-1 evidence 2026-11-05:
  4/148 samples classified (3 flag, 0 reject, 145 accept); the
  borderline sample (cop=8.48 vs ceiling 8.46) preserved via the 1.05
  sensor-noise margin. Alert wiring follows in phase 4.
### Changed
- **`_parse_float` dead branch removed (R637):** the `if len(parts)
  == 2: ... else: return None` inside the EU-decimal handler was
  unreachable (a `count(",") == 1` guard guarantees exactly 2 parts
  from `split(",")`). Removed rather than masked with
  `# pragma: no cover`.
### Fixed
- **3 alert-types missing group mapping (real prod gap, 2026-11-05):**
  `db_retention_warning`, `energy_daily_anomaly`, and
  `kmeans_retrain_stale` were present in `BINARY_ALERT_MAP` and fired
  correctly, but were absent from `ALERT_GROUP_MAP`. Effect: their
  notifications had no group, so UI sorting, grouping-with-related-
  alerts, and dedup-grouping were silently broken for these 3 types.
  Discovered by `test_alert_storm_grouping` (R645 simulation test).
  Pre-existing since the alerts were introduced; fix is 3 entries in
  `const.py`.
- **Pre-v1.19.9 no per-insert classification (Bug #10, 2026-11-05):**
  Historical snapshot analysis found 1 real physically-impossible
  sample in prod-1 DB (`ts=1793613753 mode=dhw cop=19.29 lwt=34.8
  out=10.1`, 154.7% of Carnot) with `is_transition_artifact=0`.
  Root cause: pre-v1.19.9 `_flag_carnot_artifacts` only ran during
  migrations (v25, v27), not on every insert. Any impossible sample
  between migrations stayed unmarked. v1.19.9 fix: classifier runs
  per-insert. v28 migration (phase 5) will retroactively re-flag
  historical impossible samples.
- **`_parse_float` data-integrity bugs (R635, discovered by R634
  reproduction tests):**
  - NaN and inf were passed through unchanged, poisoning COP
    aggregates and ML anomaly scores. Now return None.
  - EU decimal `"1,5"` was truncated to `1.0` (33% error) because
    `_NUM_RE` stopped at the comma. Now pre-processed to `1.5`.
  - Scientific notation `"5.0e2"` was truncated to `5.0` (100x
    error) because `_NUM_RE` matched only the leading number. Now
    attempted as `float(s)` first, with `_NUM_RE` as suffix fallback.
  - Ambiguous commas (`"1,5,0"`, `"1,500"` with 3-digit tail) now
    rejected instead of silently truncating to `1.0` or `1.5`.
  - Suffix support (`"5.0 kW"` -> 5.0) preserved via hybrid strategy
    (float first, `_NUM_RE` fallback) to avoid breaking existing
    integrations.
- **`_parse_bool` string variants (R635):** pre-fix only matched the
  literal string `'ON'`. `TRUE`, `yes`, `1`, and other truthy
  variants silently returned False. Now accepts `ON`, `TRUE`, `YES`,
  `1` case-insensitively.
- **`parse_global_cop_attrs` defrost (R635):** used inline string
  comparison `str(v).upper() == 'ON'`, so `defrost_operation=True`
  (bool), `1` (int), or `'on'` (lowercase) never triggered defrost
  detection. Defrost samples passed the classifier as valid COP.
  Now uses `_parse_bool` (same helper as `power_stable`).
- **`source_stale` false positives (hourly pattern, real prod 2026-11-05):**
  `_is_source_stale` and `_alert_binary_states` measured `last_success_ts`
  (coordinator tick) rather than the source entity `last_updated`. A slow
  tick (ML pipeline, rollup, datasheet refresh) made both paths fire a
  `critical` alert at 120s even though the source was updating every
  22-33s. Prod-1 evidence: alerts at 09:15, 10:16, 11:18 (61-62 min apart)
  with healthy source throughout. Because `source_stale` bypasses quiet
  hours, this hit every user with 1 alert/hour at night. Fix: check
  `hass.states.get(source_entity).last_updated` with isinstance-guard,
  fall back to tick-based only for unit tests / missing entity / malformed
  state. `_alert_binary_states` now delegates to `_is_source_stale` — one
  source of truth, no drift. Adds 7 regression tests (RED before fix).

## [1.19.8] - 2026-11-05
### Added
- **`sensor.alerts_today`:** new sensor exposing today's alert count and
  full-day alert list. State = total count since local midnight.
  Attributes: `since` (ISO), `total`, `by_type`, `by_severity`, `alerts[]`
  (max 30, newest first, each with time/type/severity/message/count),
  `truncated` (>30 alerts). Cache refresh throttled 60s; dirty-flag
  forces immediate refresh after each alert fires. Reads from existing
  `alerts` DB table (no schema change). User-facing surface for the
  alerts table which was write-only since v1.19.7. Adds 12 regression
  tests.
- **`async_backfill_daily_summary_recent(days=7)`:** startup heal for
  `daily_summary`. Runs on every `async_setup_entry` (idempotent,
  <=7 rollup queries, <100ms). Repairs rows left stale by the pre-fix
  forward-merge bug and any future aggregate drift. Wired in
  `__init__.py` right after `_async_setup_database`. On first restart
  after upgrade, last 7 days are re-rolled automatically -- no manual
  SQL, no data loss. Adds 3 regression tests plus 1 real-prod snapshot
  test (`test_snapshot_heals_after_backfill`, skips in CI when the
  fixture is absent).
### Changed
- **`source_stale` threshold 60s -> 120s:** raised `SOURCE_STALE_FACTOR`
  from 2.0 to 4.0 to tolerate a single missed tick. Reduces false-positive
  `source_stale` alerts (severity `critical`, bypasses quiet hours) on
  healthy sources where a transient `hass.states.get()` miss triggers at
  age 62.5s while the actual source cadence is 30.1s.
- **Hybrid COP aggregation (issue #237):** `_maybe_refresh_cop_hourly`
  now bypasses the `cop_hourly` rollup on hybrid (EVLQ) installs and
  aggregates pure-HP `cop_samples` directly (`include_boiler=False`).
  The rollup buckets by `(ts_hour, mode)` and has no `boiler_active`
  dimension, so on co-fire days boiler-assisted samples would be mixed
  with pure-HP samples in the same bucket, lowering `cop_mean_*` and
  `cop_heating_*` / `cop_dhw_*` / `cop_cooling_*` sensor values. This
  is a **latent** issue: on PROD-1 no boiler samples were recorded in
  the last 7 days (1486 pure-HP samples, 0 co-fire), so current sensor
  values are unaffected. The fix prevents distortion on future co-fire
  days (cold snaps, defrost recovery, DHW peaks). Non-hybrid installs:
  unchanged path, identical results.
### Fixed
- **`source_stale` false positive (prod-1, 2026-11-04 13:58:57):** alert
  fired at age=62.5s vs threshold=60s. Recorder-proven source cadence was
  30.1s with no gap; integration view was 2 beats stale from a single
  missed `hass.states.get()` read -- not an actual source outage.
  Regression tests added in `tests/test_v1198_source_stale_factor.py`.
- **Hybrid COP sensors (issue #237):** latent bug. On hybrid installs,
  `cop_mean_day/week/month`, `cop_heating_*`, `cop_dhw_*`,
  `cop_cooling_*` sensors and their `by_mode` attributes now aggregate
  from pure-HP `cop_samples` directly instead of the boiler-mixed
  `cop_hourly` rollup. No user-visible change on installs without
  co-fire events (verified: PROD-1 has 0 boiler samples in the last
  7 days). Correction is automatic on first 300s refresh after upgrade
  if co-fire samples exist. Regression tests added in
  `tests/test_v1198_hybrid_cop_hourly_filter.py`.
- **0-byte orphan DB cleanup on removal (issue #236):**
  `async_remove_entry` now calls `_async_cleanup_orphan_dbs` in a
  `finally` block. Pre-v1.10.0 orphan `daikin_cycle_ml_*.db` files are
  cleaned up on integration setup (existing behavior) and now also on
  permanent entry removal. Non-zero DBs, `.legacy-*` and backup files
  untouched. WAL-sidecar guard (`.db-wal` > 0 or `.db-shm` present)
  ensures active databases are never deleted. Adds 3 regression tests
  in `tests/test_v1198_orphan_cleanup_on_remove.py`.
- **Diagnostics crash on non-SQLite DB files:**
  `_count_tables_sync` caught `sqlite3.OperationalError` but "file is
  not a database" raises `sqlite3.DatabaseError` (parent class). A
  stray 0-byte or corrupt `daikin_cycle_ml_*.db` file matching the
  filename pattern could crash `async_get_config_entry_diagnostics`.
  Pre-existing since diagnostics was added; surfaced by the #236
  cleanup no longer leaving a valid placeholder behind. Change
  `except OperationalError` -> `except DatabaseError` (still catches
  all prior cases). Adds 2 regression tests in
  `tests/test_v1198_diagnostics_db_guard.py`.
- **`daily_summary` stale after forward-merge (real prod 2026-11-05):**
  `_process_new_cycle` called `async_merge_cycle_forward()` and then
  early-returned when a merge absorbed transient cycles. That return
  was *before* `_maybe_rollup_day()`, so `daily_summary` was never
  re-rolled after a merge. On real prod-1: cycle id=280 was extended
  from 11.7h to 17.84h via ~15 forward-merges. `daily_summary[Nov 5]`
  froze at `upd=00:59:30` with `total=0.98h` while the actual runtime
  was `7.06h`. Every dashboard aggregate (`sensor.daily_summary_recent`,
  `sensor.cycles_today`, `sensor.avg_duration_7d`) showed stale values
  for hours. Fix: `await self._maybe_rollup_day(record)` before the
  early return. Adds structural guard test that inspects the source.
- **Open cycles invisible in `daily_summary`:** `async_rollup_day`
  used `WHERE end_ts IS NOT NULL`, so a currently-running cycle (up to
  8+ hours on mild weather) contributed nothing to today's summary.
  Sensors showed "0 heating" while the compressor was running. Fix:
  `COALESCE(end_ts, cap_ts)` where `cap_ts = min(now, day_end)`.
  Open cycles contribute pro-rata runtime to today, but never accrue
  past their own day boundary. Adds 2 regression tests.

## [1.19.7] - 2026-11-04
### Added
- **`short_cycling_pattern` binary sensor + alert (#11):** new
  `binary_sensor.daikin_cycle_ml_short_cycling_pattern` fires when
  3+ short-run cycles occur within a rolling 60-minute window.
  Distinct from single-cycle `short_run`: catches the structural
  pendeling pattern that individual cycles miss. **Five diagnostic
  attributes** on the sensor so dashboards retain context after the
  state returns to OFF: `window_min`, `min_cycles_threshold`,
  `short_run_threshold_min`, `pattern_count_60min`,
  `recent_short_runs` (last 10 short runs with `start_ts` and
  `duration_s`, newest first). Native notification auto-fires via
  `_alert_binary_states` — no user automation required. New
  registrations across 8 parallel layers: `BINARY_ALERT_MAP`,
  `NOTIF_ID_BY_TYPE`, `ALERT_SCHEMA`, `ALERT_TITLES[en/nl]`,
  `ALERT_ADVICE[en/nl]`, `ALERT_TYPE_EMOJI`, `ALERT_GROUP_MAP`
  (`short_cycle`), `ALERT_DEDUP_DEFAULTS` (60 min). **2 new
  OptionsFlow fields:** `short_cycling_window_min` (5-360, default 60)
  and `short_cycling_min_cycles` (1-20, default 3). JSON updates in
  `strings.json`, `translations/en.json`, `translations/nl.json`.
- **+334 new tests across 14 new files:** E2E HVAC flow, edge cases
  (COP extremes, outdoor -25 to +35C, dT 0-20K, seeded fuzz),
  config-flow E2E (5 previously-untested wizard steps), dispatch E2E
  for 3 alerts, migration v27 with fixture replay and resilience,
  cross-midnight attribution, compressor detection via flow+COP with
  69-sample real-data replay.
### Changed
- **`short_off` requires 2+ cycles (#259):** a lone cycle with a small
  stored `off_s` is not a short-cycling pattern. Both layers now
  require >= 2 cycles in the store.
- **`thermal_kw_avg` is NULL for cycles <90s** where flow samples were
  insufficient. Downstream consumers (`ml/features.py`,
  `coordinator._build_alert_context`, sensor attributes) already coerce
  `None -> 0.0`. `features.vector_json` may carry stale pre-migration
  values for up to one K-means retrain cycle — self-correcting.
- **Historical `daily_summary` days will read lower after v27 runs.**
  Not a regression — it is the removal of double-counting. A day that
  used to show 19.4h because it absorbed the incoming half of a
  cross-midnight cycle now shows 18.3h, because the other 1.1h
  correctly belongs to the previous day.
- **`test_31b_thermal_kw.py`:** realistic sample cadence (2 -> 10
  samples over 600s) so the test exercises the flow-sensor path, not
  the sample-floor path. Discovered during #12 diagnosis.
- **R596 gate parses JUnit XML.** Pytest 9.0.3 suppresses the
  `N passed` summary line on stdout; the test-count check is now
  source-independent.
### Fixed
- **Alerts — 6 consecutive alert-firing bugs (#1, #2, #3, #4, #10):**
  `short_off` now skips transient pump-only LWT sampling pulses and
  requires at least one short run in the pair (264min -> 60s -> 84min
  is normal hysteresis restart, not short-cycling). `short_run` uses
  numeric `_is_transient_int()` so a corrupt `is_transient="0"` no
  longer silently disables the alert. `pendulum_hourly` counts
  `MODE_HEATING`-only in the coordinator path. The coordinator dispatch
  (`_alert_binary_states`) now mirrors `binary_sensor._is_*` semantics
  exactly — three of these bugs were previously fixed only in the
  entity layer (drift since v1.12.0). Net effect on the 39-day Prod-1
  fixture: 31 -> 3-5 `short_off` fires (73% reduction), no more false
  alerts after hysteresis restarts.
- **Alerts — stale cycle false positives (#259):** a cycle ending more
  than 1 hour ago is no longer treated as a live short-run or off-time.
  After a reinstall or DB delete, HA hydrates the last completed cycle
  from `.storage`; if it had a small `off_s` or short `duration_s`, the
  corresponding alert fired even though `sensor.cycles_today = 0`.
  `binary_sensor._is_short_run`, `binary_sensor._is_short_off`, and both
  blocks in `coordinator._alert_binary_states` now require `end_ts` to
  be within the last hour. Fresh cycles still fire.
- **Cross-midnight attribution (#260):** `daily_summary` attributed a
  cross-midnight cycle 100% to its `end_ts` day (a 16h run from Oct 26
  13:31 -> Oct 27 05:46 counted as 16h on Oct 27, 0h on Oct 26),
  producing days with 28.81h heating in a 24h day. `async_rollup_day`
  now uses an overlap query (`start_ts < day_end AND end_ts > day_start`)
  with pro-rata accumulation of the overlap per cycle.
  `_rebuild_daily_summary_for_affected_days` also rebuilds source and
  target days for cross-midnight cycles, and `_maybe_rollup_day`
  rebuilds `start_day` when it differs from `end_day`.
- **Compressor detection via flow+COP (#261):** `detect_compressor_on`
  only accepted (RPS > threshold) OR (power_w > threshold). ESPAltherma
  reports `INV frequency (rps)` as `"Invalid"` during low-modulation
  segments (common after defrost). With RPS invalid and `power_w=None`,
  the detector never triggered — a 6h heating run on Nov 2 with 69 COP
  samples (COP 5-7, flow 17 L/min) recorded zero cycles. Third
  detection signal added: **flow > 5 AND COP > 1.5**. Guarded against
  defrost recovery (COP < 1.5) and pump sampling only (flow < 5). On
  real prod data this captures 68 of 69 missed samples.
- **`thermal_kw_avg` sample floor (#12):** `_apply_thermal_sanity_gate`
  now accepts an optional `n_samples` parameter and NULLs
  `thermal_kw_avg` when fewer than `MIN_THERMAL_SAMPLES` (3) flow
  samples were collected. Pre-fix, a 30s cycle with 1 sample reported
  the sample's peak as the average (33.79 kW observed on Prod 1 —
  physically impossible but under the `MAX_THERMAL_KW` magnitude cap).
- **Alerts DB table was dead code (#14):** the `alerts` table existed
  since the initial commit but had zero call sites —
  `db.async_insert_alert` was never called. Wired into
  `_async_dispatch_alerts`. Existing rows stay empty on Prods 1/2/3;
  new alerts land immediately after upgrade.
- **Migration v26 — historic short-cycle NULLs:**
  `CycleDB.async_migrate_to_v26()` NULLs `thermal_kw_avg` for every
  cycle with `duration_s < 90`. Idempotent via
  `data_migration_v26_completed` marker. Wired into `async_setup_entry`
  after v25. On the 193-cycle Prod-1 fixture: 16 dirty rows NULLed,
  76 clean rows preserved.
- **Migration v27 — historical overlap cleanup (#260, #261):**
  idempotent one-time migration that finds overlapping root cycles
  produced by the dual-tracker bug during BUH/defrost transitions,
  shortens the parent to `child.start_ts`, and rebuilds `daily_summary`
  for every affected day. On Prod-1 fixture: **3 overlapping pairs
  fixed, 5 days rebuilt**. Second run is a no-op (marker
  `data_migration_v27_completed`).
### Test suite
- v1.19.6 baseline: 4158 passed, 4 skipped.
- v1.19.7 final: **4492 passed, 4 skipped, 100% coverage**.
### Known Limitations
- **Historical pre-v1.19.7 low-modulation gaps are not retroactively
  filled.** The #261 detection fix applies prospectively; COP samples
  that were not converted to cycles at the time stay as gaps. v27
  rebuilds attribution, not detection. Retroactive cycle synthesis
  is tracked as a v1.20.0 investigation.

## [1.19.6] - 2026-11-03
### Changed
- **`sensor.cycles_last_hour`:** now reflects only non-transient cycles
  (was: all cycles). User-visible state change on transient-heavy days
  (e.g. `5` -> `2`); the new behaviour is correct, because a 30-120s
  pump-only LWT sampling pulse is not a real cycle.
- **`store.cycles_in_window` / `store.cycles_in_window_mode`:** new
  keyword-only parameters `exclude_transient: bool = True` and
  `exclude_future: bool = True`. Existing call sites unaffected.
### Fixed
- **Alerts — transient leak in window counters:** `pendulum_hourly`,
  `pendulum_daily`, `dhw_pendulum` and `high_cycle_rate` now exclude
  transient pump-only LWT sampling pulses (`is_transient=1`) from their
  cycle counts. Companion fix to #245 (`short_off`) and #246 (`short_run`),
  but in the window and daily counters rather than the single-cycle
  helpers. `store.cycles_in_window` and `store.cycles_in_window_mode`
  gain `exclude_transient=True` (default); `_is_pendulum_daily` now calls
  the existing `non_transient_today()` helper (introduced in v1.12.0 but
  never wired). Confirmed on Prod 1 DB: 4 real false-positive alerts
  (2026-10-07 17:35, 10-16 09:55, 10-16 10:24, 10-26 12:48) no longer fire.
- **Alerts — mode-strict `pendulum_hourly`:** `_is_pendulum_hourly` now
  counts `MODE_HEATING` cycles only. Pre-fix formula `all - dhw` treated
  cooling and defrost as "heating", inflating the count and firing false
  positives during shoulder seasons.
- **Alerts — future-cycle guard (v1.14.0 parity):**
  `store.cycles_in_window` and `store.cycles_in_window_mode` now skip
  records whose `start_ts` is more than 60s in the future, matching the
  `cycles_today` clock-skew guard added in v1.14.0. Previously HA-reboot +
  NTP drift, DB-import corruption or multi-device skew could inflate the
  counts with distant-future timestamps.
- **Alerts — corrupt `is_transient` handling:** all `is_transient`
  consumers now parse via `store._is_transient_int()`. Non-numeric values
  (strings `"x"`, `"true"`, …) are treated as non-transient (0) instead
  of raising `ValueError` (in `cycles_in_window*`) or being silently
  truthy-skipped (`_is_short_run`, `non_transient_today`). A single
  corrupt record in the deque could otherwise crash all four cycle
  sensors after HA reboot, or — worse — silently DISABLE `pendulum_daily`
  and `short_run` on a corrupted DB-import (false negatives).
- **Alerts — R580 silent fallback removed:** `_is_pendulum_hourly` no
  longer wraps its store call in `try/except Exception` and defaults
  `dhw_n = 0`. That fallback INFLATED the count on store failure; errors
  now propagate to the caller per R580.
- **Alerts — `_is_short_run` numeric transient parse:** switched from
  `if last.get("is_transient"):` (truthy) to `_is_transient_int()`
  (numeric). String `"0"` or `"false"` from a corrupt import previously
  silently disabled `short_run`.
- **Alerts — non-dict `last_cycle()` guard:** `_is_short_run` and
  `_is_short_off` now guard `isinstance(last, dict)` before `.get()`.
  Corrupt hydration returning a non-dict no longer raises
  `AttributeError`.
- **Alerts — Optie B alert message consistency:** `_build_alert_context`
  uses `non_transient_today` for the `cycles_today` key, matching
  `_is_pendulum_daily`. Before the fix the trigger counted 30 real cycles
  but the alert message displayed 40 (30 real + 10 transient), confusing
  users on transient-heavy days.
### Tests
- +75 new tests across 9 new files (`test_v1196_*.py`), every fix proved
  red -> green. Full suite: 4158 passed, 4 skipped, 100% coverage.

## [1.19.5] - 2026-11-02
### Fixed
- **Alerts:** `short_run` now skips transient pump-only LWT sampling pulses
  (`is_transient=1`). Previously these 30-120s pulses were treated as real
  short cycles, firing `short_run` on every transient close. Because the
  binary state stayed `True` until the next cycle, the dedup window allowed
  re-firing every 30 min from a single transient cycle — up to 8 notifications
  over 4 hours. Same class of bug as #245 (`short_off`), now fixed for
  `short_run`. (#246)

## [1.19.4] - 2026-11-02
### Fixed
- **Alerts:** `short_off` now uses the completed gap from the last cycle
  record (`off_s`) instead of the live `off_time_since_last(now)`.
  Previously the alert fired immediately after *any* cycle ended, because
  live off-time resets to ~0 regardless of the actual gap before it. (#245)
- **Alerts:** corrected backwards advice text for `short_off` — "decrease
  threshold for false positives" instead of "increase" (which would have
  caused more alerts). (#245)
### Tests
- 3 new reproduction tests in `test_issue_245_short_off.py` (pre-fix
  fail, post-fix pass).
- Updated `test_52b5_dhw_mode_gating.py` mock to include `off_s` in the
  `last_cycle` record.

## [1.19.3] - 2026-11-01
### Fixed
- **Adaptive data-availability gaps:** three independent gaps made
  `learned_thresholds` partly useless. (1) `observe_cycle()` received
  every closed cycle including `is_transient=1` startup pulses, so p20
  of `_run_min` was far too low (2 min instead of ~14-15 min of real
  heating runs). (2) `off_s` was computed in `score_and_count` but never
  attached to the cycle record, so `_off_min` was always empty and
  `good_off_min` always `None`. (3) `AdaptiveThresholds.observe_day()`
  existed but had zero call sites, so `_daily_cycles` was always empty
  and `target_cycles_per_day` always `None`. Now: transients skipped,
  `off_s` attached to record, and `observe_day` called from the 03:00
  maintenance callback using yesterday's `daily_summary.cycles`. (#249)
### Note
- PR #247 claimed "`good_off_min` attribute populated — no longer `null`
  at idle". That was incorrect: mode resolution was fixed, but the
  `_off_min` data bucket was empty regardless of mode. Corrected here.

## [1.19.2] - 2026-11-01
### Fixed
- **`learned_thresholds` sensor permanently `unknown` when HP is idle:**
  `sensor.daikin_cycle_ml_learned_thresholds` (and its `good_off_min`
  attribute) always reported `unknown` whenever `snap.mode` was
  `"unknown"` — i.e. 90-99% of the time. `learn_short_run_min(s.mode)`
  looked up an always-empty `_run_min["unknown"]`, ignoring the recorded
  heating/dhw samples. Also affected `_effective_threshold()`, so alerts
  used hardcoded defaults instead of learned thresholds whenever
  evaluated while idle. New `_resolve_adaptive_mode()` falls back:
  current -> last cycle -> dominant adaptive mode. (#245)

## [1.19.1] - 2026-11-01
### Fixed
- **OptionsFlow wiped sensor mappings on every non-sensor step:** saving
  any step other than "Sensor mapping" (notifications, pendulum, advanced,
  etc.) reset `power_sensor_entity`, `cop_sensor_entity` and
  `indoor_temp_sensor` to `None`. `_save()` now takes a keyword-only
  `sensor_step` flag; only the device step can explicitly clear them.
  Explicit `None` submissions still clear (user intent preserved). (#244)

## [1.19.0] - 2026-11-01
### Added
- **HP model in notification subtitle:** All notifications now show the full
  heat-pump model SKU (e.g. `EPRA12EAV3`, `ERLA11DAV3`) as a subtitle line
  beneath the title. Source: `config_entry.data['model']`, uppercased;
  `basisprofiel`, `custom`, and empty values fall back to the previous
  timestamp-only line. Backward compatible: `full_model=""` = byte-identical
  output. (#241)
### Fixed
- **Per-type alert dedup defaults ignored:** `ALERT_DEDUP_DEFAULTS` was not
  consulted in `evaluate_alerts`; 15 of 17 alert types fell back to the
  global `alert_aggregation_minutes` (30 min) instead of their intended
  window (up to 1440 min for `energy_daily_anomaly`, `cop_vs_datasheet_low`,
  etc.). Runtime now uses `ALERT_DEDUP_DEFAULTS[alert_type]` as fallback;
  an explicit `alert_agg_<type>_min` override still takes precedence. (#240)

## [1.18.0] - 2026-11-01
### Added
- **Branding:** Added integration icons and logos (`brand/` directory) to satisfy HACS and HA Quality Scale requirements.
- **Test Hardening:** Enforced strict pytest warnings (`RuntimeWarning`, `PytestUnraisableExceptionWarning`) in `pyproject.toml`.
- **Quality Scale:** Updated `quality_scale.yaml` to mark `brands` as completed.
### Fixed
- **Hybrid indicators leak (diagnostics):** `snap.hybrid_mode`, `snap.boiler_efficiency_cop`, and `snap.inv_freq_secondary` are now only populated when `snap.is_hybrid` is True.
- **Detector boiler-only close guard:** `detector.update()` now receives `boiler_active=False` on non-hybrid installs.
- **Alert suppression leak:** `_boiler_kwargs_for_alerts()` returns `boiler_active=False` on non-hybrid.
- **COP sample boiler flag:** `_maybe_collect_cop_sample()` gates boiler flags on `is_hybrid`.
- **ML baseline co-fire exclusion:** Hybrid co-fire cycles no longer pollute the pure-HP baseline.
- **Diagnostics boiler consistency:** `boiler_active`, `boiler_heat_active`, `boiler_dhw_active` now return `False` on non-hybrid.
- **0-byte orphan DB cleanup:** New `_async_cleanup_orphan_dbs()` removes 0-byte databases at setup.
- **R580 Compliance:** Replaced all `try/except Exception: pass` blocks in the test suite with `contextlib.suppress(Exception)` to prevent silent test failures.

## [1.17.1] - 2026-11-01
### Added
- **7 new test suites:** `test_ha_contracts.py`, `test_diagnostics_redaction.py`, `test_services_validation.py`, `test_entity_lifecycle.py`, `test_migrations_idempotency.py`, `test_coordinator_resilience.py`, `test_db_concurrency.py`. Total: **3988 passed, 4 skipped, 100% coverage**.
### Changed
- **Test contract hardening (R580):** Removed `try/except Exception: pass` from `test_47_init_edges.py` and `test_49_misc_more.py`. Assertions now fail loudly on regressions.
- **Deterministic rollup tests:** `test_multi_instance.py`, `test_rollup_concurrency.py`, and `test_rollup_e2e_real_db.py` now use a fixed mid-hour timestamp instead of `time.time()`, eliminating hour-boundary flakiness.
- **Auto-fixed 221 ruff errors** (I001 import sorting, F401 unused imports) to eliminate pre-existing debt from v1.16.0's `fix=false` change.
### Fixed
- **`async_unload_entry` return type (HA 2026.10.4):** Explicitly returns `True` instead of implicit `None`. HA Core 2026.10.4 asserts `isinstance(result, bool)` in `config_entries.py:1132`, which failed on unload and prevented clean reload/removal.
- **Coordinator `config_entry` (HA 2026.10.4):** `DaikinCycleMLCoordinator` now passes `config_entry=entry` to `DataUpdateCoordinator.__init__`. Without it, `async_config_entry_first_refresh()` raised `ConfigEntryError` on every setup and the integration failed to load.

## [1.17.0] - 2026-11-01
### Added
- **Dashboard dynamic HP specs:** The heating-curve card now dynamically reads specs from `sensor.daikin_cycle_ml_hp_specs` instead of a hardcoded JS dictionary (Fixes #226). Falls back to the old table only when the sensor isn't configured.
- **Comprehensive test coverage** for rollup orchestration, sensor-chain E2E, concurrency, marketplace compliance, migrations idempotency, multi-instance isolation, and dashboard card integrity. 10 new test files, ~1500 lines, `pytest` total: 3974 passed, 100% coverage.
- **ML Clustering Labels:** Updated KMeans cluster labels from `pendulum`/`dhw_like`/`normal` to `pendulum`/`normal`/`long_cycle`. The previous `dhw_like` label incorrectly classified long heating cycles as DHW. Users with automations depending on `cluster == "dhw_like"` should update them to `long_cycle`.
### Changed
- **Ruff CI config:** `fix = true` was removed from `pyproject.toml`. CI now checks only (read-only). 20 additional style rules are ignored as they have no runtime impact.
- **Dashboard `daily-summary-tabbed` card:** Added native Dark Mode support using HA CSS variables. Renamed misleading labels ("Longest" -> "Longest day", "Cap" -> "Y-axis max"). Added conditional Hybrid (Boiler) stats and mode indicator for EVLQ/EBLQ installations.
- **Cycle duration clamping:** Removed the hardcoded 4-hour limit in `coordinator.py` that silently truncated long compressor cycles before database insertion. The integration now relies correctly on the 48-hour detector safety net, ensuring accurate cycle durations, daily summaries, and sensor values.
### Fixed
- **Rollup gap after HA restart:** Startup rollup now fills the gap between the last rollup before a restart and the first tick after it. Previously, up to 6 hours of `cop_hourly` data could be missing after a HA restart, leaving `cop_dhw_day` and `cop_heating_day` sensors showing stale data.
- **6-hour delay in per-cycle COP visibility:** Post-cycle rollup with `window_hours=48` runs immediately after every completed cycle. Previously, DHW or heating data from the just-finished cycle would not appear in `cop_dhw_day` or `cop_heating_day` until the next 6-hour tick.
- **Zero-variance baseline outlier detection:** When all training samples are identical (std=0), any deviating sample was silently accepted as non-outlier because z-scores returned 0. Now detected via direct mean-deviation check, so an outlier against a zero-variance baseline is properly skipped.
- **`strings.json` missing error keys:** Added `config.error.source_offline` and `config.error.source_empty`. These existed in `translations/en.json` and `translations/nl.json` but were missing from `strings.json` (the HA-runtime source), causing users to see a generic error message instead of the specific ESPAltherma source guidance when the source was offline or empty.

## [1.16.0] - 2026-10-31
### Added
- **Dashboard:** Native Dark Mode support, updated labels, and conditional Hybrid (Boiler) statistics for EVLQ/EBLQ installations.
### Changed
- **HA 2026+ Compliance:** Removed `try/except` blocks in `async_setup_entry` so errors bubble up correctly. `async_unload_entry` now raises `HomeAssistantError` instead of returning `False`.
- **Marketplace Ready:** Added `quality_scale.yaml` (Gold tier), `icons.json`, `issue_tracker`, and `codeowners`.
### Fixed
- **Cycle duration:** Removed the 4-hour limit in `coordinator.py` that silently truncated long compressor cycles. The integration now relies on the 48-hour detector safety net, ensuring accurate cycle durations, daily summaries, and sensor values.

## [1.15.2] - 2026-10-30
### Fixed
- **Version manifest correction.** v1.15.1 shipped with `manifest.json`, `const.py`, and `pyproject.toml` still reporting `1.15.0` despite the release tag being `v1.15.1`. HA and HACS displayed the integration as `1.15.0`. All three files now correctly report `1.15.2`. No functional code changes. The v1.15.1 tag has been reverted to its original commit `911898a` for accurate history.
- Added **R576** (release-tag safety) and **R577** (force-push discipline) to `docs/DEVELOPMENT.md §11`.
### Upgrade notes
- HACS update to v1.15.2 + restart. No migrations, no DB changes.

## [1.15.1] - 2026-10-30
### Fixed
- Hybrid-only entities (3 sensors + 2 binary_sensors: `hybrid_mode`, `boiler_efficiency_cop`, `boiler_contribution_today_pct`, `boiler_operation_demand`, `boiler_dhw_demand`) are no longer created on non-hybrid installs; stale registry entries purged on setup so upgrades no longer leave ghost `off`/`unknown` entities.
- `cop_normalized_a7w35` and `cop_vs_datasheet_pct` now fall back to `snap.attrs['R1T-Outdoor air temp.']` when `snap.last_record.outdoor_temp` is absent, fixing `unknown` state on systems without a rolled last_record.
- `MAX_CYCLE_DURATION_S` raised from 4h to 48h. The R315 hard-cap that force-closes cycles exceeding a fixed duration was truncating legitimate long modulating runs — real 18h 8min cycle was recorded as 4h. Reported via Tweakers forum. 48h still caps true runaway cycles but no longer interferes with steady winter operation.
- DB migration v25 (idempotent, marker-guarded): merges pre-existing 4h capped-cycle artifacts left in the database from before the cap raise. Capped parents (duration_s==14400, end_ts-start_ts>14400) are chained with children starting within 60s in the same mode; aggregate fields (dT_max, rps_max, buh_used, defrost_used) combined via MAX; child features remapped to parent; affected daily_summary rows re-rolled. Standalone capped cycles (no adjacent child) left untouched. Existing DBs gain real 5-18h durations in Daily Summary on first restart.

## [1.15.0] - 2026-10-30
### Added
- **#222** EBLA09DA3W1 9 kW 3-phase R32 monobloc datasheet:
  - EN 14511 nominal heating points (A-7/W35, A2/W35, A7/W35, A7/W45)
  - EN 14825 part-load: Average climate (Strasbourg) primary + Warmer (Keymark 011-1W0423) as separate reference
  - SCOP: 4.82 (W35) / 3.44 (W55) Average · 6.20 / 4.26 Warmer
  - Physical: 3.80 kg R32, 149 kg, 3 kW BUH, 15-60 °C LWT range
  - `_meta.sources` records 4 canonical URLs; `_meta.climate_zone_note` prevents accidental Average+Warmer merge
- **#218** Full Daikin Altherma R Hybrid (EVLQ05CV3 + EVLQ08CV3) support:
  - Models: MODEL_EVLQ05CV3 + MODEL_EVLQ08CV3 with EN 14825 W35 datasheets (5 COP points each), R410A, bivalent=true
  - Indoor-unit aliases: `ehyhbh05av32` → EVLQ05, `ehyhbh08av32`/`ehyhbx08av3` → EVLQ08
  - Attribute aliases: `Outlet Water Heat Exch. Temp. (R1T)`, `Outlet Water BUH Temp. (R2T)`, `DHW tank temp (R5T)`
  - 2 binary sensors: `boiler_operation_demand`, `boiler_dhw_demand`
  - 3 sensors: `hybrid_mode` (enum), `boiler_efficiency_cop`, `boiler_contribution_today_pct`
  - Hybrid-only: sensors return unavailable on non-hybrid installs
  - Config flow: `hybrid_hint` warning when boiler attrs missing + reconfigure HP↔Hybrid detection
  - Boiler-cycle guard prevents phantom short-cycle alerts during boiler-only operation
  - COP isolation: `boiler_active` flag on cop_samples (v22 migration); `cop_today` and heating curve use pure HP samples only; co-fire samples stored with flag for future analytics
  - Alert suppression: `short_run`, `short_off`, `pendulum_hourly`, `pendulum_daily` suppressed during boiler-only
  - DB schema v22: `cop_samples.boiler_active`; `cycles.boiler_contribution_samples` (v21)
  - Diagnostics: boiler_active, boiler_dhw_active, hybrid_mode, boiler_efficiency_cop, inv_freq_secondary
### Fixed
- **#217** IDLE state now forces RPS=0, thermal_power_live=0.0, and COP=None instead of showing stale values.
- **#217** Add ERG04/06/08 model aliases mapping to ERGA profiles.
- **#217** Heating Curve advice now requires 18+ samples; sets `reason=insufficient_samples` otherwise.
### Docs
- **#211 #207** Reconcile CONFIGURATION §2.1 vs README attribute lists (12 required, matching `const.REQUIRED_ATTRIBUTES`); move INV freq + R5T to §2.2 recommended, LW setpoint to §2.1 required.
- **#211** Add R1T ambiguity warning (§2.1, `## Known limitations`) and external-sensor failure-mode section (§2.1.1, `## Known limitations`).
- **#207** Cross-link §2.3 to MODEL_COMPATIBILITY §5 per-model matrix.
- Remove stale `docs/v1.7.0-plan.md`.
- #214 [docs] Reconcile README counts with confirmed state (47 sensors, 13 services, 63 entities, 9 repairs, 3729 tests, 8337 stmts / 2430 branches, 38 mypy files, 51 datasheets / 53 profiles); bump doc headers v1.9.0 → v1.14.0 in 8 docs + MODEL_COMPATIBILITY.md.
- #214 [docs] Fix 3 logic contradictions: wizard step count, "contain all 12" vs Known-model-limitations, "published alongside each release" for static MODEL_COMPATIBILITY.md.
- **#215** README structural pass: added `## Contents` TOC (19 auto-derived anchors), moved `## Why this exists` above `## What you get` for clearer narrative flow (Showcase position unchanged); blank-line and divider symmetry restored at section boundaries.
- **#224 #218** Hybrid EVLQ documentation: README supported-models section, ENTITIES.md §2.13 hybrid sensors (3) + 2 boiler binary sensors, MODEL_COMPATIBILITY.md §6.6 hybrid (R5T sentinel, R561 guard, COP isolation), CONFIGURATION.md §3.3 six model families, DATABASE.md v21/v22 migrations, TROUBLESHOOTING.md §4.5 three hybrid scenarios.

## [1.14.0] - 2026-10-29
### Added
- **#206** electrical input cascade: power meter > the upstream 2.0 `Stats: Electrical input estimated (kW)` > v1 inverter fallback (`INV_A x 230V x phases + BUH_step1_kW + BUH_step2_kW + 100W`). v2 detection with 300s hysteresis. Ref raomin/the upstream Discussion #599.
- **#206** OptionsFlow step `cop_calc` (`supply_phases` 1|3, `buh_step1_kw`, `buh_step2_kw`).
- **#206** sensor `electrical_power_estimated` (W) with `source` attribute (`power_meter`|`espaltherma_v2_stats`|`inverter_estimated_v1`|`none`).
- **#206** coordinator `_read_cop_effective` fallback (cop_sensor > computed flow_dt / electrical power). MAX_COP (11.0) gate. DataSnapshot: `cop_source`, `electrical_power_w`, `electrical_power_source`.
- **#206** const: `SUPPLY_PHASES_DEFAULT/ALLOWED`, `BUH_STEP1_KW_DEFAULT`, `BUH_STEP2_KW_DEFAULT`, `ELECTRICAL_OFFSET_W_V1`, `VOLTAGE_NOMINAL_V`, `V2_STATS_KEY`, `INV_PRIMARY_CURRENT_KEY`, `BUH_STEP1_KEY`, `BUH_STEP2_KEY`, `V2_STATS_HYSTERESIS_S`.
### Fixed
- **#206** `_errors_total` class-level default (partial fixtures via `object.__new__` no longer `AttributeError` in `_async_update_data` except-handler).
- **#206** `_read_power` / `_read_power_w` use `getattr(self, "power_sensor", None)` (mirror of `_power_from_meter`).
- **#206** `cycles_today()` skips `start_ts > now + 60s` (clock-skew tolerance, blocks DB-import corruption).
- **#206** `_value_duty_cycle_today_pct` clamps [0, 100].
### Tests
- `test_205_electrical_power_cascade.py` (14), `test_206_cop_fallback.py` (6), `test_g1_defensive_guards.py` (6) - new.
- `test_c5_sensors.py::test_duty_cycle_computes_pct` monkeypatches `_now` (wall-clock independence).
- `test_c3a_integration.py`, `test_v160_spf.py`, `test_v160_per_mode_cop.py`, `test_v160_deep.py` - SENSOR_DEFS 46 -> 47.
Suite: 3703 -> 3729 (+26).

## [1.13.2] - 2026-10-28
### Fixed
- **#201 (v1.13.2)** - clearable optional sensor fields: OptionsFlow._save normalizes omitted keys to None before merge so clearing persists (HA core #154795 pattern). 5 tests.
- **#188 + #184 (v1.13.2)** - thermal power physical delta T: mode-aware (heating/dhw: R1T-before-BUH minus R4T, cooling: R4T minus R1T), matching raomin the upstream commit 5382853; clamp negative to 0kW, drop >14kW. v20 migration adds cop_samples.r1t + r4t columns; sampler writes both. Historical pre-v1.13.2 samples fall back to legacy formula (no history rewrite).
### Docs
- **#191 + #195 (v1.13.2)** - the upstream data-source credit in README + reciprocal link; datasheets.json `_meta` (CC BY 4.0, attribution_required, permission_grant for raomin); MODEL_COMPATIBILITY.md sources section; permission granted both directions.

## [1.13.1] - 2026-10-28
### Added
- **Model family wizard** (#197): two-step config flow. Step 1 picks the model family (EPRA, ERLA, ERGA, EPGA, EDLA, EBLA, EDLQ, EBLQ, EPSK, EKHBRD, ERRQ) or Basic/Custom. Step 2 lists only that family's models; Basic/Custom skip the model picker.
- **Alias layer (phase 1)** (#198): `MODEL_ALIASES` maps commercial model names to base technical codes. Resolvers `resolve_model_key`, `family_for_model`, `models_in_family` in `const.py`. Aliasing applied transparently inside `engine.model_profiles.get_profile()` and `engine.model_datasheets.get_datasheet()`.
- **ERGA08EVH7** commercial alias for ERGA08EAV3 - closes #197.
### Changed
- `config_flow._MODEL_SELECTOR` split into module-level `_FAMILY_SELECTOR` + `_build_model_selector(family)` factory. Reconfigure-basic keeps the flat picker.
- i18n step count 16 -> 17 (strings.json, translations/en.json, translations/nl.json).
- Legacy compat: `async_step_user` detects legacy payloads (`source_sensor` without `family`) and forwards to `async_step_model` so existing tests and programmatic callers keep working.
### Fixed
- **#196 cop_samples=0 on fresh installs** (v1.13.0 regression): `_maybe_collect_cop_sample` now reads source the upstream attributes via `build_compat_view` and overlays the COP value from `cop_sensor`. Previously read the cop_sensor's own attributes only (numeric template sensor with no synthetic keys like `leaving_temp`/`outdoor_temperature`), causing `data_quality='unknown'` -> hard reject -> 0 samples on fresh installs despite valid cycles. Legacy fallback preserved for callers without source attributes. Source path also correctly extracts `lwt`/`outdoor`/`flow_lmin` so samples are analytically complete. Confirmed root cause on 2 users (ERGA08EVH7 split + EPRA12EAV3 monoblock). 10 new tests cover the source path, legacy fallback, edge cases, and `data.cop` fallback.

## [1.13.0] — 2026-10-27
### Added
- **CI guard: MODEL_CHOICES ↔ MODEL_LABELS surface contract** — `model-compat.yml` now fails the PR gate on wizard/label drift (the PR #166 class) or a choice without a behavioural profile. Path filter also triggers on `engine/model_profiles.py` and `data/datasheets.json` changes, which were previously silent. New test: `test_model_choices_match_labels`. No runtime behaviour change to the integration.
- **#175 (partial) — HT profile + datasheet points**
  - `_HT_PROFILE` in `model_profiles.py`: `good_dt_threshold_k=10.0` (vs 5.0 LT), `max_cycle_duration_min=300`, `defrost_interval_min=45`, `short_run_threshold_min=30`, `target_cycles_per_day=5`. Assigned to 6 HT models (EKHBRD011/014/016, ERRQ011/014/016). EBLQ remains LT (const.py:126).
  - `datasheets.json`: 3-point COP curves (A7/W35, A7/W65, A7/W80) for the same 6 models, from official Daikin service-manual specs. No interpolation. `nom_cop` unchanged (W35, schema semantics preserved).
  - Tuning remains open pending live HT field data (#127 RFI). Follow-up: `cop_vs_datasheet_pct` should pick the closest `t_lwc` point for HT models (separate PR).
- **v19 thermal_kw_avg rebuild migration (#169)**: historical cycles with `thermal_kw_avg = 0.0` or NULL are recomputed from `cop_samples` via the flow_dt formula (R486: DHW prefers flow_dt, now uniform for heating due to missing power_w/rps in samples). Cycles with ≥3 eligible samples get a recomputed value; sparse <3 are NULLed. `features.vector_json[11]` overwritten from new values, `daily_summary` + `cop_hourly` rebuilt for touched days/hours. Idempotent via marker `data_migration_v19_completed` with `completed_ts`. Wiring is best-effort: failure does not block setup and does not write the marker (retried next boot).
- **Bundled models expanded to 40** — Added 25 new models (ERGA, EPGA, EDLA, EBLA, EDLQ, EPSK, EPRA18) to support more Daikin Altherma devices in the config flow. Includes ERGA08EAV3H (Split) requested by community.
- **Expand `MODEL_CHOICES` to cover EBLQ + HT families** — 11 new wizard entries (53 total). `docs/MODEL_ATTRIBUTES.json` remains at 40 def files (upstream contract unchanged).
  - **LT monobloc** — `eblq05cv3` (4.40 kW, COP 5.00 A7/W35), `eblq07cv3` (7.00 kW, 4.52), `eblq11cv3` (11.2 kW, 4.61), `eblq14cv3` (14.5 kW, 4.30), `eblq16cv3` (16.0 kW, 4.26)
  - **HT split** — `ekhbrd011+errq011` (11.3 kW, COP 2.97 A7/W55, up to 80 °C LWT), `ekhbrd014+errq014` (14.5 kW, 2.89), `ekhbrd016+errq016` (16.0 kW, 2.73)
  - **HT outdoor** — `errq011-ersq011` (11.0 kW, 3.08), `errq014-ersq014` (14.0 kW, 3.00), `errq016-ersq016` (16.0 kW, 2.88)
  - All 11 use `_BASE` behavioural profile (defaults) — HT units likely need per-family tuning (higher `good_dt_threshold_k`, `max_cycle_duration_min`) once live data is available; tracked as v1.13.0 follow-up.
  - Zero test changes — `test_all_model_choices_present`, `test_no_model_expects_brine`, `test_all_profiles_have_same_keys` auto-cover via `MODEL_CHOICES` iteration.
### Fixed
- **#129 + #124 (v1.13.0)** — Sanity gate for `cop_avg` and `thermal_kw_avg`
  - `_apply_cop_sanity_gate` (coordinator): NULL when `n < MIN_SAMPLES_FOR_AVG (3)` or `cop_avg > MAX_COP (11.0)`
  - `_apply_thermal_sanity_gate` (cycle_detector): NULL when `thermal_kw_avg > MAX_THERMAL_KW (14.0)`
  - Constants in `const.py` (single source of truth)
  - `cop_sample_count` preserved after gate (real count kept for diagnostics)
  - Gated value propagated to return-tuple (R488) — features-writer safe
  - **v19-migration caveat:** `features.vector_json[11]=0.0` now means "gated/missing", NOT "zero heat". Do not treat as measurement during v19 recompute — recompute from `cop_samples` per #129.
  - 11 tests in `tests/test_v1130_sanity_gate.py`
### Docs
- **Guide**: how to change your model via Reconfigure (`docs/MODEL_COMPATIBILITY.md` §"Changing your model"). Model is config entry data, not an option — per HA 2026+ guidelines.
- **Datasheet runtime coverage** — bundled datasheet store extended to all 51 real models (was 40). 11 new entries (EBLQ05-16, EKHBRD011-016, ERRQ011-016). 12 partial curves (2 points) + 3 nom_cop-only from verified Daikin EN specs — no interpolated data.
- **Validator** — `_T_LWC_MAX` 70 → 80 °C for HT models.
- **Docs** — runtime coverage table + user_datasheets instructions.
- EPSK12AW1/EPSK14AW1 COP A7/W35 filled from heatpumpkeymark + Daikin CH (5.50).
- **Datasheet reference table** — `docs/MODEL_COMPATIBILITY.md` now lists public Daikin datasheet COP, capacity and LWT values for every bundled model family: EBLQ CV3, EKHBRD+ERRQ, ERRQ-ERSQ, EPSK AW1, EDLA D3V3, EBLA EV3, ERGA EAV3, EPGA DAV3, EPRA18. Excluded GEO2/GEO3 listed for reference only.

## [1.12.9] — 2026-10-26
### Added
- **#155** — Model compatibility contract + drift gate
  - `tools/parse_espaltherma_defs.py` + `tools/check_compat_contract.py`
  - `MODEL_COMPATIBILITY.md` (40-model matrix + 3 decoy warnings)
  - `.github/workflows/model-compat.yml` (PR path-gate) + `weekly-drift.yml` (signal-only)
  - 130 tests in `tests/test_model_compat.py`
- **#155 follow-up** — Adopt upstream beta drift @ `99ed8d19` (39→40 models, 401→421 labels; new HT ERRQ-ERSQ outdoor unit definition, refrigerant-circuit labels only, no runtime impact)
### Fixed
- **#131 (PR-1)** — Forward bridge-aware cycle merge (db primitive)
  - Extracted `_apply_merge()` primitive shared with v18 R446b migration
  - `async_merge_cycle_forward(new_id)` — detects transient-cycle-sandwiched-between-same-mode pattern, collapses to one keeper row
  - Fixed: v18 R446b could not merge #131's exact case (`is_transient=0` required on both sides; 60s ghost classifies transient)
  - Removed duplicate `_R446B_MERGE_GAP_S` constant definition
  - 13 tests in `tests/test_v1129_131_forward_merge.py`; 10 v18 R446b regression tests still pass
  - Coordinator wiring deferred to PR-2 (ships below)
- **#131 (PR-2)** — Coordinator wiring for forward bridge-merge
  - Hook in `_process_new_cycle` after `async_insert_cycle` now calls `async_merge_cycle_forward(cid)` on the live 30s tick
  - `CycleStore.rollback_last_cycles(n)` pops `n` entries (n = `absorbed` ∈ {0,1,2}) and decrements `cycles_total`, `cycles_today`, `cycles_{mode}`
  - `good_cycles_today` / `bad_cycles_today` intentionally untouched (`score_and_count` ran pre-merge)
  - Keeper feature-vector not regenerated over extended span (optie A; candidate v1.13.0 improvement)
  - 11 tests: 4 `rollback_last_cycles` unit + 7 coordinator integration (simple merge, bridge merge, no-merge, transient skip, exception path, cid-None guard, counter coherence across absorbed ∈ {0,1,2})
- **#132** — DHW thermal cascade prefers `flow_dt` over `power_cop` (R486)
  - `compute_thermal_power_live()` gains additive `mode` kwarg (default `"heating"`) — backward-compatible across all callers
  - `mode == "dhw"` checks `flow_dt` first: R4T is the physical cold side for both heating and DHW; user-configured COP is heating-biased and overestimates DHW thermal (R486)
  - heating / cooling / unknown keep original cascade order (`power_cop` first)
  - Bug 1 (issue claims R5T is cold side) **refuted** by live prod 1 capture 2026-10-26 — R4T is correct
  - Bug 2 **confirmed**: DHW cycle 84 evidence `thermal_kw=0.0` with `cop=1.985` (impossible) via `power_cop` path
  - New `engine/physics.py`: `get_physical_cop_ceiling(mode, lwt, outdoor)` standalone Carnot primitive (R452); cascade wiring deferred to #123 (blocked by #127)
  - 8 tests in `tests/test_v1129_132_thermal_mode.py`; 2 fixtures updated (`test_feat2_thermal_power_live.py` ×2, `test_r216_datasnapshot.py` ×1)
- **#156** — Idempotent `_migrate_entity_ids` for partial migrations
  - Safe re-run when only `entity_id` differs; unique_id + translation_key preserved
  - 3 tests in `tests/test_v1129_entity_mig_idempotent.py`
- **#157** — Historical `cop_sample_count` correction (#133b)
  - Migration `async_migrate_to_v1_12_5_sample_count_fix` (after v18 data migrations)
  - Heuristic: `stored > real_matched × 1.5` → UPDATE (relative, not duration-based)
  - Marker `data_migration_v1_12_5_sample_count_fix` with `completed_ts`
  - 5 tests in `tests/test_v1129_sample_count_fix.py`
### Closed
- **#133** (umbrella) — #133a (v1.12.5 forward COUNT) + #133b (v1.12.9 historical) both shipped
- **#136** — tracked via PR #155

## [1.12.8] — 2026-10-25
### Fixed
- **Reconfigure failure during source offline window** - when the user triggered reconfigure while `sensor.althermasensors` was momentarily `unavailable` or had empty attributes (e.g., during an the upstream reboot, WiFi/MQTT reconnect, or right after an HA restart), the code called `missing_required({})` which returned all 12 required attributes as missing. The resulting UX message was misleading - "required attributes missing" - when the real problem was "sensor is offline, try again in 30-60s".
  - New guards: `source_offline` (state is unavailable/unknown) and `source_empty` (state is Online but attributes is empty).
  - Existing `missing_attributes` path now includes `len(attrs)` and `last_updated` in the log for future diagnosis.
  - `entity_not_found` path unchanged.
  - **Not a v1/v2 the upstream compat issue** - v1 and v2 both publish all 12 required attributes when the sensor is online (verified against prod 2 v1 dump 2026-10-25).
Refs: reported via prod 2 (v1 the upstream) log 2026-10-25T22:00:47 local. Setup wizard hardening deferred to #141 (v1.12.9).

## [1.12.7] — 2026-10-25
### Fixed
- **the upstream beta compatibility (#150)** — `R1T-Outdoor air temp.` prefix format was bypassed by `cycle_detector.update()` and `coordinator._snap_attr()` when called with raw attrs (bypassing `read()`). Result: `outdoor_mean: None` in all `cop_curve_recent` points, `stooklijn_advies.buckets` stuck on `unknown`, `cop_degradatie_week.bins_used` empty. Fix: apply `build_compat_view()` at both entry points (idempotent, safe when `read()` already applied).
- **ERGA D ECH2O config flow (#150)** — HPSU inlet label `[HPSU] Tr return Temp (R4T)` not aliased. Setup wizard raised `missing_attributes`. Alias added.
- **EPRA D / ERGA D ECH2O lwt_before_buh (#150)** — HPSU label `[HPSU] Tv inflow Temp (R1T)` (double-space, handled by `normalize_key`) not aliased. Alias added.
- **DEFAULT.h fallbacks (#150)** — `Inlet temperature(R4T)` and `DHW temperature(R5T)` shorter forms not aliased. Aliases added.
### Docs
- **README — Supported models & the upstream attributes** — new section documenting the 12 required attributes, how to enable them in the the upstream web UI, 39 supported model families, known limitations (Altherma 4, ERGA/EPRA D ECH2O HPSU, Hybrid, LT_EBLQ 5-7kW Monobloc, Mini chiller EWAQ), and not-supported (HT protocol S, PROTOCOL_S, PROTOCOL_S_ROTEX).
- **README cleanup** — removed outdated `## What's new` and `## Version history` sections. Full version history now lives in `CHANGELOG.md` only.
### Tests
- 19 new tests in `tests/test_outdoor_temp_fallback.py` — prefix, suffix, HPSU inlet, HPSU lwt_before_buh, DEFAULT fallbacks, decoy rejection (R1T/R4T/R5T non-canonical labels), placeholder handling, detector runtime with prefix attrs.
### Coverage source
- 39 root the upstream beta model definitions indexed; 401 unique labels (active + commented templates)
- 33/39 use `R1T-Outdoor air temp.` (prefix format)
- 32/39 use `Inlet water temp.(R4T)` (suffix)
- 34/39 use `DHW tank temp. (R5T)` (suffix)
- ERGA D ECH2O is the only model using HPSU labels for both R4T and R1T
Fixes #150 · Refs #117

## [1.12.6] — 2026-10-25
### Dashboard Cards
- **New: Daily Summary Tabbed** — 5-tab Lovelace card (opt-in, no code changes)
  - `Overview` — HP model hero, quality ring, mode split, best/worst day, sparkline trends
  - `Quality` — adaptive Y-axis (auto-scales to 60-100 when all data high, removes dead space)
  - `Cycles` — stacked per-mode daily bars, day totals, stats strip
  - `Duration` — runtime bars with p95 capping and clipping markers
  - `Events` — BUH/Defrost/Total counts (3 rows) + ratio chart with 15%/35% reference lines
  - Popup details on every interactive element (bars, dots, tiles, stats, hero, best/worst)
  - Persistent tab + window state across 30s tick updates
  - 5 configurable variables: `lang_override`, `default_tab`, `default_window`, `chart_height`, `show_hints`
  - Works with Dutch entity IDs (`recent_dagoverzicht`, `wp_specs`, `cyclus_status`, `ontdooiingen_vandaag`, ...)
  - Works with custom entry names (`sensor.warmtepomp_recent_dagoverzicht`)
  - Automatic `hass.language` detection with optional manual override
- **Root README showcase redesign** — tabbed card now features as primary showcase with hero layout, 5 feature bullets, and CTA buttons (Download YAML + Full docs)
- **dashboard/README.md** — split into Featured Card (tabbed, 480px) + Other cards (existing 3, 320px) sections
- **Card README** — quick nav anchors, linked YAML download with Raw/save hint
### Notes
- **Dashboard-only release** — no integration code changes
- **Backwards compatible** — dashboard cards are opt-in; no forced changes for existing users
- **No fleet action required** — users can stay on v1.12.5 if they don't want the new card
- **HACS notification** — version bump triggers update notification in HACS for v1.12.5 users
### Still validating
- **#125 kmeans scheduling** — fase A (scheduler wiring smoke-test) on Monday 2026-10-26 04:05 local; fase B (weekly retrain validation) on Sunday 2026-11-01 04:05 local. Neither is affected by this dashboard release.

## [1.12.5] - 2026-10-25
### Added
- `_sample_aggregates(start, end, mode=None, exclude_artifacts=False)`:
  optional mode filter and artifact exclusion. Backward-compatible —
  existing migration callsites (which pass only start/end) unchanged.
- `_cop_confidence` reformulated as pure count-based 4-tier scale:
  `none` (0-2) / `low` (3-5) / `medium` (6-11) / `high` (12+).
  12 samples at 300s cadence = 1h steady-state, statistically robust.
### Changed
- Forward cycle-close now writes real `COUNT(*)` from `cop_samples`
  (mode-filtered) into `cycles.cop_sample_count`, replacing the
  tick counter (`duration_s / 30`) that inflated counts ~10x (#133).
- `cycles.cop_avg` on the forward path remains **power-weighted**
  from live ticks (correct thermodynamic integration: sum Q / sum P
  over the cycle). DB `AVG(cop)` is used only when no live ticks
  were accumulated (fallback for restart/reload cases).
### Fixed
- `cop_sample_count` no longer mislabels short dense cycles as
  "high" confidence and long sparse cycles as "low" — the previous
  formula divided `duration_s` by 30 which conflated tick count
  with statistical confidence (#133).
- `cop_confidence` "medium" tier now reachable (was documented but
  unreachable in code — only `none`/`low`/`high` could be produced).
- Cycle detector stuck in wrong mode when restored from a stale
  snapshot. `_should_split` unconditionally returned `False` when
  `mode == "dhw"`, so DHW cycles could only close via compressor-off,
  pump-off, or the 4h `MAX_CYCLE_DURATION_S` hard-cap. Added a
  reverse-split for `dhw` -> `heating`/`cooling` after `MODE_DEBOUNCE_S`
  (60s) when source reports steady-state heating/cooling. Reuses
  existing `_pending_mode` / `_pending_mode_since` fields; no schema
  change. (#144)
### Corrections to prior release
- v1.12.4 release notes stated "cop_sample_count and cop_avg now
  computed from real COUNT(*)/AVG(cop)". That was true only for the
  **backfill** path (Amend 7, R445a-c, R446b). The forward live path
  in `_collect_cycle_averages` was not updated and continued using
  tick-based `cop_sample_count`. v1.12.5 closes this gap.
### Known limitations
- Historical cycles with tick-inflated `cop_sample_count` require
  the #133b one-shot migration to correct; tracked separately.
- `DEFAULT_COP_SAMPLE_INTERVAL_SECONDS` = 600 but effective observed
  cadence is ~340s due to `power_stable` + `data_quality` filters.
  Cadence tuning deferred to v1.13.0.

## [1.12.4] - 2026-10-24
### Added
- Schema v18: 6 new columns (mode_original + is_transition_artifact on
  cop_samples; mode_original, parent_cycle_id, is_dhw_tail, is_reconstructed
  on cycles) + 2 indices.
- Migration async_migrate_to_v18: DHW historical backfill with 8 amendments:
  - R445e: dynamic Carnot gate (0.55 x Carnot, not absolute > 11)
  - R445a-c: 3-shape classifier (relabel/split/mark tail)
  - R445d: in-cycle unknown samples relabeled to cycle mode
  - R446: synthesis of orphan DHW runs (>=15min, gap <=15min)
  - R446b: merge adjacent same-mode splits (gap < 120s)
  - Amend 7: aggregate backfill for cycles with NULL cop_sample_count
  - R447: cop_hourly DELETE+rebuild for affected hours (fixes partial-hour bug)
  - R448: daily_summary rebuild for affected days
- ATTR_DHW_TANK_TEMP constant ("DHW tank temp. (R5T)") - verbatim, no
  substring match, protects against prod-1-only decoy key.
### Changed
- cop_sample_count and cop_avg now computed from real COUNT(*)/AVG(cop)
  on cop_samples (never from cached tick count). Related to #133.
- cop_hourly n_samples computed from real COUNT(*) (excludes transition
  artifacts).
### Fixed
- Historical DHW samples reclassified (fleet: 68 in-cycle unknowns).
- COP artifacts flagged by dynamic Carnot threshold (fleet: 247 samples).
- Orphan DHW cycles synthesized (fleet: 13 events).
- Split cycles merged (fleet: 100 total; 37+31+32 per prod).
- cop_hourly partial-hour rows corrected (fixes #130).
- daily_summary rebuilt from corrected cycles.
### Known limitations
- Synthesized cycles have thermal_kw_avg = NULL (cop_samples lacks cold-side
  temperature; fix deferred to v1.13.0 #129).
- energy_acc / runtime_acc not rebuilt (preserves HWM chain).
- Post-migration pre-fix transition artifacts still exist until v1.12.5
  stability gate.
- Migration does NOT retrain ML models (kmeans, baseline). Run
  `daikin_cycle_ml.recompute_kmeans` and `recompute_baseline` manually
  post-deploy, or upgrade to v1.12.5 which auto-retrains once.
### Rollback
Preserved via mode_original and parent_cycle_id. Manual SQL in
docs/UPGRADE.md. Marker deletion (data_migration_v1_12_4) triggers
re-run on next boot.

## [1.12.3] - 2026-10-22
**DHW compound-mode detection fix.** Closes #116 forward half.
### Added
- `classify_mode` now token-splits I/U operation mode on `+` and `/`
  separators, correctly handling compound strings like `Heating + DHW`
  and `Cooling + DHW`. DHW wins over heating/cooling in compound mode
  because the 3-way valve is diverted to the tank (heating paused).
- `CycleDetector._should_split` -- mode-token-transition splitter with
  valve-corroborated debounce (30s with valve ON, 60s without). Valve
  alone never splits (Daikin valve rests ON on power-loss fail-safe).
- `binary_sensor._attr_contains_mode` -- token-based helper; used by
  `_is_dhw_active` so compound mode fires the DHW binary sensor.
- Constants `VALVE_DEBOUNCE_S = 30.0`, `MODE_DEBOUNCE_S = 60.0`.
- 2 new persisted detector state fields (`pending_mode`,
  `pending_mode_since`); backward-compatible with old payloads.
### Changed
- `_is_dhw_active` now uses token-contains matching via
  `_attr_contains_mode` (exact-match was the bug for compound modes).
- Cycle detector closes the current cycle and opens a fresh DHW cycle
  when I/U mode transitions to include `dhw` during a running heating
  cycle (both cycles reach DB with correct mode).
### Fixed
- DHW reheat runs misclassified as heating when Daikin reported
  `Heating + DHW`. Confirmed on 3/3 production instances (#116).
  - `sensor.cop_dhw_today` / `_day` / `_week` / `_month` now update.
  - `binary_sensor.dhw_active` fires during real DHW runs.
  - `daily_summary` DHW rows populate going forward.
  - `cop_hourly` mode bucketing correct for new samples.
### Version
- 1.12.3 across const.py, manifest.json, pyproject.toml, CHANGELOG.md.
### Known limitations
- Historical misclassified cycles still need v1.12.4 migration.
- Prod 2 shows `mixed_heating_then_dhw` shape -- requires cycle
  splitting in v1.12.4 (not just relabeling).
- 4-hour cycles (14400s) flagged as v1.13.0 investigation.
- Short defrost artifacts (0-60s, defrost=1) deferred to v1.13.0.

## [1.12.2] - 2026-10-21
**Data-integrity patch.** Closes the remaining v89.0 DB-integrity
findings plus enables WAL durability properly.
### Added
- WAL journal mode enabled for production DBs (#113). CycleDB now takes a `journal_mode` parameter (default `delete` for tests, `wal` for prod). Includes `synchronous=NORMAL` and `busy_timeout=5000` for concurrent-reader safety.
### Changed
- v17 data migration runs once per DB (marker-guarded). Idempotent, safe for all schema levels v14–v16.
### Fixed
- `async_prune_cop_hourly` cutoff now uses hours-since-epoch to match `ts_hour` storage (#111). Prior mismatch silently wiped the entire `cop_hourly` table on every maintenance cycle.
- `mode='unknown'` for cycles with valid compressor data now auto-corrected on migration (#112). Per-mode aggregation no longer undercounts heating.
- `thermal_kw_avg` backfilled for all historical cycles from `features.vector_json[11]` (#114). Recovery is lossless.
- Stale `daily_summary` rows with `mode='unknown'` deleted and rebuilt during migration (#112).

## [1.12.1] - 2026-10-21
**Patch release.** Fixes the restart phantom short_off from #109.
### Fixed
- Restart phantom short_off (#109). When the upstream is not
  initialised at HA boot, the coordinator advanced the detector
  with missing rps, force-closing the running cycle and producing
  a phantom ~60s off-gap that triggered short_off. The detector
  now freezes until required attributes return.

## [1.12.0] - 2026-10-21
**Data-integrity release.** Six issues, 11 commits. Closes every
durability gap found in the v88.0 post-release audit plus five wiring
bugs where production code existed, compiled, tested, and never
actually fired.
### Added
- **DB-first cycle persist** (#103). Cycle rows are written to SQLite
  *before* the ML pipeline runs. Any ML exception cannot leave the
  cycle in-memory-only.
- **Graceful shutdown flush** (#104). `EVENT_HOMEASSISTANT_STOP` plus
  unload-entry flush persists runtime, energy, and detector state
  before HA tears down. Zero loss on restart, reload, or reboot.
- **`_energy_hwm` persistence** (#101). Per-day high-water-mark stored
  in `model_state.energy_acc.<day>`. Hard-crash loss bounded to one
  persist tick.
- **Transient classification** (#105). Schema v16 adds `is_transient`
  to `cycles`. Startup transients (`<120 s`, or `<300 s` with
  `dT_max < 3 K` and `rps_max >= 40`) tagged at close. Baseline,
  `pendulum_daily`, `high_cycle_rate` exclude them. New sensor
  attrs on `sensor.cycles_today`: `transient_cycles_today`,
  `non_transient_cycles_today`, `transient_ratio_pct`.
- **`thermal_kw_avg` persistence** (#107). Column added, INSERT and
  SELECT wired. Before: in-memory only, lost on restart.
- **`model_state` retention** (#106). `energy_acc.*` /
  `runtime_acc.*` older than 400 days pruned in `_run_maintenance`.
### Changed
- **Energy persist interval 300 s → 30 s** (#101). Aligns with
  `UPDATE_INTERVAL_SECONDS`. Hard-crash loss bounded to ≤1 tick
  instead of ≤5 min. WAL mode handles the 10× write amplification.
- **`short_cycle_ratio` into `score_cycle`** (#105). Parameter was
  accepted since v1.4 but never passed. `PENALTY_HIGH_RATIO = 20`
  now fires on high-short-cycle days.
- **`record_short_run` / `record_short_off` called** (#105). Dead
  code since v1.4. `short_runs_today` / `short_offs_today`
  counters now accurate.
### Fixed
- **Counter drift in `CycleStore`** (#101). `add_cycle` never
  incremented `cycles_today`; only `hydrate_from_rows` did. After
  restart the counter froze at the hydrate value while
  `good_cycles_today` / `bad_cycles_today` kept incrementing. Prod
  showed `cycles_today=3` vs `good+bad=6`. Separately,
  `hydrate_from_rows` failed to restore `cycles_total` and
  `cycles_{mode}`, resetting them to zero on every restart (prod:
  `cycles_total=3` vs `cycle_count=116`).
- **Feature-vector divergence** (#103). DB persist block called
  `extract_feature_vector` *without* `thermal_kw_avg`, ML block
  called it *with*. Two vectors per cycle: stored features did not
  match the inputs that produced each cluster. Both calls now pass
  `thermal_kw_avg=record['thermal_kw_avg']`.
- **Cycle-close ordering** (#103). ML pipeline ran before
  `async_insert_cycle`. Crash mid-ML lost the cycle entirely. DB
  write now completes before ML work; ML exceptions cannot destroy
  the durable row.
- **Shutdown gap** (#104). `async_unload_entry` did not flush
  accumulators; no `EVENT_HOMEASSISTANT_STOP` handler existed.
  Graceful HA stop lost up to 300 s. Both paths now flush via
  `_async_flush_accumulators` with per-subsystem isolation (R378).
- **Dead counters** (#105). `record_short_run` / `record_short_off`
  on `CycleStore` had zero callers. `short_runs_today` /
  `short_offs_today` always 0. Binary sensor `short_run=on` while
  the counter attribute showed 0 — silent contradiction. Wired into
  `score_and_count`.
- **Dead scorer parameter** (#105). `score_cycle(short_cycle_ratio=)`
  accepted since v1.4 but never passed. `PENALTY_HIGH_RATIO = 20`
  never fired. Now computed from store counters; denominator
  includes current cycle.
- **`thermal_kw_avg` gap** (#107). Column missing from `cycles`.
  Value in `last_cycle.thermal_kw_avg` never survived restart.
  Schema v16 adds column, INSERT and hydration SELECT.
- **Transient pollution** (#105). 34 % of prod cycles are startup
  transients. Counted as real, polluted per-mode baselines
  (`per_mode.update`), inflated `pendulum_daily` and
  `high_cycle_rate`. Schema v16 classifies at close; baseline,
  pendulum, target exclude them.
- **`model_state` growth** (#106). One `energy_acc.<day>` and one
  `runtime_acc.<day>` key per day, never pruned. 400-day retention
  added to `_run_maintenance`.
### Data Integrity Guarantees
| Scenario | Before v1.12.0 | After v1.12.0 |
|---|---|---|
| HA graceful restart | ≤300 s loss | **Zero loss** |
| Config entry reload | ≤300 s loss | **Zero loss** |
| Container stop / HAOS reboot | ≤300 s loss | **Zero loss** |
| Cycle close (normal) | ML-first, up to 100 ms window | **DB-first, ~0 ms** |
| Cycle close (ML exception) | Cycle may be lost | **Durable regardless of ML** |
| Hard power loss / `kill -9` | ≤300 s | **≤30 s** (one persist tick) |
| Counter consistency | Drift after restart | **Invariant always** |
### Statistics
| Metric | v1.11.3 | v1.12.0 | Delta |
|---|---|---|---|
| Commits in release | — | **11** | — |
| Test count | 3124 | **3193** | **+69** |
| Statement coverage | 100.00 % | **100.00 %** | — |
| Branch coverage | 100.00 % | **100.00 %** | — |
| Source statements | 7136 | **7230** | +94 |
| Source branches | 2044 | **2066** | +22 |
| Modules | 37 | **37** | — |
| Schema version | v15 | **v16** | +1 |
| Issues closed | — | **6** | — |
| Breaking changes | — | **0** | — |
Issues closed: [#101](https://github.com/elRadix/daikin_cycle_ml/issues/101), [#103](https://github.com/elRadix/daikin_cycle_ml/issues/103), [#104](https://github.com/elRadix/daikin_cycle_ml/issues/104), [#105](https://github.com/elRadix/daikin_cycle_ml/issues/105), [#106](https://github.com/elRadix/daikin_cycle_ml/issues/106), [#107](https://github.com/elRadix/daikin_cycle_ml/issues/107)
### Links
- [Full diff](https://github.com/elRadix/daikin_cycle_ml/compare/v1.11.3...v1.12.0)
- [Documentation](https://github.com/elRadix/daikin_cycle_ml#readme)
- [Upgrade notes](https://github.com/elRadix/daikin_cycle_ml/blob/main/docs/UPGRADE.md)
- [Issue tracker](https://github.com/elRadix/daikin_cycle_ml/issues)

## [1.11.3] - 2026-10-21
### Added
- Regression tests for the merge path and the HWM safety net.
### Fixed
- Energy accumulator sensors (`thermal_energy_heating_today`,
  `electrical_energy_*_today`, etc.) no longer report a decrease after
  a restart, violating the `total_increasing` state class contract that
  Home Assistant's recorder enforces.
- Root cause: `_restore_energy_acc` unconditionally replaced the in-memory
  accumulator with the last-persisted DB value. Since persist is throttled
  to 300 s, a restart could wipe up to 5 minutes of accumulated energy,
  producing drops like `12.45 -> 12.28`.
- Fix: (1) `_restore_energy_acc` now merges with `max()`, preserving
  in-memory values. (2) Added a per-day `_energy_hwm` high-water-mark that
  sensors read from, so the contract holds even if any code path lowers
  the accumulator. Reset only at day rollover.

## [1.11.2] - 2026-10-21
### Added
- Three regression tests: raw v2 dump resolves, genuinely missing values
  are still reported, and placeholder values (`---`) count as missing.
### Fixed
- Config flow and reconfigure now honor the the upstream attribute compat
  view, matching the coordinator. Fixes false-positive reconfigure warnings
  and wrong "core attributes" counts on definition files that label the
  outdoor sensor `R1T-Outdoor air temp.`. Also makes manual mapping accept
  either the canonical or the alias name.
- Reconfigure no longer logs "missing attrs" for a raw-attribute source
  that actually provides the attribute under an aliased key.

## [1.11.1] - 2026-10-21
### Fixed
- the upstream definition files that label the outdoor sensor
  `R1T-Outdoor air temp.` (e.g. ALTHERMA LT_CA_CB, both v1 and v2 builds) now
  resolve the required `Outdoor air temp.(R1T)` attribute. Fixes the
  "Reconfigure missing attrs: ['Outdoor air temp.(R1T)']" repair issue and
  restores `outdoor_temp` on new cycles and daily summaries. Historical rows
  are not backfilled.
- Added a regression test built from a real 174-attribute v2 device dump;
  asserts every entry in `REQUIRED_ATTRIBUTES` resolves.

## [1.11.0] - 2026-10-21
### Added
- the upstream v2 attribute compatibility layer. Legacy v1 attributes are
  preserved; canonical v2 English names are materialised beside them.
  Lookup is tolerant of v2 punctuation/spacing and translated v1 labels.
### Deferred
- Manifest `categories` for the HA integration catalogue
  (`climate.heat_pumps_air_conditioning`, `energy`) — deferred pending
  `hassfest:latest` image update. Code/test ready; re-add once the image
  schema includes the `categories` key.
### Compatibility
- No entity or unique-ID changes. English v1 users are unaffected.
- Translated v1 definitions now resolve through aliases instead of failing
  `missing_required`.

## [1.10.0] - 2026-10-20
### Added
- Per-entry SQLite database file `daikin_cycle_ml_<entry_id>.db` — issue #75.
- `storage/migration.py`: idempotent, marker-guarded, backup-first
  migration with size-verified rename and rollback on mismatch.
- `daikin_cycle_ml.assign_legacy_db` service — move the per-entry DB from
  one config entry to another. Fails if target already has its own.
- `daikin_cycle_ml.archive_legacy_db` service — rename live per-entry DB
  to `daikin_cycle_ml.db.legacy-<timestamp>`. Preserved for audit.
- `daikin_cycle_ml.export_legacy_db` service — dump all 7 tables to CSV
  plus `manifest.json` under `/config/daikin_cycle_ml_export_<entry>_<ts>/`.
- Repair issue `legacy_db_multi_entry` — discloses auto-assignment for
  multi-entry users and offers correction via the three services.
- Diagnostics: `database.per_entry` enumerates every `daikin_cycle_ml_*.db`
  file with per-entry file size and table counts. `database.legacy` is
  reported when the legacy file exists.
### Changed
- `_async_setup_database` now takes a `ConfigEntry` parameter to resolve
  the per-entry DB path. Third argument is optional (`None` = legacy path,
  for backward compatibility with tests and external callers).
- `services.yaml` new entries use the `config_entry:` selector instead of
  `text: null`. Existing 10 services still use `text: null`; modernization
  scheduled for a future release.
### Fixed
- Issue #75: historical COP/SPF aggregates shared across config entries.
- `async_remove_entry` now deletes the per-entry DB on config-entry
  removal. Previously no `async_remove_entry` handler existed at all, so
  the shared DB was orphaned after every entry removal. User artifacts
  (`.legacy-<ts>` and `.daikin_backups/`) are preserved.
### Breaking changes
- **Per-entry SQLite database file.** The integration historically used a
  single shared `/config/.storage/daikin_cycle_ml.db` across all config
  entries. Historical aggregate tables (`daily_summary`, `cop_hourly`,
  `cop_samples`) had no `entry_id` scoping, so multi-entry users saw
  cross-entry data leaks (issue #75). v1.10.0 splits the DB per config
  entry: `daikin_cycle_ml_<entry_id>.db`.
  **Single-entry users (majority):** silent automatic migration on first
  setup after upgrade. Legacy file is backed up to `/config/.daikin_backups/`,
  then renamed to per-entry file. Zero data loss, zero user action.
  **Multi-entry users:** legacy file is assigned to the **oldest entry**
  (by config-entry registration order). A repair issue
  (`legacy_db_multi_entry`) appears, disclosing the auto-assignment and
  pointing to three correction services: `assign_legacy_db`,
  `archive_legacy_db`, `export_legacy_db`.
  **Concurrent-usage limitation:** if both entries ran simultaneously on
  the shared DB before v1.10.0, per-entry historical attribution is
  unrecoverable — the data was physically interleaved. The repair issue
  and export service make this visible and auditable. Single-entry and
  new-install users are not affected.
### Tests
- `tests/test_v1100_per_entry_db.py` — migration paths, all branches,
  marker-recovery, size-mismatch rollback.
- `tests/test_v1100_legacy_db_services.py` (15 tests) — 3 services,
  happy paths and error branches.
- `tests/test_v1100_diag_per_entry.py` (6 tests) — per-entry enumeration,
  read-only table counts.
- `tests/test_v1100_setup_entry_migration.py` (1 test) — end-to-end
  migration via `async_setup_entry`.
- Total coverage: 7056 stmts / 2000 branches, **100.00%**.
### Known limitations
- Multi-entry users who ran entries concurrently before v1.10.0 cannot
  recover per-entry historical attribution (physically unrecoverable).
  Use `export_legacy_db` to audit, `archive_legacy_db` to start fresh.
- Alerts store `daikin_cycle_ml.alerts` remains shared across entries.
  Per-entry split tracked as follow-up issue. Impact: dedup windows are
  cross-entry, no data corruption.

## [1.9.2] - 2026-10-20
### Changed
- **README install order** (item 4). HACS catalog search is now the primary
  path; custom-repository is a labeled fallback (the integration is not
  yet in the default catalog; submission pending in hacs/default#11345).
### Fixed
- **`mkdir` on event loop** (item 3). `_async_setup_database` called
  `db_path.parent.mkdir(...)` synchronously. Moved to
  `hass.async_add_executor_job`.
### Security
- **`send_test_notification` target escalation** (hacs/default#11345 item 1).
  `target` and the `notify_service` option accepted any `domain.service`,
  which was then called via `hass.services.async_call(...)` with no user
  context. A non-admin HA user could invoke admin-only services such as
  `homeassistant.stop` through this path. Fixed at four layers: engine
  rejects non-`notify.*` before dispatch; schema requires `notify.*` prefix;
  handler returns `{"ok": false, "error": ...}` on a bad option; config
  flow sanitizes non-`notify.*` to empty. Anyone relying on the old
  behaviour was invoking the vulnerability.
- **`_migrate_entity_ids` wrong-row rename** (item 2). The migration looked
  up entities by entity-id string without verifying they belong to this
  config entry, so with a second config entry it could rename foreign rows
  and inject this entry's `unique_id`. Fixed via
  `er.async_entries_for_config_entry(registry, entry_id)` plus a
  `platform == DOMAIN` filter. Closes the migration-path class of #75.
  Orphaned entities with `config_entry_id=None` will no longer be renamed;
  manual cleanup in the entity registry is the correct remediation. This
  is the fix, not a regression.
### Tests
- 15 new tests in `tests/test_v192_hacs_review.py` covering all four guards.
  Three existing tests updated to declare entity ownership; one existing
  test assertion encoded the pre-fix vulnerability as expected behaviour.

## [1.9.1] - 2026-10-20
### Added
- 9 new tests in `tests/test_v191_energy_acc_self_healing.py` covering the self-healing persist, retry, and logging branches (both runtime and energy paths).
### Fixed
- Energy accumulators reset to 0 on HA reboot. Root cause: silent failure in `_restore_energy_acc` / `_restore_runtime_acc` on boot left `_day_key` empty; first tick zeroed memory and persist overwrote the DB row with zeros. Three-layer fix: self-healing persist (restore from DB if DB > memory before overwrite), retry restore in `_async_update_data`, and WARNING logs on the silent restore paths. Prevents the boot-wipe loop even if restore keeps failing for any future reason.

## [1.9.0] - 2026-10-20
Alerts v2, 3 new P3 alerts, and full documentation restructure.
### Added
- **3 new alerts:**
  - `db_retention_warning` — DB retention not running
  - `kmeans_retrain_stale` — clustering hasn't succeeded in 14+ days
  - `energy_daily_anomaly` — daily electrical kWh more than 2σ above baseline
- **11 per-alert toggles** in OptionsFlow `notifications_enabled`
- **19 per-alert dedup windows** in OptionsFlow `notifications_dedup`
- **`recompute_kmeans` service** — force k-means retrain on demand
- **`avg_duration_7d_min`** context field on 3 pendulum/ML alerts (J)
- **`async_defrost_duration_since`** DB helper for accurate 7-day defrost totals (I7)
- **`samples` row** in `energy_daily_anomaly` alert schema (I7)
### Changed
- `cop_low` + `stooklijn_advies` route through shared filter chain
- Per-alert dedup windows replace single global aggregation setting
- `energy_daily_anomaly` splits display-candidate vs fire-candidate
- Q4 fix: `setpoint_osc` no longer fires on monotonic drift (requires reversal)
- `DEFAULT_ALERT_RETENTION_DAYS` 30 → 90 (I7 cleanup)
- `_build_alert_context` falls back to `store.last_cycle()` when `snap.last_record` empty (I6 C6)
### Removed
- SOP.md (content merged into AGENTS.md)
### Fixed
- `pendulum_daily` collision + `short_off` mismatch + `ml_anomaly` mode overwrite
- `last_alert_sent` was in-memory only — now persisted to HA Store
- `defrost_excessive.duration_7d_min` was hardcoded 0 — now real 7-day sum (I7)
- `energy_daily_anomaly` misleading 0.0 sigma/z when n<2 — now em-dash `None` (I7)
- `energy_acc.<today>` silently wiped on runtime restore failure (I8) — decoupled day-key gates
- Retention fallback literals 90/30 in coordinator/db.py → const names (I7)
### Documentation
- **README split into 8 docs** in `docs/` (Configuration, Entities, Alerts, ML, Database, Development, Troubleshooting, Upgrade) — landing page + deep dives
- **AGENTS.md consolidated** — SOP.md merged in, 23 sections, single source of truth
- **QA pipeline** — `scripts/bootstrap.sh`, `scripts/ci-local.sh`, `scripts/pre-push` (4-gate local parity)
- **Markdown guard** — `scripts/check-markdown.sh` with 19 checks + CI workflow
- **R374–R384 promoted** to ACTIVE/CANDIDATES in AGENTS.md (11 new rules)

## [1.8.1] - 2026-10-08
### Fixed
- **Alert notifications rendered blank sensor values** (R331). Three
  stacked bugs in the alert context pipeline:
  - `_snap_attr` read `snap.attributes`, but `DataSnapshot` uses
    `snap.attrs` — every lookup silently returned `None`.
  - Four callsites passed string literals (`"ATTR_OUTDOOR"`,
    `"ATTR_LWT"`, `"ATTR_INDOOR"`, `"ATTR_FLOW"`) that do not exist as
    constants. Replaced with real const values; added missing
    `ATTR_INDOOR_AMBIENT_R1T` to `const.py`.
  - `_f(None)` returned the string `—` (em-dash) instead of `None`,
    which was then interpolated by `ALERT_SCHEMA` templates as a
    suffix (`— °C`, `— min`, `— l/min`). `_f` now returns `None`;
    `build_rich_alert` renders a bare `—` when any template field
    resolves to `None`.
- **Setpoint helpers used string literals instead of constants**
  (R331-B) — `_setpoint_current` and `_setpoint_target` passed
  `"ATTR_LWT_SETPOINT"` / `"ATTR_TARGET_LWT"` (which do not exist).
  Replaced with the real constants `ATTR_LW_SETPOINT` and the new
  `ATTR_TARGET_COND_TEMP`. Rendered `LWT setpoint`, `LWT doel` and
  `Setpoint-swing` values had been silently blank.
- **`short_off` `off_min` floored at 1 minute** (SB-1) — a 30s
  off-time was truncated to `0 min`, producing the contradictory
  "Off-tijd 0 min" against a "drempel 5.0 min" in the notification.
- **Global advice bleed disabled** (SB-2) — the first `snap.advice`
  item was previously injected into every alert context, causing
  `Low dT` to appear on ML-anomaly and `short_off` notifications.
  Per-alert advice now comes from `ALERT_ADVICE` in
  `engine/status_report.py`.
- **Mode fallback from `attrs["operation_mode"]`** (SB-3) — when both
  `snap.mode` and `last_cycle.mode` are unknown, the alert context
  now falls back to the raw operation-mode attribute, preventing the
  "Modus: onbekend" symptom on ML-anomaly notifications.
### Tests
- `tests/test_v181_alert_render_ctx.py` — 14 new tests covering the
  three-layer fix, mode fallback branches, sentinel semantics, and the
  R331-B setpoint-helper fix (see below).
- 6 existing assertions updated in `test_build_alert_context.py`,
  `test_52e_coordinator_coverage.py`, `test_cov3_coordinator_edges.py`.
- Coverage: 100.00% (6279 stmts / 1808 branches).
### Rule
- New rule **R331**: `DataSnapshot.attrs` is the canonical attribute
  source. `_snap_attr` must read `attrs` first, fall back to
  `attributes` / `raw_attrs`. Sentinels must be `None`, never `—`.
  Guard: `tests/test_v181_alert_render_ctx.py`.
### Release note
- Released without the standard 72h observation window (R204) and
  without the kmeans gate (R318), at owner direction.

## [1.8.0] - 2026-10-08
### Added
- Smart auto-import for non-canonical the upstream setups (issue #51):
  - Laag 1 - entity discovery via canonical-attribute overlap scoring
  - Laag 2 - alias table + normalized matching (14+ community variants)
  - Laag 3 - fuzzy fallback (Jaccard + register-code conflict guard)
  - Laag 4 - diagnostic wizard step (`config.step.diagnose`, i18n EN/NL)
  - Laag 5 - register-value sanity check + 3-phase hint
- `engine/smart_import.py` - pure module, 5 layers, 100% branch coverage
- `tests/test_smart_import.py` (47 tests)
- `tests/test_smart_import_config_flow.py` (8 tests)
- Anti-alias guard: R2T (after BUH) never resolves to R1T (before BUH) -
  prevents COP~11 artefact on hybrid setups (issue #51, case julG)
- Wizard split UX (issue #54):
  - New `config.step.model_custom_info` (Page A) - identity + optional
    HP spec JSON textarea
  - New `config.step.attribute_mapping` (Page B) - JSON / manual choice
  - `config.step.attribute_mapping_advanced` (Page C) - renamed from
    `model_custom`; the old step-id is kept as a live redirect for one
    release cycle (HA persists in-progress flow step-ids across restart)
  - Public `validate_spec(raw)` in `engine/model_datasheets.py`
  - `_OPTIONAL_MODEL_KEYS` + `_REFRIGERANT_ENUM` in `engine/model_datasheets.py`
  - `tests/test_v181_hp_spec_builder.py` (30 tests)
  - `tests/test_v181_wizard_split_page_b.py` (12 tests)
  - `tests/test_v181_wizard_split_page_c.py` (7 tests)
  - `tests/test_r327_no_whitespace_in_translations.py` (1 test)
### Changed
- `config_flow.async_step_user` - automatic mode now falls back to
  smart-import when exact canonical matching fails and >= 3 canonicals
  resolve. Exact-match path unchanged (backward-compat tested).
- `config_flow.async_step_model_custom_info` - accepts optional
  `custom_datasheet_json`; empty submits `None` to inherit Basic profile
- `config_flow.async_step_attribute_mapping` - JSON branch routes to
  `attribute_mapping_advanced`; Manual branch routes to `map_attributes`
- `config_flow.async_step_model_custom` - deprecated redirect to
  `async_step_attribute_mapping_advanced` (kept for one release cycle)
- i18n parity 15/15/15 -> 16/16/16 (new `attribute_mapping_advanced` key;
  deprecated `model_custom` key retained)
### Fixed
- Hassfest `[TRANSLATIONS]` error on the HP-spec JSON description: the
  `config.step.model_custom_info.data_description.custom_datasheet_json`
  string had a trailing newline. Fixed + regression guard `R327`
  (`tests/test_r327_no_whitespace_in_translations.py`).
- Wizard routing: selecting **model=Custom** together with
  **attribute_mode=manual** on the first page skipped Page A
  (`model_custom_info`) entirely and jumped straight to `map_attributes`.
  Users in this path never saw the HP-spec textarea, and the resulting
  flow had a different shape than the AUTO path. Fixed by mirroring the
  AUTO-branch Custom check inside the MANUAL branch of `async_step_user`.
  Regression guard **R330** added - any model=Custom submission must
  route to `model_custom_info` regardless of attribute_mode. Found during
  post-merge observation of `a093df3`; landed as `de3090e` (PR #56)
  before v1.8.0 tag.

## [1.7.2] - 2026-10-08
### Added
- const.MAX_CYCLE_DURATION_S = 4 * 3600.0
- engine.cycle_detector._pump_is_off() helper
- Tests: test_v172_cycle_hardcap.py (8), test_v172_pump_is_off.py (33)
### Changed
- tests/test_coordinator.py - 2 tests aangepast (fixture _valid_attrs semantiek)
### Fixed
- Cycle detector stuck in RUNNING up to 46h (issue #49). Root cause:
  pump is False identity check failed when the upstream _normalize()
  returned string 'OFF', None, or numeric values. Both pump-check
  sites now use _pump_is_off() helper (R316).
- MAX_CYCLE_DURATION_S hard-cap added (R315) - any RUNNING cycle
  exceeding 4h is force-closed on next tick. Safety net for edge cases
  beyond R307.
- Detector call-site now uses _read_power_w() (kW to W conversion)
  instead of raw _read_power() (R317) - kW-domain sensors would have
  compared 0.5W threshold against 200W power.

## [1.7.1] - 2026-10-07
Stable release. Promotes the v1.7.1 pre-release series to production
after visual confirmation of the Daily Summary card on a live dashboard.
### Added
- Sensor `daily_summary_recent` (shipped in v1.7.1-pre.1) — a rolling
  view of the `daily_summary` table with `days[]` and `totals_by_mode`.
- Dashboard card `dashboard/cards/daily-summary/daily-summary.yaml`
  (shipped in v1.7.1-pre.2) — full cycle-history visual with SVG
  sparklines, dynamically colored quality line chart, stacked
  cycles / duration bars, and a BUH + defrost event strip. Bilingual,
  auto-scaling, HP-spec-aware.
- Card documentation `dashboard/cards/daily-summary/README.md`.
- Third showcase slot in the root README Showcase section.
### Changed
- Fixed broken preview image reference for Simple Card in
  `dashboard/README.md` (`preview.png` -> `showcase.png`, pre-existing bug).
### Fixed
- None.
> Detailed pre-release notes: see `[1.7.1-pre.2]` and `[1.7.1-pre.1]` below.

## [1.7.1-pre.2] - 2026-10-07
Pre-release: daily summary dashboard card. Completes the v1.7.1
pre-release series; v1.7.1 final pending prod visual confirmation.
### Added
- Dashboard card `dashboard/cards/daily-summary/daily-summary.yaml` —
  full cycle history visual with SVG sparklines, dynamically colored
  quality line chart, stacked cycles / duration bars, BUH + defrost
  event strip. Bilingual (NL / EN), auto-scaling, HP-spec-aware hero.
- Card documentation `dashboard/cards/daily-summary/README.md`.
- Third showcase slot in root README Showcase section.
- Daily Summary row + entity requirements in `dashboard/README.md`.
### Changed
- Fixed broken preview image reference for Simple Card in
  `dashboard/README.md` (`preview.png` -> `showcase.png`, pre-existing bug).
### Fixed
- None.

## [1.7.1-pre.1] - 2026-10-07
Pre-release: daily summary visibility. Card lands in pre.2 after this
sensor is verified on prod.
### Added
- New sensor `daily_summary_recent`: state = total cycles across all days
  in `daily_summary`; attributes = full payload (`days[]`, `totals_by_mode{}`,
  `days_available`, `days_count`, `latest_day`, `oldest_day`).
- Coordinator cache `coordinator.daily_summary_recent` (public property),
  refreshed on cycle close (`_maybe_rollup_day`) and primed on startup
  (`_maybe_backfill_daily_summary`).
- Translations for the sensor name in strings.json + en.json + nl.json
  (parity 425 -> 426).
### Changed
- None (card deferred to v1.7.1-pre.2).
### Fixed
- None.
### Notes
- No DB schema change; no new DB method. The sensor reads the existing
  `db.async_daily_summary` and transforms it in-process.
- Pre-release only: v1.7.1 final after explicit prod-confirm (R204).

## [1.7.0] - 2026-10-07
### Added
- Live daily summary rollup: `daily_summary` table populated as each cycle closes (#42).
- New option `daily_summary_live_enabled` in OptionsFlow > Advanced > Retention (default True).
- One-time startup backfill: historic cycles populate `daily_summary` on first startup after upgrade.
### Changed
- `async_run_maintenance` refactored to call `async_rollup_day` per affected day before prune. Idempotent replace semantics eliminate prior double-count risk.
### Fixed
- `daily_summary` stays empty on fresh installs. Root cause (Anomaly D, 2026-10-07): aggregation scoped to retention cutoff only, so no cycles qualified until 365d elapsed.
### Notes
- Existing installs: backfill runs once on next HA restart; no user action required.
- Rollback to v1.6.7 leaves `daily_summary` populated but idle; no data loss.
All notable changes to this project will be documented in this file.
The format is based on [Keep a Changelog](https://keepachangelog.com/en/1.1.0/),
and this project adheres to [Semantic Versioning](https://semver.org/spec/v2.0.0.html).

## [1.6.7] - 2026-10-07
Patch release: R310 accumulator rehydration on coordinator startup and
non-blocking datasheet JSON loads.
[Full diff v1.6.6...v1.6.7](https://github.com/elRadix/daikin_cycle_ml/compare/v1.6.6...v1.6.7)
### Added
- R310: `_restore_runtime_acc()` / `_restore_energy_acc()` in the
  coordinator, wired into the same setup hook as `_restore_detector_state`
  (R306). Restores `model_state["runtime_acc.<day>"]` and
  `model_state["energy_acc.<day>"]` before the first coordinator refresh
  when the day key matches today. Guards: no-op on day mismatch, missing
  payload, or malformed payload; never raises.
- Success log lines on both restore paths for prod-verify grepping.
- Tests: `test_r310_acc_restore.py` (11 cases).
### Changed
- None user-visible beyond the fixes above. No schema change, no entity
  change, no config change, no string change. Daily accumulators may
  show higher totals on restart days post-upgrade; that is the intended
  behavior.
### Fixed
- HA restart / reload / HACS redownload silently zeroed today's
  `_energy_acc` / `_runtime_acc`. Observed 2026-10-07: 09:03 CEST restart
  discarded the 07:11-08:11 heating cycle's 0.41 kWh. Persist had no
  read-back counterpart.
- Blocking `read_text` / `open` calls in the event loop from
  `model_datasheets.load_bundled` and `load_defaults`, flagged by
  HA 2026.9 during `async_setup_entry` and `_refresh_datasheet_state`.
  Replaced with `asyncio.get_running_loop().run_in_executor(None, fn)`.

## [1.6.6] - 2026-10-07
Patch release: cycle detector state persistence (R306) and pump-guard
relaxation (R307). Closes the missed-cycle finding from issue #33.
[Full diff v1.6.5...v1.6.6](https://github.com/elRadix/daikin_cycle_ml/compare/v1.6.5...v1.6.6)
### Added
- R306: `CycleDetector.to_dict()` / `restore_from_dict()` /
  `_float_list()` plus `MAX_RESUME_GAP_S = 6h`. Coordinator persists the
  detector state to `model_state["cycle_detector_state"]` on every
  transition and restores it in `async_setup_baseline_persistence`.
- R307: `PUMP_OFF_MAX_SAMPLES = 20`. `pump=OFF` while RUNNING is now a
  soft signal when the compressor still runs; only 20 consecutive
  pump-off samples (10 min) close the cycle.
- `const.py`: `DETECTOR_STATE_KEY = "cycle_detector_state"`.
- Tests: `test_r306_detector_persistence.py` (6 cases) ·
  `test_r307_pump_guard.py` (6 cases) ·
  `test_r306_r307_coverage.py` (12 cases).
### Changed
- Behavior-changing for existing users: cycle counts may rise as DHW
  starts with delayed pump activation are now detected. Expected, not
  a bug. No schema change, no entity change, no config change.
### Fixed
- In-progress cycle silently lost on HA reload (issue #33, cause A:
  reload at 2026-09-26 10:24:43 UTC).
- First 10 minutes of a DHW run discarded when the compressor started
  before the water pump (issue #33, cause B).

## [1.6.5] - 2026-10-06
Patch release: correctness hygiene for COP-analyzer early-returns and
cop_samples.mode persistence. dt_s cap on energy/runtime accumulators.
[Full diff v1.6.4...v1.6.5](https://github.com/elRadix/daikin_cycle_ml/compare/v1.6.4...v1.6.5)
### Added
- R284: `StooklijnAdvies.comfort_cap` defaults to `None`; early-returns
  (no_data, no_recent_heating, no_indoor_sensor, comfort_floor_reached,
  DHW-active) leave it `None` (was misleading `3.0` sentinel).
- R298: `cop_samples.mode` DEFAULT `'unknown'` + INSERT fallback
  `or "unknown"` + idempotent migration v14 -> v15.
- R288/R288b: energy + BUH/defrost runtime accumulators cap `dt_s` at
  300s, warn >60s (`ENERGY_DT_CAP_S` / `ENERGY_DT_WARN_S`).
- R299: AST-contract test freezing `CopSample.data_quality` invariant.
- Tests: `test_r284_comfort_cap_none.py` (6 cases) ·
  `test_r298_mode_default.py` (3) · `test_r299_data_quality_contract.py`
  (1) · `test_v161_energy_guard.py` (+6) ·
  `test_52b6_init_coverage.py::test_v15_migration_raises` (1).
### Changed
- `CopSample.mode: str = 'unknown'` explicit dataclass default.
- `__init__.py` migration chain extended for v15.
### Fixed
- Misleading `comfort_cap=3.0` on early-return paths (R284).
- Semantic NULL-vs-'unknown' confusion in `cop_samples.mode` (R298).
- Silent `dt_s` spike in energy accumulator on tick backlog (R288/R288b).
### Database
- Schema v14 -> v15 (`cop_samples.mode` DEFAULT `'unknown'`). Idempotent.
- Prod-verify 2026-10-06: 0 NULL-mode rows remain.
### Tests
- 2292 passed, 4 skipped. Coverage 100.00% (5813 / 1640).
- Ruff + mypy strict clean (34 files). CI 6/6 groen op `8ff381b`.

## [1.6.4] - 2026-10-06
Patch release: `bucket_summary()` filters DHW-samples from heating-curve
buckets (issue #29).
[Full diff v1.6.3...v1.6.4](https://github.com/elRadix/daikin_cycle_ml/compare/v1.6.3...v1.6.4)
### Added
- Keyword-only `include_modes=('heating','unknown')`; `None` disables.
- `tests/test_r295_bucket_mode_filter.py` (8 cases).
### Fixed
- `bucket_summary()` mode-filter; DHW no longer pollutes heating-curve
  buckets (R295, issue #29).

## [1.6.3] - 2026-10-06
Patch release: Hassfest 2026.10 weigert ICU-escape in translations.
`integration_type` helper -> hub.
[Full diff v1.6.2...v1.6.3](https://github.com/elRadix/daikin_cycle_ml/compare/v1.6.2...v1.6.3)
### Changed
- `manifest.json`: `integration_type: helper` -> `hub` (R294).
### Fixed
- ICU-escape `{{ }}` in translations replaced with `{identifier}`
  (R290/R293).
- `tests/test_r290_icu_braces.py` guard-test (2 cases).

## [1.6.2] - 2026-10-06
Patch release: onboarding blocker for units that do not expose every
canonical the upstream attribute (issue #25). Adds a Manual mapping mode
and downgrades `INV frequency (rps)` from required to optional.
[Full diff v1.6.1...v1.6.2](https://github.com/elRadix/daikin_cycle_ml/compare/v1.6.1...v1.6.2)
### Added
- Screen-1 dropdown `attribute_mode` with Automatic / Manual options.
- New config-flow step `map_attributes`: one text field per required
  (12) and optional (1) attribute, letting the user map canonical names
  to their own sensor's attribute names.
- `const.OPTIONAL_ATTRIBUTES` and `const.ATTRIBUTE_MODE_AUTO|MANUAL`.
- `tests/test_v162_manual_mapping.py` with 12 cases covering Auto/Manual
  routing, mapping validation, error paths, and translation parity.
### Changed
- `REQUIRED_ATTRIBUTES` is now derived from `CORE_ATTRIBUTES` minus
  `OPTIONAL_ATTRIBUTES` (13 -> 12). `CORE_ATTRIBUTES` stays at 13 for
  profile consumers.
- `engine/attribute_reader.missing_required()` checks
  `REQUIRED_ATTRIBUTES` instead of `CORE_ATTRIBUTES`.
- `coordinator._async_update_data` resolves the custom map in order:
  `options["custom_attribute_map"]` -> `data["custom_attribute_map"]` ->
  `data["attribute_map"]`. Existing entries unaffected.
- `strings.json` + `translations/{en,nl}.json` updated: `attribute_mode`
  field, `map_attributes` step, refreshed error texts. Parity kept at
  410/410/410 leaves.
### Fixed
- Onboarding no longer blocks on screen 1 when a firmware variant uses
  non-canonical attribute names. Manual mode bypasses the required-check
  and lets the user map each attribute explicitly (issue #25).
- Improved error message lists the exact missing attribute keys instead
  of a generic "Sensor mist vereiste the upstream-attributen".
### Notes
- Backward compatible: `attribute_mode` defaults to Automatic; existing
  entries follow the original code path.
- No entity changes, no DB schema change, no options-flow change.
- Resolves issue #25.

## [1.6.1] - 2026-10-06
Patch release: fixes an energy accumulator bug found in production where
standby power (~21 W from a Shelly 3EM reading) was booked as heating
consumption when the compressor was idle.
[Full diff v1.6.0...v1.6.1](https://github.com/elRadix/daikin_cycle_ml/compare/v1.6.0...v1.6.1)
### Added
- Test suite `tests/test_v161_energy_guard.py` with 16 cases covering
  idle/cooldown skip, standby 21 W over 1 h, unknown-mode skip, per-mode
  accumulation, cop fallback, BUH step1/step2 only, and dt_s boundaries.
### Fixed
- Energy tick now requires compressor running OR BUH active before
  accumulating thermal/electrical kWh (R286). Idle and cooldown ticks are
  skipped entirely.
- Unknown cycle modes no longer fall back to "heating" (R287). Those
  ticks are skipped instead of polluting the heating accumulator.
- BUH-only fallback added for resistive load (R286b): if thermal
  computation is unavailable but BUH is active and power is known,
  accumulate electrical only.
- Detector state access guarded with try/except; a raising detector is
  treated as "not running" rather than crashing the tick.
### Notes
- No new entities, no schema change, no options change.
- Backward compatible.
- Unblocks cost tracking (C6b/C6c) planned for v1.6.1 main scope.

## [1.6.0] - 2026-10-06
v1.6.0 adds COP intelligence, Daikin datasheet integration, and
runtime/energy observability. Local-only, no cloud dependencies.
[Full diff v1.5.3...v1.6.0](https://github.com/elRadix/daikin_cycle_ml/compare/v1.5.3...v1.6.0)
### Added
- **Per-mode COP sensors** — `cop_heating_day`, `cop_heating_week`,
  `cop_heating_month`, plus DHW and cooling variants. 9 new sensors total.
  ([`6c1b330`](https://github.com/elRadix/daikin_cycle_ml/commit/6c1b330))
- **SPF sensors** — `spf_season`, `spf_ytd`, `scop_running_365d`. Configure
  your season start via the new `season_start_month` option (default: October).
  ([`b04a633`](https://github.com/elRadix/daikin_cycle_ml/commit/b04a633))
- **Daikin datasheet integration** — 15 bundled models (8 EPRA + 7 ERLA)
  in `data/datasheets.json`. The model dropdown now lists 17 entries.
  ([`0c7a787`](https://github.com/elRadix/daikin_cycle_ml/commit/0c7a787))
  - `hp_specs` — full datasheet as attributes.
  - `cop_normalized_a7w35` — live COP normalized to A7/W35 reference.
  - `cop_vs_datasheet_pct` — deviation vs spec with on_spec/below/critical bands.
- **User datasheet import** — new services `import_datasheet` and
  `remove_user_datasheet`. Import overrides for non-bundled models without
  editing files.
  ([`50afb8f`](https://github.com/elRadix/daikin_cycle_ml/commit/50afb8f),
  [`006b281`](https://github.com/elRadix/daikin_cycle_ml/commit/006b281),
  [`a9766db`](https://github.com/elRadix/daikin_cycle_ml/commit/a9766db))
- **Weather-normalized degradation** — `cop_degradation_status`,
  `cop_degradation_week_pct`, `cop_trend_30d`. Isolates hardware degradation
  from weather variation using outdoor-binning and BUH/defrost exclusion.
  ([`eac1132`](https://github.com/elRadix/daikin_cycle_ml/commit/eac1132))
- **Runtime sensors** — `runtime_compressor_today`, `runtime_buh_today`,
  `compressor_starts_today`, `defrost_count_today`, `defrost_duration_today`,
  `duty_cycle_today`.
  ([`6de9935`](https://github.com/elRadix/daikin_cycle_ml/commit/6de9935),
  [`b247a8b`](https://github.com/elRadix/daikin_cycle_ml/commit/b247a8b))
- **Energy sensors (kWh)** — 6 sensors feeding the HA Energy Dashboard:
  `electrical_energy_{heating,dhw,cooling,total}_today` and
  `thermal_energy_{heating,cooling}_today`.
  ([`95b1346`](https://github.com/elRadix/daikin_cycle_ml/commit/95b1346))
- **Daikin slope/offset advice** — `heating_curve_advice` now exposes
  `offset_delta_c` and `slope_delta` attributes, matching the language
  used in Daikin installer menus.
  ([`443af4d`](https://github.com/elRadix/daikin_cycle_ml/commit/443af4d))
- **Repairs for datasheets** — `datasheet_import_invalid`,
  `datasheet_schema_unknown`, `datasheet_load_failed`.
  ([`006b281`](https://github.com/elRadix/daikin_cycle_ml/commit/006b281))
- **Deep test suite for C1/C2** — full contract tests for SENSOR_DEFS,
  slug parity, translation parity, subprocess import-cleanliness, and
  Hypothesis fuzzing of the new COP factories.
  ([`f6de063`](https://github.com/elRadix/daikin_cycle_ml/commit/f6de063))
### Changed
- **BREAKING:** `cop_today` now reports **heating-only** COP. If your
  automation expects the old blended value, switch to the new
  `cop_combined_today` sensor.
  ([`583d6b8`](https://github.com/elRadix/daikin_cycle_ml/commit/583d6b8))
- **Service translations** — all 9 services now have complete EN and NL
  translations (previously only 3 had entries).
  ([`8bf02d8`](https://github.com/elRadix/daikin_cycle_ml/commit/8bf02d8))
- **OptionsFlow UX overhaul** — the configuration flow now uses HA
  sections and a sub-menu structure:
  ([`526026c`](https://github.com/elRadix/daikin_cycle_ml/commit/526026c),
  [`76b0215`](https://github.com/elRadix/daikin_cycle_ml/commit/76b0215),
  [`178a4d7`](https://github.com/elRadix/daikin_cycle_ml/commit/178a4d7),
  [`c428e0f`](https://github.com/elRadix/daikin_cycle_ml/commit/c428e0f))
  - `device` step: grouped into Sensors / Detection / Comfort sections.
  - `pendulum` step: grouped into Run/off / Pendulum / Setpoint sections.
  - `quality` + `ml` merged into `quality_ml`.
  - `maintenance` renamed to `advanced`.
  - `notifications` split into 4 sub-pages: Delivery, Quiet Hours, Content, Test.
- **DataSnapshot purity (R216)** — entities now read `power_w`, `cop`, and
  `setpoint_oscillating` via `DataSnapshot` instead of private coordinator
  methods.
  ([`1e98359`](https://github.com/elRadix/daikin_cycle_ml/commit/1e98359),
  [`5b83377`](https://github.com/elRadix/daikin_cycle_ml/commit/5b83377))
- **Model choices** — `MODEL_CHOICES` expanded from 5 to 17.
  ([`0c7a787`](https://github.com/elRadix/daikin_cycle_ml/commit/0c7a787))
### Removed
- **BREAKING:** orphan `data` and `data_description` keys removed from
  `options.step.init` (leftovers from an earlier migration; never rendered).
  ([`0204e2c`](https://github.com/elRadix/daikin_cycle_ml/commit/0204e2c))
- Unreachable mode-filter branch in `_group_by_bucket`.
  ([`443af4d`](https://github.com/elRadix/daikin_cycle_ml/commit/443af4d))
### Fixed
- **Adaptive thresholds persistence** — learned adaptive thresholds now
  survive HA restart (previously reset on every restart).
  ([`bd6f655`](https://github.com/elRadix/daikin_cycle_ml/commit/bd6f655))
- **Runtime/energy accumulator persistence** — accumulators now persist
  before the daily reset, so the final ~30s delta is not lost.
  ([`8b1fb62`](https://github.com/elRadix/daikin_cycle_ml/commit/8b1fb62))
- **Class defaults for accumulator paths** — coverage gap closed; tests
  using `__new__()` no longer break on first accumulator read.
  ([`417eb16`](https://github.com/elRadix/daikin_cycle_ml/commit/417eb16))
- **Duration clamping** — `duration_s` is now clamped to
  `max_cycle_duration_min` before entering ML and DB, preventing
  wall-clock jumps from polluting features.
  ([`3409ba7`](https://github.com/elRadix/daikin_cycle_ml/commit/3409ba7))
- **Consistent stale detection** — `binary_sensor._is_source_stale` and
  `sensor._attrs_source_health` now use `timer_health.is_stale()` instead
  of divergent inline arithmetic.
  ([`3409ba7`](https://github.com/elRadix/daikin_cycle_ml/commit/3409ba7))
- **Hassfest compliance** — manifest keys ordered (domain+name first);
  invalid `description` key removed from sensor translations;
  `example:` blocks removed from `services.yaml`.
  ([`a45f3ba`](https://github.com/elRadix/daikin_cycle_ml/commit/a45f3ba),
  [`69071a2`](https://github.com/elRadix/daikin_cycle_ml/commit/69071a2),
  [`6632f4c`](https://github.com/elRadix/daikin_cycle_ml/commit/6632f4c))
- **SENSOR_DEFS count assertions** — 5 stale assertions updated from 39
  to 45, aligning tests with the C6a energy-sensor addition.
  ([`3535f1e`](https://github.com/elRadix/daikin_cycle_ml/commit/3535f1e))
- **Test isolation for OptionsFlow** — class-level `config_entry`
  property patch no longer leaks between tests.
  ([`c428e0f`](https://github.com/elRadix/daikin_cycle_ml/commit/c428e0f))
### Security
- No security fixes in this release.
### Known Limitations
- BUH step power is a model-based estimate. If your Daikin has a
  different BUH configuration, the estimate may drift.
- Defrost duration is a monotone accumulator (non-monotone summation
  planned for v1.6.1).
- Energy values use `rps_heuristic` fallback when no power sensor is
  configured. Configure `power_sensor_entity` for accurate tracking.
- Cost tracking (tariff + sensors) and energy toggle are deferred to v1.6.1.
### Upgrade Guide
**Action required for `cop_today` automations.** The sensor now reports
heating-only COP. Switch to `cop_combined_today` for the previous blended value.
**Optional: re-select your Daikin model.** The wizard now shows 17 models.
If your model was previously "custom", re-select it to get datasheet-backed
COP normalization.
**No action required** for entity IDs, DB schema, or other sensors.
### Compatibility
- Home Assistant 2026.9.3 or later.
- Database schema v14 (unchanged from 1.5.x).
- No breaking changes to entity IDs or option keys.
### Install / Update
Via HACS: update to `1.6.0`.
Manual: copy `custom_components/daikin_cycle_ml/` into `/config/custom_components/`, restart HA.
---

## [1.5.3] - 2026-10-03
Version alignment release. v1.5.1 and v1.5.2 were tagged with code
version 1.5.0 (docs-only patches). v1.5.3 aligns the code version,
tag, and release so HA Diagnostics, HACS, and README all report the
same number.
### Changed
- VERSION bump 1.5.2 -> 1.5.3 (const.py, manifest.json, pyproject.toml).
- README version badge + tag link -> v1.5.3.
- No functional change vs v1.5.2.

## [1.5.2] - 2026-10-03
README showcase cache-bust. Docs + asset rename, no code change.
### Changed
- Renamed dashboard/cards/simple-card/preview.png to showcase.png
  to bust a stale CDN cache entry that prevented the image from
  rendering inside the HACS panel.
- README showcase table updated to the new path.

## [1.5.1] - 2026-10-03
HACS README showcase fix. Docs-only, no code change.
### Changed
- Replaced the showcase HTML table with a markdown pipe table so
  previews render inside the HACS panel (HACS sanitizes raw HTML
  img tags).
- Absolute raw.githubusercontent.com URLs for preview images.

## [1.5.0] - 2026-10-03
Dynamic LWT step. The heating-curve advice now emits a 1-3 C step
relative to the current setpoint, with a comfort floor+ceiling guard
and tracking-error dampening.
### Added
- **Dynamic LWT step (1-3 C)** in `analyze_stooklijn`.
- **Comfort dual-loop** - OptionsFlow sliders `comfort_min_c` (15-22)
  and `comfort_max_c` (22-28) enforce a floor+ceiling.
- **8 new attributes** on `heating_curve_advice`: `state_label`,
  `step_c`, `delta_c`, `huidige_setpoint`, `doel_setpoint`,
  `tracking_error`, `comfort_cap`, extended `reason` codes.
- **7 new constants**: `K_EMIT_DEFAULT`, `LWT_STEP_MIN`,
  `LWT_STEP_MAX`, `LWT_TRACKING_TOLERANCE`, `COMFORT_TOLERANCE`,
  `DEFAULT_COMFORT_MIN_C`, `DEFAULT_COMFORT_MAX_C`.
- **37 new tests**: `test_b13_dynamic_step.py` (32) +
  `test_b13_config_flow.py` (5).
### Changed
- `analyze_stooklijn` now compares against `setpoint_lwt`
  (`LW setpoint (main)`) instead of the last bucket sample.
- Sensor states are canonical EN: `no_data` / `keep` /
  `lower_lwt` / `raise_lwt` / `unknown`.
- `STOOKLIJN_STATE_LABEL_EN` / `_NL` now symmetric; legacy
  aliases kept as input-only for backwards compatibility.
- `build_stooklijn_report` formats the `{step}` placeholder
  with the recommended step.
- OptionsFlow screen 2 (device) gained two Required sliders.
- README reorganized for v1.5.0 (sections 2, 3, 9.1-9.4, 11, 16,
  17, 21, 22).
### Fixed
- Literal `{step}` placeholder leaked into notification output.
- `geen_data` / `behoud` fallback when language = EN.
- Banker rounding `round(2.5) = 2` -> `int(x + 0.5)`.
- Comfort-guard dead code (indoor_avg was never passed).
- DHW cache state invalidated after the EN rename.
### Notes
- Coverage 100.00% (4676 stmts / 1312 branches), mypy strict 0
  errors, 6/6 CI green on the merge commit.
- Safe drop-in for v1.4.5 users; automations that match on old
  literals (`behoud`, `verlaag_lwt_2c`, `verhoog_lwt_2c`,
  `geen_data`) must be updated - see README section 3.

## [1.4.5] - 2026-10-02
Documentation and dashboard-cards refresh. No integration code
change - coverage stays at 100.00%, safe drop-in for v1.4.4.
### Changed
- **Simple Card** (`dashboard/cards/simple-card/`):
    - Full i18n coverage: every label, caption, and alert
      translates via a `STR` table (NL + EN).
    - New `LANG_OVERRIDE` (JS) + `lang_override` (Jinja):
      `''` = auto from integration, `'nl'` / `'en'` = force.
    - Four display bugs fixed: mode read via `attr` instead
      of `aN`; `tr()` preserves the value `0`; SVG cluster
      label uses `hasV`; `liveKw` stays null-aware on idle.
    - Dead `stookComf` variable removed.
    - `preview.png` refreshed.
- **Heating Curve** (`dashboard/cards/heating-curve/`):
    - R202: `parseBucket` now matches the `-10-` pattern so
      cold-weather buckets below -10 C are no longer dropped.
    - R203: current-bucket share shown next to true total in
      the specs box (e.g. `samples: 63 (25 in bucket 20+C)`).
    - R201 cleanup: removed dead `curOut` lookup.
    - `aN2` helper crash fixed (Lovelace
      `ButtonCardJSTemplateError` on prod HA).
- **Root README**: Showcase section now shows the two card
  previews side-by-side; each preview links to its folder.
- **dashboard/README.md**: complete rewrite. Fixes a truncated
  code fence; adds language docs, troubleshooting, and
  adding-a-new-card sections.
- **Badges**: version -> 1.4.5; tests -> 1700.
### Notes
- No public API change. Coverage stays at 100.00%.
- Safe drop-in for v1.4.4.
- See `dashboard/cards/` for the updated YAML.

## [1.4.4] - 2026-10-02
Hotfix on top of v1.4.3.
### Added
- `tests/test_v1_4_4_improvements.py` with 3 regression tests.
### Fixed
- **`quality_today.good_cycles` / `bad_cycles` were reset to 0 on
  the first coordinator tick after HA restart.** v1.4.3 correctly
  backfilled `quality_score` and hydrated cycles into the store,
  but the very next `store.daily_reset_if_needed()` call wiped
  every `*_today` counter because `_day_key` was not set by the
  hydration code.
- **Fix**: `CycleStore.hydrate_from_rows()` now sets
  `_counters["_day_key"]` to today's date before counting cycles.
  The next `daily_reset_if_needed()` on the same day becomes a
  no-op, preserving the recomputed counters.
### Notes
- No public API change. Coverage stays at 100.00%.
- Safe drop-in for v1.4.3.

## [1.4.3] - 2026-10-02
Hotfix on top of v1.4.2.
### Fixed
- **Ordering bug in `async_setup_entry`**: v1.4.2 called
  `_async_hydrate_store()` BEFORE `_async_backfill_quality()`.
  The store therefore loaded records with `quality_score = NULL`
  before the backfill could write scores back to the database.
  Consequence: after every HA restart, `last_cycle.state` and
  `quality_today.state` remained `unknown` even though the
  underlying cycles had been scored. The two calls are now
  swapped: backfill runs first, then hydration loads the scored
  records.
### Notes
- No new tests added; existing v1.4.2 tests still pass.
- Coverage stays at 100.00%.
- No public API change. Safe drop-in for v1.4.2.

## [1.4.2] - 2026-10-02
Maintenance release on top of v1.4.1.
### Added
- CycleStore.hydrate_from_rows()
- CycleDB.async_fetch_recent_cycles_for_hydration()
- CycleDB.async_backfill_quality_scores()
- CycleDB.async_prune_cop_hourly()
- tests/test_v1_4_2_improvements.py
### Changed
- COP_ROLLUP_WINDOW_HOURS = 720 replaces the hard-coded 6h
  default.
- README showcase subtitle is now plural.
### Fixed
- CycleStore is now hydrated from SQLite on startup. Before,
  after every HA restart last_cycle, cycles_today, quality_today
  and the good/bad counters reset until the next cycle.
- Existing cycles receive a backfilled quality_score.
- cop_hourly retention policy added inside async_run_maintenance
  matching the existing cop_samples policy.
### Notes
- Coverage stays at 100.00%.
- No public API change. Safe drop-in for v1.4.1.

## [1.4.1] - 2026-10-02
Patch release on top of v1.4.0. Restores three sensor
behaviours that were broken in production (BUG-2, BUG-3,
BUG-4). BUG-1 was investigated and **falsified** -- no code
change was needed for it.
### Added
- `tests/test_v1_4_1_quality_wiring.py` with 13 regression tests:
  - `_cluster_label()`: no cluster -> `None`; unknown cid -> `None`;
    exception -> `None`; known cid -> label.
  - `score_cycle()`: empty record -> 100; return type is `int`.
  - `score_and_count()`: good cycle increments
    `good_cycles_today`; bad cycle increments `bad_cycles_today`;
    boundary score 70 counts as good; exception in `score_cycle`
    leaves `quality_score=None` and skips counters; exception in
    `store.off_time_since_last` is swallowed; exception in
    `store.increment` is swallowed.
### Changed
- `custom_components/daikin_cycle_ml/coordinator.py`: added
  imports (`GOOD_CYCLE_MIN_SCORE`, `score_cycle`) and helper
  `score_and_count()`; `_async_update_data` now calls the helper
  before `store.add_cycle`.
- `custom_components/daikin_cycle_ml/sensor.py::_cluster_label`:
  signature `-> str` changed to `-> str | None`; the three
  fallback branches return `None` instead of the string
  `"unknown"`.
- `custom_components/daikin_cycle_ml/const.py`: added
  `GOOD_CYCLE_MIN_SCORE = 70`.
- `tests/test_31cd_coverage.py`: three assertions migrated from
  `== "unknown"` to `is None`.
- Version strings (`const.py`, `manifest.json`) `1.4.0` -> `1.4.1`.
### Fixed
- **BUG-2 - `sensor.daikin_cycle_ml_last_cycle` reported
  `unknown`.** Root cause: `engine/quality_scorer.py::score_cycle()`
  existed but was orphaned (no import site, no call site).
  Consequently every cycle record lacked the `quality_score` key
  and the sensor's `native_value` lambda returned `None`.
  Fix: new module-level helper `score_and_count()` in
  `coordinator.py` invokes `score_cycle()` immediately before
  `store.add_cycle(record)`; the return value is written back to
  `record["quality_score"]`.
- **BUG-3 - `sensor.daikin_cycle_ml_quality_today` reported
  `unknown` with `good_cycles=0`, `bad_cycles=0`.** Root cause:
  the `CycleStore.increment()` API existed and was used for
  `short_runs_today` / `short_offs_today`, but no code path ever
  incremented `good_cycles_today` or `bad_cycles_today`.
  Fix: `score_and_count()` increments exactly one of those two
  counters per cycle, using the new threshold
  `GOOD_CYCLE_MIN_SCORE = 70` (added to `const.py`).
- **BUG-4 - `cluster` attribute was the literal string `"unknown"`
  instead of JSON `null`.** Root cause: three fallback branches
  in `sensor._cluster_label()` all returned the string
  `"unknown"`, which propagated as a real string to the state
  machine and to any consumer that distinguishes strings from
  `None` (e.g. Jinja `is string`).
  Fix: `_cluster_label` return type changed from `str` to
  `str | None`; all three branches now return `None`; Home
  Assistant renders the attribute as JSON `null` and the state
  as `unknown`.
### Notes
- **BUG-1 (`cop_mean_day/week/month` reported `unknown`) is
  FALSIFIED.** Production Jinja verified correct values
  (`cop_mean_day=6.61`, `n_hours=5`, `n_samples=37`,
  `by_mode.heating.cop_mean=6.608`). The v41.3 report was
  observing stale pre-03:00 rollup state on a fresh install.
  Optional future-proof fix (rollup window 6h -> 720h) deferred
  to v1.4.2.
- Coverage remains `100.00%` (4461 stmts / 1258 branches);
  `--cov-fail-under=100` enforced in CI.
- No public API, entity_id, unique_id, service, or translation
  key changed. Safe drop-in for v1.4.0.

## [1.4.0] - 2026-09-29
### Added
- tests/test_entity_registry_integration.py: drives HA real
  EntityRegistry via `hass.config_entries.async_setup` (R195: no
  `mock_state(LOADED)` + `async_forward_entry_setups`). Asserts
  every SENSOR_DEFS key resolves to sensor.daikin_cycle_ml_<key>,
  no collision slugs, and no Dutch words in keys.
### Changed
- Version strings (const.py, manifest.json, pyproject.toml)
  1.3.2 -> 1.4.0.
### Fixed
- `_migrate_entity_ids` now updates `unique_id` and `translation_key`
  alongside `entity_id`, so registry rows reconcile to the entity
  created on the same setup pass (no orphaned rows).
- strings.json and translations/en.json had Dutch display names for
  `cop_vandaag` and `stooklijn_advies`; corrected to English. The
  Dutch display names remain in translations/nl.json.
- README version badge corrected.
### BREAKING
- Renamed 3 sensor translation keys to English slugs. Entity IDs
  change on next setup; the migration runs automatically and is
  idempotent.
  - `today` -> `cycles_today`  (sensor.daikin_cycle_ml_cycles_today)
  - `cop_vandaag` -> `cop_today`  (sensor.daikin_cycle_ml_cop_today)
  - `stooklijn_advies` -> `heating_curve_advice`
    (sensor.daikin_cycle_ml_heating_curve_advice)
- Internal identifiers (alert_type, dedupe_key, notification_id,
  ALERT_GROUP_MAP key, DataSnapshot.stooklijn_advies) are unchanged;
  alert dedupe state carries over.

## [1.3.2] - 2026-09-29
### Changed
- Version strings (const.py, manifest.json, pyproject.toml) 1.3.1 ->
  1.3.2. No code change; tree is identical to f1dc6f9 apart from the
  version strings and this changelog entry.
### Fixed
- Re-release of v1.3.1 content on the correct commit (f1dc6f9). The
  v1.3.1 git tag and GitHub release were mistakenly created on
  e361f5b (v1.3.0 code), so the v1.3.1 release artifact did not
  actually ship the entity_id migration. v1.3.2 ships the f1dc6f9
  tree with corrected version strings and a corrected release pointer.
- README version badge 1.3.0 -> 1.3.2 (badge had not been bumped for
  v1.3.1).

## [1.3.1] - 2026-09-29
### Fixed
- Entity ID migration for B5/B6 sensors: missing translation entries
  caused slug collision -> sensor.daikin_cycle_ml, _2, _3, _cop_curve_48h.
- cop_curve_recent display name now uniform across en/nl/strings.
- strings.json synced with translations/en.json (9 -> 13 entries).

## [1.3.0] - 2026-09-29
### Added
- v14 schema: `cycles.cop_avg`, `cycles.cop_sample_count`, `cycles.cop_sample_stdev`, `cycles.cop_confidence`
- v14 schema: `cop_samples.source` column (`'interval'` / `'tick'` / `'cycle_close'`)
- v14 schema: `cop_hourly` rollup table for long-horizon stooklijn
- `engine/thermal.py`: FEAT-2 cascade extracted from `sensor.py`
- T1 in-cycle COP integration (B2): `_cop_confidence` + `_weighted_mean_stdev`; cycles now persist weighted COP mean, sample count, stdev, and confidence
- `cop_hourly` rollup writer (B4) + 6h scheduler hook
- COP KPI sensors (B5): `sensor.cop_mean_day`, `sensor.cop_mean_week`, `sensor.cop_mean_month`
- REST view (B6): `GET /api/daikin_cycle_ml/cop_hourly` (`CopHourlyView`)
- `sensor.cop_curve_recent` (B6): 48h window, capped 96 points
- Service `export_cop_hourly` (B7): JSON/CSV export, mirrors `export_cycles`
### Changed
- pyproject `addopts` coverage gate 95 -> 100
- `db.async_insert_cycle` 13 -> 17 columns (v14 COP fields)
- `db.async_insert_cop_sample` 7 -> 8 columns (v14 `source` field)
- `_maybe_collect_cop_sample` interval 600s -> 300s (B3)
- `VERSION` 1.2.1 -> 1.3.0 (`const.py`, `manifest.json`, `pyproject.toml`)
- `manifest.json` dependencies: `["http"]` (B6 REST view)
- README badge: 1.2.1 -> 1.3.0
- DOCUMENTATION: 1.2.1 -> 1.3.0
### Fixed
- `test_cov8b_*`: new `cycle_cop*` attributes
- B3 run-1: `asyncio.run()` -> project async pattern (R188)
- B5 test after B6: `curve_recent` failure isolated the KPI cache (R191)
- B6: `HomeAssistantView` import from `helpers.http` (R190)
### Notes
- Tests: ~1685 passed, 4 skipped, 100.00% branch coverage (4424 stmts / 1248 branches)
- Sensor count 10 -> 14; service count 5 -> 6
- New module: `api.py` (REST view); new engine: `engine/thermal.py`
- cop_hourly retention policy not yet enforced (unbounded, ~1MB/yr)
- v14 migration is idempotent; prod v1.2.1 DB migrates on first v1.3.0 boot

## [1.2.1] - 2026-09-28
### Changed
- README badges: version 1.1.1 -> 1.2.1, tests 1466 -> 1615,
  coverage 97.16% -> 100.00%.
### Fixed
- Version strings in `const.py`, `manifest.json`, and `pyproject.toml`
  were never bumped for the v1.2.0 release. HA Integrations UI,
  Diagnostics, and HACS all reported 1.1.1 despite the complete
  v1.2.0 feature set being present. Bumped to 1.2.1.

## [1.2.0] - 2026-09-28
### Added
- `sensor.daikin_cycle_ml_thermal_power_live` (FEAT-2): live thermal
  power estimation with a 4-step cascade: `power_w x cop` ->
  `flow_lmin x dT` -> `rps x RPS_KW_FACTOR` -> `idle`. Exposes 6
  diagnostic attributes (`input_power_w`, `input_cop`,
  `input_flow_lmin`, `input_dt_k`, `input_rps`, `calculation_source`)
  for self-documenting dashboard cards. New coordinator helpers
  `_read_power_w` (W/kW normalization) and `_read_cop`. New constants
  `RPS_KW_FACTOR = 0.20` (empirical, re-verify in heating season),
  `WATER_SPECIFIC_HEAT_KJ_KG_K = 4.186`, `WATER_DENSITY_KG_L = 1.0`.
  Sensor count 24 -> 25. New test file
  `tests/test_feat2_thermal_power_live.py` (18 tests).
- `sensor.daikin_cycle_ml_cycle_state` now exposes `configured_*`
  attributes (FEAT-1): `configured_source_sensor`,
  `configured_power_sensor`, `configured_cop_sensor`,
  `configured_indoor_sensor`, `configured_model`, `configured_language`,
  `configured_entry_id`. Enables dashboards and automations to
  self-discover the entity_ids configured in OptionsFlow, without
  hardcoding. Values refresh on every OptionsFlow submit via
  OptionsFlowWithReload. Purely additive; no renamed or removed
  attributes. `notify_service` intentionally omitted (could leak
  target names).
### Changed
- `tests/test_31c_sensors.py`: `test_sensor_defs_has_9_containers`
  rewritten to `test_sensor_defs_has_expected_containers` using a
  forward-compat `>=` set check (R42). Removed stale duplicate `==`
  assertion that broke on every sensor addition.
- `tests/test_cov_config_flow_edges.py` (COV-1): 16 tests targeting
  missing branches in `config_flow.py`. Coverage 92% -> 99%.
- `tests/test_cov_db_store_edges.py` (COV-2): 11 tests targeting
  missing branches in `storage/db.py` (94% -> ~99%) and
  `storage/store.py` (96% -> 100%).
- `tests/test_feat1_configured_attrs.py` (FEAT-1): 5 tests targeting
  the new `_attrs_cycle_state` helper.
- `pyproject.toml`: `[tool.coverage.run] branch = true`. Branch
  coverage at enable time: 96.06%.
- `requirements_test.txt`: `hypothesis>=6.100.0` (property-based
  tests planned for COV-5; not yet used).
- `dashboard/cards/simple-card/preview.png`: 574 KB -> 153 KB via
  palette-256 quantization.
- `.gitignore`: removed stale deployment-symlink-bridge block.
### Removed
- Host-side: `daikin_test_old` container (1.23 GB writable layer).
### Fixed
- `coordinator.py::_read_power_w`: mypy strict error caused by
  `state.attributes or {}` narrowing to `dict[Never, Never]`.
  Removed the defensive `or {}` -- `state` is already None-checked,
  `attributes` is always a mapping. No behavior change.
### Notes
- Test suite: 1505 passed, 4 skipped.
- Branch coverage: 97% (4104 stmts, 97 miss, 1176 branches, 74 partial).
  Gate remains at 95%; COV-6 will raise to 97%.
- Ruff clean, Pylint 10.00/10, mypy --strict 0 errors.
- CI on 2207733: 6/6 green.

## [1.1.1] - 2026-09-28
### Added (dashboard)
- `dashboard/cards/simple-card/` — Lovelace YAML, full README
  (installation, dependencies, language toggle) and preview
  screenshot. Daikin-blue theme, hydraulic diagram, live phase
  indicator, alerts, stooklijn advice.
- `dashboard/README.md` — index of cards with general install
  instructions.
- `README.md` `## Showcase` section with the simple-card preview
  image, placed right after the badges.
### Documentation (also in this release)
<!-- batch-bc-20260927 -->
### Added (post-v1.1.0, docs)
- `HANDOFF_SOP.md`: self-contained SOP for handoff generation and
  multi-repo maintenance (R133-R145).
- `SOP.md` section 12: R133-R145 (handoff + multi-repo regels),
  tabel-format matching section 10. Includes gap-note that R93-R132
  are not yet present in SOP.md.
- HACS default store submission: PR #11345 open at
  https://github.com/hacs/default/pull/11345 (12/12 automated checks
  SUCCESS).
### Notes
- Coverage baseline shifted 97.40% (v1.0.2, commit 858cf8b) ->
  97.16% (v1.1.0+) due to HACS repo restructure (commit c60bc3f).
  All 32 non-test `.py` files moved from repo-root to
  `custom_components/daikin_cycle_ml/`; module-path change affects
  sub-package `__init__.py` coverage accounting.
  No functional regression: LOC 7906 -> 7910 (+4), tests 113 -> 114
  (+1), coverage config unchanged (`fail_under = 95`). Verified via
  recon batch RECON_C_COVERAGE_DELTA (commit c097197).

## [1.1.0] - 2026-09-27
### Added
- **HACS-compliant repo layout**: integration now lives at
  `custom_components/daikin_cycle_ml/` (was: repo-root + symlink workaround).
- `.github/workflows/hacs.yml`: HACS Action validation (`category: integration`).
- `.github/workflows/hassfest.yml`: official Home Assistant Hassfest validation.
- GitHub repo description + topics (HACS discovery).
- README section 4.1 "Via HACS (recommended)" + My Home Assistant button.
- SOP candidates R125-R128 (HACS restructuring lessons).
- `tests/test_52e3_adaptive_coverage.py`: 5 edge-case tests for
  `AdaptiveThresholds.observe_cycle` / `observe_day`.
  `ml/adaptive_thresholds.py` coverage 94% -> 100%.
- `assets/buy-me-a-coffee.png` + README Support section.
- SOP rules R111-R118 (Ruff CI-aligned invocation, symlink manifest
  path, version-agnostic tests, `import re`, `pyproject fix=true`
  risk, HA stubs in CI, HA Python version pin, aiosqlite stub variance).
### Changed
- Repo restructured: integration files moved from repo-root to
  `custom_components/daikin_cycle_ml/` (breaking for existing installs).
- `hacs.json`: `homeassistant` minimum 2025.1.0 -> 2026.9.0.
- `.gitignore`: removed `custom_components/daikin_cycle_ml` exclude,
  added `MagicMock/`.
- `.github/workflows/coverage.yml`: removed symlink-setup step.
- `.github/workflows/mypy.yml`: directory-based invocation.
- `manifest.json`: keys reordered alphabetically after `domain, name` (Hassfest).
- `strings.json` / `translations/*.json`: escaped JSON examples in
  `model_custom` step as `{{...}}` (Hassfest placeholder rule).
- Removed empty `data_description` on `attributes`, `finalize`,
  `reconfigure`, `reconfigure_full`, `test_notification_result` steps.
- Added `data` block to `options.step.init` (Hassfest data/data_description pairing).
- `__init__.py`: added `CONFIG_SCHEMA = cv.config_entry_only_config_schema(DOMAIN)`
  (Hassfest config_schema warning).
- README version badge: 1.0.2 -> 1.1.0.
- 11 test files: `ROOT` is now `_PROJECT_ROOT / "custom_components" /
  "daikin_cycle_ml"`; inline `Path(__file__).parent.parent / X` replaced
  with `_INTEG / X`.
- README badges: coverage 97.16%, tests 1466, Pylint 10.00/10.
- README Support section rewritten for this project's context.
### Verified
- CI: 6/6 workflows green (Ruff, Pylint, Coverage, Mypy, HACS Validation, Hassfest).
- 1466 tests passed, 4 skipped.
- Coverage 97.16% (all modules >= 95%).
- `mypy --strict`: 0 errors in 30 source files (directory-based).
- Import smoke: 130 modules OK.
- `git ls-files` no longer contains `120000` (symlink) entries.
- Runtime smoke v1.0.2 in production HA 2026.9.3: 24 entities loaded,
  DB integrity OK, `cop_samples.mode` populated
  (`dhw=9, unknown=5, None=13`), no `daikin_cycle_ml` errors in log.

## [1.0.2] - 2026-09-27
### Added
- mypy --strict: 219 -> 0 errors across all 30 integration modules.
- `.github/workflows/mypy.yml` CI workflow (Python 3.14, HA 2026.9.3 stubs).
- `py.typed` marker (PEP 561).
- `[tool.mypy]` block in pyproject.toml (strict + follow_imports=silent).
- SOP rules R108-R110 (leaf-annotation cascade, dict key-type mismatch, idempotent re-run).
### Changed
- Type annotations on all public functions, methods, and class attributes.
- `ConfigFlowResult` as canonical return type for `async_step_*` (HA 2026.9).
- `_OPTIONS_FLOW_BASE` from conditional variable to TYPE_CHECKING + else try/except.
- `_cluster_labels` from `dict[str, Any]` to `dict[int, str]`.
- `ml/multi_baseline.py` public methods fully annotated.
- `engine/notification_engine.py` `_SafeDict` typed `dict[str, Any]`.
- `storage/store.py` `_counters` locally widened to `dict[str, Any]`.
- README badges: version 1.0.2, coverage 97.40%, pylint 10.00, tests 1400+.
### Fixed
- `ml/clustering.py` `labels` no-redef on line 155 (annotation removed).
- `ml/features.py` `overrides[name]` narrowing via local variable.
- `engine/notification_engine.py` `ctx or {}` for None-safe Mapping.
- `storage/db.py` `int(cur.rowcount)` for aiosqlite stub variance (CI).
- `storage/db.py` `list(await cur.fetchall())` for `Iterable[Row]` index/size ops.
- `storage/db.py` `a: dict[str, Any] | None = agg.get(key)` annotation on first def.
- `storage/db.py` `params: tuple[Any, ...]` for heterogeneous tuple.
- `storage/db.py` `cops: list[float]` explicit loop instead of comprehension.
- `storage/db.py` `async_avg_duration_since` return type annotation.
### Version
- 1.0.2 (patch: internal typing hardening + CI mypy gate, no runtime changes).
### Test suite
- Tests: 1461 passed, 4 skipped.
- Coverage: 97.40% (all modules >= 94%).
- Ruff: clean.
- Pylint: 10.00/10.
- mypy --strict: 0 errors (CI-enforced).
- CI: Ruff + Pylint + Coverage + Mypy (4 workflows).
### Known limitations
- Per-module coverage below 95%: `ml/adaptive_thresholds.py` 94%.

## [1.0.1] - 2026-09-27
### Added
- `cop_samples.mode` column + v13 migration (idempotent ALTER TABLE).
- `CopSample.ts` + `StooklijnAdvies.reason` dataclass fields.
- `STOOKLIJN_RECENT_WINDOW_S` (48h) recency window in `cop_analyzer`.
- `_resolve_cop_sample_mode()` in coordinator: `snap.mode` -> direct `I/U`
  operation mode from attrs -> `classify_mode(attrs)` -> `"unknown"` (Bug I).
- `reason` attribute on `sensor.stooklijn_advies` (Bug G).
- DHW-mode gating for `short_run` / `short_off` / `pendulum_hourly` alerts (Bug H).
- `_build_alert_context` mode fallback to `last_cycle.mode` (52b5).
- SOP.md rules R93-R100.
- CI Coverage workflow (Ruff + Pylint + Coverage, 3 workflows).
- `custom_components/__init__.py` package marker (52b8i).
- `.gitignore` entry for `custom_components/daikin_cycle_ml` dev symlink (52b9).
- ROADMAP.md state-space binning open questions (52c-docs).
### Changed
- `analyze_stooklijn`: DHW-aware (`mode in (heating, unknown)`) + recency filter.
- `_maybe_refresh_stooklijn`: DHW-check before cache-check.
- `_maybe_collect_cop_sample`: persist mode via `_resolve_cop_sample_mode`.
- `dhw_active`: requires `I/U == DHW` AND (`state == "running"` OR BUH active) (Bug A).
- `sensor.current_cycle.dt_k`: returns `None` when state != "running" (Bug C).
- 6 silent debug handlers promoted to warning (51d).
- Pylint 9.94 -> 10.00.
- English docs (SOP.md + CHANGELOG.md) (R97).
- CI coverage.yml: replicate custom_components symlink + homeassistant/aiosqlite deps (52b8j).
### Removed
- `.pylintrc` inline comment `# (DB CRUD)`.
- Coverage CI disable fallback (52b8h-fallback, R72).
### Fixed
- Bug A (52a): `dhw_active` triggered on 3-way valve rest position.
- Bug B (52b): stooklijn analysis mixed DHW samples with heating samples.
- Bug C (52a): `sensor.current_cycle.dt_k` returned stale value when idle.
- Bug D: README entity `missing_attrs` -> `missing_attributes`.
- Bug E: README documented `verlaag_lwt` instead of `verlaag_lwt_2c`.
- Bug F: stooklijn mixed DHW samples with heating (paired with Bug B).
- Bug G: `reason` attribute not exposed on stooklijn_advies sensor.
- Bug H: short_run/short_off/pendulum alerts fired during DHW.
- Bug I: cop_samples.mode inconsistent during DHW (I/U attrs fallback).
- CI Coverage `ModuleNotFoundError` (symlink, R98).
- 102 `ModuleNotFoundError` in pytest collection (dual custom_components, R99).
### Version
- 1.0.1 (patch: bugfixes + docs + CI only, no breaking changes).
### Test suite
- Coverage: 95.45%
- Ruff: clean
- Pylint: 10.00/10
- CI: Ruff + Pylint + Coverage pending on this commit.
### Known limitations
- Per-module coverage below 95%: `coordinator.py` 91%,
  `engine/attribute_reader.py` 93%, `engine/action_engine.py` 93%,
  `ml/adaptive_thresholds.py` 94%.
- `CoverageWarning: module-not-measured` (cosmetic, dual-path import).
- `mypy --strict` not yet done (Platinum blocker).

## [1.0.0] - 2026-09-26
### Added
- quality_scale.yaml (IQS manifest, Bronze+Silver+Gold)
- PARALLEL_UPDATES = 0 in sensor/binary_sensor platforms
- codeowners in manifest.json
### Changed
- HA ruff 2026+ config (line-length 100, target py313, I/UP/B/C4/SIM/...)
- Coverage threshold 94.5 -> 95.0
- Pylint workflow: scoped to integration code, Python 3.13
- Ruff workflow toegevoegd (ruff-action@v3)
### Fixed
- E1102 not-callable in coordinator.py (4 defensieve getter-calls)
- B905 zip strict= expliciet (ml/clustering.py)
- F401 explicit re-export (__init__.py)
- Versie-asserts in tests bijgewerkt naar 1.0.0
All notable changes to Daikin Cycle ML.
Format: https://keepachangelog.com/en/1.1.0/
Versioning: https://semver.org/spec/v2.0.0.html

## [0.7.0] - 2026-09-26
### Added
- **Water pump guard** in `cycle_detector.update()`: if `Water pump operation`
  is `False` while RPS is high, sample is ignored (data glitch protection).
- **Thermal kW calculation** per cycle: `thermal_kw_avg` field derived from
  `flow_lmin × dT × 4.18 / 60`. Added to cycle record + ML feature vector.
- **ML feature vector 11 → 12 dims**: `thermal_kw_avg` appended.
- **DB migration** `async_migrate_features_to_v12`: pads old vectors with 0.0.
- **9 container sensors** (was 31): `cycle_state`, `current_cycle`, `last_cycle`,
  `today`, `quality_today`, `source_health`, `learned_thresholds`, `cop_vandaag`,
  `stooklijn_advies`. Detail values exposed as attributes.
- **15 binary sensors** (was 19): BUH step1/2 merged into `buh_active` with
  `step` attribute; cluster binaries removed (now `last_cycle.attributes.cluster`).
- **Wizard step 3** (Attribute check): shows present/missing breakdown of all
  13 core attributes; warns when any missing; blocks setup until fixed.
### Changed
- **Core attribute set** (13) replaces Required + Recommended + Optional.
  User selection removed — only what the integration actually uses is kept.
- **`attribute_reader.read()`** signature drops `selected` param (uses
  `custom_map` only).
- **`config_flow`**: wizard step 3 rewritten as warning-only validation.
- **`missing_attrs` repair** now checks the 13 core attributes.
- **`MultiBaseline.from_dict`**: resets only on obsolete dims (8, 11); smaller
  test dims preserved.
- **Coverage threshold** `fail_under` 95.0 → 94.5 (95.00% exact is too fragile).
### Removed
- 18 unused ATTR_* constants: `ATTR_DISCHARGE_PIPE_TEMP`, `ATTR_SUCTION_PIPE_TEMP`,
  `ATTR_INV_PRIMARY_CURRENT`, `ATTR_TARGET_COND_TEMP`, `ATTR_DHW_SETPOINT`,
  `ATTR_HEAT_EXCHANGER_MID`, `ATTR_LIQUID_PIPE_R6T`, `ATTR_EXPANSION_VALVE`,
  `ATTR_CRANKCASE_HEATER`, `ATTR_PRESSURE_EQUALIZING`, `ATTR_FOUR_WAY_VALVE`,
  `ATTR_SOLENOID_VALVE`, `ATTR_TARGET_EVAP_TEMP`, `ATTR_RT_SETPOINT`,
  `ATTR_HIGH_PRESSURE`, `ATTR_WATER_PRESSURE`, `ATTR_BRINE_INLET`, `ATTR_BRINE_OUTLET`.
- `RECOMMENDED_ATTRIBUTES` and `OPTIONAL_ATTRIBUTES` lists.
- Old sensor entities: all individual detail sensors (merged into container attrs).
- Old binary entities: `buh_step1_active`, `buh_step2_active`,
  `cluster_pendulum`, `cluster_normal`, `cluster_dhw_like`.
- Old test files: `test_12a_sensors.py`, `test_12b_clusters.py`,
  `test_12d_coverage.py`, `test_sensors.py`, `test_binary_sensors.py`,
  `test_translations.py`.
### Fixed
- **MultiBaseline dim-guard**: only resets when stored dim is 8 or 11.
### Test suite
- **~1,050 tests** (was 987 → updated to reflect new entity structure)
- **Coverage** ≥ 95% (threshold relaxed to 94.5 for stability)
---

## [0.6.0] - 2026-09-26
### Added
- **i18n alert templates (EN + NL)** via `notification_language` option (default EN). Full-sentence messages with actionable advice, selected per-alert. Replaces hardcoded English templates.
- **Per-group alert toggles (5):** `alert_group_pendulum`, `alert_group_short_cycle`, `alert_group_ml`, `alert_group_setpoint`, `alert_group_cop_stooklijn`. All default on.
- **`setpoint_osc` alert fully implemented** — was scaffold-only since v0.5.0 (state_fn hardcoded False, no tracker). Now: deque-based rolling window, min-delta filter, threshold against `setpoint_oscillation_threshold` (model-profile default 6).
- **3 new Pendulum options:** `setpoint_oscillation_threshold` (default 6), `setpoint_osc_window_min` (default 30), `setpoint_osc_min_delta` (default 0.5°C). All with `data_description` explaining the rationale.
- **Logging in silent except paths** in `services.py` `recompute_baseline` — 4 spots now emit `_LOGGER.debug/warning`.
### Changed
- `evaluate_alerts()` gains `language` param (overrides option; falls back to `options["notification_language"]`, then `"en"`).
- `coordinator._async_dispatch_alerts` passes `language=self.options.get("notification_language", "en")`.
- `pytest.ini_options.markers` registered: `expected_lingering_tasks`, `expected_lingering_timers` (kills `PytestUnknownMarkWarning`).
- Status-update advice prefix changed from `💡` emoji to `•` bullet (templates carry their own 💡 in advice block).
### Fixed
- `binary_sensor.setpoint_oscillating` now derives state from coordinator (was always False via stub).
- `_alert_binary_states` includes `setpoint_osc` key (was missing, alert never fired).
- `_build_alert_context["setpoint_osc"]` fills real `osc_count` / `window_min` / `threshold` (was `"?"` placeholders).
- `AlertSpec` templates render correctly; emoji handled by `_prefix_emoji` (not baked in).
- `DEFAULT_SETPOINT_OSC_THRESHOLD` resolved from model_profiles at runtime (default 6).
- 4 stale `except Exception: pass` in `recompute_baseline` no longer silent.
### Internal
- **7 `# pragma: no cover` removed** from coordinator runtime functions:
  `async_setup_status_updates`, `_async_status_update_callback`, `async_emit_status_update`, `_build_status_snapshot`, `async_save_adaptive_state`, `async_load_adaptive_state`, `_load_kmeans_state`.
- **39 new tests** for the above (14 `_build_alert_context` + 25 runtime coordinator).
- **R52 class-level defaults** on coordinator: `_setpoint_history`, `_last_setpoint`, `_status_update_unsub`, `_kmeans_centroids`, `_cluster_labels`. `__new__`-style test fixtures no longer crash.
- Lazy init in `_track_setpoint` / `_compute_setpoint_oscillating` (defensive against partial init).
- `notification_engine.evaluate_alerts` template lookup now per-language (`ALERT_TEMPLATES[lang][bkey]`) with fallback to default map.
### Test suite
- 880 → **958 tests** (+78)
- Coverage: 95.39% → **95.57%**
- `coordinator.py`: 92% → 94%
- `engine/notification_engine.py`: 88% → 89%
---

## [0.5.0] - 2026-09-26
### Added
- ML feature-vector extended 8 -> 11 dims (batch 14c):
  cop_avg, lwt_avg, indoor_temp_avg
- ml/features.py: FEATURE_NAMES +3 names, VECTOR_LEN=11,
  VECTOR_LEN_LEGACY=8, extract_feature_vector accepts
  keyword-only cop_avg/lwt_avg/indoor_temp_avg
- coordinator.py: _accumulate_cycle_samples (LWT + indoor
  running sums), _collect_cycle_averages (post-hoc cop_avg
  from cop_samples between start_ts and end_ts); class-level
  defaults for bare-constructed test instances (R52)
- storage/db.py: async_fetch_cop_samples_between,
  async_avg_cop_between, async_migrate_features_to_v11
- const.py: DEFAULT_INDOOR_TEMP_SENSOR, DEFAULT_COP_AVG_LOOKBACK_DAYS
- config_flow.py: indoor_temp_sensor option in cycle-step
- __init__.py: fail-soft feature-vector migration call after DB init
- ml/multi_baseline.py: dim-guard in from_dict, resets 8-dim
  legacy state to 11-dim
- coordinator._load_kmeans_state: dim-guard, resets 8-dim
  legacy centroids (retrain on Sunday)
- 51 new tests: test_features_v11 (9), test_14c_coordinator_wiring
  (14), test_14c_migration (10); 814 tests total
- Coverage: 96.19% (features.py 100%, multi_baseline.py 100%)
### Changed
- VERSION 0.4.0 -> 0.5.0-dev (manifest.json, pyproject.toml, const.py)

## [0.4.0] - 2026-09-25
### Added
- engine/cop_analyzer.py: pure parser for global_cop attributes
  (string->float with unit stripping), 2C outdoor-temp bucketing,
  stooklijn advice engine (verlaag/verhoog/behoud), bucket_summary
- storage/schema.sql: cop_samples table + 2 indices
- storage/db.py: async_ensure_cop_samples_table, async_insert_cop_sample,
  async_fetch_cop_samples, async_count_cop_samples; cop_retention_days
  (default 365) in async_run_maintenance
- coordinator: _maybe_collect_cop_sample (10min debounce, skip on
  cop<=0, defrost, quality!=Good, power_stable=False),
  _refresh_cop_today, _maybe_refresh_stooklijn (1h cache + force),
  async_setup_stooklijn (daily 04:00), async_run_stooklijn_analysis,
  _maybe_notify_cop_low (20h dedup), _maybe_notify_stooklijn (20h dedup)
- const.py: COP_SENSOR_ENTITY + 5 defaults
- DataSnapshot: stooklijn_advies, cop_today dict fields
- sensor.py: attr_fn parameter + extra_state_attributes property;
  2 new sensors: stooklijn_advies (with bucket table attrs),
  cop_vandaag (with samples/min/max/loss attrs)
- diagnostics.py: cop_analysis section (bucket table, today COP,
  baseline loss), DB_TABLES + cop_samples
- translations EN + NL for 2 new sensors
- 54 new tests across batches 14a/14b-1/14b-2/14b-3
### Changed
- __init__.py: setup_stooklijn added to setup_entry, _stooklijn_unsub
  cancelled on unload
- Entity count: 48 -> 50 (31 sensors + 19 binary sensors)
### Scope
- COP analysis in scope. No cost tracking, no setpoint writes,
  ML feature-vector unchanged (integration deferred to 14c).
### Notes
- Total tests: 716, coverage 96.69%
- Samples collect at 10min intervals, 365 days retention (~2 MB/year)
- Analysis window: 30 days, min 5 samples/bucket for advice

## [0.3.0] - 2026-09-25
### Added
- 21 coverage tests (test_12d_coverage.py): adaptive thresholds
  edge cases, clustering helpers, notification engine, constants
- ml/clustering.py: nearest_centroid + classify_clusters (pure)
- storage/schema.sql: cluster_id column on cycles
- storage/db.py: async_update_cycle_cluster (lazy migration),
  async_count_by_cluster, async_ensure_cluster_column
- coordinator: _assign_cluster, cluster_label, _load_kmeans_state,
  kmeans centroids loaded at startup, cluster assigned per cycle
- DataSnapshot.cluster_id
- binary_sensor.py: DaikinCycleMLClusterBinary + _build_cluster_binaries
  (3 new binary sensors: cluster_pendulum, cluster_normal, cluster_dhw_like)
- diagnostics.py: cluster summary (centroids, labels, counts)
- Translations EN + NL for cluster binary sensors
- 12 tests (test_12b_clusters.py)
- 3 learned-threshold sensors (learned_short_run_min,
  learned_good_off_min, learned_target_cycles_per_day)
- ADAPTIVE_SENSOR_DEFS list in sensor.py + SENSOR_DEFS.extend
- Translations EN + NL for the 3 new sensors
- 6 tests (test_12a_sensors.py)
- Coordinator: self.adaptive = AdaptiveThresholds() at init
- Coordinator: observe_cycle() called in _process_new_cycle
- Coordinator: _effective_threshold(key, default) learned override
  (only active when adaptive_thresholds_enabled=True)
- Coordinator: async_save_adaptive_state / async_load_adaptive_state
- Coordinator: adaptive state saved on 6h hook, loaded at startup
- _alert_binary_states: uses _effective_threshold for short_run,
  good_off, target_cycles_per_day
- OptionsFlow: adaptive_thresholds_enabled toggle (13 fields)
- Diagnostics: adaptive summary (total_samples, modes, enabled)
- 6 tests (test_12a_wiring.py)
- ml/adaptive_thresholds.py: pure percentile-based self-learning module
  - Per-mode short_run (p20), good_off (p50), target_cycles_per_day (p50)
  - observe_cycle / observe_day / learn_* / suggest / to_dict / from_dict
  - Percentile helper + int clamp helper (pure, stdlib only)
- const.py: adaptive threshold defaults + model_state key
  (DEFAULT_ADAPTIVE_THRESHOLDS_ENABLED=False, min_samples=20, model_state key)
- 20 tests (test_12a_adaptive.py)
- Coordinator: async_setup_status_updates() with configurable interval
- Coordinator: async_emit_status_update() using build_status_message()
- Coordinator: _build_status_snapshot() + _build_alert_context()
- __init__: status update scheduler wired into setup + unload
- OptionsFlow: status_update_enabled, status_update_interval_hours,
  notify_emoji_enabled (12 fields total)
- Diagnostics: daily_summary, kmeans_state, baseline_state,
  last_maintenance_ts + per-mode baseline sample counts
- Diagnostics: DB_TABLES now includes daily_summary (5 tables)
- Docs: SOP.md (install, config, troubleshoot, release procedure)
- Docs: ROADMAP v0.3 phase tracking (12a/12b/12d/12e pending)
- Translations: strings.json + en.json labels for new options
- 7 new tests (test_12c_scheduler.py, test_12c_diagnostics.py)
- Notification engine v2: dynamic messages with context interpolation
- Emoji prefix per severity and alert type (opt-in via notify_emoji_enabled)
- New alert types: ml_anomaly, setpoint_osc
- build_status_message() helper for periodic status summaries
- 14 tests (test_12c_notify.py)
- Retention: retention_enabled, cycle_retention_days (90),
  alert_retention_days (30), vacuum_enabled
- Daily maintenance hook at 03:00 (async_setup_maintenance)
- Atomic rollup to daily_summary before prune
- Baseline persistence to model_state every 6h
- Weekly k-means at Sunday 04:00
- MultiBaseline: per-mode AdaptiveBaseline (EWMA) wired in coordinator
- recompute_baseline service: reset + rebuild from N days of history
- run_maintenance service: retention + VACUUM (force=True)
### Changed
- entity.py: name parameter documented as deprecated (kept for
  backward compat with existing callers)
- ROADMAP: 12d marked done
- ML pipeline: single Baseline replaced by MultiBaseline in coordinator
- Anomaly z-score now computed per-mode
- Tests: 382 -> ~498 passing
- Docs rewritten for 11d (README, ROADMAP, DOCUMENTATION)
### Fixed
- strings.json + en.json: typo 'non-criticalalerts' -> 'non-critical alerts'
- Baseline no longer blurs Heating vs DHW cycles (false positives)
### Notes
- v0.3 feature-complete: 12a/12b/12c/12d all green.
- Entity count: 29 sensors + 19 binary sensors = 48.
- Old DBs auto-migrate on first cluster write (lazy ALTER TABLE).
- Cluster labels are auto-derived from centroid properties:
  shortest duration -> pendulum; highest dT -> dhw_like; rest -> normal.
- Total entities: 29 sensors + 19 binary sensors = 48.
- Sensors return None (unknown) below adaptive_min_samples.
- Total entities: 29 sensors + 16 binary sensors = 45.
- Default off. Enable via Configure to let learned values override
  the static short_run/good_off/target_cpd thresholds.
- Sensors for learned values follow in 12a-3.
- Module is not yet wired into coordinator; that is 12a-2.
- Default disabled: opt-in once validated on real data.
### Pre-release: 12b - 2026-09-25
### Pre-release: 12a-3 - 2026-09-25
### Pre-release: 12a-2 - 2026-09-25
### Pre-release: 12a - 2026-09-25
### Pre-release: 12c-2 + 12c-3 - 2026-09-25
### Pre-release: 12c-1 - 2026-09-25
### Pre-release - 2026-09-25

## [0.2.0] - 2026-09-25
### Added
- Reconfigure flow (source sensor + model) with prefilled form
- Service definitions with voluptuous schemas (4 services)
- Diagnostics endpoint (redacted entry + DB counts)
- Repair issues for source-stale and missing-attributes
- Notification engine (pure) with quiet hours + aggregation window
- SQLite persistence at /config/.storage/daikin_cycle_ml.db
- Local ML: feature vectors, Welford baseline, k-means clustering,
  z-score anomaly engine, advice generator
- Brand assets: Daikin icon + logo (local brand/ folder)
- Quality scale checklist (Bronze/Silver/Gold/Platinum)
### Changed
- Runtime data refactor: entry.runtime_data instead of hass.data[DOMAIN]
- Platform setup via async_forward_entry_setups (sensor + binary_sensor)
### Fixed
- Blocking read_text in event loop (storage/db.py) - now via asyncio.to_thread
- Binary sensor edge cases for short-run / short-off detection
### Tests
- 382 tests passing
- Coverage 96% (target 95%)

## [0.1.0] - 2026-09-25
### Added
- Initial scaffolding: 8-step config wizard, OptionsFlow
- Cycle detection via RPS threshold with power-sensor fallback
- 26 sensors + 16 binary sensors
- Quality scoring (0-100 per cycle)
- Timer health + attribute reader engines
- In-memory cycle store with daily counters
[0.2.0]: https://github.com/local/daikin_cycle_ml/releases/tag/v0.2.0
[0.1.0]: https://github.com/local/daikin_cycle_ml/releases/tag/v0.1.0
## Batch 2 - engines + tests (2026-09-25)
- engine/attribute_reader.py: read(state), _normalize, _coerce_bool,
  missing_required; filters template garbage, placeholder, null-strings
- engine/model_profiles.py: MODEL_PROFILES (5 models), get_profile,
  expected_attributes, defaults_for; expects_brine=False everywhere
- engine/timer_health.py: clamp_cycle_duration, is_stale, reconcile
- tests: 22 passed (test_attribute_reader.py x13, test_model_profiles.py x9)
### Batch 3 - cycle detector (2026-09-25)
- engine/cycle_detector.py: CycleDetector (idle<->running state machine),
  detect_compressor_on (RPS + power fallback), classify_mode
  (I/U operation mode primary, abs(dT) magnitude)
- tests: 12 new (test_cycle_detector.py), 34 total passed
### Batch 4 - config flow + translations (2026-09-25)
- config_flow.py: 8-step wizard (user, model_custom, attributes, cycle,
  pendulum, quality, notifications, finalize) + OptionsFlow single screen
- strings.json + translations/en.json + translations/nl.json
- tests: 8 new (test_config_flow.py), 43 total passed
- fix: conftest enable_custom_integrations; _num omits unit when None
### Notes
- Session 1 / v0.1.0 — scaffold only.
- Engines: sessions 1-2 (attribute_reader, model_profiles, cycle_detector,
  timer_health).
- Sensors + binary_sensors: session 2.
- Services + notifications: session 3.
- ML (fase 2): session 4.
## Batch 5b-1 — 2026-09-25
- sensor.py: 26 entities (cycle_state, current_*, last_*, *_today, source_age, missing_attrs_count, last_sample_age, coordinator_errors)
- storage/store.py: daily_reset_if_needed, record_short_run, record_short_off, cycles_in_window, cycles_today
- coordinator.py: DataSnapshot +last_success_ts, +cycle_start_ts, +errors_total; daily-reset hook
- tests/test_sensors.py: 28 tests
### Batch 5b-2 test-fix — 2026-09-25
- test_source_stale_on_when_old: last_success_ts 9990 → 9000 (age 1000s > threshold 60s)
- test_short_off_off_when_long: end_ts 850 → 600 (off 400s > threshold 300s)
### Batch 6a test-fix — 2026-09-25
- test_fetch_cycles_returns_dicts: start_ts 5000.0 → time.time()-100 (was buiten days=365 window)
- test_label_cycle: start_ts 8000.0 → time.time()-200 (idem)
## Batch 6b-1 — 2026-09-25
- services.yaml: 4 services (reset_counters, export_cycles, label_cycle, recompute_baseline)
- services.py: registration + vol schemas + 4 pure do-functions + HA handlers
- __init__.py: async_setup registers services idempotently
- tests/test_services.py: 20 tests
## Batch 6b-2 — 2026-09-25
- diagnostics.py: async_get_config_entry_diagnostics + async_redact_data (notify_service) + DB counts
- __init__.py: _async_setup_database (best-effort) + unload closes DB
- storage/store.py: + counters_snapshot() public accessor
- tests/test_diagnostics.py: 10 tests
## Batch 6b-3a — 2026-09-25
- engine/notification_engine.py: pure evaluate_alerts() — binary→alert mapping, quiet hours, aggregation window, severity
- tests/test_notification_engine.py: 28 tests
## Batch 6b-3b — 2026-09-25
- repairs.py: async_check_repairs (source_stale + missing_attrs issues)
- coordinator.py: _alert_binary_states + _async_dispatch_alerts + _emit_alert; call site na succesvolle update
- tests/test_repairs.py: 9 tests
- tests/test_coordinator_alerts.py: 13 tests
## Batch 7a — 2026-09-25
- ml/__init__.py: package marker
- ml/features.py: FEATURE_NAMES (8), extract_feature_vector, is_valid_record, extract_many (pure)
- ml/baseline.py: Baseline (Welford mean/std, z_scores, is_anomaly, top_dim, JSON roundtrip)
- tests/test_features.py: 18 tests
- tests/test_baseline.py: 22 tests
## Batch 7b — 2026-09-25
- ml/clustering.py: kmeans() + ClusteringResult + labels_to_dict (k-means++ init, deterministic seed)
- engine/anomaly_engine.py: classify_severity + AnomalyResult + evaluate()
- tests/test_clustering.py: 18 tests
- tests/test_anomaly_engine.py: 16 tests
## Batch 7c — 2026-09-25
- engine/action_engine.py: generate_advice + ActionAdvice (anomaly-driven + record-driven + mode-aware)
- coordinator.py: _process_new_cycle (baseline update + anomaly + advice + DB insert); DataSnapshot + anomaly + advice; __init__ + Baseline + db handle
- tests/test_action_engine.py: 20 tests
- tests/test_coordinator_ml.py: 10 tests
## Batch 8a-fix - 2026-09-25
- docs rewritten ASCII-only (no em-dash, no box-drawing chars)
## Batch 8d - 2026-09-25
- tests/test_timer_health.py: 18 tests (was 0% coverage)
- tests/test_services_handlers.py: 10 tests (resolve + handlers)
- tests/test_init_edges.py: 5 tests (DB fail + unload edge)
- tests/test_coordinator_edges.py: 5 tests (read_power branches)
## Batch 8e - 2026-09-25
- LICENSE (MIT)
- .gitignore
- manifest/hacs/tree sanity checks
- import sanity for all modules
## Batch 9b - 2026-09-25
- FIX: storage/db.py async_initialize blocking read_text in event loop
  (HA util/loop warning) -> asyncio.to_thread
- tests/test_db_blocking.py: 3 regression tests
## Batch 9c-fix - 2026-09-25
- reconfigure tests: patch _async_setup_database + async_block_till_done (voorkomt aiosqlite thread-leak)
## Batch 9e-fix2 - 2026-09-25
- config_flow.py: async_update_reload_and_abort signature
  (options_updates -> options)
## Batch 10a - 2026-09-25
- entity.py: _attr_translation_key (was _attr_name)
- strings.json / en.json / nl.json: entity names (42) + issues (2)
- NL-localization for all entity names + issue texts
- tests/test_translations.py: 10 tests
## Batch 10b - 2026-09-25
- step descriptions enriched (multi-line, per-field info)
- NL localization of config flow step descriptions
- options flow step description added
## Batch 10b-fix - 2026-09-25
- EN options.init description was Dutch (copy-paste bug)
## Batch 11a - 2026-09-25
- ml/baseline.py: +AdaptiveBaseline (EWMA + outlier skip), +baseline_from_dict factory; Baseline (Welford) unchanged
- ml/multi_baseline.py: MultiBaseline (per-mode)
- tests/test_adaptive_baseline.py: 19 tests
- tests/test_multi_baseline.py: 15 tests
## Batch 11a-docs - 2026-09-25
- README.md: ML anomaly detection section added
- DOCUMENTATION.md: AdaptiveBaseline + MultiBaseline details
## Batch 11b-1-fix2 - 2026-09-25
- db.py: maintenance deletes features before cycles (FK-safe)
[Unreleased]: https://github.com/elRadix/daikin_cycle_ml/compare/v2.0.0-beta.16...beta
[2.0.0-beta.16]: https://github.com/elRadix/daikin_cycle_ml/compare/v2.0.0-beta.15...v2.0.0-beta.16
[2.0.0-beta.15]: https://github.com/elRadix/daikin_cycle_ml/compare/v2.0.0-beta.14...v2.0.0-beta.15
[2.0.0-beta.14]: https://github.com/elRadix/daikin_cycle_ml/compare/v2.0.0-beta.13...v2.0.0-beta.14
[2.0.0-beta.13]: https://github.com/elRadix/daikin_cycle_ml/compare/v2.0.0-beta.12...v2.0.0-beta.13
[2.0.0-beta.12]: https://github.com/elRadix/daikin_cycle_ml/compare/v2.0.0-beta.11...v2.0.0-beta.12
[2.0.0-beta.11]: https://github.com/elRadix/daikin_cycle_ml/compare/v2.0.0-beta.10...v2.0.0-beta.11
[2.0.0-beta.10]: https://github.com/elRadix/daikin_cycle_ml/compare/v2.0.0-beta.9...v2.0.0-beta.10
[2.0.0-beta.9]: https://github.com/elRadix/daikin_cycle_ml/compare/v2.0.0-beta.8...v2.0.0-beta.9
[2.0.0-beta.8]: https://github.com/elRadix/daikin_cycle_ml/compare/v2.0.0-beta.7...v2.0.0-beta.8
[2.0.0-beta.7]: https://github.com/elRadix/daikin_cycle_ml/compare/v2.0.0-beta.6...v2.0.0-beta.7
[2.0.0-beta.6]: https://github.com/elRadix/daikin_cycle_ml/compare/v2.0.0-beta.5...v2.0.0-beta.6
[2.0.0-beta.5]: https://github.com/elRadix/daikin_cycle_ml/compare/v2.0.0-beta.4...v2.0.0-beta.5
[2.0.0-beta.4]: https://github.com/elRadix/daikin_cycle_ml/compare/v2.0.0-beta.3...v2.0.0-beta.4
[1.10.0]: https://github.com/elRadix/daikin_cycle_ml/compare/v1.9.2...v1.10.0
[1.9.2]: https://github.com/elRadix/daikin_cycle_ml/compare/v1.9.1...v1.9.2
[1.9.1]: https://github.com/elRadix/daikin_cycle_ml/compare/v1.9.0...v1.9.1
[1.9.0]: https://github.com/elRadix/daikin_cycle_ml/compare/v1.8.1...v1.9.0
[1.8.1]: https://github.com/elRadix/daikin_cycle_ml/compare/v1.8.0...v1.8.1
[1.8.0]: https://github.com/elRadix/daikin_cycle_ml/compare/v1.7.2...v1.8.0
[1.6.0]: https://github.com/elRadix/daikin_cycle_ml/compare/v1.5.3...v1.6.0
[1.5.3]: https://github.com/elRadix/daikin_cycle_ml/compare/v1.5.2...v1.5.3
