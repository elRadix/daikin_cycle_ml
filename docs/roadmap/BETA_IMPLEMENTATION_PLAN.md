# Beta implementation plan: roadmap #653

**Historical design / release snapshot.** Retained for context; it is not the current v2 user guide or a statement of current readiness. See [current documentation](../BETA.md).

Branch `beta` started from `origin/main` at `e94de47` (v1.40.2).
The public pre-release `v2.0.0-beta.1` is the frozen snapshot at
`3b2beb6`. It was followed by
[`v2.0.0-beta.2`](https://github.com/elRadix/daikin_cycle_ml/releases/tag/v2.0.0-beta.2),
tagged at `ab5f2bb` and published on 2026-12-14. It includes the 29 audit
fixes in #793 and #794, the Smart Hot Water comfort preview in #796, and
the v1.40.4 stable fixes. The public pre-release
[beta.3](https://github.com/elRadix/daikin_cycle_ml/releases/tag/v2.0.0-beta.3)
was published with its own release checklist. The [beta.4 release](https://github.com/elRadix/daikin_cycle_ml/releases/tag/v2.0.0-beta.4)
was tracked in #1001. The opt-in prerelease,
[beta.5](https://github.com/elRadix/daikin_cycle_ml/releases/tag/v2.0.0-beta.5),
was tracked in #1261. It includes the stable code through #1212 and keeps
automatic evidence collection and the existing safety gates.
[Beta.6](https://github.com/elRadix/daikin_cycle_ml/releases/tag/v2.0.0-beta.6)
restores hourly energy readings (#1263, #1264). Release checklist #1265
tracks verification and publication.
[Beta.7](https://github.com/elRadix/daikin_cycle_ml/releases/tag/v2.0.0-beta.7)
restores historical readings and explains sensor gaps (#1267, #1269).
Nine automated reporting checks (#1271) cover upgrades and restarts.
Release checklist #1273 tracks the prerelease.
[Beta.8](https://github.com/elRadix/daikin_cycle_ml/releases/tag/v2.0.0-beta.8)
corrects solar reports, heat planning, COP evaluation and expired readiness
indicators (#1277, #1293). It also delays outage alerts for briefly missing
ESPAltherma sensors (#1283). All nine native control checks remain in place.
Physical equipment still requires separate acceptance. The stable
release remains [v1.41.1](https://github.com/elRadix/daikin_cycle_ml/releases/tag/v1.41.1).

Status keys: **todo**, **wip**, **done** (commit SHA), **blocked-hw** (needs
real equipment or an external system), and **blocked-data** (needs recorded
evidence). Mark an implementation done independently of field validation.

Notes found while reading:

- `docs/CONTROL.md` does not exist. Control is documented in
  `docs/BLUEPRINTS.md` (Control tab, report_action, arbitration). New
  control sections go there.
- #653 M1 also lists #642 PR1 (read schedules) and #644 PR1 (gas and
  boiler measurement). They are in this plan, in M1, as the roadmap says.
- #641 PR1 (energy setup) moved to #658.

## 1. Issue inventory

| Issue | Title (short) | Milestone | State |
|---|---|---|---|
| #653 | Roadmap: planning and control programme | epic | open |
| #1006 | Planner & Control: blueprint inventory, settings and updates | post-beta.4 | Selected design A; navigation and read-only review first. Guarded batch writes and direct settings saves remain open. |
| #1007 | Shared native-card design: Efficiency first | post-beta.4 | Six Efficiency tabs aligned. Time navigation and point inspection are tracked separately in #1008; other card migrations remain open. |
| #1008 | Efficiency Live time navigation and recorded values | post-beta.4 | Keep all five supported Live plots synchronized. Inspect recorded samples and hourly buckets without inventing timestamps; Curve retains its point details. No equipment changes. |
| #1012 | Consistent headers and footers across six native cards | post-beta.4 | Move setup and diagnostics behind Settings; move Efficiency advice status to the footer. Keep data, graph behavior and existing settings. |
| #646 | Shared control foundations: fail-safe, budget, priority, backtest, readiness, heat model | M0 | open |
| #397 | Altherma model coverage and installation metadata | post-beta.2 | backport done on beta (`035a08d`), unreleased; field checks remain open |
| #802 | Room Start/Stop can send redundant Heat at shutdown | M7.5 follow-up | done on beta (`ddc5f0a`), unreleased |
| #645 | Advice first for every blueprint | M0 | open |
| #659 | Damped LWT trim: adaptive cooldown, stop hunting | M0 | open |
| #658 | Energy setup auto-detect | M1 | open |
| #651 | Learned hot-water demand (tank) | M1 | open |
| #642 | Smart hot water: best reheat slot from the user's schedule | M1 | open |
| #795 | Smart Hot Water comfort forecast and Planner tab redesign | M4 follow-up | open; advice-only preview shipped in beta.2 (`ceade3b`); field validation blocked-data |
| #644 | Hybrid price switch | M1 (PR1), M7 | open |
| #641 | Solar boost | M1 (PR1 moved to #658), M5 | open |
| #660 | Two-point heating curve advice | M1 | open |
| #639 | Savings and performance report | M2 | open |
| #652 | Planner card + savings ledger | M2 | open |
| #655 | Thermal mass: floor area, whole house, delay | M2 | open |
| #657 | Native calculations ported from EMHASS | M2 | open |
| #643 | Cheap hours | M6 | open |
| #656 | EMHASS bridge (optional) | M8 | Single heat pump discovery, reviewed day-ahead and MPC inputs, UI setup, automatic meter history, Planner charts, runtime sync, plan capture, meter comparison and separate study results implemented. Field validation pending #877 |
| #631 | Turnover point: datasheet fallback | anytime | open |
| #632 | Building card heat-loss help | anytime | open |

## 2. Dependency graph

Arrows point from a prerequisite to what needs it.

    #646 §1 fail-safe ──> #645 PR1 advice ──> #646 §2 budget ──> #646 §3 priority
          │                    │
          │                    ├──> #645 PR2..PR4 (cards, modes, notifications)
          │                    └──> #639 (missed gain, advice score)
          ├──> #659 trim (uses held values, hunting state)
          └──> every writing blueprint (#641 #642 #643 #644 #651 ph4)

    #658 energy setup ──> #641 #643 #644 #652 (prices, PV, gas)
    #651 ph1 tank ──> #651 ph2 profile ──> #651 ph3 advice ──> #642 PR2 blueprint
    #655 thermal mass ──> #657 heat_model house zone ──> #657 heat_dp planner
    #651 ph1 + #657 tank model ──> heat_dp on the tank (M4)
    #639 PR1 frozen reference ──> #652 ph1 control_savings ──> #652 ph2 card
    #657 planner ──> #641 PR3, #643 PR3, #644 PR2..4, #642 PR2
    #651 ph2 + #655 ──> #656 EMHASS export

Blocked-by links from #653: #645 <- #646; #639 <- #646;
#652 <- #645 #639 #658; #642 <- #645 #651 #657; #641 <- #645 #646 #657 #658;
#643 <- #641 #657 #658; #644 <- #641 #643 #657 #658; #656 <- #651 #655.

## 3. Milestone table

### M0 Foundations: safety and contract

| # | Checklist item | Deliverable | Files | Tests | Docs | Commit | Note |
|---|---|---|---|---|---|---|---|
| 1 | #646 §1 | Held-values registry; restore on disable, uninstall, shutdown, `source_stale`, max boost time; `release_control` service; held values on the control sensor | `engine/control_tracker.py` (or `engine/control_hold.py`), `control.py`, `services.yaml`, `strings.json`, translations | engine unit tests; HA tests for each restore trigger; service test | BLUEPRINTS.md fail-safe section, CHANGELOG | done (see log) | real Onecta cloud write on release: blocked-hw (verify the restore call is accepted by Onecta). Control tab list + release-all button: with #645 PR2 (M3 card step, may trail one milestone) |
| 2 | #645 PR1 | `report_action` kind `advice` (action, best_time, why, expected_saving / lost, confidence, comfort, expires); open advice + outcome + why-no-advice; generalised shadow scoring; `advice` + `advice_score` on the control sensor; diagnostics | `engine/advice.py`, `engine/control_tracker.py`, `control.py`, `services.yaml`, translations | engine tests; service schema test; sensor attribute test | BLUEPRINTS.md advice contract | done (see log) | energy outcome functions arrive with the planners (M4-M7); until then those roles are `unscored` |
| 3 | #646 §2 + §3 | Write budget per backend (reserve, shares, budget-to-advice); global priority order; loser gets a "held back by" advice line | `engine/control_budget.py`, `engine/control_tracker.py`, `control.py` | engine tests with conflicting blueprints; budget exhaustion test | BLUEPRINTS.md | done (see log) | Onecta daily limit 200 confirmed (Onecta dc31c53 + a live account: 20 / min, 200 / day); blueprints get 40, capped by the account's live count (`ratelimitremainingday`, keep 20). ESPAltherma budget removed: its firmware (beta f1fbfca, `include/control.h`) writes the unit's memory at most every 5 min, never in RAM-only mode |
| 3a | #659 | Adaptive cooldown from house response, no early reversal, hold after DHW / defrost, reversal damping, `room_target_mismatch`; trim blueprint bump | `engine/trim_response.py`, `control.py`, trim blueprint YAML, `engine/blueprint_tuning.py` | replay test of the prod-1 step / room series (old >= 4 reversals, new <= 1) | BLUEPRINTS.md, blueprint README + CHANGELOG | done (see log) | replay: old 4+ reversals, new 0 over 48 h, range ±3 -> -2..+2, lag fit 5.0 h. Configure-step note for `room_target_mismatch` moves to the M3 card / Configure work (the sensor attribute is there). Blueprint descriptions are English only (YAML); NL/FR live in the docs. blocked-hw: confirm the measured lag on prod-1 after a week of steps |

### M1 Measure: read-only inputs

| # | Checklist item | Deliverable | Files | Tests | Docs | Commit | Note |
|---|---|---|---|---|---|---|---|
| 4 | #658 | Energy dashboard reader, price adapters, battery SOC, P1 peak, weather, tank volume from model code; Configure Energy step; diagnostics | `engine/energy_detect.py`, `energy_setup.py`, `config_flow` step, translations | fixture setups: none / solar / solar+battery+dynamic / hybrid gas | CONFIGURATION.md Energy | done (see log) | fixtures follow HA's Energy TypedDicts and the providers' documented price lists, not real installs: blocked-hw (real Energy prefs + price sensors from users to ingest; Nord Pool core integration has no price-list attribute, only a service: TE VERIFIEREN). Setup card section + re-scan button: with the M3 card step |
| 5 | #651 ph1 | Tank sample series, draw detection, standby loss kW, HP max tank temp without BSH, recorder backfill, `dhw_usage` sensor | `engine/dhw_tank.py`, `storage/dhw_samples.py` (v36), `dhw_usage.py`, `sensor.py` | migration on the prod-1 DB; draw detection replay | ENTITIES.md, DATABASE.md, DIAGNOSTICS.md | done | R5T lag per tank type: blocked-hw for calibration |
| 6 | #642 PR1 | Onecta schedule reader, DHW pattern from own runs, slot scoring | `engine/dhw_schedule.py`, `dhw_usage.py` (`schedule` attribute) | parser, pattern, COP model, judge, Onecta service mock | ENTITIES.md, DIAGNOSTICS.md | done | Format confirmed on a real Onecta install (2026-12-12): `schedules` -> mode -> schedule id, no current schedule, values wrapped with `requiresReboot`; the parser read nothing before the fix (replay test `REAL`). Legionella check from the #642 PR1 checklist added in M4 (missed in M1): last tank sample at 60 °C+, overdue after 8 days; field settings 2-00..2-04 meaning per Daikin installer manual TE VERIFIEREN on a P1/P2 install |
| 6a | #646 §6 / #653 | Read the selected Onecta heating-zone schedule and veto conflicting heating windows | `onecta_heating.py`, `engine/heating_schedule.py`, plan builder and blueprint signals | service replay, wrong-zone isolation, DST, sensor and mobile card | [Planner setup](../../dashboard/cards/daikin-planner-card/README.md#onecta-room-schedules) | beta | Numeric room targets for the configured thermostat. No write permission or physical validation inferred. |
| 7 | #644 PR1 | Gas meter detection, gas kWh per boiler run, learned boiler efficiency | `engine/boiler_gas.py`, `boiler_meter.py`, sensor `boiler_gas_efficiency`, option `gas_calorific_kwh_m3` | engine (DSMR 5 min, hourly meter, no meter), hybrid replay through the coordinator | ENTITIES.md, CONFIGURATION.md, DIAGNOSTICS.md | done | real hybrid gas data: blocked-hw |
| 7a | #660 | Two-point curve advice `curve_2pt` | `engine/curve_2pt.py`, `curve_advice.py`, `heating_curve_advice.curve_2pt` | prod-1 DB replay: 38 / 25 (fan coils, ±1), radiators flatter | ENTITIES.md, DIAGNOSTICS.md | done | Card and the one-per-change notification: done in 15c (g) (bd13040). Anchors from P1/P2 [1-00]/[1-01] wired (bd13040); a real P1/P2 install to confirm the field values: blocked-hw. Verified low-load tracking across complete days corrects the advice; trim evidence is reported separately (#811). Real P1/P2 and split-feed confirmation remain open |

### M2 Ledger and heat model

| # | Checklist item | Deliverable | Files | Tests | Docs | Commit | Note |
|---|---|---|---|---|---|---|---|
| 8 | #639 PR1 + PR2 | `engine/savings.py`, frozen baseline, `reset_savings_baseline`, savings sensor, diagnostics | engine, `savings_tracker.py`, sensor | engine + prod-1 replay (no measurable difference) | REPORTS.md §9, ENTITIES, DATABASE, DIAGNOSTICS | done | Headline = efficiency on delivered heat (the linear fit was 15 % off in-sample on prod-1); heat demand reported apart. Cards: M3 |
| 9 | #652 ph1 | `control_savings` table, daily rollup, savings per controller | `engine/control_savings.py`, `storage/control_savings_store.py`, `control_ledger.py` | v37 on the prod-1 DB, modelled / measured / shared rows, price fixed + entity | DATABASE §2.11, ENTITIES | done | Trim saving modelled (Carnot ratio), not measured against an untrimmed day: TE VERIFIEREN on a home running the trim. Turnover guard / start-stop / curve sync share the day's #639 saving by time share |
| 10 | #646 §9 | Long-term statistics sensors | `engine/energy_totals.py`, `energy_statistics.py`, sensor.py | savings / cost / green totals on the prod-1 replay, recorder statistics stub, add-once | ENTITIES, DATABASE, REPORTS §9.5 | done | Green kWh is an upper bound (heat pump gets first claim on self-used solar): TE VERIFIEREN against a home battery / other big loads |
| 11 | #646 §4 + §5 | Backtest (dry run), readiness checklist | `engine/backtest.py`, `engine/readiness.py`, `backtest_runner.py`, `control` attributes | engine tests + prod-1 replay (trim: 1 K step moves the room ~1.8 K, alternates; guard 0.6 %; start / stop 5.5 %) | BLUEPRINTS.md "Ready and backtest", ENTITIES | done | Room response is steady state (no floor delay): TE VERIFIEREN against a home running the trim. `act_allowed` gate is in the engine; enforced in 15c (d) (`act_gate`). Card display: 15c (c) (d) |
| 11a | #655 | Floor heating area, cool-down learner, heat-arrival delay | `engine/thermal_battery.py`, `engine/cooldown.py` | replay on room history | BUILDING.md | partial | Floor area and cool-down learner done. Internal synthetic delay replay and 9 m² UA regression merged (#809). Automatic learning and the native Planner advice preview merged (#816, #817). Recorded-home verification remains open in #814; blueprint shadow follow-up is #818. |
| 11b | #646 + #657 | `engine/heat_model.py`, `engine/heat_dp.py` (EMHASS port, MIT notice), `LICENSES/EMHASS-MIT.txt` | engine | EMHASS solver tests (one store) + both cookbook examples (pre-heat house, DHW + booster + legionella) | ML.md §12, README credit, LICENSES/EMHASS-MIT.txt | done | engine only; coupled store and cool mode not ported; one-cell rounding wart as in EMHASS |

### M3 to M8

| # | Items | Status | Note |
|---|---|---|---|
| 12 | #652 ph2 (+ ph4 timeline) Planner card | done | native Planner card with today's timeline and plan sensor; Setup button like the other cards; Setup tab shows and links the energy inputs (prices, solar forecast, tank, weather). R402: Node EN/NL/FR/IT + Chromium |
| 13 | #645 PR2 advice list | done | Control tab Advice list, Dismiss (`dismiss_advice`), week score; Efficiency card 1.18.0 |
| 14 | #639 PR3 cards | done | Reports Savings tab (Reports 1.7.0), savings badge in the Setup bar of all six native cards (month or season, medium/high confidence only), gain per blueprint in the Efficiency Control tab (after 48 h), Daily summary Today line; prod-1 replay + measured case, EN/NL/FR/IT, Chromium light/dark. Follow-up: the card-state fixture generator (test_427 dump) hangs past 15 min on beta, so card_states_427.json still lacks the savings sensor (the efficiency test exempts that role) |
| 15a | #645 PR3 modes | done | *Mode* input Act / Advise only on the four automation blueprints (trim 1.7.0, start / stop 1.3.0, turnover guard 1.5.0, learning guard 1.2.0); curve sync 1.3.0 *Propose only* (old → new points first). Default stays **Act**: a blueprint input default also applies to existing automations, so locked decision 4 (existing automations keep their behaviour) wins over decision 1 (new automations start in Advise); new users pick Advise when creating. The 14-day Advise / readiness gate before Act (gate checklist) is not enforced yet |
| 15b | #645 PR4 notifications | done | Ask mode (trim 1.8.0, start / stop 1.4.0, guard 1.6.0, learning guard 1.3.0): one notification per advice with Apply / Dismiss mobile-app actions (notify entities get text, no target: persistent), Apply in the card (1.19.0, `approve_advice`), the automation runs at once and the blueprint applies exactly the approved step; opt-in daily digest at 18:00; quiet hours respected. blocked-hw: a real phone tap on the mobile-app action |
| 15c | M0-M2 carry-overs (card steps deferred to M3), in this order | done | (a) #646 §1 held values list + **Release all** in the Control tab (done, Efficiency 1.21.0, `dcm-efficiency-safety.js`); (b) #646 §2 §3 budget and *held back by* in the Control tab (done, Efficiency 1.21.0); (c) #646 §4 §5 readiness + backtest per blueprint in the Control tab (done, Efficiency 1.21.0); (d) gate: **Act only after** readiness complete, backtest shown and 14 days in Advise with a shadow score (done: `readiness.gates`, `control.act_gate`, blueprints trim 1.9.0 / guard 1.7.0 / room 1.5.0 run Act / Ask as Advise until allowed; learning guard not gated; Control tab line); (e) #659 `room_target_mismatch` note in Configure and the card (done: Configure -> Device placeholder `room_note`, Control tab warning); (f) #658 energy section with a re-scan button in the Setup tabs (done: Planner shows the inputs since 9241918; **Re-scan** = `get_card_setup` with `rescan: true`, on every card whose Setup links the Energy dashboard); (g) #660 two-point curve on the Efficiency card's Curve tab (current vs advised, daily points) + one notification per change (done: advised / unit curve, daily squares by room, values in large type with confidence; notification on the first confident advice, then a move >= 1 °C, max one a day; P1/P2 [1-00]/[1-01] anchors wired); (h) #639 / #646 §9 savings cards = item 14 (done, cf0f712) |
| 16-18 | #651 ph2 + ph3, #642 PR2, #652 ph3 Hot water tab | done | #651 ph2 done (330a644): weekly profile per weekday and 30-min slot, 8 weeks weighted 0.8 per week, away days, confidence per weekday (per slot: the chance `p`; no separate per-slot confidence), slotted at the draw onset. #651 ph3 done (f93ff1b): needed tank temperature per draw, setpoint from ESPAltherma `DHW setpoint` (v1 + v2) / Onecta water heater / highest reheat, saving kWh + EUR, late scheduled reheat named. Open from #651: away days from Onecta holiday mode (`isHolidayModeActive`) not read yet; the saving uses own hot-water COP and the import price, not the #639 frozen baseline. Real tank series to replay: blocked-hw (fixtures are the phase 1 synthetic day; the setpoint states are real). #642 PR2 done (69b068a): `smart_hot_water` blueprint 1.0.0 originally boost-only, plan in `engine/dhw_boost.py` (reheats of the next 24 h, forecast, own hot-water COP), live `automation.dhw_boost`; boost by capability: Onecta water heater `performance`, P1/P2 `switch.*_dhw_dhw_boost`, ESPAltherma v2 `number.espaltherma_hot_water_target` (+5 K, re-sent every 2 min: the firmware releases a held target after its set minutes) or powerful switch; guards tank near setpoint, defrost, quarter-hour demand limit; report_action start/release with restore + max_hold_h; control role `dhw`, act gate (readiness = DHW control + history, backtest = own hot-water COP model, advice scored on outdoor temperature slot vs reheat). Open: no replay of past days for the hot-water backtest (the COP model stands in); ESPAltherma hot-water target needs the DHW setpoint mode weather dependent (TE VERIFIEREN on a real unit); real boost writes: blocked-hw. #652 ph3 done (Planner card 1.2.0): Hot water tab when a tank reports, with every item of #652's table row (tank curve, draws, standing loss, weekly demand heat map, next reheat and its target: `boost_plan.next_reheat` + setpoint) plus the #651 ph3 setpoint advice, the #642 boost and the legionella check; Node EN/NL/FR/IT on the real #651/#642 pipeline (five weeks of tank samples, hot-water runs, forecast) + Chromium phone/desktop, light/dark. Current beta: `092a229` added the read-only Onecta schedule and seven days of blueprint changes; `2531883` added temporary schedule moves and restoration, with optional *Extra reheat* retained. Smart Hot Water 1.1.2 and Planner 2.0.4 at `1c7c533` include per-tank schedule isolation, DST, write/restoration guardrails, and learned tank-capacity checks. The #795 advice-only comfort forecast and redesign shipped with beta.2; no new automatic equipment writes. Second probe display for documented layouts: see item 23a. Open: native schedule and restoration on hardware, and field replay of real tank telemetry (blocked-hw) |
| 18a | #795 Hot Water reserve preview and Planner tab | done (ceade3b) | Advice-only reserve forecast, verified quiet-day coverage, measured temperature with independent estimated fill, draw/Now/reheat event rail, native schedule details and blueprint setup link; offline paired replay. Real tank and tariff evidence before any Act extension: blocked-data. |
| 19-21 | #641 PR2..PR5, #652 ph4 | done | PR2 done: green share from the hourly recorder statistics (HP, solar, grid import / export, battery in / out; backfill possible), modes proportional / hp_first (Configure -> Energy `solar_share`), sensor `solar`, day blocks in daily_stats + period rows. Deviation: hourly statistics instead of per-tick power (HA granularity, history rebuild). PR3 done: `engine/solar_plan.py` + `solar_planner.py` (forecast bias per local hour, scored out of sample and used only with positive skill = roadmap gate #657 item 8; base load per hour workday / weekend; battery charge power + capacity from SOC; ramp-up from run power samples; boost plan sized by heat per K x 1 K at this week's COP and the heat pump's headroom), `solar` sensor `plan` / `next_boost`, #652 ph4 rows `spare` + `solar_boost` (not yet in `next`: card in PR5). Battery target: done after the M5 gate (Configure -> Energy `battery_target_soc` + `battery_target_hour`: with an hour the battery fills as late as possible before it; `plan.battery_by`, `battery_short_kwh`). Not done: replay on real PV days (no PV install with diagnostics in the corpus: blocked-data, TE VERIFIEREN when a PV user sends diagnostics). PR4 done: `solar_boost.yaml` 1.0.0 (417 lines; hot-water boost / offset / room setpoint / notify by capability; guards comfort ceiling, min on / off, grid import for a window via a template trigger, capacity tariff fixed + month peak, battery first, defrost), `engine/solar_boost.py` (live decision, boost scoring with evening payback, size factor, advice outcome on exported solar), control role `solar_boost` + DEFER (turnover guard, trim, start / stop and Smart hot water wait during a boost), readiness + act gate + backtest check (forecast learning with a score), Efficiency card 1.21.1 (conflict table). Deviation: start time does not adapt from outcomes yet (only the size); start / stop is deferred, not asked to start the heating. Also fixed: `test_642_dhw_boost` failed in the local evening (time-of-day dependent), now pinned to local noon. PR5 part 1 done: the advice without a blueprint on the `solar` sensor (`missed`: yesterday's export a boost could have used, capped by the store at 1 K; yesterday computed live because it is final only after 2 days), the savings periods' `green` share of the same days (#639 link), `solar_boost` a planned action (can be `next`). PR5 part 2 done (cards): Reports 1.8.0 **Solar** tab (share straight / battery / grid, fed in + value, per day, best days, today's plan with spare + boost window, learning, mode, missed advice; Savings tab green line, #639), *☀ x % green this month* badge in the shared bar of all six native cards (Building 1.9.0, Daily summary 1.7.0, Efficiency 1.22.0, Performance 1.9.0, Planner 1.3.0), Planner `solar_boost` action + spare solar in the sun lane (#652 ph4), Efficiency *Add a blueprint* with Smart hot water + Solar boost and the missed note; Node EN/NL/FR/IT on production data (`test_641_solar_card.py`) + Chromium light / dark looked at. Deviation: Building Live flows (grid / battery lanes) not added: both building files are at the 500-line limit (needs a split first) and the PV -> heat pump flow with its grid share is already on the Live tab; follow-up. Card count pins bumped (R365): catalog 5 -> 7 in test_611 / test_617, `solar` optional role in test_efficiency_native_card / test_corpus_native_cards |
| 22 | #643 PR1..PR4 | done | PR1 done: price detection + parsing for 7 providers + generic lists was already in #658 (`engine/energy_detect.py`); added the tariff formula (Configure -> Energy `price_factor` x sensor + `price_adder`, in `control_ledger.price_source` / `tariff`, applied at every reader: day prices of ledger / savings / green share, the plan's price curve, the hot-water price now; never to a fixed tariff) and 15-min prices as the hour's time-weighted mean (`day_plan.step_mean`; before, the hour took its first quarter). Not done: fixtures from real provider installs (shapes from the providers' docs; blocked-data, TE VERIFIEREN with a user's diagnostics). Open question 1 (#643): plan per hour, quarters averaged. PR2 done: `engine/price_cost.py` + `price_cost_tracker.py` price every finished day hour by hour (heat pump meter's hourly statistics x the hour's price through the formula), counterfactual = the same kWh at the usual hourly shape of the 28 days before (days in `exclude` left out, for PR4's price_shift days), saving only with a price that changes during the day; model state `price_cost_v1` (400 days, 60-day backfill), week / month / year; `heat_cost_total` attribute `tariff` (unrecorded, R401), diagnostics `price_cost`; Planner card 1.4.0 cost lines on Today. Deviation: the counterfactual reuses the meter's own hourly shape instead of a separate baseline model. PR3 done: storage model + DP existed from #652 (`heat_dp` / `day_plan.house_plan`, re-plan every 15 min from the measured room); added price / COP with the measured space-heating COP bands of the forecast (#547) instead of Carnot, spare solar priced at the export price for the share it covers (locked decision 3), the capacity tariff as a hard cap (`capacity_limit_kw` option or the P1 month peak, floor 2.5 kW, minus 0.5 kW base; locked decision 2), plan sensor `house.cop` / `cap` / `hp_max_kw` / `solar_hours`; replay on prod-1's real days (test_643_planner.py). Not done: real price history for the replay (a day-ahead shape; blocked-data) and a learned house storage in the replay (9 kWh/K; the fixture has no night room samples). PR4 done: `blueprints/automation/daikin_cycle_ml/cheap_hours_preheat.yaml` 1.0.0 (offset / room setpoint / notify; comfort floor + ceiling, min on/off, live demand limit, defrost, solar boost wins; Advise / Ask / Act with the act gate), `engine/price_shift.py` (live `automation.price_shift`, week of prices, advice score on paid prices), role `price_shift` with DEFER pairs, readiness + backtest check, cost tracker excludes shift days, guide + README + CHANGELOG, Efficiency card 1.23.0 catalog. The card part of the PR4 checklist (price curve, planned pre-heat / coast, savings) already lives on the Planner card (#652 ph2, 1.4.0 cost lines). Row done |
| 23 | #644 PR2..PR4 | in progress | PR2 part 1 done: `engine/hybrid_cost.py` + `hybrid_cost_tracker.py` (cost of a kWh of heat per source: electricity ÷ COP vs gas ÷ measured efficiency, 0.90 assumed until measured; break-even COP and the cheaper source now; per finished day every boiler run and heat pump hour judged against the other source, `lost`, `right_share`, week / month / year), hybrid sensor `heat_source_cost`, option `gas_price_kwh` (else the Energy dashboard gas price), boiler runs keep `t_out`, diagnostics `hybrid_cost`. Days are judged from the first day the tracker ran (`since`). PR2 part 2 done: Reports card 1.9.0 **Heat pump or boiler** in the Savings tab (hybrids: cost per kWh of heat now, the cheaper source, break-even COP; the period's right-source share, what the dearer source cost, heat and cost per source; hints without a gas or electricity price), Node EN/NL/FR/IT on states from the tracker + Chromium light / dark looked at. Not done: replay on a real hybrid with a gas meter (blocked-data). PR3 done: `hybrid_cost.switch_over` (an advisory switch-over point from supported measured COP at this month's paid price; judged against field setting C-03 when a P1/P2 bridge reads it: lower / raise / keep / lowest), `heat_source_cost.now.advice`, Reports card advice line. Current beta guards gas units, delayed/missing cost evidence and unmeasured COP extrapolation (#765–#767). Deviation: the Daikin economic / ecological bivalent field settings per model are not named (TE VERIFIEREN on real units); only C-03. PR4 blueprint: writable bivalent setting blocked-hw |
| 23a | #672 Planner card v2.0 | in progress | Phase 0 done: capability audit `docs/roadmap/PLANNER_V2_CAPABILITIES.md`; the house plan's comfort band became two options `plan_preheat_k` / `plan_coast_k` (defaults = the old constants, plan unchanged), editable from the card via `set_card_settings`. Phase 1 done: card 2.0.0 shell (compact header, Advice only badge, stale warning, five icon tabs, `actions` → Plan) and Today (next recommendation with room effect, four tiles, compact price chart with windows ahead and negative prices, upcoming actions, foldable timeline, measured cost vs usual hours bars; redraw on `heat_cost_total`). Phase 2 done: Plan (action cards with reason, saving, room effect, details), Hot water (modelled tank line, read-only Safety), Savings (week / month / year, measured vs usual hours, modelled chances apart, blueprint ledger), part `dcm-planner-views.js`. Phase 3 done: Settings tab (`dcm-planner-settings.js`): grouped fields from `get_card_setup`, comfort profiles on the two band fields with before / after preview, draft / Save / Cancel / Reset, admin save via `set_card_settings`, read-only for non-admins. Phase 4 done: card README (five tabs, profiles, band), screenshots, ML / capability docs; texts in EN / NL / FR / IT with key-parity tests. Phase 5 (review follow-up): confirmed save (form held until the reloaded values match), field validation, sliders, one shared `get_card_setup`, Setup button renamed *Checks and diagnostics* and linked to the tab, `tabs.gif` of all five tabs. Open: real Home Assistant check (user), issue comment (on request). Planner 2.1.0 shipped in beta.2 with the #795 advice-only Hot Water layout. Planner 2.4.0 (#880) adds a decision-first Today view, fixed-tariff summary, keyboard hour selection, and a separate earlier-plan section. Planner 2.5–2.7 adds tariff previews, clearer blueprint guidance and a separately labelled scheduled reheat. Fixed-price efficiency advice does not earn Act readiness. The Planner, Building and Efficiency guides now include updated synthetic Chromium examples (#896). Planner 2.13.0 unifies all six tabs (#984). Today and Plan put the next recommendation first, with more detail available on demand. Advice Log shows six entries per page with blueprint filtering (#976); Savings separates measured cost from estimates (#981). Hot Water labels measured temperatures separately from estimated reserve and shows upper/lower readings only for a documented layout (#980). No control behavior changed. Verified offline and in hosted CI; live Home Assistant validation remains open in #672. Work stays on `beta` (the issue suggests `planner-v2`) |
| 24 | #646 §7 | partial | Control uses the original sensor and target after HA substitutes automation and script inputs. Two simulated P1/P2 entries keep independent room thermostats in either registration order. A shared override still conflicts. Loaded automation and script reload tests cover the supported original-input layouts. Real dual-unit and additional-zone coordination remain open. |
| 24-27 | #646 §7 §8, #642 PR3, #651 ph4, #652 ph5 ph6, #656 | in progress | #646 §8 part 1 done: `engine/season.py` heating / summer (2 complete days at or above the heating limit = learned turnover, else 16 °C) / cooling (unit mode or an Onecta climate on cool); space-heating blueprints held back with reason `season` and their held values released (reason `season`); `control.season`, `automation.season`; season kept over a restart. Part 2: Efficiency card 1.24.0 Control tab season note, *Paused* reason, release reason (EN / NL / FR / IT, Chromium light / dark looked at). Actuator aliases now require one common heat pump (#810). Rest of §8 (solar / cheap-hours pre-cool, dew-point guard) and multi-zone policy remain deferred. #652 Advice log and Solar Potential are merged (#812); non-solar evidence and live HA verification (#672) remain. #656 optional EMHASS 0.20.0 [runtime sync and plan retrieval](../EMHASS_BRIDGE.md) with external ledger study. Physical verification remains open (#877) |
| any | #631, #632 | partial | #631 advisory fallback for verified ERLQ004/006/008CAV3, EDLQ/EBLQ05/07CAV3 and EVLQ05/08CAV3, no control change; other models still need exact evidence. #632 area used, scatter guidance and implausible-area guard merged; Configure help remains. |

### M7.5 Beta stabilization and public pre-release (feature freeze)

At the 2026-12-13 beta review at `6fd57f5`, the policy was **no new features**
until the first public pre-release: rows 24-27 (#646 §7, the rest of §8,
#642 PR3, #651 ph4, #652 ph5 ph6, #656) and #631 / #632 wait. #646 §8
part 1 + 2 (season: space heating paused in summer and while cooling)
landed before the freeze because the review makes it the condition for
cooling to wait. Proposed version `2.0.0-beta.1` (GitHub pre-release from
`beta`, no merge to `main`); version bump, tag and publication only on
the user's go. The following checklist records that release snapshot,
not a claim that current beta writes have been verified on hardware.

P0 items block the pre-release; a failing P1 item is fixed or written
down as a known limitation with the feature turned off.

| Area | Item | Prio | Status |
|---|---|---|---|
| Code quality | Full `scripts/ci-local.sh` on the final HEAD | P0 | done: full pytest on `db8be81` (xdist 4): rc 0, 0 failed, coverage 100.00 %; ci-fast (ruff, mypy strict, pylint, markdown) PASS |
| Code quality | test_515 late-failure error: fix or isolate reproducibly | P0 | done: a real log issue, not a test flake. `asyncio.shield` + `wait_for` logged a late failure as an asyncio ERROR on Python 3.13+; `_bounded_refresh` now uses `asyncio.wait` |
| Code quality | Flaky solar boost blueprint test (test_641_solar_boost_bp) | P0 | not reproduced: 5 isolated runs + full suites on `0d7ee62` and `db8be81` green; watch in CI |
| Code quality | Card-state fixture generator (test_427 dump) | P1 | deferred to beta.2: fixtures still come from production code (R397); regenerate when a card state changes |
| Code quality | Strict mypy, Ruff, coverage 100 % | P0 | done: ci-fast + full suite on `db8be81` |
| Code quality | Engine dependencies (no HA import) and module size (< 500 lines for new files) | P1 | done: only `engine/model_datasheets.py` imports Home Assistant (Store; on main since #310, not beta work); no new file >= 500 lines |
| Safety | Every blueprint's readiness / act gate, exemptions listed | P0 | done: GATED = comfort trim, guard, start / stop, smart hot water, solar boost, cheap hours; learning phase guard exempt (only switches automations off); grandfathering for automations that acted first (`db8be81`, `tests/test_m75_grandfather.py`) |
| Safety | Fail-safe restoration per backend (harness; hardware by testers) | P0 | done (harness): `test_646_failsafe_release`, `test_646_control_hold`; hardware by testers |
| Safety | Concurrent blueprints: arbitration, priority, season | P0 | done (tests): `test_574_control_tracker` (exclusive / single), `test_646_control_budget` (priority, budget), `test_646_season` (season over every space-heating blueprint, also grandfathered ones) |
| Safety | Onecta write budget and account counter | P0 | done (tests): `test_646_control_budget`, `test_646_safety_card` (account calls left); the real Onecta daily limit stays TE VERIFIEREN by testers |
| Safety | New, unverified controls default to Advise | P0 | done (audit): smart hot water, solar boost, cheap hours default `advise` and read `act_ok`. Open decision: comfort trim, turnover guard and start / stop default `act` and are gated too; v1.40.2 had no gate, so a user who updates those blueprints drops to Advise for 14+ days (user decision pending) |
| Safety | Disinfection (60 °C) never touched | P0 | done: `engine/dhw_boost.py` only adds heat, never writes the disinfection; covered by `test_642_dhw_schedule` |
| Install | Clean Home Assistant install | P1 | done (tests): the config-flow suites set up a new entry from nothing on every run; a real clean install by testers |
| Install | Upgrade from v1.40.2 without data loss | P0 | done: `tests/test_m75_upgrade_db.py` (prod-1 DB, setup twice, counts kept) |
| Install | DB migrations v36 / v37 on a v1.40.2 database, history kept | P0 | done: `tests/test_m75_upgrade_db.py` sets up beta on the real prod-1 database (v1.40.x, 2026-12-06), restarts it: every row kept, `dhw_tank_samples` + `control_savings` and their markers added, the restart changes nothing. A database from v1.40.2 itself (not v1.40.x) TE VERIFIEREN by a tester |
| Install | Existing blueprint configurations keep working | P0 | done: grandfathered by the act gate (`db8be81`); the act gate book now survives a restart (was dropped); blueprint source = `beta` branch for catalog, `source_url`, card and docs (`tests/test_m75_blueprint_ref.py`) |
| Install | Integration reload and restart | P1 | done (tests): upgrade test sets up / unloads twice; act gate + season kept over a restart (`test_m75_grandfather`, `test_646_season`) |
| Install | Backup and rollback procedure documented | P1 | done: `docs/BETA.md` (backup before, restore to go back) |
| Energy | Unavailable and missing sensors | P1 | done (tests): `test_658_energy_detect` (missing states / entries), `test_646_failsafe_release` (unavailable entity releases); real installs by testers |
| Energy | Negative prices and DST | P1 | done: bug fixed, a day with a zero or negative mean price marked no cheap hours (`engine/day_plan.price_row`, `test_643_prices::test_negative_prices_still_mark_cheap_hours`); DST: `test_652_day_plan::test_day_hours_on_dst_days`, `test_657_heat_model` (draws across DST) |
| Energy | Tariff calculations | P1 | done (tests): `test_643_prices` (formula a x spot + b, fixed tariff, 15-min mean) |
| Energy | Measured against modelled savings kept apart | P1 | done (tests): `test_639_savings_card` (measured badge only when measured), `test_643_planner::test_measured_cop_and_the_cap` |
| Energy | Planner v2 in a real Home Assistant (user) | P1 | todo |
| Energy | Forecast skill gating | P1 | done (tests): `test_641_solar_plan::test_forecast_bias_is_learned_and_used_only_with_skill` |
| Release | Manifest and release version (on the user's go) | P1 | done: `3b2beb6` for beta.1; `ab5f2bb` for beta.2 |
| Release | Changelog and known limitations | P1 | done: CHANGELOG [Unreleased], known limitations in `docs/BETA.md` |
| Release | README and screenshots | P1 | partial: README import buttons on `beta`; Efficiency card 1.24.x screenshots checked in Chromium (season); full screenshot refresh with beta.2 |
| Release | New blueprint modes documented | P1 | done: `docs/BETA.md` table + BLUEPRINTS.md act gate / upgrade |
| Release | Beta tester instructions | P1 | done: `docs/BETA.md` |
| Release | GitHub pre-release after approval (user) | P1 | done: beta.1 published on `3b2beb6` (2026-12-13); beta.2 published on `ab5f2bb` (2026-12-14); v1.40.4 remains stable |

**Published beta.1 scope (3b2beb6):** automatic control only where it
already existed or was permitted by the Act gate. Smart Hot Water, Solar
Boost and Cheap Hours defaulted to Advise; writing Onecta schedules,
automatic hybrid switching and the EMHASS bridge were not available.

**Published beta.2 scope (ab5f2bb):** Smart Hot Water can temporarily
move and restore a supported Onecta reheat when the user explicitly
enables Act and passes the readiness gate; its optional Extra reheat
mode remains available. Automatic hybrid switching is not implemented;
the Reports card can give advice only. The EMHASS bridge remains open.
The 29 beta audit fixes landed in #793 and #794 after passing the exact
candidates' automated tests, including 100% branch coverage. #798 brought
in the main fixes for hybrid handoffs, co-fire accounting and heat-loss
coverage. Reported electricity is preserved; heat and COP that cannot be
separated from gas stay unknown. A running-hours outdoor mean requires
75% of the actual local day and cannot override explicitly sparse
measurements. The release does not provide real equipment validation.

**Unreleased after beta.2 (`ddc5f0a`):** #802 normalizes Room Start/Stop's
climate start reports and reconciles stale persisted holds, so shutdown does
not resend Heat once a climate target has already returned to its original
mode. Genuine fail-safe restores remain in place. The regression uses a
sanitized diagnostic trace and mocked services; no hardware validation was
performed.

**#795 advice-only implementation (ceade3b):** reserve and next-reheat
forecast, a Hot Water card with measured temperature, estimated reserve,
temperature colors, an event rail, and a manual blueprint setup link.
The paired offline replay puts comfort before cost and rejects
untrustworthy comparisons; equivalent comfort and tariff coverage are
tested. Validation on real timestamped tank, draw and tariff data remains
**blocked-data**. The beta diagnostic contains only summaries, and the
public database fixture predates the tank table. Any future Act decision
is separate. Existing blueprint behavior and native disinfection are
unchanged.

## Next beta work

### Native Control foundation (NC0)

[#1087](https://github.com/elRadix/daikin_cycle_ml/issues/1087) tracks formal acceptance under #1086. At `eb79d97`, [#1192](https://github.com/elRadix/daikin_cycle_ml/pull/1192) joins synthetic Ask, Act and Apply Once at one offline gateway, exercises separately authorized restoration and read-only recovery, and rejects stale Act confirmation. [#1194](https://github.com/elRadix/daikin_cycle_ml/pull/1194) adds read-only compound restore evidence. The [NC0 offline review](NC0_OFFLINE_ACCEPTANCE.md) maps all 20 criteria to the integrated tests and records residual risks. Use #1087 for the exact acceptance decision. No live execution or NC1 migration is enabled.

[#1086](https://github.com/elRadix/daikin_cycle_ml/issues/1086) tracks NC1 separately. [#1207](https://github.com/elRadix/daikin_cycle_ml/pull/1207) retries the inert Comfort Trim backup when a selected P1/P2 channel reconnects. It rechecks entry and Home Assistant lifecycle state before submitting a snapshot write. The original automation stays unchanged, native control stays Off, and physical binding remains unqualified.

[Supervised commissioning guide](NC_COMMISSIONING.md): #1227 adds the
supported Comfort Trim commissioning path for P1/P2, ESPAltherma v2 and
Onecta. Commissioning still requires installation-specific evidence and
explicit operator authority. The stock path does not enroll equipment;
ESPAltherma v1 remains read-only. This is not a general blueprint cutover.


ML v3 (#673) starts with [P0 #820](https://github.com/elRadix/daikin_cycle_ml/issues/820).
The v2 baseline, training checks, replay ordering and learned-state
checkpoints are merged. [#853](https://github.com/elRadix/daikin_cycle_ml/issues/853)
now recovers provably pending committed cycles after interruption.
[P1 #831](https://github.com/elRadix/daikin_cycle_ml/issues/831) has
chronological comparisons, read-only diagnostics and prospective energy
source coverage. The original contextual COP holdout still favors Planner.
The #831 equal-weight hourly comparison reduced MAE on 101 paired hours,
but regressed on the 17-hour subset. It collects new evidence in shadow mode.
The automatic next-sample comparison freezes training and calibration per
source cohort. Measurement provenance and public fixture projection are
tracked under #1222. The HA container restart test verifies persistence
with synthetic inputs. Promotion remains blocked by independent evidence.
[P2 #832](https://github.com/elRadix/daikin_cycle_ml/issues/832) collects
verified room-coast and fresh same-tank temperature outcomes locally.
Coast diagnostics now count interrupted and excluded duration by emitter.
The #919 second-probe comparison records bias and expired predictions.
Heat-delay advice and room-coast validation require a complete issued weather
window. Hot Water diagnostics compare standing loss with persistence on the
same fresh tank outcomes, not inferred draws. Healthy-reference replay
respects when independent certification was actually available. Recorded
active heat, independently confirmed faults and draws, and time-aligned
physical energy measurements remain validation gates. See the [validation
limits](../ML_V3_VALIDATION_LIMITS.md). No defaults or controls changed.

The native Planner heat-arrival preview is merged (#817). Continue
[#814](https://github.com/elRadix/daikin_cycle_ml/issues/814) under #655 with
held-out recorded-room validation by Home Profile emitter. Mixed or unknown
emitters keep the existing plan. No new setup, exports, or change to automatic
control. [#818](https://github.com/elRadix/daikin_cycle_ml/issues/818) tracks
shadow-only evaluation. Room Start/Stop and Cheap Hours Preheat now trace
whether verified dispatch evidence is available (#824); they withhold a shadow
recommendation without it. Efficiency 1.24.4 shows modeled residual heat beside
an observed same-entry LWT offset change (#825). That context is not proof of
causation or device readback. Live paired evidence remains open; action gating
and the trim-specific cooldown are unchanged.

The Building card improvements (#632) are merged into beta; Configure help
remains open. Keep live Planner confirmation (#672), real P1/P2 verification
(#660), and wider controls (#646) separate.

Keep separate field-validation tracks open: #795 needs paired tank, draw and
tariff history; #644 automatic hybrid switching needs a verified writable
setting on real equipment; #656 needs a real EMHASS installation. Do not mark
these complete on the strength of simulated tests.

## 4. Gate checklist

- [x] M0 fail-safe release (#646 §1) is the first feature commit on `beta`.
- [ ] A milestone starts only when the previous milestone's integration
  steps are committed and `scripts/ci-local.sh` passes. Card steps may
  trail by one milestone.
- [x] A blueprint gets **Act** only after: readiness complete, backtest
  shown, at least 14 days in Advise with a shadow score. Enforced in code
  (the mode input is refused / downgraded to advise until then). Done in
  15c (d): the blueprints read `act_gate` from the `control` sensor.
- [ ] A forecast is published only with positive skill against a naive
  baseline (#657 item 8).

## 5. Verification matrix

| Item | Proven without hardware by | Remains hardware-dependent |
|---|---|---|
| #397 model coverage | Catalogue and alias regression tests, setup/profile defaults, and explicit overrides | telemetry and model-specific ratings for monitoring-only equipment |
| #646 §1 release | HA test harness: registry, restore calls on each trigger, service | that Onecta / P1/P2 accept the restore write in practice |
| #646 §2 budget | engine tests with counted writes | the real Onecta daily limit (TE VERIFIEREN) |
| #645 advice | service + sensor tests, shadow score on recorded series | none |
| #659 trim | replay of the prod-1 series (R400) | behaviour on other emitter types over weeks |
| #658 detect | registry / Energy preference fixtures | real users' Energy prefs (ingest when sent) |
| #651 tank | synthetic and recorder-shaped series; tank selection and learned maximum regressions (#788, #790); DST day-length regressions (#827) | real tank history, draw calibration and R5T lag per model |
| #642 schedules | Onecta-shaped parser fixtures, per-tank response isolation, DST, move/restore and failed-write harness | real Onecta read/write and restore replay; verify no overwrite of a user edit or native disinfection |
| #644 gas | synthetic gas runs, recorder/SQLite cost attribution and supported-temperature advice (#765–#767); cold full-day hybrid replay with defrost and shared-loop report regressions (#758, #759) | real gas meter and equipment replay; writable bivalent setting unverified |
| #760 heat-loss parity | running-hours threshold for normal and DST days, explicit sparse coverage, and beta heating/savings replay | no new live validation |
| #795 comfort forecast and Hot Water tab | 64 focused tests on reserve, fallback, DST, entry isolation, HA sensor-to-card, mock schedules, and phone/desktop Chromium; full local 100% branch coverage plus GitHub CI, Hassfest and HACS | blocked-data: paired replay on real timestamped tank/draw/tariff measurements; no new automation before separate opt-in and validation |
| #660 curve | prod-1 numbers from the issue | none |
| #657 planner | EMHASS documented examples | none |
| #656 EMHASS | export sensor, 0.20.0 HTTPS solve and retrieval, HA meter and matched study tests | paired evidence on a real EMHASS installation (#877) |

### Onecta heating-zone checks

The replay for #653 step 6 follows the [Onecta service response test](https://github.com/jwillemsen/daikin_onecta/blob/3a54f66ac4db77c9ffeb740f8b461da583f80303/tests/test_climate.py#L1392-L1411)
and the two daily room temperatures in the upstream [schedule fixture](https://github.com/jwillemsen/daikin_onecta/blob/3a54f66ac4db77c9ffeb740f8b461da583f80303/tests/fixtures/nomodel_id.json).
The schedule service returns the definitions. The matching schedule
selector identifies which one is active. Tests use synthetic registry
identities and no cloud credentials. A live, multi-zone handoff remains
outside this check.

### Hardware simulation for #1086 and #653

Run `bash scripts/check-nc-hardware.sh` from the test environment with
Home Assistant, Node and Chromium installed. This focused replay runs
offline. The separate full suite still enforces 100% coverage.

The replay uses all 54 data files under `tests/fixtures` on this revision.
The 34 indexed diagnostics include the reduced EDLA04EV3 P1/P2 schema
from main (synthetic idle values). They are snapshots, sometimes from the
same installation. Each runs in isolation. Index files and READMEs describe
the inputs. Simulated identities, clocks, acknowledgements and faults stay
in tests. No archive can confer control authority.

| Inputs | Checks | Remaining evidence |
|---|---|---|
| 34 diagnostics, one shutdown trace, two card datasets | Replay telemetry, model resolution, cards, missing sources and legacy release. Some exports omit recent daily summaries. | Continuous room and actuator history |
| Three Onecta dumps | Select absolute or offset roles, exclude the AC and rehearse a change and restore on fake endpoints. | Heating-zone actions, actual readback and zone ownership |
| Two P1/P2 bridges and a hybrid template | Check two expanded room blueprints, isolate pumps on loss and return, exercise hybrid mapping and withhold the NC1 editor on the unavailable climate entity. | Independent device binding and metered dual-unit behavior |
| Five state fixtures | Replay ESPAltherma v1/v2 indoor modes, a DHW target, the Onecta water heater and its schedule. | Firmware behavior and physical restoration |
| Five legacy blueprint files | Exercise archived defaults, compatible behavior, conflicts and release alongside the NC0 gateway and NC1 migration tests. | Live handoff, deletion permissions and rollback |
| One EPRA12EAV3 database | Replay 350 cycles and 13,237 samples through storage and thermal tests. | Paired draws, tank temperatures, tariffs, room response and metered outcomes |

The four simulated number controls use the recorded values, steps and
limits. Tests inject normal operation, lost acknowledgement, a changed
source revision, stale feedback, an optimistic echo and manual takeover.
Only corroborated feedback with mock ownership permits a simulated restore.
No command is sent to equipment.

**Thermal replay.** Of 13,237 samples, 6,059 were reconstructed, transitional
or had unknown mode. The COP check uses 6,555 heating and 623 hot-water
points. For 3,377 heating points with positive thermal power, a hypothetical
one-minute step compares heat on and off in a 150 W/K, 10 kWh/K house.
The 32 tank readings each start an independent 0.5 kWh draw and recharge
in a simulated 200 litre store. These are model checks only.

**Hot-water COP holdout.** In order of cycle start, select unreconstructed
DHW cycles with outdoor temperature and COP strictly between 0.8 and 8.
Fit the existing schedule model to the first 38, using equal weights.
On the final 20 the mean absolute COP error was **0.7969**, worse than
**0.6142** for the training mean. This comparison gives no reason to
promote the model. It does not evaluate draw forecasts, comfort or savings.

## Progress log

Append the actual first-parent `beta` SHA and item for each landed change.
For a merge, summarize the incoming work on its merge row rather than listing
both that row and the commits it brought in. Update the corresponding
milestone and verification rows, and record automated and field checks
separately. A roadmap-only catch-up can record its own SHA at the next
update; do not invent a hash or rewrite historical results.

Local gates: `scripts/ci-fast.sh` with the CI-pinned mypy
(`homeassistant==2026.9.3`, `MYPY=/tmp/claude-0/mypyci/bin/mypy`); full
pytest with xdist. Known local-only failures that also occur on `main`
without these changes: `test_515_prod1_audit::test_late_failure_is_logged_not_raised`
(error at setup; covers `coordinator.py:971`) and two `test_v2_config_flow`
tests under xdist (pass alone).

| Commit | Item |
|---|---|
| c158986 | plan |
| 571486f | M0.1 #646 §1 fail-safe release |
| 8db97a6 | M0.2 #645 PR1 advice contract |
| 90e2c0a | M0.3 #646 §2 + §3 write budget and priority |
| 5bdb9f0 | M0.3a #659 trim adaptive cooldown (blueprint 1.6.0) |
| — | M0 gate: ci-local on 5bdb9f0: coverage 100.00 %, ruff, mypy strict, markdown pass; only the known local `test_515_prod1_audit::test_late_failure_is_logged_not_raised` setup error (also on main) |
| 0b8a778 | M1.4 #658 energy auto-detect |
| 44f048c | M1.5 #651 ph1 hot-water tank measurement |
| 4e11be3 | M1.6 #642 PR1 hot-water schedule read + judge |
| c288d2c | M1.7 #644 PR1 boiler gas per run + measured efficiency |
| 94c434b | M1.7a #660 two-point curve advice |
| — | M1 gate: ci-local on 94c434b: 8994 tests, 0 failures; ruff, mypy strict (96 files), markdown pass; only the known local `test_515_prod1_audit::test_late_failure_is_logged_not_raised` error (teardown, also on main) |
| 4e95af1 | M2.8 #639 PR1 savings baseline + day blocks + period aggregates + reset service |
| 8470747 | M2.8 #639 PR2 savings sensor, diagnostics, docs |
| 08d5150 | M2.9 #652 ph1 control ledger (`control_savings`, migration v37) |
| 4e72f7a | M2.10 #646 §9 statistics totals (4 sensors) |
| 1b6e846 | M2.11 #646 §4 + §5 backtest and readiness |
| 8cfc58a | M2.11a #655 part 1 floor heating area |
| d6f7d75 | M2.11a #655 part 2 whole-house heat storage from night cooling |
| 9e4e3e9 | M2.11b #646 + #657 heat_dp / heat_model (EMHASS port) |
| — | M2 gate: ci-local on 9e4e3e9: 9068 tests, 0 failures; coverage 100.00 %, ruff, mypy strict, markdown pass; only the known local `test_515_prod1_audit::test_late_failure_is_logged_not_raised` error (teardown, also on main). #655 heat-arrival delay left for the planner steps (inertia filter in `engine/heat_model.py`, not wired) |
| 9fe4631 | M2 gate recorded |
| 1e7ec71 | M3.12 #652 ph4 today's timeline + plan sensor |
| b04c963 | M3.12 #652 ph2 native Planner card |
| 509db42 | M3.12 #652 Planner Setup button checked like the other cards |
| 9241918 | M3.12 #652 Planner Setup tab shows and links the energy inputs |
| c6b2a1f | M3.13 #645 PR2 advice list in the Control tab (card 1.18.0, `dismiss_advice`) |
| 83cbe17 | M3.15a #645 PR3 Advise mode in every official blueprint (full suite 100.00 %, only the known `test_515`) |
| 31e2e47 | M3.15b #645 PR4 Ask mode (Apply / Dismiss), `approve_advice`, daily advice digest, Efficiency card 1.19.0 |
| 94535ee | M3.15b #645 PR4 follow-up |
| 64993fc | test pin: trim unit warning away from the noon reminder (#629) |
| 84333b3 | M3.14 #639 PR3 Savings tab in the Reports card (1.7.0) |
| 12acb58 | M3.14 #639 PR3 savings badge in the Setup bar of every native card |
| 90578f5 | M3.14 `entityOf` helper in dcm-setup.js |
| 1e3843b | M3.14 #639 PR3 gain per blueprint in the Efficiency Control tab (1.20.0) |
| cf0f712 | M3.14 #639 PR3 Daily summary Today line (item 14 done; 15c (h) done) |
| 050e787 | docs(roadmap): progress log |
| 063a4b5 | #646 no write budget for ESPAltherma (checked on beta f1fbfca: RAM write, memory after 30 s, at most every 5 min) |
| 0ecfd36 | test: savings role exempt in the corpus card test |
| 248ea6a | M3.15c (a) #646 §1 held values + Release all in the Control tab (Efficiency 1.21.0) |
| 100e842 | M3.15c (b) #646 §2 §3 write budget + held back by in the Control tab |
| 0bb41b2 | #646 §2 Onecta account calls left today cap the budget (`RatelimitRemainingDay`) |
| 0d1d3fc | #642 DHW schedule parsed in the shape Onecta returns (real response replay) |
| 5adf3b6 | M3.15c (c) #646 §4 §5 readiness + backtest per blueprint in the Control tab |
| e012b37 | docs(roadmap): progress log |
| c1c7608 | M3.15c (d) #653 act gate: Act / Ask run as Advise until readiness, backtest and 14 days of scored advice (trim 1.9.0, guard 1.7.0, start / stop 1.5.0) |
| 458e2ca | M3.15c (e) #659 averaged room vs one room's setpoint: Configure note + Control tab warning |
| a90349b | M3.15c (f) #658 Re-scan of the energy inputs in the Setup tabs (`get_card_setup` `rescan`) |
| bd13040 | M3.15c (g) #660 two-point curve on the Curve tab + one notification per change |
| 4ff1548 | docs(roadmap): 15c done, progress log |
| f31ddd0 | test: pin OptionsFlow.config_entry in the #659 Configure note test (full-suite failure at the M3 gate) |
| — | M3 gate: full suite on f31ddd0: coverage 100.00 %, ruff, mypy strict pass; only the known local `test_515_prod1_audit::test_late_failure_is_logged_not_raised` error |
| 330a644 | M4.16 #651 ph2 learned weekly hot-water pattern |
| f93ff1b | M4.16 #651 ph3 tank temperature advice from the pattern |
| 1077b68 | docs(roadmap): M3 gate recorded; #651 ph2 + ph3 status and open points |
| f9faadb | M1.6 #642 PR1 legionella check (missed item of the issue checklist) |
| d7f096a | docs(roadmap): progress row for f9faadb |
| 69b068a | M4.17 #642 PR2 Smart hot water blueprint (boost-only) (full suite 100.00 %, only the known `test_515`) |
| a7ac137 | docs(roadmap): #642 PR2 done (row 16-18), progress row |
| 3f33f2a | docs(roadmap): progress log catches up (M3 gate, docs commits) |
| 62f6040 | M4.18 #652 ph3 Hot water tab on the Planner card (1.2.0) + `boost_plan.next_reheat`; row 16-18 done |
| c44f5c1 | docs(roadmap): progress row for the Hot water tab, row 16-18 done |
| — | M4 gate: full suite on c44f5c1: coverage 100.00 % (branch), no failures; only the known local `test_515_prod1_audit::test_late_failure_is_logged_not_raised` error |
| 3e83c45 | M5.19 #641 PR2 green share of the heat pump (sensor `solar`, `solar_share` option, day blocks + period rows) |
| d25a7ad | M5.19 #641 PR3 solar plan: forecast bias learning (skill-gated), base load, battery, ramp-up, boost plan; #652 ph4 `spare` row + `solar_boost` action |
| 5908ee4 | M5.20 #641 PR4 Solar boost blueprint 1.0.0, `engine/solar_boost.py`, role `solar_boost` + arbitration, boost scoring + size factor; Efficiency card 1.21.1 |
| f099bae | M5.21 #641 PR5 part 1: `missed` advice on the `solar` sensor, savings periods `green` (#639), `solar_boost` in plan `next` |
| db140c8 | M5.21 #641 PR5 part 2: Reports Solar tab, green badge on all six native cards, Planner solar boost + spare, Efficiency catalog + missed note |
| 381e652 | fix(solar): no planner database work without a solar meter and forecast (found by the M5 gate: setup tests with a mock database); test_648 Daily summary pin 1.7.0 |
| — | M5 gate: full suite on 381e652: coverage 100.00 % (branch), no failures; only the known local `test_515_prod1_audit::test_late_failure_is_logged_not_raised` error. First run on 998a1c6 failed (4 tests, fixed in 381e652) |
| c8817bb | M5 follow-up #641 battery target charge + full-by hour (Configure -> Energy, plan `battery_by` / `battery_short_kwh`) |
| f507e01 | M6.22 #643 PR1 tariff formula (`price_factor` / `price_adder`) at every price reader; 15-min prices as the hour mean |
| f45526c | M6.22 #643 PR2 hour-by-hour cost per finished day, saving vs the usual hourly shape, `heat_cost_total.tariff`, diagnostics `price_cost`, Planner card 1.4.0 cost lines |
| 2c55662 | M6.22 #643 PR3 house plan on price / measured COP, spare solar at the export price, capacity cap (`capacity_limit_kw` / P1 month peak), replay on prod-1 days |
| 656c086 | M6.22 #643 PR4 Cheap hours pre-heat blueprint 1.0.0, `automation.price_shift`, role `price_shift`, advice scored on paid prices, Efficiency card 1.23.0; row 22 done |
| — | M6 gate: full suite on cbadb85: coverage 100.00 % (branch), no failures; only the known local `test_515_prod1_audit::test_late_failure_is_logged_not_raised` error |
| 7c6885e | M7.23 #644 PR2 part 1 cost of heat per source (heat pump vs boiler), judged per boiler run and heat pump hour, sensor `heat_source_cost`, option `gas_price_kwh` |
| dd46cb7 | M7.23 #644 PR2 part 2 Reports card 1.9.0 *Heat pump or boiler* in the Savings tab (hybrids) |
| 7d494d0 | M7.23 #644 PR3 best switch-over temperature for the paid prices, judged against field setting C-03, Reports advice line |
| 1da21f7 | #672 Phase 0 Planner v2.0 capability audit; house plan comfort band as options `plan_preheat_k` / `plan_coast_k` (defaults unchanged) |
| 9402051 | #672 Phase 1 Planner card 2.0 shell + Today tab |
| da4a09c | #672 Phase 2 Planner card Plan, Hot water and Savings tabs |
| 9c4a0d4 | #672 Phase 3 Planner card Settings tab (profiles, draft, admin save, read-only) |
| 3f61eff | #672 Phase 4 Planner card README, screenshots, docs; full suite 100.00 % coverage (only the known local test_515 late-failure error) |
| d1cc0cb | #672 Phase 5 review follow-up: confirmed save, field validation, sliders, one shared get_card_setup, Checks and diagnostics link, tabs.gif; full suite 100.00 % (known local test_515 error only) |
| 23049fc | M8.24 #646 §8 part 1 season (heating / summer / cooling): space-heating blueprints held back and released in summer and while cooling |
| a6fde53 | M8.24 #646 §8 part 2 Efficiency card 1.24.0 season note and Paused reason; then feature freeze: M7.5 stabilization added |
| 0d7ee62 | M7.5 late refresh failure no longer logged as an asyncio ERROR (the test_515 error); upgrade test on the real prod-1 DB; full suite rc 0, 100.00 % |
| db8be81 | M7.5 grandfathering of automations that acted on v1.40.2; act gate book kept over a restart (was dropped); blueprints from the `beta` branch (catalog, source_url, card 1.24.1, docs); full suite rc 0, 100.00 % |
| b174168 | M7.5 cheap hours on zero / negative price days; docs/BETA.md tester guide; M7.5 audit rows with evidence |
| eda8871 | merge of main (#675 #677 #679 #680 #684 #691) into beta: 5 conflicts resolved, full suite rc 0, 100.00 % |
| 2df1f71 | merge of main #689 (verified control ownership) into beta: 15 conflicts resolved, beta blueprints resolve their target |
| ac29722 | M7.5 administrators only for Release all / Apply / Dismiss called by a person (automatic restores and mobile actions unchanged) |
| 22479d2 | merge of main v1.40.3 (#690 #692 #693, release #694) into beta; CHANGELOG [1.40.3] as on main |
| 96377c6 | docs/BETA.md rewritten: backup first, install steps, check, Advise to Act, updates, rollback |
| 9a4b24b | first Actions run on beta: hassfest required `energy` in after_dependencies (#658), fixed |
| c86a827 | CI on HA 2026.2.3: readable reason for a failed fail-safe restore (was `service_not_found`) |
| 3b2beb6 | release v2.0.0-beta.1: CI, hassfest and Marketplace check green on this commit; tagged and published as pre-release |
| 209c02e | M7.5 roadmap: record the published beta.1 snapshot and stabilization progress |
| d354b2d | Treat constant tariff lists as flat; Energy weather follows the configured Home profile unless overridden in Energy; beta.1 diagnostics replay |
| 85ac691 | Recognize bridge switch readback after climate writes; preserve ownership across restart; clearer confirmed-write log in Efficiency 1.24.2 |
| 092a229 | #642/#652 Planner 2.0.1: active read-only Onecta hot-water schedule and seven days of blueprint changes |
| 2531883 | #642 Smart Hot Water 1.1.0: temporary Onecta schedule move and restoration, optional Extra reheat, target restoration; Planner 2.0.2 |
| 3c0829c | Merge the main bug-fix series #697–#757 into beta; keep device-scoped Setup and beta inputs, qualify outdoor coverage for the heat-loss fit, update Efficiency and Reports |
| 74a5819 | #696 two-point curve confidence and temperature span use only days actually fitted; show the fitted-day count |
| 981e2d5 | #793: seven verified beta fixes (#762–#768, planning windows, setup scoping, readiness, gas units, hybrid cost/coverage and expired tariffs); beta PR validation enabled |
| 1c7c533 | #794: remaining 22 beta audit fixes across planning, tariffs, report retention, solar, controls, cooldown and hot-water behavior. Together with #793: 29 fixes; automated gates passed, no live confirmation |
| ceade3b | #796 / #795: unreleased advice-only Hot Water comfort forecast, verified quiet days, paired offline shadow replay, larger temperature-colored tank, event rail and blueprint import link. Focused 64 passed; full local 100% branch coverage; GitHub CI, Hassfest and HACS passed. Real recorded-day comparison remains blocked-data. |
| 7b03b32 | #798: merge main (e518e20) into beta. #758 fixes cold hybrid handoffs, defrost holds and co-fire attribution; #759 preserves metered power but excludes unassignable heat from Reports 1.9.3; #760 aligns outdoor coverage with main. Local suite reached 100% branch coverage; GitHub CI, Hassfest and HACS passed. No live validation or release. |
| 8178c8d | #799: record the verified main-to-beta sync and its checks in the roadmap |
| 9ae71a4 | Merge the v1.40.4 release commit (`ca8e7a4`) into beta and preserve the beta versioning. The stable fixes were already integrated. |
| ab5f2bb | Publish `v2.0.0-beta.2`: Smart Hot Water schedule move and restoration, Planner 2.1 Hot Water preview, beta audit fixes and stable v1.40.4 fixes. GitHub confirms the tag and pre-release. Release notes report 10,119 tests, 100% coverage, CI and Hassfest; field validation for #795 remains blocked-data. |
| e8731af | #801: record the published beta.2 snapshot and its outstanding field validation. |
| ddc5f0a | #803 / #802: Room Start/Stop reports the commanded mode, accepts legacy climate starts, and clears obsolete persisted holds. Sanitized diagnostic replay, 91 focused tests, full local 100% branch coverage and GitHub CI, Hassfest and HACS passed. Unreleased; no hardware validation. |
| 6a5c14f | #804: record the beta shutdown fix and keep real Hot Water field validation open. |
| 035a08d | #806 / #397: backport expanded Altherma monitoring, verified EBLQ CW1 datasheets and exact aliases, outdoor supply defaults, and indoor cylinder metadata. Unreleased. GitHub coverage, strict typing, Hassfest and HACS checks passed; no new hardware validation. |
| 2f4443f | #808 / #632: Building card 1.10.0 shows the area behind W/m², withholds implausible insulation classes and explains noisy UA; no estimator change. |
| 4c3b5bd | #810 / #646: infer actuator alias conflicts only for one unambiguous heat pump; no wider controls or new writes. |
| de23d23 | #811 / #660: verified complete low-load days correct two-point LWT advice; trim evidence stays separate; real P1/P2 validation stays open. |
| 774306f | #812 / #652: Planner 2.2.0 adds a device-scoped advice log and separates Solar Potential from measured results. |
| 4e185d6 | #809 / #655: internal synthetic heat-arrival comparison and 9 m² UA regression; no runtime delay or recorded-house result. |
| fe78992 | #813 / #631: Building 1.11.0 labels the verified ERLQ004/006/008CAV3 datasheet estimate. Measured evidence wins; control thresholds unchanged. |
| 81c45b3 | #816 / #814: automatic heat-arrival evaluation from paired Recorder history merged on beta. Diagnostics only; no real-home result or control changes. |
| 360149f | #817 / #814: native Planner 2.3.0 models heat already reaching the room from supported, evidence-qualified Home Profiles. Exact-head CI, Hassfest and HACS green. Advice only; no automatic control or recorded-home result. |
| 25b1b76 | #821 / #820 / #673: chronological v2 replay baseline merged. Synthetic smoke test and recorded fixture limitations are documented; no model, control, or release changes. |
| 8bfa9d1 | #822: record the ML v2 replay baseline and its evidence limits. |
| ebd3b18 | #824 / #818: add withheld-evidence traces to Room Start/Stop and Cheap Hours Preheat; no shadow recommendation without verified dispatch. Exact-head GitHub CI, Hassfest and HACS green. |
| ddf212c | #825 / #818: Efficiency 1.24.4 adds read-only LWT residual-heat context; no causal claim, cooldown change or actuation. Exact-head GitHub CI, Hassfest and HACS green; field verification remains open. |
| ef03b71 | #823 / #820 / #673: validate cycle training inputs and correct cluster identity and empty-centroid reporting. Exact-head CI, Hassfest and HACS green. No tuning or control change; live/replay/restart parity and real-home accuracy remain open. |
| b990f4f | #828: record the two blueprint shadow slices and remaining field gates. |
| 550d2e1 | #829: record the verified ML v3 P0 training fixes and remaining parity work. |
| 3515e76 | Merge main #805 / #397 into beta for EBLQ CW1 model support. Hassfest passed; this merge's coverage job failed. |
| 095d145 | #833 / #830 / #820: score live cycles against the prior adaptive duration cutoff before observing them. Exact PR-head CI, Hassfest and HACS green; duplicate completion and full replay parity remain open. |
| a29d87a | #837 / #827 / #651: hot-water training coverage uses the 23-, 24- or 25-hour local day. Full CI, Hassfest and HACS green; the 80% training gate and wall-clock labels are unchanged. Real-home training validation remains open. |
| dca21b1 | #836 / #834 / #820: a confirmed duplicate cycle no longer trains live ML twice, including after a database reopen. Full CI, Hassfest and HACS green; wider replay/restart and retention parity remains open. |
| fc0a2c2 | #838 / #826: Reports, Forecast and Savings use Home Assistant's local dates for new daily totals and rollups, including restart and DST. Full CI, Hassfest and HACS green; existing archived dates and measured totals were not rewritten. |
| ef79c2c | #843 / #842 / #820: use each closed cycle's mode and only earlier runs in the replay window to learn the duration cutoff. Full CI, Hassfest and HACS green; graceful restart and retention validation stay separate. |
| 2e96fd7 | #845 / #844 / #820: normal shutdown/reload saves ML observations since the last checkpoint without relearning a cycle. Full CI, Hassfest and HACS green; abrupt interruptions still need separate validation. |
| a5b09ed | #849 / #848: report retention finalizes Home Assistant local days before pruning raw cycles, including midnight, DST and open cycles. Full CI, Hassfest and HACS green; existing archives were not rewritten. |
| 5526d68 | #847 / #846 / #820: publish rebuilt learner checkpoints atomically and leave startup relearn retryable if either write fails. Exact-head full CI, Hassfest and HACS green. Live cycle checkpoint timing is separate (#852). |
| 42bcd3a | #855 / #852 / #820: checkpoint completed live-cycle observations together so an ungraceful restart preserves them. Full CI green; an interrupted cycle that has not finished learning is tracked separately in #853. |
| 2ab8b4b | #856 / #832 / #651: add Smart Hot Water chronological holdout with spring/autumn DST and stale-data fallback. Full CI green; no measured tank/draw labels in the public fixture. No runtime change. |
| 0ba5eb8 | #858 / #832: replay issued Planner forecasts against five finalized recorded days; no verified dispatch or comparable room outcomes. Full CI green; no runtime change. |
| f1fb6d2 | #857 / #831: compare contextual COP, frozen healthy-reference drift and daily-energy evidence. Full CI green; contextual COP did not beat the current model, measured drift labels are absent, and energy abstained on all recorded holdouts. |
| 47a66e2 | #859 / #854 / #820: serialize learned-state publication so an older relearn snapshot cannot overwrite a newer completed live observation. Full CI green; interrupted observations before learning are separate (#853). |
| bec852d | #860 / #831: diagnose healthy-reference evidence readiness with a read-only last-sample view. Full CI green; no independent commissioning, training or control change. |
| 4f167d1 | #861 / #832: automatically pair room predictions with fresh outcomes during independently verified zero-delivered-heat intervals. Full CI green; no claims about active dispatch or control. |
| 23c20ab | #864 / #853 / #820: recover a provably pending committed cycle once across interruption, retry, merge and retention. Full CI green; no guessing about legacy rows. |
| 72d3dde | #865 / #832: pair a 30-minute tank-temperature reference with an independently fresh reading from the same tank source. Full CI green; no proof of draw, delivered heat, or scheduled execution. |
| a52b464 | #862 / #831: track observed, inferred and unverified heating-energy source duration prospectively. Full CI green; reported totals and controls are unchanged, and duration alone is not verified interval-level energy. |
| 4252c22 | #866 / #831 / #832: require matched COP inputs, explicitly labeled active-heat outcomes, and time-matched daily energy evidence. Full CI green. The stricter COP comparison favored the current model; active-heat replay is synthetic and the daily-energy gate is inactive. |
| 064e208 | #868 / #867: isolate writable Home Assistant test storage per CI worker. Full CI green; tests only. |
| 1cbe2f4 | #874 / #831 / #832: pair Smart Hot Water standing-loss and persistence predictions against the same fresh tank outcomes in diagnostics; document measured synthetic bounds and the remaining energy and active-heat evidence limits. Full CI green; no measured draw, savings or control claim. |
| c83c42d | #873 / #872 / #831: keep the healthy-reference certification availability cutoff across restart and never score earlier outcomes with that reference. Full CI green; no production commissioning source or default change. |
| fa84331 | #871 / #870 / #832: require complete issued-weather windows in Planner heat-delay advice and automatic room-coast validation. Full CI green; the ordinary Planner forecast and controls are unchanged. |
| f22a874 | #876 / #631: verify the A7/W35 minimum for four EDLQ/EBLQ CAV3 monoblocs. Measured evidence still wins; control thresholds unchanged. |
| 2c711dd | #878 / #656: optional read-only EMHASS 0.20.0 export, setup guide, and offline plan/metre comparison. Field validation and savings-ledger integration remain open (#877). |
| c0c864c | #881 / #880: Planner 2.4.0 improves mobile Today and upcoming Plan, distinguishes stale advice and missing estimates, and adds keyboard timeline selection. No control changes; live HA validation remains open (#672). |
| 7557fe2 | #888 / #885: rename the blueprint shown to users to Efficient Heating Timing, clarify fixed-tariff Advise and retain existing imports, inputs and behavior. |
| a259e03 | #886 / #882: Planner 2.5.0 previews compatible installed dynamic tariffs with recency and coverage. Manual choices, cost accounting and control paths are not changed; real-install validation is open. |
| c47d797 | #889 / #887: Planner 2.6.0 separates upcoming advice from forecast windows and points users to the matching blueprint. Fixed-rate advice does not claim cheaper prices. |
| 23510e0 | #891 / #890: Planner 2.7.0 keeps historical tank temperature clearly labeled and shows a known scheduled reheat independently of advice. No equipment control change. |
| a8f9a6d | #892 / #884: fixed-price timing opportunities stay visible as modelled advice, but cannot score as savings evidence or unlock Ask/Act. Equal and incomplete dynamic windows remain unscored. |
| 0c0b1ab | #895 / #894: Planner 2.8.0 adds one-tap Hot Water time and target preview, with a guide and screenshot. No heating is queued; scheduling, cancellation and ownership arbitration remain open (#893). |
| 883fbbd | #897 / #896: refresh Planner, Hot Water, Building and Efficiency screenshots and guides against beta. Synthetic fixtures only; field validation and control behavior are unchanged. |
| 969fa7e | #900 / #882: Planner 2.9.0 explains the detected price source, basis, coverage and missing rates; keeps the selected feed during outages and preserves manual/fixed settings. Auto remains read-only; current real-install provider validation stays open. |
| d8d26e5 | #903 / #901: Planner 2.10.1 keeps valid local-day weather, selected PV forecasts and supported published price slots during outages, with visible age, coverage and gaps. New data replaces matching slots. Saved inputs are not live readings, bills or Act permission; wider tariff support remains open. |
| e6a0038 | #905 / #893: Shared tank ownership now prevents Solar Boost and Smart Hot Water from writing twice. Updated blueprints preserve manual takeover and separate-unit isolation. Both blueprints must be re-imported. One-time reheat scheduling and joint solar planning remain in #894. |
| 943dcf7 | #907 / #894: Planner 2.11.0 can schedule or cancel one extra hot-water reheat through Smart Hot Water 1.1.4 in Extra + Act. The original deadline and native schedule stay intact. Joint tank/room solar advice remains withheld until measured evidence supports it. |
| 3cf15d9 | #911 / #910: Planner 2.12.0 displays the primary and a matching second tank probe separately. R5T remains primary; the companion is not a top/bottom claim, reserve input or control signal. |
| 3cb4bee | #915 / #914: publish `v2.0.0-beta.3` as an opt-in prerelease: Planner 2.12.0, shared tank ownership and one-time reheat, outage data reuse, expanded Daikin support, optional EMHASS export, and learning/reporting improvements. Candidate passed CI, 100% branch coverage, HACS and Hassfest; GitHub confirms the tag and v1.40.4 remains stable. Field validation stays open. |
| 0cf5879 | #918 / #917: Planner 2.12.1 uses the selected ESPAltherma v2 indoor-model diagnostic to explain the documented ETVX12S23EJ6V tank-probe layout. The second probe label stays generic; no control or reserve changes. Hosted CI reached 100% branch coverage; HACS and Hassfest passed. Volume-learning and further probe validation remain in #919. |
| ff08365 | #920 / #919: documented ESPAltherma v2 tank sizes add a separate weekly demand comparison, using physical cylinder volume rather than rated mixed water. Hosted 100% coverage, CI, HACS and Hassfest passed. The active profile and controls are unchanged; paired-probe field validation remains open. |
| 362f6db | #923 / #919: compare 30-minute future R5T predictions with and without a same-report ESPAltherma v2 second reading. The evaluation uses chronologically held-out common endpoints and does not infer usable hot water or authorize reheats. Hosted 100% branch coverage, HACS and Hassfest passed. Real sensor-role and field evidence remain open. |
| ffc4083 | #932 / #931: Planner 2.12.2 shows a live same-device ESPAltherma power-limit warning; Turnover Guard 1.7.2 verifies firmware readiness before a new hold. Full hosted CI, HACS and Hassfest passed. Board mappings are documented; real hardware validation remains open. |
| 5f5dbd3 | #984 / #983 / #980: Planner 2.13.0 unifies Today, Plan, Hot Water, Savings, Advice Log and Settings. Includes advice pagination and filtering (#976, `d46015f`) and measured costs first (#981, `c827d43`). Measured tank temperatures and estimated reserve stay distinct; upper/lower labels appear only for a documented layout. No control change. 50 focused tests and hosted CI, HACS and Hassfest passed; live validation remains in #672. |
| 42a1c3f | #996 / #994: sync hybrid detector defrost/restart continuity, the 48-hour boundary, run-segment labels and Home Assistant local-day COP into beta. Hosted CI, HACS and Hassfest passed. |
| c39f0fd | #1002 / #1001: integrate the stable `v1.41.0` tree into beta. Daily Summary 1.7.2 adds observed hybrid phases and session bars for supported P1/P2 and ESPAltherma setups while retaining beta Planner, Savings and Reports. Tests use synthetic hybrid data; live ESPAltherma gas-on reporting remains unverified. |
| b476738 | #1005 / #1004: collect prospective preview coverage for Room Start/Stop, Turnover Guard and Comfort Trim before installation. Historical estimates remain separate from observed outcomes. Full CI at 100% branch coverage, HACS and Hassfest passed. Exact-match evidence reuse and a shorter Act trial remain open. |
| 4a3d195 | #1009 / #1006: Planner & Control 2.14.0 adds scoped automation inventory, read-only version review and a Home Assistant editor handoff. Efficiency retains diagnostics and a compatibility fallback. Exact beta tree matches tested CI; HACS and Hassfest passed. Bulk writes, direct saves and one-tap creation remain open. |
| 21c6e04 | #1013 / #1007: align all six Efficiency tabs with the Planner design, preserving existing charts and control behavior. Full CI, HACS and Hassfest passed on the same tree. Graph interactions and shared Settings remain separate. |
| 96b8e67 | #1015 / #1008: retain all five Efficiency Live graphs and add linked zoom, drag, recorded-event jumps and sample inspection. Today bars and Curve details are selectable. Full CI, HACS and Hassfest passed on the same tree. |
| eb79d97 | #1192 / #1087: exercise selected Ask, Act and Apply Once, separate restoration, read-only recovery and stale confirmation regressions in the offline test harness. [Hosted CI](https://github.com/elRadix/daikin_cycle_ml/actions/runs/49925564781), HACS and Hassfest passed. No original NC0 acceptance change or runtime control. |
| 8e9dfe8 | #1227 / #1086: add the supervised Comfort Trim commissioning path for P1/P2, ESPAltherma v2 and Onecta. [Exact merged-tree CI](https://github.com/elRadix/daikin_cycle_ml/actions/runs/50070805832) passed with 100% statement and branch coverage, both HA binding smoke jobs, HACS and Hassfest. No field qualification or automatic migration claimed. |
