# Connect EMHASS to your Daikin heat pump

EMHASS plans the electricity use of your whole home: solar panels, battery, car and heat pump.
This guide connects EMHASS to Daikin Cycle ML (DCM) in seven steps.

**No EMHASS?** You do not need it. Use the [built-in Planner](../dashboard/cards/daikin-planner-card/README.md#installation).

**What you can do with it**

- **See** the EMHASS plan next to what your heat pump really used.
- **Improve** the plan with what DCM learned about your house and your hot-water tank.
- **Follow** the plan: your heat pump heats the rooms and the tank at the hours EMHASS chose.

Start with seeing. It changes nothing. You can go further later.

```mermaid
flowchart LR
    A["DCM learns your house and tank"] --> B["Your EMHASS schedule"]
    B --> C["EMHASS makes the plan"]
    C --> D["DCM shows plan and meter"]
    C --> E["DCM follows the plan, if you allow it"]
```

> [!NOTE]
> This guide describes the next beta.19 candidate: **Who makes the plan?**
> and local `http://` are available in that branch. Install only when the
> [prerelease is published](BETA.md#install-the-beta). Published beta.18 uses
> individual options (see [Your own choice](#your-own-choice)) and requires
> `https://`. The pictures show synthetic example data.

**Go to:** [Steps](#quick-start) · [Your own choice](#your-own-choice) · [How DCM follows the plan](#how-dcm-follows-the-plan) ·
[Read the EMHASS tab](#read-the-planner-chart) · [Problems](#read-the-result-and-troubleshoot) · [Stop or disconnect](#change-or-disconnect)

## Quick start

### Step 1. Check what you need

- [ ] EMHASS 0.20.0 or newer, with a plan that already works
- [ ] The address of EMHASS. Inside your home network, `http://` is fine
- [ ] The EMHASS API token
- [ ] An electricity meter in Wh or kWh that measures **only** the heat pump

There is no newest version limit. DCM checks the format of the plan, not the version number.

**Only a meter for the whole home?** Then DCM cannot compare the plan with your heat pump. Use the [manual export](#manual-export-only).

### Step 2. Open the EMHASS settings

1. Open **Settings → Devices & services → Daikin Cycle ML**.
2. Press the gear next to your heat pump.
3. Choose **EMHASS**.

![Daikin Cycle ML options with EMHASS below Energy](images/emhass/configure.png)

4. Choose **Existing installation · one heat pump**.

![EMHASS menu with three choices](images/emhass/menu.png)

**Test connection and configure** is for special cases. See [Manual connection](#manual-connection-or-dedicated-optimizer).

### Step 3. Fill in the connection and the meter

| Field | What to fill in |
|---|---|
| **EMHASS address** | [Which address do I use?](#which-address-do-i-use) Not in the list? Type it and press **Add custom item**. |
| **EMHASS API token** | The token of EMHASS, at least 16 characters. Not a Home Assistant token. |
| **Heat pump electricity meter** | The meter of the heat pump in Wh or kWh. Not a live value in W. |
| **This meter measures only this heat pump** | Tick this after you checked it. DCM cannot see how your meter is wired. |
| **This meter measures space heating only** | Leave off if the meter also counts hot water. That is the normal case. |
| **Independent baseline sensor** and **Execution and comfort witness** | Leave empty. They are for a [savings study](#results-and-evidence). |

![The form with example values filled in](images/emhass/shared.png)

#### Which address do I use?

| EMHASS runs | Example |
|---|---|
| As an app in Home Assistant | `http://5b918bf2-emhass:5000`. DCM suggests it when it finds the app. |
| On another computer, or in Docker | `http://192.168.1.20:5000`, with the IP address of that computer |
| Behind your own proxy with a certificate | `https://emhass.example.org` |

- Leave out anything after the port, such as `/api/v1/plan`.
- `http://` works only inside your home network: IP addresses such as `192.168.x.x` or `10.x.x.x`, names without a dot, and names that end in `.local`, `.lan`, `.home`, `.home.arpa` or `.internal`. Tailscale IP addresses work too.
- `http://` is not encrypted. Someone who can listen on your network can read the EMHASS token. The last page of the wizard reminds you. `https://` is safer.
- Another name, such as `emhass.fritz.box`? Use the IP address.
- `https://` needs a certificate that Home Assistant trusts. A certificate you made yourself does not work.

### Step 4. Choose who makes the plan

![The question Who makes the plan with EMHASS selected](images/emhass/who-makes-the-plan.png)

| Your choice | What happens |
|---|---|
| **DCM** | You see the EMHASS plan next to your meter. Nothing else changes. **Start here.** Needs a heat pump and house under **Heat topology** in EMHASS. |
| **EMHASS** | Requests the matching supported plan options. Execution still requires a separately qualified and authorized native function, independent feedback, and compatible shared power limits. |
| **My own choice** | You set [every option yourself](#your-own-choice). |

With **EMHASS**, DCM chooses this for you:

| Option | When it is on |
|---|---|
| Learned values of your house, room heating and fewer starts | Always |
| Prices and solar from EMHASS | Always. DCM uses them only where it has no source of its own |
| Hot water | EMHASS has exactly one hot-water tank |
| Learned hot-water use | DCM has learned it and EMHASS has no hot-water use yet |
| Power feedback | The device of your energy meter has exactly one power sensor in W or kW |
| Preheat | Never. You can turn it on with **My own choice**. |

### Step 5. Review and save

Press **Next**. DCM tests the connection and shows what it found. It does not start a new plan.

![Review page with the loads and the learned values](images/emhass/review.png)

| On the page | Meaning |
|---|---|
| `load_index: 0` | Load 0 in EMHASS (`P_deferrable0`) heats the rooms. |
| `other_hp_loads: [1]` | Load 1 belongs to the same heat pump. Here it is the tank. |
| `step_seconds: 1800` | The plan has steps of 30 minutes. |
| `follow_room`, `fewer_starts`, `use_inputs`, `execute_dhw` | The options that are on: room heating, fewer starts, prices and solar from EMHASS, and hot water. |
| `house.thermal_mass: [5.5, 6.0]` | First the value in EMHASS now, then the value DCM learned. |

Do the loads and the meter match your EMHASS settings? Press **Submit**. If not, close the window and correct them first.

- **You chose DCM?** You are done. Wait until EMHASS has run and go to [step 7](#step-7-check-the-result).
- **You chose EMHASS?** Do step 6 as well.

### Step 6. Let the heat pump follow the plan

This step has two parts. Without part A, EMHASS does not get the learned values. Without part B, DCM changes nothing on your heat pump.

**Part A. Send the learned values to EMHASS.** Follow [Connect your existing schedule](#connect-your-existing-schedule).
You add one action to the automation that starts EMHASS. You do this once.

**Part B. Turn on the functions.** First let EMHASS run and wait until **Planner & Control → EMHASS** shows **Preview matched**. Then:

1. Open **Planner & Control → Control**.
2. Press a function from the table below.
3. Choose **Ask** or **Automatic** and press **Save**. With **Ask**, DCM asks you before each change. Start with that.
4. Press **Authorize automatic control** when all checks pass. Only an administrator can do this. **Comfort trim** has [its own confirmation](CONTROL.md#automatic-comfort-trim-on-a-new-installation).

| You want EMHASS to choose | Turn on | You need |
|---|---|---|
| When the rooms are heated | **Room start / stop** | Onecta or P1/P2 |
| When the daily hot-water run starts | **Smart hot water**, with **Move the scheduled reheat** | Onecta 6.2 or newer |
| An extra hot-water run | **Smart hot water**, with **Extra reheat besides the schedule** | [One of three connections](#heat-the-tank-during-an-emhass-interval) |
| Slightly warmer or cooler heating water | **Comfort trim** | [A connection that DCM can check](CONTROL.md) |

> [!IMPORTANT]
> Does another automation already switch your heat pump on the EMHASS plan? Turn it off first. Only one may control the heat pump.

### Step 7. Check the result

Open **Planner & Control → EMHASS**.

![The EMHASS tab with Preview matched, the plan and the metered use](images/emhass/matched.png)

| Look at | It is right when |
|---|---|
| The label beside **EMHASS** | It says **Connected** (you chose DCM) or **Preview matched** (you chose EMHASS). |
| **Planned · Heat pump** | The hours and watts are the same as in EMHASS. |
| **Heat pump · last 24 hours** | After one full step you see **Planned** and **Metered** side by side. |
| The line about heating or a rest | It says what the rooms do now. You see it when Room start / stop is on. |

Something else? Go to [Problems](#read-the-result-and-troubleshoot).

## Connect your existing schedule

Do this if you chose **EMHASS**, **Enrich**, **Append** or **Thermal battery**.
Your automation keeps its own trigger, forecasts, prices and battery settings.

1. **Make a copy** of the automation that starts EMHASS.
2. **Find the action** that asks EMHASS for a day-ahead or MPC plan. The data it sends is called `original_request` below. Use your own name.
   Is the data JSON text? Convert it first with `from_json`.
3. **Add this action** just before it. Replace the sensor with the EMHASS sensor of your Daikin device.

```yaml
- action: daikin_cycle_ml.emhass_runtime
  data:
    entry_id: "{{ config_entry_id('sensor.daikin_cycle_ml_emhass') }}"
    action: dayahead-optim
    payload: "{{ original_request }}"
    compare: false
  response_variable: dcm_run
  continue_on_error: true
```

4. **Change the data** your existing action sends to the line below. If DCM cannot answer, your own request is sent as before.

```jinja
{{ (dcm_run | default({})).get('payload', original_request) | to_json }}
```

5. **Let it run once.** Open the trace of the automation and look at `dcm_run.status`.

| Status | What to do |
|---|---|
| `ready` | Good. The EMHASS tab shows **Preview matched** within a few minutes. |
| `conflict` | EMHASS and your request do not agree. Check for a second heat pump model, the number of loads and the step length. |
| `review` | The test plan was not good, or your EMHASS settings changed. Open the wizard again and save. |
| `busy` | DCM was still working on the previous request. Do not start two plans at once. |
| `inactive` | DCM is not used for this request. Check the entry, the choice in the wizard, the meter and `rollback`. |

With every status except `ready`, DCM gives your original request back.

| Setting of the action | Use |
|---|---|
| `action` | `dayahead-optim`, or `naive-mpc-optim` for MPC. Use the same one as your own action. |
| `payload` | Your complete request. Leave the token out. |
| `compare` | `true` also calculates your original request, to show the expected difference in cost. This takes extra time. |
| `rollback` | `true` sends your original request again. Use it to pause DCM. |

DCM tests the request with the [EMHASS dry run](https://emhass.readthedocs.io/en/latest/passing_data.html). Your own automation still makes and publishes the real plan.
EMHASS plans the whole home, so the hours of your car or battery can change too. Look at the new plan before you turn on control.

## Your own choice

Choose **My own choice** to set every option yourself.

### Choose the mode

| You have | Choose | Connect your schedule? |
|---|---|---|
| A heat pump and house under **Heat topology** in EMHASS, and you only want to look | **Monitor** | No |
| The same, and EMHASS may use the values DCM learned | **Enrich** | Yes |
| Solar, battery or other loads in EMHASS, but no heat pump | **Append** | Yes |
| An automation that sends one `thermal_battery` in `def_load_config` | **Thermal battery** | Yes |

- **Append** adds your heat pump to each request. DCM must have learned your house, and the steps must be 30 minutes. Is the heat pump already one of your loads? Then do not use Append, or it counts twice.
- **Thermal battery** only changes the efficiency (`carnot_efficiency`) of one load. Fill in **Thermal battery load number**, counted from zero: for `P_deferrable1` that is **1**.

### Choose the options

![My own choice with Enrich and the hot-water options on](images/emhass/tank-options.png)

| Option | What it does | It needs |
|---|---|---|
| **Include hot water** | Sends the size, heat loss and temperature of the tank. | Enrich and one tank |
| **Include learned hot water use** | Sends how much hot water you usually use per half hour. | Include hot water, and no hot-water use in EMHASS |
| **Restrict native control** | DCM uses the plan as a limit for its own control. | Any mode except Monitor |
| **Follow the plan for room heating** | [Room start / stop follows the plan](#room-heating-follows-the-plan). | Restrict native control |
| **Fewer starts** | [EMHASS plans longer runs](#fewer-starts). | Enrich or Append |
| **Use prices and solar from EMHASS** | [DCM plans with the values of EMHASS](#prices-and-solar-from-emhass) where it has no source of its own. | Every mode |
| **Follow EMHASS with NCO feedback** | [Comfort trim follows the planned power](#optional-closed-loop-heating). NCO is the built-in control of DCM. | Restrict native control and **Dedicated heat pump power** |
| **Preheat inside the comfort band** | [Heats a little earlier](#preheat-before-the-room-gets-cold). | NCO feedback |
| **Follow EMHASS hot water slots** | [Heats the tank at the planned hour](#heat-the-tank-during-an-emhass-interval). | Enrich, Include hot water and Restrict native control |

No option starts the heat pump by itself. You always turn on the function in [step 6](#step-6-let-the-heat-pump-follow-the-plan).

## How DCM follows the plan

DCM only follows a plan that says **Preview matched** and is up to date. Is the plan missing, old or different?
Then Room start / stop and the moved hot-water run use DCM's own rules again. Extra runs and Comfort trim wait.

### Room heating follows the plan

| EMHASS plans | Room start / stop |
|---|---|
| A rest at least as long as your shortest rest | May stop as soon as the room is above its target. Without a plan it waits for the target plus the margin. |
| Heating at least as long as your shortest run | May start again as soon as the room is below its target. Without a plan it waits for the target minus the margin. |
| A shorter block | Uses its own rules. |

The frost limit, a cold room, the shortest run and the shortest rest always go first.
DCM only starts heating that it stopped itself. It cannot set the power of the compressor.

### Prices and solar from EMHASS

Did you set up your prices and solar forecast only in EMHASS? With **Use prices and solar from EMHASS**, DCM plans
with the values of the last EMHASS plan. This works in every mode. A price or solar source in DCM always goes first.
DCM uses the feed-in price only when it is the same for the whole plan. DCM does not use these values for costs and
savings in reports.

### Fewer starts

EMHASS can plan a short run in every cheap half hour. That wears the compressor. With **Fewer starts**, DCM gives each start a small cost
(`startup_penalty`), equal to 3 minutes at full power. A heat pump that can vary its power also gets its lowest measured power (`min_power`).
A `startup_penalty` or `max_startups` you set yourself stays.

**Example.** In a test with a real EMHASS server and a price that changed every half hour, one day went from 12 to 7 starts.
The planned electricity cost rose by about 5 %. Your result can differ.

### Hot water at the planned hour

With **Move the scheduled reheat**, DCM moves the Daikin hot-water run to the moment the largest planned tank heating of that day starts.
That moment must fit the Daikin schedule and must not come after hot water you probably need. If it does not fit, DCM looks for the best hour itself.

### Heat the tank during an EMHASS interval

With **Extra reheat besides the schedule**, DCM heats the tank extra while EMHASS plans only hot water.

![A planned half hour with 634 W for the tank and 0 W for the rooms](images/emhass/tank-plan.png)

**Example.** From 18:00 to 18:30 the plan gives 634 W to the tank and 0 W to the rooms. That is 0.317 kWh in half an hour.

| Connection | What DCM changes | How it ends |
|---|---|---|
| ESPAltherma v2 | Raises the tank target for a while | Puts the old target back |
| P1/P2 | Turns the hot-water boost on | Turns the boost off |
| Onecta | Changes the tank from `heat_pump` to `performance` | Changes it back to `heat_pump` |

- **P1/P2 and Onecta** need proof of the highest temperature the boost can reach. An [independent report](roadmap/NC_DEVICE_REPORTS.md#measurement-contract) must give it as `boost_limit_c`. Without it, DCM does not start a boost.
- The limit may not be above 60 °C or above the highest tank temperature in EMHASS.
- The planned interval must hold at least 0.1 kWh and have at least one minute left. The same interval never starts a second boost.
- A boost that you started yourself, or a tank that is off, stays as it is.
- **ESPAltherma v1** can only be read, so it cannot do this.
- Hot water and Comfort trim never control the heat pump at the same time.

If a device goes offline during a boost, check the tank yourself. DCM puts the setting back when it can read the device again.

### Optional closed-loop heating

**Follow EMHASS with NCO feedback** compares the planned power with the measured power. Then **Comfort trim** can change the heating water by 1 °C.

![Power feedback with 900 W planned, 450 W measured and an increase requested](images/emhass/feedback.png)

**Example.** The plan says 900 W and the heat pump uses 450 W. The room is too cool. DCM asks for water that is 1 °C warmer.

| The plan now | The heat pump uses | DCM asks for |
|---|---|---|
| Heating | At least 150 W and 15 % less than planned, and the room is too cool | 1 °C warmer water |
| No heating | More than 150 W, and the room is too warm | 1 °C cooler water |
| Heating | More than planned | Nothing |
| Hot water at the same time, or anything else | Any power | Nothing |

- The power sensor in W or kW must belong to the same device as the energy meter.
- DCM needs two measurements about a minute apart that say the same.
- The change ends when the difference is gone, the step ends or the data is missing. With **Ask** you also approve the way back.

### Preheat before the room gets cold

**Preheat inside the comfort band** lets Comfort trim help before the room is too cool.

![My own choice with power feedback and preheat on](images/emhass/preheat-options.png)

**Example.** Your target is 21 °C with a margin of 0.3 °C, and the room is 20.8 °C. Without preheat, DCM waits until 20.7 °C.
With preheat it may ask for 1 °C warmer water now, if EMHASS plans heating, the heat pump uses less than planned and the forecast stays below the limit.
It stops at 21 °C. Your target stays the same. The room can still get a little warmer, because a warm house cools slowly.

## Read the Planner chart

Open **Planner & Control → EMHASS**. The example shows a plan that you only look at.

![The EMHASS tab with Connected, the plan and twelve compared half hours](images/emhass/planner.png)

| On the card | Meaning |
|---|---|
| **Planned · Heat pump** | The power EMHASS planned for now or for the next step. It is a plan, not a measurement. |
| **Upcoming heating plan** | All coming steps with date, time and power. |
| Blue and green bars | Blue is planned. Green is measured. Orange is an estimate, because the meter did not report exactly at the start or end of the step. |
| **Metered − planned** | Above zero: the heat pump used more than planned. Below zero: less. |
| **Exact pairs** | How many steps have an exact plan and an exact measurement. |
| **Mean error** | The average difference per step. |
| Black lines and **Historical comparison** | What your heat pump usually uses at that time. This needs at least three earlier days. It is not a saving. |
| **Household grid cost** | The expected cost with your original request and with the DCM values. You see it with `compare: true`. It is a forecast. |
| **Verified savings** | Stays empty without a [savings study](#results-and-evidence). |

**Connection details** shows the loads, the meter and the options that are on.

![Connection details with load 0, load 1 and the options that are on](images/emhass/tank-details.png)

### When does the EMHASS tab appear?

You see the tab as soon as EMHASS is connected in the wizard. After **Disconnect** the tab is gone.

| Label | What it means and what to do |
|---|---|
| **Connected** | DCM can read the plan. |
| **Preview matched** | EMHASS made the plan that DCM tested. DCM can follow it. |
| **Plan unverified** | The plan is not the one DCM tested. Check whether another job also starts EMHASS and whether the DCM action ran. |
| **Connected · No current plan** | EMHASS answers, but has no plan for now. Check the last EMHASS run. |
| **Settings changed · review connection** | The EMHASS settings changed. An EMHASS update can do this too. Open the wizard and save again. |
| **⛓️‍💥 Connection broken** | DCM cannot reach EMHASS. Check the server, the address, the certificate and the token. DCM keeps trying. |

![The EMHASS tab with Connection broken](images/emhass/disconnected.png)

## Read the result and troubleshoot

| Problem | Check |
|---|---|
| The connection test fails | The [address](#which-address-do-i-use) is right, the token is right and EMHASS is 0.20.0 or newer. With `https://`, Home Assistant must trust the certificate. An address that sends you on to another address does not work. |
| The wizard does not accept your settings | EMHASS has one heat pump and one house under **Heat topology**. With **EMHASS** or **Enrich**, DCM must have learned your house. That takes some heating days. Choose **DCM** until then. |
| Your meter is not in the list | It has device class `energy`, state class `total_increasing` and unit Wh or kWh. Meters made with a template or a helper do not count. |
| Connected, but no plan | The last EMHASS run succeeded and the load number is right. |
| Only orange bars | Your meter does not report exactly at each step. This is normal for most meters. |
| Gaps in the chart | The meter was late or missing. DCM does not fill in a guess. |
| The rooms or the tank do not follow the plan | The tab says **Preview matched**, the option is on under **Connection details**, and the function is on under **Control**. Open the function to see what it waits for. |
| EMHASS finds no solution | Check the start temperature, the comfort limits and the power limits in EMHASS. |

### Change or disconnect

- **Stop following the plan:** open **Planner & Control → Control** and turn the function off. Wait until DCM put the old setting back.
- **Pause the learned values:** set `rollback: true` in the action of your automation.
- **Change the connection:** open the wizard again. Fill in the token again. The comparison starts from zero.
- **Disconnect:** stop the functions first. Then choose **Configure → EMHASS → Disconnect**. Your EMHASS settings and automation stay. Take the DCM action out of your automation.

A restart of Home Assistant changes nothing. A backup of Home Assistant can contain the EMHASS token, so keep it safe.

## Manual connection or dedicated optimizer

Use this form in two cases:

- You know the load number of the heat pump, but the wizard cannot find it.
- You run a separate EMHASS server only for DCM.

Choose **Configure → EMHASS → Test connection and configure**.

1. Fill in the address, the token and the meter as in [step 3](#step-3-fill-in-the-connection-and-the-meter).
2. Fill in **Heating load index**: the number after `P_deferrable`. For `P_deferrable2` that is **2**.

![First half of the form with address, token, meter and load 0](images/emhass/connection.png)

3. Choose the same **Plan interval** as in EMHASS. A plan with 48 steps per day has steps of 30 minutes.
4. Leave both switches and both sensors as they are, unless you use a [separate server](#optional-automatic-model-sync).

![Second half of the form with 30 minutes selected](images/emhass/options.png)

5. Press **Next**. Check the address, the load and the meter. **Runtime sync enabled = False** means that DCM only reads.
6. Press **Submit** and open **Planner & Control → EMHASS**.

![Connection successful with load 0](images/emhass/confirm.png)

## Manual export only

Skip this section if you use the wizard. Use it to copy a house model without connecting the two systems. The example targets the [0.20.0 heat topology schema](https://github.com/davidusb-geek/emhass/blob/v0.20.0/docs/heat_topology.md).

1. In Home Assistant, open **Settings → Devices & services → Entities**,
   include disabled entities, and enable the **EMHASS** diagnostic sensor
   belonging to the desired Daikin device. It is disabled by default.
2. In **Developer tools → States**, find the enabled entity. Its ID is normally
   `sensor.daikin_cycle_ml_emhass`; on multiple units, use the entity listed
   under the correct device. Its state is `not_configured` without a bridge;
   that does not prevent manual export. Check the **attributes** `status`,
   `missing`, and the values in `house`, `heat_pump`, and `tank`. When the
   export status is `ready`, copy the
   JSON text from `heat_topology_json`. If it is `partial`, read the missing
   entries and don't fill them with zero.
3. In the EMHASS web UI, open **Configuration** and find **Heat topology**.
   Back up the current configuration. Use the export as a house-only draft,
   not a replacement for existing device mappings. The text area expects the
   JSON *object*, without an enclosing `"heat_topology"` key. Review the
   electrical input limits, room temperature bounds, current starting
   temperature and horizon before saving. The exported draft uses 48 steps of
   30 minutes. For any other horizon, adapt the temperature-bound arrays to
   your own run. The comfort bounds come from the Daikin Planner settings.
   For a runtime configuration, EMHASS instead expects `heat_topology` as a top-level parameter.
4. With any existing equipment-dispatch automations disabled for this trial,
   run an optimization manually in the EMHASS web UI. Verify the starting
   room reading and look at the planned power and predicted temperature.
   A valid graph or successful solve does not establish that the schedule
   is good for your house. Do not bind a plan sensor to a switch as part of
   this check.

## Worked example: one heat pump and one building zone

Illustrative values only, for a 4-step trial. Replace all values with
reviewed values for your installation. Repeat the upper bound for **every**
step in your configured horizon. For example, 24 hours at 30-minute
resolution requires 48 maximum-temperature values; EMHASS extends a
short lower-bound list but not a short upper-bound list.

```json
{
  "sources": [
    {
      "id": "hp",
      "type": "heatpump",
      "nominal_power": 2500,
      "min_power": 500,
      "treat_as_semi_cont": false,
      "supply_temperature": 35,
      "carnot_efficiency": 0.38
    }
  ],
  "storage": [
    {
      "id": "house",
      "thermal_mass": 8.5,
      "loss_coefficient": 0.24,
      "start_temperature": 20.5,
      "min_temperatures": [20.0],
      "max_temperatures": [21.5, 21.5, 21.5, 21.5],
      "desired_temperatures": 20.5
    }
  ],
  "flows": [{ "from": "hp", "to": "house" }]
}
```

A published UA of **240 W/K** maps to **0.24 kW/K**. The source powers are
**electrical input in W**, not delivered thermal output. Check them against
your electrical meter or specifications. A compressor's minimum speed or
the #631 datasheet fallback in **thermal kW** is not an electrical power
limit. A fixed supply temperature keeps the example simple; do not infer
a heating curve from a single setpoint.

EMHASS uses Kelvin in its Carnot formula. Review the export's fit error and
evidence before using its efficiency factor outside the observed conditions.
Daikin's learned first-order heat arrival is not an EMHASS pure delay.
Do not paste it as `thermal_inertia`. The bridge does not add a tank flow
automatically. If you have one physical heat pump shared by the house and
tank, review EMHASS's
[shared actuator constraints](https://github.com/davidusb-geek/emhass/blob/v0.20.0/docs/heat_topology.md#shared-actuators)
before modelling both. The native hot-water schedule and disinfection
remain under their existing controls.

## Automatic connection

For a new connection, follow the [steps](#quick-start). This part is for experts: YAML settings, a separate server and the rules for measurements.

### Legacy YAML mapping

Legacy YAML is optional. To use it instead of the wizard, enable the sensor
above, configure one mapping per DCM config entry in Home Assistant's
`configuration.yaml`, then restart Home Assistant. Replace the sample entry ID
with the actual config entry ID, available from the HA template function
`config_entry_id('sensor.daikin_cycle_ml_emhass')`. Store the **EMHASS** API
token in `secrets.yaml`. Use HTTPS with a valid certificate, or HTTP [inside your home network](#which-address-do-i-use).
DCM sends the token only to that origin and refuses redirects.

```yaml
daikin_cycle_ml:
  emhass:
    "REPLACE_WITH_ENTRY_ID":
      origin: https://optimizer.example.org:5000
      token: !secret emhass_api_token
      revision: "living-room-v1"
      load_index: 0
      step_seconds: 1800
      meter: sensor.heat_pump_energy
      dedicated_meter_confirmed: true
      counter_id: "REPLACE_WITH_HARDWARE_UNIQUE_ID"
      sync: false
```

Check the actual load mapping and dedicated electricity meter before enabling.
Use the hardware unique ID from the entity registry. Change the revision and
restart when the mapping, meter or optimizer changes. Use 300, 600, 900, 1800
or 3600 seconds matching the run. The server must serialize runs. Its API has
second-resolution timestamps and cannot prove identity across simultaneous
optimizers. Never use a whole-home, estimated or shared meter.

### Optional automatic model sync

For a **dedicated, isolated EMHASS instance only**, select both sync
and isolation in the wizard or set both
`sync: true` and `isolated_optimizer: true` in the mapping. First disable
continual publishing, other optimization jobs and dispatch automations on
that instance. Verify its saved forecasting and tariff settings and review
the exported power limits. A solve **replaces the latest EMHASS plan**.
Keep both dedicated sync switches off on a shared server. Use the [schedule integration](#connect-your-existing-schedule) for per-request enrichment.

With a ready, house-only model DCM submits fresh runtime heat topology to
`/action/dayahead-optim` at most every 30 minutes per session. This uses load
0 and half-hour slots over one local calendar day (usually 48, but 46 or 50
across a one-hour daylight-saving change). Use the same time zone in EMHASS
and Home Assistant to verify a shortened or extended civil-day horizon.
Saved EMHASS settings stay intact. DCM checks the new run timestamp and
returned grid. No tank, hybrid, whole-home or device
mapping is pushed. Partial exports suppress submissions. No equipment command,
publish-data action or blueprint change is issued.

### Results and evidence

The sensor's `bridge` attribute refreshes every minute. Check `status`, `last_sync`,
`generated` and `plan` (UTC epoch seconds and W). A failed read clears the displayed
schedule. A previously captured slot can still be scored. Scoring needs the plan and
meter to measure the same uses. A whole-pump meter can be compared when the
reviewed, unchanged topology provides both a space-heating load and a domestic
hot-water load for the same pump. Other appliances are never counted. A
space-only plan cannot score a whole-pump meter: native hot water could run
outside the plan. DCM still shows the measured consumption and the upcoming
plan, but leaves the comparison and verified savings unavailable. If your
meter measures only space heating, explicitly confirm that scope during setup
(or set `heating_only_meter: true` in the legacy YAML mapping).

The rolling 24-hour
comparison lists eligible and paired slots, coverage, paired kWh totals and
mean absolute error. Each slot belongs to the last run captured before it
began. For existing installations, HA private storage retains a bounded
window of pre-issued pump slots and the last preview fingerprint. Restart
restores elapsed comparisons for the same mapping. Future plans require a
fresh API read. No command authority or verified savings carry over.
Disconnect removes the local history and preview. No full household plan,
token or study input is saved to the DCM database.

- **Counter mode** requires a dedicated HA energy sensor with state class
  `total_increasing`, Wh or kWh and a hardware `sample_utc` timestamp at each
  exact boundary on the accepted plan's time grid. Keep each boundary
  available until the next poll. Missing samples, counter decreases or a
  changed reset marker invalidate the interval. If a replacement plan uses a
  shifted grid, overlapping intervals are not counted twice.
  A counter without timestamps cannot provide this evidence.
- **Interval mode** omits `counter_id`. The bound sensor must publish completed
  interval kWh with UTC ISO timestamps `start` and `end`, plus `entry_id`,
  `load_index`, `revision`, `meter` (the configured entity ID), `complete: true`
  and `reset: false`. Use an independent producer that checks continuity.
- **Savings studies** optionally add two distinct sensor IDs, `baseline` and
  `witness`. Both use the same interval fields. The independent baseline must
  publish expected kWh before the slot with `independent: true`, a `study` ID
  and `eur_per_kwh`. The first accepted value is frozen. After the slot the
  witness must report the metered kWh, same study and marginal tariff, the
  exact run's UTC `generated_at` and true flags for `executed`, `exclusive`,
  `matched_conditions`, `comfort_met` and `tariff_verified`. These attestations
  must come from an independent monitoring system. DCM validates their
  consistency and cannot establish their physical accuracy. Never hard-code them.
  For PV, batteries or variable prices, leave savings unavailable unless the
  same marginal rate genuinely applies to both cases for the full slot.

Only matched study slots contribute to `saved_kwh` (baseline minus metered)
and `saved_eur` (the signed difference times the slot tariff). Losses remain
negative. With no valid study these values stay null. The Savings ledger
exposes this snapshot under `external.emhass` at its next refresh, separately
from blueprint totals. See the [verification contract](roadmap/EMHASS_PLAN_COMPARISON.md).
Physical field verification remains open in #877.

Turn the diagnostic sensor off again if you no longer want to export these
values. Nothing needs to be removed from Daikin's native Planner. Keep any
home-specific model, entity identifiers, tariffs and credentials private.
