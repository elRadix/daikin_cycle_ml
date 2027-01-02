# Changelog · Planner card (native)

## [2.76.0] - Unreleased

### Fixed

- Logbook: a planned hot-water run ends as **Started** or **Not started** instead of **Cancelled**, and every line under
  **Changes in the plan** shows its date and the planned time (#2049).

## [2.75.0] - Unreleased

### Added

- Hot water: under **Automatic** you choose how much reserve you want: **Saver**, **Optimal** or **Plenty**. After a choice, an
  explanation shows for nine seconds (#2043).

## [2.74.10] - Unreleased

### Fixed

- Hot water: **Next run** starts with the Eco run when that comes first, with the temperature it heats to (#2039).
- Hot water: the bars also show a run without a learned temperature. Its bar is dashed and the card says that your own setting counts (#2039).

## [2.74.9] - Unreleased

### Changed

- Hot water: **How this works** says to set **Release a held target after** to 0 in ESPAltherma, so that your temperature stays (#2035).
- Hot water: the bars show the learned temperature of each day, also when it is higher than your own setting. A day that needs more than one tank holds shows the highest temperature that the heat pump reaches by itself (#2035).

### Fixed

- Hot water: no red warning when you send the temperature that the heat pump already has (#2035).

## [2.74.8] - Unreleased

### Fixed

- Hot water: Solar boost says when DCM cannot set the tank temperature, instead of "available" (#2032).
- Hot water: a run that needs more than one tank holds shows your own temperature and why (#2032).
- Hot water: the notice that hot water is off is also shown during a holiday (#2030).

## [2.74.7] - Unreleased

### Added

- Hot water: a notice at the top when hot water is switched off on the heat pump (#2030).

## [2.74.6] - Unreleased

### Changed

- Show accepted nights and the required minimum while room heat storage is learning (#2013).

## [2.74.5] - Unreleased

### Changed

- Hot water: show temporary Automatic tank target ownership, room-comfort timing advice, physical-versus-confirmed-control attribution and prospective adaptive-control qualification separately (#1984).


## [2.74.4] - Unreleased

### Changed

- Control: Solar boost on Automatic says that it waits for a sunny moment while the meters show too little spare solar power (#1982).

## [2.74.3] - Unreleased

### Added

- Savings: yesterday has a lighter, preliminary bar the next morning, and today says that the day is still running. The totals still count final days only (#1970).

## [2.74.2] - Unreleased

### Fixed

- Savings: tank-follow solar estimates are explicitly identified as forecasts, not metered PV, in every supported language (#1967).

## [2.74.1] - Unreleased

### Fixed

- Hot water: the tank target displays a compact solar status, including manual mode, missing effective Automatic permission, pause/stop, or available solar surplus. The displayed uplift follows the same backend gate as the action (#1961).

## [2.74.0] - Unreleased

### Added

- Savings shows the own solar power that made the tank warmer (#1964).

## [2.73.0] - Unreleased

### Added

- Hot water, **Tank target**: choose **Automatic** to let DCM set the temperature that each run needs. Bars show the
  temperature per run of the coming week (#1957).
- With solar power to spare, the card shows how much warmer DCM heats the next run (#1957).
- A temperature that you choose stays: DCM sets it again when the unit goes back to its own curve (#1957).

### Changed

- **Tank target** is on the first screen of Hot water, no longer under **Details** (#1957).

## [2.72.0] - Unreleased

### Added

- Room start/stop, **More info**: with **Room warm at that time** the card shows when the room was warm the last time (#1952).

## [2.71.1] - Unreleased

### Fixed

- Older language requests cannot hide current Planner Settings; unsaved native profile edits and focus are preserved when the same user changes language (#1929, #1930).
- A brief Home Assistant disconnect no longer discards the same user's unsaved settings; a different account or installation still clears the draft (#1937).
- Save responds to the first mouse click or touch tap after editing a field, while validation and duplicate-write protection remain active (#1939).

## [2.71.0] - Unreleased

### Added

- Room start/stop: the option **Room warm at that time** under the lower target at night. The card says when DCM starts to
  warm up (#1923).

## [2.70.0] - Unreleased

### Added

- Savings: **You could have saved** shows what each function that is off, or only advises, could have done in the last
  30 days (#1921).
- Savings: the extra own solar power of hot-water runs that DCM moved (#1921).

## [2.69.0] - Unreleased

### Added

- Savings: says up to which day it counts, and how much of the saving comes from a cooler home (#1918).

## [2.68.1] - Unreleased

### Fixed

- Explain the distinction between the global planning cap and unsupported per-function peak limits. Stop and wait for
  independent restoration before editing these fields; save in Advice without claiming physical enforcement (#1915, #1916).

## [2.68.0] - Unreleased

### Changed

- Settings of a function on Automatic or Ask: temperatures, times, margins and other ordinary values can be changed and saved
  while it runs. The permission and the P1/P2 reserve stay. The page says what still needs a stop first (#1915).

## [2.67.0] - Unreleased

### Added

- Settings, Room start/stop: **Several targets a day**, up to four times with their own target (#1912).
- Control, Room: what several targets a day save or cost extra, against one target all day (#1912).
- Settings, Room start/stop: **Follow DCM's day plan**. The row in Control says what is planned now and until when (#1912).
- EMHASS tab, connection: shows whether DCM uses the prices and solar of EMHASS (#1912).

### Fixed

- Planner: keep keyboard-focused native profile fields visible above sticky Save/status controls on narrow screens.
- Back buttons include the visible details or settings caption in their accessible name.
- Quiet Hours keeps the owned return-to-prior-selector action safe when room or weather data become unavailable; ordinary notifications respect the delivery-time quiet policy.
- Planner Settings: preserve incomplete schedule edits, cursor position and unsaved-change warnings when profiles are refreshed.
- Planner: use readable warning, health and guide colors in light and dark themes.
- Planner settings: invalid or incomplete time entries stay visible and prevent accidental partial schedule saves; valid shorthand still works (#1912).
- EMHASS: reject oversized shared-compressor plans for native control; retain independent tariff sources, calculate spare solar from supported intervals, and withdraw conflicting or stale energy data instead of treating it as current (#1910, #1912).
- Control: do not show a day plan with a too-short final heating window, unsafe cold-weather rest or outdated provider inputs. Comfort Trim uses its own fixed target or an authorized current Room target (#1912).
- Room target comparisons withhold unsupported estimates, ensure feasible thermal convergence and show near-zero energy changes neutrally even with different costs (#1912).
- Event, logbook and defrost details consistently use 24-hour time (#1912).
- Improved mobile spacing and contrast, and refresh settings in the chosen Home Assistant language (#1911).
- Control: the current DCM room-plan label disappears as soon as its block ends, even without a new Home Assistant state (#1912).

### Changed

- Times always show and take 24 hours, also in English. You can type `1700` or `6` (#1912).

## [2.66.0] - Unreleased

### Added

- Control: Room start/stop says when it is too cold outside for the night target, and that the day target counts (#1906).

### Fixed

- Savings: the headline adds up the functions in the list, and says which part counts in the split with the whole heat pump (#1911).
- Settings: Cancel restores the saved checkbox values, and reopening an unconfirmed save checks the value without sending it again (#1911).

## [2.65.0] - Unreleased

### Added

- Hot water: **Extra hot water** now starts one extra run, Eco or Comfort, also when Smart hot water moves your runs. DCM puts your
  Onecta schedule back afterwards (#1903).

### Fixed

- Hot water: the best time shows when the run ends, not when the water is needed, and no longer ends in "GMT+1" (#1903).

## [2.64.10] - Unreleased

### Changed

- Hot water: **Your week** with the Onecta schedule is on the first screen, below the button **Extra hot water**. It was under Details (#1898).
- Hot water: the button **Extra hot water** is blue, like the other main buttons of the card (#1898).

## [2.64.9] - Unreleased

### Added

- EMHASS tab: says what the plan means for the rooms now, a rest or heating, and from which room temperature that counts (#1893).
- Hot water, best time: says when EMHASS chose the hour (#1893).
- EMHASS tab, connection: shows whether the rooms follow the plan and whether fewer starts is on (#1893).

### Changed

- Control, old automations: only the automations you linked. The list of blueprint versions, updates and previews is gone:
  the built-in functions have none of these (#1893).

## [2.64.8] - Unreleased

### Changed

- Savings: the chart shows what DCM saved, stacked per function: per day for a week or month, per month for a year. A loss stands below the zero line. It showed the electricity cost per month (#1889).
- Savings: the figures behind the chart are in a list, so a phone or screen reader has them too (#1889).

## [2.64.7] - Unreleased

### Changed

- Savings: three lines that add up: by the DCM functions, outside the DCM functions and the whole heat pump. Reports shows the same three (#1887).
- Savings, Year: the saving and the list per function cover the whole comparison; it showed the whole heat pump only (#1887).

## [2.64.6] - Unreleased

### Changed

- Savings: "What DCM saves" always shows the saved kWh of all functions together, with the amount. It said "No clear difference yet" until the difference was large (#1885).
- Savings, "Per function": each function has an amount as well: the ledger's, or kWh × the average price you paid. The short line names every function, and a missing amount leaves no loose dash (#1885).

### Fixed

- Today warns when the tank is almost empty, with the time of the next run (#1885).
- Hot water: the text at a blocked "Extra hot water" button says which setting it needs and where to start a run now (#1885).

## [2.64.5] - Unreleased

### Changed

- Savings, "Per function": the built-in functions are in the list. A function and its older blueprint are one row (#1883).

## [2.64.4] - Unreleased

### Fixed

- Settings, "Rules and numbers": internal data for the price choice is no longer listed (#1881).
- Settings: no "default null" for a setting without a default (#1881).

## [2.64.3] - Unreleased

### Fixed

- *Savings*: the electricity counts every finished day. When the cost of some days is unknown, the card says how many
  days the amount covers instead of showing their kWh as the whole period (#1855).
- Bind settings and diagnostics to the selected DCM installation; do not guess when device membership is ambiguous.

## [2.64.2] - Unreleased

### Fixed

- *Control*, P1/P2 as reserve: the button has the same look as the other buttons (#1851).

## [2.64.1] - Unreleased

### Fixed

- *Today*, cost and use: the last measured cost shows its own date instead of *Yesterday* (#1849).
- *Settings*, Connections: lists the connections your functions use instead of *Readings only* (#1849).
- *Savings*: without cheaper hours to compare with, for example with a fixed price, the card shows the comparison in kWh (#1849).

## [2.64.0] - Unreleased

### Added

- *Today* and *Control* show a plan you approved before its start: *Approved · starts by itself at about 12:55* (#1847).

## [2.63.0] - Unreleased

### Added

- *Today*: every suggestion, and the plan behind a request for your answer, says when it expires and how long that still
  is, for example *expires at 16:00 (1 h 20 min left)*. A hot-water suggestion expires at its start (#1845).
- *Waiting for your answer*: a clear line with until when you can answer and a running timer. For a plan that is as long
  as the plan is still useful, instead of always 30 minutes (#1845).

## [2.62.1] - Unreleased

### Fixed

- *Logbook*: changes in the plan, for which DCM sends nothing, are together behind one line instead of between the real
  actions. The same advice on one day is one line, for example *9×*, with the times inside (#1828).
- *Hot water*: the **Extra hot water** button has its text in the middle, and the word *Proposal* no longer covers the
  proposed run in the week (#1828).
- *Today*: the line *Nothing is waiting for your answer* is gone; a request still shows at the top (#1828).
- *Today*: a moment that already started says **Now** instead of a time in the past (#1828).

## [2.62.0] - Unreleased

### Changed

- New, simpler look for every tab: one clear answer first, details behind a line or on their own page. *Today* and *Plan*
  are one page with a **Today / Tomorrow** switch; the hour picker, weather, cost and data are under **Details**.
  `default_tab: plan` still works and opens that page (#1828).
- *Hot water* starts with how much there is, the next run and the week. *Savings* starts with the measured cost, with bars
  per month. *Logbook* has one line per change or advice, by day. *Control* groups what DCM regulates, where it only
  advises, and the rest; every function has its own page (#1828).
- The header is the same as on the other native cards: icon, card name, *Daikin Cycle ML · model*, state and settings
  (#1828).
- *Settings* is grouped in lines that open. The tour starts again from **Settings → Help** (#1828).

### Added

- **Undo** at the last change in *Logbook*, and **Pause DCM** in *Control*. DCM puts the original setting back
  and the function waits: hot water 12 hours, the others 4 hours. **Let DCM continue** ends the wait (#1828).

### Fixed

- The logbook no longer puts an unknown function name or status from the backend in the page (#1828).

## [2.61.7] - Unreleased

- *Today* → Planner health: an unchanged local temperature helper stays available without waiting for a periodic report. A valid but older live reading is not recently confirmed, rather than a definite sensor fault. Missing, invalid and mismatched values remain distinct. The safety and steady-demand checks are unchanged (#1712).

## [2.61.6] - Unreleased

### Added

- Settings of *Room start/stop* and the mild-weather guard: allow or stop **P1/P2 as reserve**, and see when it is in
  use. *Log* shows when another connection took over and when DCM went back (#1823).

## [2.61.5] - Unreleased

### Fixed

- *Control* knows the state "set to automatic, but blocked" (#1822).


## [2.61.4] - Unreleased

- *Control*: Smart hot water and Solar boost say it when they wait because the heat pump and the house together could
  go over your power limit. Before, no reason was shown (#1818).

## [2.61.3] - Unreleased

- *Today* → health check: the room temperature and its target stay "Available" until the next plan is due, instead of
  turning "Stale" after three minutes; a sensor that is unavailable now shows "Missing" at once (#1815).
- *Hot water*: the label and the closing text follow Smart hot water (Ask, Automatic) instead of always "Advice only" (#1816).

## [2.61.2] - Unreleased

- Planner keeps manual tank-target and settings drafts scoped to the current account and entry, aligns the weekly hot-water schedule and forecast with the home civil timezone, rejects partial weekday edits and conflicting EMHASS entry mappings (#1767, #1768, #1770, #1772, #1774, #1777).
- Isolate Ask answers by exact ticket and user/entry; display valid native Extra hot water return and recovery states (#1761, #1762).
- Today and Savings withhold unsupported proposals and modeled savings when the required input coverage has expired, consistent with Plan (#1748).
- Today price bars use actual civil-day timestamps, including 30-minute daylight-saving transitions (#1750).

## [2.61.1] - Unreleased

- *Hot water*: a day with only small uses, such as washbasins, shows the number of possible small uses instead of "No draw observed" (#1735).

## [2.61.0] - Unreleased

- Show learned reversal/icing evidence, measured event energy and recovery, validation status and advisory timing review where available without adding entities (#1523).

## [2.60.0] - Unreleased

- Learn a source-specific cylinder cooling reference from genuine quiet tank reports; show comparable temperature-band coverage, repeated faster cooling and optional health alerts without changing the hot-water schedule or control authority (#1730).

## [2.59.1] - Unreleased

- Today displays the actual verified active tariff with its real expiry separately from the hourly Planner chart (#1726).
- Explain fixed-price Cheap Hours preheat and waiting before opposite Comfort Trim advice without changing control authority (#1725).

## [2.59.0] - Unreleased

- Planner health: source coverage, missing or stale data and measured learning progress in a compact, localized overview (#672, #1521).
- Keep installation-scoped Settings reachable before the first usable plan; explain missing data rather than promising a fixed completion time (#1717).
- Make requested and effective native modes, blockers and next steps explicit; a disabled function no longer appears as Unknown merely because a different function is active (#1718).
- Distinguish provisional steady heat demand from a qualified house plan; show independently evidenced forecast outcomes and selected-hour decision context (#1520, #1524).
- Show start and end of the selected interval, and expire stale snapshots and unsupported choices automatically even on a quiet HA stream (#1720, #1721).
- Add read-only Battery tonight advice and a frozen nightly PV/load forecast receipt with later independently metered scoring. Require qualified grid/PV/heat/battery evidence; do not model dispatch or monthly peak-charge savings (#1294, #1522).
- Show Zonneplan One source candidates for the selected installation and accept verified modern hourly/quarter-hour retail quotes; external battery/EV/inverter ownership is preserved (#1719, #1722).

## [2.58.10] - Unreleased

- Show historical dynamic-tariff hours when the provider quote independently matches the planned slot. Historical bars are faded and explicitly display-only; unverified historical prices remain unavailable (#1712).
- Align the Today and Savings estimate-availability explanation; a missing estimate is not a zero saving (#1712).
- Show reviewed controller connections in Advice without granting write authority. Display automatically selected import/export sources and distinguish a detected but unconfigured weather source (#1712).
- Explain why the house forecast cannot yet show COP, heat, electricity or cost without learned capacity. Show the previous genuinely observed hot-water heating interval with its date when today has none; historical activity does not become today's measured run (#1712).
- Localize the per-function savings heading in Dutch and Italian (#1712).

## [2.58.9] - Unreleased

- Today shows validated live room/target values even before heat-storage learning completes; the reason for unavailable estimates is visible above the collapsed details (#1707).
- Align Onecta curve-offset pairing guidance with independent feedback requirements; an absolute leaving-water setpoint is not proof (#1707).

## [2.58.8] - Unreleased

- Native Extra hot-water requests show waiting for readback, running, automatic return, recovery, cancellation and profile-change expiry; no blueprint or EMHASS needed (#1703).

## [2.58.7] - Unreleased

- Clearly distinguish retrospective forecast scoring from prospective evidence; show recorded next-day forecasts, pending/mature and missing evidence separately (#1704).
- Explain when a native extra-hot-water request is preview-only, without suggesting a blueprint is required (#1703).

## [2.58.6] - Unreleased

- Hot-water forecast quality separates historical selected-policy metrics from the current model comparison (#1519).

## [2.58.5] - Unreleased

### Fixed

- Each function says in plain words why it waits. "protected or stale" is gone; a run that has just
  started says that DCM looks again after 15 minutes of steady running (#1675).

## [2.58.4] - Unreleased

### Added

- Comfort trim over P1/P2: the card says how your heat pump can show once that it acts on a
  P1/P2 offset, so P1/P2 can work on its own (#1462).

## [2.58.3] - Unreleased

### Changed

- Settings of Room start / stop and Comfort trim: choose the main room target or
  an own target. The form shows the target that counts now, where it comes from
  and where you set it (#1662).

### Fixed

- The card could stay away with *Custom element doesn't exist* when one of its
  files was the last to load, for example just after an update (#1660).

## [2.58.2] - Unreleased

### Added

- Adapter priority has **Automatic** as its first choice: DCM uses the best controller
  for that function. An order you chose yourself stays (#1653).

### Changed

- The hint for a solar forecast that cannot be used says that one forecast per roof
  face is fine too (#1655).
- Comfort trim that the heat pump itself confirms has no **Verify local recovery**
  button: DCM puts your own offset back by itself (#1653).

## [2.58.1] - Unreleased

### Added

- Room start/stop, More info: when the room is warm again after the night, and an
  estimate of the electricity that the lower night target saves (#1642).

### Fixed

- A function that waits, for example for the hot-water reserve, keeps its own mode.
  Before, the card showed Advise while the function was still in charge (#1642).

## [2.58.0] - Unreleased

### Added

- Room start/stop has a night target in its settings: a switch, the night target
  and two times. The Planner row says whether it is day, whether the night target
  waits until heating is off, or that the night target counts (#1642).

## [2.57.2] - Unreleased

### Fixed

- Hot-water week: when Daikin refuses a change, the card says that your schedule
  is as it was, instead of "not yet". It also says when a day has no room for
  more switching times (#1626).

## [2.57.1] - Unreleased

### Fixed

- Hot water tab, tank target: the card says "Confirmed by the unit" as soon as
  the unit reports it. Before, a target that lasted a few minutes stayed "not
  confirmed" (#1623).
- When the unit goes back to its own curve afterwards, the card says when, and
  names the ESPAltherma setting that can end a temperature (#1623).

## [2.57.0] - Unreleased

### Added

- Hot water tab: a week planner with the runs of every weekday. It proposes an
  extra run only when the same weekday ran short again and again, and proposes
  to remove a run that was not needed. Every day is a timeline with the runs,
  the usual use of hot water and the proposal. Tap a day to add, move or
  remove a run, on more days at once if wanted, and choose Comfort or Eco with
  the temperature of each as set on the heat pump. The card says when Daikin
  shows the change (#1619).

## [2.56.0] - Unreleased

### Added

- A link in a phone or Telegram message opens this card on the tab that the
  message is about: a question under Today, a plan under Plan or Hot water, the
  rest in the Logbook (#1617).

### Changed

- Logbook: an advice says what it proposes, with the measured, wanted and
  proposed temperatures. It says whether the advice is new, the same as before
  (and since when) or different (and what it was). It also says that nothing
  was changed (#1617).
- Logbook: another time or temperature for the same proposal is a different
  advice, with the previous value (#1617).

## [2.55.0] - Unreleased

### Added

- Hot water tab: the graph with the best time also shows the measured runs of
  today, next to the expected bars on one time axis, from your energy meters: what the solar panels made, and the share of
  the run from own solar, the battery and the grid (#1616).
  When an energy meter gave no readings during a run, the source is shown as not
  known. A bar is the total of one run; the division over the sources is an
  estimate (#1616).

## [2.54.0] - Unreleased

### Added

- Hot water tab: the tank target, who decides it, and buttons to set another
  temperature or go back to the unit's own curve. The card shows when the unit
  has confirmed the change (#1614).

### Fixed

- Hot water tab: when a day needs more than one full tank, the text advises an
  extra run and no longer names a temperature that cannot exist (#1614).

## [2.53.0] - Unreleased

### Added

- Control tab: a function that you paused with the button in a message says until
  when, with a button to let DCM continue now. The Logbook shows both answers (#1613).

## [2.52.0] - Unreleased

### Fixed

- Hot water tab: when the tank is almost empty, the comparison says that the run
  stays at your own time and why. The Today tab shows that time too (#1610).

### Added

- Hot water tab: says when a run may wait although the tank is almost empty,
  because your learned pattern expects no use before the later run is done (#1612).

## [2.51.0] - Unreleased

### Added

- Control tab: Room control says why the heating stays on while the room is warm,
  and from which temperature it does stop. More info shows how long the room takes
  to cool and to warm up (#1606).

## [2.50.0] - Unreleased

### Added

- Today tab: requests that wait for your answer are at the top, with the change,
  a timer that counts down and the buttons Approve and Decline. A request is
  valid for 30 minutes and leaves the list after your answer. Only an
  administrator can answer (#1604).
- Logbook tab: every request is one line that ends as approved, declined,
  expired or replaced, also with messages off (#1604).

## [2.49.1] - Unreleased

### Added

- Polish: all texts of this card are now available in Polish (#1466).

## [2.49.0] - Unreleased

### Added

- Logbook tab: every change by a function is one line: what changed, through
  which controller, who confirmed it and after how many seconds. This works
  with messages off too (#1584).
- Logbook tab: each action shows its own measurements, such as room, outdoor
  temperature and time off, tank and new time, or spare solar power (#1584).
- Settings tab: a Messages section with on/off, destination, which messages,
  language, quiet hours and a test message (#1584).
- Hot water tab: draws show the size that the next reheat measured. A draw that
  is not measured yet has a ± and an explanation (#1585).

## [2.48.1] - Unreleased

### Added

- Smart hot water says that Daikin locks the hot-water schedule, for example
  while the indoor unit is in installer mode (#1581).

## [2.48.0] - Unreleased

### Added

- Hot water tab: the best time for the next hot-water run. One bar per start
  time shows own solar and grid power, and a table puts the usual time next to
  the best time. When the usual time is best, the card says why (#1581).

### Changed

- Clearer messages about a tank temperature through ESPAltherma, and when Onecta cannot confirm a changed schedule and while the
  latest schedule is fetched (#1581).

## [2.47.0] - Unreleased

### Added

- Control tab: a soft background shows the mode of each function: green for
  Automatic, amber for Ask, blue for Advice, grey for off (#1578).
- Control tab: a small settings icon per function instead of a wide button. The
  setup guide is in the Settings tab only (#1578).

### Fixed

- Control tab: Comfort trim shows its connection and More info like the other
  functions, and a function held on advice says why (#1578).

### Changed

- Texts speak of functions instead of blueprints where DCM itself is meant (#1578).

## [2.46.0] - Unreleased

### Added

- A Settings button in the header, like the other cards. Press it again to go back (#1576).

### Changed

- Function settings: every field, choice and result has a plain name in all five languages.
  Functions have the same names as in the Control tab (#1576).
- The Control tab names the true reason: no sensor reports the Onecta schedule back, or
  another DCM function is in control (#1576).

### Fixed

- Hot water: a full tank shows "Enough for now" and from when it may run short. The reheat
  is suggested after that use, and "Find the best time" gives the same plan (#1576).
- A measured hot-water run is one block, not several moments (#1576).
- Savings: pre-heating only counts when it is in the plan (#1576).
- Connection details in the function settings are on separate lines (#1576).

## [2.45.0] - Unreleased

### Changed

- Control tab: each function shows whether its last command was only sent or confirmed by the
  heat pump, by whom and after how many seconds (#1561).
- A function your model cannot use shows "Not available" and why (#1561).

## [2.44.0] - Unreleased

### Changed

- Control tab: the functions come first, each with its state and next step. Setup notes
  and technical details open with "More info" (#1559).
- Function settings: "Back to Control" stays at the top. Save, Refresh and the last
  result stay at the bottom. Connection details are folded below the settings (#1559).
- The same mode has the same name everywhere: Automatic. The header says "DCM automatic" (#1559).
- Texts speak of DCM functions instead of blueprints. Older automations
  are in one folded line at the bottom (#1559).

### Fixed

- A function names the step to take when its controller is not connected yet, and says when the
  heat pump sets the tank temperature from the weather (#1561).
- Save, Refresh, Undo and Stop always say what happened, next to the button (#1559).
- A failed save, a refresh or a lost connection no longer removes what you typed (#1559).
- The page no longer jumps or folds sections shut after saving (#1559).

## [2.43.3] - Unreleased

### Fixed

- Each control function says "No connection chosen yet" instead of "No adapter
  selected", and "Chosen: Ask · Now: Advise" instead of "Requested / Effective" (#1559).
- Internal codes such as `device_mismatch` appear only when "Show more info by
  default" is on. The line above them already explains the next step (#1559).

## [2.43.2] - Unreleased

### Fixed

- The estimates on the Plan tab show electricity first, with the heat next to it. They showed heat only, without saying so (#1555).
- The times a hot-water program switches off are no longer listed as hot water (#1555).
- The advice about an early reheat says "before" the draw instead of "after" (#1555).
- A known current price without hourly prices has its own message instead of "no import price" (#1555).
- Small negative energy no longer shows as "-0.0 kWh", and long entity names wrap on the Settings tab (#1555).

## [2.43.1] - Unreleased

### Fixed

- Planner Tomorrow identifies saved outdoor forecasts in hourly details when the live weather feed is unavailable (#1495).
- Hide measured Planner tariff amounts when their cost sensor explicitly reports a different currency (#1494).
- Tomorrow shows the integration's hourly outdoor forecast even when the browser cannot subscribe to the weather entity (#1495).
- Show measured period totals and partial coverage even when yesterday or the lifetime total is unknown (#1491).
- Refresh Planner times when Home Assistant changes its time zone without updating any entities (#1492).

## [2.43.0] - Unreleased

### Fixed

- Keep the Today and Tomorrow timelines anchored to local midnight on half-hour daylight-saving days and mark the remaining interval when it cannot supply a full hourly estimate.

### Changed

- Show the next check and relevant adapter requirements for all nine profiles in five languages. The overview keeps unconfirmed returns visible when another profile is open (#1474).
- Native preferences 1.6.0 shows the original value, request, device confirmation and expected return for pending equipment changes. Choose Quiet Hours independently from mild-weather protection on supported P1/P2 split hybrids (#1474).

## [2.42.0] - Unreleased

### Changed

- Lead with the Comfort Trim mode and next step when feedback is missing. Identify multiple possible sensors separately and explain Onecta offset verification (#1474).
- Show the selected device report age in the administrator view and support preview. An unavailable report leaves the age unknown (#1474).

- Comfort Trim distinguishes unverified sources, unsupported preferences and missing targets in all five languages (#1474).
- A control overview separates monitoring, advice, active control, observed heating days and recovery. Function settings show connections and imported settings for review (#1474).
- Preview and copy a short support summary locally in Settings. It contains only recognized codes and bounded measurements (#1474).
- Remember the technical details preference locally, retain keyboard focus and keep return warnings and authorized stop actions visible during profile review (#1474).
- Explain EMHASS export-only status and distinguish a current power request from a confirmed device action (#1474).
- Native preferences 1.5.0 shows relevant heating, room, tank, quiet and curve connections for the selected function. Heating boosts cannot select an ESPAltherma RAM target (#1474).

## [2.40.2] - Unreleased

### Fixed

- Match Tomorrow’s solar status to the hours shown. Expire stale rolling plans and dynamic quotes even when the stream goes quiet.
- When the Home Assistant browser stream disconnects, show the last EMHASS comparison without a live plan, rate or power request.

- Hot water: while every learned weekday still has low confidence, the needed-temperature tile shows "still learning" instead of a capacity verdict from single days (#1480).

## [2.40.1] - Unreleased

### Fixed

- The 24-hour view shows solar forecast coverage for the selected window, including tomorrow after sunset (#1472). It also explains when the Energy dashboard's forecast-to-meter links prevent a reliable combined forecast.

## [2.40.0] - Unreleased

### Added

- The Hot water tab shows learning progress, routine changes, expected and detected demand, remaining shower equivalents and the reason for the current plan. Expand Forecast quality to see 7-day and 30-day accuracy and compare estimated weekly savings with metered electricity changes (#1453).

## [2.39.0] - Unreleased

### Added

- Hot water shows the next seven days of reheat estimates, first expected draws and periods left to the Daikin schedule. The live window takes precedence over the forecast (#651).

## [2.38.0] - Unreleased

### Added

- Hot water shows the weekly demand map, draw forecasts, reserve and reheat comparisons. Native Smart Hot Water has a separate Learned strategy for qualified devices. Learned timing can temporarily postpone an eligible Onecta block with verified restoration (#651).

## [2.37.5] - Unreleased

### Added

- Logbook shows structured Native Control and planning notices, approval deadlines, confirmed and unconfirmed readback, and channel delivery status (#1433).

## [2.37.4] - Unreleased

### Fixed

- Make the 24-hour Planner explain which prices and estimates are available,
  without drawing current-only quotes as forecasts or missing prices as zero.
- Show the existing Daikin hot-water schedule across midnight. Start-only
  schedule entries remain markers; no tank settings or control change.

## [2.37.3] - 2026-12-20

### Fixed

- Show the learned limit instead of suggesting a tank temperature above it.

## [2.37.2] - Unreleased

### Added

- German (de) in every tab: Today, Plan, Hot water, Savings, Advice, Control, EMHASS, Settings and the guided tour. German entity names are recognised. (#1416)

## [2.37.1] - Unreleased

- Keep keyboard focus on Refresh after a focused Ask control expires.
- Display the full baseline and actual meter periods, with signed
  restoration shown at its separate time.

## [2.37.0] - Unreleased

- Show verified returns for each reported function, missing incident tests
  and unverified equipment identity. Explain schedule deferrals in all
  four languages. Hide counts after the observation expires.

## [2.36.0] - Unreleased

- Compare room temperature, heat, electricity, gas, solar use and estimated
  cost in the latest matched periods. Equipment times use the installation
  time zone. Show the correct controller for each function.

## [2.35.3] - Unreleased

- Disable expired Ask proposals. If an answer cannot be confirmed, check
  the current status before trying again. Never resend an answer on refresh.

## [2.35.2] - Unreleased

- Keep the effective mode badge on one line on desktop and mobile.

## [2.35.1] - Unreleased

- Keep the header and Control summary aligned with effective modes across
  functions. A pending request for another function no longer implies an
  active Comfort Trim trial.

## [2.35.0] - Unreleased

- Show requested and effective control modes and explain pending readback,
  recovery and ownership conflicts for each function. Show matched meter
  comparisons in the administrator's readiness view.

## [2.34.0] - Unreleased

- Add a rolling 24-hour plan across midnight and daylight saving changes.
  Reserve water and solar windows before discretionary heating. Compare
  defrost-aware alternatives only where forecast and COP evidence qualify.

## [2.33.0] - Unreleased

- Show estimated heating cost, heat pump output, weighted COP, hot water
  demand and comfort limits for remaining modeled slots. Missing estimates
  stay unavailable. Selected hours show the share of comparable heating
  cycles with defrost when the local forecast passes validation.

## [2.32.0] - Unreleased

- Show the paired adapter, last report age at refresh and reported write budget
  in Control. Explain gateway setup, fixed rates, quiet hours and recovery.

## [2.31.0] - Unreleased

- Select Ask for Comfort Trim without importing a blueprint. Approve a
  proposed change and its ordinary return separately in Control.

## [2.30.0] - Unreleased

- Request, authorize and stop automatic control by function on a new installation.
  Show each function’s effective mode separately from Comfort Trim.
- Offer Ask for every function except the learning guard. A pending change
  shows its service call with Approve and Decline.

## [2.29.1] - Unreleased

- Distinguish repeated local times in the EMHASS comparison history, and
  clear expired power feedback without waiting for a refresh (#1331, #1332).

## [2.29.0] - Unreleased

- Request automatic Comfort Trim on a new installation. Track advice days in Control and authorize separately after signed feedback is verified.

## [2.28.0] - Unreleased

- Route heating and hot water recommendations to Control. Skip the legacy inventory on new installations and remove draft creation.

## [2.27.0] - Unreleased

- Show scheduled tank power and the optional EMHASS preheat and hot water
  settings. Use Control to confirm execution and restoration.

## [2.26.0] - Unreleased

- Show live pump watts and the requested direction when EMHASS feedback is
  configured. The Control tab retains approvals and readback (#656, #877).

## [2.25.0] - Unreleased

- Lead with the EMHASS connection, selected mode and upcoming pump power.
  Compare metered use with planned energy over exact pairs and inspect
  household forecasts separately from verified savings. Add connection
  details, recovery guidance and a setup link (#656, #877).

## [2.24.3] - Unreleased

- Show unverified and matched EMHASS previews separately, with optional
  forecast cost comparison for the same household inputs (#656, #877).

## [2.24.2] - Unreleased

- Show changed EMHASS settings separately from connection failures.
- Hide EMHASS in the Planner and editor until configured for this heat pump.
  Keep the tab visible with a broken chain during API outages and distinguish
  a reachable optimizer without a usable plan (#656, #877).

## [2.24.1] - Unreleased

- Keep the EMHASS interval and upcoming-plan tables expanded while readings
  refresh. Plot intervals at their actual times and show zero separately
  from missing data (#1300, #1301).

## [2.24.0] - Unreleased

- Show the connected EMHASS schedule, metered intervals, historical reference
  and independent savings evidence in a dedicated tab (#656, #877).

## [2.23.1] - 2026-12-18

### Fixed

- Planner & Control retries failed blueprint inventory reads on request
  or when Control reopens, keeping successful results (#1025).
- Hour details show measured and forecast tank temperatures separately,
  label solar forecasts and identify saved inputs (#1051). UTC offsets
  distinguish repeated and skipped local hours (#1052).

## [2.23.0] - 2026-12-17

### Added

- Control shows availability and outstanding checks in plain language.
  It highlights linked connections and groups other connections separately.

## [2.22.0] - 2026-12-17

### Changed

- Shared text tabs with Settings in the tab row and keyboard navigation.
- Today puts current operation and the next item first. Plan has a shared
  time axis, local Today/Tomorrow outlook and separate action rows.
- Hot water puts measured tank temperatures next to the daily schedule
  and observed heating. Savings keeps measured costs first; Logbook keeps
  outcome, status and actor separate.
- Control explains native replacements and supports clearer function
  preferences. Existing equipment permissions and migration gates are unchanged.

## [2.21.0] - 2026-12-17

### Added

- A guided first-use tour of the seven Planner tabs. Use the footer to
  reopen it at any time. The tour only explains the card; it does not
  control equipment or change settings (#1006).

## [2.20.0] - 2026-12-17

### Added

- Review per-installation native advice settings under Settings. Control
  shows the target, feedback, room comparison and return conditions.
  Administrators can decline an Ask step, resume a session and verify
  local recovery. Opening the dashboard grants no equipment access (#1233).

## [2.19.0] - 2026-12-17

### Changed

- Control displays automatic device, feedback and ownership checks for
  Comfort Trim. Administrators can approve each Ask change or select Act
  for ongoing adjustments. The first adjustment verifies readback without
  a test write. Failed verification blocks further writes (#1086).

## [2.18.0] - 2026-12-17

### Changed

- All six tabs share one header and selected-installation native control
  status. Control shows readiness, ownership and commissioning help
  without changing existing permissions.
- Hot water shows the Daikin schedule and observed tank heating by
  default. Proposed reheats are separate from the existing schedule.
- Plan, Savings and Logbook distinguish recommendations, priced
  measurements and reported outcomes. Setup links to the commissioning
  guide.

## [2.17.0] - 2026-12-17

### Added

- Today and Plan show the selected Onecta room schedule, its current
  target and the local end of the block. The card explains when heating
  advice is limited by the schedule (#653).

## [2.16.0] - 2026-12-17

### Added

- The Comfort Trim preview shows whether the P1/P2 installation matches
  its first saved copy. Reviewing settings leaves that copy unchanged.

## [2.15.0] - 2026-12-17

### Added

- Administrators can check Comfort Trim settings under Control. The preview
  shows the installed version, saved and default input counts, and reasons
  a preview may be unavailable. No settings or automations change.

## [2.14.1] - 2026-12-15

### Changed

- Open setup and diagnostics inside Planner Settings from its header gear.
  Existing tariff and comfort settings stay in the same place.

### Fixed

- Keep Planner settings read-only until Home Assistant confirms admin access.

## [2.14.0] - 2026-12-15

### Added

- Control brings linked automations, read-only blueprint previews and versions,
  and Home Assistant editor handoffs to the Planner (#1006).

### Changed

- Settings moved to the header gear. Existing card settings and
  `default_tab: settings` still work.

## [2.13.0] - 2026-12-15

### Changed

- Use a shared design across all six Planner tabs, with key results first and details on demand (#983).

## [2.12.7] - 2026-12-15

### Changed

- Show both temperature readings in the tank, with physical labels when verified (#980).

## [2.12.6] - 2026-12-15

### Changed

- Show measured costs first in Savings, with today's estimates and blueprint comparisons below (#977).

## [2.12.5] - 2026-12-15

### Fixed

- Page the advice log by six and filter by blueprint. Replaced advice is hidden by default (#974).

## [2.12.4] - 2026-12-15

### Fixed

- Leave outdoor-temperature history and forecast gaps visible in the timeline (#945).

## [2.12.3] - 2026-12-15

### Fixed

- Show the reheat day and distinguish repeated times after a clock change in
  the Hot Water timeline. Keep immediate advice labeled Now.

## [2.12.2] - 2026-12-15

### Added

- Show a live, read-only warning when ESPAltherma reports that the power cap
  may be blocking heating (#931).

## [2.12.1] - 2026-12-14

### Added

- Show a documented tank layout hint for the recognized ESPAltherma v2 indoor unit (#917).

## [2.12.0] - 2026-12-14

### Added

- Show the primary and second tank readings together when they are from the
  same source. The second probe is display only (#910).

## [2.11.0] - 2026-12-14

### Added

- Request or cancel a one-time extra reheat when Smart Hot Water is
  ready to act. Show the authoritative request state and preserve the
  read-only preview when queueing is unavailable (#894).

## [2.10.1] - 2026-12-14

### Added

- Keep the day’s published tariff chart visible during a supported source outage,
  with gaps, native price intervals, and a clear saved-data label (#901).

## [2.10.0] - 2026-12-14

### Added

- Show when Planner weather, tariff, or solar data uses a saved forecast or
  has missing hours. Show the last validated update and available coverage
  in the Home Assistant timezone; a price never outlives its quote (#901).

## [2.9.0] - 2026-12-14

### Changed

- Identify the detected tariff and its price basis. Label a current-rate-only
  feed, missing tomorrow’s prices and gaps; link to manual tariff settings.
  Keep automatic quotes out of billed history and controls (#882).

## [2.8.0] - 2026-12-14

### Added

- Find the best time for an extra hot-water reheat directly in the card.
  Show the suggested start, ready-by time, target and solar or efficiency
  reason. Preview only until shared equipment ownership is safe (#894, #893).

## [2.7.0] - 2026-12-14

### Fixed

- Keep the Hot Water gauge visible with clearly labeled historical readings.
  Show scheduled reheats independently of advice and explain how draw volumes
  are estimated (#890).

## [2.6.0] - 2026-12-14

### Changed

- Show upcoming actions with a relevant blueprint and Advise setup.
  Clearly separate the forecast from recommendations and explain
  preheat and coast windows without implying a cheaper fixed tariff (#887).

## [2.5.0] - 2026-12-14

### Added

- Show the detected tariff source, current rate, coverage and lowest
  upcoming rate without treating a market quote as the user's bill (#882).

## [2.4.0] - 2026-12-14

### Changed

- Make Today easier to scan on a phone: one decision, compact fixed tariff text,
  and details on demand. Put upcoming recommendations before earlier ones and
  let keyboard users select an hour in the timeline (#880).

## [2.3.0] - 2026-12-14

### Added

- Show a separately labeled heat-delay preview when the native model has a
  trustworthy starting state and a feasible advice schedule for the
  emitter type already in Home Profile (#814).

## [2.2.0] - 2026-12-14

### Added

- Read-only Advice log with recent recommendations, status, expected
  figures and observed scores. Apply and Dismiss remain in Efficiency.
- Show a reported solar boost opportunity separately from measured or
  modelled savings. The estimate is never credited to the ledger (#652).

## [2.1.0] - 2026-12-14

- Hot Water leads with estimated reserve, real DHW heating status when verified,
  the next advised reheat, and a tank timeline that separates observations from
  estimates. The view does not change the unit or schedule.

## [2.0.4] - 2026-12-14

- Show combined hot-water demand and flag when it exceeds the learned
  tank temperature the heat pump can reach (#790).
- Label heating cost comparisons with incomplete price or meter coverage (#775).

## [2.0.3] - 2026-12-14

- Keep Settings tied to the selected heat pump. Device changes discard the old
  draft and ignore late responses; Settings loads once a previously missing
  heat pump becomes available (#763).

## [2.0.2] - 2026-12-13

### Changed

- Hot water tab: with a planned move of the reheat (Smart hot water 1.1.0,
  the default) the tab shows "Reheat moves 11:00 → 13:00 (one run) · heats
  to 50 °C" and the next reheat at the new time and temperature; the extra
  boost when there is no move. EN / NL / FR / IT.

## [2.0.1] - 2026-12-13

### Added

- Hot water tab: the **hot-water schedule** read from Daikin Onecta (the
  active schedule, its name; one bar per weekday with Comfort / Eco / Off,
  today outlined) and **changes by blueprints** in the last 7 days: a blue
  marker on the weekday and time in the schedule and a list (blueprint,
  what it did, old -> new, the reason, "still held" while the value is
  held). Without an Onecta schedule the card says the reheat times are
  learned from the runs.

## [2.0.0] - Unreleased

### Changed (#672, in progress on `beta`)

- New layout: a compact header (title, plan time, a warning when the plan
  is more than an hour old, an *Advice only* badge) and five icon tabs:
  Today, Plan, Hot water, Savings (Settings follows). `default_tab:
  actions` from 1.x still opens the Plan tab.
- Today: the next recommendation first (time, why, modelled saving, what
  it does to the room from the plan's own comfort band), four tiles (room
  with target and plan band, today's modelled saving, the price now, solar
  now with today's peak), a compact price chart with the now line, the
  cheapest and dearest windows still ahead and negative prices below the
  zero line, the upcoming actions, the detailed timeline (folded on a
  phone, open on a wide card; keyboard-operable) and yesterday's measured
  cost against the usual hours as two bars on one scale.
- The card redraws when `heat_cost_total` changes (the cost lines could
  stay a day behind).
- Reasons for pre-heat and coast quote the plan's band (`plan_preheat_k`,
  `plan_coast_k`, Configure → Energy) instead of fixed 1 °C / 0.5 °C.
- Stylesheet in its own part (`dcm-planner-styles.js`); layout by the
  card's own width, from 320 px; 44 px touch targets.
- Plan: every action as a card in time order with its kind and time, a
  *modelled* or *past* badge, the reason, the modelled saving (red when it
  costs money), the effect on the room, and a fold-out with price, outside
  temperature, sun, the usual time and the basis; the cheap / dear windows
  and the plan's notes above the list.
- Hot water: the modelled tank temperature after now as a dashed line next
  to the measured one; a *Safety* section with the legionella and comfort
  notes, read-only (the card never writes a setpoint).
- Savings: week / month / year switch over the measured cost (cost, kWh,
  price paid), measured against the usual hours as two bars with the
  difference, how many days were compared; today's modelled chances
  (pre-heat and coast, hot water moves) kept apart from the measured
  cost; the per-blueprint ledger below.
- New part `dcm-planner-views.js` (Plan and Savings).
- Settings: the planner's own settings in groups (comfort or savings,
  electricity price, solar and battery, grid peak, hot water, sensors) with
  the labels, help and ranges of Configure in the card's language. Comfort
  profiles (Maximum comfort, Balanced, Maximum savings, Custom) set only the
  plan's pre-heat and coast limits and show the room band now and after
  saving. Changes stay a draft until Save (one save at a time, a failed save
  keeps the draft); Cancel drops it, Reset to defaults only fills the form.
  Administrators save through `set_card_settings`; other users see the
  values in use, read-only. The capacity limit is information only, the
  hot-water setpoint and legionella stay read-only. New part
  `dcm-planner-settings.js`.
- README: the five tabs, the comfort profiles, the band in "Where the
  numbers come from"; new screenshots under the same filenames (Today on a
  phone, Today wide and dark in Dutch, Plan).
- Settings, after review: Save holds the form until the reloaded
  integration reports the saved values (no fixed 4 s wait, no second save
  in between); every changed field is checked (number, range, step, an
  existing entity of the right kind) and a wrong value is named under its
  field instead of being skipped; pre-heat and coast are sliders that move
  the band preview live; the empty weather and room fields show "—" (only
  the energy inputs are found automatically).
- One `get_card_setup` request for the Settings tab and the button under
  the card, which is now **⚙ Checks and diagnostics** and links to the
  Settings tab instead of a second settings form.
- Hot water: the "learning your weekly pattern" note sits under Weekly
  pattern again, not under Safety.
- `tabs.gif`: all five tabs (`tools/render_card_gifs.py`, states from the
  integration fixture).

## [1.4.0] - 2026-12-13

### Added

- Today: what the heat pump's electricity cost on the last finished day
  (#643), hour by hour at the price you pay: kWh, cost, price per kWh and
  per kWh of heat, what the same kWh would have cost at its usual hours
  (saved or more than usual), the share bought in the cheapest quarter of
  the hours, and this month's total. From `heat_cost_total` (attribute
  `tariff`). EN / NL / FR / IT.

## [1.3.0] - 2026-12-13

### Added

- A green badge next to the savings badge in the header bar (#641): for
  example *☀ 42 % green this month*, the heat pump's electricity that came
  from your own solar (directly or through the battery). Shown when the
  `solar` sensor has a value. Tap it for the sensor; the Reports card's
  **Solar** tab has the details. EN / NL / FR / IT.
- Plan: the **Solar boost** window (#641) as an action (*Solar boost
  12:40–16:00*, with the kWh and the 1 K it stores), and the spare solar
  per hour inside the solar lane (green). It can be the next action.

## [1.2.0] - 2026-12-12

### Added

- **Hot water** tab (#652 phase 3), shown when a hot-water tank reports
  (#651): tiles for the tank now (with the setpoint and where it comes
  from: ESPAltherma, Onecta or seen in the runs), hot water drawn today
  (draws, litres at 40 °C), standing loss (K/h, kWh a day) and the tank
  temperature your largest draw needs. Below them the setpoint advice
  (lower, raise or fits, with the saving a week and a month), the next
  boost of the Smart hot water plan against the usual reheat (#642) or why
  none is planned, the next reheat and its target (the setpoint), today's tank curve with the draws marked, today's draws,
  the weekly pattern as a heat map (weekday x half hour, darker = more
  often, kWh per day) and the disinfection check (60 °C within 8 days).
  EN / NL / FR / IT, dark mode, four tiles in a row on a wide card.
- `default_tab: water`.

## [1.1.0] - 2026-12-12

### Added

- A savings badge next to *Controlled by* in the header bar (#639): for
  example *📉 −8 % energy this month · COP +0.3*, against your own
  frozen baseline at the same weather. Shown only when the month (or else
  the season) is measured with medium or high confidence; orange when the
  heat pump used more. Tap it for the `savings` sensor; the Reports card's
  Savings tab has the details. EN / NL / FR / IT.
- **Re-scan** in the Setup tab (#658, administrators): searches the
  energy inputs again (Energy dashboard, price integrations, solar
  forecast, tank) and shows what it finds, for example right after you
  added a price to the Energy dashboard. EN / NL / FR / IT.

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
