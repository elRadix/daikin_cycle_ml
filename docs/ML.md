# Machine Learning

What the integration scores, what it learns from your installation, and
how to read the results. Everything runs locally in Home Assistant.

## Contents

- [1. Overview](#1-overview)
- [2. Quality score](#2-quality-score)
- [3. Behaviour baseline and `ml_anomaly`](#3-behaviour-baseline-and-ml_anomaly)
- [4. Adaptive thresholds](#4-adaptive-thresholds)
- [5. Clusters](#5-clusters)
- [6. Energy anomaly](#6-energy-anomaly)
- [7. Schedule, restarts and relearning](#7-schedule-restarts-and-relearning)
- [8. Reading the results](#8-reading-the-results)
- [9. Limitations](#9-limitations)
- [10. Files and constants](#10-files-and-constants)
- [11. Forecast trim advice](#11-forecast-trim-advice)
- [12. Heat planner (ported from EMHASS)](#12-heat-planner-ported-from-emhass)

## 1. Overview

| Part | What it does | Learned? |
|---|---|---|
| Quality score | Scores every closed cycle 0-100 | No: a fixed formula with your thresholds |
| Behaviour baseline | Learns how your heat pump usually runs, per mode and outdoor band, and raises `ml_anomaly` | Yes, every cycle |
| Adaptive thresholds | Learns your short-run length, good pause and cycles per day | Yes (opt-in for use) |
| Clusters | Groups cycles per mode into normal, pendulum and long runs | Yes, weekly |
| Energy anomaly | Flags a day with unusually high electricity use per mode | Yes, daily |

Cycle detection, the pendulum alerts and the heating-curve advice are
rule based; the advice learns COP per outdoor band from your samples, not
from a model.

## 2. Quality score

Every closed cycle starts at 100. Each penalty grows with how far the cycle
is from good, up to its maximum; the score is 100 minus the sum, rounded,
0-100. `last_cycle` shows the points per reason in `quality_penalties`.

| Penalty | Max | Formula | Example |
|---|---|---|---|
| Short run | 30 | 30 × (good_run − run) / good_run | good_run 45 min: 40 min → 3.3, 10 min → 23.3 |
| Low ΔT outside new space-heating cycles | 20 | 20 × (good_ΔT − ΔT_max) / good_ΔT, ΔT = R1T (before the backup heater) − R4T | good_ΔT 5 K: 4 K → 4, 2.5 K → 10 |
| Short pause | 20 | 20 × (good_off − pause) / good_off | good_off 20 min: 15 min → 5, 2 min → 18 |
| Short-run ratio | 20 | 0 up to threshold / 2, linear to 20 at 1.5 × threshold | threshold 50 %: 25 % → 0, 50 % → 10, 75 % → 20 |
| Backup heater | 20 | 1 point per % of the run time; step 2 counts double | 8 of 300 min → 2.7, 30 of 300 min → 10 |
| Defrost | 10 | 1 point per % of the run time above 5 % | 6 of 300 min → 0, 30 of 300 min → 5 |

- The thresholds are the options `good_run_threshold_min`,
  `good_dt_threshold_k`, `good_off_threshold_min` and
  `short_cycle_ratio_threshold`.
- Missing data costs nothing. New space-heating cycles (score version 3)
  skip the low-ΔT deduction. Low output can explain a small temperature
  gap. The stored absolute peak cannot establish heat transfer direction,
  steady load or a hydraulic fault. Other modes keep the existing rule.
  The reference is a scoring setting, separate from equipment limits.
- Existing cycles and untagged reports keep the previous rules (version 2).
  An upgrade does not rewrite their scores. For the daily card only, DCM also
  gives each older day under the current rule (`quality_now`,
  `quality_run_now`), by scoring its runs again without that deduction (#1574).
  Stored daily and period means retain
  their values. Mixed periods carry version 0. Reports omit quality deltas,
  verdicts and trends across different or mixed rules. Other metrics keep
  their own comparisons.
- The backup heater on a legionella run (tank at 60 °C or more) costs
  nothing when *No backup-heater penalty for legionella runs* is on.
- **Segments.** A heating ↔ hot-water switch, or the 48 h cap, closes one
  cycle and opens the next while the compressor keeps running. Those
  segments get no short-run or short-pause penalty and do not count as
  short runs.
- **Live score.** `quality_today` includes the run in progress; its live
  score does not judge length or ΔT, which can only grow.
- **Merged runs.** Two pieces of one run less than 2 min apart are merged
  into one row. The merged run is scored again on its full length, the
  pause before it is kept, and the counters of the absorbed piece are taken
  back.
- **Hybrid.** During a defrost the gas boiler heats and the compressor
  stops: the run goes on (the defrost hold). A stop of up to 20 min while
  the boiler heats is the boiler's turn, not a short pause.
- **Per day.** A day's quality is the average of the cycles that started
  that day. A day covered only by a run from an earlier day shows that
  run's score (`quality_run`), outside the average.

## 3. Behaviour baseline and `ml_anomaly`

The baseline learns how your heat pump behaves, so a cycle unlike its
usual cycles at that outdoor temperature stands out.

- **Dimensions:** run length (log minutes), ΔT average, compressor speed,
  COP, leaving water temperature and heat output. Outdoor temperature,
  backup heater, defrost, ΔT max and maximum speed are context, not scored:
  weather is not a fault.
- **Groups:** per mode, and per 4 K outdoor band once a band has 25
  cycles (the mode's statistics until then). A dimension is scored after 25
  samples.
- **Learning:** a moving mean and spread with an unbiased warm-up
  (`alpha = max(0.02, 1/n)`, about 50 cycles of memory), a minimum spread
  per dimension so a stable heat pump does not alert on a tiny change
  (run length 15 %, ΔT 0.4 K, speed 3 rps, COP 0.15, water 0.8 K, heat
  0.3 kW), and outliers clipped at 3 σ instead of ignored, so a new normal
  is learned.
- **Not scored:** transients, boiler co-fire cycles; short runs and split
  segments drop their run length.
- **Alert:** z ≥ 4 on two consecutive cycles of the mode, or z ≥ 6 once.
  During space heating, a positive average ΔT below its learned mean is
  excluded before choosing the largest deviation and counting consecutive
  cycles. The baseline continues to learn it. A higher ΔT, an outlying COP
  or a change in another eligible dimension can still trigger the alert.
  The alert names the dimension that stood out (`top_dim_name`) and the
  group.

The 12-value feature vector of every cycle is still stored (`features`
table, diagnostics) for analysis and the clusters.

Design and the winter simulation behind it:
[design/ml-winter-simulation.md](design/ml-winter-simulation.md).

## 4. Adaptive thresholds

Learned per mode from your history (up to 1,500 runs and 90 days):

| Value | Learned as | Range |
|---|---|---|
| Short run | 5th percentile of run lengths | 2-240 min |
| Good pause | median pause before a run | 0-240 min |
| Cycles per day | median of daily counts | 1-100 |

They are always learned and shown in `learned_thresholds`; they are
**used** only when `adaptive_thresholds_enabled` is on (Configure → Quality
& ML), after `adaptive_min_samples` runs (default 20). The short-run value
in use never drops below half of the configured one. The pause is measured
from the end of the previous run to the start of this one.

## 5. Clusters

One k-means model per mode (k = 3), trained on the last 28 days of
behaviour values without transients or co-fire, standardised with the
mean and spread stored in the model. Labels are absolute: a centre below
the short-run threshold is `pendulum`, above 180 min `long_cycle`, else
`normal`. Here `pendulum` is a short-duration cluster label, not evidence
of repeated pendulum behaviour. A mode needs 12 cycles; a dimension measured
in fewer than half of the runs is left out. The solver still requests three
clusters, but a centroid with no members under its published scale is not
exposed or used for assignment. A mode keeps its reserved range of IDs
across retrains, even if a training window does not produce a model for
that mode. Legacy v2 ranges are kept when retraining; ambiguous stored
ranges block the retrain rather than reinterpreting historical IDs.

`kmeans_retrain_stale` fires when a retrain is overdue or keeps failing;
its message says why (too few cycles, one mode only, ...).

## 6. Energy anomaly

Per mode, yesterday's electricity is compared with the baseline of earlier
days (Welford mean and spread). `energy_daily_anomaly` fires when a full
day is more than 2 σ **and** more than 2 kWh above the mean, after at
least 7 days of data. Today's running total is shown for context but
never fires. The baseline is not corrected for weather: a cold snap can
fire it.

## 7. Schedule, restarts and relearning

| What | When |
|---|---|
| Quality score, baseline, adaptive values | Every closed cycle |
| Clusters | Sunday 04:00 (local time), or `recompute_kmeans` |
| Energy baseline | Once a day after midnight |
| Database maintenance | Daily 03:00 |
| Full relearn from stored cycles | `recompute_baseline`, and once after an ML version change |

All models are stored in the database and restored on start; the run in
progress is restored as well, so a restart does not lose it. After the
ML v2 update the integration replayed every stored cycle once (marker
`data_migration_ml_v2_completed`).

An explicit `recompute_baseline` window is used for baseline, adaptive run
samples, and cluster training. If the window has no usable data, current
models stay in place. Historical cluster IDs can be updated outside that
window without using those older cycles for training. A failed cluster
update leaves the saved model and IDs together at their prior generation.

Cycle records now retain whether their duration came from a split, cap, or
continuation. Relearning skips those durations while still using eligible
measurements from the same cycle. Older records lack that information and
keep their previous treatment.

## 8. Reading the results

**`ml_anomaly`:** read `top_dim_name` and the group in the alert. A low
COP or heat output with normal run length points at the heat pump (flow,
filter, refrigerant); a run length far from usual at that outdoor
temperature points at control (thermostat, curve, hysteresis). One alert
after a settings change is expected: the baseline adapts within about 50
cycles.

**Clusters:** a growing `pendulum` cluster means more short runs at the
same conditions. Few cycles in a mode give unstable clusters.

**Learned thresholds:** compare them with your options. A learned short
run far below the configured one means many short runs are normal for
your system; enabling adaptive thresholds makes the alerts relative.

**Too sensitive or too quiet:** switch `ml_anomaly` off under Configure →
Notifications, or relearn with `recompute_baseline` after a big change
(new heat pump settings, new radiators). Resetting the ML state: see
[Database](DATABASE.md).

## 9. Limitations

- A statistical signal, not a diagnosis: it says a cycle is unusual, not
  why.
- No supervised learning: `label_cycle` stores labels that are not used
  for training.
- No learning across installations; every heat pump starts from scratch.
- No time-of-day model.
- The energy baseline is not weather-normalised.
- Clusters are unstable below a few dozen cycles per mode.
- Cycles in mode `unknown` are not scored.

## 10. Files and constants

| File | Contents |
|---|---|
| `ml/behaviour_baseline.py` | Behaviour baseline (`BEHAVIOUR_DIMS`, `STD_FLOOR`, `READY_SAMPLES` 25, `BAND_K` 4, `PERSIST_Z` 4, `SINGLE_Z` 6) |
| `ml/adaptive_thresholds.py` | Adaptive thresholds (`SHORT_RUN_PCT` 5, `MAX_SAMPLES_PER_MODE` 1500, `MAX_DAYS` 90) |
| `ml/kmeans_v2.py` | Clusters (`DEFAULT_K` 3, `MIN_CYCLES_PER_MODE` 12, `LONG_CYCLE_MIN` 180) |
| `ml/features.py` | The stored 12-value feature vector |
| `engine/quality_scorer.py` | Quality score |
| `docs/cycle-thresholds.json` | All cycle, pendulum and quality defaults |

## 11. Forecast trim advice

Opt-in ([#596](https://github.com/elRadix/daikin_cycle_ml/issues/596)):
Configure → Home profile → `lwt_trim_forecast` = *Advise*, or **Turn on
(advice only)** on the Efficiency card's Control tab. The sensor
`recommended_lwt_trim` says how many kelvin the leaving water should change
from now (0 = keep it). *Advise* (shadow mode): nothing follows it, the trim keeps its room
rule and every trim step is logged next to the advice, so the data shows
whether following the forecast would help. *Follow* (**Let the trim follow
it**): in v2, separately authorised native Comfort Trim can step the way the advice points, 1 K
per cooldown within its limits, never against a room that is off its
target by more than the deadband, and uses its room rule while the advice
is unknown; every step reports its `source` (`advice` or `room`).

Every 5 minutes:

1. **Window**: the hours the emitters need to answer: radiators and fan
   coils 1 h, mixed 3 h, underfloor the screed thickness in cm as hours
   (3-12 h), otherwise 2 h.
2. **Demand** from the measured heat-loss fit: `UA × (target − outdoor) −
   gains − solar × sun`. Now: the outdoor temperature only (the
   controller's curve never sees the sun). Ahead: the forecast mean over
   the window and the sun's height for every 15 minutes of it, times the
   forecast cloud factor. The forecast is a grid-cell value and often 1-2 K
   off the sensor at the wall: every hour is shifted by the difference
   sensor − forecast for the current moment (smoothed over an hour, not
   used above 6 K), so only the forecast's change counts. Without an
   outdoor reading the forecast for this hour is "now" (no shift). The day
   forecast and the turnover look-ahead read the same aligned forecast;
   diagnostics `lwt_trim_forecast.forecast_alignment` show the shift and
   the first hours as given and aligned.
3. **Anticipation**: `(LWT − target) × ((demand ahead / demand now)^(1/n) −
   1)`, with `n` the emitter exponent (floor 1.1, radiators 1.3, fan coils
   1.0, mixed 1.2) and `LWT` the water setpoint now.
4. **Room**: 2 K per K the room is off its target (no correction within
   0.2 K, at most 2 K). Comfort wins: when the room is more than 0.3 K off
   the other way, the forecast part is dropped.
5. **Advice**: rounded to whole kelvin, within ±3 K, at most 1 K per 30
   minutes, and only when the raw value is 0.75 K or more from the current
   advice.

Unknown (with `reason_unknown`) until the heat loss is published, a weather
forecast younger than 3 h covers 75 % of the window, the heating-curve
advice is past its learning phase and the source is live; the first value
needs two good evaluations in a row. Cooling gives unknown at once; hot
water and defrost keep the last value for 45 minutes, any other gap for
30 minutes.

The shadow log (control store, 14 days): per comfort-trim step the old and
new offset, the advice at that moment and the room error. The control
sensor (`shadow`) and the diagnostics (`lwt_trim_forecast.shadow_7d`) count
over 7 days the steps that went the way the advice pointed (`agree`), the
other way or while it said 0 (`disagree`) or had no advice, with the mean room error of each group,
and `followed`: the steps that came from the advice in follow mode.

**Forecast turnover** (PR 3): the blueprints' `automation` attributes
carry `mild_ahead`, true when the lowest forecast temperature over the
floor's window (at least 3 h) stays above the learned turnover point
(unknown without a fresh forecast covering 75 % of it, or a learned
turnover). The turnover guard (1.2.0, opt-in) holds back on it before the
mild hours and keeps holding until it turns false.

| File | Contents |
|---|---|
| `engine/lwt_trim_forecast.py` | Window, solar height, demand, gating, hysteresis (`EVAL_S` 300, `GRACE_S` 1800, `HOLD_S` 2700, `MIN_CHANGE_S` 1800, `VALUE_HYST_K` 0.75, `ROOM_GAIN` 2) |
| `engine/control_tracker.py` | Shadow log (`record_shadow`, `shadow_summary`) |

## 12. Heat planner (ported from EMHASS)

[#646](https://github.com/elRadix/daikin_cycle_ml/issues/646),
[#657](https://github.com/elRadix/daikin_cycle_ml/issues/657). The planner
that later steps of the roadmap use for pre-heating the house and timing
hot water is ported from **[EMHASS](https://github.com/davidusb-geek/emhass)**
by David Hernandez Torres, MIT-licensed (commit `c884b7a`; the notice is in
`LICENSES/EMHASS-MIT.txt` and in the header of each ported file). Pure
Python, no new dependency.

**`engine/heat_dp.py`**, from EMHASS `thermal_dp.py`: dynamic programming
over the store temperature (a tank, or the house). Backward induction
evaluates the real COP at every state, at the temperature the step heats
to, and returns the cheapest trajectory and heat-pump / backup dispatch
against a price per step. At most 200 states. Kept: the resistive floor
(COP 1) for a vanishing lift, free gains as negative demand, the rated
thermal ceiling, the soft comfort target, the heat pump's maximum supply
temperature. Added: the COP at the heating-curve supply (house zone), our
measured COP per band through `cop_fn` (Carnot when it has none), a priced
minimum per step (legionella window, comfort floor) and a start below the
minimum planned as a recovery (EMHASS's priced floors, penalty 1000 per K
per step), a backup price per step. Not ported: the coupled second store,
cool mode, the MILP optimizer.

**Today's house plan** (`engine/day_plan.house_plan`, #652 / #643): the
DP above over the hours left today, the room between `plan_coast_k`
below and `plan_preheat_k` above the setpoint (defaults 0.5 °C and 1 °C;
Configure → Energy or the Planner card's Settings tab, #672), against
holding it flat. Each hour costs
price / COP per kWh of heat, with the COP from the forecast's measured
bands by outdoor temperature (#547; Carnot when there are none). An hour
with spare solar (the solar plan, #641) is priced at the export price for
the share it covers, so the sun beats a cheap grid hour. The heat pump is
capped under the capacity limit (option, or the month's P1 peak; at least
2.5 kW, minus 0.5 kW for the house). It re-plans every 15 minutes from the
measured room temperature. Replayed on prod-1's real days (tests/
test_643_planner.py): always feasible at 3 and 2 kW, inside the band,
never dearer than flat, pre-heat hours lower in price / COP than coast
hours.

**`engine/heat_model.py`**: the Carnot COP and the COP of charging a tank
(+5 K approach); the tank step `dT = (heat − draw − loss) / C` with
`C = litres × 4.186 / 3600`; draws laid on the plan by local clock time
(a DST day keeps the 07:00 shower at 07:00); the heat-arrival delay
`Q[t+1] = Q[t] + dt/tau × (heat[t] − Q[t])`; the house zone with loss
`UA × (T − T_out)`, sun `area × g × GHI` and heat capacity `tau × (UA − gains / (T − T_out))`.
`house_params` builds the house from our measured heat loss (#495) and the
whole-house storage learned from night cooling (#655); `tank_params` the
tank from its volume, standing loss and the heat pump's learned maximum
(#651).

**Tests**: EMHASS's own solver tests for one store, and the two cookbook
examples. Pre-heat the house (18 kWh/K, 0.25 kW/K, 2 °C, band 19.5 to
21.5 °C): the house is lifted to 20.5 °C, held with about 1150 W, banked to
21.5 °C on the cheap steps 8 to 15 and pre-heated before the price peak of
steps 34 to 41, through which it coasts. Hot water with a booster and a
legionella window: the heat pump lifts the tank to its 53 °C limit, the
element covers 53 to 60 °C in two steps, the heat pump stays off above
53 °C. Known limit (as in EMHASS): a coast that ends between two grid
points is rounded up with paid heat of at most one grid cell per step.


## Defrost and reversal learning (beta, #1523)

DCM reuses its native observation/learning path. It does not add a separate
sample loop, require extra physical sensors, or create more Home Assistant
entities. The existing Daily Summary and Efficiency Today cards disclose the
learning history and evidence; Planner shows optional timing review only.

| Already available evidence | What it can support |
| --- | --- |
| ESPAltherma 1.x / 2.x defrost and compressor state | Observed event and qualified running exposure; mixed monolithic/individual sources must match the configured source identity. |
| ESPAltherma oil operation flag, when available | Reported oil operation; an OFF flag does not exclude internal oil management. |
| P1/P2 qualified defrost phase and compressor evidence | Observed reversal; shifted or short phase pulses and gaps are not additional independently proven events. An isolated phase receipt is shown separately, and does not become a negative heating example. Param15 discovery has a separate MQTT subdevice from Mode; it is available only when matching firmware discovery topic/ID, source, broker configuration and actual device-registry identifiers prove the relationship. Renamed or shortened entity slugs are not evidence of ownership. |
| Verified outdoor-coil temperature and ambient temperature | Frost evidence; an indoor, water or liquid-refrigerant thermistor is not a substitute. Warm ambient air alone cannot exclude ice on the outdoor coil. |
| Existing qualified humidity/weather evidence, when available | Stronger weather evidence for icing. Humidity is not required for every installation, and a temperature-only model must validate independently. |
| Existing coherent electrical and thermal measurements | Event electricity, heat removed and subsequent recovery. Unmeasured components remain unknown; these are not estimated savings. |

The electricity of an event uses a meter report within one minute of the heat
pump's report. Humidity may be up to one hour old, because a weather service
reports about every half hour. The running time goes on over one lost reading
of at most three and a half minutes, if the heat pump ran in the same mode
without a reversal before and after it. A longer loss or a restart ends it.

Periodic reversal, probable icing, explicit oil operation, mixed and unknown
cause are shown separately. Periodicity is not proof of oil return. The
learned interval is accumulated compressor-running time, not elapsed calendar
time, and is specific to the installation. Learning and held-out validation
must succeed before a numeric prediction is useful; gaps, stale evidence,
unsupported sources or disagreement can withhold it. The icing probability
refers to a comparable qualified 30-minute heating exposure, not a guarantee
of frost or an hourly countdown. The model learns from qualified observations,
not unobserved periods counted as zero events.

The Planner may draw attention to a preheat or hot-water proposal that may
coincide with an interruption. Periodic overlap review considers the earliest
possible instant under continuous compressor operation; a later interruption
remains possible, particularly after an idle period. No identified overlap in
available evidence is not an all-clear. This is display-only, and does not change the
plan, actuation requests, confidence gates or control authority. Existing
Daikin defrost, oil management and all built-in equipment safety protections
remain in charge. A physical benefit cannot be asserted without measured
field validation. The historical event ledger is bounded; its observations are
not the lifetime or daily count. Existing daily event counts and COP authority
retain their meaning. Energy and recovery figures are shown only for measured
components, with coverage counts.
