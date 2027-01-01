# Database

Where the integration keeps its data, what every table holds, how it is
maintained and migrated, and how to back it up or query it. The schema
is `custom_components/daikin_cycle_ml/storage/schema.sql`.

## Contents

- [1. Files](#1-files)
- [2. Tables](#2-tables)
- [3. model_state keys](#3-model_state-keys)
- [4. Retention and maintenance](#4-retention-and-maintenance)
- [5. Migrations](#5-migrations)
- [6. Several heat pumps and the old shared file](#6-several-heat-pumps-and-the-old-shared-file)
- [7. Backup, recovery and reset](#7-backup-recovery-and-reset)
- [8. Inspecting the data](#8-inspecting-the-data)
- [9. Size and performance](#9-size-and-performance)

## 1. Files

All under `/config/.storage/`:

| File | Contents |
|---|---|
| `daikin_cycle_ml_<entry_id>.db` | SQLite database of one heat pump (one per config entry) |
| `daikin_cycle_ml.alerts` | Home Assistant store: when each alert was last sent (repeat windows) |
| `daikin_cycle_ml.user_datasheets` | Home Assistant store: datasheets imported with `import_datasheet` |
| `daikin_cycle_ml.model_profile.<entry_id>` | Home Assistant store: your model profile (Configure → Model profile, `set_model_profile`) |

The database uses `aiosqlite` in WAL mode; tables and columns are created
or added on start.

## 2. Tables

### 2.1 `cycles`

One row per compressor run (or run segment).

| Column | Meaning |
|---|---|
| `id`, `start_ts`, `end_ts`, `duration_s`, `mode` | Identity, times (Unix), length and mode (`heating`, `dhw`, `cooling`, `unknown`) |
| `dT_max`, `dT_avg` | Water ΔT (R1T − R4T) |
| `rps_max`, `rps_avg` | Compressor speed |
| `outdoor_temp` | Mean outdoor temperature |
| `buh_used`, `buh_s`, `defrost_used`, `defrost_s` | Backup heater and defrost flags and seconds |
| `quality_score` | 0-100 ([ML §2](ML.md#2-quality-score)) |
| `cop_avg`, `cop_sample_count`, `cop_sample_stdev`, `cop_confidence` | COP of the run |
| `thermal_kw_avg` | Mean heat output |
| `cluster_id`, `label` | Cluster and user label |
| `is_transient` | Very short run, kept out of statistics |
| `mode_original`, `parent_cycle_id`, `is_dhw_tail` | Mode corrections and hot-water tails |
| `is_reconstructed` | Rebuilt from COP samples after a lost restart (v32) |
| `boiler_contribution_samples`, `boiler_heat_samples`, `boiler_dhw_samples` | Hybrid / bivalent co-fire counts |
| `dhw_tank_temp` | Tank temperature at the end of a hot-water run |

### 2.2 `features`

`cycle_id` and `vector_json`: the 12-value feature vector of each cycle
(`ml/features.py`).

### 2.3 `cop_samples`

One row per COP sample, every 5 minutes while the compressor runs.

| Column | Meaning |
|---|---|
| `ts`, `cop`, `mode`, `source` | Time, COP, mode and how it was obtained |
| `lwt`, `outdoor`, `r1t`, `r4t`, `flow_lmin` | Water and outdoor temperatures, flow |
| `thermal_kw`, `power_w`, `rps` | Heat, electrical input and compressor speed |
| `power_stable` | Legacy flag. Before data migration `v38` it was 1 on every sample, so it never qualifies a row; new rows store 1 only for `similar_endpoints` |
| `power_basis` | Where `power_w` comes from: `meter` (power sensor) or `from_cop` (heat ÷ COP, not independent of the COP); empty = unknown (#1222) |
| `power_stability` | `similar_endpoints` (distinct fresh reports of the same meter at this and the previous sample, one interval apart, within 10 %), `step` or `unknown`; empty on rows from before `v38`. Endpoints only, never proof of continuous stability (#1222) |
| `is_transition_artifact` | Flagged by the physics checks or start-up (below 1.0); kept, never counted |
| `boiler_active`, `boiler_mode` | Boiler firing (hybrid / bivalent) |
| `buh_active` | Backup heater on; left out of the curve advice |
| `mode_original`, `is_reconstructed` | Corrections |

Samples above 1.5 × the Carnot limit are not stored at all.

Delivered heat only counts when it was measured on the water side
(`flow_lmin > 0` and `thermal_kw > 0`, which needs a positive heating ΔT):
max-heat learning, the minimum-heat fit and the EMHASS COP model. The
EMHASS model also needs `power_basis = meter` and `power_stability =
similar_endpoints` (#1222).

### 2.4 `cop_hourly`

Hourly COP per mode, rolled up from `cop_samples`: `ts_hour`, `mode`,
`n_samples`, `cop_mean`, `cop_p10` / `p50` / `p90`, `cop_std`, `lwt_mean`,
`outdoor_mean` / `min` / `max`, `flow_mean`. Feeds `cop_curve_recent`, the
cards and `export_cop_hourly`.

### 2.5 `daily_summary`

Per local day and mode: `cycles` (started that day), `runs` (runs touching
the day), `total_duration_s` (runtime within the day, split at midnight),
`duration_min` / `max`, `quality_sum`, `dt_max_sum`, `rps_sum`,
`buh_count`, `defrost_count`, `transient_count`. Feeds
`daily_summary_recent` and the Daily summary card.

### 2.6 `alerts`

`ts`, `alert_type`, `severity`, `message`, `aggregated_count`: every alert
sent, pruned after `alert_retention_days`. `texts` holds the message in every
language (JSON) for the cards; it is empty for alerts from before #1579.

### 2.7 `model_state`

`key`, `value_json`, `updated_ts`: learned models, accumulators and
migration markers ([§3](#3-model_state-keys)).

### 2.8 `daily_stats`

The period reports ([#508](https://github.com/elRadix/daikin_cycle_ml/issues/508)),
one row per local day and mode (`heating`, `dhw`, `cooling`, plus `all` for
the whole day). Primary key `(day, mode)`; `data_json` holds the day's
figures, `checks` the checks it failed (comma separated), `finalised` is
set two days after the day ended. **Kept forever**: maintenance never
prunes it.

- Per mode: electrical and heat energy and the COP, runtime, starts, runs
  (mean / longest / shortest), quality, ΔT, compressor speed, backup-heater
  and defrost cycles, leaving / return water, flow, outdoor temperature
  while running, and the COP-sample estimates of heat and power.
- `all`: the sums of the modes, the COP of the modes that passed their
  checks, duty cycle, whole-day outdoor mean / min / max (and where it came
  from: `all_day` or `running_hours` for days from before the accumulator
  existed), degree days in every scheme, backup-heater minutes, defrosts,
  alerts per type, ML anomalies and data coverage.
- `all`, building values ([Building](BUILDING.md)): `indoor_mean`,
  `indoor_source`, `indoor_s`, `indoor_drift`, `heat_sh_signed_kwh` (signed
  flow x ΔT of space heating) and `heat_sh_s`, `sun_h`,
  `outdoor_building_mean` (the home profile's outdoor sensor, else R1T), and
  the night (00:00-07:00) fields `night_s`, `night_heat_kwh`,
  `night_heat_s`, `night_indoor_mean`, `night_indoor_drift`,
  `night_outdoor_mean`, `night_defrost_s`. Days filled from the history kept
  (data migration `data_migration_building_v2_completed`, or the service
  `recompute_building`) carry `building_reconstructed: true`; a day built
  again without live values keeps them (#583). `heat_gap_s` and
  `heat_gap_kwh` are the time and heat such a day got inside gaps between
  two samples, where a defrost can be (added once to older rebuilt days by
  `data_migration_building_heat_gaps_v1_completed`, #1566). The heat loss
  takes the defrost time off there, and leaves out a rebuilt day without
  them when it had much defrost. That is an estimate: the history does not
  say in which gap a defrost was, so the day's defrost total is spread over
  them. The measured heat itself (`heat_sh_signed_kwh`) is never changed.
- `all`, `savings` ([#639](https://github.com/elRadix/daikin_cycle_ml/issues/639),
  [Reports](REPORTS.md#9-savings)): finalised days from the baseline's
  freeze day: `el_expected_kwh` (the frozen COP for the day's heat plus the
  day's hot-water heat at the frozen hot-water COP), `el_kwh`, `saved_kwh`, `saved_pct`,
  `cop`, `cop_base`, `heat_expected_kwh`, `room_kwh`, `less_heat_kwh`,
  `dhw_saved_kwh`, `starts_avoided`,
  `buh_avoided_min`, `quality_delta`, `control` / `control_share` and
  `reason` (`checks`, `cooling`, `out_of_range`, `no_model`,
  `base_collecting`). Rewritten when the baseline changes.
- `all`, `expect` ([#547](https://github.com/elRadix/daikin_cycle_ml/issues/547),
  [Reports](REPORTS.md#11-expected-against-actual)): the day judged with the
  120 days before it: `ua_day_w_k` (+ `ua_day_dt_k`, `ua_day_basis`,
  `ua_day_reason`), `heat_need_kwh`, `heat_kwh`, `heat_delta_pct`,
  `cop_expected`, `el_heat_expected_kwh`, `el_dhw_expected_kwh`,
  `el_expected_kwh`, `el_kwh`, `el_basis` (`total` or `heating`),
  `el_judged_kwh`, `el_expected_judged_kwh`, `el_delta_kwh`, `el_delta_pct`,
  `forecast_judged_kwh`,
  `forecast_heat_kwh`, `forecast_el_kwh`, `forecast_t_out`,
  `forecast_error_pct`, `forecast_source` (`persistence` or `weather`, then
  also `forecast_persistence_el_kwh`), `reason` and `basis` (the fit and
  models used). Written for days from yesterday back; the block is the one
  part of a finalised row that is added afterwards (`reports_state.expect_v`
  marks the one-time backfill).

The checks:

| Check | Fails when | Day's COP used |
|---|---|---|
| `no_energy` | more than 10 min runtime with under 0.05 kWh electrical | no |
| `cop_out_of_range` | COP below 1, or above 0.65 × Carnot × 1.05 at the day's outdoor and water temperature (the same ceiling as every COP sample) | no |
| `heat_mismatch` / `power_mismatch` | the COP samples cover 70 % of the runtime and their heat / power differs more than 15 % from the meter | no |
| `outlier` | COP more than 3 MAD from the median of 30+ earlier days in the same 2 K outdoor band | no |
| `runtime_bounds` | runtime longer than the day | yes |
| `low_coverage` | source data for less than 80 % of the day | yes |
| `clock` | the day is not 23, 24 or 25 h long | yes |

Degree-day schemes (`degree_days`): `nl18` and `nl18w` (Netherlands, base
18 °C, weighted ×1.1 November-February and ×0.8 April-September),
`be1515` and `be165` (Belgium, equivalent temperature 0.6 · today + 0.3 ·
yesterday + 0.1 · the day before, base 15 °C or 16.5 °C), `fr18`, `fr17`,
`fr15` (France, (Tmin + Tmax) / 2) and `cdd18` (cooling).

### 2.9 `period_reports`

Weeks (ISO, Monday to Sunday, key `2026-W48`), months (`2026-11`), years
(`2026`) and heating seasons (`2026/27`, from `season_start_month`), per
mode and `all`. Primary key `(period_type, period_key, mode)`, with
`first_day`, `last_day`, `data_json` and `finalised` (once the period has
ended and all its days are final). Energy, COP over the valid days only,
runtime-weighted temperatures and flow, cycle-weighted quality, outdoor
mean / min / max, degree-day sums, events, `n_days` / `n_days_recorded` /
`n_days_data` / `n_days_valid` and the number of days per failed check.
`all` rows add `expect`: the period's UA, heat needed against delivered,
expected against actual electricity and the forecast's error, bias and hit
rate (#547), and `savings`: the period against the frozen baseline (#639).
**Kept forever.**

### 2.10 `dhw_tank_samples`

The hot-water tank temperature (R5T) once a minute while a tank is
connected (#651): `ts` (primary key, whole minutes), `temp` and `flags`
(1 = the heat pump heats the tank, 2 = the electric heater runs as well,
4 = a real tank report, 8 = holiday). Created by data migration `v36`;
filled once from the recorder history (marker
`dhw_tank_backfill_completed`). Marker `dhw_tank_history_repair_v1`: one
repair of an earlier import (#1530) removes stretches of one constant
temperature of 12 hours or more and reads the reports again. Live
observed rows are never overwritten. Pruned daily past
`cycle_retention_days`.

### 2.11 `control_savings`

The control ledger (#652): one row per blueprint (`controller`, the
automation) and finalised day on which it controlled: `blueprint`, `role`,
`kwh_delta` (+ saved, - lost), `cost_delta` (with an import price),
`method` (`modelled`: the comfort trim's water temperature against the
untrimmed one, Carnot ratio; `measured` / `shared`: the day's saving
against the frozen baseline (#639) for its share of the day; `none`: the
day was not judged), `confidence`, `actions`, `followed` (steps that
followed the advice), `share` and `data_json` (offset, price, reason).
The last 14 days are worked out again every 6 h; older days are only
written when missing. Created by data migration `v37`. **Kept forever.**

## 3. model_state keys

| Key | Contents |
|---|---|
| `baseline_state` | Behaviour baseline ([ML §3](ML.md#3-behaviour-baseline-and-ml_anomaly)) |
| `savings_baseline` | The frozen savings baseline (#639): `source` (`blueprint`, `own_history`, `reset`), `freeze_day`, the #547 fit, COP bands and hot-water model of that day, `heat_scale`, starts per running hour, BUH minutes per degree day, quality ([Reports §7](REPORTS.md#9-savings)) |
| `energy_totals` | The running totals of the four statistics sensors (#646 §9): `savings_kwh`, `avoided_cost`, `heat_cost`, `green_kwh`, the days in each (`days_*`), `first_day`, `through` ([Entities](ENTITIES.md#totals-for-long-term-statistics)) |
| `dhw_move_log` | Per hot-water run of the last 30 days: the usual and the best start, the electricity and own solar power between them, and whether DCM moved the run (#1921) |
| `forecast_log.<day>` | The day-ahead weather forecast of that day (`el_kwh`, `heat_kwh`, `t_out`, `cloud_pct`, `made_ts`, `entity`), written hourly until the day begins (#547, [Reports §1.3](REPORTS.md#13-with-a-weather-forecast)) |
| `adaptive_thresholds` | Run and pause samples per mode ([ML §4](ML.md#4-adaptive-thresholds)) |
| `kmeans_state` | Clusters per mode and retrain status |
| `ml_version` | ML version the models were built with |
| `thermal_daily_baseline` | Energy-anomaly baseline per mode |
| `cycle_detector_state` | The run in progress, restored on start |
| `runtime_acc.<day>` | Today's runtime, starts, backup-heater minutes, defrosts, whole-day outdoor temperature and data coverage |
| `energy_acc.<day>` | Today's electrical and thermal energy per mode |
| `spf_state` | Season / year SPF cache |
| `rps_learned`, `hmax_learned` | Learned compressor range and maximum heat |
| `last_maintenance_ts` | Last maintenance run |
| `retention.finalized_day.<day>` | Daily totals preserved after their raw cycles were pruned |
| `reports_state` | Last period-reports build (days, periods, last final day) |
| `data_migration_*` | One marker per data migration ([§5](#5-migrations)) |
| `data_migration_dhw_partial_cop_v1_completed` | Hot-water runs that lost most COP samples to a backup-heater meter below zero: `cycles.cop_avg` set to the heat / electricity of the day when the run was the only one and all of its heat, with the backup heater known off; other runs unchanged. Keeps the values from before (#1570) |
| `unit_curve_v1` | The last heating curve read from the unit's field settings or typed in, where it came from (bridge), whether the unit followed it, and the first day of that situation (#1572) |

Daily runtime and energy keys, observed defrost starts and live cycle
rollups use the configured Home Assistant calendar, including 23- and
25-hour days. Existing daily keys are not migrated to a different
calendar. When the configured and host day boundaries differ, the
startup repair skips closed calendar days rather than guessing how to
split legacy aggregates.

## 4. Retention and maintenance

Daily at 03:00 (when `retention_enabled` is on, Configure → Advanced):

1. raw cycles are eligible for removal only when they end before the
   local midnight at the start of the `cycle_retention_days` (90) cutoff
   day. Every day those cycles overlap is rolled up into `daily_summary`
   before the cycles and their features are removed. A failed daily rollup
   leaves the raw cycles available for retry; finalized totals are not
   overwritten by later rebuilds from partial data;
2. alerts older than `alert_retention_days` (90) are removed;
3. old `runtime_acc` / `energy_acc` days are pruned;
4. VACUUM when `vacuum_enabled` is on;
5. after maintenance (also with retention off), the period reports are
   built for the days since the last build. `daily_stats` and
   `period_reports` are never pruned.

`daikin_cycle_ml.run_maintenance` runs it now. `db_retention_warning` fires
when more than 100 rows are past their retention (maintenance not running).

## 5. Migrations

On start, the integration adds missing columns (self-healing, every
start) and runs each data migration once, recording a
`data_migration_*` marker. A failure raises the `migration_failed` repair
and leaves the data untouched for the next attempt.

| Marker | What it did |
|---|---|
| `v19` | Rebuilt `cop_hourly` from `cop_samples` |
| `v20` | Signed ΔT from R1T / R4T |
| `v21`-`v24` | Hybrid boiler columns and counts |
| `v25` | Merged runs cut by the old 4 h cap |
| `v26` | Cleared heat output of runs under 90 s |
| `v27` | Fixed overlapping run pairs, rebuilt summaries |
| `v28` | Re-classified COP samples with the 0.65 Carnot factor |
| `v29` | Rebuilt `daily_summary` (runtime split at midnight) |
| `v30` | Flagged old COP outliers, rebuilt affected hours and days |
| `v31` | Rebuilt `cop_hourly` rows that no longer matched their samples |
| `v32` | Rebuilt runs lost on a restart from the COP samples |
| `v33` | Filled `daily_summary.runs` |
| `v34` | Back-filled heat, power and speed of older samples |
| `v36` | Created `dhw_tank_samples` (#651) |
| `v37` | Created `control_savings` (#652, marker `data_migration_v37_completed`) |
| `v38` | Added `cop_samples.power_basis` / `power_stability`; older rows stay unknown and keep their values (#1222, marker `data_migration_v38_completed`) |
| `quality_v2` | Applies proportional cycle-quality penalties on the existing one-time pass. Daily heater and short-run evidence uses the Home Assistant calendar. Completed passes are not rerun and finalized daily summaries are not overwritten by this correction. |
| `off_s_relearn` | Relearned pauses from the cycle order |
| `ml_v2` | Replayed every cycle into the ML v2 models |

## 6. Several heat pumps and the old shared file

Since v1.10.0 every heat pump has its own database. An install upgraded
from before that had one shared `daikin_cycle_ml.db`:

- one heat pump: the file was renamed to its per-entry name (a backup is
  in `/config/.daikin_backups/`);
- several: the file went to the oldest entry and the
  `legacy_db_multi_entry` repair says so. `assign_legacy_db` unloads both
  entries and moves a verified snapshot to the empty target. Reload both
  entries after assigning.
  `archive_legacy_db` unloads the entry and saves a standalone SQLite
  snapshot named `.legacy-<time>-<entry>-<unique-id>`. Reload the entry
  afterward to start fresh, or to resume using the original if archiving
  failed. `export_legacy_db` writes every table to CSV.

## 7. Backup, recovery and reset

- **Home Assistant backups** include `/config/.storage`, so the database
  and stores are in every full backup.
- **Manual copy:** take a verified consistent SQLite backup or stop Home
  Assistant cleanly before copying the database and associated files. Do
  not copy a live database and its changing WAL separately as a backup.
- **Restore:** for an older integration, restore the complete pre-update HA
  backup (integration version, configuration, databases, Recorder and YAML).
  A migrated database is not a supported in-place downgrade. Resolve
  outstanding control returns first; see [Upgrade](UPGRADE.md#5-going-back-to-an-older-version).
- **Corrupt file** (`db_corrupt`): preserve a full backup and check a consistent
  copy with `sqlite3 <file> "PRAGMA integrity_check"`. Restore a verified
  compatible backup or seek support. Deleting a database loses history;
  it is not a recovery or downgrade method.
- **Start the ML over, keep the cycles:** `daikin_cycle_ml.recompute_baseline`.
- **Start everything over (destructive):** only if you explicitly intend to
  discard all data after a verified backup and local-control recovery. Use the
  supported removal flow for that entry; do not delete another entry’s files.

## 8. Inspecting the data

The diagnostics file shows counts, recent daily summaries, migrations and
integrity ([Diagnostics](DIAGNOSTICS.md)). For SQL, open the file
read-only, for example from the Advanced SSH add-on:

```bash
sqlite3 -readonly /config/.storage/daikin_cycle_ml_<entry>.db
```

```sql
-- runtime and cycles per day
SELECT day, mode, cycles, runs, round(total_duration_s / 3600.0, 1) AS hours
FROM daily_summary ORDER BY day DESC, mode LIMIT 20;

-- the last 10 cycles
SELECT datetime(start_ts, 'unixepoch', 'localtime') AS start, mode,
       duration_s / 60 AS min, quality_score, cop_avg
FROM cycles ORDER BY start_ts DESC LIMIT 10;

-- COP per hour today
SELECT datetime(ts_hour, 'unixepoch', 'localtime') AS hour, mode, n_samples, round(cop_mean, 2)
FROM cop_hourly WHERE ts_hour >= strftime('%s', 'now', 'start of day') ORDER BY ts_hour;
```

## 9. Size and performance

- **Size:** typically 10-40 MB after a year with the default retention;
  `cop_samples` is the largest table.
- **Writes:** a COP sample every 5 minutes while running, a cycle row on
  close, the accumulators every 15 minutes and on change of day.
- **Reads:** the cards and sensors read cached values; heavy queries run
  on a schedule, not every tick.
- The coordinator's slowest tick and its phases are in the diagnostics
  (`coordinator_timing`).
