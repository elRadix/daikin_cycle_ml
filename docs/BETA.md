# Test Daikin Cycle ML v2.0.0-beta.12

**Start with monitoring and advice.** You can test heating plans, hot water,
solar forecasts and costs without giving DCM permission to change your pump.
This is an opt-in prerelease for Home Assistant 2026.9 or newer.

[Install](#install-the-beta) · [New users](#new-installation) · [Upgrade](#existing-installation) · [NCO](#native-control-nco) · [EMHASS](#connect-emhass) · [Rollback](#going-back-to-stable) · [Feedback](#reporting-a-problem)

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
4. If ownership is unclear, a return is pending or readings disagree, stop
   testing changes and check the pump locally. Follow [migration and recovery](CONTROL.md#existing-installations).
   If you run a device reporter, [update its field checks](roadmap/NC_DEVICE_REPORTS.md#field-inventory).

**Fixed tariff?** An imported Efficient Heating Timing blueprint remains
advice-only on a fixed tariff. It cannot grant native automatic control.
A separate eligible native profile needs its own authorization, measured
COP and heat-arrival evidence. Do not remove a working original to force setup.

## Check that it works

Open **Developer Tools → States** and compare your source with the cards while the pump is running. During a timing hold, individual readings expire after two minutes. An **≈** heat figure is the source estimate. The thermal sensor itself can remain unknown. COP, energy integration, learning and control still require suitable evidence. A blank gauge can also mean the backend lacks that measurement. Onecta control alone does not provide a complete hydraulic sample.

Use **Edit dashboard → Add card → Daikin Cycle ML · Planner & Control**.
For manual setup use `type: custom:daikin-planner-card`. Select the correct
pump and allow up to 15 minutes for the first plan.

[![Planner Today with the selected pump, next recommendation and weather](../dashboard/cards/daikin-planner-card/screenshot-today-wide.png)](../dashboard/cards/daikin-planner-card/screenshot-today-wide.png)

The Planner examples use Dutch labels. **Vandaag** is Today and **Regeling**
is Control. Open **Plan** and select a time slot. Compare its price, weather
and solar forecast with your inputs. Under **Hot water**, compare a scheduled
period with tank activity. Use **Savings** and **Logbook** to check what
actually happened. A new installation needs history before estimates appear.

### Check in beta.12

1. Open **Planner & Control** and go through each function you use. Each one shows its setup, who may adjust it and what it has learned. Keep control **Off** or in **Advise** while you check.
2. Under **Hot water**, the setpoint advice stays quiet until each weekday has a few learned days. Once it speaks, a run of your unit's weekly disinfection counts as a reheat.
3. Watch **Hot water active** at the end of a heating run. It should stay off unless the 3-way valve turns to the tank.
4. In the Efficiency card, open **Advice → This week**. Advice the planner withdrew and advice that cannot be scored (fixed tariff, no measurement) are counted separately from right and wrong.

### Check hot water in beta.11

1. Leave control **Off** or in **Advise**. Verify the tank volume, probe reading and local schedule. Keep the unit’s own disinfection schedule enabled.
2. Open **Planner & Control → Hot water → Weekly pattern → Next 7 days**. Compare the first expected draw with the planned reheat. A schedule fallback leaves that period to Daikin.
3. Check **Hot water learning** after seven sufficiently observed days with draws. A shower equivalent represents 40 L of mixed water above reserve. Small draws can be missed.
4. Under **Forecast quality**, compare matched draws with predictions and detected draws. Matches allow 30 minutes either way. Irregular use and temporary routine changes can reduce accuracy. Meter comparisons require two complete observed weeks and suitable electrical readings.
5. For a report, include the local date, time zone, predicted and observed times, tank volume and effective mode. Remove household identifiers. [Learning and limitations](LEARNED_HOT_WATER.md#hot-water-learning-v2) explains the estimates.

## Native control (NCO)

[![Control tab with the effective mode, functions and linked automations](../dashboard/cards/daikin-planner-card/screenshot-control.png)](../dashboard/cards/daikin-planner-card/screenshot-control.png)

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

### Supervised Comfort Trim example

Only proceed with an administrator, a qualified installation, fresh signed
device feedback and a verified local recovery method. If any check is missing,
stay in Advise. The values in these screenshots are examples.

| 1. Review the change | 2. Verify and return |
|---|---|
| ![Approve a proposed change from zero to one kelvin](images/control/ask.png) | ![Independent confirmation and approval to return to zero](images/control/return.png) |
| Check the baseline and proposed adjustment before approving. | Check the device reading, approve the normal return separately and confirm the baseline on the pump. |

![Stop automatic control for Comfort Trim](images/control/stop.png)

**Stop automatic control** withdraws ongoing permission. A return can still
be pending. Check the original value locally and wait for confirmation before
switching controllers. If feedback is missing, avoid repeated commands.
See [how to stop and recover](CONTROL.md) and the [device reporting guide](roadmap/NC_DEVICE_REPORTS.md).

### Which functions can I test?

| Goal | Equipment or condition |
|---|---|
| Comfort Trim | P1/P2 or Onecta offset, or ESPAltherma v2 temporary RAM water target |
| Room start/stop | Climate entity on those three adapters. Matched switch control is import-only. |
| Mild-weather guard | Verified split hybrid with a P1/P2 quiet selector |
| Learning Guard | Native profiles pause adjustments internally. Imported guards can pause linked HA automations. No Ask mode. |
| Smart Hot Water | ESP v2 RAM target, eligible Onecta schedule move or bounded boost. P1/P2 and Onecta mode boosts need a verified EMHASS tank interval and device limit. |
| Solar Boost | P1/P2 or Onecta with confirmed surplus and available capacity |
| Cheap Hours Preheat | Dynamic tariff on P1/P2 or Onecta |
| Efficient Heating Timing | Fixed-rate alternative in the timing profile on P1/P2 or Onecta, subject to the migration rule above |
| Curve Sync | Verified P1/P2 split hybrid with an explicit request. The imported script has no Ask mode. |

The two timing goals share one profile. ESPAltherma v1 is read-only.
Check the [full capability matrix](roadmap/NC_CAPABILITY_MATRIX.md) before any trial.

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
