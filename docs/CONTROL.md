# Who controls my heat pump?

```mermaid
flowchart TD
    A["Open Planner → Control"] --> B{"Do you want DCM to make changes?"}
    B -->|No| C["Leave native control Off or use Advise"]
    B -->|Yes| D{"Pairing, feedback and ownership verified?"}
    D -->|No| E["Check Control readiness"]
    D -->|Yes| F{"How should changes be approved?"}
    F -->|Individually| G["Ask · approve change and return separately"]
    F -->|Ongoing| H["Act · authorize adjustments and returns"]
    G --> I["Verify the result on the device"]
    H --> I
```

[Add Planner & Control](../dashboard/cards/daikin-planner-card/README.md#installation)
and select your heat pump. **Today** and its details work without EMHASS.
Native control (NCO) starts **Off**. **Advise** shows recommendations.
Neither mode issues native commands. Check your pump’s local schedule before upgrading.

## I upgraded Comfort Trim and the old automation is disabled

Keep the old automation disabled. Open **Planner & Control → Control**.
Look at the installation status and the **Comfort trim** row. If the
chosen mode is **Automatic** and the current mode is **Advise**, DCM can
show advice but makes no Comfort Trim changes. **No connection chosen yet** means
the card has no confirmed route to show.

1. **Which sensor should I choose?** Open **View settings → Connections to review**.
   The Onecta number sets the offset. It cannot verify itself. If no
   independent reading is listed, leave the selection empty. Use **Check
   connections** and choose your pump, **Configure → Main and backup
   controller → Connect a controller**. Check the device, main zone,
   reading and age. Submit without a target to recheck. Confirm a connection
   only if it belongs to that physical pump. Authorization is separate.
2. **Can ESPAltherma check my Onecta offset?** A calculated difference,
   an absolute water setpoint or a copied value cannot qualify Onecta. A reviewed
   P1/P2 bridge on the same heat pump can supply the actual main-zone deviation.
   A separate registered offset reading in K from the Onecta device is also eligible;
   the writable number is not evidence. [See the offline comparison](roadmap/NC_COMMISSIONING.md#can-espaltherma-verify-the-onecta-offset).
   A supported ESPAltherma v2 RAM target has its own independent checks.
   An experimental passive study is also available under **Configure → Onecta
   offset observation**. Copy your actual two-point main-zone heating curve and
   water-setpoint limits from the unit (not DCM's learned curve). Explicitly
   confirm that the selected Onecta number controls the physical pump and main
   zone whose local ESPAltherma telemetry DCM reads. The exact main water
   setpoint, outdoor sensor, actual operating mode and defrost must
   all be available on the configured MQTT device, either as individual v2
   entities or as canonical attributes in the configured combined sensor. With
   automatic source selection, an inactive or different-device combined packet
   never refreshes individual readings. The offset and mode must
   also be available on the linked Onecta main zone.

   DCM passively watches already-occurring visible ±1 K offset changes, never
   sends an offset command for the study, and compares the residual before and
   after each change. Each side requires three distinct, synchronized local
   reports within five minutes (each local reading no older than 120 seconds
   at collection; maximum 30-second separation). A changed source, invalid
   curve, limit/end-point, stale reading, defrost or non-heating mode,
   another visible transition or unexpected residual leaves the step unconfirmed.
   Quiet mode is no condition, and its reading is optional. Reports that still show
   the old setpoint just after the step are skipped.
   Forward and return observations are scored separately. The setup page shows
   correlation and unconfirmed counts since reload, and what blocks a reading at this moment; nothing is persisted in the
   ML database. No new entities are created. Disable the study if physical
   curve settings change and enter their actual new values before restarting.

   **This is not a commissioned control route.** Onecta may optimistically echo
   the requested number, ESPAltherma's raw outdoor sensor may differ from the
   controller's filtered temperature, and a user-entered curve may go stale.
   A coincident external change can mimic the requested residual step. Even a
   perfect correlation does not qualify Ask/Auto, confirm a command or return,
   or credit savings. A future route needs supported independent applied-offset
   readback, or independently established contemporaneous physical curve/input
   evidence plus command-specific qualification; the existing gates remain.
3. **Have the observation days started?** Look for a start date and a last valid
   observation. The first valid measurement starts the counter of every
   function, also when it is off or has no connection yet. Days stay when
   you change a target, limit, mode or controller, and after a pause. Time
   without valid measurements is not added. Only a different heat pump or
   main sensor starts again.
   Measurements that DCM already stored count too: days in the last 30 with at
   least six heating hours that have a room and outdoor temperature, or days
   with hot water for the tank functions. DCM uses the longer of the two counts.
   It replays those hours with your current settings to see whether a proposal
   was still justified an hour later. How many days a function needs depends on
   what it predicts:

   | Function | Days |
   |---|---|
   | Room start/stop, Mild-weather guard, Quiet Hours | 3 |
   | Smart hot water, Solar boost | 7 |
   | Comfort Trim, Cheap-hours preheat | 14 |

   A completed window still needs a scored outcome, a backtest, current
   checks and permission. Solar boost needs no scored outcome: it measures the
   sun before each start. Building heating days and finalized history
   are separate.
4. **How do I stop?** An administrator can use **Stop automatic control**
   for an enrolled automatic adjustment. In Ask, review the return
   separately. Watch for a verified return. If recovery is pending,
   check the original value locally before continuing. Never start a second
   controller to clear a warning.

DCM can recognize preferences from Comfort Trim 1.5.3. Linked automatic
commissioning checks the loaded and saved 1.9.3 source. Importing values
cannot verify that source. Read the [commissioning guide](roadmap/NC_COMMISSIONING.md#automatic-checks-in-planner--control)
before changing modes.

### Example screens

The screenshots are in English and come from one real installation. A user who is not an
administrator sees the same page without the buttons.

| Screen | Light | Dark |
|---|---|---|
| Phone | [Light](images/control/guide/en-360-light.png) | [Dark](images/control/guide/en-360-dark.png) |
| Desktop | [Light](images/control/guide/en-1040-light.png) | [Dark](images/control/guide/en-1040-dark.png) |

![Comfort trim with the P1/P2 and Onecta connections that can confirm its change](images/control/guide/connections.png)

**Show more info by default** remembers the choice per user in
the current browser when local storage is available. **Take a tour**
and the **Support summary** are under **Settings → Help**. Review the text and choose **Copy locally**. A null value means
the report cannot establish that fact. This preview is separate from the
full diagnostics download. Nothing is sent automatically.

### Understanding the other cards

| Question | Where to check |
|---|---|
| Was performance lower than expected? | In Efficiency check the measured operating conditions and duration. In Performance compare the same operating mode, outdoor temperature and leaving-water temperature. A learned limit and a datasheet reference have different sources. |
| Why is the building model still learning? | In Building check valid heating days and fit quality. Wait for more representative heating days with usable sensors. |
| What needs attention today? | Expand **Why today?** in Daily Summary for up to three observations. Device and observed defrost counts may overlap. |
| Did the plan save money? | Compare measured energy and coverage in Reports with Savings. A forecast, a calculated baseline and a verified comparison are different. Missing comparable periods leave the result inconclusive. |
| Who scheduled tank heating? | In Hot water compare the Daikin schedule, proposed timing and observed reheats. A temperature setpoint alone cannot prove a heating run. |
| Is EMHASS controlling the pump? | In Settings, export only means there is no linked plan. With a bridge, inspect the EMHASS plan time, metered intervals and power requests. Check Control for actual permission and independent confirmation. |

### How to check the explanation with a new user

Open [the English exercise](comfort-trim-check.html) from a local checkout
with the images folder in place. Ask a new participant to select **Start
the five seconds**. The first screen disappears automatically. Record who
is adjusting Comfort Trim, what DCM can do now and the next step before
offering hints.

The participant can then inspect both screens to find the required sensor,
explain whether ESPAltherma can verify the offset, interpret the observation
period and locate the stop action. Compare the answers with the examples.
Score recall out of three and the follow-up questions out of four. Record
any unclear or missed item separately. A repeat after an interruption
counts as practice.

**Download scores** saves only the scores by topic, repeat flag, exercise
number, language, viewport and exposure time locally. Written answers stay
in the tab and are cleared after scoring. There is no automatic upload.
Browser tests check the timer and export. Human comprehension and physical
commissioning require separate evidence.

## Before you start

[Check the capability matrix](roadmap/NC_CAPABILITY_MATRIX.md) for your function,
adapter, target and return conditions. Record model and firmware for each trial.

**New to DCM?** Start with the built-in Planner and native **Advise**.
You can monitor and plan without installing any automation. In **Today → Details → Hour by hour**, tap
the function name, or use **Hot water → Open Control**. Choose the function,
save its advice preferences and verify the effective mode. Existing automation
details appear only for linked installations. If a function
needs an existing profile that you do not have, leave it off.

## Automatic control by function

```mermaid
flowchart TD
    A["Choose a function in Control"] --> B["Save Ask or Automatic"]
    B --> C{"Learning guard?"}
    C -->|Yes| D["Check the learning signal"]
    C -->|No| E["Verify device, feedback and readiness"]
    D --> F["Administrator authorizes this function"]
    E --> F
    F --> G{"Device action needed?"}
    G -->|No| H["Monitor or pause new adjustments"]
    G -->|Yes, Ask| N["Approve or decline the shown change"]
    N --> I
    G -->|Yes, Automatic| I["Send one bounded change"]
    I --> J{"Fresh device confirmation?"}
    J -->|Yes| K["Hold until release or Stop"]
    K --> L["Return and verify the original value"]
    J -->|No| M["Block further commands and review locally"]
```

Start in **Planner & Control → Control** as a Home Assistant administrator.
The [function list](images/control/guide/en-functions.png) separates the
requested mode from the effective mode. The adapter line indicates whether
DCM has active control. Press a function
to check the last decision and available evidence, and see
the matching controls and feedback on this pump.
Pick one function, check its limits and save **Ask** or **Automatic**. This only requests control.
Refresh the profile to see the target and feedback. Confirm **Authorize
automatic control** for that function once the checks pass. Comfort Trim has
its own confirmation in the Control panel. No blueprint import is needed.

**Ask** uses the same checks and authorization as Automatic. Each new change
then waits in the function's panel with the exact service call. **Approve**
sends it, **Decline** skips that proposal. A new window or plan makes a new
proposal. Returns after **Stop** run without a new question. The learning guard sends no
commands and has no Ask mode. For **Comfort Trim**, select **Ask** even on
a new installation. Wait until DCM shows it is ready. Approve the exact
adjustment and its normal return separately in Control. Declining a proposal
does not authorize Act. A verified return ends that one adjustment.

| Function | What Act does | What to verify |
|---|---|---|
| [Comfort Trim](#automatic-comfort-trim-on-a-new-installation) | Adjusts the heating offset or RAM water target | Main or own room target, limits and return budget |
| [Room start/stop](#room-startstop-with-your-own-room-sensor) | Stops space heating when the room is warm and starts it again, through the main or backup controller | Main room sensor, main or own room target, heating on/off connection and frost limit |
| Mild-weather guard | Holds the heat pump back when it is mild and the room is warm enough. A hybrid on P1/P2 uses quiet mode. On other models DCM turns space heating off and on again, with the same limits as Room start/stop | Quiet-mode support, or a *Space heating on/off* connection through Onecta or P1/P2. Use this or Room start/stop, not both |
| [Quiet Hours](images/control/guide/en-quiet-hours.png) | Selects quiet operation inside a local time window and restores the original option | Verified P1/P2 hybrid, room comfort, outdoor threshold and time for a complete hold |
| Learning guard | Pauses new native adjustments during curve learning | Two separate fresh readings outside learning allow adjustments again. It sends no equipment commands. |
| Smart hot water | Moves the Onecta hot-water block to the best hour of the day, or runs a bounded boost | **Move** needs Daikin Onecta 6.2 or newer with its refresh button enabled ([how it works](#hot-water-at-the-best-hour)). Choose **Extra** for a boost. P1/P2 and Onecta mode boosts can use a fresh verified native plan with an independent equipment-enforced limit and readback; the optional EMHASS path still needs an authorized tank interval. Check reserve and disinfection clearance. |
| Solar boost | Raises the selected heating target during verified surplus. Right before the start, your meters must show it: export plus battery charging, minus import and battery discharging, over at least 10 minutes | PV forecast, battery priority, peak limit and a single eligible heating target |
| Cheap-hours preheat | Shifts heating within an eligible window and returns at its end | Dynamic prices or a separately qualified fixed-rate efficiency window (also a price sensor that lists one rate for a whole day), measured house plan and comfort checks |
| Heating curve sync | Writes changed curve points in a safe order, confirming each before continuing | Supported P1/P2 hybrid, explicit gateway request, four independent readings, seven-day interval and sufficient budget. The native profile leaves the offset untouched. |

### Tank temperature that follows the weather

Some installations let the heat pump work out the tank temperature from the
outdoor temperature. It then ignores a fixed target from the P1/P2 bridge, and
the bridge reports no error. DCM recognises this when ESPAltherma shows a target
with decimals that lies on the curve in the field settings. It then uses the
next controller. Choose hot-water boost, or set a fixed tank temperature at the
unit if you want DCM to change the target through P1/P2.

### Which controllers DCM connects by itself

You do not have to connect a controller when there is only one possible match.
DCM saves the connection itself when all of this is true:

- Home Assistant has one Daikin Cycle ML heat pump.
- There is one control for the operation, and one reading that confirms it.
- The controller belongs to the heat pump DCM reads. DCM knows that for its own data
  source, and for a controller you confirmed yourself: once you connect one operation
  of a P1/P2 bridge or an Onecta unit, DCM adds the others. With one Daikin heat pump
  in Onecta (one unit with its main zone or tank), DCM suggests it as a candidate,
  as it does the only ESPAltherma. Confirm that these really connect to the same
  physical pump. Matching models or temperatures and local uniqueness are not
  independent proof. Different model reports leave the choice to you.

Without a P1/P2 bridge this gives, for heating and hot water alike:

| Found in Home Assistant | Main controller | Backup |
| --- | --- | --- |
| Onecta and ESPAltherma v2 with controls | Onecta | ESPAltherma v2 |
| Only ESPAltherma v2 with controls | ESPAltherma v2 | none |

Each function uses the [best controller for its task](#choose-adapters-for-heating-and-hot-water),
or the order you choose under **Configure → Main and backup controller**. A connection you make yourself is never
replaced. One you disconnect stays away until you connect it again.

That screen shows only the controllers your home has, and the first of those is the main
one. Opening it connects at once what is certain. You can choose a main and a backup
controller where your home has more than one. A
connection is not permission: you still allow each function in **Control**.

### Which functions work without ESPAltherma

A P1/P2 bridge is enough, with or without Onecta. DCM reads the heat pump's own
answer on the bus, not the setting the bridge sent. On an EPRA12EAV3 that answer came
within 2 seconds.

| Operation | What confirms it |
| --- | --- |
| Heating on/off | The main-zone valve and the bridge switch agree. A unit without that valve, such as the EVLQ hybrid, uses its heating-active value (`Climate_Active_Q4`) instead. This was measured on an EPRA12EAV3, not yet on a hybrid |
| Heating offset sent by Onecta | P1/P2 reads that same offset on the bus |
| Heating offset sent by P1/P2 | The reviewed raw S1 answer reports the requested offset and two matching water targets after a steady baseline, within 30 seconds; prior evidence of both step directions is required. A coincidental weather change alone is not confirmation |
| Hot-water boost | The tank mode the heat pump reports |

#### When P1/P2 entities belong together

The bridge puts its own name in every MQTT unique ID, for example
`P1P2MQTT_bridge0_S1_LWT_Setpoint_1`. It names its MQTT devices separately, for
example `HC_LWT`, `HC_Mode` and `HC_Bridge`. DCM combines a control, its feedback
and the write budget only when all of this is true:

- They have exactly the same bridge name in their unique IDs.
- Their devices have exactly one and the same name before `_LWT`, `_Mode`, `_DHW`,
  `_Bridge` or `_FieldSettings`.
- They belong to the same MQTT entry in Home Assistant.
- With P1/P2 as the data source, all of this also matches the water setpoint you
  selected. That is `LWT_Setpoint` of the heat pump (`S1`) or the fixed `Abs_Heating`
  setpoint (`S0`), on the `_LWT` device.

Without P1/P2 as the data source, the device name must be the bridge name, such as
`bridge0_LWT`. The same rules decide which tank target and disinfection settings of
the bridge DCM uses, and which bridge confirms an Onecta change.

A connection disappears when one of these no longer matches: another sensor is
selected as the water setpoint, that sensor is disabled, the bridge is renamed, or
the entities move to another MQTT entry. DCM then sends nothing through that
connection. Correct the selection, or connect it again under **Configure → Main and
backup controller**.

The starting value is stored with each offset command, but a restart discards transient
raw proof. DCM does not reconstruct missing pre-command evidence from matching state
values. Unconfirmed commands remain pending, and the original setting is restored
when supervision is lost for 30 minutes where the setting still belongs to DCM.

The Control tab shows the last command as *Sent*, then *Confirmed by the heat pump
after N s*, with the source.

### Without P1/P2: Onecta and ESPAltherma confirm each other

Without a bridge, DCM uses what ESPAltherma reads from the heat pump itself to confirm
an Onecta command, and the other way round where a reading exists:

| Operation | Main controller | What confirms it |
| --- | --- | --- |
| Heating on/off | Onecta | ESPAltherma's space-heating bit |
| Heating offset | Onecta | A separate actual offset reading in K from the same registered Onecta device, if present. ESPAltherma’s main-zone water setpoint also moves with the weather and cannot confirm the offset. Without that independent reading, the offset functions stay on advice |
| Heating target | ESPAltherma v2 | ESPAltherma's own reading of that target |
| Hot-water boost | Onecta | ESPAltherma's powerful hot-water bit |
| Hot-water schedule | Onecta | The schedule Onecta reads back |
| Hot-water target | ESPAltherma v2 | The tank setpoint the heat pump reports |

ESPAltherma v2 has no control for heating on/off. With only ESPAltherma, Room start/stop
needs Onecta or a P1/P2 bridge.

### Functions your heat pump cannot use

DCM keeps a function off and says why when the model cannot run it:

- **Heating curve sync** and **Quiet Hours** write settings that only hybrids
  (EVLQ and EJHA) take over from P1/P2. Most or all all-electric models ignore them, while the
  bridge shows them as done.
- **Smart hot water** needs a tank.

Your saved settings stay. The function becomes available again when you change the
model or the hot-water setting in DCM.

### Room start/stop with your own room sensor

You do not need a Daikin room thermostat. The room temperature can come from
any sensor you selected in DCM, such as Loxone, KNX or Zigbee. It aims at your **main room target**, which you set once under
**Configure → Device**: a thermostat, a helper or a fixed number. Choose **Own
target** in the function's settings for another temperature. DCM does not follow the reference
temperature of the home profile: without a real setpoint it changes nothing.

1. Open **Configure → Main and backup controller → Connect a controller**.
2. Choose **Onecta · Space heating on/off**, **P1/P2 · Space heating on/off** or
   both, one after the other. Only the main zone is offered.
3. Choose the order under **Heating on/off: choose main and backup**.

With ESPAltherma, it has to report *Space heating Operation ON/OFF*. The *I/U operation mode* alone is
not enough: it says what the unit heats, not whether heating is switched on. Almost every model has
the on/off value: in ESPAltherma 1.x enable it in your model definition file and build and upload
the firmware again; in 2.x select it on the device’s web page. An upgrade is not required. Once valid
feedback arrives, DCM suggests a connection to review and commission. When both are there,
heating counts as stopped only when neither says it is on. DCM uses it to check that heating really stopped, because it reads the heat pump itself. This
value is only sent when it changes. DCM accepts an older value while the same
ESP32 still sends other measurements, and refuses it when the ESP32 is silent.

For P1/P2, check on your unit that hot water keeps working while `Altherma_On`
is off. If it does not, use Onecta.
On an EPRA12EAV3 it did: the tank kept warming, and Onecta showed the same change
within seconds.

#### P1/P2 as reserve when Onecta does not answer

Without a reserve, a stop that went through Onecta can only end through Onecta. If you connected both, you can allow
P1/P2 to help out. This is off by default.

1. Set the function to Ask or Automatic through Onecta and authorize it.
2. Open its settings, tick **Both connections control the same heat pump** and press **Allow P1/P2 as reserve**.

- P1/P2 takes over after 10 minutes without Onecta, and only when it answers and the heat pump confirms the current
  state. Heating that DCM switched off can then come back on, with the same rest and run times.
- A change always belongs to one connection. DCM goes back to Onecta after 30 stable minutes with no change open, or
  after 10 minutes when P1/P2 itself stops answering.
- The logbook, a notification and the card say which connection is in use. When neither answers, DCM sends nothing.
- **Stop the reserve** goes back to Onecta at once. New settings need a new permission.
- The bridge must already accept commands: DCM never turns its control on or off. Hot water, the water temperature and
  the heating offset never use this reserve.

DCM learns how fast your room cools and warms up from the pauses and heating runs
of the last 14 days. It measures this in the room itself, so it fits floor heating,
radiators and fan coils without a setting. DCM does not stop yet when most of them
show one of these:

- The room would be below the start limit again before the minimum rest is over.
- The next run would be shorter than the minimum run. Short runs wear the compressor.

The function then says why, and from which temperature DCM does stop. A room that is
1 °C over the stop limit always stops. With fewer than three pauses or runs DCM
follows only your settings. A run right after hot water does not count, because the
water is still hot then. A slow home, such as one with floor heating, normally stops
at your own limit.

#### A lower target at night

In the settings of the function you can turn on **Lower target at night**. Fill in
the night target and two times. It is off by default, and your observation days stay
when you turn it on. You can change it while the function keeps running.

- DCM steers to the lower of the two targets from the first minute of the night. The
  minimum run and rest times, the turnover limit and the frost limit stay as they are.
- In the morning the day target counts again from the time you chose. To be warm at that
  time instead, turn on **Room warm at that time**. DCM then starts earlier, by the time your
  room needs from its temperature of that moment: at most six hours, and usually earlier in a cold
  week than in a mild one. It measures this in the last heating runs, and needs three of them. Until
  then the day target returns at the time you chose. The usual margin around the target stays.
  DCM also looks at how the morning went. Was the room warm too late, then the next night starts
  earlier, at most 30 minutes at a time. Was it warm more than 20 minutes too early, then the next night
  starts 10 minutes later. A warm-up becomes at most twice as long as measured, or half as long. A
  morning with hot water in between, a restart or no heating changes nothing.
  Losing control authority or replacing the followed source also invalidates the interrupted observation. Under **More info** the
  Planner shows when the room was warm the last time.
  A thermostat that you follow may have a night target of its own: DCM then counts with the target
  that it saw by day. DCM does not raise that thermostat itself. Let it follow the sensor **Night target
  active**, which goes off when the warm-up starts. DCM remembers the daytime target only for
  the same followed source. A changed thermostat starts with its own target until a daytime
  reading is available. Warm-up takes real elapsed minutes: a repeated clock time uses its
  first occurrence, and a skipped time moves to the first valid minute. Once the night signal
  has gone off for the warm-up, a clock correction or repeated hour cannot activate it again in
  that same night.
- Without that option, under **More info** the Planner says how long the
  warm-up takes in your home, so that you can choose the time. It also estimates how much
  electricity the lower target saves in a night in which heating can stay off. DCM needs
  at least three earlier pauses and heating runs for this, and for the saving a heat loss
  that it could measure. The estimate assumes that warming up needs no hotter water.
- Comfort trim does not make the water warmer while the night target counts.

Does another system, such as Loxone or KNX, control your rooms? Do not lower those
rooms by the clock. During a heating run their valves would close while the heat pump
still makes heat. Use the binary sensor **Night target active** instead. It turns on
once heating is off, and stays on until the morning. It is disabled at first: enable
it under the entities of DCM. There is an example in [Recipes](RECIPES.md#a-night-target-for-rooms-of-another-system).
DCM does not change those rooms or valves itself. For an explicitly disabled night
schedule, the existing Control sensor exposes `native_control.room_night_disabled`
and `native_control.room_night_confirmed_at`. Only a fresh non-future review
timestamp from the same entry, `settings_status` ready and explicit `true`
qualify this evidence. A routine Control sensor report does not renew the
timestamp. Missing, stale, restored, deferred or recovery evidence must not
be interpreted as permission or a new night phase.

The Planner shows the step under *Room start/stop*: the time at which the night
target starts, that it waits until heating is off, or that it counts.

In cold weather the night target does not count. From 0.5 °C below the turnover limit
heating runs on, so DCM keeps the day target and **Night target active** turns off. That holds
until the morning, also when it gets milder again: the outdoor sensor sits on the heat pump, so it drops
at each start and recovers after it. A value that is back above the limit within two minutes does not
count. The next night, or other night settings, start afresh. The day plan does the same with the forecast. With **Only stop in mild weather** off, the night target
always counts.

In mild weather the heat pump may turn its own compressor off before the minimum run is
over, because the water gets too warm. Heating is still on then, and the compressor starts
again a little later. DCM uses such a pause to stop heating when the room is warm enough.
That cuts no run short. Without a stop the next run would be short as well, so an expected short
run or a room that is already cooling does not hold back this stop. A rest that would be too
short, and hot water within the hour, still do.

DCM only ends a stop that it started itself. It never turns on heating that you
or another system turned off. A stop ends when one of these is true:

- The room is colder than the target minus the margin, after the minimum rest time.
- It gets colder outside than the turnover limit, after the minimum rest time.
- The outdoor temperature reaches the frost limit. DCM does not wait, and does
  not ask first in Ask mode.
- The room or outdoor value is missing after the minimum rest time.

Hot water running in the meantime does not delay this.

ESPAltherma's (1.x or 2.0) or the heat pump's own signal on P1/P2 confirms each stop and start, so this function needs no
[signed device reports](roadmap/NC_DEVICE_REPORTS.md). If you do have a gateway
that signs reports, DCM uses that. The connection review, the observation days
and your authorization stay required.

- A confirmation may take up to 5 minutes. DCM sends a restart of heating again
  when the heat pump does not follow.
- When DCM cannot check the heat pump for 30 minutes during a stop, for example
  because the ESP32 is offline, it turns heating back on and tells you.
- While Home Assistant itself is off, DCM cannot end a stop. Turn heating back
  on in the Onecta app or at the unit if that takes long.

**Solar boost and Cheap-hours preheat with Onecta and P1/P2:** these work without
signed reports too. Onecta changes the leaving water offset and P1/P2 reads it back
from the heat pump. Connect *Heating offset* through Onecta under **Configure → Main
and backup controller** and select the P1/P2 deviation sensor as feedback. Onecta has
to be on a weather-dependent setpoint.

- P1/P2 can also change the offset itself once its reviewed raw S1 path has
  proven both directions. The heat pump must independently report the received
  offset and promptly follow through on the water target; a weather-driven
  setpoint alone is insufficient. Without this evidence DCM stays in advice.
- When P1/P2 cannot confirm the offset for 30 minutes, DCM puts your own setting
  back and tells you. It leaves an offset alone that someone else changed.

**Values that are only sent when they change:** ESPAltherma and P1/P2 do this for most
settings. DCM treats such a value as current while the same controller sent any heat
pump reading in the last 2 minutes. Signals about the module itself, such as Wi-Fi and
uptime, do not count. An Onecta connection holds for 75 minutes between polls. DCM
writes through Onecta right after a poll, so it does not replace a newer change you
made in the app.

**No signed device reports needed** for these functions, because the heat pump confirms
each change itself: heating on/off by Room start/stop and the Mild-weather guard
(ESPAltherma or P1/P2), the water offset of Solar boost and Cheap-hours preheat (P1/P2),
and [Comfort trim](#automatic-comfort-trim-on-a-new-installation) with Onecta and P1/P2. Every other function needs
[independent device reports](roadmap/NC_DEVICE_REPORTS.md): stock Home Assistant entities
alone cannot authorize those writes.
For the other functions and connections, leave Automatic requested while DCM
observes the signed route. The profile stays in advice mode. DCM checks the
backtest and the observation days of that function, including a proposed adjustment
whose direction persists 30–60 minutes later. A different route or settings
restart that observation window. Curve sync has separate hardware checks.

With a **fixed tariff**, use Efficient Heating Timing only when both plans
agree. The entire window must fit a fresh, feasible heat-arrival comparison
with measured COP and a predicted reduction in electricity use. Flat rates
provide no cheaper-hour evidence. Changing tariff type ends the previous
authority for new adjustments. Stop, verify the return and qualify the new basis.

The reported budget is the device report snapshot at refresh. The backend
rechecks freshness and available reserve before dispatch.

#### Several targets a day

![Current Dutch example with two saved daily targets and Follow DCM's day plan enabled](images/beta19/room-day-targets.png)

1. Open **Planner & Control → Control → Room → Temperature**.
2. Turn on **Several targets a day** and fill in each time with its target. An empty line does not count.
3. Press **Save settings**.

You can use up to four targets. Each target counts from its time until the next one,
replacing the main Room start/stop target. Comfort Trim retains its own fixed
target unless the authorized Room route and current installation are independently
verified for sharing these daily targets. When an eligible night target is lower,
that target counts. The option is off by default.

**Do your targets save anything?** Below **Room**, the card compares your targets with one room target all day, for example:
"Expected per day: 0.8 kWh less than with 21.0 °C all day. About €0.24 cheaper." Higher targets, or warming up in expensive hours, can
cost more. The card says that too.

- DCM calculates the next 24 hours twice, with the same weather, prices, heat loss and heat storage.
- It is an expectation, not a measured saving, so it does not count in **Savings**.
- In cold weather heating does not stop, so your targets then make almost no difference.
- Without a price for the whole day you only see kWh. Without a published heat loss and heat storage you see nothing yet.

#### Follow DCM's day plan

Turn on **Follow DCM's day plan** to let DCM choose better moments for rest and heating. You do not need EMHASS.
It is off by default.

Every 15 minutes DCM plans up to 24 hours ahead. It uses the heat loss and heat storage of your home, your
efficiency, the price, the weather forecast and spare solar power. Each start has a small cost, so DCM prefers
longer runs. Without a price DCM still plans fewer starts.

- In a planned rest, heating may stop as soon as the room is above the target. Without a plan, the margin comes on top.
- In planned heating, a stop may end as soon as the room is below the target.
- Your frost limit, a cold room, the shortest run and the shortest rest always go first.
- When Room start/stop follows a plan of [EMHASS](EMHASS_BRIDGE.md), that plan goes first.

DCM needs a published heat loss and heat storage (see *Building*) and a weather forecast. Until then the normal
rules count. After a change of the settings, the new plan can take 15 minutes. The plan does not keep time free for
hot water: hot water keeps its own priority.

**Control** shows below *Room* what is planned now and until when:

![Current synthetic Room control example: DCM plans a rest until 12:00, heating may stop from 21.0 °C](images/beta19/room-day-plan.png)

### Tank temperature through ESPAltherma v2

Many heat pumps work out the tank temperature from the outdoor temperature.
They ignore a fixed value from P1/P2, and Onecta offers no temperature then.
ESPAltherma v2 can hold a tank target on those units. DCM uses it for
**Smart hot water** with the **Extra** or learned plan.

1. In ESPAltherma open **Settings → Experimental** and turn on the hot water
   target.
2. Turn on **Keep the targets in the unit's working memory only**. DCM refuses
   to write without it.
3. Set **Release a held target after** to `0` (never). A temperature that you
   choose then stays.

With a number of minutes there, ESPAltherma drops the target when nobody sends
it again in that time. The heat pump then follows its own curve, which can be
much warmer: for example 58 °C instead of your 52 °C.

`0` has one drawback: when Home Assistant stops, the last target stays too.
Do you want the unit's own curve back in that case? Then set at least 240
minutes, longer than a hot-water run. A temperature that you chose yourself
then ends after that time as well.

DCM sends the target and waits until the heat pump itself aims for it. After
the run it presses the restore button of ESPAltherma, so your own hot-water
curve comes back. It does not write the old number back: that number is one
point of your curve, not a fixed temperature. When the heat pump does not
follow within five minutes, DCM gives the curve back and waits six hours.

DCM never asks for more than the heat pump reaches by itself at the current
outdoor temperature, and never raises the target near a disinfection.

When the card says that ESPAltherma would put an older curve back, press
**Restore the unit's curve** in ESPAltherma once and set your own curve on the
heat pump again.

### One tank temperature per run

Not every day needs the same amount of hot water. DCM learns how much you use
between two hot-water runs. Open **Planner → Hot water → Tank target**. The bars
show the temperature that each run of the coming week needs.

Choose **Automatic** to let DCM set that temperature. It is off by default.

| Question | Answer |
|---|---|
| When does DCM change it? | In the hour before the run starts. On ESPAltherma v2 a confirmed hold may be re-established after an unexpected release only within the same verified plan while safely idle |
| How low, how high? | Never below 45 °C, never above what the heat pump reaches by itself or what the controller allows |
| What does DCM count? | All hot water of the same weekdays in the last eight weeks, also showers at changing times, from this run until the next scheduled run. DCM adds what three of four such days need |
| What if I use more than one tank holds? | That run gets as hot as the heat pump reaches by itself, also when that is higher than the temperature you chose. The card says so. It uses a little more electricity. Do you still run short? Add a run in the week planner |
| Hot water is switched off on the heat pump? | DCM reads that again right before it sends a command. It then starts nothing new, also during a holiday. Your own setting can still be given back. DCM sees hot water as on again once Onecta itself reports it, which can take one poll |
| What if DCM has not learned enough for a run? | That run gets the temperature you had when you chose **Automatic**, or the start temperature of the profile you chose. Its bar is dashed |
| What about the sun? | With **Solar boost** on Automatic, a run with solar power to spare heats the tank further. The house and the battery go first. DCM goes at most 1 °C above what the heat pump reached by itself in the last week, so it finds the real limit step by step. When the electric heater comes on, DCM goes back and waits two weeks. Without a reading of the electric heater, DCM does not try |
| What about disinfection? | It always goes first and DCM never changes it. A planned disinfection does not count as a heated tank, because it can start late or fail. When it is near the run, DCM changes nothing. Was the tank not hot enough for more than eight days? Then DCM goes back to your own temperature |
| How do I stop it? | Choose **I choose**, or set another temperature. The tank keeps that temperature: when the unit goes back to its own curve, DCM sets yours again. **Back to the unit's own curve** ends that |

#### Saver, Optimal or Plenty

Under **Automatic** you choose how much reserve you want.

| Profile | What you get | Normal highest temperature | While DCM learns |
|---|---|---|---|
| **Saver** | As little electricity as possible. Hot water can run out on a busy day | 50 °C | 47 °C |
| **Optimal** | What you need, with some reserve | What the heat pump reaches by itself | 50 °C |
| **Plenty** | One and a half times that reserve, for example for guests. Uses more electricity | What the heat pump reaches by itself | 55 °C |

- **You choose nothing?** Then DCM learns as with **Optimal**, and a run that
  it has not learned yet keeps your own temperature.
- **The start temperature** is never higher than what the heat pump was seen to
  reach by itself. Is that not known yet? Then it is never higher than your own
  temperature.
- **Higher than your own temperature?** Only after proof. DCM must have measured
  at least one reheat from start to end while it could read that every electric
  heater (`BUH Step1`, `BUH Step2` and `BSH`) was off. Can DCM not read one of
  them? Then it still learns and can go lower, but never above your own temperature.
  The highest proven reheat of the last seven days is the limit. Reheats without
  that proof, also those from before this version, only count for learning and advice.
- **Solar boost** may heat the tank further in every profile, also above the
  50 °C of **Saver**, up to what the heat pump reaches without the electric heater.
- **Disinfection** goes first in every profile. No profile goes below 45 °C.
- **Do two profiles show the same temperature?** Then you use so much that the
  heat pump already goes to its limit, or so little that 45 °C is enough.
- You can change the profile at any time. DCM keeps what it learned. If it
  already prepared the run that starts within the hour, it may send the new
  temperature for that run. A temporary temperature on ESPAltherma v2 first
  ends as planned; the profile counts from the run after it.

On ESPAltherma v2 DCM records the original curve or held temperature before
the temporary change. It waits for independent confirmation, then checks
the same control and probe again before returning the setting after the run
or cancellation. Unknown activity, disinfection and competing control block
the return. A manual change takes precedence. A measured run can still inform
thermal learning when its controller is unknown. Only mature, reconciled
paired forecasts issued before the day, with current source/epoch and clean
control attribution, can qualify adaptive reserve use. A manual or unowned
run, retrospective comparison or unresolved evidence cannot promote control.
The room-recovery comfort-window recommendation is advice only; it does not
change the ongoing schedule or dispatch plan.

**What does it save?** The Savings tab counts it for Smart hot water, against the
temperature that you had when you chose **Automatic**. Cooler water needs less
electricity, and a cooler tank loses less heat. A hotter tank loses more, and
that counts too. The solar power that made the tank warmer is shown apart, in
kWh.

DCM needs a hot-water schedule from Onecta, the size of your tank and a
controller that may set the temperature. With ESPAltherma v2, turn on **Keep the
targets in the unit's working memory only** first. A busier day than usual can
still use more hot water than DCM expects.

### Hot water at the best hour

DCM compares every start time of the day for the next hot-water run. The
**Hot water** tab shows the result: one bar per start time, with your own
solar power in green, and the usual time next to the best time.

| What counts | How |
|---|---|
| Length of the run | How cold the tank will be: its temperature now, the hot water you normally use until then and the heat it loses |
| Own solar power | The corrected solar forecast minus the use of your house, hour by hour over the whole run |
| Price | Your fixed or hourly import price. Solar gives a discount only when a feed-in price is set and the power would be sold |
| COP | What your heat pump reached before at that outdoor temperature |
| Comfort | A later run is refused when hot water is needed before it is ready. While the tank is almost empty, the pattern of that day must also be known and show no use until the later run is done; draws seen on a quarter of the days or more count |

The cheapest hour wins. When hours cost about the same, the one with the most
own solar power wins. Every day is worked out again, so the hour can differ
from day to day.

The sun alone moves a run only when it carries at least a third of it. Solar power
that would otherwise charge your home battery is not lost, so it counts only for
what storing it would cost (about 15 %), unless the battery fills up later that day.

When you allow **Smart hot water**, DCM moves that day's block in the Onecta
schedule, at most three hours before the run:

1. It fetches the latest schedule from Daikin, so a change you made in the
   app is not overwritten.
2. It moves the block. Its length and temperature stay the same.
3. It fetches the schedule again. Only that counts as confirmed.
4. In the last hour before the run it compares again. When the sun or the price
   it was moved for is gone, your own time comes back, as long as there is enough
   hot water and at least 15 minutes are left.
5. After the block has ended it puts your own schedule back and confirms that.

Daikin allows a limited number of calls per day for the whole account. DCM only
moves a time when enough are left to put your own time back as well, next to
what the integration needs itself. For that it needs the Onecta sensor **Rate
limit remaining day**: enable it when the card asks for it. Both the old and
the new block stay away from a disinfection, up to their real end. If your schedule cannot be put
back in time, for example because Daikin is offline, DCM keeps trying and
tells you in a notification.

**Hot water switched off on the heat pump:** no run can start then, so DCM moves no
run, sets no new tank temperature and starts no extra boost. The Hot water tab shows
it, and with Ask or Automatic you get one message. DCM reads this from Onecta at its
normal polling, without extra calls. It never switches hot water on by itself: do that
in the Onecta app or on the heat pump. DCM then continues by itself.

This is a temporary **native** schedule move, not a permanent replacement
weekly programme. Use the existing Smart hot water profile's Advice, Ask or
Act mode; review the controller and complete commissioning separately. Onecta
is the only supported ordinary schedule-edit route. P1/P2 or ESPAltherma v2
may provide a qualified temporary boost or target route, not a schedule writer.
A cloud outage or an unverified return can still leave a moved ordinary block;
check the recovery notice and actual device schedule. Do not disable Daikin's
autonomous disinfection to optimize timing. The software simulations verify
readback, return and refusal behavior, not physical equipment qualification.

### Choose adapters for heating and hot water

Open **Planner → Control**, edit a native function and select **Adapter priority**.
The default is **Automatic**: DCM uses the best controller that works for that function,
and the next one when it is not available.

| Function | Best first | Why |
|---|---|---|
| Room start/stop, Mild-weather guard without quiet mode | Onecta, then P1/P2 | Onecta switches space heating only. The bridge switch works without a cloud, but check your unit's hot water |
| Comfort trim | P1/P2 once [your heat pump has proven it](#comfort-trim-with-p1p2-alone), until then Onecta | Then every step and return is confirmed at home, without a cloud |
| Solar boost, Cheap-hours preheat | Onecta, then P1/P2 | P1/P2 reads the offset that Onecta sent on the bus. An offset that P1/P2 sends itself needs the reviewed raw S1 answer proof |
| Smart hot water, moving the schedule | Onecta | Only Onecta has the schedule |
| Smart hot water, extra heat | P1/P2 or ESPAltherma v2 with a tank temperature, then a boost | A boost can use the backup heater |

DCM combines controllers where it can: each function has its own, and another one
confirms the change when it reads the heat pump itself, for example Onecta with P1/P2 or
ESPAltherma. A function that is allowed already keeps its controller. To let it choose
again, stop it and allow it again.

You can also set your own order. Comfort Trim, Solar Boost, price control and Smart Hot Water
can each use a different order. Choose any permutation. A method you select
still restricts the operation. Imported automations keep their exact bindings.

To set them all at once, open the integration's **Configure → Main and backup
controller**. It shows the controllers of your home for heating and for
hot water with their connection. Choosing a main and backup, or **Automatic**, saves one order
for all native heating functions, or for Smart Hot Water. You can also connect
and disconnect an adapter there. A connection can be made with an old report,
because a boost bit or tank target reports only when it changes. DCM still
needs a fresh, matching report before it selects a route or sends a command.

The device line shows the selected adapter and whether control is active.
For example, “Onecta · no active control” means an Onecta schedule or
candidate is visible while the controller lacks authority to operate it.
**More info** shows the decision and checks. Administrators can see the target
and feedback in the function editor. Saving a preference never grants control.

| Operation | Eligible routes and limits |
|---|---|
| Heating offset | P1/P2 or Onecta with matching independent deviation. A power limit cannot replace an offset. |
| Comfort Trim | The offset routes above, or a separately verified temporary ESPAltherma v2 water target in fixed mode. No automatic conversion from a moving curve to an absolute setpoint. |
| Smart Hot Water, Move or Learned timing | Only the Onecta schedule of the same tank. DCM confirms it by fetching the schedule from Daikin again. A boost cannot replace a schedule move. |
| Smart Hot Water, Extra or Learned | A reviewed P1/P2 temporary tank target or boost, Onecta Performance, or a [tank temperature through ESPAltherma v2](#tank-temperature-through-espaltherma-v2). Temperature adjustments need proof that they are temporary. |

Use the integration options to review each connection on the same physical
pump. A P1/P2 tank has its own discovery device and shares its bridge budget.
DCM compares the climate target with the matching bus setpoint. For a mode
boost it can compare an independent ESPAltherma Powerful DHW bit with the
P1/P2 switch or Onecta mode. The bit cannot prove a setpoint, schedule or
off state of the entire tank. Unavailable, ambiguous, stale or disagreeing
feedback blocks the route. Functions that need signed independent reports still need them.

Selection runs before enrollment. An enrolled or pending action retains
its original adapter, target, report and restoration path through outages
and restarts. Stop it and verify restoration before changing routes.
An alternate needs its own qualification and consent.

**One controller per setting.** To combine heating and hot water, qualify
and enroll Smart Hot Water first. Then review Comfort Trim on a separate
channel. A reviewed tank route can share the installation with a distinct
heating target and feedback. Separate verified ESP RAM channels also work
for Extra mode. Tank requests take priority. DCM serializes commands and
waits for pending readbacks and returns. Older exclusive permissions remain
exclusive until reviewed again.
Curve Sync, Solar Boost and price control exclude each other even if they
use different names for the same heating demand. Room control, mild-weather protection and Quiet Hours exclude each other. Two functions
cannot own the same target. If several routes match, resolve the ambiguity
before continuing. Only enable functions supported by your actual equipment.

**Quiet Hours.** Select this separate profile and set the Home Assistant
local interval, for example `22:00-06:00`. Choose **Off** to disable scheduling.
The mild-weather guard responds to cycling risk instead. Stop it and verify
the original selector value before requesting Quiet Hours. Neither room
control nor another owner may claim that selector. Check the room target,
outdoor threshold and minimum hold. The remaining window must fit the hold.

**Upgrading an existing schedule.** An enrolled schedule stays with its old
owner until you stop it and the return is verified. Once safe, the local
interval moves into Quiet Hours. Off stays Off. Other requests become advice.
Review the schedule and qualify it again. The new profile inherits no permission.

**To stop**, open **Review or stop** and select **Stop automatic control**.
Compare the original and requested values. A pending confirmation means
the device has yet to confirm the adjustment. Check the return target and
any expected return time in the selected profile.
Wait for confirmation of the original value before changing the connection.
Missing feedback can keep a return pending. After a restart the journal
retains outstanding commands. If a timeout or external change triggers
recovery, check the device locally and keep competing controllers off.
To end a recovery, select **Stop** and restore the original value at the
unit. Once a signed report shows every target back at its original value,
DCM releases the function. A held change still returns when its administrator
leaves, readiness drops or the field audit fails: these block only new
changes. Advice days and the shadow score are entry checks and do not expire
an authorized function. While the learning guard pauses, imported functions
also wait.
The nine field checks below remain separate from per-function permission.

### Checking a new installation

You can start with an empty automation list. Check the cycle sensor first,
then select one function. Leave it in Advise until its prerequisites and
independent reports are available. Losing control readiness does not
require deleting the integration or disabling monitoring.

The administrator's enrollment review and each proposed change in Ask
stay valid for 30 minutes and then expire. A change from the plan stays open
until 45 minutes before the plan ends, or 5 minutes before a hot-water run
that is moved. Preheating, coasting and the solar boost ask up to 1 hour before
the start. DCM keeps that approval in memory, checks everything again and sends
the command 5 minutes before the start. A changed plan, a pause, a stop or a
restart cancels it. In Automatic the command also leaves 5 minutes early. The
heat pump must be heating when DCM asks and when it sends. Reopen the
proposal after expiry. Declining a request leaves the equipment unchanged.
For curve sync, verify each point separately. Stop cancels further
adjustments and permits a controlled return. Wait for fresh confirmation
before handing control back.

The built-in planner can run without EMHASS. A supported ESPAltherma v2
temporary tank target can use local demand. Native Extra hot water can also
use eligible P1/P2 and Onecta mode boosts with a fresh verified plan and an
independently confirmed equipment-enforced limit and readback. Only the
EMHASS route requires its authorized tank interval. See the
[route matrix](roadmap/NC_CAPABILITY_MATRIX.md).

## Comfort trim with P1/P2 alone

P1/P2 can send the water offset and confirm it by itself, without Onecta or a gateway. DCM
then reads the answer that the heat pump gives on the bus. That answer holds the offset it
received **and** the water target it works out itself. DCM counts a step only when both take
the same step within 30 seconds, from a water target that stood still. A bus message that
only shows the offset proves receipt, not that the heat pump uses it.

**What you need**

1. The bridge's control function on, and *Heating offset* through P1/P2 connected under
   **Configure → Main and backup controller**. Then leave it on. On an EPRA12EAV3 the heat
   pump showed warning **U8** within two minutes after the control function was turned off. It
   kept heating, and the warning went away after a reset.
2. The bridge has to report the raw bus messages, all the time. Send `J7` to
   `P1P2/W/P1P2MQTT/bridge0` with the action `mqtt.publish` (your bridge may have another
   name). `J2` puts the normal setting back. DCM never changes this for you. It gives
   about 20 more MQTT messages per second. The bridge forgets `J7` when it restarts, unless you
   save it with `D5`. Be careful: `D5` saves all unsaved changes on the bridge, not only this
   one. If you saved `J7`, send `D5` again after `J2`.

   **Settings → System → Repairs** suggests this step when you set Comfort trim, Solar boost
   or Cheap-hours preheat to Ask or Automatic, P1/P2 is the only source, *Heating offset* is
   connected and a working bridge has not sent all raw messages for 10 minutes. With
   monitoring or Advise only it stays away.
3. Proof from your own heat pump. While it heats, change the water offset by 1 K on its own
   control, wait 3 minutes, and put it back. DCM only watches. A step that Onecta sent counts too.

Until then Onecta sends and P1/P2 confirms, or Comfort trim stays on advice. A new connection
needs new proof. This was measured on an EPRA12EAV3; another model has to show it first.

**The way back** needs the same proof. DCM waits up to 10 minutes for a still water target
before it sends your own offset. Without proof the return stays open and DCM makes no new
change. DCM tells you. Check the offset on the heat pump then, and make the 1 K step and back
by hand to close it.

## Automatic Comfort Trim on a new installation

1. Open **Planner → Control → Comfort Trim**. Follow the main room target or set an own target, deadband,
   adjustment limits and cooldown. Start with **Advise**. No blueprint or EMHASS
   installation is required.
2. Check the room sensor, published heat-loss model and backtest. Allow at least
   14 days of observations on the same heat pump. Stored measurements count. DCM checks whether a room
   deviation persists 30–60 minutes later. Changed settings and pauses keep the
   days that were already recorded.
3. Connect Onecta and P1/P2. Onecta sends the offset, and P1/P2 reads that same offset
   on the bus. Leave other controllers for the same setting off. P1/P2 can also do it
   [without Onecta](#comfort-trim-with-p1p2-alone).

   With other controllers you need a [trusted gateway](roadmap/NC_DEVICE_REPORTS.md) with
   signed device reports, or Comfort trim stays on advice. Onecta alone only shows what it
   was asked, and the water setpoint also moves with the weather. If you have set up such a
   gateway, DCM keeps using its reports.
4. Save **Automatic**. This requests Act and keeps the profile in advice mode
   until an administrator confirms in **Control**. Review the exact target and
   current value, then authorize automatic control while you can observe the
   first adjustment and return.
5. Check the [nine safety checks](#what-are-the-nine-safety-checks) before
   leaving the system unattended. You can
   [change ordinary values while it runs](#change-settings-while-a-function-runs).
   After an interruption with a trusted gateway, check the device locally. DCM
   retains any open change and blocks replay. If asked, restore the original value
   locally, wait for fresh reports and confirm recovery in Control.

**What happens without a trusted gateway?** DCM stores your own offset before it sends
a change.

| Situation | What DCM does |
|---|---|
| The heat pump follows | Keeps the change until the room is comfortable again or the cooldown ends, then sends your own offset back |
| The heat pump does not show the change within 15 minutes | Sends your own offset back, stops Comfort trim and tells you |
| P1/P2 does not show your own offset again | Tells you, keeps the change open and sends your offset again: after 15 minutes, then with longer and longer pauses of at most 6 hours |
| Home Assistant restarts | Goes on where it was |
| DCM cannot check the heat pump for 30 minutes | Sends your own offset back and stops |
| You choose another offset yourself, for example in the Onecta app | Leaves your choice as it is and stops |
| The controller is offline | Waits, and sends your own offset back when it returns |

![Today with the question to go back from 1 K to your own setting of 0 K](images/control/guide/en-360-return.png)

*Example in Ask. The device confirmed 1 K, and the return to 0 K waits for your answer. In Automatic the return needs no answer. **Stop automatic control** is on the page of the function.*

ESPAltherma v1 remains
read-only. Existing installations with a linked automation follow the handover below.

## Existing installations

**Upgrading from v1?** Back up Home Assistant first. Check that the heat
pump’s own schedule can maintain heating and hot water while NCO is Off.
The v2 cards cannot install, activate or approve old DCM automations.
DCM denies new legacy requests through its control sensor and services.
A previous adjustment may still need a verified return.

An automation can still appear **On** in Home Assistant for migration,
advice or recovery. That switch does not grant NCO permission. DCM disables
registered legacy writers that cannot use the current control checks when it
can verify their installation. It leaves the YAML intact, including the five official stable v1.44.0
blueprints (four automations and a script). No automatic YAML deletion or
Act authorization is part of public beta onboarding. Review custom
copies, Advice-only automations, scripts and external schedules separately. They may call equipment
services directly, outside DCM.

For **Comfort Trim**, new installations can request Act directly in the
[native profile](#automatic-comfort-trim-on-a-new-installation). Existing
handoffs still verify the saved and loaded source. Keep that source available
for recovery. EMHASS tank execution requires a compatible native or linked Smart Hot Water
**Extra** profile. Keep the tank on its local schedule if the profile is missing.

Back up Home Assistant before changing ownership. Review the saved and
effective settings for each function. A settings copy alone never transfers
control. If a change is pending, verify the original value and owner before
switching. See [recovery](roadmap/NC_UNATTENDED.md) if either is uncertain.
For a downgrade restore the full verified pre-beta backup rather than
installing old code over the migrated database ([Upgrade](UPGRADE.md#5-going-back-to-an-older-version)).

## 1. Check readiness

1. Open **Control** as a Home Assistant administrator. Check the current owner
   and expand **Control readiness**. For this example, look for **Comfort Trim**,
   which adjusts the heating offset.
2. Check any linked automation, the device receiving the command and the
   separate sensor reporting the result. Importing preferences does not grant
   permission. The [commissioning guide](roadmap/NC_COMMISSIONING.md#automatic-checks-in-planner--control)
   lists sensor identifiers and the version needed for linked automations.
3. If **Blocked** appears, resolve the reason shown before proceeding.
   Keep the existing controller in place. Do not start a second writer.

| Comfort Trim connection | What to check |
|---|---|
| ESPAltherma v1 | Monitoring only through this connection. |
| ESPAltherma v2 | Writable RAM target and independent leaving water temperature target in °C. |
| P1/P2 | Main heating deviation, confirmed by the heat pump's own answer on the bus, or through a trusted gateway. |
| Onecta | Weather-dependent offset, confirmed by the offset P1/P2 reads on the bus. A cloud command appearing on screen does not prove the unit applied it. |

**Using EMHASS?** Start with [looking at the plan](EMHASS_BRIDGE.md#quick-start).
[Space heating](EMHASS_BRIDGE.md#optional-closed-loop-heating) and
[hot water](EMHASS_BRIDGE.md#heat-the-tank-during-an-emhass-interval) have
separate requirements. For example, P1/P2 and Onecta tank boosts need an
[independent report](roadmap/NC_DEVICE_REPORTS.md#measurement-contract)
of the device's boost limit. Leave execution off if this is unavailable.

### What are the nine safety checks?

Open **Control → Control readiness**. The first two decisions apply to Comfort Trim.
Other functions report their own verified returns. The third decision covers
managed originals on that connection. A result for one connection never qualifies another.

| Connection | Supervised adjustment | Unattended operation | Legacy removal and recovery |
|---|---|---|---|
| P1/P2 | 1 · Fresh bus readback | 2 · Repeat cycles and drills | 3 · Restore the archived owner |
| ESPAltherma v2 | 4 · Independent RAM readback | 5 · Repeat cycles and drills | 6 · Restore the archived owner |
| Onecta | 7 · Fresh gateway poll | 8 · Repeat cycles and drills | 9 · Restore the archived owner |

- **Supervised** checks the paired route, signed readings, readiness, limits and return budget.
- **Unattended** adds Act, at least two verified unattended adjustment and return
  cycles, and evidence for manual override, stale readings, communication loss, restart and Stop.
- **Removal** needs separate authority, a verified archive, refusal of conflicting edits,
  recreation in the disabled state and confirmed handback. On a new installation
  there is no previous owner to remove. A missing removal result grants no permissions.

[How to verify evidence](roadmap/NC_DEVICE_REPORTS.md#field-acceptance-in-planner--control).
A successful Docker simulation tests the software. Only evidence from your own equipment
can qualify a physical connection. ESPAltherma v1 remains read-only.

## 2. Review one change with Ask

The questions are on **Today** in the Planner. These screenshots use example values and change the offset by
1 K. Your values may differ. Stay with the equipment until the return is verified.

1. Review the installation, current value, proposed value and return conditions.
   Approve only the exact change you expect. The timer shows until when you can answer.
   An approved step must start within 30 seconds.

   ![Ask offers a change from 0 to 1 K, with a timer and the buttons Approve and Decline](images/control/ask.png)

2. Wait for the independent reading. When it confirms the adjustment, review
   and approve the return separately. Declining the return leaves the change in place.

   ![The adjustment is confirmed and the return to 0 K awaits approval](images/control/return.png)

3. Confirm the original value on the unit and check that the original
   automation is back in charge. A return request alone does not confirm this.

## 3. Understand Act and how to stop it

**Act** allows ongoing adjustments and returns without asking each time.
DCM checks the first permitted adjustment without sending a separate test command.
Use **Stop automatic control** to stop new adjustments and request a return.
Check the original value and owner again.

![The page of a function in Automatic with the button Stop automatic control](images/control/stop.png)

### Change settings while a function runs

You do not have to stop a function to change a temperature, a time, a margin, **Several targets a day**, **Follow DCM's day
plan** or another ordinary value. Open the function
under **Control**, change the value and press **Save settings**.

- The function, your permission and the P1/P2 reserve stay on. DCM keeps everything it learned.
- The new value counts as soon as you save. A command that is under way is confirmed first.
- The minimum run and rest times still apply.
- Grey settings need **Stop automatic control** first. These are the connection, the method, the strategy, the mode
  and options that automatic control does not support, such as a peak limit.
- The heating curve sync always needs a stop first, because its values are the change itself. Comfort trim has its own
  permission: stop it first too.
- While an extra hot-water run that you asked for is under way, DCM does not save. Save again when the run is finished.

## If the connection drops or the reading is wrong

Inspect the unit locally. A timeout can leave the adjustment in place and the
original automation paused. Do not retry the command or enable another controller.
Follow the [recovery steps](roadmap/NC_UNATTENDED.md). Use **Verify local recovery**
only after restoring the original reading. DCM checks fresh feedback before
restoring the automation.


## Native and Planner notifications

Open **Settings → Devices & services → Daikin Cycle ML → Configure →
Notifications → Planner & Native Control**. The **Settings** tab of the Planner
card has the main choices as well, with a test message. Until you choose a
destination, the one of your existing alerts is used. Enable messages only for the
installation and modes you want. They use the existing notification language
and emoji preferences. Advice and planning respect quiet hours; a pending
approval or uncertain return should not be hidden. The original DCM Alerts
settings are independent.

- **Companion App:** select the mobile notification service and its matching
  registered app device, plus a Home Assistant administrator. If the registration
  cannot be verified, the message opens the configured Home Assistant dashboard
  instead of accepting an equipment approval from that device.
- **Telegram:** select your Telegram bot update event entity, private chat
  ID and an active eligible Home Assistant administrator. Inline approval
  requires an allowed private chat and a bot using Polling or Webhooks. An
  unmatched chat or callback cannot approve. A delivery-only notify target
  can receive information without action buttons.
- **Dashboard:** leave `/lovelace/0` and DCM finds the dashboard view with your
  Planner card itself; the link opens the card on the tab that the message is
  about. Enter another local path only when you want the link to go there. For an approval, open **Regeling / Control**, select the feature
  and review its current proposal. **Logbook** shows every change that a function
  made, with messages on or off, and the advice, plan changes and approvals. A successful send means accepted for delivery,
  not that someone read or approved it.

Every title starts with **Daikin Cycle ML —**. For example, an Ask notice gives
the installation, local timestamp, proposed change and deadline, followed by
Approve, Decline and Details where supported. The first valid decision closes
the request across both channels. A click that can no longer be applied reports
why; if a command was sent and the device did not confirm it, check the device
before trying anything again. No estimated saving is shown as a measured result.

A message about an **automatic change** that the heat pump confirmed has one
button:

| Message | Button | What happens |
|---|---|---|
| Space heating switched off | **Turn heating back on** | Heating comes back, and that function waits 4 hours |
| Hot-water schedule moved | **Keep my own time** | Your own schedule comes back, and Smart hot water waits 12 hours |
| Another setting changed | **Undo** | The original setting comes back, and that function waits 4 hours |
| The original setting is back after your answer | **Let DCM continue** | The pause ends at once |

The Control tab shows until when a function is paused, with a button to let DCM
continue. A pause survives a restart and ends by itself. The button works for 24 hours, and only while that change is in force. After a
restart of Home Assistant the buttons of older messages no longer respond.

A request from the plan can be answered until 45 minutes before the plan ends;
every other request for 30 minutes. This is no guarantee that a proposal stays
suitable that long. DCM checks the route,
fingerprint, timing, ownership and current readback before dispatch. Existing
equipment hold limits are unchanged.
Supervised commissioning stays in Home Assistant and is not authorized by
notification buttons. Pending action tokens are intentionally invalidated on
restart or integration reload; reload does not restore permission from the
notification log. No bot tokens or device credentials enter the Logbook.

On a generic notify target or an unsupported action transport, use the normal
authenticated Planner flow for approval. Direct notifications do not grant any
new equipment permissions.
