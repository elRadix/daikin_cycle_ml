# Test Daikin Cycle ML v2.0.0-beta.12

**Start with monitoring and advice.** You can test heating plans, hot water,
solar forecasts and costs without giving DCM permission to change your pump.
This is an opt-in prerelease for Home Assistant 2026.9 or newer.

[Install](#install-the-beta) · [New users](#new-installation) · [Upgrade](#existing-installation) · [What to check](#check-in-beta12) · [Nine functions](#which-functions-can-i-test) · [Quiet Hours](#quiet-hours) · [Connections](#check-the-control-route) · [EMHASS](#connect-emhass) · [Rollback](#going-back-to-stable) · [Feedback](#reporting-a-problem)

**Check availability first.** Look for **v2.0.0-beta.12** marked **Pre-release**
on [GitHub Releases](https://github.com/elRadix/daikin_cycle_ml/releases).
If it is missing, stay on your installed version and use its matching guide
([beta.11](https://github.com/elRadix/daikin_cycle_ml/blob/v2.0.0-beta.11/docs/BETA.md)).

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
2. Choose **Download** for a new installation or **⋮ → Redownload** to update.
   Enable **Show beta versions**, select **v2.0.0-beta.12** and confirm.
3. Restart Home Assistant. Hard-refresh your browser with **Ctrl + Shift + R**.
   In the Companion App, use **Settings → Companion App → Troubleshooting → Reset frontend cache**.
4. Verify the installed version is **2.0.0-beta.12**. If you already have DCM,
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

**Fixed tariff?** An imported Efficient Heating Timing blueprint remains
advice-only on a fixed tariff. It cannot grant native automatic control.
A separate eligible native profile needs its own authorization, measured
COP and heat-arrival evidence. Do not remove a working original to force setup.

## Check that it works

Open **Developer Tools → States** and compare the source with the cards while
the pump is running. During a timing hold, individual readings expire after
two minutes. **≈** indicates a source estimate. A blank gauge can mean the
adapter lacks that measurement. Onecta control alone cannot supply a complete
hydraulic sample.

Use **Edit dashboard → Add card → Daikin Cycle ML · Planner & Control**.
For manual setup use `type: custom:daikin-planner-card`. Select the correct
pump and allow up to 15 minutes for the first plan.

1. In **Today**, compare the room and outdoor readings with the sensors.
   A suggested action can appear while control is Off.
2. In **Plan**, select an hour. Compare the price, weather and solar forecast
   with their sources. Check the Home Assistant time zone if midnight looks wrong.
3. Open **Control**. In the example below, monitoring works and Comfort Trim
   can give advice. Its requested mode is Act, but its effective mode is
   Advise because independent confirmation is missing. The old automation
   being disabled does not establish who controls the pump.

[![English Planner and Control showing monitoring, advice and a blocked Comfort Trim connection](images/control/guide/en-1040-light.png)](images/control/guide/en-1040-light.png)

[Phone view](images/control/guide/en-360-light.png) · [Phone in dark mode](images/control/guide/en-360-dark.png) · [Desktop in dark mode](images/control/guide/en-1040-dark.png)

### Check in beta.12

| Where to look | What to expect |
|---|---|
| **Control → View settings** | Check the selected pump, owner, effective mode and next step for [each function](#which-functions-can-i-test). Keep it Off or in Advise. |
| **Plan → Tomorrow** | Hourly details can use a saved outdoor forecast. Missing hours stay blank. A missing tariff interval can also leave a gap. |
| **Solar Boost** | A sunny hour can lose to a later one if battery charging leaves less power for heating. Compare usable surplus and the battery reserve. Check for missing forecast hours before assuming there is no solar production. |
| **Today and Savings** | A measured period can appear even if yesterday or the lifetime total is unknown. Check partial coverage and [tariff currency](CONFIGURATION.md#49-energy) if an amount is missing. Changing the Home Assistant currency does not convert earlier prices. |
| **Building and COP & Energy** | A measured zero is a reading. A blank or unknown value means the evidence is missing. With separate meters, both readings need fresh values and power units for a total. A separately measured COP can still appear. |
| **Reports** | Gaps show where observations are missing. Reconnecting refreshes the report. Earlier measurements are preserved. |
| **Efficiency → Advice → This week** | Withdrawn advice and windows without a measurable outcome are counted separately from right and wrong. |

**Using a fixed rate in Home Assistant Energy?** Open **Configure → Energy**.
When a single grid meter and fixed rate are identified, confirm the actual
three-letter currency, for example EUR. Confirm import and feed-in separately
and recheck after changing the meter or rate. A dedicated cost or compensation
statistic takes priority. Confirmation applies going forward. Earlier amounts
can stay blank while kWh readings remain visible.

### Check hot water

The weekly disinfection counts when calculating the time since a reheat.
Keep the unit's own disinfection schedule enabled. Until enough days are
observed for each weekday, setpoint advice stays in learning. Without a
regular reheat schedule, you may see approximate draw times, with no
setpoint or schedule change suggested from disinfection alone.

At the end of heating, some indoor units briefly report DHW. If the valve
is explicitly on the space circuit and flow is below 1 L/min, that label
alone should leave **Hot water active** off. Without both readings the
earlier detection rules still apply.

1. Leave control **Off** or in **Advise**. Verify the tank volume, probe reading and local schedule.
2. Open **Planner & Control → Hot water → Weekly pattern → Next 7 days**. Compare the first expected draw with the planned reheat. A schedule fallback leaves that period to Daikin.
3. Check **Hot water learning** after seven sufficiently observed days with draws. A shower equivalent represents 40 L of mixed water above reserve. Small draws can be missed.
4. Under **Forecast quality**, compare matched draws with predictions and detected draws. Matches allow 30 minutes either way. Irregular use and temporary routine changes can reduce accuracy. Meter comparisons require two complete observed weeks and suitable electrical readings.
5. For a report, include the local date, time zone, predicted and observed times, tank volume and effective mode. Remove household identifiers. [Learning and limitations](LEARNED_HOT_WATER.md#hot-water-learning-v2) explains the estimates.

## Native control (NCO)

**Read the effective mode first.** For a first test, choose one function,
such as Comfort Trim, save **Advise** and watch its recommendations.
Check **Control readiness** for the pump, target, limits, owner and independent
feedback. Saving a preference alone gives no authority to write.

| Mode | What to expect |
|---|---|
| Off | Default for new profiles. Monitoring continues. |
| Advise | Recommendations only. Compare them with local operation. |
| Ask | An eligible, authorized function waits for your approval. Stay present for the change and return. |
| Act / Automatic | Allows ongoing adjustments. Leave this off for general public testing. |

### Which functions can I test?

Select **Control → View settings** beside one function. Check the device,
the owner and **Effective status**. **Control owner not verified** means DCM
cannot establish who has authority. Keep the existing fallback available.
Expand **Technical details** or the advice counter for observations and
the last decision. A learning counter is progress toward a check, never permission.

| All nine functions | Quiet Hours settings |
|---|---|
| [![Nine native profiles and their effective modes](images/control/guide/en-functions.png)](images/control/guide/en-functions.png) | [![Separate Quiet Hours profile with a local schedule and limits](images/control/guide/en-quiet-hours.png)](images/control/guide/en-quiet-hours.png) |

| Function | What to check in Off or Advise | If the function is blocked or stops |
|---|---|---|
| **Comfort Trim** | Check a fixed room target, limits and a P1/P2 or Onecta offset in K, or a supported ESPAltherma v2 temporary water target in °C. | Check independent feedback and verify the original offset or water target on return. |
| **Smart Hot Water** | Check reserve, disinfection and the exact schedule or boost. An ESPAltherma v2 RAM target, Onecta schedule move and mode boost have different checks. | Keep the local schedule. P1/P2 and Onecta mode boosts need a verified EMHASS tank interval and signed device limit. Verify the original schedule or target. |
| **Solar Boost** | Check measured surplus, battery priority, peak limit and a single P1/P2 or Onecta heating target. | Compare available power with the forecast. Verify the original target when the window ends. |
| **Heating timing** | Cheap Hours Preheat uses dynamic prices. Efficient Heating Timing uses fixed-rate efficiency evidence. Both use the same P1/P2 or Onecta profile. | Review price coverage or measured COP and heat arrival. Check the target after the window. [Fixed-tariff upgrades](#existing-installation) need separate review. |
| **Room start/stop** | Check the paired climate entity, room sensor, minimum run and rest times and frost protection on the three supported adapters. Matched switches are import-only. | Check local heating demand and the original state before changing owner. |
| **Mild-weather guard** | Check cycling risk, outdoor threshold and exact quiet selector options on a verified P1/P2 split hybrid. | Confirm the original selector position after the hold before using Quiet Hours. |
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
2. Open **Control** and choose **View settings** beside **Quiet Hours**. Check the transferred
   interval, room target, switching margin, outdoor threshold and minimum hold.
3. Off stays Off. Other requests migrate to Advise. The new profile inherits
   no permission. Any later activation requires fresh qualification and
   separate authorization. Leave it Off or in Advise for this trial.

### Check the control route

1. Open **View settings → Connections to review**. If feedback is missing
   or ambiguous, DCM cannot identify one independent reading. Leave the field
   empty if only a writable number appears. Use **Check connections**.
2. An administrator can open **Settings → Devices & services → Daikin Cycle ML
   → Configure → Main and backup controller**. It shows the main, backup and
   last adapter for heating and for hot water. Under **Connect a controller**,
   submit without a target to refresh. Verify the actual pump and zone or tank.
3. For P1/P2, check both the offset and bridge budget ages. An installer must
   verify a trusted gateway that receives fresh bus responses independently
   of commands. A saved mapping, a retained MQTT value or a matching number
   cannot establish that. See the [required evidence](roadmap/NC_DEVICE_REPORTS.md).
4. Before initial enrollment, a reviewed Onecta offset can be eligible if
   P1/P2 lacks feedback or budget. It needs its own fresh device reading.
   A copied value, an ESPAltherma calculation or a temporary absolute target
   cannot verify an Onecta offset. An enrolled action or pending return
   stays on its original route. Never switch adapters to force recovery.

[![Missing Onecta feedback and the Check connections link](images/control/guide/connections.png)](images/control/guide/connections.png)

For Comfort Trim, the 14-day window starts with a valid heating observation
on a verified route. Opening the card or importing settings cannot start it.
Check the start date and last valid observation. A change of scope or a gap
over 24 hours starts a new window. A completed window still requires a scored
outcome, backtest, current checks and permission. See the [connection
walkthrough](roadmap/NC_COMMISSIONING.md#check-an-alternative-connection-before-pairing).

### Supervised Comfort Trim example

Only proceed with an administrator, a qualified installation, fresh signed
device feedback and a verified local recovery method. If any check is missing,
stay in Advise. The values in these screenshots are examples.

| 1. Review the change | 2. Verify and return |
|---|---|
| ![Approve a proposed change from zero to one kelvin](images/control/ask.png) | ![Independent confirmation and approval to return to zero](images/control/return.png) |
| Check the baseline and proposed adjustment before approving. | Check the device reading, approve the normal return separately and confirm the baseline on the pump. |

![Stop automatic control for Comfort Trim](images/control/stop.png)

Open **Review or stop → Stop automatic control** to withdraw ongoing permission.
A [return can still be pending](images/control/guide/en-360-return.png).
Check the original value locally and wait for confirmation before
switching controllers. If feedback is missing, avoid repeated commands.
See [how to stop and recover](CONTROL.md) and the [device reporting guide](roadmap/NC_DEVICE_REPORTS.md).

## Connect EMHASS

**No EMHASS?** Skip this section. The built-in Planner works independently.
If you already use EMHASS 0.20.0 with one heat pump, begin by comparing its
plan with the pump's electricity meter.

1. Open **Settings → Devices & services → Daikin Cycle ML → Configure → EMHASS**.
   Choose **Existing installation · one heat pump**.
2. Check the trusted HTTPS address, enter your EMHASS API token privately and
   select a cumulative **Wh or kWh meter dedicated to this pump**. A whole-home
   meter or live W reading cannot measure pump consumption for this comparison.
3. With one saved pump and house model, select **Monitor**. Keep the existing
   schedule running and optional control switches off. Review the detected
   load and meter before saving.

| Choose the connection | Compare planned and measured usage |
|---|---|
| [![EMHASS setup menu for one pump](images/emhass/menu.png)](images/emhass/menu.png) | [![EMHASS interval comparison in Planner](images/emhass/matched.png)](images/emhass/matched.png) |

Open **Planner → EMHASS** after setup. Compare a completed interval with
meter readings. A planned slot alone does not confirm heating or savings.
If the tab is missing, check setup for the selected pump. A broken chain
means the connection needs attention. Check the server, certificate and
token before changing the schedule.

![EMHASS connection warning and retry information](images/emhass/disconnected.png)

**Want to use DCM's learned values?** Enrich supplies heating inputs for an
existing model. Append is for a plan without an existing pump model.
Thermal battery targets a single compatible thermal load. These options
require a one-time change to the scheduled request. Check the preview for
duplicate loads and preserve your solar, battery and EV settings. Follow the
[illustrated EMHASS walkthrough](EMHASS_BRIDGE.md) first. Connecting EMHASS
does not authorize NCO to control the pump.

## Known limitations

- During unassisted heating, Efficiency and Reports can show [additional
  metered electricity](ENTITIES.md#22-runtime-and-energy) when the heat
  measurement is missing. This requires supported composite telemetry.
  Separate meters, hybrid operation and backup heating are excluded from
  this correction. Paired COP, Recorder totals and past reports stay unchanged.
- [Backup-heater runtime](https://github.com/elRadix/daikin_cycle_ml/issues/1476)
  can still be uncertain when water circulates without a measured temperature rise.
- Simulations cover representative installations. Firmware behavior, physical
  returns and competing controllers still need local verification. Unattended
  operation and automatic production blueprint removal are outside this trial.
- Hybrid fuel switching, pre-cooling and cooling dew-point control are unavailable.
  Onecta depends on cloud connectivity and its displayed call budget is estimated.
- Check [historical day boundaries](https://github.com/elRadix/daikin_cycle_ml/issues/1379)
  and [custom P1/P2 templates](https://github.com/elRadix/daikin_cycle_ml/issues/1138)
  if reports or freshness indicators look wrong. Historical totals are not rebuilt.

## Going back to stable

1. Stop authorized functions. Confirm all returns and local schedules on the pump.
2. Restore the **full pre-beta backup** from **Settings → System → Backups**.
   Installing an older integration over the new database can leave incompatible
   tables. A full restore also reverses other HA changes since the backup.
3. Verify heating, hot water, readings and controller ownership after restart.

## Reporting a problem

[Open an issue](https://github.com/elRadix/daikin_cycle_ml/issues/new/choose)
with `[2.0.0-beta.12]` in the title. Include your HA version, model, adapter,
firmware, previous version, new or migrated setup, effective mode, time zone,
steps, expected result and actual result. For EMHASS, add the mode and interval.
Review screenshots and [diagnostics](DIAGNOSTICS.md) before sharing. Remove
tokens, addresses and personal details. Never post credentials or full backups.
