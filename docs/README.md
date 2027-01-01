# Documentation

## Where do I start?

```mermaid
flowchart TD
    A{"Can you see live pump readings?"} -->|No| B{"Already installed?"}
    B -->|No| C["Getting started"]
    B -->|Yes| D["Troubleshooting"]
    A -->|Yes| E{"What do you want to do?"}
    E --> F["See a plan in Planner"]
    E --> G["Connect an existing EMHASS plan"]
    E --> H["Review native control (NCO)"]
```

Choose the guide for the installed version. These user guides describe the
v2 beta branch; the [published release list](https://github.com/elRadix/daikin_cycle_ml/releases)
confirms what is available. The [illustrated beta guide](BETA.md) covers the
next candidate conditionally. Stable v1 users can read their matching tag.
The built-in Planner works on its own, without EMHASS or a blueprint. Either
plan can be viewed without permission to change the pump.

| I want to... | Read |
|---|---|
| Install and set up, with screenshots | [Getting started](GETTING_STARTED.md) · [Nederlands](setup/nl.md) · [Français](setup/fr.md) |
| Use the P1/P2 MQTT bridge instead of ESPAltherma | [P1/P2 MQTT bridge](P1P2.md) |
| See the next recommendation, prices and hot water | [Add Planner & Control](../dashboard/cards/daikin-planner-card/README.md#installation) · [Read the timeline](../dashboard/cards/daikin-planner-card/README.md#reading-the-timeline) |
| Check who controls the pump, approve a change or stop automatic control | [Native control with screenshots](CONTROL.md) |
| Find out why a feature is missing in my release | [Beta versions](BETA.md) |
| Use Zonneplan One tariffs and energy sources | [Zonneplan One](ZONNEPLAN_INTEGRATION.md) |
| Connect EMHASS 0.20.0 or newer, select a mode and verify the heating plan | [Optional EMHASS bridge (beta)](EMHASS_BRIDGE.md) |
| A quick answer | [FAQ](FAQ.md) |
| Fix something that does not work | [Troubleshooting](TROUBLESHOOTING.md) |
| Change an option | [Configuration](CONFIGURATION.md) |
| Know what a sensor or service does | [Entities](ENTITIES.md) |
| Compare weeks, months and years | [Reports](REPORTS.md) |
| Know the heat loss of my house, its peak load or the heat in my floor | [Building](BUILDING.md) |
| Understand a notification | [Alerts](ALERTS.md) |
| Add a card to a dashboard | [Cards](../dashboard/README.md) |
| Check an existing controller before switching | [Migration and recovery](CONTROL.md#existing-installations) · [Upgrade and full restore](UPGRADE.md) |
| Understand tank learning and Automatic tank targets | [Hot-water learning](LEARNED_HOT_WATER.md) · [Tank temperature per run](CONTROL.md#one-tank-temperature-per-run) |
| Inspect equipment starts, defrost and backup heater evidence | [Opt-in night diagnostics](NIGHT_EVIDENCE.md) (on-demand; no control) |
| Copy an automation | [Recipes](RECIPES.md) |
| Update, or go back a version | [Upgrade](UPGRADE.md) and the [CHANGELOG](../CHANGELOG.md) |
| Check my heat pump model | [Model compatibility](MODEL_COMPATIBILITY.md) |
| Send a bug report | [Diagnostics](DIAGNOSTICS.md) |
| Contribute | [Development](DEVELOPMENT.md) |

## User guides

| Page | Contents |
|---|---|
| [Getting started](GETTING_STARTED.md) | The ESPAltherma values to enable, every setup-wizard screen, the options menu, the first hour, day and week, hybrid and bivalent systems |
| [FAQ](FAQ.md) | Short answers and the known limitations |
| [Configuration](CONFIGURATION.md) | Source types, wizard paths, every option with its default, COP sources, model profile, reconfigure, cookbook, scheduled jobs |
| [Alerts](ALERTS.md) | The 21 alerts with level, group, repeat window and trigger; delivery, quiet hours, switching alerts off, testing |
| [Troubleshooting](TROUBLESHOOTING.md) | Symptom tables: setup, detection, values, COP, alerts, hybrid, database, cards, reporting |
| [P1/P2 MQTT bridge](P1P2.md) | Setup with the bridge, which entity is which value, hybrid and bivalent, field settings, troubleshooting |
| [Reports](REPORTS.md) | Week / month / year / season reports: contents, day checks, comparison and verdicts, degree days, when they are built |
| [Building](BUILDING.md) | The heat loss of the house (UA) measured from the heat pump, the peak load and class, the home profile, the thermal battery of underfloor heating, the turnover point, the Building card |
| [Advice](ADVICE.md) | Every advice of the cards and the heating-curve sensor by situation (room, water, weather, backup heater), the time frames they are judged on, and why |
| [Recipes](RECIPES.md) | Automations ready to paste |
| [Upgrade](UPGRADE.md) | Updating, what migrates on its own, the changes that needed action, going back |

## Reference

| Page | Contents |
|---|---|
| [Entities](ENTITIES.md) | Every sensor, binary sensor, service and repair issue |
| [Machine learning](ML.md) | Quality score, behaviour baseline and `ml_anomaly`, adaptive thresholds, clusters, energy anomaly |
| [Database](DATABASE.md) | Files, tables, `model_state` keys, maintenance, migrations, backup, queries |
| [Diagnostics](DIAGNOSTICS.md) | The diagnostics file: sections, what is removed, how a sent file is anonymised |
| [Model compatibility](MODEL_COMPATIBILITY.md) | ESPAltherma names per model, the alias layer, the per-model matrix, bundled datasheets |
| [Model coverage](MODEL_COVERAGE.md) | Per-model coverage of the values read on ESPAltherma 2.0 |
| [Manufacturer reference coverage](REFERENCE_COVERAGE.md) | Imported Daikin ratings per model and regime, quarantine, audit of the bundled datasheets, open sources |
| [Development](DEVELOPMENT.md) | Environment, tests, quality gates, CI, workflow, quality scale, releases |
| [Adoption](ADOPTION.md) | The public adoption dashboard: what the numbers mean, sources, data branch, setup |

## Data files

| File | Contents |
|---|---|
| [`cycle-thresholds.json`](cycle-thresholds.json) | Cycle, pendulum and quality defaults and the sanity gates (kept equal to the code by a test) |
| [`MODEL_ATTRIBUTES.json`](MODEL_ATTRIBUTES.json) | ESPAltherma v1 definition names per model (pinned commit) |
| [`ESPALTHERMA_V2_CATALOG.json`](ESPALTHERMA_V2_CATALOG.json) | ESPAltherma v2 names per definition (pinned commit) |

## Historical and legacy references

[Legacy migration and ownership](CONTROL.md#existing-installations) explains older integrations; historical guides document
older integrations and migration inputs, not a way to commission v2 native
functions. [Technical reference v1.3.0](../DOCUMENTATION.md), the
[old roadmap snapshot](../ROADMAP.md) and [implementation history](roadmap/BETA_IMPLEMENTATION_PLAN.md)
are retained for historical context. Published release notes, design studies,
versioned compatibility results and QA reports keep their original evidence;
not every historical screen or claim describes the current branch. For current
control see [Control](CONTROL.md) and the [adapter capability matrix](roadmap/NC_CAPABILITY_MATRIX.md).

## Design notes

| Page | Contents |
|---|---|
| [design/ml-winter-simulation.md](design/ml-winter-simulation.md) | The 3-month winter simulation behind ML v2 |
| [design/368-energy-balance-simulation.md](design/368-energy-balance-simulation.md) | Heat-loss and energy-balance feasibility (#368, #490) |
| [design/a3-tick-metrics.md](design/a3-tick-metrics.md) | Coordinator tick metrics in the diagnostics |
