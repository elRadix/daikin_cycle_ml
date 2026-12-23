-- Daikin Cycle ML schema v0.1.0
CREATE TABLE IF NOT EXISTS cycles (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    start_ts REAL NOT NULL,
    end_ts REAL,
    duration_s INTEGER,
    mode TEXT,
    dT_max REAL,
    dT_avg REAL,
    rps_max INTEGER,
    rps_avg REAL,
    outdoor_temp REAL,
    buh_used INTEGER DEFAULT 0,
    defrost_used INTEGER DEFAULT 0,
    quality_score INTEGER,
    quality_version INTEGER NOT NULL DEFAULT 2,
    label TEXT,
    cluster_id INTEGER,
    cop_avg REAL,
    cop_sample_count INTEGER,
    cop_sample_stdev REAL,
    cop_confidence TEXT,
    thermal_kw_avg REAL,
    is_transient INTEGER DEFAULT 0,
    mode_original TEXT,
    parent_cycle_id INTEGER,
    is_dhw_tail INTEGER DEFAULT 0,
    is_reconstructed INTEGER DEFAULT 0,
    boiler_contribution_samples INTEGER DEFAULT 0,
    boiler_heat_samples INTEGER DEFAULT 0,
    boiler_dhw_samples INTEGER DEFAULT 0,
    dhw_tank_temp REAL,
    buh_s REAL,
    defrost_s REAL,
    is_run_segment INTEGER NOT NULL DEFAULT 0,
    UNIQUE(start_ts)
);

CREATE TABLE IF NOT EXISTS features (
    cycle_id INTEGER PRIMARY KEY REFERENCES cycles(id),
    vector_json TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS model_state (
    key TEXT PRIMARY KEY,
    value_json TEXT NOT NULL,
    updated_ts REAL NOT NULL
);

CREATE TABLE IF NOT EXISTS alerts (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    ts REAL NOT NULL,
    alert_type TEXT NOT NULL,
    severity TEXT NOT NULL,
    message TEXT NOT NULL,
    aggregated_count INTEGER DEFAULT 1,
    texts TEXT DEFAULT NULL,
    UNIQUE(ts, alert_type)
);

CREATE INDEX IF NOT EXISTS idx_cycles_start_ts ON cycles(start_ts);
CREATE INDEX IF NOT EXISTS idx_alerts_ts ON alerts(ts);
CREATE INDEX IF NOT EXISTS idx_cycles_end_ts ON cycles(end_ts);

CREATE TABLE IF NOT EXISTS daily_summary (
    day TEXT NOT NULL,
    mode TEXT NOT NULL,
    cycles INTEGER NOT NULL DEFAULT 0,
    total_duration_s INTEGER NOT NULL DEFAULT 0,
    duration_min INTEGER,
    duration_max INTEGER,
    quality_sum INTEGER NOT NULL DEFAULT 0,
    quality_version INTEGER NOT NULL DEFAULT 2,
    dt_max_sum REAL NOT NULL DEFAULT 0,
    rps_sum REAL NOT NULL DEFAULT 0,
    buh_count INTEGER NOT NULL DEFAULT 0,
    defrost_count INTEGER NOT NULL DEFAULT 0,
    transient_count INTEGER NOT NULL DEFAULT 0,
    updated_ts REAL NOT NULL,
    -- #436: runs overlapping the day (closed, open, crossing midnight);
    -- average run length = total_duration_s / runs
    runs INTEGER NOT NULL DEFAULT 0,
    PRIMARY KEY (day, mode)
);

CREATE INDEX IF NOT EXISTS idx_daily_summary_day ON daily_summary(day);

CREATE TABLE IF NOT EXISTS cop_samples (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    ts REAL NOT NULL,
    cop REAL NOT NULL,
    lwt REAL,
    outdoor REAL,
    r1t REAL,
    r4t REAL,
    flow_lmin REAL,
    power_stable INTEGER DEFAULT 0,
    mode TEXT DEFAULT 'unknown',
    source TEXT DEFAULT 'interval',
    cop_source TEXT,
    mode_original TEXT,
    is_transition_artifact INTEGER DEFAULT 0,
    boiler_active INTEGER DEFAULT 0,
    boiler_mode TEXT DEFAULT '',
    thermal_kw REAL,
    power_w REAL,
    rps REAL,
    is_reconstructed INTEGER DEFAULT 0,
    buh_active INTEGER DEFAULT 0,
    power_basis TEXT,
    power_stability TEXT
);

-- #473: thermal_kw / power_w / rps per sample; is_reconstructed = 1 when
-- back-filled by the v34 data migration.
CREATE INDEX IF NOT EXISTS idx_cop_samples_ts ON cop_samples(ts);
CREATE INDEX IF NOT EXISTS idx_cop_samples_outdoor ON cop_samples(outdoor);
CREATE TABLE IF NOT EXISTS dhw_cop_meter_gaps (ts REAL PRIMARY KEY NOT NULL);

CREATE TABLE IF NOT EXISTS cop_hourly (
    ts_hour INTEGER NOT NULL,
    mode TEXT NOT NULL,
    n_samples INTEGER NOT NULL,
    cop_mean REAL,
    cop_p10 REAL,
    cop_p50 REAL,
    cop_p90 REAL,
    cop_std REAL,
    lwt_mean REAL,
    outdoor_mean REAL,
    outdoor_min REAL,
    outdoor_max REAL,
    flow_mean REAL,
    updated_ts REAL NOT NULL,
    PRIMARY KEY (ts_hour, mode)
);

CREATE INDEX IF NOT EXISTS idx_cop_hourly_ts ON cop_hourly(ts_hour);

-- #508 period reports: kept forever (never pruned by maintenance)
CREATE TABLE IF NOT EXISTS daily_stats (
    day TEXT NOT NULL,
    mode TEXT NOT NULL,
    data_json TEXT NOT NULL,
    checks TEXT NOT NULL DEFAULT '',
    finalised INTEGER NOT NULL DEFAULT 0,
    updated_ts REAL NOT NULL,
    PRIMARY KEY (day, mode)
);

CREATE TABLE IF NOT EXISTS period_reports (
    period_type TEXT NOT NULL,
    period_key TEXT NOT NULL,
    mode TEXT NOT NULL,
    first_day TEXT NOT NULL,
    last_day TEXT NOT NULL,
    data_json TEXT NOT NULL,
    finalised INTEGER NOT NULL DEFAULT 0,
    updated_ts REAL NOT NULL,
    PRIMARY KEY (period_type, period_key, mode)
);

-- Forward-only learner journal. Ordinary inserts and legacy rows do not enroll.
CREATE TABLE IF NOT EXISTS pending_cycle_learning (
    cycle_id INTEGER PRIMARY KEY REFERENCES cycles(id) ON DELETE CASCADE,
    observation_json TEXT NOT NULL
);

-- Exact starts removed by a forward merge remain replay receipts until its
-- canonical keeper expires. No inferred receipts for historical merges.
CREATE TABLE IF NOT EXISTS absorbed_cycle_starts (
    start_ts REAL PRIMARY KEY,
    keeper_cycle_id INTEGER NOT NULL REFERENCES cycles(id) ON DELETE CASCADE
);
CREATE INDEX IF NOT EXISTS idx_absorbed_cycle_keeper ON absorbed_cycle_starts(keeper_cycle_id);
