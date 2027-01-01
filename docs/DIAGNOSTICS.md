# Diagnostics

The diagnostics file is the single most useful thing to attach to a bug
report. This page explains how to get it, what is in it, what is removed,
and what each section helps to find.

## Contents

- [1. Getting the file](#1-getting-the-file)
- [2. What is removed](#2-what-is-removed)
- [3. Sections](#3-sections)
- [4. What happens to a file you send](#4-what-happens-to-a-file-you-send)

## 1. Getting the file

**Easiest: from a native card.** Open **⚙ Setup** under any native card
(Daily summary, Efficiency, Performance, Reports, Building); under *Help
and bug reports*, *Report an issue* opens a bug report with the card, the
versions and the model filled in, and *Diagnostics for a bug report* has:

- **Download** saves `daikin_cycle_ml_diagnostics_<date>_<time>.json`
  (for example `daikin_cycle_ml_diagnostics_2026-12-05_1430.json`), also
  in the Home Assistant Android app;
- **Copy** puts the same file on the clipboard, ready to paste into a
  [GitHub issue](https://github.com/elRadix/daikin_cycle_ml/issues/new/choose).

The card fetches the file for the heat pump it shows. It leaves out the
blocks Home Assistant adds to every download: `custom_components` (every
other custom integration you have installed, often hundreds of lines),
`integration_manifest` and `setup_times`. An administrator account is
needed, as for Home Assistant's own download. In Planner & Control, use
**Settings → Help** for the selected installation where available.

**From Home Assistant:** Settings → Devices & services → Daikin Cycle ML →
⋮ → *Download diagnostics*. This file also contains the three blocks above;
you can delete them before attaching. The optional `night_evidence` report
is computed on demand from explicitly labelled matching equipment entities
for today so far and the preceding seven local calendar days. With no
matching labels it does not read their history. It issues no commands and
does not train the room model. See [Night heating diagnostics](NIGHT_EVIDENCE.md).

## 2. What is removed

Before the file is written, the integration removes:

- secrets: `api_key`, `token`, `access_token`, `refresh_token`,
  `password`, `username`, `client_secret`;
- your location: `latitude`, `longitude`, `elevation`;
- the notify service (`notify.…` becomes `notify.**REDACTED**`, also
  inside text);
- who gets the messages: the Home Assistant user, the phone and the
  Telegram bot and chat;
- the IP address of the ESPAltherma device, and the floor areas of your
  home;
- user names and passwords inside URLs.

The file still contains your entity ids and names, the device name and
the ESPAltherma values. Read it first if that matters to you.

## 3. Sections

| Section | What it shows | Helps to find |
|---|---|---|
| `meta` | integration and Home Assistant version, time of the file, UTC offset, redacted keys | which version produced it |
| `entry` | the setup (data and options, redacted), with `model_code`: the model code you typed in the wizard, if any | wrong source, model or option |
| `source` | the ESPAltherma entity and all its attributes at that moment | missing or renamed values, ESPAltherma version |
| `source_resolution` | how the source is read: auto (with coverage of both sources), monolithic (entity, attribute count, custom map) individual (prefix, values found), or P1/P2 (selected bridge, mappings and reported power) | a source that lacks required values |
| `coordinator` | live state and mode, missing attributes, last sample, COP source, power meter, `cop_cross_check`, `runtime_check`, hot-water and boiler detection | wrong mode, COP from the wrong meter, lost runtime |
| `detector` | the cycle detector: state, mode, start time and run duration, pending mode switch, continued run, defrost hold, rps threshold | runs that do not start, stop or split as expected |
| `store` | counters and the last closed cycle | wrong counts, odd last cycle |
| `baseline` | the ML behaviour baseline per mode and its sample counts | anomaly alerts that fire too early or too often |
| `healthy_reference` | why the offline COP reference is withheld, and a live snapshot preflight for source reports, COP provenance and operating context (#831) | distinguishes missing commissioning evidence from an unavailable or unsuitable current observation; never a health verdict |
| `adaptive` | learned thresholds per mode (short run, good pause, cycles per day) with the samples behind them | thresholds that differ from the options |
| `clusters` | k-means centroids, labels, cycles per cluster, stale models | cluster sensors that look wrong |
| `features` | the feature vector of the last closed cycle with its names | ML input that looks wrong |
| `cop_analysis` | heating-curve advice state, outdoor bands with their best water temperature and COP, band edges, COP today, number of COP samples | curve advice and the Curve tab |
| `database` | path, table counts, daily summaries, migrations, integrity, retention, pending COP samples, last vacuum; `extra.cop_power_provenance`: COP samples per power basis and observed stability (#1222); `slow_ops`: calls that took 2 s or more, with the calls already running when each started (empty `busy_at_start` = it found the database free, the one that held it) | database errors, missing history |
| `alerts` | which alerts were sent and when | missing or repeated notifications |
| `bivalent` | hybrid and bivalent detection, boiler signals | boiler time counted as heat-pump time |
| `control_hold` | legacy values held away from their normal setting and the last fail-safe releases (#646) | a changed value that was not put back |
| `night_evidence` | optional on-demand equipment evidence: starts, backup-heater transitions, defrost, DHW, modulation and offsets with explicit matched labels | compares measured boundaries and coverage; no control, training or billing correction |
| `advice` | number of advice records, the 30-day advice score and the last 20 records (#645) | advice that is never scored or never followed |
| `control_budget` | writes per backend in the last 24 h (used, limit, reserve, left, per automation, shares) and the blueprints held back with the reason (#646) | a blueprint that never writes, a cloud limit that runs out |
| `dhw_tank` | the hot-water tank series: rows, first and last sample, the recorder backfill (entity, rows or why none), `history_repair` (minutes removed and read again, #1530), `migrated_v36`, the tank volume used and the `dhw_usage` summary without the list of draws (#651), its `profile` cut to days, ready, reason, away days and kWh per weekday, and `setpoint_advice` without the per-day events; `schedule` and the raw Onecta `get_schedule_data` response `onecta_schedule_raw` (#642) | `no_tank_entity` or `no_history` in the backfill; draws that do not match real use |
| `boiler_gas` | hybrid and bivalent installs: runs stored, the open boiler run (heat so far, gas readings) and the efficiency summary (#644) | `implausible` efficiency: a wrong meter, unit or calorific value |
| `hybrid_cost` | hybrids: the cost of heat per source per day (#644 PR 2): `since`, `gas_price`, `eta`, `yesterday`, `periods`, `n_days`, `now` (the cheaper source now) | `reason` `no_gas_price`: set `gas_price_kwh` or a gas price in the Energy dashboard |
| `curve_2pt` | the two-point curve advice and the daily points behind it (#660) | `few_days`; a curve far from what the house needs |
| `savings` | the frozen savings baseline with its models, the period figures, the last judged days (#639) the control ledger's rows, days and controllers (#652) and the statistics totals (`energy_totals`, #646) | a baseline from the shoulder season (cold days `out_of_range`); a saving that moves with the house model |
| `day_plan` | today's timeline (#652): price kind and hours with a price, solar and forecast hours, runs, tank samples, the house plan, the actions | `price_hours: 0` (no import price in the energy auto-detect); `house: null` (heat loss or heat storage not published yet); `forecast_hours: 0` (no weather entity) |
| `solar` | the green share (#641): state, reason, mode, meters, today and the periods, number of days | `no_solar`, `no_heat_pump_meter`, `no_days` |
| `solar_plan` | the solar plan (#641 part 3): forecast learning (skill, slots, pending), battery model, heat per K, COP, ramp-up, the plan without its rows, base-load hours | `no_forecast` (no solar forecast on the Energy dashboard); `skill` empty or below 0 (the raw forecast is used) |
| `house_cooldown` | the whole house's time constant and heat storage learned from night cooling (#655): nights found, `tau_h` with p25 / p75, `capacity_kwh_k`, `cools_1k_h`, the last 12 windows | `room_sensor: false` (no room sensor); 0 nights (no off spans of 2 h at night); a wide p25-p75 spread (windows, a stove, sun) |
| `energy_setup` | the energy auto-detect: one line per input (solar, grid, prices, battery, gas, P1 peak, weather, tank, heat pump meter) with its status, where it came from and the entities; whether the Energy dashboard is set up; location, time zone, currency (#658) | a price or solar sensor that is not found |
| `defrost` | defrosts today, current defrost, 7-day limit | defrost alerts |
| `buh` | the backup heater's current step (0 off, 1, 2) and today's seconds per step | backup-heater alerts and energy |
| `model_profile` | your stored model profile, learned compressor range and learned maximum heat | Performance card limits |
| `reference_ratings` | the manufacturer ratings imported for your model (#1047): evidence level and usable records per regime, quarantined and shared rows, the rated COP and maximum output at the current outdoor and water temperature (exact, interpolated or none outside the rated points). Shadow only: no alert, advice or control reads it | a model with no imported ratings (`unmapped_reason`), a rated COP far from the measured one |
| `entities`, `device` | the integration's entities and device as Home Assistant registered them | missing or disabled entities |
| `runtime`, `sampling` | runtime counters and sampling details | today's runtime and COP sampling |
| `notify_health` | failures per notify target | notifications that stopped |
| `coordinator_timing` | slowest update, per step; `late_tasks`: steps that outran their budget and how long they took | a slow or blocked Home Assistant |
| `transitions` | recent detector state changes | short cycling, split runs |
| `repairs` | open repair issues of the integration | setup problems |

For P1/P2, `source_resolution.telemetry` summarizes the mapped readings
evaluated on the last poll. A valid zero or Off is a usable reading. Absent,
unknown, unavailable, and invalid readings remain separate. This does not
confirm freshness or that the entire bridge is online. The older
`source.available` field indicates whether a P1/P2 mapping was saved.

For P1/P2, `source_resolution.bridge_discovery` reports the software version
advertised by the MQTT device linked to the mapped telemetry. Matching
registry entries do not prove physical bridge identity, current equipment
firmware, freshness, or control support. Ambiguous or unverified metadata
stays unknown.

For P1/P2, `source_resolution.bridge_power` reports the heat, heat-pump
electrical, and backup-heater electrical inputs separately in watts.
The selected bridge's native heat output is calculated from water flow and
temperature difference and keeps its sign. The electrical channels alone
do not establish whether an independent meter was used. A reported zero
is distinct from a missing, invalid, or non-finite value, but it does not
prove the equipment was off. An accepted configured meter is still shown
separately in `coordinator.power_meter`. These diagnostic fields do not
change COP, energy accounting, or control.

## 4. What happens to a file you send

A file attached to an issue or sent in a discussion is added to the test
set with `tools/ingest_diagnostics.py`. That tool anonymises it further:

- entry and device ids become an anonymous id;
- entity ids of other integrations become placeholders
  (`sensor.user_1`);
- IP, MAC and e-mail addresses, the time zone, names and Wi-Fi details
  are removed;
- the three Home Assistant blocks of section 1 are dropped.

The tests replay every file in that set on each change, so a problem found
in your file stays fixed. Reporters are never named in the test set (see
`tests/fixtures/diagnostics/README.md`).
