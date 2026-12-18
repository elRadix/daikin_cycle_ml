# Beta testing (2.0.0 beta)

**Check your installed version first.** The published **v2.0.0-beta.8** predates the
[EMHASS setup wizard](EMHASS_BRIDGE.md). The `beta` branch includes newer work,
including preheating and tank control. If you have beta.8, use the
[built-in Planner](../dashboard/cards/daikin-planner-card/README.md#installation).
Reinstalling beta.8 will not add the wizard.

The 2.0.0 beta lets Daikin Cycle ML steer your heat pump through
blueprints, with safety checks around every write. It adds savings
accounting, a hot water model, solar boost, Efficient Heating Timing, a
planner card and the season (summer and cooling pause).

The beta is a **pre-release**. You only get it when you choose it; the
stable version (v1.41.1) stays the default for everyone else.

## Before you start

- **Make a full backup** first: Settings -> System -> Backups ->
  *Backup now*. You need it to go back to stable (see
  [Going back to stable](#going-back-to-stable)).
- Note your current version: Settings -> Marketplace -> Daikin Cycle ML.
- **Keep your blueprints and automations.** Do not delete anything.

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

From beta.5 or beta.6, keep your cards and blueprints as they are. If upgrading from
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
  Leave existing blueprints in place.

## Your blueprints after the update

Your automations keep running. What changes:

| Automation | After the update |
| --- | --- |
| Comfort trim, mild-weather guard or room start / stop that already wrote to the heat pump | keeps acting (*grandfathered*) |
| Learning phase guard | keeps acting (not gated) |
| New comfort trim, mild-weather guard or room start / stop | starts in Advise |
| Solar boost, Efficient Heating Timing, smart hot water (new) | start in Advise |

Review blueprint versions in Planner & Control. This review does not
overwrite files or reload automations. Efficiency retains safety actions
and the control log. The seasonal pause, write budgets, ownership checks
and recovery rules remain in force.

## From Advise to Act

Each blueprint has a mode input: **Act**, **Advise only** or **Ask
(apply on a tap)**.

- **Advise only**: writes nothing; the Control tab shows what it would
  do, when, and the effect to expect.
- **Ask**: sends that advice as a notification with **Apply** and
  **Dismiss**, and writes only after you tap Apply.
- **Act**: writes by itself.

A new automation set to Act or Ask runs as Advise until its gate is
passed. You do not need to change anything: it starts acting, or
asking, by itself once all four are done:

1. its checklist on the Control tab is complete;
2. its backtest has a figure;
3. it ran 14 days in Advise;
4. at least one of its advices was scored.

The Control tab shows what is still missing and how many of the 14 days
have passed. The count survives a restart. To keep an automation advising
for good, set its mode to Advise only. Details:
[BLUEPRINTS.md, Ready and backtest](BLUEPRINTS.md#ready-and-backtest).

## Where the beta blueprints come from

Use the [beta blueprint guide](BLUEPRINTS.md) when reviewing a specific
blueprint. No blueprint file changes are required from beta.4 to beta.8.
Keep the existing automation owner and avoid duplicate writers.

## Updates during the beta

Select opt-in updates from Marketplace with beta versions shown.
Review the release notes and back up Home Assistant before each update.

## Going back to stable

1. Restore the backup you made before the beta: Settings -> System ->
   Backups -> your backup -> *Restore*. A full restore also undoes every
   other change made in Home Assistant since that backup.
2. Do not install v1.41.1 over the beta: the stable version does not know
   the new database tables. Restore the backup instead.
3. If you updated blueprints to the beta version, re-import the stable
   ones from the README on `main`.

## Known limitations

- Hybrid boiler switching and writing Onecta schedules remain unavailable.
- Pre-cooling and the dew-point guard for cooling are not in this beta;
  the space-heating blueprints pause while the heat pump cools.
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
