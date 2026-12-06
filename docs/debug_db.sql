-- Daikin Cycle ML: read-only debug queries for the local database.
--
-- Run on the HA host (Advanced SSH add-on), never write:
--   DB=$(ls -S /config/.storage/daikin_cycle_ml*.db | head -n 1)
--   sqlite3 -readonly "$DB" < debug_db.sql > /config/dcml_debug.txt
--
-- Days are local days (date(ts, 'unixepoch', 'localtime')).
-- Timestamps are shown as local time. Nothing in this file changes the DB.

.headers on
.mode column
.nullvalue NULL

-- =====================================================================
-- 0. Database health
-- =====================================================================
.print
.print ===== 0.1 integrity / size / version =====
PRAGMA quick_check;
PRAGMA user_version;
PRAGMA journal_mode;
SELECT page_count * page_size / 1024 AS size_kb,
       freelist_count * page_size / 1024 AS free_kb
FROM pragma_page_count, pragma_page_size, pragma_freelist_count;

.print
.print ===== 0.2 tables, indexes and row counts =====
SELECT type, name, tbl_name FROM sqlite_master
WHERE name NOT LIKE 'sqlite_autoindex%' ORDER BY type DESC, name;

SELECT 'cycles' AS tbl, COUNT(*) AS n_rows FROM cycles
UNION ALL SELECT 'features', COUNT(*) FROM features
UNION ALL SELECT 'model_state', COUNT(*) FROM model_state
UNION ALL SELECT 'alerts', COUNT(*) FROM alerts
UNION ALL SELECT 'daily_summary', COUNT(*) FROM daily_summary
UNION ALL SELECT 'cop_samples', COUNT(*) FROM cop_samples
UNION ALL SELECT 'cop_hourly', COUNT(*) FROM cop_hourly
UNION ALL SELECT 'daily_stats', COUNT(*) FROM daily_stats
UNION ALL SELECT 'period_reports', COUNT(*) FROM period_reports;

-- =====================================================================
-- 1. cycles
-- =====================================================================
.print
.print ===== 1.1 cycles: range and flags =====
SELECT COUNT(*) AS n,
       datetime(MIN(start_ts), 'unixepoch', 'localtime') AS first_start,
       datetime(MAX(start_ts), 'unixepoch', 'localtime') AS last_start,
       SUM(end_ts IS NULL) AS open_rows,
       SUM(is_transient) AS transient,
       SUM(is_reconstructed) AS reconstructed,
       SUM(is_dhw_tail) AS dhw_tail,
       SUM(parent_cycle_id IS NOT NULL) AS with_parent,
       SUM(quality_score IS NULL) AS no_quality,
       SUM(cop_avg IS NULL) AS no_cop
FROM cycles;

.print
.print ===== 1.2 cycles per mode =====
SELECT mode, COUNT(*) AS n,
       ROUND(SUM(duration_s) / 3600.0, 1) AS hours,
       ROUND(AVG(duration_s) / 60.0, 1) AS avg_min,
       ROUND(AVG(quality_score), 1) AS avg_quality,
       ROUND(AVG(cop_avg), 2) AS avg_cop,
       SUM(buh_used) AS buh_runs,
       ROUND(SUM(COALESCE(buh_s, 0)) / 60.0, 1) AS buh_min,
       SUM(defrost_used) AS defrost_runs,
       ROUND(SUM(COALESCE(defrost_s, 0)) / 60.0, 1) AS defrost_min
FROM cycles GROUP BY mode ORDER BY n DESC;

.print
.print ===== 1.3 last 40 cycles (off_min = gap to previous end) =====
SELECT id,
       datetime(start_ts, 'unixepoch', 'localtime') AS start,
       datetime(end_ts, 'unixepoch', 'localtime') AS "end",
       ROUND(duration_s / 60.0, 1) AS dur_min,
       ROUND((start_ts - LAG(end_ts) OVER (ORDER BY start_ts)) / 60.0, 1) AS off_min,
       mode, mode_original AS mode_orig, quality_score AS q,
       ROUND(cop_avg, 2) AS cop, cop_sample_count AS cop_n,
       ROUND(thermal_kw_avg, 2) AS kw_th, rps_max, ROUND(outdoor_temp, 1) AS outd,
       buh_used AS buh, ROUND(buh_s / 60.0, 1) AS buh_min,
       defrost_used AS dfr, ROUND(defrost_s / 60.0, 1) AS dfr_min,
       is_transient AS trans, is_reconstructed AS recon, is_dhw_tail AS tail,
       label, cluster_id
FROM cycles ORDER BY start_ts DESC LIMIT 40;

.print
.print ===== 1.4 suspicious cycles: open, negative, over 48 h, end before start =====
SELECT id, datetime(start_ts, 'unixepoch', 'localtime') AS start,
       datetime(end_ts, 'unixepoch', 'localtime') AS "end",
       duration_s, ROUND((end_ts - start_ts) - duration_s) AS dur_mismatch_s, mode
FROM cycles
WHERE end_ts IS NULL OR duration_s IS NULL OR duration_s <= 0
   OR end_ts < start_ts OR duration_s > 48 * 3600
   OR ABS((end_ts - start_ts) - duration_s) > 60
ORDER BY start_ts DESC LIMIT 50;

.print
.print ===== 1.5 overlapping cycles (start before previous end) =====
SELECT * FROM (
  SELECT id, datetime(start_ts, 'unixepoch', 'localtime') AS start,
         datetime(LAG(end_ts) OVER w, 'unixepoch', 'localtime') AS prev_end,
         ROUND(LAG(end_ts) OVER w - start_ts) AS overlap_s,
         LAG(id) OVER w AS prev_id, mode
  FROM cycles WINDOW w AS (ORDER BY start_ts)
) WHERE overlap_s > 1 ORDER BY start DESC LIMIT 50;

.print
.print ===== 1.6 runtime per local day, last 21 days (split at midnight) =====
-- runtime_h counts only the part of each run inside the day; >24 h = bug
WITH RECURSIVE days(d) AS (
  SELECT date('now', 'localtime', '-20 days')
  UNION ALL SELECT date(d, '+1 day') FROM days WHERE d < date('now', 'localtime')
), b AS (
  SELECT d, CAST(strftime('%s', d, 'utc') AS REAL) AS d0,
         CAST(strftime('%s', d, '+1 day', 'utc') AS REAL) AS d1 FROM days
)
SELECT b.d AS day,
       COUNT(c.id) AS runs_overlapping,
       SUM(c.start_ts >= b.d0) AS starts,
       SUM(c.start_ts >= b.d0 AND c.is_transient = 0) AS starts_no_transient,
       ROUND(SUM(MAX(0, MIN(COALESCE(c.end_ts, c.start_ts + c.duration_s), b.d1)
                     - MAX(c.start_ts, b.d0))) / 3600.0, 2) AS runtime_h,
       ROUND(100.0 * SUM(MAX(0, MIN(COALESCE(c.end_ts, c.start_ts + c.duration_s), b.d1)
                     - MAX(c.start_ts, b.d0))) / (b.d1 - b.d0), 1) AS runtime_pct,
       ROUND(AVG(c.quality_score), 1) AS avg_q,
       SUM(c.buh_used) AS buh_runs, SUM(c.defrost_used) AS defrost_runs
FROM b LEFT JOIN cycles c
  ON c.start_ts < b.d1 AND COALESCE(c.end_ts, c.start_ts + c.duration_s) > b.d0
GROUP BY b.d ORDER BY b.d DESC;

.print
.print ===== 1.7 quality score distribution =====
SELECT (quality_score / 10) * 10 AS q_bucket, COUNT(*) AS n
FROM cycles GROUP BY q_bucket ORDER BY q_bucket;

-- =====================================================================
-- 2. features
-- =====================================================================
.print
.print ===== 2.1 features: orphans and missing =====
SELECT
  (SELECT COUNT(*) FROM features f
     WHERE NOT EXISTS (SELECT 1 FROM cycles c WHERE c.id = f.cycle_id)) AS orphan_features,
  (SELECT COUNT(*) FROM cycles c
     WHERE NOT EXISTS (SELECT 1 FROM features f WHERE f.cycle_id = c.id)) AS cycles_without_features;
SELECT cycle_id, substr(vector_json, 1, 200) AS vector_json
FROM features ORDER BY cycle_id DESC LIMIT 5;

-- =====================================================================
-- 3. cop_samples
-- =====================================================================
.print
.print ===== 3.1 cop_samples: range and flags =====
SELECT COUNT(*) AS n,
       datetime(MIN(ts), 'unixepoch', 'localtime') AS first,
       datetime(MAX(ts), 'unixepoch', 'localtime') AS last,
       ROUND(AVG(cop), 2) AS avg_cop, ROUND(MIN(cop), 2) AS min_cop, ROUND(MAX(cop), 2) AS max_cop,
       SUM(is_transition_artifact) AS artifacts,
       SUM(is_reconstructed) AS reconstructed,
       SUM(buh_active) AS buh_active,
       SUM(boiler_active) AS boiler_active,
       SUM(power_stable = 0) AS power_unstable,
       SUM(power_w IS NULL OR power_w <= 0) AS no_power,
       SUM(rps IS NULL OR rps <= 0) AS rps_zero,
       SUM(cop < 1 OR cop > 8) AS cop_out_of_range
FROM cop_samples;

.print
.print ===== 3.2 cop_samples per mode / source =====
SELECT mode, source, COUNT(*) AS n, ROUND(AVG(cop), 2) AS avg_cop,
       ROUND(AVG(thermal_kw), 2) AS avg_kw_th, ROUND(AVG(power_w)) AS avg_w,
       ROUND(AVG(lwt), 1) AS avg_lwt, ROUND(AVG(outdoor), 1) AS avg_outd
FROM cop_samples GROUP BY mode, source ORDER BY n DESC;

.print
.print ===== 3.3 cop_samples per local day, last 21 days =====
SELECT date(ts, 'unixepoch', 'localtime') AS day, COUNT(*) AS n,
       ROUND(AVG(cop), 2) AS avg_cop,
       ROUND(SUM(thermal_kw * 1000.0) / NULLIF(SUM(power_w), 0), 2) AS cop_weighted,
       SUM(cop < 1 OR cop > 8) AS out_of_range,
       SUM(rps IS NULL OR rps <= 0) AS rps_zero,
       SUM(buh_active) AS buh, SUM(is_transition_artifact) AS artifacts,
       ROUND(AVG(outdoor), 1) AS avg_outd
FROM cop_samples
WHERE ts >= strftime('%s', 'now', '-21 days')
GROUP BY day ORDER BY day DESC;

.print
.print ===== 3.4 last 30 cop_samples =====
SELECT id, datetime(ts, 'unixepoch', 'localtime') AS t, ROUND(cop, 2) AS cop,
       mode, source, ROUND(lwt, 1) AS lwt, ROUND(r4t, 1) AS r4t, ROUND(r1t, 1) AS r1t,
       ROUND(outdoor, 1) AS outd, ROUND(flow_lmin, 1) AS flow,
       ROUND(thermal_kw, 2) AS kw_th, ROUND(power_w) AS w, rps,
       power_stable AS stable, is_transition_artifact AS art,
       buh_active AS buh, boiler_active AS boiler, is_reconstructed AS recon
FROM cop_samples ORDER BY ts DESC LIMIT 30;

.print
.print ===== 3.5 cop_samples outside any closed cycle (compressor off?) last 7 days =====
-- the open run is not in cycles yet: samples after the last end are skipped
SELECT date(s.ts, 'unixepoch', 'localtime') AS day, COUNT(*) AS n,
       ROUND(AVG(s.cop), 2) AS avg_cop, ROUND(AVG(s.rps), 1) AS avg_rps
FROM cop_samples s
WHERE s.ts >= strftime('%s', 'now', '-7 days')
  AND s.ts < (SELECT MAX(end_ts) FROM cycles)
  AND NOT EXISTS (SELECT 1 FROM cycles c
                  WHERE s.ts BETWEEN c.start_ts - 60 AND COALESCE(c.end_ts, c.start_ts + c.duration_s) + 60)
GROUP BY day ORDER BY day DESC;

.print
.print ===== 3.6 duplicate cop_sample timestamps =====
SELECT datetime(ts, 'unixepoch', 'localtime') AS t, COUNT(*) AS n
FROM cop_samples GROUP BY ts HAVING n > 1 ORDER BY ts DESC LIMIT 20;

-- =====================================================================
-- 4. cop_hourly
-- =====================================================================
.print
.print ===== 4.1 cop_hourly: range =====
-- ts_hour = epoch hours (ts // 3600)
SELECT COUNT(*) AS n,
       datetime(MIN(ts_hour) * 3600, 'unixepoch', 'localtime') AS first,
       datetime(MAX(ts_hour) * 3600, 'unixepoch', 'localtime') AS last,
       SUM(cop_mean < 1 OR cop_mean > 8) AS cop_out_of_range
FROM cop_hourly;

.print
.print ===== 4.2 last 48 hours =====
SELECT datetime(ts_hour * 3600, 'unixepoch', 'localtime') AS hour, mode, n_samples,
       ROUND(cop_mean, 2) AS mean, ROUND(cop_p10, 2) AS p10, ROUND(cop_p50, 2) AS p50,
       ROUND(cop_p90, 2) AS p90, ROUND(cop_std, 2) AS std, ROUND(lwt_mean, 1) AS lwt,
       ROUND(outdoor_mean, 1) AS outd, ROUND(flow_mean, 1) AS flow
FROM cop_hourly ORDER BY ts_hour DESC, mode LIMIT 48;

.print
.print ===== 4.3 cop_hourly n_samples vs cop_samples recount (last 7 days, mismatch only) =====
-- cop_hourly may exclude flagged samples: small differences are expected
SELECT datetime(h.ts_hour * 3600, 'unixepoch', 'localtime') AS hour, h.mode,
       h.n_samples AS hourly_n,
       (SELECT COUNT(*) FROM cop_samples s
         WHERE s.ts >= h.ts_hour * 3600 AND s.ts < h.ts_hour * 3600 + 3600 AND s.mode = h.mode) AS samples_all,
       (SELECT COUNT(*) FROM cop_samples s
         WHERE s.ts >= h.ts_hour * 3600 AND s.ts < h.ts_hour * 3600 + 3600 AND s.mode = h.mode
           AND s.is_transition_artifact = 0 AND s.cop BETWEEN 1 AND 8) AS samples_clean
FROM cop_hourly h
WHERE h.ts_hour >= strftime('%s', 'now', '-7 days') / 3600
  AND h.n_samples <> (SELECT COUNT(*) FROM cop_samples s
         WHERE s.ts >= h.ts_hour * 3600 AND s.ts < h.ts_hour * 3600 + 3600 AND s.mode = h.mode
           AND s.is_transition_artifact = 0 AND s.cop BETWEEN 1 AND 8)
ORDER BY h.ts_hour DESC LIMIT 50;

-- =====================================================================
-- 5. daily_summary
-- =====================================================================
.print
.print ===== 5.1 daily_summary last 21 days =====
SELECT day, mode, cycles, runs, ROUND(total_duration_s / 3600.0, 2) AS run_h,
       ROUND(total_duration_s / 60.0 / NULLIF(runs, 0), 1) AS avg_run_min,
       ROUND(duration_min / 60.0, 1) AS shortest_min, ROUND(duration_max / 60.0, 1) AS longest_min,
       ROUND(1.0 * quality_sum / NULLIF(cycles, 0), 1) AS avg_q,
       buh_count, defrost_count, transient_count,
       datetime(updated_ts, 'unixepoch', 'localtime') AS updated
FROM daily_summary
WHERE day >= date('now', 'localtime', '-21 days')
ORDER BY day DESC, mode;

.print
.print ===== 5.2 daily_summary days with more than 24 h runtime (bug) =====
SELECT day, ROUND(SUM(total_duration_s) / 3600.0, 2) AS run_h, SUM(cycles) AS cycles
FROM daily_summary GROUP BY day HAVING SUM(total_duration_s) > 86400 ORDER BY day DESC;

.print
.print ===== 5.3 daily_summary cycles vs cycles table, last 21 days =====
SELECT ds.day, ds.cycles AS summary_cycles,
       (SELECT COUNT(*) FROM cycles c
         WHERE date(c.start_ts, 'unixepoch', 'localtime') = ds.day) AS table_starts,
       (SELECT COUNT(*) FROM cycles c
         WHERE date(c.start_ts, 'unixepoch', 'localtime') = ds.day AND c.is_transient = 0) AS table_non_transient
FROM (SELECT day, SUM(cycles) AS cycles FROM daily_summary GROUP BY day) ds
WHERE ds.day >= date('now', 'localtime', '-21 days')
ORDER BY ds.day DESC;

-- =====================================================================
-- 6. daily_stats (#508 reports, kept forever)
-- =====================================================================
.print
.print ===== 6.1 daily_stats overview =====
SELECT COUNT(*) AS n, MIN(day) AS first, MAX(day) AS last,
       SUM(finalised) AS finalised, SUM(checks <> '') AS with_checks,
       MAX(LENGTH(data_json)) AS max_json_bytes
FROM daily_stats;

.print
.print ===== 6.2 daily_stats last 14 days =====
SELECT day, mode, finalised, checks, LENGTH(data_json) AS json_bytes,
       datetime(updated_ts, 'unixepoch', 'localtime') AS updated
FROM daily_stats WHERE day >= date('now', 'localtime', '-14 days')
ORDER BY day DESC, mode;

.print
.print ===== 6.3 daily_stats: values of the last finalised day (all modes) =====
SELECT ds.day, ds.mode, j.key, substr(CAST(j.value AS TEXT), 1, 120) AS value
FROM daily_stats ds, json_each(ds.data_json) j
WHERE ds.day = (SELECT MAX(day) FROM daily_stats WHERE finalised = 1)
ORDER BY ds.mode, j.key;

.print
.print ===== 6.4 daily_stats: today (live, not finalised) =====
SELECT ds.day, ds.mode, j.key, substr(CAST(j.value AS TEXT), 1, 120) AS value
FROM daily_stats ds, json_each(ds.data_json) j
WHERE ds.day = date('now', 'localtime')
ORDER BY ds.mode, j.key;

.print
.print ===== 6.5 daily_stats with checks (data problems flagged per day) =====
SELECT day, mode, checks FROM daily_stats WHERE checks <> '' ORDER BY day DESC LIMIT 40;

-- =====================================================================
-- 7. period_reports
-- =====================================================================
.print
.print ===== 7.1 period_reports per type =====
SELECT period_type, COUNT(*) AS n, MIN(period_key) AS first, MAX(period_key) AS last,
       SUM(finalised) AS finalised, MAX(LENGTH(data_json)) AS max_json_bytes
FROM period_reports GROUP BY period_type;

.print
.print ===== 7.2 latest 20 period_reports =====
SELECT period_type, period_key, mode, first_day, last_day, finalised,
       LENGTH(data_json) AS json_bytes,
       datetime(updated_ts, 'unixepoch', 'localtime') AS updated
FROM period_reports ORDER BY updated_ts DESC LIMIT 20;

-- =====================================================================
-- 8. alerts
-- =====================================================================
.print
.print ===== 8.1 alerts per type =====
SELECT alert_type, severity, COUNT(*) AS n, SUM(aggregated_count) AS total,
       datetime(MAX(ts), 'unixepoch', 'localtime') AS last
FROM alerts GROUP BY alert_type, severity ORDER BY last DESC;

.print
.print ===== 8.2 alerts per local day, last 14 days =====
SELECT date(ts, 'unixepoch', 'localtime') AS day, COUNT(*) AS n,
       group_concat(DISTINCT alert_type) AS types
FROM alerts WHERE ts >= strftime('%s', 'now', '-14 days')
GROUP BY day ORDER BY day DESC;

.print
.print ===== 8.3 last 30 alerts =====
SELECT id, datetime(ts, 'unixepoch', 'localtime') AS t, alert_type, severity,
       aggregated_count AS agg, substr(message, 1, 140) AS message
FROM alerts ORDER BY ts DESC LIMIT 30;

-- =====================================================================
-- 9. model_state (learned state, migration markers)
-- =====================================================================
.print
.print ===== 9.1 model_state keys =====
SELECT key, LENGTH(value_json) AS bytes,
       datetime(updated_ts, 'unixepoch', 'localtime') AS updated,
       CASE WHEN LENGTH(value_json) <= 100 THEN value_json
            ELSE substr(value_json, 1, 100) || '...' END AS value
FROM model_state ORDER BY key;

.print
.print ===== 9.2 data migration markers =====
SELECT key, datetime(updated_ts, 'unixepoch', 'localtime') AS done_at
FROM model_state WHERE key LIKE 'data_migration%' OR key LIKE '%_completed'
ORDER BY updated_ts;

.print
.print ===== 9.3 learned state (top-level fields) =====
SELECT m.key, j.key AS field, substr(CAST(j.value AS TEXT), 1, 120) AS value
FROM model_state m, json_each(m.value_json) j
WHERE json_valid(m.value_json) AND json_type(m.value_json) = 'object'
  AND m.key IN ('adaptive_thresholds', 'baseline_state', 'kmeans_state',
                'runtime_acc', 'energy_acc', 'energy_hwm')
ORDER BY m.key, j.key;

.print
.print ===== done =====
