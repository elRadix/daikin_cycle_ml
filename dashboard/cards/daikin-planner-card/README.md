# Planner & Control — native card

One card with one simple look per tab. The first look answers what your heat
pump does now, what comes next and whether you have to do something. Details
wait behind a line that you can open.

| Tab | What you see first | One press further |
|---|---|---|
| **Today** | What the heat pump does now, the day from 0 to 24 h with sun and runs, and the coming moments. **Tomorrow** switches the day. | **Details: weather, cost and use** with the weather, the cost, the reasons, the hour picker and the data in use. |
| **Hot water** | How much hot water there is, when the next run starts, the tank target, what the last run used and your week with the Onecta schedule. | **Details: use and tank** with the use of today, the best time and what DCM has learned. |
| **Savings** | The measured cost of this week, month or year, and what DCM saved: by its functions, outside them and for the whole heat pump. The chart stacks the saved kWh per function, per day or month. | The cost per function and how it was measured. |
| **Logbook** | One line per change or advice, newest first. | Who confirmed it and why. **Undo** puts the last change back. |
| **Control** | What DCM regulates and where it only advises. | One page per function with its mode, settings and connection. |

## When the room plan is empty

In **Today**, a count such as **2/3** means that two distinct local nights
passed the cooling checks in the last 60 days. Three nights are the minimum
for estimating heat storage. The planner also needs a valid heat-loss fit,
room measurement, target, capacity and forecast. Let the compressor stop
naturally. There is no need to force a night setback.

If Recorder history is missing, any previous count in diagnostics stays
separate. The optional 180-day, 365-day and five-minute comparisons never
grant permission to start or stop heating. Check **Control** for the current
mode and any hot-water overlap before interpreting a missing room plan.

## Controls

The button with the sliders opens **Settings**. The coloured label next to the title says who
controls the heat pump.

**Pause DCM** in *Control*, and **Undo** in the
*Logbook*, put back what DCM changed. The function then waits (4 hours, hot water 12 hours)
and continues by itself, or earlier when you press **Let DCM continue**.
An administrator can press these buttons; other users see the state only.

Use the built-in plan to see what the heat pump did and what to do next.
You can start without EMHASS and leave equipment control off.

## First use: check what the Planner knows

- Open **Today → Details → Data and sources → Planner health** to see which sources are available,
  incomplete, stale or still learning. Expand the overview to see each real source
  and covered period when available; missing data is not zero.
  A registered local `input_number` with a valid temperature unit and value is
  a setting, not a sensor requiring periodic reports. For live room and target
  entities, *Not recently confirmed* means that the last reported temperature
  matches the plan but no recent own report proves freshness; no other entity's
  heartbeat refreshes it. Missing, invalid and mismatching readings are separate.
  This display does not grant control or qualify a live steady-demand estimate.
- **Settings** remains available for a registered installation while the
  first plan is still being prepared. Connect only the inputs that matter
  to your installation; PV and EMHASS are optional.
  For Zonneplan One, follow [the step-by-step integration guide](../../../docs/ZONNEPLAN_INTEGRATION.md)
  to select your contract, understand quarter-hour versus Planner hourly
  rates, and check detected PV, battery, EV and gas inputs.
- A continuously running heat pump may not provide enough natural cooldown
  observations to learn heat storage. A provisional steady heat-demand
  estimate is shown only when the measured heat-loss model and forecast
  qualify. Without qualified electricity or tariff evidence those values
  remain unknown. This is not a storage model, a comfort guarantee or a
  schedule that can be executed. Never stop the heat pump to train it.
- In **Control**, compare the requested and effective mode per function,
  and read the blocking conditions. Advice is read-only, Ask requires
  approval and automatic control remains subject to its own safety gates.
- In **Today → Details → Hour by hour**, select a time slot to inspect the available decision evidence.
  Forecast validation separates issued predictions from later observations;
  an estimated cost difference is not a measured saving.
- **Battery tonight** is a read-only comparison. Configure the bank's
  reserve and charge efficiency explicitly. A qualified comparison uses
  complete meter history, fresh capacity/SoC, tariffs, forecast PV and the
  planned space-heating and hot-water loads on the same intervals. Historic
  household load includes EV energy, but this is not a future EV schedule
  or a battery-discharge optimizer. Missing required evidence is explained
  rather than guessed. DCM never sends a battery command from this section.
  Any displayed energy-price difference is modeled; an hourly limit is not
  a prediction of the monthly quarter-hour demand charge.

In **Control → Control readiness**, check the adapter and the verified
returns for each reported function. Reviewed connections can be visible in
Advice even when no adapter is authorized to act. Settings lists selected
automatic tariff sources; detected weather candidates are not treated as
configured forecast sources. Ask and Act have separate evidence.
Comfort Trim readiness applies only to Trim. A missing count can indicate
stale reports or an unresolved change. Check the [gateway evidence](../../../docs/roadmap/NC_DEVICE_REPORTS.md#field-inventory)
before resuming. Legacy recovery has its own check.

**[Installation](#installation)** · **[Options](#options)** · **[Reading the timeline](#reading-the-timeline)** · **[The tabs](#the-tabs)** · **[Where the numbers come from](#where-the-numbers-come-from)** · **[Troubleshooting](#troubleshooting)**

[Upgrading Comfort Trim, reviewing feedback and reading the 14-day counter](../../../docs/CONTROL.md#i-upgraded-comfort-trim-and-the-old-automation-is-disabled)

<details>
<summary>Upgrade and recovery examples</summary>

Administrators can check the age of the independent report in Control and in the local support preview. An unknown age stays blank in Control and appears as `null` in the preview. The time of a command cannot replace the report time.

Open a function to check which control and independent reading it needs.
**Review or stop** opens an active profile. Keep the original value handy
until the device confirms the return. Quiet Hours uses Home Assistant local
time and requires its own permission. See the [adapter table](../../../docs/roadmap/NC_CAPABILITY_MATRIX.md#profile-and-gateway-coverage).

![All nine Control functions Off in an unverified example installation](../../../docs/images/control/guide/en-functions.png)
![Settings of Quiet Hours for a hybrid heat pump, on advice](../../../docs/images/control/guide/en-quiet-hours.png)

Capture new screenshots in English. Test each supported language separately.
Quiet Hours and the return use example values.

| English phone | English phone · dark |
|---|---|
| ![Phone admin](../../../docs/images/control/guide/en-360-light.png) | ![Phone in dark mode](../../../docs/images/control/guide/en-360-dark.png) |

![A return to your own setting waits for an answer on Today](../../../docs/images/control/guide/en-360-return.png)

![Desktop in light mode](../../../docs/images/control/guide/en-1040-light.png)
![Desktop in dark mode](../../../docs/images/control/guide/en-1040-dark.png)
![Comfort trim with the connections that can confirm its change](../../../docs/images/control/guide/connections.png)

</details>

## Installation

1. Update Daikin Cycle ML (Settings → Marketplace) and restart Home Assistant.
2. Refresh the browser once.
3. **Edit dashboard → + Add card**, search **Daikin Cycle ML · Planner & Control**.

Or in YAML:

    type: custom:daikin-planner-card

The plan is made within 15 minutes of the start and then every 15 minutes.

## What should I open first?

| I want to… | Open |
|---|---|
| See what happens now and next | **Today**. Check the selected heat pump if you have several. |
| Understand the timing | **Today** → **Details** → **Hour by hour**. Select a slot to compare price, solar and weather. |
| Check whether the tank heated | **Hot water**. Open the details to compare the schedule with observed heating. |
| Compare costs and see what happened | **Savings** for measured costs and estimates, **Logbook** for individual recommendations and outcomes. |
| Change comfort preferences or check inputs | **Settings** using the button in the header. |
| Undo a change, or give everything back for a while | **Logbook** → open the change → **Undo**, or **Control** → **Pause DCM**. |
| See who can change the pump | **Control** → **Control readiness**. [Review a change and its return](../../../docs/CONTROL.md). |
| Compare an external plan with the meter | **EMHASS** appears after [setup](../../../docs/EMHASS_BRIDGE.md). A broken chain (⛓️‍💥) means the configured connection needs attention. |

In **EMHASS**, expand **Connection details** to check loads, the meter and
the preheat and tank options. [Tank plan](../../../docs/EMHASS_BRIDGE.md#heat-the-tank-during-an-emhass-interval)
shows scheduled watts. [Power feedback](../../../docs/EMHASS_BRIDGE.md#optional-closed-loop-heating)
shows a request. Use **Control** to check whether a change was approved and verified.
An Ask question shows its answer-before time on Home Assistant's clock,
like every other time in Planner.

## Tour

On first use, the Planner offers a short, skippable tour of the available
tabs (up to seven).
Choose **Take a tour** under **Settings → Help** to open it again. Home Assistant
remembers the invitation for the signed-in user on that server, including
on other devices. If two devices open the Planner for the very first time
simultaneously, both may show the invitation. The tour does not edit
Planner settings, migrate blueprints or make equipment changes.

## Native control from a single card

[Check supported devices and modes](../../../docs/roadmap/NC_CAPABILITY_MATRIX.md) and
[follow the illustrated control guide](../../../docs/CONTROL.md) before approving a change.

Choose the intended installation. Open **Control** to review the
functions, or **Settings** to find **Native advice** and diagnostics. Select a function and compare saved and effective
modes. Save the changes, refresh and check the new revision. Control
permission stays separate. Same-account drafts survive a brief connection loss
or language change; switching user or installation clears unsaved edits.
Settings Save is available after validation. Open **Control** for current readiness,
the actuator and the feedback sensor. An administrator can decline a
proposal or approve the displayed values for the selected installation.
A declined return leaves the adjustment in place. Monitor the device
until the original value and controller are confirmed.

Room start/stop and the mild-weather guard can use
[P1/P2 as reserve](../../../docs/CONTROL.md#p1p2-as-reserve-when-onecta-does-not-answer) when Onecta does not answer.

If verification fails, stop new adjustments, inspect the unit and
resolve outstanding commands locally. Only use **Verify local recovery**
after restoring the original reading. DCM checks fresh feedback before
restoring the original automation. See the [recovery steps](../../../docs/roadmap/NC_UNATTENDED.md).

The sensor behind the card: [`plan`](../../../docs/ENTITIES.md#plan).

[CHANGELOG](CHANGELOG.md) · [All cards](../../README.md)

| Today on a phone | Today on a wide card | Details of Today | Hot water |
|---|---|---|---|
| [<img src="preview.png" width="200" alt="Planner Today on a phone with the live readings and the next step">](preview.png) | [<img src="screenshot-today-wide.png" width="200" alt="Wide Planner Today with current operation, next item and weather">](screenshot-today-wide.png) | [<img src="screenshot-plan.png" width="200" alt="Details of Today with weather, cost and the reasons">](screenshot-plan.png) | [<img src="screenshot-hot-water.png" width="200" alt="Hot water with the tank and next scheduled run">](screenshot-hot-water.png) |

| Hot-water week | Best time for hot water | Tank target | Control |
|---|---|---|---|
| [<img src="screenshot-hot-water-week.png" width="200" alt="Hot-water week with Tuesday open and the buttons to change it">](screenshot-hot-water-week.png) | [<img src="screenshot-best-time.png" width="200" alt="Synthetic measured-run example alongside tomorrow’s expected alternatives and room-comfort advice">](screenshot-best-time.png) | [<img src="screenshot-tank-target.png" width="200" alt="Tank target on Automatic, with the temperature that each run of the week needs">](screenshot-tank-target.png) | [<img src="screenshot-control.png" width="200" alt="Control tab showing all nine functions Off">](screenshot-control.png) |

| A request on Today | Messages | Logbook |
|---|---|---|
| [<img src="screenshot-requests.png" width="200" alt="Request to switch heating off with a timer, Approve and Decline">](screenshot-requests.png) | [<img src="screenshot-messages.png" width="200" alt="Settings with the notifications open">](screenshot-messages.png) | [<img src="screenshot-logbook.png" width="200" alt="Logbook with one line per confirmed change">](screenshot-logbook.png) |

The pictures come from one real installation (EPRA12EAV3, 230 L tank, solar panels, home battery, fixed tariff),
with an example price and an example water use. The request is an example too. Also: [Today in dark mode](screenshot-dark.png),
[hot water: details](screenshot-hot-water-details.png) and [Today in Dutch](screenshot-fixed-mobile.png).

---

## Why

A heat pump bill depends as much on *when* it runs as on how well. With a
dynamic tariff or solar panels, the same heat costs very different amounts
at different hours. The card shows the whole day at a glance so you see the
cheap and dear hours, what the heat pump did, and what the plan would move.

## Options

| Option | Default | Meaning |
|---|---|---|
| `default_tab` | `today` | `today`, `plan` (the details page of Today), `water` (Hot water), `savings`, `advice` (Logbook), `emhass` (when configured), `control` or `settings`; `actions` from 1.x opens Plan |
| `title` | Planner & Control | Card title |
| `device_id` | first heat pump | The heat pump device, when you have several |
| `language` | Home Assistant | `en`, `nl`, `fr`, `it`, `de` or `pl` |

## Actions and messages

**Logbook** shows every change that a function made on the selected
installation: what changed, through which controller, who confirmed it and
after how many seconds. The same line is in Home Assistant's own logbook.
Messages do not have to be on for this. Planning, approvals and refusals are
listed too, with the channels that accepted a message.

**Changes in the plan** lists what was planned, with the date, and what came of it:
a hot-water run is **Started** or **Not started**.

An **advice** says in one sentence what it proposes, with the numbers behind it:
the measured, wanted and proposed temperatures. It is marked **New**, **Same
advice** (with the time it was first given) or **Different advice** (with the
previous one), and says that nothing was changed. Questions and planned actions
have the same sentence.

The link in a message opens this card on the right tab. You do not have to set
a path: DCM looks for the dashboard view with this card.

**Settings → Notifications** switches the messages on, and sets the destination,
the kinds of messages, the language and quiet hours. **Send a test message**
says whether it was delivered. Until you choose a destination, DCM uses the one
of your existing alerts.

For setup, permissions and examples, see the
[notification guide](../../../docs/CONTROL.md#native-and-planner-notifications).

## Reading the timeline

The hours are under **Today → Details → Hour by hour**. The choices
**Today**, **Tomorrow** and **24 h** there are called Plan below.

Choose **24 h** for a fresh rolling window. It starts at the forecast
update and spans 24 elapsed hours, including across midnight and daylight
saving changes. Today and Tomorrow remain calendar views. Without current
data the rolling choice is unavailable.

In **24 h**, a configured fixed tariff applies throughout the window. For
dynamic tariffs, bars cover only published slots. A price sensor without a
verified future tariff is shown as a current quote, not drawn as a forecast.
If you have a fixed contract, configure a fixed import price for grid
consumption in Home Assistant's Energy dashboard. Heating estimates show the actual end of the modeled
period; a gap does not mean zero cost or zero heat.

The Daikin hot-water schedule is shown across midnight, alongside any DCM
proposals. A marker indicates a scheduled start when no end time is known,
not a measured cycle or an instruction to start. This is a read-only view.

Hot-water reservations come first, then solar surplus and tariff heating.
A defrost forecast can move optional heat only when the alternative reduces
modeled consumption and exposure without increasing cost or starts and
stays within the comfort checks. Defrost remains under equipment control.
Projected savings are estimates. See [metered comparisons](../../../docs/roadmap/NC_OUTCOME_REPLAY.md)
for how administrators can check outcomes.

If a configured input reports a gap or a temporary outage, **Forecast and
tariff inputs** shows what is missing or uses saved data. The update time
is the last validated provider refresh, not the card refresh. Coverage
ends at the time shown in Home Assistant's time zone; a blank time does
not mean the rest of the day is covered. Saved forecasts are not live
measurements or permission for NCO to act.

All lanes share one time axis, midnight to midnight (23 or 25 hours on the
day the clocks change). The dashed **now** line splits the day: before it
historical data uses solid lines and faded bars; after it the
**forecast and the plan** use dashed lines and full colour. A historical
price is a tariff quote, not proof of what electricity was actually bought
for. Past tariff evidence is for display, not permission for a future
control action. Matching provider quotes are drawn faded for
the elapsed hours; missing or unverified past quotes are explicitly
explained rather than assigned a price. Lanes without data are left out.

| Lane | Shows |
|---|---|
| Price | The import price per hour; green = the cheapest third of today's range, red = the dearest third, grey = in between. No colours when the day's prices hardly differ (a fixed tariff). |
| Solar | The solar forecast of the Energy dashboard (kW per hour); inside it, in green, the spare solar the house and the battery do not need ([#641](https://github.com/elRadix/daikin_cycle_ml/issues/641)) |
| Outside | Measured outdoor temperature, then the weather forecast (aligned to your own outdoor sensor) |
| Tank | Measured hot-water tank temperature, then the planned curve: standing loss until the planned reheat, then its usual top temperature |
| Heat pump | The heat planner's power per hour for the house |
| Runs | Today's compressor runs: orange heating, purple hot water, a light-blue top edge for a defrost |
| Plan | Hot water (purple), pre-heat (orange-red), coast (indigo) and the solar boost window (green, #641) |

**Tap any hour** for its values: price and level, sun, outdoor temperature
(measured or forecast), tank, planned heat pump power, planned room
temperature, runs and plan. Tap again or × to close.

### Onecta room schedules

In **Configure → Device → Room setpoint**, select the Onecta room
thermostat for this heat pump. Leave the schedule selector enabled in
Home Assistant. Today and Plan show the current scheduled temperature
and the end of the block in Home Assistant local time. No schedule is
written. Turning the Onecta schedule selector off removes this constraint.

DCM matches the thermostat and schedule selector on the same Onecta
device and zone. It reads the selected numeric room-temperature schedule
during the regular 15-minute plan refresh and when the selection changes.
It treats the highest weekly temperature as **Comfort** and lower levels
as **Eco**. These labels describe the relative targets. For example, a
schedule of 21 °C at 08:00 and 19 °C at 22:00 protects the cooler night
until 08:00 the following day.

- Eco blocks extra heat requests from Solar Boost, cheap-hours preheat
  and upward Comfort Trim. Comfort blocks planned coasting.
- A heating window must fit within one block. If either part of a paired
  preheat and coast conflicts, DCM drops the pair and its estimated
  savings. Solar Boost uses a shared signal across its target types.
  Regular domestic hot-water scheduling stays separate.
- A changed, ambiguous or unreadable active schedule, or a reading older
  than 20 minutes, withholds these adjustments. Clock changes with no
  unique execution time wait for the next unambiguous action. Existing
  holds still follow their blueprint’s minimum duration and release rules.

This requires an Onecta room-temperature schedule. DCM does not substitute
a water-temperature program, a hot-water selector or another room. With
no matching configured thermostat and selector, the original planner
behavior remains available.

## Choose a heating goal

Open **Today → Details** to review timing and **Control** to see what the selected
pump can do. Start with [native Advise](../../../docs/CONTROL.md).
A recommendation alone never changes equipment settings.

| Goal | Function | What the Planner looks for |
|---|---|---|
| Run heating more efficiently | Heating at the right hour | Under a fixed tariff, an opportunity to use less electricity; under a dynamic tariff, also a lower-priced period. Fixed-tariff advice is not a cheaper-hour claim. |
| Use spare PV for space heating | Solar boost | Forecast solar left after other uses, within the comfort limits. |
| Time hot-water reheating | Hot water | A useful reheat opportunity before expected demand. Keep the normal schedule when there is no reliable recommendation. A nearly empty tank waits for a later time only when the learned pattern expects no use before that run is done; the Hot water tab says which of the two applies. |

To see which price the Planner uses, open **Settings → Sensors**. A
detected provider can preview price windows, but does not replace a manually
configured tariff or feed cost history or automatic control. If several
compatible inputs are available, or none is suitable, configure your source
in **Settings** or **Configure → Energy**.


## The tabs

- **Today** starts with what the heat pump does now, the day on one line and the
  coming moments. An old plan and missing data are not the same as zero
  savings. **Details** has the room temperature, modelled savings, current price and
  solar. The Savings tab uses the same estimate-availability distinction.
  If whole-house cooldown learning is not ready, the missing model-dependent
  estimates are explained rather than guessed. A fixed rate is shown as one rate, without a bar chart of identical
  prices. Open **Detailed timeline** for measured runs and forecast lanes.
- **Hour by hour** (in the details of Today, earlier the tab Plan) separates **upcoming recommendations** from **forecast windows**.
  Mild weather or sunny hours are opportunities, not commands. Open an action
  to see why it was chosen, the estimated effect on room comfort, and the
  related function. Older recommendations are listed separately.
- **Best time for hot water** compares the start times of the next run. To the left
  of them it shows the measured runs of today. The light bar is what your panels
  made in that time. The full bar is the run, split into own solar, battery and grid.
  This needs a solar energy meter in the DCM energy settings or the Energy
  dashboard. The last run stays visible until there is a new one.
- **Your week** on the Hot water tab, below the button **Extra hot water**, shows every weekday from midnight to
  midnight: the runs in your Daikin Onecta schedule, your usual use and what DCM
  proposes. Tap a day to add, move or remove a run, and choose more days if they
  should get the same change. Comfort or Eco decides how warm the run makes the
  tank; the card shows the Eco temperature when a P1/P2 bridge reads it. DCM proposes an extra run only when that weekday
  ran short at least twice and in most of the last weeks, and proposes to remove
  a run only when enough hot water was left every time.
- **Hot water is off on the heat pump**, at the top of Hot water, means that hot water was switched off
  outside DCM, as Onecta shows it. No run starts then, so the next run is hidden and DCM changes nothing
  for hot water. Switch it on in the Onecta app or on the heat pump (#2030).
- **Tank target** on the first screen of Hot water shows the temperature that the unit heats
  the tank to and who decides it. With **Automatic** DCM sets the temperature that your use
  needs, per run ([how it works](../../../docs/CONTROL.md#one-tank-temperature-per-run)).
  If you use more than one tank holds, the run gets as hot as the heat pump reaches by itself and the card says so.
  Under **Automatic** you choose the reserve: **Saver**, **Optimal** or **Plenty**
  ([what they do](../../../docs/CONTROL.md#saver-optimal-or-plenty)). After a choice, an explanation shows for nine seconds (#2043).
  A dashed bar is a run without a learned temperature: it heats to your own setting, or to the start temperature of the profile you chose. An Eco run that comes before the next
  full run is the first line of **Next run** (#2039).
  **Solar boost** there says when DCM cannot set the temperature now (#2032).
  On ESPAltherma v2 a scheduled Automatic target is temporary. DCM checks the
  original setting and the unit's own feedback. After the run it waits for safe
  idle conditions before returning the original setting. Manual changes take
  priority. Room recovery advice does not move your schedule. An observed
  heating period alone cannot confirm that Automatic controlled the run.
  With **I choose** you set a temperature yourself
  through ESPAltherma v2, P1/P2 or Onecta, whichever may set it. **Back to the
  unit's own curve** undoes that. Smart hot water moves the time and keeps this
  temperature, unless you choose an extra run in its settings.
  DCM offers a controller only when Home Assistant, or a connection that you
  confirmed in the Control tab, shows that it belongs to this heat pump. DCM
  checks this again when you press the button. **Confirmed by the unit** needs a
  reading that the unit sent after your change.
  With ESPAltherma v2, a temperature can end by itself. The card then says when
  the unit went back to its own curve. Change this on the web page of
  ESPAltherma: **Settings → Experimental → Release a held target after** (minutes, 0 = never).
  Set 0 to keep your temperature. With **Automatic**, a run can be hotter or cooler than the
  temperature you chose yourself, because it follows what you use on that day.
- **Hot water** shows the measured temperature inside the tank drawing and
  estimates usable reserve separately. The fill is not a water-level sensor.
  With a matching ESPAltherma pair, the card also shows **Primary tank probe**
  and **Second tank probe**. A last-report time is an observation from Home
  Assistant, not proof of when the probes sampled. The second reading never
  changes reserve, advice or equipment control; the card does not assume
  that it is the upper probe. If the selected ESPAltherma v2 source reports the
  documented ETVX12S23EJ6V indoor model, the card explains that R8T sits above
  R5T. This is a hardware layout hint, not a second-reading identification or a
  change to the reserve estimate.
  [See both probe readings in the Hot Water card](screenshot-beta4-paired-probes.png).
  If the current reading is unavailable, the card can show the **Last tank
  reading**, with its time and the reserve estimate at that reading if known.
  A **Scheduled reheat** can still appear when there is no reliable advice.
  When there is no observed heating today, the most recent prior observed
  heating interval can appear with its date. It is not a completed run or
  today's energy. The timeline distinguishes detected draws, a schedule and advice. Open
  **Schedule, weekly pattern and safety** for the temperature history, energy
  drawn, schedule, and the unit's own disinfection information. Litres mixed
  to 40 °C are estimated from heat drawn, assuming 10 °C cold water, not
  measured at the tap. To use the one-tap button, see
  [Request or preview extra hot water](#request-or-preview-extra-hot-water). See the [Hot Water guide](../../../docs/design/hot-water-comfort-beta.md).

  **Hot water learning** shows the next likely draw, how often it occurred,
  the reserve floor and estimated 40 L showers above it. A draw can also be
  a bath or a tap. Expand **Forecast quality** to see how many predictions
  matched observations within 30 minutes. The two rows show scored days
  out of 7 and 30. A positive metered change means less electricity used
  than the preceding week. See [Learning v2](../../../docs/LEARNED_HOT_WATER.md#hot-water-learning-v2)
  for data requirements and limitations.

  Open **Weekly pattern → Next 7 days** to compare each reheat with the first
  expected draw. The estimated target covers demand through the following
  reheat. **Schedule** leaves that block to Daikin. The controller checks
  each start separately. See [seven-day control](../../../docs/LEARNED_HOT_WATER.md#seven-day-control)
  for prerequisites, test limits and automatic returns.

- **Savings**: a week / month / year switch over the **measured** cost of
  the heat pump's electricity (cost, kWh, the price paid) against the same
  kWh at its usual hours, with the difference and how many days were
  compared; today's **modelled** chances (pre-heat and coast, hot water
  moves), kept apart from the measured cost; and what each blueprint saved
  or cost per week, month, season and in total, from the control ledger.
  The separate **Potential, not measured** line can appear when the solar
  sensor reports exported solar that a boost could have used. It is not
  added to the ledger or converted to a cost saving.
  Yesterday has a lighter, **preliminary** bar from the next morning; it joins the
  totals one night later. Today says that the day is still running.
  **You could have saved** lists each function that is off or only advises, with an
  estimate for the last 30 days. It is not part of the savings above and has no total,
  because two functions can count the same electricity
  ([how DCM works it out](../../../docs/REPORTS.md#what-you-could-have-saved)).
  [See a comparable savings estimate with a preliminary day](screenshot-beta4-savings.png)
  (synthetic comparison; no finalized cost yet). With a fixed price the card compares in kWh.
  The text says up to which day it counts and which part comes from a
  cooler home.
- **Logbook** (`advice`): the latest 30 recommendations from the selected heat
  pump (up to 35 days). It shows whether a recommendation was followed,
  dismissed, replaced, or expired. It shows six entries per page and can
  filter by blueprint; replaced advice is hidden by default. Expected
  figures, when supplied, are estimates. The outcome shows whether readings supported the advice,
  not how much was saved. No recommendations means no tab. Apply and
  Dismiss remain in the Efficiency card's Control tab.
- **Control** shows native functions, effective settings, ownership and
  readiness. Administrators can [review a change or stop Act](../../../docs/CONTROL.md).
  Existing installations can also review linked automations and version differences.
  For these installations, check the current owner before changing any settings.
  For Comfort Trim, **Review settings** compares the saved Home Assistant
  inputs with the loaded automation. The preview recognizes the exact
  1.5.3 and 1.9.3 files under `daikin_cycle_ml/`. It shows how many values
  you saved and how many came from that version's defaults. If the check
  fails, it explains why. Native control stays off. Your existing automation
  keeps its current settings and enabled state.

  On a supported P1/P2 installation, DCM automatically saves the first
  matching Comfort Trim settings at startup or reload. The saved bridge
  setpoint and offset must belong to the same Home Assistant device.
  Unverified helpers and ambiguous installations are deferred. The private
  copy in the entry database includes the original automation configuration,
  blueprint, enabled state and registry references. Later edits stay in Home
  Assistant and do not replace the first copy. Removing the DCM entry also
  removes its database. The copy cannot activate or restore an automation.
- **Settings** (button in the header): the planner's own settings, grouped: comfort or savings,
  electricity price (sensors and the price formula), solar and battery,
  grid peak, hot water and sensors, with the same labels, help and ranges
  as Configure → Energy. A **comfort profile** sets how far the plan may
  pre-heat above and coast below the room target:

  | Profile | Pre-heat | Coast |
  |---|---|---|
  | Maximum comfort | 0.5 K | 0 K |
  | Balanced (default) | 1 K | 0.5 K |
  | Maximum savings | 2 K | 1 K |
  | Custom | your values | your values |

  Pre-heat and coast are sliders; the room band now and after saving is
  shown while you move them. Every other field is checked as you leave it
  (number, range, step; an entity of the right kind that exists), and a
  wrong value is named under its field: Save then sends nothing. Changes
  stay a draft until **Save**; **Cancel** drops them; **Reset to defaults**
  only fills the form. After Save the form is held until the reloaded
  integration reports the saved values (*Saved* or, after about 15 s, a
  note to check again later). Only an administrator can save; other users
  see the values in use. The capacity
  limit is information only, and the hot-water setpoint and the legionella
  cycle stay with the heat pump.
- **Checks and diagnostics** are in **Settings** below the Planner
  preferences. Review the data sources, input checks, diagnostic export
  and documentation there. The links to Energy and Configure → Energy
  remain. **Re-scan** (administrator) searches for energy inputs again.
- **Footer badges** (not on every page): the
  measured saving against your own baseline (*📉 −8 % energy this month*,
  only at medium or high confidence; #639).
  The third, *☀ 42 % green this month*, is the share of the heat pump's
  electricity from your own solar (#641).

[Control on a phone](screenshot-control.png) · [Review an existing installation](../../../docs/CONTROL.md#existing-installations)

## Request or preview extra hot water

Open **Planner → Hot water → Extra hot water**.

**Start one extra run.** With a hot-water schedule from Daikin Onecta, press **Start Eco** or
**Start Comfort**. The button shows the temperature.

1. DCM adds one run to today in Onecta. Daikin starts it 15 to 30 minutes after you press.
2. The card says when Daikin has confirmed it, and when the run starts.
3. After the run, DCM puts your normal schedule back. It also does this after a restart of Home Assistant.

Daikin takes four switching times a day, which is two runs. On a full day a later run makes room until the
extra run is over. Smart hot water does not move runs in that time. This works with every strategy.

[<img src="screenshot-extra-hot-water-preview.png" width="370" alt="Extra hot-water best-time preview with an estimated ready time and no reheat queued">](screenshot-extra-hot-water-preview.png)

**Find the best time.** This gives a read-only preview and starts nothing.

With the strategy **Extra reheat besides the schedule** you see **Request extra hot water** instead. It asks Smart Hot
Water to schedule one extra reheat when it is ready to act. There is no
time picker. The Planner checks whether extra heat is useful
before the next expected need and compares trustworthy spare solar with
expected heat-pump efficiency. It gives you a proposed start, an estimated
ready-by time, a suggested tank target and the reason it chose the slot.
If the tank already has enough reserve, the usual reheat is sufficient,
or the data cannot support a suggestion, it explains why instead.

When the tank is already full, the preview shows the first reheat that helps: after the
hot-water use DCM expects. If a reheat adds nothing, the card says so.

Only a Home Assistant administrator can preview, request, or cancel. The
button **Request extra hot water** appears only when the supported Smart Hot Water setup is
ready to act. If it is not, the card can still show a preview when enough
data is available. The card does not switch the equipment itself.

A request can be scheduled, in progress, satisfied, cancelled, or
expired. The expected ready-by time is an estimate, not a guarantee.
**Cancel request** applies only to that request. The normal schedule,
normal tank setting, and disinfection are not changed.

[<img src="screenshot-extra-hot-water-request.png" width="370" alt="Extra Hot Water panel with a scheduled one-time reheat, estimated ready-by time, target and Cancel request">](screenshot-extra-hot-water-request.png)

*Example of a scheduled request, not a live device.*

## Where the numbers come from

- **Hot water, next run**: with an Onecta schedule, DCM compares every start
  time of the day on own solar power, price and COP over the whole run. The
  length of the run follows how cold the tank will be. The Hot water tab shows
  the comparison and Plan uses the same time (#1581).
- **Hot water, other runs**: each usual reheat (from your Onecta schedule or learned
  from your hot-water runs) may move to the cheapest of the 6 hours before
  it, never later. Cost = heat / COP at the outdoor temperature x price;
  heating earlier adds the tank's measured standing loss; an hour where the
  sun covers the heat pump counts at your export price.
- **Pre-heat and coast**: the heat planner (ported from EMHASS, see
  [ML](../../../docs/ML.md)) on your measured heat loss and the heat storage
  learned from night cooling finds the cheapest way through the day with
  the room within the band in Settings (default 0.5 °C below
  and 1 °C above your setpoint; `plan_preheat_k` / `plan_coast_k`), against
  holding it flat. Shown when it saves at least 2 %.
- **Room start/stop** can follow DCM's own day plan and up to four targets a day. Turn them on in the settings of the
  function; the row in Control says what is planned now and until when. See
  [Control](../../../docs/CONTROL.md#follow-dcms-day-plan).
- **Cost of the last finished day**: the heat pump meter's hourly
  statistics x each hour's price (with your price formula). *Usual hours*
  = the hourly shape of the 28 days before; the saving is shown only when
  the price changes during the day. From `heat_cost_total` (`tariff`).
- Every saving is **modelled**: worked out from your own measurements and
  today's prices, not yet measured afterwards. The Savings tab shows what
  blueprints really saved.

## Troubleshooting

| You see | Do this |
|---|---|
| "The plan sensor was not found" | Update the integration and restart Home Assistant. |
| No colours in the price lane | Add your tariff or price sensor in Settings → Dashboards → Energy (electricity grid). A fixed tariff has no cheap or dear hours. |
| No sun lane | In the Energy dashboard, link one forecast covering the panels measured by each solar meter. DCM leaves ambiguous links and incomplete forecast hours blank. |
| Only the hot-water action, no pre-heat | The house plan needs the measured heat loss (14 steady days) and the heat storage learned from 3 nights (a room sensor). |
| No outdoor forecast | Set a weather entity in Configure → Home profile. |

### Cylinder cooling comparison (#1730)

The Hot water tab shows the locally learned temperature-band reference, recent quiet window, estimated 24-hour heat equivalent and evidence coverage. Repeated faster cooling is a check prompt, not a component fault or measured energy loss. Optional alerts use general alert delivery and quiet hours; no equipment setting changes. See the [standing-loss guide](../../../docs/DHW_STANDING_LOSS.md).
