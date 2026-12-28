# Beta targeted regression audit: R401–700

Tracking issue: [#1900](https://github.com/elRadix/daikin_cycle_ml/issues/1900).

The five audit lanes inspected 300 distinct behavioral contracts at beta commit `2f182375aad715db6caf22b4995b2ff3c2ec99ef` (Git tree `7aa3ad2137429a2a56ae188abf81978b67af99ad`). Each lane started with SpannerCG and verified the source against Git. Affected contracts can share a root cause; these figures are not a count of separate bugs. Clean means no additional defect was confirmed in that check, not a proof of absence of bugs.

| Scope | Checked | Affected | No new defect |
| --- | ---: | ---: | ---: |
| NCO core | 60 | 10 | 50 |
| Native functions | 60 | 9 | 51 |
| Planner backend | 60 | 16 | 44 |
| Planner card (all tabs) | 60 | 15 | 45 |
| EMHASS | 60 | 22 | 38 |
| Total | 300 | 72 | 228 |

All fixtures are synthetic or existing repository tests. No production equipment was operated, no safety gate was relaxed, and no new release was created. Local mounted Chromium and real EMHASS Docker qualification still require the hosted CI jobs. Physical commissioning and field efficacy remain separate.

## NCO core (R401–460)

| Round | Exact source contract and scenario | Result / evidence |
|---|---|---|
| 401 | native_self_check.rescue: manual Onecta change after durable Room return claim must not be overwritten. | B1 red: real loaded Room fixture sent heat over a new cool selection; fixed. |
| 402 | Same durable effect boundary in Mild-weather guard, which owns separate journal key and feature. | B1 red: real loaded Mild fixture overwrote new manual mode; fixed. |
| 403 | native_self_check.rescue: unloading between durable ownership read or return claim and dispatch prohibits old-generation equipment command. | B1 red after claim in both features; additional preclaim fence tested green. |
| 404 | native_self_check.rescue: unload while HA service call awaits cannot publish stale success notification. | B1 red Room and Mild; actual service completed with stale persistent notification; fixed. |
| 405 | native_p1p2_receipts.synchronize: close while raw MQTT subscription awaits must dispose late-returned unsubscribe handle. | B2 red: connection callback removed but message subscriber leaked. |
| 406 | native_p1p2_receipts.synchronize: task cancellation while subscribing must release partial subscriber and unregister observer, preserving newer generation. | B2 red: observer still registered after cancellation. Additional close/cancel and active-handle cases green. |
| 407 | native_liveness.reported: backwards clock correction may not allow a future-dated actuator reading to inherit a peer's present timestamp. | B3 red: genuine MQTT registry entities, peer fresh after -60s clock step, invalid target accepted. |
| 408 | native_pairing._candidates: a disabled split Powerful DHW bit cannot suppress valid ESPAltherma 1.x combined bit. | B4 red: preview had no feedback despite valid combined sensor; actual Options flow now reaches confirm. |
| 409 | native_pairing._candidates: a separate DCM installation's split DHW bit cannot supersede own valid combined sensor. | B4 red: preview selected foreign bit then was blocked; actual Options flow now reaches confirm using own sensor. |
| 410 | native_pairing._candidates: same foreign source issue independently affected space heat on/off review. | B4 red: preview selected foreign split space bit, now own combined review works. |
| 411 | Native pairing disabled split SPACE bit already filtered by native_space.is_reading; verify no regression when both ESP generations exist. | Clean: explicit fourth case of new invalid-split test was green at baseline and remains green. |
| 412 | native_p1p2_receipts.decode: CRC mismatch cannot generate independent offset sample. | Clean: raw receipts independent decoder bad-envelope fixture. |
| 413 | Decoder enforces exact packet type/length for offset versus unrelated uptime packet and malformed hex. | Clean: raw receipts decoder bad-envelope fixture. |
| 414 | Local DST fold must not guess timestamp for ambiguous 02:30 measurement. | Clean: raw receipts independent decoder. |
| 415 | Nonexistent DST gap and invalid calendar date never become live frames. | Clean: raw receipts decoder rejects nonexistent invalid clock. |
| 416 | Firmware clock lead must remain inside documented two-second skew; stale measured interval rejected. | Clean: raw receipts decoder boundary. |
| 417 | MQTT actual retained, wrong-topic or QoS1 frame never updates independent received offset. | Clean: raw receipts conflicting replay/different bridge fixture. |
| 418 | Same-time conflicting offset invalidates prior receipt pending next real measurement. | Clean: raw receipts conflicting replay fixture. |
| 419 | A separately named budget channel cannot be substituted into pinned receipt scope. | Clean: raw receipts conflicting replay fixture rejects foreign budget. |
| 420 | Two truly new matching bus reports required after dispatch; replay before command, contradictory previous or retained/user state invalid. | Clean: raw receipts post-command repetition test. |
| 421 | Closing an old observer must not delete newer registry entry with same binding; packets after close inert. | Clean: raw receipts pre-generation replay/budget conflict fixture. |
| 422 | MQTT subscription failure leaves unavailable observer but retry cleans predecessor and binds fresh object. | Clean: raw receipts subscribe failure test. |
| 423 | Invalid configured timezone closes only the reviewed P1/P2 observer; no fallback to weak state. | Clean: raw receipts subscribe failure test. |
| 424 | Signed report with fresh timestamp but contradictory bridge budget cannot grant authority. | Clean: real HA raw subscription/signed gateway crosscheck. |
| 425 | Signed packet not caught up with receiver offset timestamp cannot steal current verified sample. | Clean: same real HA raw crosscheck. |
| 426 | CRC-valid raw receipt cannot override decoded HA state contradiction. | Clean: same real HA raw crosscheck. |
| 427 | native_device.unique rejects duplicate JSON fields before accepting signature claim payload. | Clean: device reports denials fixture. |
| 428 | native_device.ingest wrong signing key cannot certify selected scope. | Clean: device reports denials fixture. |
| 429 | Signed replay with already-consumed sequence rejected. | Clean: device reports denials fixture. |
| 430 | Cached or wrong-channel signed input invalid even with otherwise valid signature. | Clean: device reports denials fixture. |
| 431 | Signed drill time must be real numeric observed timestamp, not boolean flag. | Clean: device reports denials fixture. |
| 432 | Native field packet with wrong measurement unit fails closed, not coerced across K/°C. | Clean: device reports denials fixture. |
| 433 | Signed packet with valid value but missing RAM-only proof cannot permit ESP working-memory write. | Clean: device reports denials fixture. |
| 434 | Revoked exclusive field authority invalidates prior qualification, not just next sample. | Clean: device reports denials fixture. |
| 435 | Corrupted/deleted local field policy invalidates independent samples; no retained authority. | Clean: device reports denials fixture. |
| 436 | First signed observation cannot independently activate a function until coherent subsequent report. | Clean: device reports independent readback tests. |
| 437 | A signed readback measured before dispatch cannot certify command despite equal measured target. | Clean: device reports independent readback tests. |
| 438 | Failed actual adjustment latches recovery and prevents follow-on writes. | Clean: device reports failed adjustment fixture across three backends. |
| 439 | native_managed concurrent editors must use current revision; only one can apply. | Clean: field recovery two editors one revision. |
| 440 | A durable original with unsupported input binding must block editor/route qualification. | Clean: field recovery unbound input rejected. |
| 441 | Failed preflight leaves disabled original retained rather than deleting it. | Clean: field recovery preflight retains disabled source. |
| 442 | Conditional retirement denial and resume must keep explicit confirmed source state. | Clean: field recovery conditional retirement/resume. |
| 443 | native_fleet exact physical command cannot be re-issued when transport outcome is unknown. | Clean: native runtime uncertain transport never retried. |
| 444 | Durable pending fence distinguishes transport acceptance from actual readback. | Clean: fleet durable readback fence. |
| 445 | Unsent new pending claim, when safely known unsent, must not wait for phantom confirmation. | Clean: fleet command never left fixture. |
| 446 | Compatible cycle update between durable claim and dispatch must unwind unsent marker. | Clean: fleet new cycle reading no phantom command. |
| 447 | A command the unit never applied cannot claim successful return; tested multiple pending paths. | Clean: fleet command unit never took. |
| 448 | Late genuinely independent feedback still reconciles exactly once. | Clean: fleet late independent readback. |
| 449 | Standalone fleet scan remains scoped to entry and must not touch second pump. | Clean: fleet native scan entry scoped. |
| 450 | Pending multi-actuator learning-hold cancellation unwinds only applied portions. | Clean: fleet partial learning pause. |
| 451 | Ask-approved RAM return cannot substitute another held intent across review. | Clean: fleet ask RAM return fixture. |
| 452 | Retained migration preference must not activate on unknown original version or unverified identity. | Clean: mock trim migration unknown version/identity manual changes. |
| 453 | Journal corruption or deleted backup/history must withhold activation even when actuator otherwise healthy. | Clean: mock trim migration storage damage cases. |
| 454 | Rollback before/during handoff remains sticky across restart, never starts second writer. | Clean: mock trim migration sticky rollback. |
| 455 | Unsupported cleanup/recreation keeps disabled original rather than pretending removal. | Clean: mock trim migration retain disabled source. |
| 456 | Owner's original edited between retirement phases must stop progression and keep recovery obligation. | Clean: mock trim migration changes at boundaries. |
| 457 | Simultaneous dashboard and mobile notification consent closes one exact decision; old ticket inert. | Clean: native ask intent shared decision fixture. |
| 458 | Notification outcome history remains bounded and does not provide executable reusable consent. | Clean: native ask intent outcome history bounded. |
| 459 | Setup wizard preview and confirmation recheck registry identity, decline unknown/unregistered device and never call equipment services. | Clean: Options offset without registered device; Options manager rechecks then confirms tests. |
| 460 | Source/route review can be shown when missing or duplicate controls, but no identifier leakage or authority. | Clean: Options Planner absence and duplicates. |

## Native functions (R461–520)

| Round | Contract | Outcome / evidence |
| --- | --- | --- |
| 461 | native_schedule.regret: forecast epoch | **F1** Future timestamp makes an early rollback eligible. Require finite nonfuture forecast no older than half the retry window; stale forecast still rejected. |
| 462 | native_schedule.regret: tank reserve freshness | **F1** `enough` from stale/future/missing tank sample can cancel a moved reheat. Require fresh independently timestamped tank reserve. |
| 463 | native_schedule.regret: unavailable plan | **F1** A moved run retained during missing schedule raises AttributeError rather than abstaining. Missing schedule returns false. |
| 464 | native_schedule._same / proven: asynchronous manual edit | **F2** HA service event may occur while local schedule still equals old cloud bytes, allowing old proof to authorize an automatic edit. Invalidate cloud proof by edit generation, and only successful new fetch renews it. |
| 465 | native_schedule.observe: target evidence independent | **F3** User-context or retained/assumed water-heater state served as live target evidence. Reject provenance-marked/optimistic state. |
| 466 | native_schedule.observe: active schedule choice evidence independent | **F3** Separate trusted-selection contract, same predicate defect on select state. Rejected manual and optimistic choice similarly. |
| 467 | native_dhw_queue.persisted: committed queue and receipt atomic read | **F4** Two SELECTs saw different SQLite commits despite writer atomicity. Deterministic two-connection replay before fix falsely reported recovery and omitted already confirmed application. Read both rows in one SELECT. |
| 468 | native_space.heating: same-controller split mode veto | **F5** Template-mode entity on shared device wrongly contradicted MQTT space-heating OFF. Require platform/config-entry match; actual MQTT mode still vetoes OFF when heating. |
| 469 | native_trim_discovery._read/_matches_cache: installed content identity | Clean: rejects symlink, excessive bytes, changed parse/loaded expansion. Existing test_1086_nc1_installed_trim. |
| 470 | native_controllers.adapter_status: linked control and fallback discovery | Clean: intact saved route outranks other failed routes; real tests in test_1653_controllers_adapt. |
| 471 | native_trim_review.async_review_trim: one exact original digest/revision | Clean: rejects ambiguous contenders or changed version, owner, zone, endpoint. Read-only. |
| 472 | native_controllers.orders: per-feature and automatic order | Clean: automatic has feature-specific rank, mixed group flagged separately; controller tests. |
| 473 | native_controllers.choose: preflight group restrictions | Clean: rejects imported-only, enrolled or stopping, binding reason, identical main/backup before saving. No new reproduced defect. |
| 474 | native_space.is_combined: ESP v1 telemetry identity | Clean: exact mqtt sensor/UID and enabled, not generic device name. |
| 475 | native_space.bit: strict state parsing | Clean: missing, arbitrary conversion marker, None refused, case normalized only. |
| 476 | native_space._combined_heating: active mode disagreement | Clean: OFF bit cannot override simultaneous Heating or Heating + DHW. Existing test_heating_has_stopped_only_when_the_unit_says_so. |
| 477 | native_trim_shadow._handoff_toggle: intact journal proof | **F6** Inert backup falsely reports unchanged after a handoff when its journal checksum is corrupt. Verify the checksum before accepting the on/off-only change; valid prior snapshot still recognized. Read-only status, no legacy execution/migration added. |
| 478 | native_quiet.local_minute: HA-local time | Clean: configured timezone rather than server UTC; test_1355_quiet. |
| 479 | native_quiet.inside: window crosses midnight | Clean: modulo interval, equal endpoints not an all-day window. |
| 480 | native_quiet.quiet_hold: only running warm-room/outdoor eligibility | Clean: schedule alone not blanket clearance. |
| 481 | native_quiet.quiet_start: minimum-run and method/house/forecast gate | Clean: comfort/dwell/other protections remain; test_1474_quiet. |
| 482 | native_quiet.quiet_start: remaining real-minute hold | Clean: checks each minute including DST transition, no shortened late-night start. |
| 483 | native_schedule._button: one correct account refresh | Clean: same config-entry/domain and enabled exact suffix, ambiguity yields no proof. |
| 484 | native_schedule.left: quota invalid types and aged reported value | Clean: real cloud quota via trusted current, numeric parse failures None, unknown quota stops new move. Prior quota findings distinct from R465–466 schedule state. |
| 485 | native_trim_settings._save: compare-and-write durable revision | Clean: original snapshot+current pointer+revision history checked in the same transaction, no replacement of captured original. |
| 486 | native_schedule.reserve: another tank's pending/held reservation | Clean: reserves return and fresh claims on other tanks of same account. Existing test_two_tanks_cannot_both_take_the_last_calls. |
| 487 | native_schedule._watch: edit of other named tank | Clean: targeted edit doesn't increment unrelated tank's proof generation. Existing manual edit test. |
| 488 | native_schedule._fetch: fetch failure and timeout | Clean: failure doesn't renew cloud proof; bounded retries and slow tail. |
| 489 | native_schedule._due: settle after command | Clean: minimum 40 seconds before fetching; daily budget checked first. |
| 490 | native_schedule.hygiene: returning own schedule allowed | Clean: held state permits original return while new transfer respects protective window. |
| 491 | native_schedule.refusal: complete moved block | Clean: real moved time range and both blocks, not one-hour proxy; long-block-disinfection test. |
| 492 | native_schedule._moved: verified held schedule structure | Clean: no pending/returning/unconfirmed schedule represented as complete move. |
| 493 | native_schedule.prepare: foreign tank journal | Clean: open change from another target does not get inherited by this tank. |
| 494 | native_schedule._remind: restore overdue and recovery | Clean: persistent reminder even when connection absent; cleared at restored state. |
| 495 | native_planning.horizon: known sane tank dimensions and horizon | Clean: rejects invalid tank size/loss and excessive horizon (test_1086_nc_runtime). |
| 496 | native_planning.horizon: delivery model exact frame | Clean: no invented actuator/delivery proof from nominal tank capacity, mismatched model ignored. |
| 497 | native_planning.horizon: PV residual and capped window | Clean: no partial-hour PV interpolation; battery-configured sources use qualified residual. |
| 498 | native_planning.opportunities: one selected backend/actuator role | Clean: ambiguous target not an opportunity, unsupported switch ignored. |
| 499 | native_planning.opportunities: Celsius room setpoint and bounds | Clean: wrong unit/invalid bounds withheld. |
| 500 | native_planning.opportunities: finite chronological window | Clean: no invalid or reversed interval; physical execution still separately guarded. |
| 501 | native_dhw_queue.request_key: bounded identity and act interval | Clean: exact UUID and finite target/times bounded to 45–60 C and <=1h. |
| 502 | native_dhw_queue.claim: prospective transaction precondition | Clean: refuses nontransactional claim; rollback leaves scheduled request intact. |
| 503 | native_dhw_queue.claim: signed limit for boost/performance | Clean: target must equal exact signed equipment ceiling for non-number routes. |
| 504 | native_dhw_queue.reconcile: missing/mismatched receipt | Clean: no durable-claim replay when separate journal missing/damaged. |
| 505 | native_dhw_queue._note: return confirmation vs pre-send void | Clean: prior pending-only void cannot masquerade as confirmed return; existing queue protocol tests. |
| 506 | native_reserve._step: only heating-OFF step transferable | Clean: non-OFF change rejected; test_only_heating_off_moves. |
| 507 | native_reserve.follow: return after stable primary | Clean: 30 minutes and no holding required for ordinary failback; failed route still must independently confirm. |
| 508 | native_reserve.change: withdrawal from active reserve | Clean: returns permission to original connection atomically without sending equipment command here. |
| 509 | native_tank_curve.reading: disabled sibling | Clean **new control test**: HA enabled-only device inventory excludes disabled old probe, live one remains unique; no unnecessary change. |
| 510 | native_tank_curve.observe: old curve vs permanent saved override | Clean: leaving RAM mode with recorded original curve cannot confirm own curve restored. |
| 511 | native_tank_curve.observe: held target clamped at equipment ceiling | Clean: agreement needed between effective target and independent unit setpoint, not number alone. |
| 512 | native_tank_curve.restore_call: exact matching button | Clean: existing tests reject foreign, disabled, unavailable or missing restore button, accept unpressed unknown. |
| 513 | native_trim_self.Line.confirmed: S1 step timing and both directions | Clean: step from stored before to exact wanted, no late outward acknowledgement. Existing actual native trim tests. |
| 514 | native_trim_self._return: recheck manual ownership after durable marker | Clean: won't overwrite a third manual value while commit pending. |
| 515 | native_trim_self.settle: failed/waiting restore remains open | Clean: no fabricated successful return when bridge unavailable or target moving. |
| 516 | native_trim_self._start: post-commit fence | Clean: rechecks owner, same reading/proposal, stop/inhibit and EMHASS permission before send. |
| 517 | native_trim_self.rescue: stalled source recovery | Clean: DB read error doesn't mark obligation absent or reset rescue wait; actual restore only with recorded mandate. |
| 518 | native_room_night.update: night latch and local midnight | Clean: recorded first verified OFF carries across same night; outside configured interval returns day. Existing test_1642_room_night including DST. |
| 519 | native_prediction.defer: measured fallback and reserve/forecast veto | Clean: stale/future plan ignored, fresh low stock protects tank, conservative whole-band needs recovery; no authority or return postponement. |
| 520 | native_offset_shadow.sample: exact source receipt and data path | Clean: local direct report age, no retained/manual/assumed values or different packet, comparison-only status. Existing test_1439_offset_shadow. |

## Planner backend (R521–580)

|Round|Contract|Reproduced fault → correction|
|---|---|---|
|521|`day_plan.dhw_moves`: best-time move vs another native reheat|Best-time candidate at 12:30 overlapped native run at 13:00; original fallback was guarded, best-time bypassed guard. Reject overlapping alternative, keep original.|
|522|`day_plan.dhw_moves`: accepted best-time reservation vs later move|Same 12:00–13:00 slot allocated to two runs. Reserve accepted alternative in shared occupied set.|
|523|`day_plan.build`: delayed DHW heat and electricity forecast|0.5 kWh need and 4h delay yielded negative heat/electricity when loss was subtracted. Only earlier run adds standing loss, matching existing `dhw_best_time` model.|
|524|`plan_builder.prices`: disabled dynamic price source|Late retained state from disabled Nordpool registry still supplied future forecast prices. Withhold untrusted live source.|
|525|`plan_builder.prices`: disabled generic scalar or flat-list source|Same root for fixed-contract generic scalar/list where stale record otherwise extrapolated. Withhold.|
|526|`plan_builder.prices`: source switch during Recorder await|Old 0.1 rate returned after owner switched to 0.4 tariff. Recheck exact source after await; require fresh plan.|
|527|`plan_builder.export_price`: disabled source|Disabled export 0.12 rate was still treated as opportunity cost. Withhold. Published and scalar import helpers guarded too.|
|528|`day_plan.house_plan`: fractional DST civil horizon|Lord Howe half-hour spring gap compressed between today's final complete hour and tomorrow; solver treated separated slots as adjacent. Stop lookahead at first discontinuity.|
|529|`day_plan.delayed_advice`: discontinuous hour list|Solver was called with 09, 10, 12 as contiguous hourly physics. Stop at gap, require >=3 contiguous slots.|
|530|`price_shift.decide`: monetary attribution in heating advice|Combined 2.15 (2 DHW + 0.15 heating) was claimed by preheat. Use heating comparison, keeping legacy payload fallback.|
|531|`weather_forecast.parse`: oversized numeric provider row|400-digit malformed temperature raised OverflowError, discarding good neighbors. Treat bad number as unknown, preserve valid forecast.|
|532|`solar_planner._battery_observations`: disabled single-battery SoC|Retained 90% on disabled registry would allocate solar without covering the real battery need. Withhold disabled source.|
|533|`solar_planner._fleet_soc_sample`: disabled bank aggregate SoC|Same issue on strict bank manual source; explicit registry enabled check.|
|534|`solar_planner._battery_observations`: single SoC during history await|90% became unavailable while Recorder read, but stale 90% returned. Read current state only after await and recheck registry.|
|535|`solar_planner._battery_observations`: manual bank SoC during history await|Initially valid 90%, then unavailable; requalify strict sample after history.|
|536|`solar_planner._battery_observations`: weighted member unavailable mid-read|Two members at 80%, one disappeared during histories; stale combined 80% returned. Requalify all current states before aggregating.|
|537|`plan_tariff_evidence.evidence`: declared provider rows vs unrelated/generated cost entity (`test_1494_plan_tariff_evidence`).|
|538|`plan_tariff_evidence.fixed_evidence`: confirmed fixed scope supplies prospective estimates but not historical observations (`test_1494_fixed_plan_scope`).|
|539|`fixed_tariff` confirmation changed while options form open; stale confirmation rejected (`test_1494_stale_confirmation_and_plan_quotes`).|
|540|`plan_builder.async_refresh`: proof invalidated on simultaneous import and export rate modifications while awaiting provider; original internal plan not relabelled (`test_rate_source_changes_during_plan_refresh`).|
|541|`plan_builder._be_import`: live all-in retail quote vs formula adders, exact current bounds (`test_1840_be_price_planner`).|
|542|`plan_builder._be_export_flat`: independent injection entity without matched import has no prospective scalar (`test_injection_price_without_pair_has_no_future_scalar`).|
|543|`plan_tariff_evidence.declared`: missing Belgian interval cannot certify a complete cost (`test_gap_cannot_certify_full_cost_or_current_scalar`).|
|544|`tariff_preview.async_configured_preview`: mixed denomination cannot become a cached verified preview (`test_configured_nordpool_preview_rejects_mixed_currency`).|
|545|`plan_builder.prices`: provider ending quote cannot leak into next day on DST (`test_dynamic_quotes_expire_at_provider_boundaries`).|
|546|`day_plan.step_mean`: partial known quarter-hour not a full-hour dynamic rate (`test_dynamic_step_mean_requires_a_quote_for_the_whole_hour`).|
|547|`plan_builder.flat_price`: only fully bounded one-day identical series, not an expired/short/absent horizon (`test_1839_fixed_price_preheat`).|
|548|`tariff_preview._energyzero_intervals`: legacy hourly service fallback vs modern quarter schema (`test_energyzero_bounds_and_legacy_hourly_schema`).|
|549|`tariff_preview._rows`: current Octopus scalar does not overwrite a valid event interval (`test_octopus_current_scalar_does_not_discard_verified_later_rates`).|
|550|`tariff_cache.merge`: source-specific persistent quote reuse on restart (`test_auto_outage_partial_refresh_restart_and_market_switch`).|
|551|`tariff_cache.merge`: persistence read/write error preserves actual live quote (`test_store_failure_still_shows_fresh_quotes`).|
|552|`tariff_cache.day_bounds`: repeated local hour retains two distinct absolute quote bounds (`test_dst_two_repeated_slots_keep_distinct_bounds_and_signed_quotes`).|
|553|`pv_forecast_cache.async_live_grids`: fractional-timezone complete local slots without unnecessary complete UTC slot (`test_live_grids_do_not_require_a_complete_utc_hour_for_local_coverage`).|
|554|`pv_forecast_cache._provider_slots`: duplicate ISO offsets and naive timestamp cannot double count (`test_repeated_iso_offsets_do_not_double_budget_and_naive_time_is_not_local`).|
|555|`pv_forecast_cache._combine`: missing one roof array cannot masquerade as zero when another refreshes (`test_refreshed_hours_win_and_other_arrays_are_never_assumed_zero`).|
|556|`pv_forecast_cache.async_read`: stalled provider retains bounded same-day preview (`test_stalled_provider_uses_same_day_snapshot`).|
|557|`pv_forecast_cache._stored`: corruption and mismatched persisted keys don't serve values (`test_corrupt_or_mismatched_persisted_rows_are_not_served`).|
|558|`solar_plan.learn/corrected`: bias correction enabled only if it beats raw out-of-sample (`test_forecast_bias_is_learned_and_used_only_with_skill`).|
|559|`solar_plan.base_load`: heat-pump meter removed from house consumption and sparse local hour stays unknown (`test_base_load_battery_and_ramp`).|
|560|`solar_plan.battery_model`: configured capacity vs learned from complete history, finite demand allocation (`test_base_load_battery_and_ramp`, `test_battery_allocation_cannot_use_nonfinite_capacity_or_charge_power`).|
|561|`solar_plan.ramp_minutes`: threshold requires sufficient samples/runs (`test_base_load_battery_and_ramp`).|
|562|`solar_plan.plan`: max storable heat and minimum boost guard (`test_plan_sizes_and_times_the_boost`).|
|563|`solar_plan.plan`: unknown PV hour breaks a consecutive solar block (`test_solar_boost_cannot_span_an_unknown_pv_hour`).|
|564|`solar_planner.battery_target`: configurable local target hour vs charge early if no deadline (`test_battery_target_options`).|
|565|`solar_planner._battery_need`: current SoC below target, but missing charge rate withholds spare (`test_manual_battery_soc_keeps_metering_and_reserves_solar`).|
|566|`solar_planner._battery_observations`: capacity-weighted baseline rejects incomplete or old percentage evidence (`test_live_and_historical_weighted_soc_requires_complete_fresh_percent_samples`).|
|567|`solar_planner.async_refresh`: distinct complete-bank charge/discharge intervals required before learning charge rate (`test_bank_rate_uses_only_complete_valid_charge_and_discharge_intervals`).|
|568|`solar_planner.async_refresh`: absent storage/meter means no invented solar boost (`test_planner_without_meters_or_storage`).|
|569|`day_forecast.forecast`: heat and room observations, confidence below minimum number of prior validation days (`test_confidence`).|
|570|`day_forecast.restore_hours`: invalid persisted hour bucket keys excluded (`test_hour_accumulator_and_restore`).|
|571|`day_forecast.forecast`: forecast sum vs persistence with cloud-weighted clear-sky solar (`test_forecast_with_the_weather`).|
|572|`weather_forecast.window`: weather only for today's horizon must not be logged and scored as day-ahead forecast (`test_weather_only_for_today_does_not_log_a_tomorrow_forecast`).|
|573|`day_expect` forecast scoring: existing day-ahead log qualified even without published building fit (`test_a_logged_forecast_is_scored_without_a_published_fit`).|
|574|`plan_builder.supply_fit`: too few samples use default, one outdoor temperature remains stable (`test_supply_from_the_heating_hours`).|
|575|`day_plan.house_plan`: cold measured initial state used for both comparisons (`test_a_cold_room_is_no_loss_of_the_plan`).|
|576|`heat_load`/`house_plan`: full electrical cap retained even at poorer higher-output COP (`test_more_heat_in_an_hour_costs_efficiency`).|
|577|`price_shift.advice_outcome`: dynamic positive or negative quote comparison, fixed or gapped slots never prove the shift (`test_tariff_evidence_rejects_flat_fixed_and_gapped_windows`).|
|578|`price_cost.day_item`: repeat-hour DST distribution cannot manufacture savings; incomplete tariff costs retained as partial (`test_775_777_price_cost`).|
|579|`steady_heat.estimate`: insufficient storage learning leaves separate steady demand, not a room/compressor control plan (`test_continuous_runner_gets_demand_estimate_not_a_room_plan`).|
|580|`plan_builder._joint_heat_status`: unverified handoff explicitly withheld by integration entry point (`test_joint_advice_withholds_unverified_handoff_in_real_planner`).|

## Planner card (all tabs) (R581–640)

| Contract | Result |
|---|---|
| R581 Baseline Today renders, role=tablist and panel, narrow chart responsive SVG | Clean |
| R582 Unavailable Plan with retained attributes | Clean, waiting |
| R583 Unknown Plan scalar can legitimately mean no upcoming recommendation | Clean; preserve |
| R584 Reversed horizon | Defect: invalid day accepted |
| R585 Zero-length horizon | Defect: invalid day accepted |
| R586 Missing timestamp in price row | Defect: Intl RangeError crashes card |
| R587 Future plan snapshot | Defect: treated as current recommendation |
| R588 Expired day snapshot | Clean |
| R589 Connection lost with retained plan | Clean stale marker |
| R590 Currency mismatch | Clean rejection |
| R591 Historical dynamic price not prospective proof | Clean |
| R592 Historical verified price remains displayed | Clean |
| R593 Weather missing: forecast-dependent action expires | Clean |
| R594 Optional missing PV does not gate unrelated action | Clean |
| R595 Native scheduled action independent of forecast | Clean |
| R596 Regional locale normalization | Clean |
| R597 Explicit language wins | Clean |
| R598 Escape untrusted text | Clean |
| R599 Folded civil hour disambiguated | Clean |
| R600 Missing action timestamp | Defect: Intl RangeError |
| R601 Fresh tank current reading | Clean |
| R602 Disconnected tank not live | Clean |
| R603 Disconnected tank retained as dated history | Clean |
| R604 Unavailable tank reading not live | Clean |
| R605 Unavailable tank sensor cannot certify upcoming native schedule | Defect |
| R606 Unavailable tank cannot certify native reheat interval; older detail page stale current reheat/temperature | Defect |
| R607 Tank data freshness deadline | Clean |
| R608 Future tank sample | Clean |
| R609 Physically out-of-range tank | Clean |
| R610 Valid independently reported schedule with stale tank temperature | Clean; keep schedule distinct |
| R611 Native schedule expiry | Clean |
| R612 Missing interval cannot be labelled scheduled | Defect: undefined equals undefined |
| R613 Evidence of matching native schedule | Clean |
| R614 Optimizer moved reheat is proposal | Clean |
| R615 Expired one-off preview hides target | Clean |
| R616 Approval deadline must schedule browser redraw | Defect: ask_pending missing timer deadline |
| R617 Pending approval blocks duplicate request | Clean |
| R618 Elapsed deadline cannot prove completion of active run | Clean |
| R619 Named cancellation ticket; offline preview/request and direct click blocked | Defect: disconnected UI offered action and sent websocket call |
| R620 Out-of-bound boost target | Clean |
| R621 Unavailable savings controller ledger is not current | Defect |
| R622 Unknown savings scalar can still report archived comparison | Clean preserve |
| R623 Numeric strings merged as arithmetic | Defect: concatenates 01.22.3 |
| R624 Unavailable savings baseline cannot claim current estimate | Defect |
| R625 Foreign denomination controller cost | Clean |
| R626 Partial cost-day controller coverage | Clean |
| R627 Documented fallback kWh x price | Clean |
| R628 Invalid solar counterfactual date | Clean |
| R629 Advice paging range cap | Clean |
| R630 Superseded advice hidden by default | Clean |
| R631 Valid settings numeric field | Clean |
| R632 Invalid step | Clean |
| R633 Invalid range | Clean |
| R634 Explicit blank resets stored override | Clean |
| R635 Incomplete browser number e.g. 1e must not clear option or permit save | Defect |
| R636 Wrong settings readback not confirmed | Clean |
| R637 Native status belongs to selected installation | Clean |
| R638 Offline native status not displayed as acting | Clean |
| R639 Polish notification language shown as English | Defect |
| R640 Unavailable EMHASS bridge not presenting pending plan | Clean |

## EMHASS (R641–700)

| Round | Distinct invariant / result (all regression evidence synthetic or existing repository fixture) |
|---|---|
|641| **Fixed** repeated identical explicit meter energy with later HA receipt was incorrectly classified as conflicting: 1 paired slot → 0. Preserve original receipt; key exact value by interval. |
|642| **Fixed** explicit complete=false/reset=true meter correction failed to revoke an accepted pair and its chart history. Both correction variants now revoke existing data only, while an initial incomplete sample can still become complete. |
|643| **Fixed** a complete witness for another study or run revoked prior verified savings even though unrelated incomplete witnesses correctly did not. Require matching study and generation before revocation. |
|644| **Fixed** fractional meter slot was truncated to integer in History.add and shown against an unrelated whole-second plan interval. Reject fractional exact evidence. |
|645| **Fixed** YAML/direct connection runtime accepted a template-derived cumulative energy sensor despite setup explicitly ruling it out; false exact pair. Runtime matches setup's excluded providers. |
|646| **Fixed** an approximate HA report-time interval could overwrite exact hardware boundary evidence in history. Real exact rows take precedence. |
|647| **Fixed** failed HA Store checkpoint propagated out of bridge update, leaving previous captured report active/fresh for native veto. Publish unavailable status and no prospective plan on write failure; storage dirty flag remains retryable. |
|648| **Fixed** infinite proposed grid power was accepted by cost comparison. Both forecast inputs must be finite numerics. NaN tariff mismatch already failed, retained guard. |
|649| **Fixed** empty original/proposed forecast returned zero cost without evidence. No empty forecast cost. |
|650| **Fixed** revocation while preview proof store write was awaiting could be overwritten with pending and return ready. Check state again after await; revoked proof cannot be revived by that write. |
|651| **Fixed** draw overlay inserted duplicate consumer id dcm_dhw when another existing consumer used that identity. Reject instead of mutating topology. |
|652| **Fixed** learned minimum silently overwrote user-selected min_power=0 to force startup cost. Preserve explicit zero rather than invent a minimum. |
|653| **Fixed** native guard admitted a matched report from another entry or retired bridge. Bind entry/revision/link and open bridge; exactly one active interval required, malformed input blocks. |
|654| **Fixed** malformed retained history row/key crashed entire sensor startup or polluted exact evidence. Validate rows individually; keep valid rows. |
|655| **Fixed** massive finite cost operands overflowed to an infinite published cost. Reject nonfinite result. |
|656| **Fixed** reference dry-run could report status ok but infeasible true while comparative cost and proof still returned ready. Use same successful preview envelope checks as enriched run, not only status/dry_run flag. |
|657| **Fixed** format 1.2 effective-start metadata could conflict with full duration while parser accepted nominal grid as exact. Require effective-start equals native timestamp when present, preserving deliberate shortened-slot refusal. |
|658| **Fixed** forecast comparison used nominal 30m in both runs even when reference duration was shortened; reject mismatched effective timing. |
|659| **Fixed** cost comparison accepted reversed import/export signs, contrary to documented upstream P_grid_pos/P_grid_neg. Reject materially wrong sign (tiny solver tolerance retained). |
|660| **Fixed** contradictory exact intervals without frozen plan were overwritten into historical reference median and could be republished. Keep conflicts in bounded 24h observation window, never include contradictory reference. |
|661| **Fixed** malformed persisted root array crashed History.load; ignore incompatible shape. |
|662| **Fixed** invalid saved plan entry blocked recovery of subsequent valid pre-issued measurement. Keep only well-shaped finite four-number plan records; actual Store load + Bridge.restore_history test. |
|663| HTTPS bare origin permits public names with certificate verification (HA client uses default SSL policy, no ssl=False). Existing transport/origin review, no new defect. |
|664| Plain HTTP approved LAN address and local DNS forms, including RFC1918 and Tailscale CGNAT, accepted as designed in #1897. Existing test_plain_http_stays_at_home. DNS names rely on user's local DNS; no active DNS security or MITM trial claimed. |
|665| HTTP refuses explicit external literals, encoded numeric hosts, multicast, public DNS name (test_plain_http_never_leaves_home). No new defect in syntax checks. |
|666| Bare origin rejects path/userinfo/fragment/query/invalid port/control chars (test_yaml). No new defect. |
|667| Token minimum printable length and mapping confirmation checked before persisted connection (test_yaml). Credentials never present in rendered connection report. No new defect. |
|668| Baseline and witness must both be configured, distinct from meter and each other (test_yaml). No new defect. |
|669| Automatic sync restricted to dedicated optimizer, load 0 and 30m step (test_yaml/test_sync_and_revisions). No new defect. |
|670| Transport never follows redirect or reuses HA credentials (test_transport). No new defect. |
|671| Streaming byte limit 2MB enforced independently of JSON parser (test_transport). No new defect. |
|672| Transport rejects non-object JSON, status !=200, authentication failure; live solve text acknowledged but plan verified separately (test_transport). No new defect. |
|673| Timeout and network failures make connection unusable, no current plan (test_sync_and_revisions and test_connection_is_distinct_from_plan_availability). No new defect. |
|674| Version 0.20.0 successful format 1.1 fixture accepted; upstream exact tag confirms last-run, plan, dry-run endpoints. No new defect. |
|675| Fresh 0.20.0 and 0.21.0 no-run real upstream implementation retains schema version despite nullable schema docs; DCM accepts reachable API without current plan (test_connection_is_distinct_from_plan_availability). No new defect. |
|676| 0.21.0 standard full-step format 1.2 and newer additive same-major formats accepted (test_a_newer_release_is_read_by_its_plan_format + new effective-start regression). No new defect for ordinary full slots. |
|677| Unsupported major or unequal plan/run format versions fail closed (test_bad_plan_envelopes_fail_closed). No new defect. |
|678| UTC explicit timestamp required, no naive or local-offset guessing (test_bad_plan_envelopes_fail_closed). No new defect. |
|679| Last-run generation and plan generation must match; re-read of last-run race and regressions denied (test_sync_and_revisions). No new defect. |
|680| Future generation or postdated capture denied, no already-issued retrospective plan credibility (test_invalid_capture_or_grid/test_bad_unverified_or_late_plan). No new defect. |
|681| Noncontiguous/reversed grid, oversize rows, malformed row types rejected (test_bad_plan_envelopes_fail_closed). No new defect. |
|682| Truly shortened first slot remains deliberately unqualified, not silently counted as full energy (test_a_shortened_first_step). This is a conservative compatibility limitation, not a feature claim. |
|683| Invalid load identity, nonfinite/bool/negative/oversized load watts denied (test_invalid_scope/test_bad_plan_envelopes_fail_closed). No new defect. |
|684| 48h horizon and bounded plan/outcome sizes, only completed preissued outcomes (test_oversized_outcome_set_and_invalid_evaluation_time_rejected). No new defect. |
|685| Civil day DST 46/48/50 slots verified instead of rigid 48 only (test_sync_local_calendar_days). No new defect. |
|686| Grid-phase transition does not join meter observations across incompatible intervals (test_phase_change_never_stitches_or_double_counts). No new defect. |
|687| Counter monotonicity, gaps, resets and invalid boundary replacement guarded (test_counter/test_invalid_boundary_invalidates_prior_counter/test_reset_inside_transition_is_not_stitched). No new defect. |
|688| Store restart only retains pre-issued plan and exact readings, never commands/authority/savings (test_recover_comparison_without_authority). No new defect. |
|689| Local reference median uses distinct historical day once, not repeated DST clock or nonmatching minute (test_reference_preserves_local_minutes_around_half_hour_dst_gap). No new defect. |
|690| Whole-pump comparison denied for space plan without tank mapping; heating-only meter uses space load only (test_uncertain_space_plan_does_not_score_whole_pump/test_completes_mapped_pump_or_explicit_room_meter). No new defect. |
|691| Topology binding must identify unique HP and storage; source-flow order respects user load offsets (test_isolated_copy_and_drift). No new defect. |
|692| Enrichment numeric-only copy, existing bounds, forecasts and separate load preserved; duplicate building loss avoided (test_runtime_inputs_and_building_consumer). No new defect. |
|693| Settings/preview/history storage per-entry, unload retirement fences active writes (test_emhass_entry_removal/test_disconnect_cannot_recreate_history_after_an_in_flight_refresh/test_history_retirement_drains_an_active_store_write). No new defect in normal retirement. |
|694| Runtime conflicting topology/frequency/load count returns original payload rather than overriding, monitor never solves (test_runtime_inputs_and_building_consumer/test_flow_and_schedule). No new defect. |
|695| Paired comparison alone cannot claim saving; needs independent baseline + exact matching witness, tariffs and comfort, loss preserved signed (test_meter_study/test_loss_tariff_and_clock_rollback/test_paired_energy_and_temperature_agreement_no_attribution). No new defect. |
|696| Closed loop requires revision/device binding and two separate persistent power reports; Ask/Act consent remains native gate (test_feedback_fencing and test_feedback_roundtrip native simulations). No new defect. |
|697| Room plan requires sufficient uninterrupted run/rest duration; native frost/comfort safety remains authoritative (test_room_plan_needs_a_block_as_long_as_the_shortest_run_or_rest/test_a_planned_rest_stops_from_the_target). No new defect. |
|698| Tank execution requires unique mapped tank-only slot plus sufficient energy and current plan, native guards remain (test_the_tank_boost_needs_one_mapped_tank/test_tank_execution/test_tank_mode). No new defect. |
|699| Export COP fit only independent steady meter-paired heat, explicit measured range not rated, fresh sourced room temperature and known tank units (test_units_and_carnot_fixture/test_ready_draft_uses_fresh_room_and_tank_and_known_units/test_model_cache_interval_and_failure_are_safe). No new defect. |
|700| Learned draw profile abstains on unknown weekday, misaligned DST or absent tank (test_draw_profile_alignment_missing_day_observed_quiet_and_dst). No new defect. |
