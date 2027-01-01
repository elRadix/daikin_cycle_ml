# Frequently asked questions

## Contents

- [General](#general)
- [Models and setup](#models-and-setup)
- [Alerts and advice](#alerts-and-advice)
- [Data](#data)
- [Known limitations](#known-limitations)

## General

**Does it work without ESPAltherma?**
Yes, with the [P1/P2 MQTT bridge](P1P2.md) by Arnold Niessen on the P1/P2
bus instead. You need one local data source. Onecta alone cannot supply it.

**ESPAltherma or the P1/P2 bridge?**
Both support monitoring. Available controls depend on your hardware. ESPAltherma reads the X10A port (ESP32 on the
indoor unit board); the bridge reads the room-thermostat bus and also
measures electrical power and heat itself. With both on one heat pump,
choose one in the setup.

**Does it change settings on my heat pump?**
Monitoring and viewing a plan leave the pump unchanged. The Efficiency card
can apply a setpoint to a linked climate entity when you press *apply*.
[Native control](CONTROL.md) starts Off. An administrator can approve a
specific change in Ask or authorize automatic operation in Act. Before upgrading, review [existing controls](CONTROL.md#existing-installations).

**Do I need blueprints in v2?**
No. [Native control](CONTROL.md) includes the nine built-in functions. It starts
Off, and each eligible function needs its own review and permission. Existing
legacy YAML is retained; verified ungated writers can be disabled. Review
custom copies and the local schedules before upgrading.

**Do I need EMHASS?**
No. [Add Planner](../dashboard/cards/daikin-planner-card/README.md#installation)
to see the built-in plan. The optional [EMHASS tab](EMHASS_BRIDGE.md#when-does-the-emhass-tab-appear)
appears after you configure a connection for that heat pump. Room start/stop can also
[follow DCM's own day plan](CONTROL.md#follow-dcms-day-plan).

**Can I use it next to the official Daikin integration?**
Yes. Different data sources, different entities.

**Several heat pumps in one Home Assistant?**
Add the integration once per heat pump. In each native card, choose the
heat pump in the card editor.

## Models and setup

**My model is not in the list.**
Type the code you know in the first wizard screen (indoor unit, outdoor
unit or family and size). Without a datasheet, pick the basic profile, or
*Custom* to enter your own data; the Performance card and **Configure →
Model profile** let you add datasheet values later.

**The wizard says values are missing.**
Enable them in the ESPAltherma definition file and reboot the ESP board
([Getting started §1](GETTING_STARTED.md#1-before-you-start)). Missing
optional values (backup heater, pump, setpoint) only switch off what needs
them.

**How do I change a setting after setup?**
Settings → Devices & services → Daikin Cycle ML → **Configure**.
[Getting started §3](GETTING_STARTED.md#3-changing-settings-later).

## Alerts and advice

**Too many cycling alerts.**
Configure → Pendulum: raise `pendulum_cycles_per_hour` (default 4) or
`short_run_threshold_min` (default 20). See
[Getting started §6](GETTING_STARTED.md#6-first-week).

**`ml_anomaly` fires but nothing looks wrong.**
It flags a cycle that behaves unlike your heat pump's usual cycles at that
outdoor temperature (run length, ΔT, compressor speed, COP, water
temperature, heat). The `top_dim` attribute names the value that stood
out. See [Machine Learning](ML.md).

**The heating-curve advice stays on `no_data` or `keep`.**
Read the `reason` attribute: no recent heating, the backup heater running,
the room already warm enough, or the difference too small to act on. The
advice needs a few days of heating in several outdoor bands.

**COP below the datasheet.**
`cop_vs_datasheet_pct` compares your COP with the datasheet at the same
outdoor and water temperature, from a steady hour of heating. A few
percent below is normal; a lasting -10 % or worse is worth a look (flow,
filters, ΔT, defrosts). See [Alerts](ALERTS.md).
Without a power meter the electricity is ESPAltherma's estimate (current
x 230 V x power factor 1 + 100 W), often 10-40 % above the real draw at
low load: the COP then reads low and is not judged ("not judged" on the
Efficiency card). A power meter on the heat pump, or ESPAltherma's power
factor setting (Stats), fixes that (#569).

**Why doesn't *Send ALL test notifications* show every alert?**
Home Assistant can merge sidebar notifications sent in one burst, so one
of them (`kmeans_retrain_stale`) may not show in the panel. Phone
notifications all arrive.

## Data

**Where is my data?**
In `/config/.storage/` on your Home Assistant: a SQLite database per heat
pump (`daikin_cycle_ml_<entry>.db`, typically 10-40 MB after a year) and
two small stores (alerts, your datasheets). Nothing leaves your Home
Assistant. Backup: [Database §7](DATABASE.md#7-backup-recovery-and-reset).

**Can I export it?**
Yes: the `export_cycles` and `export_cop_hourly` services write JSON or
CSV. See [Entities §5](ENTITIES.md#5-services).

**What is in a diagnostics file?**
See [Diagnostics](DIAGNOSTICS.md).

**Can I go back to an older version?**
In-place downgrades over migrated data are unsupported. Stop authorized
changes, confirm returns and restore the full verified pre-upgrade backup.
An export alone is not a restore. Read
[Going back to an older version](UPGRADE.md#5-going-back-to-an-older-version).

## Known limitations

- The energy-anomaly baseline is per mode, not corrected for outdoor
  temperature: a cold snap can raise `energy_daily_anomaly`.
- `label_cycle` stores your labels; they are not used for training.
- Some models use the `(R1T)` suffix for up to three values (outdoor air,
  leaving water, room); the alias layer resolves this per model
  ([Model Compatibility §5](MODEL_COMPATIBILITY.md#5-per-model-matrix)).
- An external sensor in the wrong unit (power in kW instead of W) or a COP
  sensor that reads 0 between runs skips samples without an error; check
  units ([Configuration §2](CONFIGURATION.md#2-source-sensor)).
- Altherma HT units are read from their ESPAltherma definition names; no
  HT install has sent diagnostics yet, so field data is welcome.

Full ML limitations: [Machine Learning §9](ML.md#9-limitations).
