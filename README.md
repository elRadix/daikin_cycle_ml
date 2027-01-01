# Daikin Cycle ML

<p align="center">
  <img src="https://raw.githubusercontent.com/elRadix/daikin_cycle_ml/main/logo.png" width="350" alt="Daikin Cycle ML Logo">
</p>

**Plan and control your Daikin Altherma from Home Assistant.** Daikin Cycle ML (DCM)
learns how your home heats up, tracks electricity use and recommends when to heat
rooms or water. Open **Planner & Control** to see the plan and decide how much
control to give DCM.

[Get started](docs/GETTING_STARTED.md) · [Native control (NCO)](#native-control) · [Add Planner](dashboard/cards/daikin-planner-card/README.md#installation) · [Find a guide](docs/README.md) · [Interactive dashboard demo and installation guide](docs/DEMO.md)

> **Data source**, one of:
> - [ESPAltherma](https://github.com/raomin/ESPAltherma) by [@raomin](https://github.com/raomin): reads the Daikin Altherma X10A port with an ESP32;
> - the [P1/P2 MQTT bridge](https://github.com/Arnold-n/P1P2MQTT) by [Arnold Niessen](https://github.com/Arnold-n): reads the Daikin P1/P2 room-thermostat bus. No ESPAltherma needed. See [Data sources](#data-sources).

Monitoring and planning run locally without a cloud account. Onecta uses the Daikin cloud.

## Public testing · v2 beta

**[Start with the illustrated beta guide](docs/BETA.md)** · [Published beta.18 release notes](docs/releases/v2.0.0-beta.18.md)

The guide on the beta branch covers the next beta.19 candidate. Install it
only when **v2.0.0-beta.19** is marked Pre-release on
[GitHub Releases](https://github.com/elRadix/daikin_cycle_ml/releases).
Until then use the [published beta.18 guide](https://github.com/elRadix/daikin_cycle_ml/blob/v2.0.0-beta.18/docs/BETA.md)
for beta.18. Stable users should stay on their supported release unless they
choose the opt-in prerelease.

**Since beta.18** · New optional room day targets and warm-up, an easier
EMHASS connection, temporary Automatic tank targets with verified restoration,
clearer hot-water and room learning evidence, preliminary savings, and
opt-in equipment diagnostics. Control still requires independent device
feedback, separate permission and its existing safety checks.
[See the beta.19 checks](docs/BETA.md#check-in-beta19),
[Belgian prices](docs/BELGIAN_ELECTRICITY_PRICES.md) and the [changelog](CHANGELOG.md).

[![Planner Today with what the heat pump does now, the day and what comes next](dashboard/cards/daikin-planner-card/screenshot-today-wide.png)](docs/BETA.md#check-in-beta19)

**New installation?** Add Planner & Control and try **Today** with native
control Off. No blueprint or EMHASS server is required. Try [NCO in Advise](docs/BETA.md#native-control-nco)
to compare recommendations with the pump without sending commands.

**Upgrading?** Back up Home Assistant and check the local heating and hot-water
schedules **before installing**. Legacy commands may stop before native control
is ready. [Review the migration checklist](docs/BETA.md#existing-installation)
and keep the original YAML for recovery.

**Already running EMHASS?** [Choose DCM as the planner](docs/BETA.md#connect-emhass)
to compare the external plan with your pump meter. Leave execution off.
Older beta.18 uses the Monitor option.
Unattended operation and automatic blueprint removal remain outside public testing.

<!-- GitHub only: build badges and the Marketplace button -->
<!-- ha-marketplace:exclude-start -->
[![Version](https://img.shields.io/badge/version-2.0.0--beta.18-orange.svg)](https://github.com/elRadix/daikin_cycle_ml/releases)
[![Tests](https://img.shields.io/badge/tests-18883-brightgreen.svg)](#quality)
[![Coverage](https://img.shields.io/badge/coverage-100.00%25-brightgreen.svg)](#quality)
[![Ruff](https://img.shields.io/badge/ruff-clean-brightgreen.svg)](https://github.com/astral-sh/ruff)
[![Pylint minimum score 8 out of 10](https://img.shields.io/badge/pylint-minimum%208%2F10-blue.svg)](.github/workflows/ci.yml)
[![mypy](https://img.shields.io/badge/mypy-strict%200%20errors-brightgreen.svg)](https://mypy-lang.org/)
[![Home Assistant](https://img.shields.io/badge/Home%20Assistant-2026.9%2B-blue.svg)](https://www.home-assistant.io/)
[![IQS](https://img.shields.io/badge/IQS-Platinum-blueviolet.svg)](docs/DEVELOPMENT.md#8-integration-quality-scale)
[![License](https://img.shields.io/badge/license-non--commercial-blue.svg)](https://github.com/elRadix/daikin_cycle_ml/blob/main/LICENSE)
[![Marketplace](https://img.shields.io/badge/Marketplace-Custom-41BDF5.svg)](https://www.home-assistant.io/integrations/marketplace/)
[![HA installs](https://raw.githubusercontent.com/elRadix/daikin_cycle_ml/adoption-data/badges/installs.svg)](https://elradix.github.io/daikin_cycle_ml/adoption/)
[![30 days](https://raw.githubusercontent.com/elRadix/daikin_cycle_ml/adoption-data/badges/growth-30d.svg)](https://elradix.github.io/daikin_cycle_ml/adoption/)
[![Stable share](https://raw.githubusercontent.com/elRadix/daikin_cycle_ml/adoption-data/badges/stable.svg)](https://elradix.github.io/daikin_cycle_ml/adoption/)
[![Data](https://raw.githubusercontent.com/elRadix/daikin_cycle_ml/adoption-data/badges/freshness.svg)](https://elradix.github.io/daikin_cycle_ml/adoption/)

[![Open your Home Assistant instance and open this repository in the Marketplace.](https://my.home-assistant.io/badges/marketplace_repository.svg)](https://my.home-assistant.io/redirect/marketplace_repository/?owner=elRadix&repository=daikin_cycle_ml&category=integration)

<!-- ha-marketplace:exclude-end -->
**Setup guide:**
[![English](https://img.shields.io/badge/%F0%9F%87%AC%F0%9F%87%A7_English-Setup-0097E0?style=for-the-badge)](docs/GETTING_STARTED.md)
[![Nederlands](https://img.shields.io/badge/%F0%9F%87%B3%F0%9F%87%B1_Nederlands-Installatie-0097E0?style=for-the-badge)](docs/setup/nl.md)
[![Français](https://img.shields.io/badge/%F0%9F%87%AB%F0%9F%87%B7_Fran%C3%A7ais-Installation-0097E0?style=for-the-badge)](docs/setup/fr.md)

---

<!-- GitHub only: table of contents (links to sections left out of the Marketplace) -->
<!-- ha-marketplace:exclude-start -->
## Contents

- [Native control](#native-control)
- [Native cards](#native-cards)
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
## Native control

Room automations can read `native_control.room_night_disabled` on the DCM
Control sensor. Only an explicit `true` confirms a disabled night schedule
under active room control. If the night target is unknown, keep existing
targets unless `native_control.room_night_confirmed_at` is a recent Unix
timestamp from the successful DCM review (not in the future and within the
consumer's allowed age), `settings_status` is `ready`,
the signals belong to the same entry, and all local safety checks pass.
A Control sensor report alone cannot renew this timestamp. Profile changes,
source replacement and recovery withdraw the previous proof on the existing
Control sensor without waiting for another telemetry update. Any deferred,
imported or recovering settings pass withholds confirmation, even when the
other profile caused the incomplete review. Older versions
omit the fields; missing or false does not establish a night phase. See #2006.

**Beta field checks.** The simulated checks cover P1/P2 MQTT, ESPAltherma
v2 and Onecta. ESPAltherma v1 remains read-only. Check each main-zone
actuator and its separate feedback in [Control readiness](docs/CONTROL.md#what-are-the-nine-safety-checks).
A software pass grants no permission to operate or remove automations.

Choose **24 h** under **Today → Details** to see a rolling day of heating, tank, solar and tariff windows when fresh data is available. The [route matrix](docs/roadmap/NC_CAPABILITY_MATRIX.md) explains which adjustments each adapter can make and how to verify a return.

Open **Planner & Control → Control** for your heat pump. Native control (NCO)
checks which device can accept a change, which sensor can confirm it and
whether another controller is already in charge.

| What you want | Choose | What happens |
|---|---|---|
| Watch the pump | **Off** (default) | Monitoring continues. DCM sends no native commands. |
| See what DCM recommends | **Advise** | Review proposals without changing settings. |
| Decide each time | **Ask** | Approve a specific change and its return separately. |
| Allow automatic adjustments | **Act** | On eligible installations, DCM checks the result and requests a return when needed. |

**Start with Advise.** Check **Control readiness** before enabling a function.
[Request Act separately for each of the nine built-in functions](docs/CONTROL.md#automatic-control-by-function).
No blueprint import is needed. Equipment changes require independent device
feedback, a qualified route and explicit administrator authorization.
If a function is blocked, check your heat pump’s own schedule.
[Quiet Hours](docs/roadmap/NC_CAPABILITY_MATRIX.md#quiet-hours) has its own
schedule, observation history and permission. It shares a selector with the
mild-weather guard on eligible P1/P2 split hybrids. Choose one at a time.

**Upgrading from v1?** Back up Home Assistant and check the local heating
and hot-water schedules first. Legacy control can stop before a native
function is ready. An automation marked **On** can still be blocked.

[Check function and adapter compatibility](docs/roadmap/NC_CAPABILITY_MATRIX.md) · [Follow a Comfort Trim adjustment and return](docs/CONTROL.md) · [Upgrading an existing installation](docs/CONTROL.md#existing-installations)

**Already use EMHASS?** [Connect your household plan](docs/EMHASS_BRIDGE.md)
to compare scheduled heating with metered consumption. The built-in Planner
and NCO work without EMHASS. Connecting it grants no control permissions.

## Native cards

The integration includes six cards and updates them with each release. **Add card → search *Daikin***.
English, Dutch, French, Italian, German and Polish, light and dark theme, one heat pump per card
when you have several.

**[Planner & Control](dashboard/cards/daikin-planner-card/README.md)** shows what comes next. Open **Today** for what happens now and next, and its details to see how prices and weather affect timing. You can [review a control request](docs/CONTROL.md) or [connect an existing EMHASS installation](docs/EMHASS_BRIDGE.md) separately.

[<img src="docs/images/control/guide/en-1040-light.png" width="520" alt="Control shows what DCM controls and where it only advises">](docs/BETA.md#check-that-it-works)

| Daily summary | Efficiency | Performance | Reports | Building |
|---|---|---|---|---|
| [<img src="dashboard/cards/daikin-daily-summary-card/showcase.gif" width="160" alt="Daily summary card">](https://github.com/elRadix/daikin_cycle_ml/tree/main/dashboard/cards/daikin-daily-summary-card) | [<img src="dashboard/cards/daikin-efficiency-card/tabs.gif" width="160" alt="Efficiency card">](https://github.com/elRadix/daikin_cycle_ml/tree/main/dashboard/cards/daikin-efficiency-card) | [<img src="dashboard/cards/daikin-performance-card/preview.png" width="160" alt="Performance card">](https://github.com/elRadix/daikin_cycle_ml/tree/main/dashboard/cards/daikin-performance-card) | [<img src="dashboard/cards/daikin-reports-card/tabs.gif" width="160" alt="Reports card">](https://github.com/elRadix/daikin_cycle_ml/tree/main/dashboard/cards/daikin-reports-card) | [<img src="dashboard/cards/daikin-building-card/tabs.gif" width="160" alt="Building card">](https://github.com/elRadix/daikin_cycle_ml/tree/main/dashboard/cards/daikin-building-card) |
| Today's run, cycles, quality, COP, backup heater, defrosts and alerts; 7 / 15 / 30-day tabs; tap a day for details | Live COP and water temperatures, COP per hour and against the datasheet, SPF, heating curve and one main advice: every graph says good / watch / act | Your heat pump against its datasheet limits (compressor, heat output), with your own model profile | Day, week, month, year and season reports per mode, compared with the previous period or last year at the same weather | Your house live (water to the floor, radiators or fan coils, solar panels, heat loss: tap any part) plus its heat loss (W/K), peak load, insulation class, degree days and the floor as a thermal battery |

<sub>Tap a card for its manual. At the bottom of each card: **Download** / **Copy** the diagnostics for a bug report.</sub>

**YAML cards** (button-card based) are still available for custom
dashboards: Daily Summary Tabbed, COP & Energy, Pattern Analysis, LWT
Fine-Tuning, Heating Curve and more. See the
[card overview](dashboard/README.md);
re-paste them after an update.

---

## What it does

- **Cycle detection and quality.** Every compressor run from start to
  stop, per mode (heating, hot water, cooling), scored 0-100 on run length,
  ΔT, pause, backup heater and defrost. Short runs, short pauses and
  pendulum patterns raise alerts with what to change.
  [Entities](docs/ENTITIES.md)
- **Real COP.** Per mode for day, week and month; SPF for the season and
  year; rolling 365-day SCOP; weather-normalised degradation. Works with a
  power meter, ESPAltherma 2.0's own estimate, or an estimate from the
  inverter current.
- **Against the datasheet.** 59 bundled Daikin datasheets: your COP is
  compared with the datasheet at the same outdoor and water temperature.
  Add your own values per model.
  [Model compatibility](docs/MODEL_COMPATIBILITY.md)
- **Heating-curve advice.** Lower or raise the leaving water temperature,
  by 1-3 °C, learned from your own COP per outdoor band and guarded by
  your room temperature.
- **21 alerts.** Pendulum, short runs, backup heater and defrost use,
  COP drops, ML anomalies, data problems. Per-alert switches, quiet hours,
  any notify entity, English / Dutch / French / Italian / German / Polish.
  [Alerts](docs/ALERTS.md)
- **Learns your installation.** A behaviour baseline per mode and outdoor
  band, adaptive thresholds and weekly clustering, all local.
  [Machine learning](docs/ML.md)
- **Runtime and energy.** Compressor and backup-heater runtime, defrosts,
  electrical and thermal kWh per mode for the Energy dashboard; kept across
  restarts.
- **Week, month and year reports.** Stored for good and compared with the
  previous period or last year: kWh per degree day and the COP at the same
  outdoor temperature, so a cold month is not a worse heat pump; a verdict
  per metric.
  [Reports](docs/REPORTS.md)
- **Your house, measured.** The heat loss (W/K) from the heat pump's own
  flow and temperatures, the peak load at the design temperature, W/m² and
  the insulation class, the installer's calculation against it, degree days,
  and for underfloor heating the heat stored in the floor (thermal battery)
  and the turnover point where the heat pump starts cycling.
  [Building](docs/BUILDING.md)

Native control starts Off. Before upgrading from v1, [check the old controls and your local schedule](docs/CONTROL.md#existing-installations).

---

## Data sources

Daikin Cycle ML reads one of two devices. Both give the same features:
cycles, COP, alerts, ML, cards and reports.

| | ESPAltherma | P1/P2 MQTT bridge |
|---|---|---|
| Hardware | ESP32 on the X10A connector of the indoor unit | [P1P2MQTT](https://github.com/Arnold-n/P1P2MQTT) bridge on the P1/P2 bus (room-thermostat wires) |
| In Home Assistant | One sensor with attributes (v1) or one entity per value (v2) | One entity per value (`bridge0_…`, `hc_…`, any prefix) |
| Setup | Source *ESPAltherma*: the wizard checks the attributes | Source *P1/P2 MQTT bridge*: the wizard finds every value by name and shows a map to check ([guide](docs/P1P2.md)) |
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

**Upgrading:** see the [CHANGELOG](CHANGELOG.md)
and the [upgrade guide](docs/UPGRADE.md).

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
| [<img src="docs/images/setup/thumb-01-family.png" width="240" alt="Setup: model family">](docs/GETTING_STARTED.md#2-the-setup-wizard) | [<img src="docs/images/setup/thumb-03-attributes.png" width="240" alt="Setup: attribute check">](docs/GETTING_STARTED.md#2-the-setup-wizard) | [<img src="docs/images/setup/thumb-05-pendulum.png" width="240" alt="Setup: pendulum thresholds">](docs/GETTING_STARTED.md#2-the-setup-wizard) |

**[📖 Getting started](docs/GETTING_STARTED.md)**:
the ESPAltherma values to enable, every wizard screen, and what to check in
the first hour, day and week. Also in
[🇳🇱 Nederlands](docs/setup/nl.md) and
[🇫🇷 Français](docs/setup/fr.md).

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
[Model compatibility](docs/MODEL_COMPATIBILITY.md)
· [Getting started §1](docs/GETTING_STARTED.md#1-before-you-start)
· [§7 hybrid and bivalent](docs/GETTING_STARTED.md#7-hybrid-and-bivalent-systems).

---

## Documentation

Start at the [documentation index](docs/README.md).

| Page | For |
|---|---|
| [Getting started](docs/GETTING_STARTED.md) | Requirements, setup wizard with screenshots, first hour / day / week |
| [FAQ](docs/FAQ.md) | Common questions and known limitations |
| [Advice](docs/ADVICE.md) | What every advice means by situation (room, water, weather, backup heater), judged on a time frame |
| [Native control](docs/CONTROL.md) | Check readiness, approve a change, verify its return or stop automatic control |
| [Recipes](docs/RECIPES.md) | Automations: advice to your phone, cycle log, daily summary, energy dashboard |
| [Configuration](docs/CONFIGURATION.md) | Every wizard screen and option, reconfigure, bivalent / hybrid, cookbook |
| [Entities](docs/ENTITIES.md) | Sensors, binary sensors, services, repairs |
| [P1/P2 MQTT bridge](docs/P1P2.md) | Setup with the bridge instead of ESPAltherma, entity map, hybrid, field settings |
| [Reports](docs/REPORTS.md) | Week / month / year / season reports, comparisons, degree days |
| [Building](docs/BUILDING.md) | Heat loss (UA), peak load, W/m², home profile, thermal battery, turnover point, the Building card |
| [Alerts](docs/ALERTS.md) | Every alert, delivery, quiet hours, templates |
| [Machine learning](docs/ML.md) | Quality score, baseline, adaptive thresholds, clustering |
| [Hot-water learning](docs/LEARNED_HOT_WATER.md) | Weekly pattern, quality, retrospective versus prospective evidence and safe learned control |
| [Night equipment diagnostics](docs/NIGHT_EVIDENCE.md) | Opt-in on-demand report; not control or room-model training |
| [Own day plan](docs/CONTROL.md#follow-dcms-day-plan) | Without EMHASS: planned rest, longer runs and [several room targets a day](docs/CONTROL.md#several-targets-a-day). Off by default. |
| [EMHASS hot water](docs/EMHASS_BRIDGE.md#heat-the-tank-during-an-emhass-interval) | Follow tank-only slots through qualified NCO control on P1/P2, Onecta or ESPAltherma v2. Mode changes require an independently verified boost limit. |
| [EMHASS power feedback](docs/EMHASS_BRIDGE.md#optional-closed-loop-heating) | Optionally request a native Comfort Trim when measured pump power and room comfort agree. Off by default. |
| [Belgian Electricity Prices](docs/BELGIAN_ELECTRICITY_PRICES.md) | Select or switch installed Belgian contracts in the Planner; all-in hourly/quarter-hour prices. |
| [Zonneplan One](docs/ZONNEPLAN_INTEGRATION.md) | Step-by-step beta setup, hourly and quarter-hour tariff examples, source selection, battery/PV/EV/gas, and read-only limits. |
| [Optional EMHASS bridge](docs/EMHASS_BRIDGE.md) | Connect EMHASS in seven steps with pictures. Look at its plan, or let the heat pump follow it. |
| [Troubleshooting](docs/TROUBLESHOOTING.md) | No cycles, wrong COP, empty cards, logs |
| [Diagnostics](docs/DIAGNOSTICS.md) | What the diagnostics file contains and how it is anonymised |
| [Database](docs/DATABASE.md) | Tables, retention, migrations, backup |
| [Development](docs/DEVELOPMENT.md) | Dev setup, tests, CI, release procedure |

---

<!-- GitHub only: build quality -->
<!-- ha-marketplace:exclude-start -->
## Quality

The version and test-count badges describe the published release. The
full beta software suite requires 100% statement and branch coverage. Python changes
also run Ruff, strict mypy and Pylint with a minimum score of 8/10.
Tests replay anonymized diagnostics and render native cards in English,
Dutch, French, Italian, German and Polish. The self-declared **Platinum** rating
on the Integration Quality Scale is checked by tests.
See [Development](docs/DEVELOPMENT.md#4-quality-gates) for the checks.

---

<!-- ha-marketplace:exclude-end -->
## Support

- **Questions and bugs:** [issues](https://github.com/elRadix/daikin_cycle_ml/issues)
  and [discussions](https://github.com/elRadix/daikin_cycle_ml/discussions);
  the Tweakers ESPAltherma topic (Dutch / English).
- **Before opening an issue:** read [Troubleshooting](docs/TROUBLESHOOTING.md)
  and attach the diagnostics: **Download** or **Copy** at the bottom of any
  native card ([what is in it](docs/DIAGNOSTICS.md)).

Daikin Cycle ML is free for personal use and source-available, built in my own time. If it helped
you, a coffee is appreciated:

[![Buy me a coffee](https://raw.githubusercontent.com/elRadix/daikin_cycle_ml/main/assets/buy-me-a-coffee.png)](https://buymeacoffee.com/elradix)

---

<!-- GitHub only: development -->
<!-- ha-marketplace:exclude-start -->
## Contributing

Pull requests are welcome. [Development](docs/DEVELOPMENT.md)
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

- **[@benni44](https://github.com/benni44)** contributed
  the German Home Assistant setup and dashboard-card translations in
  [#1416](https://github.com/elRadix/daikin_cycle_ml/pull/1416).
  See the [German card screenshots](docs/assets/releases/v1.42.0/README.md).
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
