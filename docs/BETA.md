# Beta testing (2.0.0 beta)

The 2.0.0 beta lets Daikin Cycle ML steer your heat pump through
blueprints, with safety checks around every write. It adds savings
accounting, a hot water model, solar boost, Efficient Heating Timing, a
planner card and the season (summer and cooling pause).

The beta is a **pre-release**. You only get it when you choose it; the
stable version (v1.40.x) stays the default for everyone else.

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
3. Pick **v2.0.0-beta.1** in the version list. If only stable versions
   are listed, switch on **Show beta versions** first.
4. **Restart Home Assistant.**
5. **Refresh the browser once** with `Ctrl` + `Shift` + `R` (Companion
   App: Settings -> Companion App -> Troubleshooting -> Reset frontend
   cache). All native cards then load their new version.

On the first start the database is upgraded (two new tables: hot water
samples and control savings). Your history is kept. The first start can
take a little longer than usual.

## Check that it works

- Settings -> Devices & Services -> Daikin Cycle ML shows version
  **2.0.0-beta.1**.
- The Efficiency card has a **Control** tab with your automations and a
  checklist per blueprint.
- New card: **Planner** (`custom:daikin-planner-card`). Add it with
  *Edit dashboard -> + Add card -> Daikin Cycle ML · Planner*. It only
  advises: it switches nothing. See the
  [Planner card guide](../dashboard/cards/daikin-planner-card/README.md).

## Your blueprints after the update

Your automations keep running. What changes:

| Automation | After the update |
| --- | --- |
| Comfort trim, mild-weather guard or room start / stop that already wrote to the heat pump | keeps acting (*grandfathered*) |
| Learning phase guard | keeps acting (not gated) |
| New comfort trim, mild-weather guard or room start / stop | starts in Advise |
| Solar boost, Efficient Heating Timing, smart hot water (new) | start in Advise |

**Update each blueprint** when you are ready: Efficiency card -> Control
tab -> **Update** next to the blueprint. It replaces the blueprint file
and keeps your inputs. A grandfathered automation stays grandfathered.

The new safety checks apply to every automation, old or new: the summer
and cooling pause, the daily write budget, the priority between
blueprints and the fail-safe release (a held value is always written
back).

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

The beta uses its own blueprints from the `beta` branch: the card's
**Update** button, the import buttons in the docs on that branch, and
*Re-import* in Home Assistant all fetch the beta version. The import
buttons in the README on `main` give the stable blueprints; do not use
those while you run the beta.

## Updates during the beta

A new beta (beta.2 and so on) appears as an update in the Marketplace
while beta versions are shown. Update the blueprints from the Control tab
after each beta update. The final 2.0.0 comes the same way.

## Going back to stable

1. Restore the backup you made before the beta: Settings -> System ->
   Backups -> your backup -> *Restore*. A full restore also undoes every
   other change made in Home Assistant since that backup.
2. Do not install v1.40.x over the beta: the stable version does not know
   the new database tables. Restore the backup instead.
3. If you updated blueprints to the beta version, re-import the stable
   ones from the README on `main`.

## Known limitations

- Hybrid boiler switching, writing Onecta schedules and the EMHASS bridge
  are not in this beta.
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
  `[2.0.0-beta.1] Control tab shows ...`;
- what you expected and what happened.
