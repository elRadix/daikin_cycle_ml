# EMHASS in Home Assistant · one Daikin heat pump

[Quick start](#quick-start) · [Connect a schedule](#connect-your-existing-schedule) · [Planner](#read-the-planner-chart) · [Power feedback](#optional-closed-loop-heating) · [Preheat](#preheat-before-the-room-gets-cold) · [Hot water](#heat-the-tank-during-an-emhass-interval) · [Troubleshooting](#read-the-result-and-troubleshoot) · [Undo changes](#change-or-disconnect)

[Nederlands](#nederlands) · [Français](#français) · [Italiano](#italiano)

**No EMHASS installed?** Use the [built-in Planner](../dashboard/cards/daikin-planner-card/README.md#installation).
If you already run EMHASS, choose how much of this flow you want to use.

```mermaid
flowchart TD
    A["DCM learns from the heat pump"] -->|Enrich example| B["Existing schedule with DCM inputs"]
    B --> C["EMHASS optimizes the household"]
    D["Solar, battery, EV and tariffs"] --> C
    E["Existing schedule in Monitor"] --> C
    C --> F["DCM retrieves the plan"]
    F --> G["Planner compares plan and meter"]
    F --> H{"Eligible request and authorized native control?"}
    H -->|No| I["No equipment change from this plan"]
    H -->|Yes| J["NCO checks and applies the change"]
    J --> K["Independent device feedback"]
    K --> A
```

**Want to see your existing heating plan?** Start with **Monitor**. Home Assistant
can connect and display the plan without YAML. You can leave your current
EMHASS automation running.

**Want EMHASS to use what Daikin Cycle ML (DCM) learned?** Choose the mode
below that matches how you configured the pump. Then connect your existing
automation once. Saving the wizard alone does not change a scheduled request.

> [!IMPORTANT]
> [Install v2.0.0-beta.18](BETA.md#install-the-beta) for the wizard, preheat and tank details.
> Beta.8 predates the wizard. The screenshots use demo data in Home Assistant and the Planner.
> The bridge never sends a heating command. Physical operation and savings
> still need verification on your installation.

## Quick start

### 1. Find your setup

Look at **Configuration → Heat topology** in EMHASS and at the request
your automation sends. A topology describes which heat source supplies
the house or hot water tank. A numbered load might instead be an EV.

| What you have | Choose in DCM | Schedule change |
|---|---|---|
| A saved heat topology with one heat pump and one house, and you want to view the plan | **Monitor** | None |
| The same topology, and you want DCM to supply learned heating values | **Enrich** | Connect once |
| Solar, battery or other loads, but no heat pump model and no saved topology | **Append** | Connect once |
| Your automation sends one `thermal_battery` inside `def_load_config`, with no saved topology | **Thermal battery** | Connect once |
| You know the pump's load number, but none of the above applies | [Manual connection](#manual-connection-or-dedicated-optimizer) with both switches off | None |
| A separate optimizer used only for DCM experiments | [Dedicated optimizer](#optional-automatic-model-sync) | DCM starts its own solves |

The first four options use **Existing installation · one heat pump**.
If you only have a whole-home meter, skip the connection and use
[manual export](#manual-export-only). The native DCM Planner works without EMHASS.

### 2. Open the wizard

You need a running [EMHASS](https://github.com/davidusb-geek/emhass/releases) server, version 0.20.0
or newer, or the
[Home Assistant app](https://github.com/davidusb-geek/emhass-add-on/releases)
with forecasts, tariffs, a trusted HTTPS address and an EMHASS API token.

In **Settings → Devices & services → Daikin Cycle ML**, select **Configure**
for the correct pump, then **EMHASS** below **Energy**.

![Home Assistant options with EMHASS below Energy](images/emhass/configure.png)

Choose **Existing installation · one heat pump** for the first four modes.
**Test connection and configure** opens the separate manual form.

![EMHASS menu showing automatic detection, manual setup and disconnect](images/emhass/menu.png)

### 3. Enter the connection and meter

| Field | What to enter |
|---|---|
| **HTTPS address** | The address Home Assistant can reach, such as `https://emhass.example.org:5000`. Verify any suggestion before entering the token. Use **Add custom item** if necessary. Omit dashboard links and paths such as `/api/v1/plan`. |
| **EMHASS API token** | The token from your EMHASS server, at least 16 characters without spaces. Keep your Home Assistant access token out of this field. |
| **Heat pump electricity meter** | A cumulative electricity sensor in Wh or kWh, such as `sensor.heat_pump_energy`. A live power reading in W, a solar meter or grid import cannot substitute for this. |
| **This meter measures only this heat pump** | Confirm that this meter excludes every other appliance. DCM cannot check the wiring. |
| **This meter measures space heating only** | Check only if the meter excludes hot water and all other uses. Leave off for a whole-pump meter. A space-only plan cannot verify a whole-pump total. [How comparisons work](#results-and-evidence) |
| **Independent baseline sensor (optional)** | Leave blank for ordinary monitoring. A savings study needs a prediction of consumption without the intervention before each interval. |
| **Execution and comfort witness (optional)** | Leave blank unless you also supply the baseline. This separate sensor confirms execution, comfort, tariff and metered use after each interval. [Evidence requirements](#results-and-evidence) |

[Open the full Home Assistant form with Monitor selected](images/emhass/shared.png). The screenshot shows the form before meter confirmation.

### Existing installation with one heat pump

The next two steps apply to the first menu option. For the other form,
skip to [manual setup](#manual-connection-or-dedicated-optimizer).

### 4. Choose who makes the plan

| Who makes the plan? | What happens |
|---|---|
| **DCM** | DCM reads the EMHASS plan and compares it with your meter. Nothing else changes. Start here. |
| **EMHASS** | The heat pump follows the EMHASS plan. DCM reads your saved EMHASS configuration and turns on every option that fits: learned house and tank values, fewer starts, room heating, hot water and power feedback. Connect your schedule once and turn on the functions in **Planner → Control**. |
| **My own choice** | You set each option below yourself. |

Before you choose **EMHASS**, [verify a scheduled result](#check-the-result-before-enabling-native-restrictions)
and check [who controls the pump](CONTROL.md). The review page shows what DCM chose.
Hot water is included when EMHASS has exactly one tank on this heat pump. Power feedback is
on when the device of your energy meter has exactly one power sensor. Preheating stays off.

If the plan is missing, old or does not match, Room start/stop and the moved hot-water run use DCM's own rules again.

### Your own choice of mode and optional fields

For a first **Monitor** connection, confirm the meter and its scope above.
Leave the load number empty and the optional control switches off. DCM checks each pump flow against a unique set of minimum
and maximum temperatures. Ambiguous or missing limits can leave a plan unverified.

| Mode or field | What it does |
|---|---|
| **Monitor** | Reads your saved plan. Keep your schedule running as it is. No changes to the heating model or control permissions. |
| **Enrich** | Offers learned heat loss, thermal mass, room temperature and pump efficiency for each request. When EMHASS already uses `building_demand`, DCM leaves heat loss to that model. |
| **Append** | Adds a heating draft after existing electrical loads for this request only. Requires a complete DCM house model, a 30-minute interval and no existing pump model. Check the proposed power and comfort limits. Avoid duplicating an existing pump load. |
| **Thermal battery** | Changes only the fitted Carnot efficiency of one heating load supplied by your automation. Existing volume, limits and demand stay in place. Constant-efficiency and cooling loads are unsupported. |
| **Thermal battery load number** | Fill this in only for Thermal battery. Count from zero. For `P_deferrable1`, enter **1**. Confirm that the automation always puts the pump at that index. |
| **Include learned hot water use** | Requires **Include hot water**, a learned profile and a tank with no other demand source. DCM checks the alignment of 48 half-hour estimates. Leave off if your automation already supplies demand. |
| **Include hot water** | Enrich only. Confirm one domestic tank on this pump to supply its volume, standing heat loss and temperature. Existing temperature limits and draw schedules remain in place. |

### Optional control settings

Leave these off until you have [verified a scheduled result](#check-the-result-before-enabling-native-restrictions)
and checked [who controls the pump](CONTROL.md).

| Option | What it does |
|---|---|
| **Restrict native control** | Leave off for initial testing. Unavailable in Monitor. An optional check can veto an already authorized native trim. It cannot grant permission to control the pump. [How the check works](#check-the-result-before-enabling-native-restrictions) |
| **Follow EMHASS with NCO feedback** | Optional. Requires the restriction above and a live power sensor. [Check requirements and behavior](#optional-closed-loop-heating). |
| **Preheat inside the comfort band** | Off by default. Requires NCO feedback and a matched temperature forecast. Allows a 1 K trim below your room target. |
| **Follow EMHASS hot water slots** | Off by default. Requires Enrich, Include hot water and Restrict native control. Use a [qualified Extra profile](#heat-the-tank-during-an-emhass-interval) for P1/P2, Onecta or ESPAltherma v2. |
| **Follow the plan for room heating** | Off by default. Requires Restrict native control and Room start/stop on Automatic or Ask. [How it works](#room-heating-follows-the-plan). |
| **Fewer starts** | Off by default. Enrich and Append only. [How it works](#fewer-starts). |
| **Dedicated heat pump power** | Select the measured W or kW sensor from the same device as the energy meter. Leave empty when feedback is off. |

### 5. Review and save

Select **Next**. DCM checks the API, meter and mapping without starting a live
optimization. If there is no plan yet, check the columns after the first run.

![Review heat pump settings with space heating on load 2 and a tank on load 3](images/emhass/review.png)

In this **Enrich** example, two existing loads occupy positions 0 and 1.

| Review value | Meaning |
|---|---|
| `load_index: 2` | `P_deferrable2` is space heating. Verify this against the EMHASS configuration. |
| `other_hp_loads: [3]` | Load 3 is the tank in this example. DCM counts both flows for the pump meter even if you leave tank updates off. |
| `step_seconds: 1800` | Each plan interval lasts 30 minutes. DCM polls once a minute. |
| `NCO: False` | The optional EMHASS restriction is off. This does not change the native control mode. |
| `house.thermal_mass: [5.5, 6.0]` | The first number is the existing value and the second is DCM’s proposal in kWh/K. Heat loss uses kW/K, start temperature uses °C and Carnot efficiency is a fraction. |

Select **Submit** only if the pump, meter and load assignments agree.
DCM enables its EMHASS diagnostic sensor automatically.

- **Monitor** users can stop here. Let your usual optimization run, then open [Planner & Control → EMHASS](#read-the-planner-chart).
- **Enrich**, **Append** and **Thermal battery** users continue below. Your current automation still sends its original request until you connect it.

## Connect your existing schedule

Keep your current trigger, forecast inputs, tariffs, battery settings,
authentication and publish steps. Back up the automation before editing.
The wizard never rewrites it or the saved EMHASS configuration.

> [!NOTE]
> EMHASS optimizes the whole household. Changing the heating model can shift
> EV charging and battery use even when their settings stay identical.
> Review the resulting plan before using it for equipment control.

1. Find the action that already requests a day-ahead or MPC optimization.
   Use the **complete** request body as a dictionary. In this example it
   is named `original_request`. Replace that name with your existing variable.
   If your request is JSON text, convert it to a dictionary with `from_json` first.
2. In your automation, add **Prepare EMHASS request** immediately before the
   optimization action. Use the same DCM entry and optimization action.
   The YAML below adds that one action. Replace the sensor ID
   with the one listed under your Daikin device.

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

3. Change the body of your **existing** optimization action to use the
   returned payload. For a JSON body, use the expression below. For an
   action that accepts a dictionary, omit `| to_json`. The fallback keeps
   the original request available if the preparation action fails.

```jinja
{{ (dcm_run | default({})).get('payload', original_request) | to_json }}
```

4. Let the automation run once and inspect its trace. Check `dcm_run.status`
   against the table below. Then open the Planner. Do not start a second
   optimization to check the first one.

| Action field | How to set it |
|---|---|
| `entry_id` | Use the DCM config entry that owns the EMHASS diagnostic sensor. Verify the template in **Developer tools → Template**. |
| `action` | Use `dayahead-optim` for day-ahead or `naive-mpc-optim` for model predictive control (MPC). The following live action must use the same name. |
| `payload` | Include the original forecast inputs and any MPC horizon and battery charge state. Pass credentials separately in the existing HTTP action. |
| `compare` | Default `false`. Set to `true` for a second preview using the original request to estimate the difference in household grid cost. Allow extra solver time. |
| `rollback` | Default `false`. Set to `true` to return the original request unchanged. This affects the next request, not an already published plan. |
| `response_variable` | The example saves the result as `dcm_run`. Use the same name in the body template. |
| `continue_on_error` | Allows the automation to proceed to the fallback body if the preparation action raises a recoverable error. |

### Check the result before enabling native restrictions

DCM uses the [EMHASS dry-run endpoint](https://emhass.readthedocs.io/en/latest/passing_data.html).
A preview consumes solver time but leaves the published plan in place.
Your automation remains responsible for the live solve and publication.

| Automation response | Next step |
|---|---|
| `ready` | The preview passed. Send the returned payload unchanged, then look for **Preview matched**. |
| `conflict` | DCM returned the original request. Check for competing topology, load count, interval or thermal settings. |
| `review` | DCM returned the original request. Inspect the dry run, learned inputs and saved configuration. Repeat the wizard if the configuration changed. |
| `busy` | Another preparation is running for this entry. The original request was returned. Avoid overlapping jobs. |
| `inactive` | The original request was returned. Check the entry, mode, meter and rollback setting. |

Only consider **Restrict native control** after the Planner repeatedly
shows **Preview matched**. The check uses space heating alone. A positive
heating slot permits an already authorized increase, and a zero-watt slot
permits an already authorized decrease. A missing match, missing current
slot or report older than two minutes blocks new restricted trims.
Restoration stays available. All native authorization and safety checks
still apply. A matching plan does not confirm that physical equipment ran.

### Optional closed-loop heating

Use this option if you have **one heat pump**, a dedicated electricity
meter with live power and a working [native Comfort Trim setup](roadmap/NC_COMMISSIONING.md).
It is off by default. Keep it off if your existing automation already
writes to the same actuator. Your EMHASS schedule still runs the optimization.

1. With native control off, set up **Enrich**, **Append** or **Thermal battery**.
   Connect the scheduled request as above and confirm **Preview matched**.
   Monitor and dedicated optimizer mode do not offer feedback control.
2. Open **Configure → EMHASS → Existing installation · one heat pump**.
   Select **Restrict native control** and **Follow EMHASS with NCO feedback**.
   Choose **Dedicated heat pump power**. Confirm that the W or kW channel
   measures the same pump as the Wh or kWh counter, especially on a multi-channel
   meter. Both must belong to the same registered device and integration entry.
   A whole-house sensor, computed energy estimate or compressor frequency is unsuitable.
3. Review the pump, meter, power entity and loads. Save, let the next optimization
   complete and check **Planner → EMHASS → Power feedback**. Saving resets
   the mapping and comparison history. A power request alone cannot write.
4. In **Planner → Control**, start with **Ask** on a qualified route. An
   administrator approves each adjustment and its return separately.
   Confirm the actual device reading and restored baseline before considering
   **Act**. Off and Advise remain read-only.

![Example power feedback showing 900 W planned, 450 W measured and an increase request](images/emhass/feedback.png)

In this example the pump draws 450 W below the scheduled 900 W. The Planner
shows the direction requested by the power comparison. Check **Control** for
authorization, blocking conditions and readback. The plan is an interval
average. The controller cannot set compressor watts or force a start or stop.

| Current space heating plan | Measured power | Request before native checks |
|---|---|---|
| Positive | Shortfall exceeds both 150 W and 15% of target | Increase by 1 K below the band or during eligible preheating |
| Zero | Above 150 W | Decrease by 1 K if the room is above its comfort band |
| Positive | Above target | No reduction during a positive heating slot |
| Other cases, including simultaneous tank demand | Any | No new trim |

DCM needs two readings 45–100 seconds apart in the same matched interval
with the same requested direction. A power report older than 90 seconds,
a bridge report older than two minutes, changed settings, mixed loads or
less than a minute left in the slot blocks a new adjustment. The option
does not bypass native authorization, the nine safety gates, room limits,
steady heating, cooldown, defrost, manual override, temperature limits or write budget.

**Act** requests a verified return when the error settles, a new interval
or solve replaces the request, or the evidence disappears. Native ownership,
independent actuator feedback and return checks still apply. If the device
cannot be verified, inspect it locally. A missing signal does not guarantee
a completed return. **Ask** still needs separate approval to return.

#### Room heating follows the plan

Room start/stop needs Onecta or P1/P2. Its own limits always go first. Between them EMHASS sets the time:

| EMHASS plans | Room start/stop |
|---|---|
| A rest at least as long as your shortest rest | May stop heating as soon as the room is above its target. Without a plan it waits for the target plus the margin. |
| Heating at least as long as your shortest run | May end its own stop as soon as the room is below its target. Without a plan it waits for the target minus the margin. |
| A shorter block, or no matching plan | Uses its own rules. |

The frost limit, a cold room, the shortest run, the shortest rest and what DCM learned about your home still count.
DCM never starts heating that it did not stop itself, and it cannot set the power of the compressor.

#### Fewer starts

EMHASS can plan a short run in every cheap half hour. With **Fewer starts** DCM adds a small cost per start to the request
(`startup_penalty`): as much as 3 minutes at full power. A modulating heat pump also gets its lowest measured power
(`min_power`), because EMHASS cannot count starts without it. A `startup_penalty` or `max_startups` you set yourself stays.

In a test with a real EMHASS server and a price that changed every half hour, 24 hours at 12 °C outdoors went from
12 to 7 starts. The planned electricity cost rose by about 5 %. Your result depends on your home and prices.

#### Hot water at the planned hour

With **Follow EMHASS hot water slots** and Smart hot water on **Move**, DCM moves the Daikin hot-water run to the hour
with the most planned tank heating of that day. It keeps its own checks: the hour must fit the Daikin schedule, leave
enough time to change it and not come after hot water you probably need. If the hour does not pass, DCM compares the hours itself.

#### Preheat before the room gets cold

![Heating only with restrictions, feedback and preheat selected in Home Assistant](images/emhass/preheat-options.png)

Select **Preheat inside the comfort band** with the feedback settings above.
With a target of 21 °C and a ±0.3 °C band, a room at 20.8 °C can qualify
while heating is already running. A measured power shortfall must persist.
Both the measured temperature and the warmer of the two forecast boundaries
must leave at least 0.1 °C below the tighter of the comfort ceiling and
EMHASS limits. The forecast peak must also reach the lower band edge.
A missing next boundary blocks preheating. The 1 K step adjusts the heating
offset. The room target stays at 21 °C. Reaching it ends the preheat request.
Thermal inertia can still cause overshoot.

#### Heat the tank during an EMHASS interval

![Enrich options for one tank with Include hot water, Restrict native control and Follow EMHASS hot water slots selected](images/emhass/tank-options.png)

1. In **Enrich**, map one pump serving the house and one tank. Select
   **Include hot water**, **Restrict native control** and **Follow EMHASS hot water slots**.
   Review the mapping, save and run your connected schedule. Power feedback
   is optional for the tank. NCO checks actual tank temperature.
2. Check **Planner → EMHASS → Connection details** for the selected options.
   The tank plan shows electrical watts. A tank-only interval must match the
   reviewed forecast, include at least 0.1 kWh and have at least a minute left.
   Missing or mixed plans block the boost, including fallback to a local boost.
3. In **Control**, open **Hot water** and choose
   **Extra reheat besides the schedule** as the strategy. Use **Auto** with
   one supported endpoint or choose the method below. On a new installation,
   [request Automatic and review the paired device](CONTROL.md#automatic-control-by-function).
   If a linked profile already offers Ask, use it for the first supervised trial.
   Leave optional entity overrides empty and verify the independent feedback channel.
4. Verify the proposed change, readback and return in **Control**. Ask needs
   separate approval for the return. Act requests restoration automatically.
   A changed plan, expired interval or lost plan also ends the request.
   The same interval cannot trigger another boost.

**Read a tank slot.** From 19:00 to 19:30 the plan assigns all 634 W to
hot water and 0 W to space heating. That gives 0.317 kWh of planned electricity
over half an hour. Check **Control** for execution and the meter for actual use.

![Planner showing a tank-only half-hour at 634 W](images/emhass/tank-plan.png)

| Connection | Method | What NCO can change | When it returns |
|---|---|---|---|
| P1/P2 MQTT | Switch | Turn the paired DHW boost switch from off to on | Turn that switch off |
| Onecta | Performance | Change the water heater from `heat_pump` to `performance` | Restore `heat_pump` |
| ESPAltherma v2 | Target | Temporarily raise the RAM target within device and plan limits | Restore the previous target |

**P1/P2 and Onecta** accept a boost command without a temperature argument.
The [independent gateway](roadmap/NC_DEVICE_REPORTS.md#measurement-contract)
must report the actual device-enforced boost limit in `boost_limit_c`.
A normal tank setpoint or a forecast cannot establish this limit. If the
gateway cannot confirm it, keep monitoring. The checkbox alone cannot
enable physical writes. A limit above the lower of the EMHASS target,
solver maximum and 60 °C blocks the request. With a 52 °C boost limit,
NCO requests a return at 49 °C to allow for residual heat. Actual temperature
may continue to rise. NCO never changes the configured boost limit.

- **P1/P2** needs a live write budget with room for both writes above the
  configured minimum. NCO leaves an already active boost alone.
- **Onecta** needs both operation modes available on the water heater.
  NCO leaves a switched-off heater or existing boost alone. The integration
  can display the requested mode before a fresh cloud poll confirms it.
  Do not count this display as readback. Neither route edits schedules.
- **ESPAltherma v2** can raise a 51 °C target with a 5 K boost to 54 °C when
  the plan caps it there. NCO requests restoration to 51 °C at that target.
  ESPAltherma v1 has no supported write route here.

Reserve, fresh tank readings, disinfection clearance, peak protection,
independent readback and all nine NCO gates still apply. If the device or
the gateway goes offline, check the tank locally. A requested return can
remain pending until fresh evidence is available.

**Choose one control owner.** Both options can appear in the plan. While
Comfort Trim owns the installation, Smart Hot Water cannot write. Finish
and verify any pending return before switching. Enabling the options alone
does not transfer ownership or change the EMHASS configuration, other loads,
battery, PV settings or Daikin schedules.

**To stop**, use **Stop automatic control** in Act or approve the return
in Ask. Confirm restoration before editing the wizard or disconnecting.
Clear the preheat and hot water options first. Clear **Follow EMHASS with NCO feedback** to use the directional restriction
alone. Reauthorize native operation after changing the feedback configuration.
Setting the preparation action to rollback withdraws the plan and blocks
new restricted trims. It does not stop all native control.

Container tests use simulated devices and electrical readings. They cannot
establish equipment-specific behavior or savings in your home.

## Manual connection or dedicated optimizer

Choose **Configure → EMHASS → Test connection and configure**. This route
uses the single load number you enter. If heating and hot water are
separate flows on the same meter, use the existing installation wizard
to compare their combined consumption.

### Select the load

![First half of the form with an example HTTPS address, masked token, dedicated meter and heating load 0](images/emhass/connection.png)

| Field | What to enter |
|---|---|
| **HTTPS address** | Check the suggested server before entering a token. If HA has no matching device or integration address, type your own and choose **Add custom item**. Use only the origin, for example `https://emhass.example.org:5000`. Omit paths such as `/api/v1/plan` and HA dashboard links. The certificate must be trusted by HA. |
| **EMHASS API token** | Enter the token configured on that EMHASS server, at least 16 characters without spaces. Keep your Home Assistant access token out of this field. |
| **Heat pump electricity meter** | Select the physical sensor that totals electricity consumed by this heat pump, such as `sensor.heat_pump_energy`. It must report Wh or kWh. A live power reading in W, solar production or grid import will give the wrong comparison. |
| **This meter measures only this heat pump** | Check this required box only after verifying the meter wiring or source. Automatic discovery can identify compatible sensors but cannot tell what they measure. |
| **This meter measures space heating only** | Enable only if the physical meter excludes domestic hot water and other loads outside space heating. Leave off if it measures the whole heat pump. |
| **Heating load index** | Enter the number after `P_deferrable` for the heating load. For example, choose **0** for `P_deferrable0` or **2** for `P_deferrable2`. If load 0 is an EV charger, choose the actual heating load instead. |

### Choose the interval and operating mode

Scroll down in the **same form**. For a first connection, match the plan
interval, leave both switches off and leave both optional sensors blank.

![Second half of the form with 30 minutes selected, sync off and both study sensors blank](images/emhass/options.png)

| Field | What to choose |
|---|---|
| **Plan interval** | Match the EMHASS optimization time step. Choose 5, 10, 15, 30 or 60 minutes. A 24-hour plan with 48 equal slots uses **30 min**. This is separate from DCM’s one-minute polling interval. |
| **Sync the learned model every 30 minutes** | **Off** reads your existing plan. **On** lets DCM submit its learned house model when ready and ask EMHASS for a new day-ahead plan. Each successful solve replaces the latest plan on that server. |
| **Dedicated optimizer with publishing and dispatch off** | Leave off for read-only mode. Check only after you have disabled competing jobs, continual publishing and device-control automations on a separate optimizer. The checkbox confirms that you did this. It does not disable anything for you. |
| **Independent baseline sensor (optional)** | Leave blank for the automatic historical comparison. For a savings study, select a separate sensor that predicts electricity use without the intervention **before** each slot. |
| **Execution and comfort witness (optional)** | Leave blank unless running a study. Select a different sensor that independently confirms execution, comfort, exclusivity, metered use and the tariff **after** the slot. Both study sensors must follow the [evidence requirements](#results-and-evidence). |

**Using a shared EMHASS server?** Keep both switches off. If you have a
[dedicated optimizer](#optional-automatic-model-sync), use load **0**, select
**30 min** and enable both switches together. Sync uses temporary run settings
and leaves the saved EMHASS configuration intact.

### Test and save

Select **Next**. DCM checks the run and plan APIs without starting a new
optimization. If a plan exists, DCM also checks the load and interval. If there is
no run yet, only the connection can be tested. Check the address, load number and meter before saving.

![Connection successful with load 0 and runtime sync set to False](images/emhass/confirm.png)

For read-only mode, check that **Runtime sync enabled = False**. Select
**Submit** to save. DCM enables its EMHASS diagnostic sensor automatically.

Open **Planner & Control → EMHASS**. In read-only mode, let your existing
EMHASS schedule run or start an optimization in EMHASS. In sync mode, DCM
waits until the house model is ready. Expand **Upcoming heating plan** to
see planned power in watts. The comparison needs one complete interval
that DCM received before it began.

## Read the Planner chart

Open **Planner & Control → EMHASS**. Read the status beside EMHASS
first. The line below shows your mode, the optimization type when known,
the interval length and when EMHASS generated the plan.

The blue panel shows the first current or upcoming interval. In this example,
the pump is scheduled to draw **900 W** in total. **700 W** goes to space
heating. The other **200 W** belongs to another flow on the same pump.
The bars show how scheduled power changes. Expand **Upcoming heating plan**
for local dates, times and values. These are targets, not live power readings.

Expand **Connection details** to check the heating load number, other pump
loads and electricity meter. Depending on the mode, you can also check
tank updates, learned hot water demand and the restriction on NCO trims.
The restriction can block a trim that was already authorized. Viewing
the tab never starts the pump. Use **Setup guide** to return here.

![Planner showing Preview matched with projected cost moving from 4.32 to 4.16 and no verified savings](images/emhass/matched.png)

The screenshots use example data. The three comparisons answer different questions.

| Question | Example | Interpretation |
|---|---|---|
| Did the heat pump follow the plan? | 3.60 kWh planned, 3.63 kWh metered | The pump used **0.03 kWh more** than planned over 12 exact pairs. |
| Did the household forecast improve? | 4.32 → 4.16 | Projected grid cost fell by **0.16** in the tariff currency, including export revenue. This appears with `compare: true` and a matching plan. |
| Did the pump use less than usual? | Baseline minus use = 0.36 kWh | The pump used **0.36 kWh less** than the historical reference. Verified savings remain unknown. |

For a tank setup, compare the load numbers with your own EMHASS configuration.
Here space heating uses load 2 and the tank uses load 3. **Tank control option**
is on and **Preheat option** is off. These settings alone do not authorize a boost.

![Expanded connection details with heating load 2, other pump load 3 and the selected options](images/emhass/tank-details.png)

### Read the bars and exact pairs

![Example Monitor chart with 12 paired intervals](images/emhass/planner.png)

| Display | How to read it |
|---|---|
| Blue, green and orange bars | Blue is planned energy. Green is a measured interval with exact timestamps. Orange marks an estimate based on HA report times. Expand **Intervals (kWh)** for individual values. |
| **Metered − planned** | Positive means more electricity than planned. Negative means less. Wait for one complete interval received before it began and matching meter readings. |
| **Exact pairs** and **Mean error** | The totals compare only intervals with exact matches. Here all 12 matched. Mean error averages the absolute difference per interval, so positive and negative errors cannot cancel. |
| Black marks and **Historical comparison** | DCM uses the median for the same local time on at least three prior days within the last 14 days. The comparison can include estimates. A positive value means lower use than usual. |
| **Verified savings** | Historical differences alone cannot establish savings. This remains empty until exact readings and both independent study sensors agree. A negative result indicates a loss. |

### When does the EMHASS tab appear?

The Planner and default-tab picker show **EMHASS** only for a configured
bridge. Enabling only the export sensor leaves it hidden. Removing the bridge
through **Configure → EMHASS → Disconnect** returns the Planner to **Today**.
If only the browser loses its Home Assistant connection, the tab instead hides
current requests, upcoming slots and forecast costs. The last received comparison
remains available as historical data. This does not indicate an EMHASS API outage.

![Broken chain on the EMHASS tab and the label Connection broken](images/emhass/disconnected.png)

| Planner message | Meaning and action |
|---|---|
| **Connected** | A plan is available. In Monitor, DCM checked the saved temperature limits. With manual mapping, you are responsible for the selected column. |
| **Preview matched** | A new live run of the same type completed within three minutes of the preview with matching times, electrical power and predicted temperatures for every pump flow. EMHASS provides no unique run ID. |
| **Plan unverified** | DCM withheld the plan. Check for changed forecasts, swapped load order, ambiguous temperature limits, competing solves or a skipped preparation action. |
| **Connected · No current plan** | The API responded. Check for a successful optimization, correct load and interval. A successful connection test can precede the first plan. |
| **Settings changed · review connection** | The saved EMHASS configuration changed. An EMHASS update can do this too, because it adds new settings. Reopen the wizard and confirm the mapping before trusting another plan. |
| **⛓️‍💥 Connection broken** | The configured tab stays visible. Check the server, HTTPS certificate and token. DCM retries automatically and hides the upcoming plan until it can read a usable one. |

### Change or disconnect

- **Pause enrichment** by setting `rollback: true` in the preparation action. Keep the existing automation’s original request available. To remove the action entirely, restore the original body first.
- **Edit the connection** through the same wizard path used for setup. Re-enter the token and check the mode and switches. Saving creates a new mapping and restarts the comparison history.
- **Restart Home Assistant** without changing the mapping to keep up to 15 days of meter history. The existing installation path can also recover elapsed comparisons. Upcoming plans require a fresh read. Verified savings and control permissions are never restored from that history.
- **Disconnect** through **Configure → EMHASS → Disconnect** to remove the local connection, preview and history. This also suppresses an older YAML mapping. Your EMHASS configuration and automation remain in place. Protect HA backups because they may contain the stored token.


## Read the result and troubleshoot

| If you see… | Check… |
|---|---|
| No EMHASS option | Check that your installed build includes #1318 and that you opened the integration options for the correct pump. |
| Connection test fails | Check HTTPS, the certificate, the EMHASS token and version: 0.20.0 or newer. DCM checks the plan format, not the version: every format 1.x from 1.1 on works. Redirects are rejected. For sync, check both confirmations, load 0 and 30 minutes. |
| Meter missing from the list | In Developer tools → States, check for device class `energy`, state class `total_increasing` and Wh or kWh. The entity needs a unique ID in the entity registry. Template, integration, DCM and utility meter sensors are excluded. |
| Connected but no plan | Check the latest successful EMHASS run, selected load and interval. A successful API test can occur before the first optimization. |
| Estimated bars but no exact pairs | A regular cumulative meter may lack exact `sample_utc` boundary timestamps. DCM polls every minute and uses fresh reports within 90 seconds of a boundary for estimates. Missing or stale readings can leave gaps. |
| No EMHASS sensor | Show disabled entities, select the correct Daikin device, and enable that entity. |
| Partial export or no house draft | Read `missing`; check room data, a published heat-loss fit, thermal mass and electrical measurements. Use the native Planner while evidence is missing. |
| Unexpected EMHASS load number | A source flow becomes a deferrable load; compare the exact flow and load index, particularly if your topology also includes other loads. |
| No predicted room temperature | Check the load is thermal and mapped to the house, the solve succeeded and the expected output was published. |
| Infeasible solve | Check the starting room reading, units, rated limits, comfort bounds and number of slots. Use the existing native schedule; do not bypass equipment limits. |
| Plan visible but no measured result | EMHASS's published `p_deferrable{k}` and `temp_predicted{k}` are plans, not proof of dispatch. Keep missing comparison data, cost and savings unscored. |

## Manual export only

Skip this section if you use the wizard. Use this alternative to copy a house model without connecting the two systems. The example targets the [0.20.0 heat topology schema](https://github.com/davidusb-geek/emhass/blob/v0.20.0/docs/heat_topology.md).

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

Use the [wizard](#quick-start) for a new connection. The following reference covers existing YAML mappings, isolated optimizers and measurement requirements.

### Legacy YAML mapping

Legacy YAML is optional. To use it instead of the wizard, enable the sensor
above, configure one mapping per DCM config entry in Home Assistant's
`configuration.yaml`, then restart Home Assistant. Replace the sample entry ID
with the actual config entry ID, available from the HA template function
`config_entry_id('sensor.daikin_cycle_ml_emhass')`. Store the **EMHASS** API
token in `secrets.yaml`. Use a trusted HTTPS origin with a valid certificate.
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

## Nederlands

Open **Instellingen → Apparaten en diensten → Daikin Cycle ML → Configureren → EMHASS**. Kies **Bestaande installatie · één warmtepomp**. Controleer het HTTPS-adres en gebruik het EMHASS-token en een aparte elektriciteitsmeter voor de warmtepomp in Wh of kWh.

- **Wie maakt het plan?** Met **DCM** toont EMHASS alleen zijn plan. Met **EMHASS** volgt de warmtepomp dat plan en kiest DCM de juiste opties. Met **Eigen keuze** stel je de onderstaande opties zelf in. Je zet elke regeling nog zelf aan in de Planner-kaart.
- **Monitor** leest het bestaande plan zonder YAML. Laat de schakelaars uit. Controleer **Planner & Control → EMHASS** na de volgende optimalisatie.
- **Enrich** gebruikt geleerde waarden voor een bestaand warmtemodel. **Append** voegt een ontbrekende pomp toe aan één aanvraag met stappen van 30 minuten. **Thermal battery** past alleen het rendement aan van de opgegeven last. Het eerste lastnummer is 0.
- Koppel voor deze laatste drie modi [eenmalig de bestaande automatisering](#connect-your-existing-schedule). De wizard past die niet zelf aan. Met `rollback: true` gebruikt de volgende aanvraag opnieuw de oorspronkelijke gegevens.
- **Vooraf getest plan bevestigd** betekent dat de pompgegevens overeenkomen met de simulatie. **Plan niet bevestigd** vraagt om controle van de lastnummers en de automatisering. ⛓️‍💥 betekent dat de verbinding verbroken is. Een lagere kostenraming is geen bewezen besparing.

[Stappen met schermafbeeldingen](#quick-start) · [Grafiek lezen](#read-the-planner-chart)

**Alleen handmatig exporteren**

1. Open in Home Assistant **Instellingen → Apparaten en diensten → Entiteiten**.
   Toon uitgeschakelde entiteiten en schakel de EMHASS-sensor van de juiste
   Daikin in. Bekijk `status` en `missing` in **Ontwikkelaarshulpmiddelen →
   Statussen**.
2. Open **Configuration → Heat topology** in EMHASS en bewaar eerst je
   huidige configuratie. Gebruik het exportobject als concept. Vervang de
   voorbeeldwaarden, controleer het **elektrische vermogen in W** en geef
   voor elke tijdstap een maximale kamertemperatuur op.
3. Start een testoptimalisatie in EMHASS met eventuele aansturingsautomatiseringen
   uitgeschakeld. Controleer het beginpunt en de voorspelde temperaturen.
   Een plan is geen bewijs van uitvoering of besparing. Je kunt de sensor
   weer uitschakelen; de ingebouwde Planner blijft werken.

## Français

Dans **Paramètres → Appareils et services → Daikin Cycle ML → Configurer → EMHASS**, choisissez **Installation existante · une pompe à chaleur**. Vérifiez l’adresse HTTPS, le jeton EMHASS et le compteur électrique dédié en Wh ou kWh.

- **Monitor** lit le plan sans YAML. Laissez les options désactivées et consultez le planificateur après la prochaine optimisation.
- **Enrich** complète un modèle existant. **Append** ajoute une pompe absente pour une requête au pas de 30 minutes. **Thermal battery** ajuste uniquement le rendement de la charge indiquée. La numérotation commence à 0.
- Pour ces trois derniers modes, [reliez une fois votre automatisation](#connect-your-existing-schedule). L’assistant ne la modifie pas. Avec `rollback: true`, la prochaine requête reprend les données initiales.
- **Simulation confirmée** indique une concordance avec le plan réel. Si le plan reste non vérifié, contrôlez les charges et l’automatisation. ⛓️‍💥 signale une perte de connexion. Une baisse du coût prévu ne prouve pas une économie.

[Étapes illustrées](#quick-start) · [Lire le graphique](#read-the-planner-chart)

**Export manuel uniquement**

1. Dans Home Assistant, ouvrez **Paramètres → Appareils et services → Entités**.
   Affichez les entités désactivées et activez le capteur EMHASS du bon appareil
   Daikin. Consultez `status` et `missing` dans **Outils de développement →
   États**.
2. Dans EMHASS, sauvegardez la configuration actuelle puis ouvrez
   **Configuration → Heat topology**. Utilisez l'objet exporté comme brouillon.
   Remplacez les valeurs de l'exemple, vérifiez la **puissance électrique en W**
   et renseignez une température ambiante maximale pour chaque pas.
3. Lancez une optimisation d'essai en laissant les automatismes de commande
   désactivés. Vérifiez la température de départ et les prévisions. Un plan
   ne prouve ni l'exécution ni les économies. Désactiver le capteur ne change
   pas le fonctionnement du planificateur natif.

## Italiano

In **Impostazioni → Dispositivi e servizi → Daikin Cycle ML → Configura → EMHASS** scegli **Impianto esistente · una pompa di calore**. Verifica indirizzo HTTPS, token EMHASS e contatore elettrico dedicato in Wh o kWh.

- **Monitor** legge il piano senza YAML. Lascia disattivate le opzioni e controlla il pianificatore dopo la prossima ottimizzazione.
- **Enrich** integra il modello esistente. **Append** aggiunge una pompa mancante per una richiesta con intervalli di 30 minuti. **Thermal battery** aggiorna solo il rendimento del carico indicato. La numerazione parte da 0.
- Per queste ultime tre modalità [collega una volta l’automazione](#connect-your-existing-schedule). La procedura guidata non la modifica. Con `rollback: true` la richiesta successiva usa i dati originali.
- **Simulazione confermata** indica che il piano coincide con la simulazione. Se il piano non è verificato, controlla i carichi e l’automazione. ⛓️‍💥 indica un problema di connessione. Un costo previsto inferiore non dimostra un risparmio.

[Guida illustrata](#quick-start) · [Leggere il grafico](#read-the-planner-chart)

**Solo esportazione manuale**

1. In Home Assistant apri **Impostazioni → Dispositivi e servizi → Entità**.
   Mostra le entità disabilitate e attiva il sensore EMHASS del dispositivo
   Daikin corretto. Controlla `status` e `missing` in **Strumenti per
   sviluppatori → Stati**.
2. In EMHASS salva una copia della configurazione e apri
   **Configuration → Heat topology**. Usa l'oggetto esportato come bozza.
   Sostituisci i valori di esempio, verifica la **potenza elettrica in W**
   e imposta una temperatura ambiente massima per ciascun intervallo.
3. Esegui un'ottimizzazione di prova lasciando disattivate le automazioni
   di comando. Verifica la temperatura iniziale e le previsioni. Un piano
   non dimostra l'esecuzione o il risparmio. Disattivare il sensore non
   modifica il pianificatore nativo.
