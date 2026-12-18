# Daikin Cycle ML

<p align="center">
  <img src="https://raw.githubusercontent.com/elRadix/daikin_cycle_ml/main/logo.png" width="350" alt="Daikin Cycle ML Logo">
</p>

Home Assistant integration that turns your ESPAltherma sensor or P1/P2 MQTT bridge into a **complete heat pump intelligence platform** — cycle detection, per-mode COP, seasonal SPF, weather-normalized degradation, runtime + energy accounting, installer-grade curve advice, and 19 ML-powered alerts.

> **Data source**, one of:
> - [ESPAltherma](https://github.com/raomin/ESPAltherma) by [@raomin](https://github.com/raomin): reads the Daikin Altherma X10A port with an ESP32;
> - the [P1/P2 MQTT bridge](https://github.com/Arnold-n/P1P2MQTT) by [Arnold Niessen](https://github.com/Arnold-n): reads the Daikin P1/P2 room-thermostat bus. No ESPAltherma needed. See [Data sources](#data-sources).

**Local-only. No cloud. No accounts.** Everything runs inside your Home Assistant box.

<!-- GitHub only: build badges and the Marketplace button -->
<!-- ha-marketplace:exclude-start -->
[![Version](https://img.shields.io/badge/version-2.0.0--beta.8-orange.svg)](https://github.com/elRadix/daikin_cycle_ml/releases/tag/v2.0.0-beta.8)
[![Tests](https://img.shields.io/badge/tests-14783-brightgreen.svg)](#quality)
[![Coverage](https://img.shields.io/badge/coverage-100.00%25-brightgreen.svg)](#quality)
[![Ruff](https://img.shields.io/badge/ruff-clean-brightgreen.svg)](https://github.com/astral-sh/ruff)
[![Pylint](https://img.shields.io/badge/pylint-10.00%2F10-brightgreen.svg)](https://pylint.readthedocs.io/)
[![mypy](https://img.shields.io/badge/mypy-strict%200%20errors-brightgreen.svg)](https://mypy-lang.org/)
[![Home Assistant](https://img.shields.io/badge/Home%20Assistant-2026.9%2B-blue.svg)](https://www.home-assistant.io/)
[![IQS](https://img.shields.io/badge/IQS-Platinum-blueviolet.svg)](https://github.com/elRadix/daikin_cycle_ml/blob/main/docs/DEVELOPMENT.md#8-integration-quality-scale)
[![License](https://img.shields.io/badge/license-non--commercial-blue.svg)](https://github.com/elRadix/daikin_cycle_ml/blob/main/LICENSE)
[![Marketplace](https://img.shields.io/badge/Marketplace-Custom-41BDF5.svg)](https://www.home-assistant.io/integrations/marketplace/)

[![Open your Home Assistant instance and open this repository in the Marketplace.](https://my.home-assistant.io/badges/marketplace_repository.svg)](https://my.home-assistant.io/redirect/marketplace_repository/?owner=elRadix&repository=daikin_cycle_ml&category=integration)

<!-- ha-marketplace:exclude-end -->
**Setup guide:**
[![English](https://img.shields.io/badge/%F0%9F%87%AC%F0%9F%87%A7_English-Setup-0097E0?style=for-the-badge)](https://github.com/elRadix/daikin_cycle_ml/blob/main/docs/GETTING_STARTED.md)
[![Nederlands](https://img.shields.io/badge/%F0%9F%87%B3%F0%9F%87%B1_Nederlands-Installatie-0097E0?style=for-the-badge)](https://github.com/elRadix/daikin_cycle_ml/blob/main/docs/setup/nl.md)
[![Français](https://img.shields.io/badge/%F0%9F%87%AB%F0%9F%87%B7_Fran%C3%A7ais-Installation-0097E0?style=for-the-badge)](https://github.com/elRadix/daikin_cycle_ml/blob/main/docs/setup/fr.md)

---

<!-- GitHub only: table of contents (links to sections left out of the Marketplace) -->
<!-- ha-marketplace:exclude-start -->
## Contents

- [Native cards](#native-cards)
- [Blueprints](#blueprints)
- [What it does](#what-it-does)
- [Data sources](#data-sources)
- [Installation](#installation)
- [Setup](#setup)
- [Supported heat pumps](#supported-heat-pumps)
- [Documentation](#documentation)
- [Quality](#quality)
- [Support](#support)
- [Contributing](#contributing)
- [License](#license)

---

<!-- ha-marketplace:exclude-end -->
## Native cards

Five cards served by the integration itself: nothing to install, nothing
to paste, updated with every release. **Add card → search *Daikin***.
English, Dutch, French and Italian, light and dark theme, one heat pump per card
when you have several.

| Daily summary | Efficiency | Performance | Reports | Building |
|---|---|---|---|---|
| [<img src="https://raw.githubusercontent.com/elRadix/daikin_cycle_ml/main/dashboard/cards/daikin-daily-summary-card/showcase.gif" width="160" alt="Daily summary card">](https://github.com/elRadix/daikin_cycle_ml/tree/main/dashboard/cards/daikin-daily-summary-card) | [<img src="https://raw.githubusercontent.com/elRadix/daikin_cycle_ml/main/dashboard/cards/daikin-efficiency-card/tabs.gif" width="160" alt="Efficiency card">](https://github.com/elRadix/daikin_cycle_ml/tree/main/dashboard/cards/daikin-efficiency-card) | [<img src="https://raw.githubusercontent.com/elRadix/daikin_cycle_ml/main/dashboard/cards/daikin-performance-card/preview.png" width="160" alt="Performance card">](https://github.com/elRadix/daikin_cycle_ml/tree/main/dashboard/cards/daikin-performance-card) | [<img src="https://raw.githubusercontent.com/elRadix/daikin_cycle_ml/main/dashboard/cards/daikin-reports-card/tabs.gif" width="160" alt="Reports card">](https://github.com/elRadix/daikin_cycle_ml/tree/main/dashboard/cards/daikin-reports-card) | [<img src="https://raw.githubusercontent.com/elRadix/daikin_cycle_ml/main/dashboard/cards/daikin-building-card/tabs.gif" width="160" alt="Building card">](https://github.com/elRadix/daikin_cycle_ml/tree/main/dashboard/cards/daikin-building-card) |
| Today's run, cycles, quality, COP, backup heater, defrosts and alerts; 7 / 15 / 30-day tabs; tap a day for details | Live COP and water temperatures, COP per hour and against the datasheet, SPF, heating curve and one main advice: every graph says good / watch / act | Your heat pump against its datasheet limits (compressor, heat output), with your own model profile | Day, week, month, year and season reports per mode, compared with the previous period or last year at the same weather | Your house live (water to the floor, radiators or fan coils, solar panels, heat loss: tap any part) plus its heat loss (W/K), peak load, insulation class, degree days and the floor as a thermal battery |

<sub>Tap a card for its manual. At the bottom of each card: **Download** / **Copy** the diagnostics for a bug report.</sub>

**YAML cards** (button-card based) are still available for custom
dashboards: Daily Summary Tabbed, COP & Energy, Pattern Analysis, LWT
Fine-Tuning, Heating Curve and more. See the
[card overview](https://github.com/elRadix/daikin_cycle_ml/blob/main/dashboard/README.md);
re-paste them after an update.

---

## Blueprints

Let Daikin Cycle ML act on what it measures. Import a blueprint, leave the
fields empty and save: it finds Daikin Cycle ML, your room temperature,
the Daikin Onecta / P1/P2 bridge / ESPAltherma v2 control entities and
sends its messages to the notify target set in **Configure**.

| Blueprint | What it does | Import |
|---|---|---|
| [Damped LWT comfort trim](https://github.com/elRadix/daikin_cycle_ml/blob/main/docs/BLUEPRINTS.md#damped-lwt-comfort-trim) | Moves the water temperature 1 K at a time when the room is too cold or too warm (P1/P2, Onecta, ESPAltherma v2) | [![Import blueprint](https://my.home-assistant.io/badges/blueprint_import.svg)](https://my.home-assistant.io/redirect/blueprint_import/?blueprint_url=https%3A%2F%2Fgithub.com%2FelRadix%2Fdaikin_cycle_ml%2Fblob%2Fbeta%2Fblueprints%2Fautomation%2Fdaikin_cycle_ml%2Fdamped_lwt_comfort_trim.yaml) |
| [Room temperature start / stop](https://github.com/elRadix/daikin_cycle_ml/blob/main/docs/BLUEPRINTS.md#room-temperature-start--stop) | Stops heating when the room is warm above the turnover point, starts it when it cools down | [![Import blueprint](https://my.home-assistant.io/badges/blueprint_import.svg)](https://my.home-assistant.io/redirect/blueprint_import/?blueprint_url=https%3A%2F%2Fgithub.com%2FelRadix%2Fdaikin_cycle_ml%2Fblob%2Fbeta%2Fblueprints%2Fautomation%2Fdaikin_cycle_ml%2Froom_temp_climate_start_stop.yaml) |
| [Mild-weather turnover guard](https://github.com/elRadix/daikin_cycle_ml/blob/main/docs/BLUEPRINTS.md#mild-weather-turnover-guard) | Holds the heat pump back in mild weather (quiet mode, thermostat, switch, power limit or only a message) | [![Import blueprint](https://my.home-assistant.io/badges/blueprint_import.svg)](https://my.home-assistant.io/redirect/blueprint_import/?blueprint_url=https%3A%2F%2Fgithub.com%2FelRadix%2Fdaikin_cycle_ml%2Fblob%2Fbeta%2Fblueprints%2Fautomation%2Fdaikin_cycle_ml%2Fmild_weather_turnover_guard.yaml) |
| [Learning phase guard](https://github.com/elRadix/daikin_cycle_ml/blob/main/docs/BLUEPRINTS.md#learning-phase-guard) | Pauses your water-temperature automations while the heating-curve advice learns | [![Import blueprint](https://my.home-assistant.io/badges/blueprint_import.svg)](https://my.home-assistant.io/redirect/blueprint_import/?blueprint_url=https%3A%2F%2Fgithub.com%2FelRadix%2Fdaikin_cycle_ml%2Fblob%2Fbeta%2Fblueprints%2Fautomation%2Fdaikin_cycle_ml%2Flearning_phase_guard.yaml) |
| [Smart hot water (boost)](https://github.com/elRadix/daikin_cycle_ml/blob/main/docs/BLUEPRINTS.md#smart-hot-water-boost) | Heats the tank in a warmer hour before the scheduled reheat (Onecta, P1/P2, ESPAltherma v2) | [![Import blueprint](https://my.home-assistant.io/badges/blueprint_import.svg)](https://my.home-assistant.io/redirect/blueprint_import/?blueprint_url=https%3A%2F%2Fgithub.com%2FelRadix%2Fdaikin_cycle_ml%2Fblob%2Fbeta%2Fblueprints%2Fautomation%2Fdaikin_cycle_ml%2Fsmart_hot_water.yaml) |
| [Solar boost](https://github.com/elRadix/daikin_cycle_ml/blob/main/docs/BLUEPRINTS.md#solar-boost) | Stores heat in the tank, floor or rooms while your panels make spare solar (battery first) | [![Import blueprint](https://my.home-assistant.io/badges/blueprint_import.svg)](https://my.home-assistant.io/redirect/blueprint_import/?blueprint_url=https%3A%2F%2Fgithub.com%2FelRadix%2Fdaikin_cycle_ml%2Fblob%2Fbeta%2Fblueprints%2Fautomation%2Fdaikin_cycle_ml%2Fsolar_boost.yaml) |
| [Efficient Heating Timing](https://github.com/elRadix/daikin_cycle_ml/blob/beta/docs/BLUEPRINTS.md#efficient-heating-timing) | Shows when heat could cost less based on the tariff, heat-pump efficiency and spare solar; fixed tariffs are Advise only | [![Import blueprint](https://my.home-assistant.io/badges/blueprint_import.svg)](https://my.home-assistant.io/redirect/blueprint_import/?blueprint_url=https%3A%2F%2Fgithub.com%2FelRadix%2Fdaikin_cycle_ml%2Fblob%2Fbeta%2Fblueprints%2Fautomation%2Fdaikin_cycle_ml%2Fcheap_hours_preheat.yaml) |
| [P1/P2 heating curve sync](https://github.com/elRadix/daikin_cycle_ml/blob/main/docs/BLUEPRINTS.md#p1p2-heating-curve-sync) | Script you run by hand: writes a new heating curve into field settings 1-00..1-03 | [![Import blueprint](https://my.home-assistant.io/badges/blueprint_import.svg)](https://my.home-assistant.io/redirect/blueprint_import/?blueprint_url=https%3A%2F%2Fgithub.com%2FelRadix%2Fdaikin_cycle_ml%2Fblob%2Fbeta%2Fblueprints%2Fscript%2Fdaikin_cycle_ml%2Fp1p2_curve_sync.yaml) |

These change how your heat pump runs: read the
[blueprint guide](https://github.com/elRadix/daikin_cycle_ml/blob/main/docs/BLUEPRINTS.md) (settings, guards and risks) first.

---

## What it does

- **Cycle detection and quality.** Every compressor run from start to
  stop, per mode (heating, hot water, cooling), scored 0-100 on run length,
  ΔT, pause, backup heater and defrost. Short runs, short pauses and
  pendulum patterns raise alerts with what to change.
  [Entities](https://github.com/elRadix/daikin_cycle_ml/blob/main/docs/ENTITIES.md)
- **Real COP.** Per mode for day, week and month; SPF for the season and
  year; rolling 365-day SCOP; weather-normalised degradation. Works with a
  power meter, ESPAltherma 2.0's own estimate, or an estimate from the
  inverter current.
- **Against the datasheet.** 59 bundled Daikin datasheets: your COP is
  compared with the datasheet at the same outdoor and water temperature.
  Add your own values per model.
  [Model compatibility](https://github.com/elRadix/daikin_cycle_ml/blob/main/docs/MODEL_COMPATIBILITY.md)
- **Heating-curve advice.** Lower or raise the leaving water temperature,
  by 1-3 °C, learned from your own COP per outdoor band and guarded by
  your room temperature.
- **21 alerts.** Pendulum, short runs, backup heater and defrost use,
  COP drops, ML anomalies, data problems. Per-alert switches, quiet hours,
  any notify entity, English / Dutch / French / Italian.
  [Alerts](https://github.com/elRadix/daikin_cycle_ml/blob/main/docs/ALERTS.md)
- **Learns your installation.** A behaviour baseline per mode and outdoor
  band, adaptive thresholds and weekly clustering, all local.
  [Machine learning](https://github.com/elRadix/daikin_cycle_ml/blob/main/docs/ML.md)
- **Runtime and energy.** Compressor and backup-heater runtime, defrosts,
  electrical and thermal kWh per mode for the Energy dashboard; kept across
  restarts.
- **Week, month and year reports.** Stored for good and compared with the
  previous period or last year: kWh per degree day and the COP at the same
  outdoor temperature, so a cold month is not a worse heat pump; a verdict
  per metric.
  [Reports](https://github.com/elRadix/daikin_cycle_ml/blob/main/docs/REPORTS.md)
- **Your house, measured.** The heat loss (W/K) from the heat pump's own
  flow and temperatures, the peak load at the design temperature, W/m² and
  the insulation class, the installer's calculation against it, degree days,
  and for underfloor heating the heat stored in the floor (thermal battery)
  and the turnover point where the heat pump starts cycling.
  [Building](https://github.com/elRadix/daikin_cycle_ml/blob/main/docs/BUILDING.md)

It only reads: no setpoint writes, no cloud, no telemetry.

---

## Data sources

Daikin Cycle ML reads one of two devices. Both give the same features:
cycles, COP, alerts, ML, cards and reports.

| | ESPAltherma | P1/P2 MQTT bridge |
|---|---|---|
| Hardware | ESP32 on the X10A connector of the indoor unit | [P1P2MQTT](https://github.com/Arnold-n/P1P2MQTT) bridge on the P1/P2 bus (room-thermostat wires) |
| In Home Assistant | One sensor with attributes (v1) or one entity per value (v2) | One entity per value (`bridge0_…`, `hc_…`, any prefix) |
| Setup | Source *ESPAltherma*: the wizard checks the attributes | Source *P1/P2 MQTT bridge*: the wizard finds every value by name and shows a map to check ([guide](https://github.com/elRadix/daikin_cycle_ml/blob/main/docs/P1P2.md)) |
| Electrical power and heat | Estimated by ESPAltherma, or your own power meter | Measured by the bridge (and its own COP for comparison), or your own power meter |
| Hybrid (EVLQ + gas boiler) | Boiler signals from the hybrid definition | Boiler from `mode_gasboiler_active` |

With the bridge, turn on its counter requests (`switch.…_bridge_counter_request_function`) to also get the energy and running-hour counters. A heat pump with both devices uses one of them, chosen in the setup.

**Thanks to [Arnold Niessen](https://github.com/Arnold-n)**, author of the P1/P2 MQTT bridge, for providing a bridge to develop and test this support, and to the users who shared the entity lists of their monobloc and hybrid installations ([#309](https://github.com/elRadix/daikin_cycle_ml/issues/309), [#512](https://github.com/elRadix/daikin_cycle_ml/issues/512)).

---

<!-- GitHub only: how to install through the Marketplace or by hand -->
<!-- ha-marketplace:exclude-start -->
## Installation

**Marketplace (recommended):** **Settings → Marketplace** → search
**Daikin Cycle ML** → Download → restart Home Assistant. Not found? Use
**Add from link** (top right) with `https://github.com/elRadix/daikin_cycle_ml`
first, or the button above. Home Assistant before 2026.11: the same in
HACS (custom repository, category *Integration*).

**Manual:** copy `custom_components/daikin_cycle_ml/` to
`/config/custom_components/` and restart Home Assistant.

**Upgrading:** see the [CHANGELOG](https://github.com/elRadix/daikin_cycle_ml/blob/main/CHANGELOG.md)
and the [upgrade guide](https://github.com/elRadix/daikin_cycle_ml/blob/main/docs/UPGRADE.md).

---

<!-- ha-marketplace:exclude-end -->
## Setup

**Settings → Devices & services → Add integration → Daikin Cycle ML.**
Type any model code you know (indoor unit, outdoor unit, or family and
size); the wizard finds the datasheet, checks your ESPAltherma or P1/P2
bridge values and suggests sensible defaults. With the P1/P2 MQTT bridge,
pick that source on the first screen: the next one lists which bridge
entity holds which value, filled in for you.

| Model family | Attribute check | Thresholds |
|---|---|---|
| [<img src="https://raw.githubusercontent.com/elRadix/daikin_cycle_ml/main/docs/images/setup/thumb-01-family.png" width="240" alt="Setup: model family">](https://github.com/elRadix/daikin_cycle_ml/blob/main/docs/GETTING_STARTED.md#2-the-setup-wizard) | [<img src="https://raw.githubusercontent.com/elRadix/daikin_cycle_ml/main/docs/images/setup/thumb-03-attributes.png" width="240" alt="Setup: attribute check">](https://github.com/elRadix/daikin_cycle_ml/blob/main/docs/GETTING_STARTED.md#2-the-setup-wizard) | [<img src="https://raw.githubusercontent.com/elRadix/daikin_cycle_ml/main/docs/images/setup/thumb-05-pendulum.png" width="240" alt="Setup: pendulum thresholds">](https://github.com/elRadix/daikin_cycle_ml/blob/main/docs/GETTING_STARTED.md#2-the-setup-wizard) |

**[📖 Getting started](https://github.com/elRadix/daikin_cycle_ml/blob/main/docs/GETTING_STARTED.md)**:
the ESPAltherma values to enable, every wizard screen, and what to check in
the first hour, day and week. Also in
[🇳🇱 Nederlands](https://github.com/elRadix/daikin_cycle_ml/blob/main/docs/setup/nl.md) and
[🇫🇷 Français](https://github.com/elRadix/daikin_cycle_ml/blob/main/docs/setup/fr.md).

---

## Supported heat pumps

Any Daikin Altherma that ESPAltherma reads, with **ESPAltherma v1** (one
sensor with attributes) or **v2** (separate entities). Datasheets are
bundled for the Altherma 3 R / H / M families (ERGA, EPRA, ERLA, EPGA,
EBLA, EDLA, EBLQ, EDLQ), Altherma 4 (EPSK), Altherma HT (EKHBRD / ERRQ)
and the Altherma R Hybrid (EVLQ). The setup catalogue also recognises
214 additional monitoring-only identifiers across Altherma 4 EPSKS, legacy
LT/Bizone, ERLQ/ERHQ, GEO2/GEO3, water-source, Multi Hybrid, EJHA and
additional split/monobloc electrical variants. These use basic profiles
without borrowed performance ratings; telemetry depends on the available
ESPAltherma registers. Outdoor phase defaults are editable. The Hot Water card
uses recognised indoor cylinder sizes or a manual volume override. Hybrid and bivalent systems keep boiler time out of the
heat-pump COP.

Per-model details:
[Model compatibility](https://github.com/elRadix/daikin_cycle_ml/blob/main/docs/MODEL_COMPATIBILITY.md)
· [Getting started §1](https://github.com/elRadix/daikin_cycle_ml/blob/main/docs/GETTING_STARTED.md#1-before-you-start)
· [§7 hybrid and bivalent](https://github.com/elRadix/daikin_cycle_ml/blob/main/docs/GETTING_STARTED.md#7-hybrid-and-bivalent-systems).

---

## Documentation

Start at the [documentation index](https://github.com/elRadix/daikin_cycle_ml/blob/main/docs/README.md).

| Page | For |
|---|---|
| [Getting started](https://github.com/elRadix/daikin_cycle_ml/blob/main/docs/GETTING_STARTED.md) | Requirements, setup wizard with screenshots, first hour / day / week |
| [FAQ](https://github.com/elRadix/daikin_cycle_ml/blob/main/docs/FAQ.md) | Common questions and known limitations |
| [Advice](https://github.com/elRadix/daikin_cycle_ml/blob/main/docs/ADVICE.md) | What every advice means by situation (room, water, weather, backup heater), judged on a time frame |
| [Blueprints](https://github.com/elRadix/daikin_cycle_ml/blob/main/docs/BLUEPRINTS.md) | Ready-made automations: comfort trim, room start / stop, mild-weather guard, learning guard, P1/P2 curve sync; risks |
| [Recipes](https://github.com/elRadix/daikin_cycle_ml/blob/main/docs/RECIPES.md) | Automations: advice to your phone, cycle log, daily summary, energy dashboard |
| [Configuration](https://github.com/elRadix/daikin_cycle_ml/blob/main/docs/CONFIGURATION.md) | Every wizard screen and option, reconfigure, bivalent / hybrid, cookbook |
| [Entities](https://github.com/elRadix/daikin_cycle_ml/blob/main/docs/ENTITIES.md) | Sensors, binary sensors, services, repairs |
| [P1/P2 MQTT bridge](https://github.com/elRadix/daikin_cycle_ml/blob/main/docs/P1P2.md) | Setup with the bridge instead of ESPAltherma, entity map, hybrid, field settings |
| [Reports](https://github.com/elRadix/daikin_cycle_ml/blob/main/docs/REPORTS.md) | Week / month / year / season reports, comparisons, degree days |
| [Building](https://github.com/elRadix/daikin_cycle_ml/blob/main/docs/BUILDING.md) | Heat loss (UA), peak load, W/m², home profile, thermal battery, turnover point, the Building card |
| [Alerts](https://github.com/elRadix/daikin_cycle_ml/blob/main/docs/ALERTS.md) | Every alert, delivery, quiet hours, templates |
| [Machine learning](https://github.com/elRadix/daikin_cycle_ml/blob/main/docs/ML.md) | Quality score, baseline, adaptive thresholds, clustering |
| [EMHASS hot water](docs/EMHASS_BRIDGE.md#heat-the-tank-during-an-emhass-interval) | Follow tank-only slots through qualified NCO control on P1/P2, Onecta or ESPAltherma v2. Mode changes require an independently verified boost limit. |
| [EMHASS power feedback](docs/EMHASS_BRIDGE.md#optional-closed-loop-heating) | Optionally request a native Comfort Trim when measured pump power and room comfort agree. Off by default. |
| [Optional EMHASS bridge](docs/EMHASS_BRIDGE.md) | Choose Monitor, Enrich, Append or Thermal battery for one pump. Connect an existing schedule and check the Planner with screenshots. |
| [Troubleshooting](https://github.com/elRadix/daikin_cycle_ml/blob/main/docs/TROUBLESHOOTING.md) | No cycles, wrong COP, empty cards, logs |
| [Diagnostics](https://github.com/elRadix/daikin_cycle_ml/blob/main/docs/DIAGNOSTICS.md) | What the diagnostics file contains and how it is anonymised |
| [Database](https://github.com/elRadix/daikin_cycle_ml/blob/main/docs/DATABASE.md) | Tables, retention, migrations, backup |
| [Development](https://github.com/elRadix/daikin_cycle_ml/blob/main/docs/DEVELOPMENT.md) | Dev setup, tests, CI, release procedure |

---

<!-- GitHub only: build quality -->
<!-- ha-marketplace:exclude-start -->
## Quality

100 % test coverage, mypy strict, Pylint 10/10 and ruff on every pull
request; the tests replay real diagnostics files from users' installations
and render every native card in English, Dutch, French and Italian. Integration
Quality Scale: **Platinum** (self-declared, checked by tests). Details in
[Development](https://github.com/elRadix/daikin_cycle_ml/blob/main/docs/DEVELOPMENT.md).

---

<!-- ha-marketplace:exclude-end -->
## Support

- **Questions and bugs:** [issues](https://github.com/elRadix/daikin_cycle_ml/issues)
  and [discussions](https://github.com/elRadix/daikin_cycle_ml/discussions);
  the Tweakers ESPAltherma topic (Dutch / English).
- **Before opening an issue:** read [Troubleshooting](https://github.com/elRadix/daikin_cycle_ml/blob/main/docs/TROUBLESHOOTING.md)
  and attach the diagnostics: **Download** or **Copy** at the bottom of any
  native card ([what is in it](https://github.com/elRadix/daikin_cycle_ml/blob/main/docs/DIAGNOSTICS.md)).

Daikin Cycle ML is free for personal use and source-available, built in my own time. If it helped
you, a coffee is appreciated:

[![Buy me a coffee](https://raw.githubusercontent.com/elRadix/daikin_cycle_ml/main/assets/buy-me-a-coffee.png)](https://buymeacoffee.com/elradix)

---

<!-- GitHub only: development -->
<!-- ha-marketplace:exclude-start -->
## Contributing

Pull requests are welcome. [Development](https://github.com/elRadix/daikin_cycle_ml/blob/main/docs/DEVELOPMENT.md)
covers the dev setup (`scripts/bootstrap.sh`), the local checks
(`scripts/ci-fast.sh`, `scripts/ci-local.sh`) and the rules: 100 %
coverage, docs updated with every user-facing change, and a reference to
the issue in the pull request. Contributions are accepted under the
project's [LICENSE](https://github.com/elRadix/daikin_cycle_ml/blob/main/LICENSE).

---

<!-- ha-marketplace:exclude-end -->
## License

Free for personal, educational and non-commercial use: run it at home,
read it, change it, share it under the same terms, with the attribution
*"Powered by Daikin Cycle ML by elRadix"*. Commercial use (selling it,
paid services such as heat pump installation or monitoring for others,
commercial products) and using the code or docs to train AI models need
written permission: ask through an
[issue](https://github.com/elRadix/daikin_cycle_ml/issues). Versions up to
v1.36.0 remain under MIT. Full text: [LICENSE](https://github.com/elRadix/daikin_cycle_ml/blob/main/LICENSE).

## Acknowledgements

- **ESPAltherma** and [@raomin](https://github.com/raomin): the data source
  that makes this possible.
- **Daikin Altherma users** on Tweakers, GitHub and the Home Assistant
  forum, whose reports and diagnostics shaped every release.
- **Home Assistant**: the platform.
- **[EMHASS](https://github.com/davidusb-geek/emhass)** by David Hernandez
  Torres (MIT): the heat-pump planner (dynamic programming over the store
  temperature) and the tank, inertia and house-zone formulas are ported from
  it, with our measured values in place of typed-in parameters
  ([#657](https://github.com/elRadix/daikin_cycle_ml/issues/657); notice in
  [LICENSES/EMHASS-MIT.txt](LICENSES/EMHASS-MIT.txt)).
