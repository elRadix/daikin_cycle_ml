# Test Daikin Cycle ML v2.0.0-beta.19

**Start with monitoring and advice.** You can test heating plans, hot water,
solar forecasts and costs without giving DCM permission to change your pump.
This is an opt-in prerelease for Home Assistant 2026.9 or newer.

[Install](#install-the-beta) · [New users](#new-installation) · [Upgrade](#existing-installation) · [New features to test](#check-in-beta19) · [Earlier checks](#check-in-beta18) · [Software verification](#software-verification-and-field-checks) · [Nine functions](#which-functions-can-i-test) · [Quiet Hours](#quiet-hours) · [Connections](#check-the-control-route) · [Zonneplan One](#connect-zonneplan-one) · [Belgian prices](#belgian-electricity-prices) · [EMHASS](#connect-emhass) · [Rollback](#going-back-to-stable) · [Feedback](#reporting-a-problem)

**Check availability first.** This guide describes the next beta. Install **v2.0.0-beta.19**
only when it appears marked **Pre-release** on
[GitHub Releases](https://github.com/elRadix/daikin_cycle_ml/releases).
Until then, stay on your installed version and use its matching guide
([beta.18](https://github.com/elRadix/daikin_cycle_ml/blob/v2.0.0-beta.18/docs/BETA.md)).

> [!WARNING]
> **Before upgrading**, make sure the heat pump's own schedule can maintain
> heating and hot water on its own. Version 2 can block legacy DCM commands
> before native control is ready. If your home depends on a blueprint and
> you cannot verify a local fallback, stay on your current version.

## Before you start

1. In **Settings → System → Backups**, make a full backup. Keep a copy and
   the information needed to restore it outside Home Assistant.
2. Record your current version, pump model, local heating mode, room target,
   water temperature settings and tank schedule. Save any automation YAML.
3. Check for pending adjustments. Verify the return to your original settings
   on the device before changing controllers.

## Install the beta

1. In **Settings → Marketplace**, find **Daikin Cycle ML**. If missing, use
   **Add from link** with `https://github.com/elRadix/daikin_cycle_ml`.
   On HA before 2026.11 use HACS and add the custom repository as an Integration.
2. In Marketplace, choose **⋮ → Install another version**, select
   **v2.0.0-beta.19** and confirm. **Include pre-releases** is optional for future
   beta updates. For HA 2026.9–2026.10 use HACS **Download** or **Redownload**
   with **Show beta versions**. Marketplace catalog generation every four hours
   and the six-hour HA catalog check can delay new releases.
3. Restart Home Assistant. Hard-refresh your browser with **Ctrl + Shift + R**.
   In the Companion App, use **Settings → Companion App → Troubleshooting → Reset frontend cache**.
4. Verify the installed version is **2.0.0-beta.19**. If you already have DCM,
   go straight to [Existing installation](#existing-installation).

## New installation

Open **Settings → Devices & services → Add integration → Daikin Cycle ML**.
Choose your data source and the actual pump. You do not need blueprints or EMHASS.

| 1. Identify the pump | 2. Confirm the source | 3. Check live readings |
|---|---|---|
| [![Model family and ESPAltherma entity type](images/setup/thumb-01-family.png)](images/setup/01-family.png) | [![Source sensor and model selection](images/setup/thumb-02-model.png)](images/setup/02-model.png) | [![Review present and missing attributes](images/setup/thumb-03-attributes.png)](images/setup/03-attributes.png) |

Select a screenshot to enlarge it. These examples show ESPAltherma.
For P1/P2, choose the bridge on the first screen and verify the detected
entity mapping. Onecta is an optional cloud control route. Start with a
working [ESPAltherma](GETTING_STARTED.md) or [P1/P2](P1P2.md) data source.

## Existing installation

**Keep your existing integration, history, YAML and native cards.** Do not
add the same heat pump twice. Native cards update after the restart and refresh.
If you still use the optional beta.4 LWT fine-tuning YAML, [update that card](../dashboard/cards/lwt-fine-tuning/card.yaml).

**Coming from stable v1.44.0?** The five official legacy blueprints (four
automations and the heating-curve script) are not deleted. DCM blocks new
legacy requests and can disable verified old writers that do not pass its
current controls. Their YAML and inputs stay available for recovery or a full
backup restore. A custom copy, an Advice-only automation or an external
controller is not necessarily disabled: check it separately. The integration
never grants native Act permission just because you installed the update.
Keep the heat pump's own heating and hot-water schedules enabled.

1. Compare live temperatures and compressor status with the device. Check
   today's COP, seasonal SPF and energy history once fresh readings arrive.
2. Open **Planner & Control → Control** for the right pump. Review linked
   automations, the current owner and each function's effective mode.
   An automation can appear **On** while its legacy commands are blocked.
3. Compare saved targets, limits and schedules with your notes. Keep the
   original available for recovery. Never run two writers for the same target.
   Check custom scripts and external controllers separately.
4. If you had a quiet schedule, review [Quiet Hours](#quiet-hours). An
   existing schedule may still belong to the previous controller.
5. If ownership is unclear, a return is pending or readings disagree, stop
   testing changes and check the pump locally. Follow [migration and recovery](CONTROL.md#existing-installations).
   If you run a device reporter, [update its field checks](roadmap/NC_DEVICE_REPORTS.md#field-inventory).

**Fixed tariff?** Use *Heating at the right hour* (Efficient Heating Timing)
in **Control**; no blueprint import is needed. A flat tariff has no cheaper
hour. Both plans must agree across the complete feasible heat-arrival window,
using measured COP and predicting less electricity use. It needs its own
permission. A change of tariff type ends the former authority for new changes:
stop, verify the original setting and qualify the new basis. Prevent competing
legacy writes and keep a local fallback.

## Check that it works

Open **Developer Tools → States** and compare the source with the cards while
the pump is running. During a timing hold, individual readings expire after
two minutes. **≈** indicates a source estimate. A blank gauge can mean the
adapter lacks that measurement. Onecta control alone cannot supply a complete
hydraulic sample.

Use **Edit dashboard → Add card → Daikin Cycle ML · Planner & Control**.
For manual setup use `type: custom:daikin-planner-card`. Select the correct
pump and allow up to 15 minutes for the first plan.

[![Planner Today with what the heat pump does now, the day and what comes next](../dashboard/cards/daikin-planner-card/screenshot-today-wide.png)](../dashboard/cards/daikin-planner-card/screenshot-today-wide.png)

1. In **Today**, compare the room and outdoor readings with the sensors.
2. In **Today → Details → Hour by hour**, select an hour. Compare the price, weather and solar forecast
   with their sources. Check the Home Assistant time zone if midnight looks wrong.
3. In **Control**, check the mode of each function before you change anything.

## Connect Zonneplan One

DCM reads the hourly and quarter-hourly import tariffs of Zonneplan One and
shows which of its sources it found (since beta.17). The integration is read-only for Zonneplan equipment.

1. Install Zonneplan One separately in Home Assistant, then select your own
   electricity contract and matching **Current quarter hourly electricity
   tariff** or **Current hourly electricity tariff** in
   **Settings → Dashboards → Energy**.
2. In **Planner & Control → Settings → Sensors → Source settings**,
   verify **Import price**. Leave the factor at 1 and adder at 0 for the
   already tax-inclusive Zonneplan tariff. Expand **Zonneplan sources**
   (**Zonneplan-bronnen** in Dutch) to inspect the detected optional
   meter, PV, battery, EV and gas sources for your linked devices.
3. In **Today → Details → Data and sources**, expand **Planner health check**. Under **Hour by hour**, tap an hour
   to inspect its verified hourly tariff, weather and PV data if available.
   Quarter-hour forecasts are averaged over complete hourly planning slots;
   the current hour's planning average may differ from Today's verified active
   quarter price. Today shows the active interval and expires the quote at
   its end. Missing or unverified slots stay blank. Do not change
   a controller or overwrite a tariff to make the graph complete.
4. If you use batteries, open **Today → Details → Hour by hour → Battery tonight**. Its comparison
   is read-only and requires complete source evidence and configured
   reserve/efficiency. Zonneplan Powerplay and EV schedules stay in
   Zonneplan; EMHASS is optional.

Read [the step-by-step Zonneplan One guide](ZONNEPLAN_INTEGRATION.md)
for the exact source names in English and Dutch, practical examples,
hybrid gas requirements, and troubleshooting. See the [actual Dutch Planner
example](images/zonneplan/zonneplan-planner-plan-nl.png) and
[Zonneplan source settings](images/zonneplan/zonneplan-planner-settings-nl.png)
(synthetic data, no equipment commands).

## Belgian Electricity Prices

Choose your installed Belgian supplier or contract directly in Planner Settings.
See the [Belgian Electricity Prices guide](BELGIAN_ELECTRICITY_PRICES.md).
All-in rates need no extra factor or surcharge, and DCM never changes your actual energy contract.
Missing or stale published slots remain unknown.

## Check in beta.19

These are the changes since beta.18. Keep native functions in **Off** or
**Advise** while comparing the screens and your readings. Illustrations use
synthetic fixtures; the new Planner views are rendered from the current card.
Some earlier walkthrough images remain where the same feature and path still
apply. Screenshots are not proof of actual control or metered savings. New options do not
grant control permission by themselves. The [beta.18 checks](#check-in-beta18)
still apply. The complete list is in the [changelog](../CHANGELOG.md).

### Coming after beta.18

The features previously announced for the next beta are now covered by the
beta.19 checks below; this heading keeps the earlier guide link working.

| Test | Where | Can it change the pump? |
|---|---|---|
| [CC. Several targets and a day plan](#cc-several-targets-and-a-day-plan) | Planner → Control → Room | Only when you allow it |
| [DD. EMHASS with fewer steps](#dd-emhass-with-fewer-steps) | Configure → EMHASS | Only when you allow it |
| [EE. Extra hot water now](#ee-extra-hot-water-now) | Planner → Hot water | Yes, when you press the button |
| [FF. The night target in cold weather](#ff-the-night-target-in-cold-weather) | Planner → Control → Room | Only when you allow it |
| [GG. Onecta offset observation](#gg-onecta-offset-observation) | Configure → Onecta offset observation | No |
| [HH. Change settings while a function runs](#hh-change-settings-while-a-function-runs) | Planner → Control → a function | No immediate command from a settings save |
| [II. Tank temperature per run and solar](#ii-tank-temperature-per-run-and-solar) | Planner → Hot water | Only with explicit permission |
| [JJ. Learning quality and room comfort](#jj-learning-quality-and-room-comfort) | Planner → Hot water, diagnostics | No new permission |
| [KK. Night warm-up and feedback](#kk-night-warm-up-and-feedback) | Planner → Control → Room | Only with explicit permission |
| [LL. Savings and completed days](#ll-savings-and-completed-days) | Planner → Savings, Reports | No |
| [MM. Read measured equipment evidence](#mm-read-measured-equipment-evidence) | Diagnostics, Efficiency, Daily summary | No |
| [NN. History, settings and recovery](#nn-history-settings-and-recovery) | Configure, cards and reports | No new permission |

**Little time?** Start with II, JJ and LL without enabling Automatic. Check
that suggested changes have a reason and that missing evidence stays unknown.

### CC. Several targets and a day plan

**What is new:** *Room start/stop* has two new options. Both are off by default, and neither needs EMHASS.

- **Several targets a day:** up to four times with their own target. The card says what they save or cost extra per day,
  compared with one target all day. This is an expectation, not a measured saving.
- **Follow DCM's day plan:** DCM plans rest and longer runs at good moments, from the price, the sun, the weather and the
  heat loss of your home. Your frost limit, a cold room, the shortest run and the shortest rest always go first.

| Settings of Room | Control |
|---|---|
| [![Dutch example: two saved targets and Follow DCM's day plan enabled](images/beta19/room-day-targets.png)](images/beta19/room-day-targets.png) | [![Current synthetic Room control example with a planned rest until 12:00](images/beta19/room-day-plan.png)](images/beta19/room-day-plan.png) |

1. Open **Control → Room → Temperature** and turn on the option you want. Press **Save settings**.
2. Keep the function on **Advise** for the first days. Compare the line below **Room** with your room temperature.
3. If the advice is right, complete the separate device checks before a
   supervised **Ask** trial. Automatic needs its own successful qualification and permission.

The day plan needs a published heat loss and heat storage (see the Building card). Until then the normal rules count.
[How it works](CONTROL.md#follow-dcms-day-plan).

**Tell us:** an expected saving that does not match your meter, a planned rest that made the room too cold, or heating at a moment you do not understand.

### DD. EMHASS with fewer steps

**What is new:**

- One question, **Who makes the plan?**, turns on the options that fit your EMHASS settings.
- An `http://` address works inside your home network.
- Heating and hot water can follow the EMHASS plan, with fewer starts.
- **Use prices and solar from EMHASS:** DCM uses them only where it has no source of its own.
- A plan with overlapping heating and hot-water loads must respect the actual
  shared compressor limit. Conflicting plan generations or invalid forecast
  values cannot qualify execution; monitoring can continue.

Follow the [EMHASS guide](EMHASS_BRIDGE.md#quick-start). No EMHASS? Use CC.

**Tell us:** your EMHASS version and the text of a step that did not work.

### EE. Extra hot water now

**What is new:** with a Daikin Onecta schedule, **Extra hot water** can request
one extra Eco or Comfort run. DCM verifies the schedule and restores your own
program afterwards, including recovery after a restart. Missing reserve can
also let the eligible native Move strategy consider an earlier fitting block.
An enabled disinfection timer is not automatically an imminent cycle; its
actual protected window and unknown hygiene evidence remain decisive.

| Preview only | Queued request |
|---|---|
| [![Extra hot-water best-time preview with an estimated ready time and no reheat queued](../dashboard/cards/daikin-planner-card/screenshot-extra-hot-water-preview.png)](../dashboard/cards/daikin-planner-card/screenshot-extra-hot-water-preview.png) | [![Synthetic example of a queued extra reheat](images/beta19/extra-hot-water-queued.png)](images/beta19/extra-hot-water-queued.png) |

*Finding the best time does not start or schedule a reheat. Both screenshots
use illustrative data; a queued request is not a confirmed physical run.*

1. First compare the tank reserve and the preview with the existing Onecta program.
2. Only if you need extra hot water and have checked the device, request one run.
   If the boost queue is unavailable, the separate week-editor preview writes
   nothing until you explicitly confirm.
3. Check the actual run in the Onecta app and verify that the original schedule
   is restored afterwards. Do not retry blindly if confirmation is delayed.

**Tell us:** a run that did not appear or a schedule that did not come back.

### FF. The night target in cold weather

**What is new:** below the turnover limit the lower target at night no longer counts, because heating runs on in such a night.
The day target counts, and the Planner says so. Once the cold-night condition
is confirmed, it stays active until the morning, even if it gets milder.
A missing or stale outdoor reading is not proof of a warm or cold night.

**Tell us:** the outdoor temperature and the target you saw in a cold night.

### GG. Onecta offset observation

**What is new:** the observation works without the ESPAltherma reading *Low noise control*, and also in quiet mode. The page
now says what blocks a reading, for example "Defrosting now". It still only looks: it does not enable Comfort trim.

**How to test:**

1. Open **Configure → Onecta offset observation**. Does it say that the sources changed? Then check the settings and save again.
2. Wait at least five minutes while the heat pump heats the rooms.
3. Change the Onecta offset by 1 K **in Home Assistant**, not in the Onecta app: Home Assistant sees a change in the app too late.
4. Wait five minutes and open the page again. Set your old offset back in the same way.

**Tell us:** both counters, the status, and whether quiet mode was on.

### HH. Change settings while a function runs

**What is new:** you can change a temperature, a time or another ordinary value while a function is on Automatic or Ask. The
permission and the P1/P2 reserve stay on.

**How to test:**

1. Open **Planner → Control** and choose a function already authorized in Automatic or Ask. Do not enable one just for this test.
2. Check one ordinary value; if you need to change it, press **Save settings** once.
3. Verify the saved value, effective mode and existing reserve. A changed connection, method, strategy or mode still needs a stop first.

**Tell us:** the function, the value you changed, and what the page said after saving.

### II. Tank temperature per run and solar

Open **Hot water → Tank target**. **Automatic** is off by default. It
learns the temperature needed for each scheduled reheat, with a fallback to
your existing temperature when there is too little evidence. This requires
a verified Onecta schedule and an eligible tank-control route; it is not
permission to change every tank.

[![Tank target, automatic ownership and solar status](../dashboard/cards/daikin-planner-card/screenshot-tank-target.png)](../dashboard/cards/daikin-planner-card/screenshot-tank-target.png)

- **Saver**, **Optimal** and **Plenty** under **Automatic** decide how much
  reserve the tank keeps. Saver normally stays at 50 °C or lower; Solar boost may
  go higher. Without a choice nothing changes
  ([what each does](CONTROL.md#saver-optimal-or-plenty)).
- On ESPAltherma v2, DCM records the original curve or previously held
  temperature; an independently confirmed temporary adjustment is returned
  when the run ends or is cancelled and it is safe to do so. An unexpected
  release can be re-established only within the same verified plan while
  safely idle. A manual change or another authorized controller takes precedence.
- **Solar boost** adds heat only if both tank Automatic and Solar Boost are
  effectively Automatic, and measured spare solar is available after the home
  and battery. The forecast uplift is not a measurement. The controller checks
  the temperature the compressor can reach, raises the observed limit at most
  1 °C per run and backs off if the electric heater comes on. Without its
  reading, it does not try.
- **Disinfection has priority.** Fresh paired P1/P2 hygiene settings can be
  used alongside ESPAltherma telemetry. Missing, restored or uncertain settings
  cannot establish clearance. DCM does not alter a disinfection program; it
  defers when activity or a safe return cannot be established.

Watch the displayed owner, target, reason and the reading from the unit.
Only after separate checks and supervision allow an adjustment; verify its
return. [Full conditions](CONTROL.md#one-tank-temperature-per-run).

**Tell us:** observed target, source, effective permissions, reason and actual
device return. Do not share personal schedules or credentials.

### JJ. Learning quality and room comfort

Compare the weekly pattern and **Hot water learning** under **Hot water**.
Historical import now checks the selected probe and same-device aliases,
retries a genuinely empty import, and retains valid older observations if the
source changes. Only directly covered days with the right source and valid
reheat evidence qualify; eight weeks of history do not mean 56 scored days.

| Hot-water details | Forecast quality |
|---|---|
| [![Expandable use, learning and tank detail sections](../dashboard/cards/daikin-planner-card/screenshot-hot-water-details.png)](../dashboard/cards/daikin-planner-card/screenshot-hot-water-details.png) | [![Learning model and forecast comparison with some insufficient data](images/beta19/learning-mobile.png)](images/beta19/learning-mobile.png) |

[![Synthetic two-probe example showing independent primary and second tank readings](images/beta19/tank-probes.png)](images/beta19/tank-probes.png)

*Probe readings are inputs to the available-stock estimate; they do not prove
that the whole tank contains water at the displayed temperature.*

- The retrospective forecast quality is a comparison against inferred tank
  draws, not directly metered shower use. Probability, number of draws, timing,
  daily kWh and the coverage of the available training windows answer different
  questions. Diagnostics compare 7-, 14-, 28- and up-to-56-day windows on
  shared holdouts, with insufficient context reported separately.
- A separate prospective comparison freezes the prediction before the day.
  Manual or unowned target changes may still provide usable thermal evidence,
  but they cannot certify automatic control. Missing, low-data, retrospective
  or not-yet-mature paired evidence cannot qualify adaptive reserve steering.
- A measured room-recovery comfort-window recommendation can help you choose
  a better reheat time. It is advice only; it does not change the existing
  schedule, control plan or disinfection window.

Use Off or Advise and compare a natural run and its actual reserve. See
[Hot water learning](LEARNED_HOT_WATER.md#hot-water-learning-v2) and the
[offline policy comparison](DHW_POLICY_REPLAY.md). A forecast is not a
command, guaranteed shower time or measurement of savings.

**Tell us:** observed versus scored days, probe and coverage, a missed or
extra inferred draw, and the reason shown. Do not optimize the day merely to
make the score look better.

### KK. Night warm-up and feedback

In **Control → Room → Temperature**, the optional **Room warm at that time**
starts morning recovery early, based on the warm-up your home showed. It is
off by default. Successful uninterrupted mornings refine the time; a new
thermostat, lost control authority or an interrupted observation cannot inherit
another source's evidence. Clock changes use elapsed minutes.

Read the reason and accepted-night progress while the room heat-storage model
learns.

[![Dutch example of Planner room advice and observed-night learning progress](images/beta19/room-night-learning.png)](images/beta19/room-night-learning.png)
 A suitable compressor-off night needs valid evidence. Do not stop a
healthy heat pump to produce learning data. Missing window-contact history and
uncertain contact intervals are separate from observed ventilation; they do
not become accepted cooling nights.

The existing Control sensor can also report an explicitly disabled night
schedule with its dedicated successful-review timestamp. This uses the existing
sensor, not an extra sensor or a new polling loop. External automations
must check the same entry, readiness and a fresh, non-future confirmation;
a stale, restored, unknown or recovery value does not grant authority.

Keep the function in Advise while comparing the next morning with the actual
room target. See [Room settings](CONTROL.md#a-lower-target-at-night).

### LL. Savings and completed days

Open **Savings** the next morning. Yesterday may appear in a lighter,
preliminary bar while it is being finalized; today is explicitly still
running. The running totals and counters continue to use finalized days.

[![Synthetic comparable savings estimate with a preliminary day excluded from finalized totals](../dashboard/cards/daikin-planner-card/screenshot-beta4-savings.png)](../dashboard/cards/daikin-planner-card/screenshot-beta4-savings.png)

*Example comparison data, not a measured cost saving or solar attribution.*

Tank-follow calculations compare the same heat against the earlier fixed
temperature, account for standing loss, and separate the estimated spare
solar power used to heat the tank further. An unsuccessful, stale or
unconfirmed target change cannot book that estimated gain. The solar
forecast estimate is not metered PV or electricity exported. A retrospective
“What you could have saved” estimate is not a saving you already made.
![Current synthetic Daily Summary: whole-heat-pump electricity against baseline; missing live metrics stay blank](images/beta19/daily-summary-baseline.png)

![Current synthetic Reports: low-confidence weather-normalised split between DCM functions, outside them and whole heat pump](images/beta19/report-savings.png)

Reports keep known electricity even when comparable heat or savings evidence
is missing.

Check finalized days against the meter; keep costs blank where tariffs or
comparable evidence are absent.

![Current synthetic Building comparison: space-heating electricity is distinct from net heat delivered and thermal demand](images/forecast/building-today.png)

### MM. Read measured equipment evidence

The new opt-in [night heating diagnostics](NIGHT_EVIDENCE.md) compare observed
compressor starts, native counters, backup-heater transitions and measured
energy, defrost, hot-water events, modulation and water offsets. In Home
Assistant choose **Download diagnostics** for DCM: the on-demand JSON
`night_evidence` report covers today so far and the preceding seven local calendar days. It is not the Planner’s accepted-night learning progress and does not train the room model. Only
explicitly labelled matched equipment entities are read from Recorder; no
labels means no history query. This is not a nightly job, adds no sensors
and issues no hardware commands.

Check differences rather than treating one counter as automatically correct:
an observed zero baseline is required for a daily counter comparison,
midnight edges count once, repeated positive backup-heater reports are not
new starts, and missing measurements remain unknown. The short defrost and
DHW event reports retain actual edges between regular samples. A modulation
or offset association does not establish cause.

On the **Efficiency → Curve** tab, a fitted line is distinguished from live
advice, extrapolations are labelled, and the fitting error reports the water
temperature fit. Compare the actual setting in the unit; do not change a
curve just to agree with the fit.

[![Current Efficiency curve with model fit, extrapolation warnings and independent confirmation missing](../dashboard/cards/daikin-efficiency-card/screenshot-curve.png)](../dashboard/cards/daikin-efficiency-card/screenshot-curve.png)

*Synthetic fit on example observations: its water-temperature RMS error is not
a room-temperature forecasting error or evidence of a physical curve change.*

### NN. History, settings and recovery

This update also strengthens source identity during history import and
independent database writes, startup, unloading and handoff recovery.
Check that live data and old reports survive a restart and that pending
returns are visible rather than silently considered complete.

The native cards preserve unsaved settings during a brief disconnect for the
same administrator and installation; a different account or pump clears the
draft. Save and readback are serialized. No value should jump to another
installation. An unsupported per-function peak setting is not an enforced
physical power limit; it remains advice rather than silently changing the
current permission. Reconfiguration checks the selected bridge, sensor and
model rather than borrowing optional readings or the old tank volume.

Historic-only Reports use stored results instead of rebuilding the savings
ledger. Gaps in energy and runtime evidence do not get filled from an
unrelated later reading. On hybrids, electricity may be known while heat
and COP cannot reliably be attributed to the heat pump. Price and solar
inputs are counted only with matching intervals and identities. On the cards,
read 24-hour times, improved light/dark contrast, compact accessible labels
and mobile settings that preserve incomplete edits. An invalid value must
not become a partial save.

Check the right installation, a real old report and one ordinary non-control
setting. Compare before and after the update without deleting a database or
resetting your history just to test it.

## Check in beta.18

Keep native functions in **Off** or **Advise** while you check these new features. The
[beta.17 checks](#check-in-beta17) still apply. All changes are in the
[changelog](../CHANGELOG.md#200-beta18---2026-12-28).

| Test | Where | Can it change the pump? |
|---|---|---|
| [W. The new Planner look](#w-the-new-planner-look) | Planner & Control | Only **Undo** and **Pause DCM** |
| [X. Requests on time](#x-requests-on-time) | Planner → Today | Only when you approve |
| [Y. P1/P2 as reserve](#y-p1p2-as-reserve) | Planner → Control → Room | Only when you allow it |
| [Z. Prices and savings](#z-prices-and-savings) | Planner → Settings, Savings | No |
| [AA. Hot water and the sun](#aa-hot-water-and-the-sun) | Planner → Hot water | Only when you allow it |
| [BB. Automatic sooner](#bb-automatic-sooner) | Planner → Control | Only when you allow it |

**Little time?** Do W and Z. They send nothing to the heat pump as long as you only look.

### W. The new Planner look

**What is new:** every tab starts with one clear answer, and the details wait behind a line.
The button with the sliders at the top opens **Settings**.

| Looking for | Now under |
|---|---|
| The tab *Plan*, the graph per hour | **Today → Details → Hour by hour** |
| *Planner health check* and the prices of today | **Today → Details → Data and sources** |
| *Battery tonight* | **Today → Details → Hour by hour** |
| The hot-water week | **Hot water**, below the button **Extra hot water** |
| The tank target | **Hot water** |
| The best time | **Hot water → Details** |
| *Room start/stop* | **Control → Room** |
| *Smart hot water* | **Control → Hot water** |
| *Cheap-hours preheat* and *Efficient Heating Timing* | **Control → Heating at the right hour** |
| A function that is off or does not suit your model | **Control → Off or not for your model** |

| Today | Hot water | Savings | Control |
|---|---|---|---|
| [![Today with what the heat pump does, the day and what comes next](../dashboard/cards/daikin-planner-card/preview.png)](../dashboard/cards/daikin-planner-card/preview.png) | [![Hot water with the tank and next scheduled run](../dashboard/cards/daikin-planner-card/screenshot-hot-water.png)](../dashboard/cards/daikin-planner-card/screenshot-hot-water.png) | [![Savings comparison with one preliminary day excluded from finalized totals](../dashboard/cards/daikin-planner-card/screenshot-beta4-savings.png)](../dashboard/cards/daikin-planner-card/screenshot-beta4-savings.png) | [![Control with all nine functions Off in an unverified example installation](../dashboard/cards/daikin-planner-card/screenshot-control.png)](../dashboard/cards/daikin-planner-card/screenshot-control.png) |

1. Refresh the browser once after the update.
2. Open each tab and one line with details. Compare **Today** with the display of the heat pump.
3. Optional: **Undo** in the Logbook puts back one change, **Pause DCM** in Control puts back everything.
   The functions then wait a few hours.

**Tell us:** a text you do not understand, or something you could find before and not now.

### X. Requests on time

**What is new:** a suggestion shows until when it counts. A request from the plan stays open until
45 minutes before the plan ends. Preheating, coasting and the solar boost ask up to 1 hour before the start,
because a heat pump reacts slowly. DCM keeps your approval, checks everything again and sends the command
5 minutes before the start. Other requests still stop after 30 minutes. [All rules](CONTROL.md#checking-a-new-installation).

**Tell us:** a request that came too late to be useful, or an approval that was not carried out.

### Y. P1/P2 as reserve

**What is new:** when you have both Onecta and P1/P2, P1/P2 can take over *Room start/stop* and the
mild-weather guard while Onecta does not answer. It is off by default and needs its own permission.
[How it works](CONTROL.md#p1p2-as-reserve-when-onecta-does-not-answer).

**Tell us:** your bridge and whether the Logbook showed the switch to P1/P2 and back. Do not cause an outage to test it.

### Z. Prices and savings

**What is new:** choose your [Belgian electricity contract](BELGIAN_ELECTRICITY_PRICES.md) in Settings. With a fixed
price, *Heating at the right hour* looks for a verified improvement in COP
and electricity use, not a cheaper tariff hour. It still needs compatible
plans, heat arrival and an applicable power limit. **Savings** then compares
in kWh, because there are no cheaper hours.

The month in **Savings** counts the electricity of every finished day. Below it you read how many days have a known cost.
Days of the last two weeks without an amount are filled in within a few hours. On the day you choose another
contract the cost stays empty.

**Tell us:** your contract type and a price that differs from your bill.

### AA. Hot water and the sun

**What is new:** *Smart hot water* moves a run for the sun only when the sun carries at least a third of
it. Sun that would charge your home battery hardly counts. In the last hour before a moved run DCM looks
again, and puts your own time back when the reason is gone. [How it works](CONTROL.md#hot-water-at-the-best-hour).

A day with only small use, such as washing hands, now counts as a quiet day and no longer as an empty home.

**Tell us:** a run that moved without a clear reason, or did not come back.

### BB. Automatic sooner

**What is new:**

- The heating does not have to run before a function can get **Automatic**. Days that DCM already stored count.
- **Solar boost** can get **Automatic** at any time of the year. DCM no longer has to judge one of its own suggestions first.
  Right before each start it measures that the sun is really there. Until then it shows *Waiting for a sunny moment*.
- A power limit no longer blocks *Smart hot water*, *Solar boost* and *Heating at the right hour*. They may run
  while the heat pump and your usual house load together stay below the limit.

1. Open **Control** and read the line below each function that still advises.
2. Compare that reason with what you see at home.

**Tell us:** a function that keeps waiting for a reason that is not true.

## Check in beta.17

Keep native functions in **Off** or **Advise** while checking these new
features. The [beta.16 checks](#check-in-beta16) still apply.

| Test | Where | Can it change the pump? |
|---|---|---|
| [R. Planner readiness](#r-planner-readiness) | Planner → Today, Settings | No |
| [S. Zonneplan prices and sources](#s-zonneplan-prices-and-sources) | Planner → Today, Settings | No |
| [T. Battery tonight](#t-battery-tonight) | Planner → Today → Details | No |
| [U. Advice and notifications](#u-advice-and-notifications) | Control, Logbook, Efficiency | No |
| [V. Hot water and connection evidence](#v-hot-water-and-connection-evidence) | Hot water, Configure | No when inspecting |

### R. Planner readiness

Settings opens even before the first complete plan. Inspect **Today → Details → Data and
sources → Planner health check** for missing, stale and partial inputs. A qualified heat-loss estimate can support
a provisional steady demand without a learned thermal-storage model; this does
not imply a learned capacity or grant control. A continuously running pump need
not be stopped to train the model. Compare a selected hour with weather, solar,
price and comfort evidence. Missing data remains unknown, not zero.

### S. Zonneplan prices and sources

Follow [Connect Zonneplan One](#connect-zonneplan-one). Compare the active source
quote with Today and the time-weighted average in **Hour by hour** for your actual contract.
Wait for the next natural tariff boundary; an expired quote must not stay current.
Check the selected meter, PV, battery, EV and gas sources without adding duplicate
meters. Forecast gaps should be visible rather than fabricated. For PV planning,
configure a separate forecast source; Zonneplan measured PV is not a forecast.

[![Today with a verified active quarter price](images/zonneplan/zonneplan-planner-today-price-detail-nl.png)](images/zonneplan/zonneplan-planner-today-price-detail-nl.png)

### T. Battery tonight

Open **Today → Details → Hour by hour**. Compare the read-only overnight options with the observed capacity, reserve,
round-trip losses and household energy inputs. Both choices use the same end
stock; no battery or EV service is called. If required evidence is missing,
DCM explains why the comparison is unavailable. A verified price is not proof
of a future invoice or monthly demand charge.

### U. Advice and notifications

An Off function should not send proposed, moved or cancelled plan alerts;
actual action, approval, failure and restoration notices remain meaningful.
A fixed tariff does not have cheaper hours: optional efficiency advice can
remain but should not send cheap-hours plan notifications. In Efficiency,
mild-weather history estimates only avoidable excess heat above the room target;
postponed heat is not measured savings. Opposite Comfort trim advice waits two
configured cooldown periods unless the actual target changes; the advice-only
history resets on restart. Actual Ask, Automatic and protections are unchanged.

### V. Hot water and connection evidence

Compare recorded prospective hot-water forecasts with later observed outcomes;
future refills may refine mature inferred labels but must not revise an earlier
forecast. Inferred draw sizes are not direct tap measurements. ESPAltherma 1.x
with Onecta can supply the actual heating on/off field through a supported model
definition; 2.x can select a supported value through its web interface. Check
fresh independent feedback before granting any control; without it the affected
functions remain in Advise. No upgrade or physical test is required to view advice.

## Check in beta.16

The new tests below are read-only unless you explicitly authorize a qualified
native function. All earlier [beta.15 tests](#check-in-beta15) still apply.

| Test | Where | Can it change the pump? |
|---|---|---|
| [N. Room readings and learning](#n-room-readings-and-learning) | Planner → Today | No |
| [O. Multiple home batteries](#o-multiple-home-batteries) | Configure → Energy, Planner | No |
| [P. Extra hot water and learning](#p-extra-hot-water-and-learning) | Planner → Hot water, Control | Only with qualified control and permission |
| [Q. Onecta offset feedback](#q-onecta-offset-feedback) | Configure → Main and backup controller | No when inspecting |

### N. Room readings and learning

Compare the room in **Today** with **Details → Data and sources → Price, weather and heat pump details**. Both use the
same validated room reading and target. If the rest-of-day COP, cost or heat
estimate is blank, read the learning reason. The house model needs valid inputs
and three suitable compressor-off nights; a continuously running heat pump may
need longer. The Planner shows accepted-night progress and the minimum.
See [KK](#kk-night-warm-up-and-feedback). Do not stop a healthy heat pump to train the model.

### O. Multiple home batteries

In Home Assistant Energy, list each distinct battery once, with its own
charge/discharge statistics and verified capacity. In DCM Configure → Energy,
remove an existing single-battery SoC override so automatic pairing can use
fresh percent readings for the whole bank. A genuine whole-bank override is
still supported. For example, 4 kWh at 25% plus 8 kWh at 75% results in 12 kWh
at 58.3%, requiring 5 kWh to reach full. Missing capacity, incomplete history
or ambiguous inputs withhold battery-dependent solar allocation. DCM does
not charge or discharge home batteries.

### P. Extra hot water and learning

Native planning works without EMHASS or blueprints. Review the inferred warm
water use after normal showers and reheats; a temperature dip is not a measured
shower volume. Compare the next-day estimate with subsequent usage; historical
replays are retrospective, not proof of forecast accuracy.

With a Daikin Onecta schedule, **Hot water → Extra hot water** starts one extra run in Eco or Comfort. Press it when the
tank has room, check in the Onecta app that the run is there, and check after the run that your own schedule is back.

With the Extra hot water function independently qualified, begin in Ask and
supervise a normal temporary request only when you need hot water. Confirm
the device change and its return in Planner → Logbook and on the pump. The
request uses the native transaction, and the previous confirmed setting is
restored automatically when eligible; it does not need a second Ask approval.
A rejected, expired, changed, or ambiguous request must not overwrite an
external setting. If a return remains pending, check the device locally.
Keep Daikin's built-in disinfection and schedules enabled.

### Q. Onecta offset feedback

The linking dialog now distinguishes a real independent offset in K from an
absolute weather-dependent water setpoint. For this route a qualified
same-device offset reading or reviewed same-pump P1/P2 deviation is required.
Without it, stay in Advise; observation days can accrue and other functions
can qualify independently. Repeated changes to the weather-dependent target
are not a substitute for independent feedback.

## Check in beta.15

This is a fix release. Coming from an older version? Then also do the
[four tests of beta.14](#check-in-beta14) below.

| Test | Where | Can it change the pump? |
|---|---|---|
| [K. Room start/stop with ESPAltherma 1.x](#k-room-startstop-with-espaltherma-1x) | Planner → Control | Only when you allow it |
| [L. Why a function waits](#l-read-why-a-function-waits) | Planner → Control | No |
| [M. A room sensor you add later](#m-add-a-room-sensor) | Configure → home profile, Building card | No |

### K. Room start/stop with ESPAltherma 1.x

**What is new:** *Room start/stop* and *Smart hot water* got stuck on advice. You can now give
permission at any moment, a stop also counts while the heat pump pauses and names no mode, and
the tank volume comes from the indoor unit that Onecta names.

**You need** `Space heating Operation ON/OFF`. In ESPAltherma 1.x it is a value of
`sensor.althermasensors` (**Developer tools → States**); ESPAltherma 2.x has it as a separate
sensor. With only `I/U operation mode`, DCM now keeps Room start/stop and the mild-weather guard
on advice: the mode says what the unit heats, not that heating is switched off. Almost every model
has the on/off value: switch it on in ESPAltherma, and DCM suggests a connection
for review and commissioning
([#1671](https://github.com/elRadix/daikin_cycle_ml/issues/1671)).

**ESPAltherma 1.x does not need an upgrade.** Enable the value in your model definition file,
then build and upload the firmware again. In ESPAltherma 2.x, select it on the device’s web page.
If you choose to [upgrade to 2.x](https://github.com/raomin/ESPAltherma#coming-from-espaltherma-1x),
its browser installation requires an ESP32; ESP8266 boards must stay on 1.x.

Set a room sensor and the room temperature you want. Room start/stop needs 3 observation days; stored
days count. Switch off an automation from the *Room temperature start / stop* blueprint first: only one of the two may
control the heating.

1. In **Planner → Control**, set **Room start/stop** to **Ask** and give the permission it asks for.
2. Stay at home, approve one stop, and check on the heat pump that heating stopped.
3. Look at the time left in the Planner, and check that heating comes back.

A heat pump with a fixed water temperature keeps advice for the water offset, and Onecta cannot
change every tank target. DCM says so, and the other functions keep working.

**Tell us:** your indoor and outdoor unit, and whether the stop was confirmed.

### L. Read why a function waits

**What is new:** the cards showed *protected or stale* for every wait. Now you read the reason,
for example that heating has just started and DCM looks again after 15 minutes of steady running.

**Tell us:** a reason that is not clear, or that is still in English on a card in another language.

### M. Add a room sensor

**What is new:** without a room sensor, DCM uses the heat pump's own room value, often a fixed
20.0 °C. When you set a sensor, DCM now also takes its history for the earlier days. The heat
loss and the curve advice can change after the update.

## Check in beta.14

These were the new features of beta.14. Coming from an older version? Then also
do the [six tests of beta.13](#check-in-beta13) below.

| Test | Where | Can it change the pump? |
|---|---|---|
| [G. Onecta with ESPAltherma 1.x](#g-use-onecta-with-espaltherma-1x) | Configure → Main and backup controller | Only with Room start/stop allowed |
| [H. Comfort trim with P1/P2 alone](#h-comfort-trim-with-p1p2-alone) | Planner → Control → Comfort trim | Only when you allow it |
| [I. The size of your showers](#i-check-the-size-of-your-showers) | Planner → Hot water | No |
| [J. Today's electricity](#j-read-todays-electricity) | Building and Efficiency cards | No |

**Little time?** Do I and J. They send nothing to the heat pump.

### G. Use Onecta with ESPAltherma 1.x

**What is new:** ESPAltherma 1.x puts all values in one sensor (`sensor.althermasensors`).
DCM can now read there whether heating or a hot-water boost really switched. Before, the
screen said *Found, but no sensor confirms a change yet* and the functions stayed on advice.

1. Open **Configure → Main and backup controller** and check that heating and hot water
   show Onecta with `sensor.althermasensors`.
2. Set **Room start/stop** to **Ask** and approve one stop.
3. Check on the heat pump that heating stopped, and that the Planner says so too.

**Tell us:** your indoor and outdoor unit, and whether the stop was confirmed.

### H. Comfort trim with P1/P2 alone

**What is new:** a P1/P2 bridge can now send the water offset and confirm it without Onecta.
DCM reads the heat pump's own answer on the bus, so this also works when the internet is down.

> [!IMPORTANT]
> The bridge has to report raw bus messages and its control function has to stay on. On an
> EPRA12EAV3, turning that function off again gave warning **U8**. Read
> [what you need](CONTROL.md#comfort-trim-with-p1p2-alone) first.

1. Let the heat pump heat steadily, with no hot water running.
2. Change the water offset by 1 K on the heat pump's own control, wait 3 minutes and put it
   back. DCM only watches.
3. Open **Planner → Control → Comfort trim**. P1/P2 can now do it alone.

**Tell us:** your model and whether DCM saw the step. Only an EPRA12EAV3 was measured so far.

### I. Check the size of your showers

**What is new:** the tank sensor sits halfway up, so the first shower after a full reheat
showed as a hand wash and the next one got the heat of both. Each now gets its share after
the next full reheat. Your stored days are recalculated by themselves.

1. Take two showers after a full reheat.
2. After the next full reheat, look at their sizes in **Planner → Hot water**.

**Tell us:** a shower that is missing or far too small, with its time.

### J. Read today's electricity

**What is new:** the Building card shows heating and hot water apart. The percentage judges
heating only, so a disinfection run no longer reads as a house that uses far too much. The
Efficiency card does the same. On the day you update, the heating part can stay empty until midnight.

## Check in beta.13

These features came with beta.13. Coming from an older version? Then also
do the [nine tests of beta.12](#check-in-beta12) below.

| Test | Where | Can it change the pump? |
|---|---|---|
| [A. Controllers that choose themselves](#a-let-dcm-choose-the-controllers) | Configure → Main and backup controller | No |
| [B. The right model](#b-check-the-model-dcm-found) | Settings → Repairs | No |
| [C. Lower target at night](#c-lower-the-room-target-at-night) | Planner → Control → Room start/stop | Only with Room start/stop allowed |
| [D. Comfort trim without a gateway](#d-try-comfort-trim-without-a-gateway) | Planner → Control → Comfort trim | Only when you allow it |
| [E. More than one roof face](#e-add-up-your-roof-faces) | Configure → Energy | No |
| [F. Possible heat surplus](#f-fan-coils-and-zone-valves-is-the-heat-taken) | Performance card | No |

**Little time?** Do A and B. They take a few minutes and send nothing to the heat pump.

### A. Let DCM choose the controllers

**What is new:** DCM connects one Daikin Onecta unit, one P1/P2 bridge and one
ESPAltherma by itself when the match is certain. **Automatic** is the new default:
each function takes the best controller for its task, and the next one when that is
not available. The screen shows only the controllers that you have.

1. Open **Configure → Main and backup controller**.
2. Compare the list with what is in your home.
3. Leave the choice on **Automatic**, unless you have a reason to change it.

**Tell us:** a controller that is missing or belongs to another heat pump, and which
integrations you use. [How DCM chooses](CONTROL.md).

### B. Check the model DCM found

**What is new:** Onecta names your outdoor unit and ESPAltherma reads the indoor
unit. When both agree and DCM is set to another model, **Settings → Repairs** offers
to take over the right one in one step. Your history is kept.

**Tell us:** a wrong model, with the type plate of both units. Leave out the serial number.

### C. Lower the room target at night

**What is new:** Room start/stop can use a lower target at night. The Planner says when
the room should be warm again and estimates the electricity saved. It also stops
heating when the heat pump pauses by itself in mild weather.

1. Open the settings of **Room start/stop** and turn on the night target. Start
   with 1 °C lower.
2. Look the next morning at the time when the room was warm again.

**Tell us:** your heat emitter, the night target and how long the morning took.
[How it works](CONTROL.md#a-lower-target-at-night).

### D. Try Comfort trim without a gateway

**What is new:** Comfort trim adjusts the water offset by 1 K when the room stays
too cool or too warm. It used to need a gateway that signs its reports. With Onecta
and a P1/P2 bridge it no longer does: Onecta sends the change, and P1/P2 reads the
offset that the heat pump really uses.

**You need:** Onecta and P1/P2, or [P1/P2 alone](#h-comfort-trim-with-p1p2-alone). With other
controllers Comfort trim stays on advice, because nothing there reads the offset itself.

> [!NOTE]
> This part was tested on simulated heat pumps only. Be at home for the first
> adjustment, and write down your own offset first.

1. Set the function to **Advise**. It needs 14 days of observations. Stored days count.
2. Choose **Ask** and approve one adjustment.
3. Check the offset on the unit or in the Onecta app. Then press the button to
   restore your own offset, and check that it is back.

**Tell us:** an adjustment that was not confirmed, with your controllers and the
times. [What DCM does when something goes wrong](CONTROL.md#automatic-comfort-trim-on-a-new-installation).

### E. Add up your roof faces

**What is new:** an east and a west roof on one inverter, each with its own forecast
of the same integration, now add up. Before, the Planner used no forecast at all.

1. Add one Forecast.Solar entry per roof in **Settings → Devices & services → Add integration**.
   East has azimuth 90 and west 270. Give each entry only the watt peak of that roof.
2. Open the **Energy dashboard** settings, edit your solar production and tick both forecasts.
3. Open **Configure → Energy** and check that every solar meter is listed.
4. Compare the forecast of tomorrow in the Planner with your solar app.

### F. Fan coils and zone valves: is the heat taken?

**What is new:** the Performance card tells you when the water stays far above its
target. Often too few fans or valves are open. It is a hint: DCM does not drive fans
or valves.

**Tell us:** which fans or valves were open when you saw it.

## Check in beta.12

These features came with beta.12. The screenshots come from one real
installation: an all-electric EPRA12EAV3 with a 230 L tank, solar panels, a
home battery and a fixed tariff. They show the current card, with an example water use.
Your own values will differ.

| Test | Where | Can it change the pump? |
|---|---|---|
| [1. Hot-water week](#1-plan-your-hot-water-week) | Planner → Hot water | Only when you press **Save in Onecta** |
| [2. Best time for hot water](#2-let-dcm-find-the-best-hot-water-time) | Planner → Hot water | Only with Smart hot water allowed |
| [3. Tank target](#3-see-and-change-the-tank-target) | Planner → Hot water | Only when you press **Set** |
| [4. Room control](#4-stop-heating-when-the-room-is-warm) | Planner → Control | Only when you allow it |
| [5. Requests](#5-answer-a-request) | Planner → Today | Only when you approve |
| [6. Messages and Logbook](#6-get-messages-you-understand) | Planner → Settings, Logbook | An undo button in a message can |
| [7. Heating curve](#7-check-your-heating-curve) | Efficiency → Curve | No |
| [8. Live graphs](#8-follow-the-room-during-hot-water) | Efficiency → Live | No |
| [9. Daily runs and heat loss](#9-compare-daily-runs-and-heat-loss) | Daily summary, Building | No |

**Little time?** Do tests 1, 2 and 7. They show the most and change nothing
as long as you only look.

### 1. Plan your hot-water week

**What is new:** a week planner for the runs in your Onecta schedule. Blue is a
run, purple is when your home usually uses hot water. Tap a day to add, move
or remove a run and choose **Comfort** or **Eco**. When the same weekday runs
cold again and again, DCM proposes an extra run. When a run is not needed, it
proposes to remove it. Onecta stays in charge: nothing changes until you save.

[![Hot-water week with Tuesday open, schedule entries and the buttons to change, remove or add one](../dashboard/cards/daikin-planner-card/screenshot-hot-water-week.png)](../dashboard/cards/daikin-planner-card/screenshot-hot-water-week.png)

**You need:** a tank and the Daikin Onecta integration with a tank schedule.

Open **Hot water** and scroll to **Your week**, below the button **Extra hot water**.

1. Compare the blue runs with the schedule in the Onecta app.
2. Compare the purple blocks with when you really shower or do the dishes.
3. Optional: add one run, press **Save in Onecta** and wait for *Confirmed*.
   Check it in the app, then remove it again the same way.

**Tell us:** a run that differs from the app, or a proposal that makes no
sense for that day. Saving to Onecta still needs a supervised check on your own installation.

### 2. Let DCM find the best hot-water time

**What is new:** DCM compares every start time of the day on your own solar
power, the electricity price, the COP and how cold the tank will be. Every day
can have another best time. After a run, the same graph shows what it really
used from your panels, the battery and the grid.

[![Best time for hot water: the measured run of today next to the expected runs of tomorrow](../dashboard/cards/daikin-planner-card/screenshot-best-time.png)](../dashboard/cards/daikin-planner-card/screenshot-best-time.png)

In this synthetic example the measured run used 2.4 kWh, with an estimated 75 % from local solar and battery. Tomorrow’s alternative start is expected to use less electricity and cost less. Room-comfort timing is advice only; the schedule is unchanged.

1. Look at the line **Why** with the time of the next run, under **Hot water → Details**, before and after a run.
2. Compare the measured kWh with your own meter and solar app.
3. Want DCM to move the run? Set **Control → Hot water** to **Ask** first. It needs
   Daikin Onecta 6.2 or newer, and it puts your own time back after the run, or
   earlier when [the sun is gone](#aa-hot-water-and-the-sun).
   [How it works](CONTROL.md#hot-water-at-the-best-hour).

**Tell us:** a best time that would leave you without hot water, or a measured
run that is far from your meter. The split between solar, battery and grid is
an estimate.

### 3. See and change the tank target

The card shows the tank target and who decides it: the unit's own weather
curve, a temperature set by hand, or DCM. You can set another temperature and
give the unit its own curve back. For beta.19's separate, temporary **Automatic**
behavior and its safety checks see [II](#ii-tank-temperature-per-run-and-solar).

[![Temporary Automatic tank target confirmed, with weekly target bars and solar permission](../dashboard/cards/daikin-planner-card/screenshot-tank-target.png)](../dashboard/cards/daikin-planner-card/screenshot-tank-target.png)

1. Compare the target with the display of the heat pump.
2. A supervised manual change requires a qualified route and no conflicting
   controller or hygiene window. If you genuinely need a change, verify
   *Confirmed by the unit* and the return to your original setting.

> [!IMPORTANT]
> With ESPAltherma, a target can end by itself. Open the web page of
> ESPAltherma, **Settings → Experimental → Release a held target after**, and
> set `0` (never). With 240 minutes there, the unit goes back to its own curve
> 4 hours after the last command, also when that curve is warmer. The drawback of `0`: when Home
> Assistant stops, the last target stays. [More about this choice](CONTROL.md#tank-temperature-through-espaltherma-v2). DCM may reassert an eligible selected target
> only with the same verified ownership and safe activity/hygiene checks.
> Do not assume a released hold is still active; see [II](#ii-tank-temperature-per-run-and-solar).

### 4. Stop heating when the room is warm

**What is new:** **Room start/stop** (*Room* in the Control tab) works with any room sensor and without a
Daikin room thermostat. It switches space heating off when the room is warm
enough and on again when it cools. It learns from the last 14 days how fast
your room cools and warms up, so that it does not stop for a few minutes only.
A stop now also survives a restart of Home Assistant. You can also give it a
[lower target at night](CONTROL.md#a-lower-target-at-night).

[![Control tab with nine functions Off and their current status](../dashboard/cards/daikin-planner-card/screenshot-control.png)](../dashboard/cards/daikin-planner-card/screenshot-control.png)

**DCM controls** lists what DCM may change, **DCM advises** what it only tells you.
The label shows the mode: green is Automatic, blue is Advise and grey is off.

1. Connect **Space heating on/off** under **Configure → Main and backup
   controller**. DCM does this itself when there is only one possible match.
2. Set the function to **Advise** and read its reason for a day.
3. Then choose **Ask** while you are at home. Check on the unit that heating
   stops, that hot water still works and that heating comes back.

**Tell us:** your heat emitter (floor, radiators, fan coils), the times it
stopped and started, and the room temperature at both moments.

### 5. Answer a request

**What is new:** requests are at the top of **Today**, with a timer. A
request from the plan stays open while the plan is still useful, any other
request for 30 minutes. Without an answer nothing changes. An answered request leaves the
list and stays in the Logbook.

[![A request to switch heating off with 28 minutes left and the buttons Approve and Decline](../dashboard/cards/daikin-planner-card/screenshot-requests.png)](../dashboard/cards/daikin-planner-card/screenshot-requests.png)

*This request is an example on the same installation.*

### 6. Get messages you understand

**What is new:** **Settings** has a Notifications section: destination, kinds,
language and a test message. A message says what changed, with the temperatures
behind it, and opens your Planner card directly. A message about an automatic
change has a button to undo it.

[![Settings with the notifications: the kinds of messages, the language and the night setting](../dashboard/cards/daikin-planner-card/screenshot-messages.png)](../dashboard/cards/daikin-planner-card/screenshot-messages.png)

[![Logbook with one line per change confirmed by the heat pump, and per advice](../dashboard/cards/daikin-planner-card/screenshot-logbook.png)](../dashboard/cards/daikin-planner-card/screenshot-logbook.png)

1. Send the test message to your phone or Telegram.
2. Open the link. It must show the Planner card on the right tab.
3. Compare the **Logbook** with what the heat pump did. *Confirmed* means that
   the heat pump itself reported the change.

**Tell us:** a message you did not understand, or a button that did nothing.
Never post chat IDs or bot tokens.

### 7. Check your heating curve

**What is new:** one best-fit line through all your measured days, and a graph
laid out like the Daikin controller. The table tells you which point to change,
or to keep it.

[![Current example heating-curve model and the independently unconfirmed controller comparison](../dashboard/cards/daikin-efficiency-card/screenshot-curve.png)](../dashboard/cards/daikin-efficiency-card/screenshot-curve.png)

1. Compare **In the unit now** with your controller. Without a P1/P2 bridge you
   can fill the curve in below the graph. This writes nothing to the heat pump.
2. Change one point by 1 °C at a time and wait two days.

[See the full Curve tab](../dashboard/cards/daikin-efficiency-card/screenshot-curve.png).

### 8. Follow the room during hot water

**What is new:** the comfort graph shows how much the room cools during a
hot-water run, how long it should take to recover and how long it really took.
Graphs continue after a restart. Tap a line in the legend to hide it.

[![Comfort graph: the room lost 1.3 degrees during hot water and was back 16 minutes after the run](../dashboard/cards/daikin-efficiency-card/screenshot-room-recovery.png)](../dashboard/cards/daikin-efficiency-card/screenshot-room-recovery.png)

[See the full Live tab](../dashboard/cards/daikin-efficiency-card/screenshot-live.png).

### 9. Compare daily runs and heat loss

**What is new:** the **Duration** tab of the Daily summary shows every run as its
own block. Heat loss no longer counts moments when a reading was missing, and
the card says why a day is left out.

| Runs per day | Heat loss of the house |
|---|---|
| [![Every run as a block with its duration, and the total per day](../dashboard/cards/daikin-daily-summary-card/screenshot-duration.png)](../dashboard/cards/daikin-daily-summary-card/screenshot-duration.png) | [![Heating power per day against the temperature difference, with the fit and the days left out](../dashboard/cards/daikin-building-card/screenshot-heat-loss.png)](../dashboard/cards/daikin-building-card/screenshot-heat-loss.png) |

1. Compare the runs of yesterday with what you remember or with the graph of
   your meter.
2. After the update, some earlier days can disappear from the heat-loss graph.
   That is expected when their readings were incomplete.

### Also check after an upgrade

- **Observation days** are kept when you change a target, a limit or a
  controller. Days that DCM already stored count as well.
- **Hot-water history** is imported from what Home Assistant still has, up
  to eight weeks. An empty import retries; the selected probe and its eligible
  same-device aliases remain source-bound. The weekly pattern can change on
  the first day. Historical coverage is not a forecast score.
- **P1/P2 only?** Most functions no longer need ESPAltherma.
  [See which](CONTROL.md#which-functions-work-without-espaltherma).
- **Polish** is new, next to English, Dutch, French, German and Italian.
- **Prices:** open **Configure → Energy** if an amount is missing. For a fixed
  rate, confirm the currency of import and feed-in once. Earlier amounts can
  stay blank while the kWh stay visible.
- **Gaps** in Reports mean that no measurement was stored. A measured zero is
  shown as zero.

### Check hot water

1. Verify the tank volume and the probe reading. Keep the unit's own
   disinfection schedule on. It counts as a reheat.
2. Check **Hot water learning** after seven days with draws. A shower
   equivalent is 40 L of mixed water above reserve. Small draws can be missed.
3. Under **Forecast quality**, compare predicted and detected draws. A match may
   be 30 minutes early or late. A holiday or visitors lower the accuracy.
   Distinguish retrospective reconstruction from prospective, matured scores and
   compare only days with sufficient coverage and source continuity.
4. In a report, give the date, time zone, expected and real times, tank volume
   and mode. [Learning and limitations](LEARNED_HOT_WATER.md#hot-water-learning-v2)
   explains the estimates.

## Native control (NCO)

**Read the effective mode first.** For a first test, choose one function,
such as Comfort Trim, save **Advise** and watch its recommendations.
Check the connection, the limits and the reason on the page of the function. Saving a preference alone gives no authority to write.

| Mode | What to expect |
|---|---|
| Off | Default for new profiles. Monitoring continues. |
| Advise | Recommendations only. Compare them with local operation. |
| Ask | An eligible, authorized function waits for your approval. Stay present for the change and return. |
| Act / Automatic | Allows ongoing adjustments. Use it only after Ask worked well, and check the pump regularly. |

### Which functions can I test?

Tap a function in **Control**. Functions that are off are under **Off or not for your model**.
The line below the name says what DCM does or why it waits. Under **Connection** you see the
device and the observation days so far. **More info** shows what is controlled and what confirms it.
Reaching the observation days is progress toward a check, never permission.
Who controls your heat pump now is under **Checks and older automations**. Keep your existing
fallback available.

| Control before qualification (all Off) | Quiet Hours settings (hybrid, example) |
|---|---|
| [![All nine Control functions Off in an unverified example installation](images/control/guide/en-functions.png)](images/control/guide/en-functions.png) | [![Separate Quiet Hours profile with a local schedule and limits](images/control/guide/en-quiet-hours.png)](images/control/guide/en-quiet-hours.png) |

| Function | What to check in Off or Advise | If the function is blocked or stops |
|---|---|---|
| **Comfort trim** | Check the main or own room target, limits and a P1/P2 or Onecta offset in K, or a supported ESPAltherma v2 temporary water target in °C. | Check independent feedback and verify the original offset or water target on return. |
| **Hot water** (Smart hot water) | It moves the run to a better hour, for the sun only when the sun carries at least a third of it. Check reserve, disinfection and the exact schedule or boost. An ESPAltherma v2 RAM target, Onecta schedule move and mode boost have different checks. | Keep the local schedule. P1/P2 and Onecta mode boosts can use a fresh verified native plan, without EMHASS, with an independent equipment-enforced limit and readback. The EMHASS path still needs its verified tank interval. Verify the original schedule or target. |
| **Solar boost** | Check measured surplus, battery priority, peak limit and a single P1/P2 or Onecta heating target. With Onecta and P1/P2 together it needs no signed reports. It starts only when your energy meters show enough spare solar power in the last 10 minutes, counted after the battery. | Compare available power with the forecast. Verify the original target when the window ends. |
| **Heating at the right hour** (Cheap-hours preheat, Efficient Heating Timing) | With changing prices it looks for cheap hours. With a fixed price, also from a price sensor, it looks for hours with a better COP. It shares the heating target with Solar boost and Comfort trim: allow one of the three. | Review price coverage or measured COP and heat arrival. Check the target after the window. [Fixed-tariff upgrades](#existing-installation) need separate review. |
| **Room** (Room start/stop) | Check the room sensor, the *Space heating on/off* connection, minimum run and rest times and the frost limit. It works through Onecta or P1/P2 and needs no signed reports. With both, P1/P2 can be the [reserve](#y-p1p2-as-reserve). | Check local heating demand and the original state before changing owner. |
| **Mild-weather guard** | A hybrid on P1/P2 uses quiet mode. On other models DCM turns space heating off and on, with the limits of Room start/stop. Use one of the two. With Onecta and P1/P2, P1/P2 can be the reserve. | Confirm that heating or the original quiet option is back. |
| **Learning-phase guard** | A native guard pauses new adjustments internally. It has no Ask mode and sends no equipment command. | Wait for two fresh readings outside learning. Check linked automations separately for an imported guard. |
| **Heating-curve sync** | A verified P1/P2 split hybrid needs an explicit request, four independent point readings, a seven-day interval and sufficient write budget. | Check every curve point locally if confirmation fails. All-electric field settings are unsupported. Imported scripts have no Ask mode. |
| **Quiet Hours** | Verify a P1/P2 split hybrid, local interval, room comfort, outdoor threshold and time for a full hold. | Check the original quiet option and [review the schedule after upgrading](#quiet-hours). |

ESPAltherma v1 is read-only. Availability depends on the exact model and
operation. Check the [adapter matrix](roadmap/NC_CAPABILITY_MATRIX.md) and
[function checks](CONTROL.md#automatic-control-by-function) before any trial.

### Quiet Hours

**Quiet Hours** follows a Home Assistant local time window, for example
`22:00-06:00`. **Mild-weather guard** responds to cycling risk. Both use
the same selector. Room control, mild-weather guard and Quiet Hours cannot
control the installation together.

1. On upgrade, an enrolled schedule stays with the old owner until it has
   stopped and the original selector value is confirmed. Never force a handoff.
2. Open **Control** and tap **Quiet Hours**. Check the transferred
   interval, room target, switching margin, outdoor threshold and minimum hold.
3. Off stays Off. Other requests migrate to Advise. The new profile inherits
   no permission. Any later activation requires fresh qualification and
   separate authorization. Leave it Off or in Advise for this trial.

### Check the control route

1. Tap the function in **Control** and look under **Connection** for **Connections to review**. If feedback is missing
   or ambiguous, DCM cannot identify one independent reading. Leave the field
   empty if only a writable number appears. Use **Check connections**.
2. An administrator can open **Settings → Devices & services → Daikin Cycle ML
   → Configure → Main and backup controller**. It shows the main and backup
   controller of your home for heating and for hot water. Under **Connect a controller**,
   submit without a target to refresh. Verify the actual pump and zone or tank.
3. For P1/P2, check both the offset and bridge budget ages. Functions that the heat
   pump confirms itself need nothing more ([which ones](CONTROL.md)). For the other
   functions an installer must verify a trusted gateway that receives fresh bus
   responses independently of commands. A saved mapping, a retained MQTT value or a
   matching number cannot establish that. See the [required evidence](roadmap/NC_DEVICE_REPORTS.md).
4. Before initial enrollment, a reviewed Onecta offset can be eligible if
   the P1/P2 command route lacks budget or is unsupported, but its main-zone
   deviation reading still independently confirms the Onecta change. Alternatively,
   use a separate actual offset reading in K from the same registered Onecta device.
   A copied value, a temporary absolute target or ESPAltherma's water setpoint cannot
   verify an Onecta offset: that setpoint also moves with the weather. Without independent
   feedback, advice and valid observation-day counting remain available, but not control.
   An enrolled action or pending return stays on its original route. Never switch
   adapters to force recovery.

[![Comfort trim with the two connections that can confirm its change and the Check connections link](images/control/guide/connections.png)](images/control/guide/connections.png)

The observation days depend on the function: 3 for Room start/stop, the
mild-weather guard and Quiet Hours, 7 for hot water and solar boost, 14 for
Comfort trim and cheap-hours preheat. Stored days of the last 30 days count.
They stay when you change a setting or a controller. Only another heat pump or
main sensor starts again. Your own permission is always needed as well. See the
[connection walkthrough](roadmap/NC_COMMISSIONING.md#check-an-alternative-connection-before-pairing).

### Supervised Comfort Trim example

Only proceed with an administrator, a qualified installation, a reading that confirms
the change (see [test D](#d-try-comfort-trim-without-a-gateway)) and a way to restore the original value on the pump. If any check is missing,
stay in Advise. The values in these screenshots are examples.
Both questions are on **Today**, with a timer.

| 1. Review the change | 2. Verify and return |
|---|---|
| ![Approve a proposed change from zero to one kelvin](images/control/ask.png) | ![Independent confirmation and approval to return to zero](images/control/return.png) |
| Check the baseline and proposed adjustment before approving. | Check the device reading, approve the normal return separately and confirm the baseline on the pump. |

![Stop automatic control on the page of a function](images/control/stop.png)

Open the function under **Control** and press **Stop automatic control** to withdraw ongoing permission.
The picture shows Room start/stop; the button is the same for every function.
A [return can still be pending](images/control/guide/en-360-return.png).
Check the original value locally and wait for confirmation before
switching controllers. If feedback is missing, avoid repeated commands.
See [how to stop and recover](CONTROL.md) and the [device reporting guide](roadmap/NC_DEVICE_REPORTS.md).

## Connect EMHASS

**No EMHASS?** Skip this part. The built-in Planner works without it.

You need EMHASS 0.20.0 or newer and an electricity meter in Wh or kWh that measures only the heat pump.

1. Open **Settings → Devices & services → Daikin Cycle ML** and press the gear next to your heat pump.
2. Choose **EMHASS → Existing installation · one heat pump**.
3. Fill in the [EMHASS address](EMHASS_BRIDGE.md#which-address-do-i-use), the EMHASS API token and the meter. An `http://` address works inside a trusted home network; the traffic is not encrypted. Use a protected connection for access outside that network.
4. **Who makes the plan?** Choose **DCM** to only look at the EMHASS plan.
5. Press **Next**, check the loads and the meter, and press **Submit**.
6. Open **Planner & Control → EMHASS** after the next EMHASS run.

| Choose the connection | Compare planned and measured use |
|---|---|
| [![EMHASS setup menu for one pump](images/emhass/menu.png)](images/emhass/menu.png) | [![EMHASS plan next to the metered use in the Planner](images/emhass/matched.png)](images/emhass/matched.png) |

**Want the heat pump to follow the EMHASS plan?** Choose **EMHASS** at step 4. Then connect your EMHASS automation once and turn on
the functions under **Control**. The [EMHASS guide](EMHASS_BRIDGE.md#quick-start) shows every step.

**Do you see a broken chain?** DCM cannot reach EMHASS. Check the server, the certificate and the token.

![EMHASS connection warning](images/emhass/disconnected.png)

## Known limitations

- Offset-based Comfort trim, Solar boost and Cheap-hours preheat require qualified independent offset feedback.
  An Onecta absolute weather-dependent water setpoint alone is insufficient; an eligible same-device
  actual-offset sensor or reviewed same-pump P1/P2 deviation may qualify the respective route.
- With only P1/P2, Solar boost and Cheap-hours preheat need a reviewed raw bus
  connection and proof of offset changes in both directions. The heat pump must
  independently confirm every step and return; its absolute water target alone
  cannot establish that. Without that proof they stay on **Advise**. These paths
  still need field validation per installation ([#1651](https://github.com/elRadix/daikin_cycle_ml/issues/1651)).
- Comfort trim without a gateway was tested on simulated heat pumps only. With P1/P2 alone, one
  step of 1 K and back was measured on a real EPRA12EAV3, not a complete run. A temporary
  water target through ESPAltherma v2 still needs signed device reports.
- A held tank target can end when ESPAltherma releases it. Its timeout is on
  ESPAltherma's web page. DCM may reassert an eligible manual choice only when
  safe, and the automatic per-run adjustment has its own temporary ownership
  and verified return. See [II](#ii-tank-temperature-per-run-and-solar).
- Onecta control with ESPAltherma 1.x was tested with the readings of one real installation, but
  not yet with a real stop. Check the first one on the heat pump.
- With only `I/U operation mode`, and no `Space heating Operation ON/OFF` or P1/P2, Room start/stop
  and the mild-weather guard give advice only.
- Boiler handling for a heat pump with an external boiler now needs `Bivalent Operation` to report
  `ON`. This was not tested on a real installation with a boiler:
  leave the functions on **Advise** there.
- The return of a moved hot-water run when the sun is gone was tested with simulations, not yet seen on a real
  installation. It needs a plan of the last 30 minutes, enough hot water and at least 15 minutes before your own time.
- The switch to P1/P2 during a real Onecta outage has not been reported yet ([test Y](#y-p1p2-as-reserve)).
- *Heating at the right hour* and *Solar boost* ask only while the heating runs. When Home Assistant restarts between your approval and the
  start, DCM asks again.
- Smart hot water does not compare the cost when the prices of the coming hours
  are unknown. It then uses solar power and COP.
- **Changed from outside** in the footer can also appear after a change by
  Onecta or the unit itself. Check the Logbook for changes made by DCM.
- During unassisted heating, Efficiency and Reports can show [additional
  metered electricity](ENTITIES.md#22-runtime-and-energy) when the heat
  measurement is missing. This requires supported composite telemetry.
  Separate meters, hybrid operation and backup heating are excluded from
  this correction. Paired COP, Recorder totals and past reports stay unchanged.
- [Backup-heater runtime](https://github.com/elRadix/daikin_cycle_ml/issues/1476)
  can still be uncertain when water circulates without a measured temperature rise.
- Simulations cover representative installations. Firmware behavior, physical
  returns and competing controllers still need local verification. Previous
  live examples are not commissioning proof for another installation.
  Automatic removal of blueprint YAML is outside this trial.
- Hybrid fuel switching, pre-cooling and cooling dew-point control are unavailable.
  Onecta depends on cloud connectivity and its displayed call budget is estimated.
- Check [historical day boundaries](https://github.com/elRadix/daikin_cycle_ml/issues/1379)
  and [custom P1/P2 templates](https://github.com/elRadix/daikin_cycle_ml/issues/1138)
  if reports or freshness indicators look wrong. Historical totals are not rebuilt.

## Software verification and field checks

The candidate described here was qualified on exact
[beta source revision 1eaf9c8](https://github.com/elRadix/daikin_cycle_ml/tree/1eaf9c8655d1987e640d7f4b77991cc037a2f07b).
The software checks include upgrading public stable **v1.44.0** and restarting
on **Home Assistant 2026.12.4** in an isolated lab, with representative
Onecta, P1/P2 and ESPAltherma v2 simulations. History, Recorder persistence,
pending control returns and old blueprint YAML were preserved as appropriate.
Restoring the complete offline synthetic pre-beta fixture also allowed the
old integration and its blueprints to load again.

This is software qualification, not proof of physical device behavior,
real-house forecast accuracy or a live Home Assistant native backup/API restore.
Hardware field checks remain outstanding and can follow a public prerelease.
No device, authorization, disinfection, readback or recovery gate is relaxed.
Keep **Act / Automatic** off until your own installation qualifies it.
Unattended production control and automatic blueprint removal are not
qualified by these results.

## Going back to stable

1. Stop authorized functions. Confirm all returns and local schedules on the pump.
2. Restore the **full pre-beta backup** from **Settings → System → Backups**.
   Installing an older integration over the new database can leave incompatible
   tables. Tank history may contain a private recovery journal after an interrupted import; direct in-place downgrade is unsupported.
   A full restore also reverses other HA changes since the backup.
3. Verify heating, hot water, readings and controller ownership after restart.
   Your restored legacy configurations may again be active. Confirm local
   schedules and stop competing writers before testing a change. The lab tested
   an offline full synthetic configuration/DB restore; it did not test the
   native Home Assistant backup API on your installation.

## Reporting a problem

[Open an issue](https://github.com/elRadix/daikin_cycle_ml/issues/new/choose)
with `[2.0.0-beta.19]` in the title (or your actual installed version). Include your HA version, model, adapter,
firmware, previous version, new or migrated setup, effective mode, time zone,
steps, expected result and actual result. For EMHASS, add the mode and interval.
Review screenshots and [diagnostics](DIAGNOSTICS.md) before sharing. Remove
tokens, addresses and personal details. Never post credentials or full backups.
