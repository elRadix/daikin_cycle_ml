# Beta testing (2.0.0 beta)

The 2.0.0 beta adds blueprint control with safety checks, savings
accounting, the hot water model, solar boost, cheap-hours pre-heat and
the season (summer and cooling pause). It is published as a pre-release
from the `beta` branch. Stable releases stay on `main`.

## Install

1. Settings -> Marketplace -> Daikin Cycle ML -> menu -> *Redownload*,
   switch on *Show beta versions* and pick the 2.0.0 beta.
   On Home Assistant before 2026.11 this is HACS.
2. Restart Home Assistant.
3. Open the Efficiency card once (reload the browser page) so the new
   card version loads.

The database is migrated on the first start (v36 hot water samples, v37
control savings). Your history is kept.

## Upgrading from v1.40.2: your blueprints

- **Do not delete** your blueprints or automations.
- They keep running after the update. An automation that already wrote
  to the heat pump on v1.40.2 (comfort trim, mild-weather guard, room
  start / stop) is *grandfathered*: it keeps acting, also after you
  update its blueprint.
- Update each blueprint when you are ready with **Update** on the
  Efficiency card, Control tab. It replaces the blueprint and keeps your
  inputs.
- The new safety checks apply to every automation, old or new: the summer
  and cooling pause, the write budget, the priority between blueprints
  and the fail-safe release.

| Automation | After the update |
| --- | --- |
| Existing comfort trim | keeps acting |
| Existing mild-weather guard | keeps acting |
| Existing room start / stop | keeps acting |
| Learning phase guard | acts (not gated) |
| New comfort trim, guard or start / stop | starts in Advise |
| Solar boost, cheap-hours pre-heat, smart hot water | start in Advise |

A blueprint in Advise writes nothing and reports what it would do. It may
act once its checklist is complete, its backtest has a figure and it ran
14 days in Advise with a scored advice (see
[BLUEPRINTS.md](BLUEPRINTS.md), *The act gate*).

## Where the beta blueprints come from

Import beta blueprints from the card or from the import buttons in the
docs on the `beta` branch. They all point at the `beta` branch, and so
does each blueprint's `source_url`, so Home Assistant's *Re-import* keeps
the beta version. The import buttons in the README on `main` give the
stable blueprints.

## Going back to stable

1. Make a backup first (Settings -> System -> Backups) before installing
   the beta.
2. To go back, restore that backup. Reinstalling v1.40.2 over the beta
   database is not supported: v1.40.2 does not know the v36 / v37 tables.
3. Re-import the stable blueprints from the README on `main` if you
   updated them.

## Known limitations

- Hybrid boiler switching, writing Onecta schedules and the EMHASS bridge
  are not in this beta.
- Pre-cooling and the dew-point guard for cooling are not in this beta;
  the space-heating blueprints pause while the heat pump cools.
- Savings are estimated against a baseline of your own history; check
  them against your energy meter. A solar forecast is used only once its
  learned skill is positive.
- The Onecta daily write limit is estimated (200 calls a day); the card
  shows the calls left.
- Hardware behaviour (restore writes accepted by Onecta / P1/P2, tank
  sensor lag) is what testers confirm.

## Reporting

Open an issue with the diagnostics file (Settings -> Devices & Services
-> Daikin Cycle ML -> Download diagnostics) and say that you run the
beta.
