# Beta testing (2.0.0 beta)

**Check your installed version first.** The published **v2.0.0-beta.8** predates the
[EMHASS setup wizard](EMHASS_BRIDGE.md). The `beta` branch includes newer work,
including preheating and tank control. If you have beta.8, use the
[built-in Planner](../dashboard/cards/daikin-planner-card/README.md#installation).
Reinstalling beta.8 will not add the wizard.

Start with **Planner & Control**. The built-in Planner covers heating,
hot water, prices and savings. [Native control (NCO)](CONTROL.md) is optional.
Check **Control readiness** for your installation before allowing changes.

The beta is a **pre-release**. You only get it when you choose it; the
stable version (v1.41.1) stays the default for everyone else.

## Before you start

- **Make a full backup** first: Settings -> System -> Backups ->
  *Backup now*. You need it to go back to stable (see
  [Going back to stable](#going-back-to-stable)).
- Note your current version: Settings -> Marketplace -> Daikin Cycle ML.
- **Review [existing controls](CONTROL.md#existing-installations).** Keep the YAML backup and check your pump’s own schedule. Legacy DCM control can stop before NCO is ready.

## Install the beta

1. Open **Settings -> Marketplace -> Daikin Cycle ML** (HACS on Home
   Assistant before 2026.11).
2. Open the menu (three dots) and choose **Redownload**.
3. Pick **v2.0.0-beta.8** in the version list. If only stable versions
   are listed, switch on **Show beta versions** first.
4. **Restart Home Assistant.**
5. **Refresh the browser once** with `Ctrl` + `Shift` + `R` (Companion
   App: Settings -> Companion App -> Troubleshooting -> Reset frontend
   cache). All native cards then load their new version.

From beta.5 or beta.6, keep your cards and automations as they are. If upgrading from
beta.4 with the optional [LWT fine-tuning YAML](../dashboard/cards/lwt-fine-tuning/card.yaml),
re-paste it for the updated guidance. Native cards require no re-paste.

## Check that it works

- Settings → Devices & Services → Daikin Cycle ML shows **2.0.0-beta.8**.
- If you have recorded COP samples, check COP today and seasonal SPF
  after restart. A live reading can still be unknown while the integration
  waits for fresh inputs. Download diagnostics and check
  `entities.reporting_counts` and `reason_unknown` for details.
  Keep your database and existing automations.
- If you saw the hourly energy statistics warning in beta.5, check the
  Home Assistant log after restart. Check solar share and cost reports
  where you have cumulative energy meters. Keep your Recorder history.
- Open [Planner & Control](../dashboard/cards/daikin-planner-card/README.md)
  for the intended heat pump. Review linked automations and Control readiness.
  The panel does not start a trial or change permissions.
- [Native control checks](roadmap/NC_DEVICE_REPORTS.md) and
  [ML comparisons](ML_V3_VALIDATION_LIMITS.md) collect eligible evidence
  automatically. Simulated outcomes cannot authorize physical operation.

## From Advise to Act

1. Open **Planner & Control → Control**. Confirm the selected pump and current owner.
2. Start with **Advise**. Review the recommendation and the device feedback.
3. If eligible, use **Ask** for a supervised change. Follow the [illustrated return steps](CONTROL.md#2-review-one-change-with-ask).
4. Consider **Act** only after you understand [automatic operation and how to stop it](CONTROL.md#3-understand-act-and-how-to-stop-it).

Upgrading from an earlier version? Follow the [existing installation checks](CONTROL.md#existing-installations).
Keep your current automations in place until ownership and recovery are verified.

## Updates during the beta

Select opt-in updates from Marketplace with beta versions shown.
Review the release notes and back up Home Assistant before each update.

## Going back to stable

1. Restore the backup you made before the beta: Settings -> System ->
   Backups -> your backup -> *Restore*. A full restore also undoes every
   other change made in Home Assistant since that backup.
2. Do not install v1.41.1 over the beta: the stable version does not know
   the new database tables. Restore the backup instead.
3. Check that the restored controller and device settings match your backup.

## Known limitations

- Hybrid boiler switching and writing Onecta schedules remain unavailable.
- Pre-cooling and the dew-point guard for cooling are not in this beta;
  legacy space-heating automations pause while the heat pump cools.
- Savings are estimated against a baseline of your own history; check
  them against your energy meter. A solar forecast is used only once it
  has proven better than no forecast.
- The Onecta daily write limit is estimated (200 calls a day); the card
  shows the calls left.
- What testers confirm on real hardware: restore writes accepted by Onecta
  and P1/P2, and how fast the tank sensor follows.

## Reporting a problem

Open an [issue](https://github.com/elRadix/daikin_cycle_ml/issues/new/choose)
with:

- the diagnostics file (Settings -> Devices & Services -> Daikin Cycle ML
  -> menu -> *Download diagnostics*);
- "beta" and the beta version in the title, for example
  `[2.0.0-beta.8] Control tab shows ...`;
- what you expected and what happened.
