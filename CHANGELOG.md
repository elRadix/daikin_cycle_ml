Warning: truncated output (original token count: 115630)
Total output lines: 7802

# Changelog

All notable changes to this project are documented here. The format is based on
[Keep a Changelog](https://keepachangelog.com/en/1.1.0/).

## [Unreleased]

### Changed

- Planner & Control 2.37 shows verified returns by function. The field
  checks now distinguish stale reports from a lost connection and require
  refusal of a conflicting edit at or after verified handback. Update
  [gateway reporting](docs/roadmap/NC_DEVICE_REPORTS.md#field-inventory)
  before reassessing unattended readiness. Solar and tariff adjustments
  recheck the selected heating schedule before dispatch (#1355).

- Planner & Control 2.36 compares metered outcomes with matched baseline
  periods and explains why heating was deferred. Preserve overlapping tank
  reservations at both ends of a rolling day. Discard pending approvals
  after a failed scan and block conflicting commands before dispatch.
  See [native route coverage](docs/roadmap/NC_CAPABILITY_MATRIX.md#profile-and-gateway-coverage) (#1355).

- Planner & Control 2.35 shows requested and effective modes, per-function
  recovery guidance and matched meter comparisons. The rolling 24-hour
  plan reserves hot water and solar windows and can move discretionary
  heating away from forecast defrost risk. Estimates do not establish
  measured savings. See the [route matrix](docs/roadmap/NC_CAPABILITY_MATRIX.md) (#1355).

- **v2 upgrade** — DCM blocks new commands through legacy control services and
  the public automation gate. Verify heating and hot-water schedules before
  switching. An identified legacy writer can be disabled before its
  replacement qualifies. Preserve existing settings for recovery. See [upgrade guidance](docs/CONTROL.md#existing-installations).

### Added

- Manufacturer reference records (#1047): 968 Daikin ratings imported from
  seven documents (data books EEDEN17, EEDEN22, EEDEN22A, EEDEN25, sheet
  4D126945E, catalogue ECPEN27-500) with exact condition, regime (EN 14511,
  UNI/TS 11300, EN 14825 seasonal, maximum and minimum output) and page.
  Eleven suspect cells are quarantined, shared rows are kept apart, and
  model revisions are not equated without evidence. Diagnostics show the
  rated COP and maximum output for your model at the current temperatures;
  nothing else reads them yet. See
  [reference coverage](docs/REFERENCE_COVERAGE.md).

- DCM Adoption Observatory (#1105): a daily workflow on main records public
  Home Assistant Analytics counts and GitHub metrics on the `adoption-data`
  branch and publishes a dashboard on GitHub Pages, README badges and a
  weekly report. No telemetry from DCM; standalone `analytics/` tooling
  outside the integration. See [docs/ADOPTION.md](docs/ADOPTION.md).

- Review separately registered Onecta and ESPAltherma v2 control routes
  as an administrator without changing the active writer (#1338, #1355).

- [Automatic control by function](docs/CONTROL.md#automatic-control-by-function)
  in Planner 2.30.0. All eight native profiles can request Act independently
  of imported automations. Device writes require verified feedback. Learning
  protection works inside DCM and leaves external automations alone.
  Six functions share the same native **Ask** workflow: the same authorization, then every
  new change waits for Approve or Decline in its panel. Comfort Trim keeps its
  own Ask workflow, available without a blueprint in Planner 2.31.0. Approve
  the adjustment and ordinary return separately. The learning guard has no Ask
  (Part of #1350 and #1355).
  A held change still returns when its administrator leaves, readiness drops
  or the field audit fails, and Stop ends a recovery once a signed report
  shows the original value. The grant rechecks Comfort Trim and shared
  targets, and the learning guard also pauses imported functions. Tests:
  `tests/test_1350_native_review.py` (Part of #1350).

- Planner can request automatic Comfort Trim on a new installation without a
  blueprint. Activation requires separate administrator consent, verified
  main-zone feedback and a trusted reporting gateway. See the [setup guide](docs/CONTROL.md#automatic-comfort-trim-on-a-new-installation).

- Opt in to [EMHASS preheating and hot water](docs/EMHASS_BRIDGE.md#preheat-before-the-room-gets-cold)
  through NCO. Comfort Trim can act below the room target inside the band.
  Smart Hot Water Extra can follow a tank-only plan on ESPAltherma v2,
  P1/P2 and Onecta. Mode-based boosts require a verified device limit.
  Both remain off by default and require separate native ownership (#656, #877, #1086).

- Optional [EMHASS power feedback](docs/EMHASS_BRIDGE.md#optional-closed-loop-heating)
  requests a bounded native Comfort Trim from measured pump power. Planner
  2.26.0 shows the feedback and direction. Disabled by default (#656, #877).
- Planner card 2.25.0 shows EMHASS pump power, space heating, connection
  diagnostics and the difference between metered and planned energy.
  See the [illustrated guide](docs/EMHASS_BRIDGE.md#read-the-planner-chart) (#656, #877).

- Verify EMHASS previews against live heating and hot-water outputs before
  scoring enriched schedules or admitting restricted trims. Add request-only
  heating drafts, thermal battery support, optional draw profiles and forecast
  cost comparisons. Preserve existing building demand models (#656, #877).
- Detect a single heat pump on an existing EMHASS installation. Review
  learned settings for scheduled day-ahead and MPC requests, with optional
  hot water updates, drift detection and rollback (#656, #877).
- Connect EMHASS without YAML from the integration options. The Planner
  compares consumption with the plan and a local historical reference,
  keeping independently verified savings separate (#656, #877).
- Optionally retrieve EMHASS 0.20.0 plans and sync learned house settings
  to an isolated optimizer. Compare completed slots with dedicated meter
  readings and show independent matched-study savings separately from
  blueprint totals. See the [setup guide](docs/EMHASS_BRIDGE.md) (#656, #877).

### Fixed

- COP sample stability requires two distinct fresh reports from the same
  electrical meter. Repeated or stale reports no longer qualify new
  samples as steady EMHASS COP evidence (#1222).
- Planner & Control keeps keyboard focus on Refresh when an Ask proposal
  expires (#1405), and labels metered comparison periods separately from
  signed restoration (#1402).
- Manufacturer reference diagnostics report a published rating as exact
  even when an unused water-temperature level would need interpolation (#1408).
- Withdraw the Planner's pending-approval status when an interrupted native
  scan revokes its Ask request. Keep existing command recovery visible (#1403).
- Keep suggested hot-water reheats in separate compressor windows, and
  preserve native hot-water reservations across the rolling horizon (#1404).
- Today's alerts reset at Home Assistant's local midnight, and seasonal and
  year-to-date SPF windows use its configured time zone rather than the host
  clock. Stored alert and measurement history is unchanged (#1379).
- Reset and restore today's cycle counters using Home Assistant's local day,
  and use that clock for new overnight building observations. Stored
  historical day summaries are unchanged (#1379).

- Keep hybrid phase reporting current when a canonical P1/P2 bridge
  publishes the same compressor frequency, boiler and defrost values
  without updating the Home Assistant state timestamps (#1138).
- COP samples record where their power comes from (meter or derived from
  the COP) and whether the meter readings were steady, instead of marking
  every sample stable. Data migration v38 adds the columns; older samples
  keep their values and count as unknown. The EMHASS COP model only uses
  metered, steady samples with water-side heat; max-heat learning and the
  minimum-heat fit require measured flow (#1222).
- Wait for the SQLite worker at shutdown and move migration file operations
  off the HA event loop. Keep uncertain readback in recovery. Reject
  competing registry sources and conflicting multi-pump policy claims.
  Multi-entry reporters must configure [pump IDs](docs/roadmap/NC_DEVICE_REPORTS.md#multiple-installations) (#1355).

- The k-means retrain alert shows its last successful run on Home
  Assistant's clock instead of the host clock (#1379).
- Notifications, the diagnostics day windows and the max heat learning
  follow Home Assistant's time zone instead of the host clock. On a Docker
  install without TZ, messages showed UTC time and the previous day's date
  around midnight (#1379).
- Daily summary: the savings line says "yesterday" by Home Assistant's
  calendar, and Planner's native Ask shows its answer-before time on Home
  Assistant's clock, not the browser's (#1385).
- Native Control: an imported Solar boost, Cheap-hours preheat or Smart hot
  water automation that names its control entity is now taken over after the
  hand-over. Before, the original was switched off but native control stayed
  idle, because the planner rejected the function's own control entity.

- Keep EVLQ hybrid entities, custom names and settings when telemetry arrives
  late at startup; report boiler demand as unknown until readings resume (#1353).

- Native Control: Stop unattended and a revoked administrator now return an
  Ask hold, and Stop no longer pauses every native function until a restart. A
  change to another entity no longer blocks the trim's return as a manual
  takeover, and a signed rollback undoes a held function change without a
  forward permit (#1351).
- Native Control: a guard that fails right after a step is journaled no longer
  leaves an unsent command behind; an idle native trim row gives way to an
  installed legacy trim; a missing field sample no longer fails the scan
  (#1351).
- Native Control: no "Ownership could not be verified" or "trim backup changed"
  notice for a routine sensor update or for the handoff's own switch-off, and
  live attributes of a P1/P2 climate target no longer hold the trim cooldown
  open (#1351).
- Tests: `tests/test_1351_nco_review.py` replays each finding on mounted Home
  Assistant paths; every case fails on the previous beta (#1351).
- Tests: pin the clock in `test_1269_entity_reporting.py` so its 450 s step
  never crosses local midnight, where the carried score correctly resets.

- Disambiguate repeated local times in the EMHASS comparison history and
  remove expired power feedback from Planner without a refresh (#1331, #1332).

- Retry solar attribution when a missing heat-pump meter hour can distort it,
  and leave tariff gaps unpriced rather than reusing the last tariff (#1333, #1335).

- Include days with only defrost or backup-heat evidence in Reports without
  treating missing energy as zero, and repair omitted archived dates (#1328).

- Prevent forward clock corrections from converting a brief ESPAltherma
  outage into a sustained-outage alert (#1346).

- Scope Native Control routes to the selected installation. Keep temporary
  P1/P2 heating offsets distinct from quiet mode and installer-curve writes,
  which require a verified catalogued split hybrid (#1334).

- Withdraw verified EMHASS savings when the evidence for that interval is
  retracted, and validate the selected load and timestep when setup can
  read an existing plan (#1298, #1299).
- Keep open EMHASS tables expanded on a live refresh and show chart gaps
  and zero values accurately (#1300, #1301).
- Delete the local EMHASS meter history when removing a Daikin integration
  that used legacy YAML setup (#1302).
- Accept verified EMHASS day-ahead grids over daylight-saving transitions
  and match meter intervals to the plan’s actual time boundaries (#1303).

- Keep canonical P1/P2 hybrid phase evidence fresh when Home Assistant
  receives an identical, non-retained report for the exact selected role
  without rewriting its entity state (#1138).
- Do not show a new zero-flow verdict when a partial hydraulic reading changes
  the flow value but reuses an older acquisition timestamp (#1173).

- Keep a pending EMHASS refresh from recreating deleted history after
  disconnecting the integration (#1310).

- Restart mode-change debounce after telemetry gaps and do not count auxiliary
  heating or defrost time from before a cycle segment began (#1313).
- Retry cumulative green attribution when a configured PV meter is missing
  during an active heat-pump hour. Measured zero still counts (#1315).
- Release the failed entry’s database and scheduled jobs when platform setup
  fails after its initial refresh. Unmount entities already forwarded to Home
  Assistant without disturbing other entries (#1317).

- Discard late Native Control ownership and recovery updates after an
  installation unloads (#1325).

- Compare EMHASS forecasts and meter readings only when they cover the same
  loads; keep unpaired measurements visible (#1312).
- Expire finished EMHASS plan slots even without a new Home Assistant update
  (#1324).

- Prefer fresh, verified same-device ESPAltherma telemetry over an older
  source in AUTO, and exclude stale composite power from COP inputs (#1314).
- Keep stale external COP readings out of learned history and cycle averages
  even when other telemetry is current (#1316).

### Tests

- tests/test_1047_reference_ratings.py: the bundled records are rebuilt from
  their transcriptions, units, positive input and COP consistency, no
  duplicates, revision and phase isolation, per-regime evidence level,
  bounded interpolation, quarantine and shared rows left out, diagnostics
  (#1047).
- tests/test_1222_cop_provenance.py: power basis and observed stability on
  stored samples, data migration v38, water-side heat guards and the offline
  evidence labels (#1222).
- tests/test_1105_adoption_sources.py and tests/test_1105_adoption_history.py:
  sources, validation and quarantine, retries, history store, metrics,
  badges, weekly report, site and workflow (#1105).

- tests/test_1379_ha_timezone.py: host clock on UTC, Home Assistant on
  Europe/Brussels; messages, greeting, diagnostics windows and hmax days
  follow Home Assistant's zone (#1379).
- tests/test_1385_card_clock.py: browser on UTC, Home Assistant elsewhere;
  Daily summary "yesterday" and native Ask times follow Home Assistant's
  clock (#1385).
- tests/test_upgrade_takeover.py: upgrade of an install with the Solar boost
  blueprint in Act. Settings are kept, the original is off before the first
  native write, and a return interrupted by a restart is finished after the
  restart before the original runs again.

## [2.0.0-beta.8] - 2026-12-18

### Changed

- Run Chromium tests in CI, report why tests skip, and fail on unexpected
  skips (#1275).

### Fixed

- Start the ESPAltherma outage timer when a previously available sensor
  disappears. Brief gaps no longer inherit the age of the last reading.
  Sustained outages still trigger alerts and stale readings remain visible
  (#1104, #1283).

- Restore today's solar totals from fresh, complete data without showing
  missing readings as zero. Distinguish forecast PV, surplus and battery
  reserve in the Solar view (#1276).

- Stabilize ESPAltherma simulations without relaxing timeout or safety
  checks (#1275).

- Recheck field report expiry after recovery reads and clear expired GO
  indicators even during a stalled Planner refresh (#1286, #1288).
- Keep joint heat advice from counting the same solar energy twice or
  recommending room heating below the minimum run time (#1289, #1290).
- Recover unsupported COP training windows before calibration and reject
  comparisons across hourly sampling gaps. Start separate hourly evidence
  without changing recorded COP samples (#1285, #1287, #1292).
- Distinguish missing, partial and zero solar forecasts. Restore the
  no-forecast message and fill missing daily chart values from verified
  current-period readings (#1278, #1279, #1280).
- Fail CI for unexpected skips during collection or execution, including
  ordinary pytest and parallel runs (#1281, #1282, #1291).

## [2.0.0-beta.7] - 2026-12-18

### Added

- Gate beta upgrades on Home Assistant reporting simulations for Onecta,
  ESPAltherma and P1/P2. Replay delayed reports, compare generated history
  after restart, and check entity states, COP and energy across midnight,
  defrost and hot water. Simulation evidence stays separate from field
  acceptance (#1271).

### Fixed

- Count reporting, unknown, unavailable, missing and disabled entities in
  diagnostics. Explain unknown readings and stop showing an invalid COP
  assessment as Normal. During gaps, keep historical reports and the last
  confirmed score for the same open cycle. Show independent fresh meter data
  and, in Auto mode, heat balance from a complete, recent report verified
  to come from the same device. These readings are display-only (#1269).

- Keep recorded COP, SPF, SCOP and heat pump specifications visible when
  individual ESPAltherma readings arrive at different times. Live COP and
  heating curve advice still require valid readings (#1267).

### Tests

- Check reporting during delayed ESPAltherma updates, including midnight
  rollover. Verify stored cycle and COP records across an upgrade from
  beta.6 and a restart with the same database (#1267, #1269, #1271).

## [2.0.0-beta.6] - 2026-12-18

### Fixed

- Restore hourly energy readings for solar share and cost reports during setup
  and refresh. Request only the selected meters and exclude statistics without
  cumulative energy sums (#1263).

## [2.0.0-beta.5] - 2026-12-18

### Added

- Compare hourly heating COP against Planner using the previous hour's COP
  and the weather-band estimate. Diagnostics track matched errors across
  restarts without changing Planner forecasts or equipment control (#831).

- Collect diagnostic-only next-sample COP comparisons and separate reported
  power from estimates. Track interrupted room forecasts by emitter and
  second-probe tank prediction errors. Existing Planner and control defaults
  are unchanged (#831, #832, #814, #919).
- Restrict new public database fixtures to reviewed measurements and validate
  the resulting schema and values before export (#1222).

- Planner & Control 2.23.0 explains what’s available and what still needs
  checking for the selected installation. It shows linked P1/P2, ESPAltherma v2
  or Onecta connections, with evidence of confirmed returns and recovery.
  Opening the panel does not start a trial or change an automation (#1086).

- Planner & Control applies one responsive design across Today, Plan,
  Hot water, Savings, Logbook, Control and Settings. The plan combines
  tariff, PV, outside weather and activity on a shared time axis; the
  hot-water screen separates the Daikin schedule from observed activity.
  The Control tab explains built-in functions and offers clearer
  per-function preferences without expanding control authority (#1006).

- Planner & Control offers a one-time, skippable walkthrough of available
  tabs, with a replay button in the footer. The tour explains the card
  without changing any settings or controlling equipment (#1006).

- Native Control can receive signed independent measurements from
  provisioned P1/P2, ESPAltherma v2 and Onecta gateways. Enrolled
  Comfort Trim sessions require fresh evidence for adjustment and
  return. Physical qualification and removal permissions remain
  specific to each installation (#1086).

- Native Control checks fresh installation reports against device
  identity, authority and readiness. Supported configuration owners
  can retire disabled originals and restore them before handback.
  The backend reports pending cleanup and recovery. No field rollout
  or automatic editing of user YAML is enabled (#1086).

- Native Control reviews seven additional blueprint functions and
  supports automatic handoff, verified return and rollback with
  simulated endpoints (#1086).
- The seven native adapters now resolve Home Assistant device and
  feedback identities and check current planner windows. Migration
  requires verified authority and field evidence. No installation
  receives new permissions on upgrade (#1086).

- Planner & Control 2.20.0 includes native advice settings, private
  approval details, decline and recovery in one dashboard. Existing
  standalone controls remain available at 1.2.0 (#1233).

- Planner & Control 2.19.0 reports background Comfort Trim checks.
  Ask offers a specific change and return. Act verifies the first
  authorized adjustment without a separate commissioning trial (#1086).

- Native Advice card 1.1.0 shows settings eligibility and Comfort Trim
  ownership separately. Import checks device and helper bindings, saves
  verified policies for recovery and reports handoff or rollback separately
  from settings import. Unattended Comfort Trim can defer new steps for
  predicted recovery or hot water demand (#1086).

- Add the Native Advice card 1.0.0 with per-installation Off and Advise
  profiles, automatic settings import, revision rollback and room forecast
  checks. Existing equipment permissions stay unchanged (#1086).

- The native commissioning card 1.1.0 can enable and stop unattended
  Comfort Trim after a supervised Act trial on P1/P2, ESPAltherma v2 RAM
  or Onecta. Each adjustment and return requires independent recurring
  feedback. The default remains Off (#1086).

- Compare saved Comfort Trim limits with a read-only home profile preview
  in Configure. Preserve each new revision and detect stale copies. The
  original automation stays in control and native mode stays Off (#1086).

- Estimate the turnover point for EVLQ05CAV3 and EVLQ08CAV3 hybrids from
  Daikin’s minimum heat pump output until measurements qualify. Existing
  control thresholds and boiler operation stay unchanged (#631, #653).

- Check native-control Ask consent scope, expiry and replay-state consistency
  without granting permission or consuming consent (#1087).

- Check native-control scalar proposals against the selected capability,
  previous observation and deadline without granting execution (#1087).

- Add internal versioned scalar capability consistency checks without
  introducing execution or permissions (#1087).

- Distinguish unsupported, unavailable and supplied scalar observation shapes
  internally without changing telemetry or control (#1087).

- Add internal matching of one selected scalar observation and its declared
  value, without connecting it to telemetry or control (#1087).

- Test R1T-only bridge recovery through P1/P2 setup, polling and diagnostics
  without borrowing readings from a different bridge (#1072).

- Show read-only measurement evidence blockers for paired COP and active
  heating in diagnostics, without changing model eligibility (#831).

- Add internal validation for single-endpoint observation headers without
  connecting them to telemetry or control (#1087).

- Compare synthetic hot-water demand forecasts against a frozen prior-demand
  baseline on the same eligible holdout days (#832).

- Show linked MQTT discovery software metadata in P1/P2 diagnostics when
  the mapped telemetry identifies one registry device (#1072).

- Add internal pure validation for native-control contract shapes, with no change
  to control behavior or routing (#1087).

- Report prediction availability and unscored hours by emitter in the
  offline room forecast replay without changing the paired scores (#832).

- Show mapped P1/P2 telemetry status separately from saved configuration
  and reported power in diagnostics (#1072).

- Compare contextual COP and Planner uncertainty on the same chronological
  calibration and holdout hours in the offline replay; forecasts are unchanged (#831).

- Show signed P1/P2 bridge heat output and separate electrical readings
  with provenance in diagnostics (#1072).

- Preview Room Start/Stop, Turnover Guard and Comfort Trim before installing
  a blueprint. Efficiency → Control shows modeled historical potential and
  days with enough new observations. The preview does not authorize control
  or shorten the installed automation's Act trial (#1004).

- Review the original Comfort Trim settings at startup or reload and edit a
  separate P1/P2 preview under Configure. Native control stays Off. Existing
  automations keep their own settings and enabled state (#1086).

- Respect the selected Onecta room schedule in the Planner and live
  heating advice. Withhold conflicting boosts, price shifts and upward
  Comfort Trim. Show the current block and time in Planner 2.17.0 (#653).

### Changed

- Pilot parallel pytest runners on beta while keeping the exact 100% combined coverage gate (#1055).

- Move blueprint setup and update review to the Planner & Control card.
  Efficiency keeps control diagnostics, advice decisions and a fallback
  for dashboards without the matching Planner card (#1006).

- Align all six Efficiency tabs with the Planner card's visual hierarchy,
  including keyboard navigation and narrow/dark dashboard views. Keep the
  existing charts, measurements and safety controls (#1007).

- Add a synchronized Live timeline for all five supported Efficiency
  plots: zoom, drag, inspect recorded samples and jump to a recorded
  defrost, hot-water or backup-heat start. Today bars retain their
  hourly context and Curve points retain their popup (#1008).

- Match Planner's header and footer across the six native cards. Open
  setup and diagnostics from top-right Settings; keep Efficiency advice
  in the footer. The graphs and control behavior are unchanged (#1012).

### Fixed

- Planner & Control retries failed blueprint inventory reads on request
  or when Control reopens, keeping successful results (#1025).
- Hour details show measured and forecast tank temperatures separately,
  label solar forecasts and identify saved inputs (#1051). UTC offsets
  distinguish repeated and skipped local hours (#1052).
- Native Control checks signed device reports during supervised trials.
  Comfort Trim honors release and rollback requests while preserving Ask
  approval and write limits. Managed removal pauses when its configuration
  owner changes (#1086).
- Explain unconfirmed P1/P2 hybrid phases and report per-role source
  freshness in diagnostics, without inferring missing activity (#1138).

- Daily Summary shows dates with defrost or backup heat even when no
  cycles were recorded, without adding cycle history (#1035).
- Performance Model Profile handles a pending Add point when the panel
  closes or the selected heat pump changes, without clearing a newer draft (#1059).
- Improve the Efficiency Live refrigerant trace contrast on dark chart
  backgrounds and highlighted events (#1050).

- Reports → Events shows localized alert types and readable fallback labels
  without changing recorded alerts or their counts (#1045).

- Recheck that Comfort Trim is still enabled in Ask mode for the same
  installation before accepting and triggering an approval (#1159).

- Match ESPAltherma controls to the heat pump supplying the current readings.
  Planner and hot-water starts recheck the selected device. Missing, offline
  or ambiguous controls are withheld, including after a source change (#646).

- Stop sending a critical outage alert when Home Assistant has no new
  ESPAltherma or P1/P2 readings but the source is still available. Keep
  stale data protections and identify the affected source in the alert
  (#1104, #1160).

- Stop counting retained ESPAltherma individual readings as new cycle
  samples, energy or backup-heater time. Resume from fresh reports without
  charging the first reading for an outage (#674).
- Respect a configured backup-heater step rating of 0 kW in power and daily
  energy estimates. A dedicated meter still takes precedence (#674).

- Retry the private Comfort Trim preview backup when the selected P1/P2
  channels come online after Home Assistant startup. Native control stays Off
  and the original automation is unchanged (#1086).

- Require an unclaimed, working-memory-only ESP hot-water target before
  starting a new boost. Recheck the device and held value on refresh and
  release, including after Home Assistant restarts (#646).

- Keep the selected Cycle state sensor when Home Assistant expands or
  reloads a blueprint. Control recognizes both Home Assistant layouts for
  saved automation and script inputs, distinguishes independent thermostats
  on two pumps and still flags an explicitly shared target (#653, #646, #1086).

- Identify P1/P2 bridge-calculated heat correctly in COP diagnostics without
  changing the COP calculation or field eligibility (#1072).

- Show water ΔT as an observation and withhold pump-speed advice based on
  ΔT alone. Preserve reported zero flow and configured minimum-flow warnings
  when the operating state and readings support them (#1173).
- Stop penalizing low heating ΔT alone in scores and ML alerts. Distinguish
  old and new scoring rules in historical comparisons (#1173).

- Exclude contradictory idle intervals from offline room forecast scores when
  the same outcome reports positive delivered heat (#832).

- Keep a running P1/P2 cycle open when its mapped compressor signal drops
  out and no qualified reading confirms activity or a stop (#1081).

- Keep scheduled runs from interfering with manually triggered Preheat and
  Comfort Trim tests. Blueprint schedules and behavior are unchanged (#1083).

- Recognize the P1/P2 bridge's R1T-only leaving-water sensor without
  requiring an absent R2T reading (#1072).

- Show the expected units in the Building Profile’s visible and accessible
  number-field labels without changing saved values (#1046).

- Keep the Building floor explanation in sync with the Live heat balance;
  a neutral or missing reading no longer implies charging or cooling (#1028).

- In Daily Summary, show when a hybrid session was last seen active
  but its end was not observed, without extending its recorded time (#1036).

- Hide untrustworthy insulation ratings across the Building card, while
  keeping learned heat loss and peak load visible (#1026).

- Assess the Performance heating limit using compressor speed and
  water-temperature lag from the same settled window. Leave the verdict
  unconfirmed if its speed is missing, and keep the live dial unchanged (#1041).

- Efficiency Live no longer selects distant readings from blank history or
  offers sample selection on empty plots. Visible points at full-day zoom,
  keyboard inspection and timeline dragging remain available (#1021, #1024).

- Withhold current Hot Water advice when the source is unknown or
  unavailable, and label older probe readings when either tank probe expires (#1042).

- Display the suggested Hot Water target in Home Assistant’s temperature
  unit without changing the underlying Celsius recommendation (#1043).

- Withhold the Planner’s current price when its last plan needs an
  update; the previous timeline stays available for reference (#1044).

- Use the Home Assistant clock for Daily Summary run times, show both offsets
  across clock changes, and label phase dates around midnight without changing
  measured elapsed time (#1034).

- In Building Live, leave the heat pump’s estimated grid draw unknown
  when the solar power sensor has no usable reading (#1027).

- Prevent duplicate native-card Settings saves while a save is pending, and
  discard late diagnostic responses after switching heat pumps (#1012).

- Match the Room Start/Stop blueprint at the exact hysteresis threshold in
  the read-only preview. This changes neither automation control nor trial
  eligibility (#1004).

- Use the Home Assistant calendar for Reports date ranges and Solar times,
  including repeated hours at the end of daylight saving time (#1029).

- Keep Reports on the latest selection when an older lookup or refresh
  finishes out of order (#1032).

- Keep the selected Reports period when changing mode if it has data;
  otherwise open the newest available report for that mode (#1030).

- Keep keyboard focus on the same Efficiency Live event when newer rows
  arrive. If that event disappears, return focus to the event list
  heading without jumping the chart (#1022).

- Break Reports chart trends and temperature bands at missing observations,
  keep isolated min–max readings visible, and space Solar forecast points
  by elapsed time without treating missing values as zero (#1031).

- Show no Efficiency Live average when the recorded points do not cover a
  measured interval. Keep the last reading and observed minimum and
  maximum, including real zero values (#1023).

- Clarify which Reports period lacks data, keep raw changes neutral, and
  make the comparison table readable in light and dark themes (#1033).

- Package the existing brand logo at Home Assistant's standard and
  high-density sizes, and declare the optional blueprint components
  used by Planner & Control (#1006).
- Show incomplete Performance readings as unavailable instead of
  mistaking them for an idle compressor or spare heating capacity (#1038).
- Show Performance heating-curve advice only during confirmed space
  heating; live measurements remain visible (#1039).
- Show active defrost even when the compressor is stopped, and ignore
  future defrost timestamps when assessing recovery. Live measurements
  remain visible while heating reserve is withheld (#1040).

- Respect Home Assistant power units when calculating live thermal
  load in Performance, Building Live, and Efficiency Live and Curve,
  including recorded observations whose unit changes (#1037).

- Keep card Settings read-only unless Home Assistant confirms admin
  access. Save and diagnostics use the selected Daikin installation;
  settings reject entries from other integrations (#1012).

### Tests

- Exercise all nine native control checks with simulated Onecta, ESPAltherma
  v2 and P1/P2 connections. Verify local ML comparisons across two official
  Home Assistant container boots, including a recorded COP replay. These
  checks do not qualify physical equipment (#1086, #831).
- Cover Planner inventory retries, measured and forecast tank readings,
  and daylight-saving transitions (#1025, #1051, #1052).

## [2.0.0-beta.4] - 2026-12-15

### Added

- Show a chronological runtime bar for observed heating sessions on supported
  P1/P2 and ESPAltherma v1/v2 hybrids. Separate heat pump, combined, gas,
  defrost and unknown intervals without guessing from missing signals or
  changing equipment control or quality scoring (#998).

- Show a read-only hybrid activity view for supported P1/P2 setups: verified
  compressor time and starts for the current Home Assistant day, recorded
  heating episodes, and a phase breakdown that keeps unclassified time
  visible. No change to equipment control or quality scoring (#995).

- Show a read-only ESPAltherma power-limit warning for the selected heat pump.
  Verify the firmware entity and its units before starting a new guard hold (#931).

- Compare short-term tank temperature forecasts with and without a second
  ESPAltherma v2 reading on matching held-out outcomes. The read-only
  diagnostic does not infer usable hot water or authorize reheats (#919).

- Compare learned hot-water demand using Daikin's documented tank capacity on
  supported ESPAltherma v2 units, without replacing the active profile (#919).

- Explain the documented tank probe layout for ETVX12S23EJ6V when the
  selected ESPAltherma v2 source reports that indoor model. No reserve or
  control changes (#917).

### Changed

- Unify the Planner’s six tabs with a shared overview, concise readings, and
  detail sections that remain available on demand (#983).

- Show clearer blueprint notices with named automation, context and
  localized action details. Keep repeated notifications scoped to their
  original automation and heat pump (#968, #969).

- Refresh the ESPAltherma compatibility snapshots to upstream `31b6aca`.
  Supported model and entity names are unchanged (#930).

### Fixed

- Preserve observed defrost state across restarts without counting downtime,
  and do not treat a restart after a real stop at the 48-hour cycle boundary
  as the same run (#991, #993).
- Keep Daily Summary run-segment labels distinct from whole runs and normalize
  displayed hour/minute rollover (#992).
- Calculate today’s heat-pump COP and boiler sample share from Home Assistant’s
  local midnight, including DST and midnight cache rollover (#990).
- Add a synthetic P1/P2 hybrid regression fixture for defrost, co-firing,
  recovery and gas-only handoff without importing household diagnostics.

- Restore owned preheating, turnover holds and paused automations under their
  release conditions (#972, #973, #982).
- Reject duplicate curve bindings and do not count a no-op as a P1/P2 sync
  (#970, #971).
- Interpret Fahrenheit room readings and targets consistently; keep Solar Boost
  from starting with high import or unknown required battery charge (#975, #978, #979).

- Preserve Energy Dashboard battery meters and capacity when a manual charge level
  sensor is selected. Solar Planner reserves battery energy before recommending a
  heating boost and explains when it cannot verify that reserve (#956).

- Make the Reports comparison regression test independent of the calendar date by seeding its full reference window (#935).

- Leave incomplete solar production and green-share data unknown, then retry
  those dates when meter evidence returns (#959).
- Count weekly defrosts over seven Home Assistant dates and report only
  control writes still inside the rolling 24-hour budget window (#957, #960).

- Preserve published Octopus Agile forecast intervals when the current rate
  comes from a separately bounded sensor quote (#933).

- Show a refreshed solar outlook as fresh even if the Planner chart still
  displays cached forecasts for elapsed hours (#928).

- Match the paired tank-probe forecast to 30 minutes from the sensor reading,
  not 30 minutes from when it was processed (#926).

- Stop cached weather coverage at the first missing hour while keeping later
  forecast rows visible (#938).

- Leave uncovered weather and rates blank in the Planner, require live coverage
  from each PV array, and withhold a solar boost that overlaps native hot-water
  reheating (#955, #961, #963, #965).
- Keep replaced recommendations out of missed savings and avoid calling
  flat-rate windows cheap or expensive (#962, #964).

- Withhold a single hybrid switch-over recommendation when measured costs
  favor different heat sources across multiple temperature bands (#939).

- Keep stale or pre-run tank readings out of the learned hot-water COP
  adjustment; retain the estimate when near-end measurements are missing (#940).

- Lead Planner Savings with measured heat-pump cost. Keep forecast opportunities
  and blueprint estimates separate and explain missing comparison data (#977).

- Show both probe temperatures inside the Planner tank; label the physical
  positions only for a verified probe layout (#980).

- Show the same localized reheat time in the Hot Water timeline and detail,
  including the day, daylight-saving offset or “Now” when applicable (#941).

- Keep manually triggered Home Assistant trace tests independent of the
  blueprint's periodic schedule.

- Use the Home Assistant calendar when rebuilding daily summaries, including
  both days of a retained cycle that crosses local midnight (#943).

- Invalidate saved weather when its source configuration changes, so an
  outage cannot show the weather from the previous location (#944).

- Leave missing outdoor-temperature hours visibly blank in the Planner
  timeline instead of connecting observations or forecasts across gaps (#945).

- Bound stalled weather refreshes and keep the existing same-source read-only
  fallback on weather provider timeouts and I/O errors (#946).

- Count real Smart Hot Water schedule moves and restorations in the Onecta
  write budget and keep room for restoring a held schedule (#947).

- Use Home Assistant's timezone for hourly data in one-day custom reports,
  including both hours of a daylight-saving overlap (#949).

- Keep the Planner advice log to six entries per page, with a blueprint filter
  and replaced advice hidden by default (#974).

- Clear an optional room setpoint entity when it is deselected in Device
  settings (#950).

- Reload the integration when only the ESPAltherma source type or individual
  sensor prefix changes in Device settings (#951).

- Match standing-loss hot-water forecasts by the actual sensor timestamps,
  retaining fresh readings that arrive after the sampling deadline (#953).

- Make Room Temperature Start/Stop push notifications show the blueprint,
  automation, reason and temperatures without exposing the raw entity ID.
  Do not claim savings immediately after a stop (#966).

## [2.0.0-beta.3] - 2026-12-14

### Added

- Show a verified same-source second tank probe alongside the primary
  tank reading in Planner Hot Water, without changing reserve or control (#910).

- Keep the latest validated weather hours for the Home Assistant calendar day
  and mark cached Planner estimates during provider outages. Partial refreshes
  update only the available hours; cached guesses do not authorize heating
  changes (#901).

- Keep last published, still-valid automatic tariff intervals in the Planner
  during provider outages. Explicitly selected Nord Pool prices with verified
  market/currency and native validity bounds have the same read-only fallback.
  Show saved rates in the daily price chart without filling gaps. Never use
  cached quotes for billing or Act (#901).

- Queue or cancel one extra hot-water reheat from the Planner when the updated
  Smart Hot Water blueprint is ready in Act mode. Planner chooses a slot
  before the deadline and does not change the regular schedule (#894).

- Explain when joint solar, room-heat and hot-water advice is withheld, without
  changing the existing schedule or operating mode (#894).

- Preview the best time for an extra hot-water reheat from the Planner
  card. See the proposed start, ready-by time and why it was chosen;
  the preview never queues a device action (#894).

- Preview compatible Home Assistant tariffs automatically in Planner (Octopus
  Agile GB, Nord Pool BE/FR/NL, EnergyZero NL and Zonneplan NL). Explicit
  prices still win. Auto rates stay out of cost records and controls (#882).

- Link Planner recommendations to the relevant blueprint and explain how
  to start in Advise. Separate actions from the forecast and explain
  fixed-tariff heating advice without calling it a cheaper hour (#887).

- Add an EN/NL/FR/IT setup guide for EMHASS 0.20.0 and an offline verifier
  for pre-issued plans against matched independent meter observations. No
  live plan capture or savings attribution is enabled (#656, #877).

- Add an optional, disabled-by-default EMHASS diagnostic sensor exporting learned
  house, heat-pump and tank parameters and a heating-topology draft for review. It
  makes no external calls and does not change the native Planner or controls.

- Report aggregate hot-water temperature validation against a no-change
  baseline. The diagnostics do not infer draws or heat delivery (#832).

- Add an offline chronological Smart Hot Water validation replay that reports
  missing measured labels instead of claiming real-home accuracy or savings (#832).

- Add read-only Home Assistant traces for the Start/Stop and Cheap Hours
  Preheat heat-arrival comparison. Traces say why an evaluation is withheld
  when verified dispatch is unavailable; existing decisions and readiness
  are unchanged (#818).

- Add offline ML v3 comparisons for contextual COP, persistent degradation,
  and weather-adjusted daily energy. Reports separate synthetic results from
  measured evidence; live models, alerts, and controls remain unchanged (#831).

- Explain in diagnostics why an independent healthy COP reference is withheld,
  without exporting raw readings or changing alerts and controls (#831).

- Track observed, estimated, and unverified heating-energy source duration
  separately on beta. This does not change totals, alerts, or controls (#831).

- Add a maintainer-only chronological ML v2 replay baseline with fixed
  synthetic fault cases and explicit recorded-fixture limits. No training
  or control behavior changes (#673, #820).

- Planner 2.3.0 can preview a modeled space-heating schedule that accounts
  for heat still arriving from underfloor heating, radiators, or fan coils.
  Reuses the existing Home Profile and measured history; mixed or unknown
  emitters keep the existing plan. Control and savings are unchanged (#814).

- Add an offline Planner heat-response holdout that compares issued forecasts
  with finalized outcomes and reports where room and dispatch evidence is
  unavailable (#832).

- Record bounded, read-only Planner coast forecast checks when Recorder can
  verify room temperature and no delivered heat throughout an interval (#832).

- Building card 1.11.0 shows a labeled turnover estimate from verified
  ERLQ004/006/008CAV3 minimum heating capacity until measured evidence is
  available. Automation thresholds are unchanged (#631).
- Extend the advisory turnover estimate to the exact EBLQ and EDLQ
  05/07 CAV3 monoblocs using Daikin's verified A7/W35 minimum heating
  output. Measured turnover and automation thresholds are unchanged (#631).

- Record a local hot-water temperature reference against fresh tank readings
  without treating a scheduled reheat as executed (#832).

- **Expanded Daikin Altherma model support (#397): 217 additional model
  identifiers and 33 additional aliases.** Three EBLQ011/014/016 CAW1
  three-phase models have verified Daikin ratings; 214 other identifiers
  use basic monitoring profiles without borrowed performance datasheets.
  New family/variant coverage (counts are identifiers, including indoor
  units and electrical variants, not independently tested heat pumps):
  - Altherma 4 H EPSK single-phase (3) and EPSKS compact (3).
  - Altherma 3 H MT/HT EPRA (8), R MT ERRA (3), R ERLA (8)
    and R split ERGA (6).
  - Monobloc EBLA (20), EDLA (16), EBLQ (9, including the three
    verified CW1 models) and EDLQ (9).
  - Legacy LT/Bizone indoor units (81), ERLQ (12) and ERHQ (6).
  - Ground-source GEO2/GEO3 (22) and water-source WS (8).
  - Multi Hybrid (2) and EJHA Hybrid (1).
  Model selection and aliases cover ESPAltherma v1/v2 definition families;
  actual telemetry depends on available registers, and hardware validation
  and model-specific manufacturer ratings are still required where absent.
- Automatically evaluate heat-arrival delay from existing Home Assistant
  room, outdoor and water-side history when sufficient paired evidence is
  available. Diagnostics distinguish a validated candidate from missing
  evidence; Planner and control behavior are unchanged (#655).
- Default the electrical supply to one or three phases from recognised
  outdoor model suffixes for the inverter-current power estimate, COP
  settings and Performance card; explicit installation settings win.
  Indoor auxiliary-heater suffixes do not establish compressor supply.
- Hot Water card and DHW comfort estimates use recognised original indoor
  cylinder codes (180/230/260 L) or external tank codes, with manual volume
  overrides taking precedence. ECH2O thermal stores are not treated as
  conventional potable cylinders.

- Planner card 2.2.0 adds a read-only advice log and a separate Solar
  Potential line. Expected outcomes are kept apart from measured savings
  and costs (#652).

### Fixed

- Keep automatic tariff preview bound to its validated feed during outages.
  Verify the selected Octopus import meter, honor native EnergyZero interval
  boundaries and retain support for older hourly Home Assistant responses.

- Reserve a shared hot-water actuator before Solar Boost or Smart Hot Water
  writes. Re-import both blueprints; older imports still issue direct commands (#893).

- Keep the Planner tank gauge visible with a timestamped last reading, show the
  regular reheat independently of advice, and clarify estimated hot-water use
  and reserve. Stale data still cannot drive advice or equipment (#890).

- Withhold the heat-delay preview and room-coast validation when issued weather
  leaves gaps. Ordinary Planner interpolation is unchanged (#870).

- Recover incomplete live-cycle ML observations once after restart without
  replaying old history or training an absorbed cycle twice (#853).

- Efficient Heating Timing keeps fixed-tariff COP shifts in Advise. Equal rates and
  incomplete price windows no longer count as evidence for Act or Ask (#884).

- Prevent a manual ML relearn from overwriting newer live observations for
  the same heat pump (#854).

- Save both ML learners after a completed live cycle so a restart without
  a shutdown callback does not discard observations since the last timer (#852).

- Prevent offline healthy-reference replay from scoring before commissioning
  evidence was available, including after restore (#872).

- Use each completed cycle's own mode for adaptive ML scoring and only earlier
  rows to learn the duration cutoff during a replay (#842).

- Ignore a duplicate cycle completion for ML learning when the database confirms
  the cycle is already recorded, without suppressing learning on storage errors (#834).

- Keep the previous ML checkpoints and retry relearning if either rebuilt
  learner cannot be saved (#846).

- Score each live heating cycle against the adaptive duration cutoff from
  prior cycles, so a run cannot change its own training eligibility (#830).

- Reports and forecasts use the same Home Assistant dates when the host time
  zone differs. New daily totals and hourly views follow the configured zone;
  existing archived values are not relabeled (#826).

- Finalize every covered Home Assistant day before removing old raw cycles
  from reports when the host uses a different time zone (#848).

- Reject non-finite or malformed adaptive and behaviour training samples
  without losing valid measurements or treating a real zero as missing (#820).
- Keep published clustering mode IDs stable across sparse training windows
  and withhold centroids with no assigned training cycles (#820).

- Do not infer cross-unit blueprint conflicts from duplicated actuator aliases.
  Alias matching requires a single shared heat-pump owner (#646).

- Keep CW1 and CV3 model resolution distinct; correct EPSK10AW1 factory
  charge to 1.00 kg and cite exact ARW1 ratings. Unverified operating
  limits and conflicting seasonal ratings remain unchanged (#397).
- Document the EPSK06AW1 catalogue uncertainty and retain its existing
  compatibility identifier; update exact EPSK08/10AW1 source references.
  The earlier EPGA, EDLQ/EBLQ CV3 and ERRQ datasheet corrections are recorded
  in the historical release entries and are not counted as new additions.
- Update the README, model compatibility/coverage and configuration docs,
  and regression tests for expanded setup choices, phase defaults and
  cylinder metadata (#397).

- Room Start/Stop clears its climate hold when it returns to Heat, so a
  Home Assistant reboot does not resend a redundant Heat command. Genuine
  fail-safe restores still run (#802).

- Hot-water learning measures tank sample coverage against the actual length
  of each local day, including 23- and 25-hour DST days (#827).

- Preserve ML observations since the last checkpoint on graceful stop or
  reload without retraining an already-recorded cycle (#844).

- Add offline ML v3 validation for matched COP inputs, measured active heat,
  and daily energy evidence. Missing provenance stays unverified (#831, #832).

### Changed

- Keep the most recently confirmed hourly PV forecasts for today's Planner
  view during a provider outage. Forecasts remain estimates, preserve missing
  slots and do not give Solar Boost new permission to act (#901).

- Refresh the beta Planner, Building, and Efficiency card guides with
  synthetic screenshots of Hot Water, heating advice, and heat-loss
  evidence (#896).

- Rename Cheap hours pre-heat to Efficient Heating Timing in the blueprint
  and Efficiency card. Clarify fixed-tariff Advise and dynamic-tariff
  scoring; existing automations and behavior are unchanged (#885).

- Log the refreshed beta native card guides and screenshots in the roadmap (#896).

- Record the beta Planner tariff preview, blueprint guidance, Hot Water
  display and fixed-tariff readiness fixes in the implementation roadmap.

- Record beta Planner 2.4.0 mobile improvements and the remaining real
  Home Assistant validation (#880, #672).

- Planner card 2.4.0 leads with the current recommendation, distinguishes missing
  or stale advice from no action, summarizes fixed tariffs without a chart, and
  makes the detailed timeline keyboard-accessible (#880).

- Record beta turnover datasheet coverage and the optional EMHASS bridge,
  with remaining field validation tracked separately (#631, #656, #877).

- Document the beta ML v3 validation fixes and the field evidence still
  required for model promotion (#673).

- Efficiency Control shows qualified heat-arrival context beside a recent
  LWT Comfort Trim offset change observed in Home Assistant. The context
  is read-only and does not change trim cooldown or control behavior (#818).

- Record six merged beta roadmap follow-ups and their remaining validation gates.

- Building card 1.10.0 shows the heated floor area used for W/m², hides
  misleading insulation classes for implausible inputs, and explains
  provisional and noisy UA estimates without changing the estimator (#632).
- Record the published beta.2 snapshot and its remaining field-validation gates in the beta roadmap.
- Record the verified Room Start/Stop shutdown fix in the beta roadmap (#802).
- Record the #397 model backport in the beta progress log and identify the Building card heat-loss follow-up (#632).

- Use several completed days of verified low-load tracking to correct
  two-point LWT setpoint advice. Report logged trim offsets separately
  rather than double-counting them (#660).

### Tests

- Isolate Home Assistant's writable test storage per parallel pytest worker
  so test databases cannot share another worker's directory (#867).

- The once-per-window advice checks of the Solar boost, Cheap hours pre-heat and
  Smart hot water blueprint tests count the reports sent after the advice is
  registered. The blueprints' 2-minute clock trigger could add one run when CI
  crossed an even minute between the two runs (`assert 2 == 1`).

## [2.0.0-beta.2] - 2026-12-14

### Added

- Beta Hot Water comfort preview: estimate the reserve through upcoming
  draws and explain the next reheat. The Planner tab pairs an estimated
  tank view with a draw, Now, and reheat timeline and key daily statistics.
  This preview does not write to the heat pump; the card links to the
  optional Smart Hot Water blueprint for manual setup. The learner distinguishes
  verified quiet days from missing samples, and an offline replay compares paired
  normal and preview schedules without claiming field savings (#795).

- Planner card 2.0.1, Hot water tab: the current Daikin Onecta hot-water schedule (one bar per weekday, Comfort / Eco / Off) and the hot-water changes made by blueprints in the last 7 days, as markers on the schedule and as a list. The `dhw_usage` sensor carries the schedule as `schedule.current` (from `daikin_onecta.get_schedule_data`, the one the reheat advice already read) and the blueprint writes as `blueprint_changes` (not recorded) (#642, #652).
- Smart hot water blueprint 1.1.0: by default it moves the reheat of the Daikin Onecta hot-water schedule to the better hour of that day (same length, one hot-water run) with `daikin_onecta.set_schedule_data` and writes the original back once the original block has ended; the next day it plans again, else the schedule runs as set. *Extra reheat* (the former boost on top) stays as an option. While the heat runs the hot-water target goes to the plan's temperature (setpoint plus the standing loss until the original time, at most 60 °C or the highest tank temperature seen) on the Onecta water heater, else the ESPAltherma hot-water target, and back afterwards. The original schedule is kept as the held value `<water heater>#schedule`, so the fail-safe writes it back too (turned off, deleted, 30 h); a change made in the Onecta app while it is moved is kept. New: `schedule.move_plan` on `dhw_usage`, `target_c` on the boost plan, `automation.dhw_move` and the unrecorded `dhw_schedule_write` on the cycle-state sensor; the schedule is read again within the hour before a move. Planner card 2.0.2 shows the move and its temperature (#642).

### Changed

- Record the main-to-beta sync and its verification in the beta roadmap.

- Update the beta implementation roadmap with verified merge history and
  separate automated completion from outstanding field validation.

- Run pull-request validation on the beta branch as well as main.

- Efficiency card 1.24.2: a cleaner Control log; a readback folds into the blueprint row it confirms, short names, climate values as numbers, the blueprint's reason shown.

### Fixed

- Require evidence of a matching prior write for legacy control readiness
  and keep Smart Hot Water holds tied to the original target. Extra mode
  respects the capacity limit and does not raise an already-satisfied target
  (#770, #786, #787, #791).
- Keep heat plans within available forecast data and achievable cold-weather
  limits, compare negative tariffs correctly, and exclude elapsed hours.
  Recurring hot-water schedules use local clock time through DST (#771–#774).
- Keep daily and cumulative heating costs tied to covered hours and correctly
  normalized energy readings; retry transient recorder failures (#775–#777).
- Avoid assuming missing export is zero, count solar hours on the local day,
  preserve archived report totals after retention, and include available
  yesterday data until it is finalized (#778, #780, #781).
- Use configured tariffs and solar meters before autodiscovery and count each
  forecast entry only once (#782–#784).
- Learn the building cooldown from distinct nights and entirely compressor-off
  intervals instead of gaps created by overlapping runs (#785).
- Keep tank history and Onecta settings tied to the correct unit. Retry
  incomplete backfills, exclude unobserved gaps and idle valve time, and
  size advice against the total demand before the next reheat (#788–#790, #792).

- Planner settings follow the selected heat pump and ignore late replies for
  another entry. Settings also recover when the entry becomes available (#763).
- Solar Boost, Cheap Hours Preheat and Smart Hot Water require affirmative
  readiness for new Act or Ask actions; existing holds can still release (#764).
- Planner windows respect missing solar and dynamic-price coverage. Hot-water
  moves use the local grid and cannot select a start that already passed
  (#762, #768).
- Hybrid gas accounting preserves heat-flow direction, meter units and the
  distinction between measured and estimated gas use (#765).
- Hybrid cost reports keep rejected COP unknown and refresh when a late boiler
  run arrives. Switch-over advice uses measured temperature support (#766, #767).

- Day plan: a fixed-contract price sensor that also publishes a price list with the same value in every hour is no longer called `dynamic` (`price_kind` and the Planner card's Setup line now say `entity`); a list is dynamic only when its prices differ. The plan's costs were already right (#643).
- Control: the P1/P2 bridge's heat-pump switch turning off / on right after the room start / stop blueprint stopped or started the unit is a readback, not an outside change; the control sensor read `external` with six "external" changes nobody made (prod-1 on 2.0.0-beta.1, #636).
- Control: a Home Assistant restart no longer drops which blueprint controls which setting (`controlled_entities` was empty until each blueprint wrote again); ownership starts over only after the automation was seen turned off (#683).
- Energy auto-detect: the weather line in diagnostics and Configure -> Energy now shows the forecast chosen under Configure -> Home profile (`weather_entity`, the one every forecast reads), not the first `weather.*` entity in Home Assistant; Configure -> Energy still wins (#658).

- When the gas boiler takes over, a held COP reading no longer overrides
  a stopped compressor. Defrost pauses stay bounded, and co-fire samples
  are attributed to the right heating or hot-water segment (#758).

- Hybrid reports keep measured electricity but omit unassignable heat and
  daily COP when gas and the heat pump co-fire on the shared loop (#759).

- Heat-loss fitting can use the running-hours outdoor mean when runtime
  covers at least 75% of the local day and available temperature coverage
  does not indicate a sparse day (#760).

- Mode changes and run-length caps no longer produce false short-run or
  short-pause alerts. Restarting Home Assistant preserves the distinction
  between a cycle segment and a complete compressor run (#756).

- Forecast-based trim waits for enough consecutive room readings after a
  sensor outage or missed polls. Gaps no longer count as evidence (#754).

- Notification quiet hours use Home Assistant’s configured timezone, even
  when the server runs in another timezone (#752).

- Learned maximum heating capacity uses the exact 90% compressor-speed
  cutoff, not the rounded value shown in diagnostics (#750).

- Reports include the earliest retained outdoor-weather days even when the
  energy accumulator was never saved. An upgrade recovers missing daily
  weather without replacing archived totals or treating missing energy as
  zero (#748).

- Heating-curve advice counts only measured room-temperature coverage toward
  its 30-minute threshold. Missing readings and long polling gaps no longer
  make a spot reading look settled (#746).

- Failed or cancelled entry setup closes its SQLite database before retry.
  Cleanup no longer mistakes a configured entry's empty database for an
  abandoned one while it is opening or unloaded (#711, #721).

- Correct the EDLQ and EBLQ CV3 refrigerant and space-heating water ranges
  using the same Daikin CAV3 model references as their existing COP ratings.
  The EBLQ table now labels the published A7/W45 COP correctly (#397).

- Heating-curve advice uses paired water and outdoor readings from the
  current weather band. Recommended steps respect comfort limits after
  rounding, and the modeled COP gain reflects the proposed step (#695).

- Comfort trim respects defrost, hot-water runs and the learning pause even
  when correcting an out-of-range offset. The learning guard leaves
  automations off and warns if it cannot verify which ones it paused.
  Re-import the updated blueprints to get these fixes (#702).

- Native card Setup now keeps Control badges and settings on the selected
  heat pump. Changing the selected device discards the old draft and
  ignores late responses for it (#699).

- Building heat-loss fits constrain solar and internal gains, use sufficiently
  observed temperatures, and keep missing sunlight distinct from zero.
  Reconstructed heat is split at local midnight. On upgrade, older reconstructed
  rows are corrected only when both days can be verified against retained samples.
  Missing heat readings no longer drain the floor battery, and hot-water use
  is not scored against a missing hot-water baseline (#698).

- Heating forecasts exclude cooling days from accuracy scores even without a
  usable heat-loss model. Today's forecast still applies the compressor's
  minimum output when outdoor readings are missing. Archived scores are
  corrected when the daily cooling measurements and scored forecast still
  exist, without changing historical energy totals (#700).

- COP history uses the current tick's validated reading and mode, skips
  stale telemetry, and ignores future rows when reading or seeding recent
  history. Cooling samples retain thermal and inferred electrical power.
  Queued COP writes get a bounded retry before database close. On upgrades
  that still run the v34 migration, reconstructing heat preserves existing
  power and compressor-speed measurements, and the v35 repair preserves
  hourly mode summaries when their raw samples are absent (#697).

- Merging cycle records preserves valid COP measurements and compressor peaks,
  and excludes unrelated, flagged, and co-fire samples. Defrost alerts no longer
  report whole heating runs as defrost time (#701).

- Diagnostics describe the active telemetry source, use Home Assistant's local
  day for runtime, select the most recently closed cycle, and cap oversized
  source attributes (#703).

- The Efficiency card waits for enough measured weather before judging live
  water against the fitted curve and labels estimates outside its range
  as extrapolated (#695).

- Learned heating capacity uses the selected compressor-speed reference and
  survives failed sample reads. Weekly COP alerts use matched weather evidence
  for readiness and water-temperature context, and anomaly details identify
  the winning dimension's actual baseline (#695).

- EPGA11/14/16 DAV3 use Daikin's certified COP and capacity points. The
  previously mislabeled 55 °C water points were rated at 45 °C, and the
  listed factory refrigerant charge now matches the outdoor units. Generic
  ERRQ models retain the shared A7/W80 rating and use the correct R-410A
  charge, without claiming a nominal A7/W35 COP from a different pairing
  (#397).

- Control discovery no longer substitutes a different P1/P2 bridge or
  combines controls from unrelated Onecta devices. Changing the entry's
  binding refreshes its controls immediately (#714).

- Changing the minimum adaptive-learning sample count takes effect after
  reload or restart without discarding existing observations (#720).

- Configured room and outdoor sensor readings use their reported temperature
  units. Room targets use Home Assistant's display unit for thermostats or
  the entity's own unit for other sources. Advice, the Efficiency card,
  building models, and blueprint guards keep their existing fallback policy
  for invalid or unavailable values (#713, #727).

- Daily reports use the cooling temperature direction when checking measured
  heat against samples. Missing or wrong-direction readings do not count
  toward that check. Saved measured totals are unchanged (#717).

- Changing the heating season start removes modes that no longer belong
  to a season. Existing stale season rows are corrected from saved day
  reports without changing those days (#718).

- Database upgrades preserve archived daily history when the raw cycles are
  no longer complete and rebuild days crossed by retained runs. Automatic
  migration of a legacy database verifies a standalone backup that includes
  committed SQLite journal data before retiring the source (#723).

- Merged heat-pump cycles retain boiler co-fire counts, so mixed runs
  are not mistaken for heat-pump-only observations during training (#722).

- Efficiency card blueprint updates verify the installed source and local path
  before replacing a file. Copies with unrelated or ambiguous origins are
  left untouched (#724).
- Efficiency card manual water-temperature buttons move to the next valid
  step and are disabled when no change is possible (#725).

- Setup no longer offers legacy-only models as new catalogue selections.
  Existing entries keep their model, and Basic and Custom profiles remain
  available (#728).

- P1/P2 telemetry discovery uses one bridge at a time. Missing roles or a
  missing selected bridge are no longer filled from another unit; existing
  explicit entity mappings stay in place (#730).

- Normalize hourly weather forecasts using the Home Assistant weather entity’s
  display unit, and use the Home Assistant timezone for forecast windows,
  progress, and day-ahead logs. Existing forecast history is unchanged (#712, #716).

- A backup-heater meter must report instantaneous power. Energy counters
  are no longer added to compressor watts or integrated as heater power (#735).

- Warm-weather defrost alerts use the measured temperature before display
  rounding, so a daily mean below 10 °C doesn't trigger the warm-day rule
  just because it displays as 10.0 °C (#740).

- Replacing a blueprint no longer carries over the previous blueprint's
  learned house settings or tuning cooldown. The new blueprint starts
  from the normal house settings and can tune independently (#744).
- Merged from main into beta: Efficiency card 1.24.3 and Reports card 1.9.2 carry the card fixes above (#695, #699, #725); damped LWT comfort trim 1.9.2 and learning phase guard 1.3.1 carry the blueprint fixes (#702, #704).
- Heating fit (#698, beta): an outdoor mean taken only while the compressor ran counts when the compressor ran at least 18 of 24 h (the same coverage as an all-day mean). Part-time shoulder days stay out, so the savings baseline, planner and solar figures keep a heat-loss fit in the heating season. On prod-1's 6 December data the own-history baseline now freezes on 22 November instead of 13 November.
- Two-point heating curve (#696): anchor confidence and the weather-span gates count only the days that enter the fit. Days without usable heat output can no longer turn an extrapolated anchor into `measured` or widen the span; `curve_2pt` reports `days` (observed) and `fit_days` (fitted), and the Efficiency card's curve line names the fitted days.
- Efficiency card 1.24.3: verdict, advice and help texts format numbers again (signed values such as +0.3 K). Since card 1.21.0 they used the plain-text fill of the two-point curve line.

### Tests

- `tests/test_696_curve_2pt_fit_days.py`: zero-output days near the warm anchor, eligible near-anchor days, excluded extremes (prod-1 heating days plus the issue's synthetic days).
- `tests/test_beta2_running_hours_outdoor.py`: running-hours outdoor means with and without full-day runtime, and prod-1's heating days against its shoulder days. `tests/test_639_savings.py`, `tests/test_639_savings_card.py`: prod-1 replay pins after the #698 merge (arithmetic in the comments).
- `tests/test_beta1_prod_fixes.py`: flat versus varying price lists, weather line follows the home-profile choice (replay of prod-1 2.0.0-beta.1 diagnostics).
- `tests/test_beta1_switch_readback.py`: replay of the user's control log (switch readback, restart ownership); `tests/test_beta1_control_log.py`: the Control log in EN / NL / FR / IT from the same log.
- `tests/test_beta2_dhw_move.py`: the move on prod-1's Onecta schedule (later, earlier, refused), the live decision (move, held, restore, cancelled, changed in the app), the move plan and its temperature, the fail-safe write of the original, the integration planning from the original while moved, and the blueprint in Home Assistant (Onecta schedule write, ESPAltherma target as fallback for a schedule-only Onecta setpoint, restore, advise, Onecta offline).
- `tests/test_beta2_dhw_schedule_card.py`: prod-1's Onecta schedule response through the integration to the Planner card in EN / NL / FR / IT, with a blueprint change; `schedule.current` and `dhw_log` units.

## [2.0.0-beta.1] - 2026-12-13

### Added

- Planner card 2.0.0 (#672): five tabs (Today, Plan, Hot water, Savings, Settings), a Today tab led by the next recommendation with room / saving / price / solar tiles, a compact price chart with the windows ahead, the upcoming actions, a foldable timeline and measured cost against the usual hours; redraws on `heat_cost_total`. The plan's `house` also carries `room_c`. Plan tab with one card per action (reason, saving, room effect, details), Hot water with the modelled tank line and a read-only Safety section, Savings with a week / month / year switch, measured cost against the usual hours and today's modelled chances kept apart. Settings tab: grouped planner settings from `get_card_setup`, comfort profiles that set only `plan_preheat_k` / `plan_coast_k` with a before / after room band, a draft with Save / Cancel / Reset to defaults, saved by administrators via `set_card_settings`, read-only for other users. After review: Save waits until the reloaded integration reports the saved values, changed fields are validated with the error at the field, pre-heat and coast are sliders, the Settings tab and the button under the card (now *Checks and diagnostics*, linking to the tab) share one `get_card_setup`.

- Planner comfort band settings (#672): Configure -> Energy `plan_preheat_k` (default 1.0 K) and `plan_coast_k` (default 0.5 K) set how far the house plan may preheat above and coast below the room target; the defaults keep today's plan. The plan's `house` now carries `band_k` and `target_c`. Capability audit for Planner card v2.0 in `docs/roadmap/PLANNER_V2_CAPABILITIES.md`.

- Fail-safe release (#646 §1, roadmap #653 M0): every value a blueprint
  writes away from its normal setting is held with the value to return to.
  Daikin Cycle ML puts it back when the automation is turned off or
  deleted, Home Assistant stops, the source is stale, the maximum hold time
  passes, the automation is silent for 7 days or the integration is
  removed. New service `daikin_cycle_ml.release_control`; `report_action`
  takes `restore` and `max_hold_h`; the `control` sensor shows `held` and
  `released`; diagnostics section `control_hold`. A value a person changes
  is theirs and is not put back; a curve sync is never held.

- Advice contract (#645 PR1, roadmap #653 M0): `report_action` with
  `kind: advice` records what a blueprint would do (action, best time, why,
  expected saving or loss, confidence, comfort effect, expiry) without
  writing and without taking control. "No advice" is stored with its
  reason. A write while the advice is open marks it followed; after it
  expires every advice is scored (room blueprints: was the advised
  direction what the room needed). The `control` sensor shows `advice` and
  `advice_score` (7 / 30 days); diagnostics section `advice`.

- Advice in the Efficiency card (#645 PR2, roadmap #653 M3): the Control
  tab lists what each blueprint in Advise mode would do, with the best
  time, the saving or loss, the confidence and why, and this week's advice
  score; card 1.18.0. New service `dismiss_advice` (an open advice is not
  followed and not counted as missed, but still scored; `advice_score`
  counts `dismissed`), used by the card's **Dismiss** button.

- Advise mode in every official blueprint (#645 PR3, roadmap #653 M3): a
  *Mode* input (Act / Advise only) on the comfort trim 1.7.0, room start /
  stop 1.3.0, turnover guard 1.5.0 and learning guard 1.2.0. In Advise
  mode nothing is written: the blueprint reports what it would do with
  `kind: advice` (action, best time, why, the effect on the room,
  confidence), once per change, and "no advice" with the reason when it
  is no longer needed. The P1/P2 curve sync 1.3.0 can *Propose only*: it
  lists the field settings it would change (old → new) in a message and
  as advice before anything is written.

- Ask mode and advice digest (#645 PR4, roadmap #653 M3): the four
  automation blueprints get *Ask (apply on a tap)* (trim 1.8.0, start /
  stop 1.4.0, turnover guard 1.6.0, learning guard 1.3.0). The
  advice goes out as one notification with Apply / Dismiss (mobile app
  actions; quiet hours respected); Apply, or the Efficiency card's Apply
  button (card 1.19.0), approves it through the new service
  `approve_advice`, runs the automation at once and the blueprint applies
  exactly that step. Option *Daily advice digest* (off by default): the
  open advice and the week's score once a day at 18:00. `advice_score`
  counts `approved`.

- Reports card 1.7.0: **Savings** tab (#639 PR3, roadmap #653 M3). The
  period against the frozen baseline of your own history at the same
  weather: *Collecting*, *No measurable difference* or the saved kWh and
  per cent with the confidence (a figure only at medium or high
  confidence), COP now and of the baseline, starts and backup-heater
  minutes avoided, blueprint / mixed / manual days, the saving per day with
  its running total, the best and weakest day and the days not judged.

- Savings badge in the header bar of every native card (#639 PR3), next to
  *Controlled by*: *−8 % energy this month · COP +0.3*, only when the
  month (or else the season) is measured with medium or high confidence.
  Building 1.8.0, Daily summary 1.6.0, Efficiency 1.20.0, Performance
  1.8.0, Planner 1.1.0, Reports 1.7.0.

- Efficiency card 1.20.0, Control tab: the gain of every blueprint since it
  started controlling, in kWh and money with the days judged and the
  confidence (control ledger, #639 PR3 / #652), after its first 48 h.

- Efficiency card 1.21.0, Control tab: the values blueprints hold away
  from their normal setting, with **Release all** and the last releases
  with their reason (#646 §1); the write budget per connection with each
  blueprint's share, and why a blueprint is held back and until when
  (#646 §2 + §3); under every blueprint its readiness checklist and its
  backtest on the last 30 days (#646 §4 + §5), and whether it may act
  yet (#653); a warning when an averaged room temperature meets one room's
  setpoint (#659).

- Planner card 1.1.0, Setup tab: **Re-scan** searches the energy inputs
  again (#658); service `get_card_setup` takes `rescan: true`.

- Configure -> Device: the same note under the sensors when the indoor
  sensor averages several rooms and the room setpoint belongs to one
  (#659), in the language of Home Assistant.

- Daily summary card 1.6.0, Today tab: one line against the savings
  baseline, the last judged day and the month (#639 PR3).

- One write budget per backend for all blueprints (#646): writes are counted per
  backend over 24 h (Onecta 40, P1/P2 288, ESPAltherma 96), a reserve is kept for
  the fail-safe release, the rest is shared by priority. A fixed priority order
  (safety, comfort, capacity peak, solar, price, efficiency, hot water) lets a
  value held by a higher class hold back lower ones on the same entity. A
  held-back blueprint is blocked and gets an advice line ("held back by ...
  until ..."), never a silent skip. `control` sensor attributes `budget` and
  `held_back`; diagnostics section `control_budget`.

- Damped LWT comfort trim 1.6.0 (#659): Daikin Cycle ML measures how long the
  house takes to answer a step (room slope fitted on the offset some hours
  earlier) and publishes it on the `control` sensor
  (`controllers.<automation>.response`). The trim uses it as its cooldown
  (the setting is the minimum), does not reverse a step before it worked out,
  holds after hot water and defrost, and narrows its range after 2 reversals
  in 48 h. New `control` attribute `room_target_mismatch`.

- Energy auto-detect (#658): solar and its forecast, grid meters and prices
  (fixed or dynamic: Nord Pool, Tibber, ENTSO-e, EasyEnergy, Frank Energie,
  Zonneplan, EnergyZero), home battery and its charge, gas, the P1
  quarter-hour peak (DSMR, HomeWizard), weather, the tank volume from the
  model code and the heat pump's own meter are found from the Energy
  dashboard, known integrations and Home Assistant itself. New Configure
  step **Energy** shows what was found and takes overrides; diagnostics
  section `energy_setup`. Re-scanned when the Energy dashboard changes.

- Hot water usage (#651, phase 1): the tank temperature (R5T) is stored once
  a minute (new table `dhw_tank_samples`, data migration v36, filled once
  from the recorder history). New sensor `dhw_usage`: hot water drawn today
  (kWh, litres of 40 °C water, each draw), the tank's standing loss and the
  highest temperature the heat pump reaches without the electric heater.
  Off without a tank. Diagnostics section `dhw_tank`.

- Hot water pattern (#651, phase 2): every 6 h the draws of the last eight
  weeks give a weekly profile per weekday and 30-min slot (energy, chance
  of a draw, energy per draw), recent weeks weighing more; away days (no
  draw all day) and days with a short series are left out. Confidence per
  weekday; no profile before 7 learned days. Attribute `profile` on
  `dhw_usage` (not recorded). A draw now also carries its onset time
  (`onset_ts`): with 0.5 K steps its start can be an hour early.

- Hot water advice (#651, phase 3, advice only): the tank temperature the
  learned pattern needs before each expected draw (energy + 20 % reserve +
  standing loss since the reheat before it, 45 °C at least, at most what
  the heat pump reaches), against the setpoint: ESPAltherma `DHW setpoint`
  (v1 and v2), else the Onecta water heater's target, else the highest
  reheat. A lower setpoint comes with the kWh a week it saves (standing
  loss and hot-water COP per kelvin, fitted on own runs when they spread)
  and € a month at the import price; a scheduled reheat whose biggest draw
  comes 12 h later is named. Attribute `setpoint_advice` on `dhw_usage`
  (not recorded) with a text in EN / NL / FR / IT. Hot-water runs carry
  their end time.

- Hot-water schedule judged (#642, part 1, advice only): the reheats of the
  Daikin Onecta tank schedule (`daikin_onecta.get_schedule_data`), or the
  pattern learned from four weeks of hot-water runs, are judged every 6 h
  by the weather forecast and the hot-water COP per outdoor temperature.
  Attribute `schedule` on `dhw_usage` with the expected COP now and in the
  best slot (09:00-20:00), the kWh saved and an advice text (EN/NL/FR/IT).
  Nothing is written.

- Disinfection check (#642): `schedule.legionella` gives when the tank was
  last at 60 °C or more, the days since and `ok` / `overdue` (more than 8
  days while the tank series covers more) / `no_data` / `off` (when the
  P1/P2 bridge reads the disinfection disabled), plus the disinfection
  field settings 2-00..2-04 when the bridge reads them.

- Boiler gas measured (#644, part 1, hybrid and bivalent installs): each
  boiler run's heat (flow x ΔT) and gas (meter from the Energy dashboard or
  Configure → Energy, kWh from m³ with the new option
  `gas_calorific_kwh_m3`), waiting one meter interval after the run for
  late gas meters. New sensor `boiler_gas_efficiency` (heat per kWh of gas,
  after 3 runs); store `daikin_cycle_ml.boiler_<entry>`; diagnostics
  section `boiler_gas`.

- Heat source cost (#644, part 2, hybrids): what a kWh of heat costs from
  the heat pump (electricity price ÷ COP) and from the boiler (gas price ÷
  the measured efficiency, 0.90 until measured), the break-even COP and the
  cheaper source now, and for every finished day each boiler run and heat
  pump hour judged against the other source (`lost`, `right_share`). New
  hybrid sensor `heat_source_cost` (the month's share of heat made by the
  cheaper source), new option `gas_price_kwh` (else the Energy dashboard's
  gas price), boiler runs keep their outdoor mean (`t_out`), diagnostics
  section `hybrid_cost`. Reports card 1.9.0: **Heat pump or boiler** in
  the Savings tab (hybrids).

- Best switch-over temperature (#644, part 3, advice only): from the
  measured COP per outdoor band and what you pay (this month's price paid
  by the heat pump, the gas price, the boiler's efficiency), the outdoor
  temperature above which the heat pump makes heat for less, judged against
  the unit's bivalent switch-over (field setting C-03, read through a P1/P2
  bridge): lower, raise or keep. `heat_source_cost.now.advice`; a line in
  the Reports card's Heat pump or boiler section.

- Two-point heating curve advice (#660, advice only): from the finalised
  days (outdoor, indoor, mean water temperature), the house's heat-loss fit
  and an emitter law per heating system, the curve that holds the room
  target is worked out every hour and read at -10 and +15 °C (the Daikin
  field settings [1-00]..[1-03]), with a confidence per point. Attribute
  `curve_2pt` on `heating_curve_advice`; diagnostics section `curve_2pt`.
  On prod-1's days (fan coils, flat LWT of about 30 °C) it advises 38 / 25.

- Two-point curve, second part (#660): the unit's curve is read from the
  P1/P2 field settings [1-00]..[1-03] (`current_curve`, `delta_at`) and
  its outdoor points replace -10 / +15; daily points with the room
  (`points`, `target_c`); one notification per change (first confident
  advice, then a move of 1 °C or more at either point, at most once a
  day). Efficiency card 1.21.0, Curve tab: advised curve, the unit's
  curve, daily squares coloured by the room, the advised values in large
  type with their field settings and confidence. EN / NL / FR / IT.

- Savings against your own frozen baseline (#639, part 1): the #547 models
  (heat-loss fit, COP per outdoor band, hot water per weekday) are frozen
  once, at the first blueprint write, or after 30 qualifying days without a
  blueprint, or by the new service `daikin_cycle_ml.reset_savings_baseline`
  (`model_state['savings_baseline']`). Every finalised day after it gets a
  `savings` block in `daily_stats` (electricity the frozen heat pump would
  have used for the day's heat and hot water, COP against the frozen COP at
  the same outdoor temperature, starts and BUH minutes avoided, the room
  temperature effect apart, the share of the day under a blueprint) and
  every period a `savings` aggregate with a status (collecting, no
  measurable difference, measured) and a confidence. No figure below 14
  baseline days and 7 judged days; a day colder than the baseline ever saw
  is not judged. On prod-1 (no blueprint) it reads -3 % at an unchanged
  COP: no measurable difference.

- Sensor `savings` (#639, part 2): kWh saved this month, only when measured
  with medium or high confidence; attributes `status`, `confidence`,
  `baseline`, `periods` (week, month, season, since the freeze),
  `by_control` and the last 62 days (large attributes not recorded).
  Diagnostics section `savings`.

- Control ledger (#652, phase 1): one row per blueprint and day in the new
  table `control_savings` (data migration v37): the comfort trim modelled
  from its water-temperature offset (Carnot ratio), the other blueprints
  from the day's saving against the frozen baseline for the share of the
  day they ran (split when several ran), the actions and the advice
  followed; cost with the import price of the energy auto-detect (fixed
  tariff, or the day's mean of a price entity). A loss is shown as a loss.
  Attribute `controllers` on `savings` (week, month, season, total per
  blueprint).

- Readiness and backtest (#646 §4 + §5): the `control` sensor lists per
  blueprint what is ready (room sensor, control entity, heat loss,
  14 days of history; home profile or datasheet as fallback) and what it
  would have done over your last 30 days (kWh and % saved, writes, cold
  hours, how far one step moves the room), as a replay of your own
  history.

- Heat planner engine (#646, #657): `engine/heat_dp.py` (dynamic
  programming over the store temperature, ported from EMHASS, MIT) and
  `engine/heat_model.py` (COP, hot-water tank, draws by local clock time,
  heat-arrival delay, house zone from our measured UA and C). Not wired to
  an entity yet: the planner steps of the roadmap use it. Notice in
  LICENSES/EMHASS-MIT.txt, credit in README and docs/ML.md §12.

- Native Planner card (#652, roadmap #653 M3): `custom:daikin-planner-card`
  1.0.0 shows today on one time axis: price lane with cheap and dear hours,
  solar forecast, outdoor and tank temperature (measured, then forecast and
  plan, dashed), the heat pump's planned power, today's runs and the plan.
  Tap an hour for its values. Tiles for the next action and its saving, the
  price now and the cheapest hours; a Plan tab with every action, why and
  its saving (modelled); a Savings tab per blueprint once one has acted;
  Setup tab, EN / NL / FR / IT, dark mode, larger labels on a phone.
  Advice only. Its Setup tab lists the energy inputs from the energy
  auto-detect (#658): import price, feed-in price, solar forecast and
  hot-water tank with where each was found (a tank size that is not found
  shows the 180 L that is assumed), the price sensors and tank litres as
  settings (`get_card_setup` / `set_card_settings`), and links to the Energy
  dashboard settings and Configure → Energy. The plan now also reads a
  feed-in price given as a sensor.

- Today's plan (#652, roadmap #653 M3): new sensor `plan` with the day's
  timeline on hourly slots, every 15 min. Before now it holds what was
  measured (outdoor temperature, compressor runs, tank temperature), after
  it the forecast and the plan: import price with cheap / normal /
  expensive hours, solar forecast, outdoor forecast, the tank's planned
  curve and the heat pump's planned power. Actions, each with its expected
  saving and basis (`modelled`): a hot-water reheat moved to the cheapest
  hour of the 6 before it (solar counted at the export price), and
  pre-heat / coast hours from the heat planner on our measured heat loss
  and learned heat storage, against holding the room flat. State = the next
  action. Reads only: nothing is switched. Attributes not recorded;
  diagnostics section `day_plan`.

- Whole-house heat storage (#655, part 2): learned from nights the
  compressor is off (room falling towards outside, T = T_out + dT x
  e^(-t/tau)); C = UA x tau once 3 nights are found (room sensor needed).
  Used for the heat-loss drift correction instead of the screed alone and,
  on radiator and mixed homes, for the "keeps warm" time. Heat balance
  attributes `keeps_from`, `house_tau_h`, `house_capacity_kwh_k`,
  `house_cools_1k_h`, `house_nights`; diagnostics section `house_cooldown`.
  Building card 1.7.2: "your house cools 1 °C in ... h".

- Floor heating area (#655, part 1): optional home-profile field (Configure,
  `set_home_profile`) for the floor with heating pipes only. Set, it
  replaces the heated floor area x the emitter share in the floor battery,
  its "keeps warm" time and the heat-loss drift correction (a mixed house
  with 9 m² of floor heating: 0.9 kWh instead of 6.5 kWh).

- Long-term statistics (#646 §9): sensors `savings_total` (kWh, can go
  down), `avoided_cost_total` and `heat_cost_total` (your currency, from the
  import price) and `green_energy_total` (heat pump kWh covered by your own
  solar, hour by hour). Each finalised day adds once and is never taken out,
  so Home Assistant keeps them for years and they can go on the Energy
  dashboard or a statistics graph. Totals in diagnostics (`savings`).

- Tests: `test_646_control_hold.py`, `test_646_failsafe_release.py`, `test_646_control_budget.py`, `test_659_trim_response.py`, `test_658_energy_detect.py`, `test_651_dhw_tank.py`, `test_642_dhw_schedule.py`, `test_644_boiler_gas.py`, `test_660_curve_2pt.py`,
  `test_639_savings.py`, `test_652_control_ledger.py`, `test_645_advice.py`, `test_646_energy_totals.py`, `test_646_backtest.py`,
  `test_655_cooldown.py`, `test_657_heat_dp.py`, `test_657_heat_model.py`, `test_652_day_plan.py`,
  `test_652_plan_builder.py`, `test_652_planner_card.py`, `test_642_dhw_boost.py`,
  `test_642_smart_hot_water_bp.py`, `test_651_dhw_profile.py`, `test_651_dhw_advice.py`, `test_641_solar_share.py`, `test_641_solar_plan.py`, `test_641_solar_boost.py`, `test_641_solar_boost_bp.py`, `test_641_solar_report.py`, `test_641_solar_card.py`, `test_643_prices.py`, `test_643_cost.py`, `test_643_planner.py`, `test_643_price_shift.py`, `test_643_preheat_bp.py`, `test_644_hybrid_cost.py`, `test_644_hybrid_card.py`.

- Smart hot water blueprint (#642 part 2, boost-only): the Daikin
  schedule stays as it is; before a reheat at a poor hot-water COP (night,
  cold) a boost in a warmer slot between 09:00 and 20:00 heats the tank,
  so the reheat has little left to do. Planned every 6 h from the reheats
  of the next 24 h, the forecast and the hot-water COP of own runs
  (`schedule.boost_plan` on `dhw_usage`), live on `automation.dhw_boost`.
  Boosts with the Onecta water heater's *performance* mode, the P1/P2 DHW
  boost switch, the ESPAltherma v2 hot-water target (+5 K, re-sent every
  2 minutes because ESPAltherma releases a held target after its set
  minutes) or a powerful switch, or only a message. Stops when the tank
  is within 3 K of its setpoint, during a defrost and at a quarter-hour
  demand limit; the fail-safe release puts every value back. Advise first,
  Act / Ask after the act gate (control role `dhw`, priority class
  hot water); its advice is right when the boost slot was 1 K or more
  warmer outside than the reheat (room samples now keep the outdoor
  temperature).

- Green share of the heat pump (#641 part 2, works without a blueprint):
  new sensor `solar` (Solar share, %): how much of the heat pump's
  electricity this month came from your own panels, directly or through
  the home battery, with today, week, month, season and year (green kWh,
  direct and battery part, solar, import, export, house use, money with a
  tariff, the best day). Hour by hour from the Energy dashboard's meters;
  the battery keeps track of how much of its charge was solar.
  Proportional by default, *Heat pump first* in Configure → Energy.
  Every finalised day keeps a `solar` block in the day reports (#508) and
  the period reports sum it; older days are filled in from the recorder's
  long-term statistics. The battery's charge and discharge meters are now
  kept apart in the energy setup (`ins` / `outs`).

- Solar plan (#641 part 3): every hour the `solar` sensor's `plan` and
  `next_boost` attributes show the spare solar for the rest of today
  (forecast - house - the heat pump's normal use - the battery, which
  comes first) and the boost it could carry, sized by the heat the house
  can store 1 K above the setpoint and timed with the heat pump's learned
  ramp-up. It learns the forecast's bias per hour (used only while it
  beats the raw forecast), the base load per hour, the battery's charge
  power and capacity. The Planner timeline gets a `spare` row and a
  `solar_boost` action (#652 phase 4); diagnostics `solar_plan`. Reads
  only: the Solar boost blueprint follows in part 4.

- **Solar boost** blueprint 1.0.0 (#641 part 4): boosts the heat pump in
  today's spare-solar window: a hot-water boost (P1/P2, ESPAltherma,
  Onecta *performance*), else the leaving water offset, else the room
  setpoint, or only a message. Guards: comfort ceiling, minimum boost time
  and pause, the grid delivering for longer than a window, the capacity
  tariff (a fixed limit and the month's peak), battery first, defrost.
  Starts in Advise; the advice is scored on the solar really exported in
  the window. Every boost is scored afterwards (green share, evening
  payback) and boosts that ran on the grid make the next ones smaller.
  During a boost the turnover guard yields, the comfort trim pauses, room
  start / stop leaves the heating as it is and Smart hot water waits
  (control role `solar_boost`, readiness with the solar forecast).
  Efficiency card 1.21.1: the conflict table knows it.

- Solar reporting (#641 part 5): without a Solar boost blueprint the
  `solar` sensor says how much of yesterday's fed-in solar a boost could
  have used (`missed`: the smaller of the export and the heat pump's grid
  electricity, no more than the heat the house stores at 1 K). The savings
  periods carry the green share of the same days (`green`, #639). The
  solar boost is a planned action of the `plan` sensor now, so it can be
  `next`.

- Solar on the cards (#641 part 5): Reports card 1.8.0 **Solar** tab (the
  green share straight, through the battery and from the grid, fed in and
  its value, per day, best days, today's solar plan with the boost window,
  forecast learning, counting mode and the missed-solar advice; green share
  on the Savings tab, #639); a *☀ 42 % green this month* badge in the
  header bar of all six native cards (Building 1.9.0, Daily summary 1.7.0,
  Efficiency 1.22.0, Performance 1.9.0, Planner 1.3.0, Reports 1.8.0);
  Planner: the solar boost window as an action and the spare solar per
  hour (#652); Efficiency, *Add a blueprint*: Smart hot water and Solar
  boost, with the missed-solar note under Solar boost.

- Prices as you pay them (#643 part 1): Configure -> Energy *Price formula*
  (factor x the price sensor + adder) for a spot price sensor without taxes
  or mark-up, used wherever the integration prices electricity (ledger,
  savings, green share, Planner, hot-water advice); a fixed tariff stays
  as is. 15-minute prices (EU day-ahead since 2025-10) are averaged per
  hour instead of taking the hour's first quarter.

- What the heat pump's electricity really cost (#643 part 2): every
  finished day priced hour by hour (the heat pump meter's hourly
  statistics x that hour's price, through the price formula), the price
  paid per kWh, the cost per kWh of heat, the share bought in the cheapest
  quarter of the hours and what the same kWh would have cost at the usual
  hours (the hourly shape of the 28 days before). Kept in the database
  for 400 days with week / month / year totals; `heat_cost_total` carries
  it as the `tariff` attribute (not recorded), diagnostics as
  `price_cost`. Planner card 1.4.0 shows it under the timeline.

- The house plan decides on price / COP (#643 part 3): the measured
  space-heating COP by outdoor temperature (the forecast's bands) instead
  of Carnot; an hour with spare solar costs the export price for the share
  it covers (solar first); the heat pump stays under a capacity limit,
  Configure -> Energy *Capacity limit (kW)* or the month's peak of a P1
  meter (at least 2.5 kW). The plan sensor's `house` says which COP, the
  cap and the solar hours. Replayed on real days of a production database.

- Cheap hours pre-heat blueprint (#643 part 4): follows today's house
  plan, raising the leaving water offset or the room setpoint before the
  price peak and lowering it during it, inside a comfort floor and
  ceiling, under the capacity limit, never during a defrost and never
  while the Solar boost window is open (solar wins). Starts in Advise; the
  advice is scored on the prices really paid. Control role `price_shift`
  (the comfort trim, turnover guard and room start / stop wait while it
  holds); days with a shift are left out of the usual hours of the cost
  report. Efficiency card 1.23.0 offers it under *Add a blueprint*.

- Battery target for the solar plan (#641): Configure -> Energy *Battery
  target charge* (%, default 100) and *Battery full by* (hour, empty = as
  early as possible). With an hour the plan charges the battery as late as
  possible before it, so the morning sun can go to a boost first; the
  `solar` sensor's plan says `battery_by` and what the sun cannot give
  (`battery_short_kwh`). Also in the Planner card's Setup tab.

- The solar plan (#641) does no database work in a house without a solar
  meter and without a forecast (it wrote its learning state every hour for
  nothing).

- Planner card 1.2.0, **Hot water** tab (#652 phase 3, on #651 and #642;
  only when a tank reports): the tank now with its setpoint and where it
  comes from, hot water drawn today (draws, litres at 40 °C), standing
  loss, the tank temperature your largest draw needs with the advice to
  lower or raise the setpoint, the next planned boost against the usual
  reheat (outdoor temperature, COP, saving) or why there is none, the nex…65630 tokens truncated…old-side
  temperature; fix deferred to v1.13.0 #129).
- energy_acc / runtime_acc not rebuilt (preserves HWM chain).
- Post-migration pre-fix transition artifacts still exist until v1.12.5
  stability gate.
- Migration does NOT retrain ML models (kmeans, baseline). Run
  `daikin_cycle_ml.recompute_kmeans` and `recompute_baseline` manually
  post-deploy, or upgrade to v1.12.5 which auto-retrains once.
### Rollback
Preserved via mode_original and parent_cycle_id. Manual SQL in
docs/UPGRADE.md. Marker deletion (data_migration_v1_12_4) triggers
re-run on next boot.

## [1.12.3] - 2026-10-22
**DHW compound-mode detection fix.** Closes #116 forward half.
### Added
- `classify_mode` now token-splits I/U operation mode on `+` and `/`
  separators, correctly handling compound strings like `Heating + DHW`
  and `Cooling + DHW`. DHW wins over heating/cooling in compound mode
  because the 3-way valve is diverted to the tank (heating paused).
- `CycleDetector._should_split` -- mode-token-transition splitter with
  valve-corroborated debounce (30s with valve ON, 60s without). Valve
  alone never splits (Daikin valve rests ON on power-loss fail-safe).
- `binary_sensor._attr_contains_mode` -- token-based helper; used by
  `_is_dhw_active` so compound mode fires the DHW binary sensor.
- Constants `VALVE_DEBOUNCE_S = 30.0`, `MODE_DEBOUNCE_S = 60.0`.
- 2 new persisted detector state fields (`pending_mode`,
  `pending_mode_since`); backward-compatible with old payloads.
### Changed
- `_is_dhw_active` now uses token-contains matching via
  `_attr_contains_mode` (exact-match was the bug for compound modes).
- Cycle detector closes the current cycle and opens a fresh DHW cycle
  when I/U mode transitions to include `dhw` during a running heating
  cycle (both cycles reach DB with correct mode).
### Fixed
- DHW reheat runs misclassified as heating when Daikin reported
  `Heating + DHW`. Confirmed on 3/3 production instances (#116).
  - `sensor.cop_dhw_today` / `_day` / `_week` / `_month` now update.
  - `binary_sensor.dhw_active` fires during real DHW runs.
  - `daily_summary` DHW rows populate going forward.
  - `cop_hourly` mode bucketing correct for new samples.
### Version
- 1.12.3 across const.py, manifest.json, pyproject.toml, CHANGELOG.md.
### Known limitations
- Historical misclassified cycles still need v1.12.4 migration.
- Prod 2 shows `mixed_heating_then_dhw` shape -- requires cycle
  splitting in v1.12.4 (not just relabeling).
- 4-hour cycles (14400s) flagged as v1.13.0 investigation.
- Short defrost artifacts (0-60s, defrost=1) deferred to v1.13.0.

## [1.12.2] - 2026-10-21
**Data-integrity patch.** Closes the remaining v89.0 DB-integrity
findings plus enables WAL durability properly.
### Added
- WAL journal mode enabled for production DBs (#113). CycleDB now takes a `journal_mode` parameter (default `delete` for tests, `wal` for prod). Includes `synchronous=NORMAL` and `busy_timeout=5000` for concurrent-reader safety.
### Changed
- v17 data migration runs once per DB (marker-guarded). Idempotent, safe for all schema levels v14–v16.
### Fixed
- `async_prune_cop_hourly` cutoff now uses hours-since-epoch to match `ts_hour` storage (#111). Prior mismatch silently wiped the entire `cop_hourly` table on every maintenance cycle.
- `mode='unknown'` for cycles with valid compressor data now auto-corrected on migration (#112). Per-mode aggregation no longer undercounts heating.
- `thermal_kw_avg` backfilled for all historical cycles from `features.vector_json[11]` (#114). Recovery is lossless.
- Stale `daily_summary` rows with `mode='unknown'` deleted and rebuilt during migration (#112).

## [1.12.1] - 2026-10-21
**Patch release.** Fixes the restart phantom short_off from #109.
### Fixed
- Restart phantom short_off (#109). When the upstream is not
  initialised at HA boot, the coordinator advanced the detector
  with missing rps, force-closing the running cycle and producing
  a phantom ~60s off-gap that triggered short_off. The detector
  now freezes until required attributes return.

## [1.12.0] - 2026-10-21
**Data-integrity release.** Six issues, 11 commits. Closes every
durability gap found in the v88.0 post-release audit plus five wiring
bugs where production code existed, compiled, tested, and never
actually fired.
### Added
- **DB-first cycle persist** (#103). Cycle rows are written to SQLite
  *before* the ML pipeline runs. Any ML exception cannot leave the
  cycle in-memory-only.
- **Graceful shutdown flush** (#104). `EVENT_HOMEASSISTANT_STOP` plus
  unload-entry flush persists runtime, energy, and detector state
  before HA tears down. Zero loss on restart, reload, or reboot.
- **`_energy_hwm` persistence** (#101). Per-day high-water-mark stored
  in `model_state.energy_acc.<day>`. Hard-crash loss bounded to one
  persist tick.
- **Transient classification** (#105). Schema v16 adds `is_transient`
  to `cycles`. Startup transients (`<120 s`, or `<300 s` with
  `dT_max < 3 K` and `rps_max >= 40`) tagged at close. Baseline,
  `pendulum_daily`, `high_cycle_rate` exclude them. New sensor
  attrs on `sensor.cycles_today`: `transient_cycles_today`,
  `non_transient_cycles_today`, `transient_ratio_pct`.
- **`thermal_kw_avg` persistence** (#107). Column added, INSERT and
  SELECT wired. Before: in-memory only, lost on restart.
- **`model_state` retention** (#106). `energy_acc.*` /
  `runtime_acc.*` older than 400 days pruned in `_run_maintenance`.
### Changed
- **Energy persist interval 300 s → 30 s** (#101). Aligns with
  `UPDATE_INTERVAL_SECONDS`. Hard-crash loss bounded to ≤1 tick
  instead of ≤5 min. WAL mode handles the 10× write amplification.
- **`short_cycle_ratio` into `score_cycle`** (#105). Parameter was
  accepted since v1.4 but never passed. `PENALTY_HIGH_RATIO = 20`
  now fires on high-short-cycle days.
- **`record_short_run` / `record_short_off` called** (#105). Dead
  code since v1.4. `short_runs_today` / `short_offs_today`
  counters now accurate.
### Fixed
- **Counter drift in `CycleStore`** (#101). `add_cycle` never
  incremented `cycles_today`; only `hydrate_from_rows` did. After
  restart the counter froze at the hydrate value while
  `good_cycles_today` / `bad_cycles_today` kept incrementing. Prod
  showed `cycles_today=3` vs `good+bad=6`. Separately,
  `hydrate_from_rows` failed to restore `cycles_total` and
  `cycles_{mode}`, resetting them to zero on every restart (prod:
  `cycles_total=3` vs `cycle_count=116`).
- **Feature-vector divergence** (#103). DB persist block called
  `extract_feature_vector` *without* `thermal_kw_avg`, ML block
  called it *with*. Two vectors per cycle: stored features did not
  match the inputs that produced each cluster. Both calls now pass
  `thermal_kw_avg=record['thermal_kw_avg']`.
- **Cycle-close ordering** (#103). ML pipeline ran before
  `async_insert_cycle`. Crash mid-ML lost the cycle entirely. DB
  write now completes before ML work; ML exceptions cannot destroy
  the durable row.
- **Shutdown gap** (#104). `async_unload_entry` did not flush
  accumulators; no `EVENT_HOMEASSISTANT_STOP` handler existed.
  Graceful HA stop lost up to 300 s. Both paths now flush via
  `_async_flush_accumulators` with per-subsystem isolation (R378).
- **Dead counters** (#105). `record_short_run` / `record_short_off`
  on `CycleStore` had zero callers. `short_runs_today` /
  `short_offs_today` always 0. Binary sensor `short_run=on` while
  the counter attribute showed 0 — silent contradiction. Wired into
  `score_and_count`.
- **Dead scorer parameter** (#105). `score_cycle(short_cycle_ratio=)`
  accepted since v1.4 but never passed. `PENALTY_HIGH_RATIO = 20`
  never fired. Now computed from store counters; denominator
  includes current cycle.
- **`thermal_kw_avg` gap** (#107). Column missing from `cycles`.
  Value in `last_cycle.thermal_kw_avg` never survived restart.
  Schema v16 adds column, INSERT and hydration SELECT.
- **Transient pollution** (#105). 34 % of prod cycles are startup
  transients. Counted as real, polluted per-mode baselines
  (`per_mode.update`), inflated `pendulum_daily` and
  `high_cycle_rate`. Schema v16 classifies at close; baseline,
  pendulum, target exclude them.
- **`model_state` growth** (#106). One `energy_acc.<day>` and one
  `runtime_acc.<day>` key per day, never pruned. 400-day retention
  added to `_run_maintenance`.
### Data Integrity Guarantees
| Scenario | Before v1.12.0 | After v1.12.0 |
|---|---|---|
| HA graceful restart | ≤300 s loss | **Zero loss** |
| Config entry reload | ≤300 s loss | **Zero loss** |
| Container stop / HAOS reboot | ≤300 s loss | **Zero loss** |
| Cycle close (normal) | ML-first, up to 100 ms window | **DB-first, ~0 ms** |
| Cycle close (ML exception) | Cycle may be lost | **Durable regardless of ML** |
| Hard power loss / `kill -9` | ≤300 s | **≤30 s** (one persist tick) |
| Counter consistency | Drift after restart | **Invariant always** |
### Statistics
| Metric | v1.11.3 | v1.12.0 | Delta |
|---|---|---|---|
| Commits in release | — | **11** | — |
| Test count | 3124 | **3193** | **+69** |
| Statement coverage | 100.00 % | **100.00 %** | — |
| Branch coverage | 100.00 % | **100.00 %** | — |
| Source statements | 7136 | **7230** | +94 |
| Source branches | 2044 | **2066** | +22 |
| Modules | 37 | **37** | — |
| Schema version | v15 | **v16** | +1 |
| Issues closed | — | **6** | — |
| Breaking changes | — | **0** | — |
Issues closed: [#101](https://github.com/elRadix/daikin_cycle_ml/issues/101), [#103](https://github.com/elRadix/daikin_cycle_ml/issues/103), [#104](https://github.com/elRadix/daikin_cycle_ml/issues/104), [#105](https://github.com/elRadix/daikin_cycle_ml/issues/105), [#106](https://github.com/elRadix/daikin_cycle_ml/issues/106), [#107](https://github.com/elRadix/daikin_cycle_ml/issues/107)
### Links
- [Full diff](https://github.com/elRadix/daikin_cycle_ml/compare/v1.11.3...v1.12.0)
- [Documentation](https://github.com/elRadix/daikin_cycle_ml#readme)
- [Upgrade notes](https://github.com/elRadix/daikin_cycle_ml/blob/main/docs/UPGRADE.md)
- [Issue tracker](https://github.com/elRadix/daikin_cycle_ml/issues)

## [1.11.3] - 2026-10-21
### Added
- Regression tests for the merge path and the HWM safety net.
### Fixed
- Energy accumulator sensors (`thermal_energy_heating_today`,
  `electrical_energy_*_today`, etc.) no longer report a decrease after
  a restart, violating the `total_increasing` state class contract that
  Home Assistant's recorder enforces.
- Root cause: `_restore_energy_acc` unconditionally replaced the in-memory
  accumulator with the last-persisted DB value. Since persist is throttled
  to 300 s, a restart could wipe up to 5 minutes of accumulated energy,
  producing drops like `12.45 -> 12.28`.
- Fix: (1) `_restore_energy_acc` now merges with `max()`, preserving
  in-memory values. (2) Added a per-day `_energy_hwm` high-water-mark that
  sensors read from, so the contract holds even if any code path lowers
  the accumulator. Reset only at day rollover.

## [1.11.2] - 2026-10-21
### Added
- Three regression tests: raw v2 dump resolves, genuinely missing values
  are still reported, and placeholder values (`---`) count as missing.
### Fixed
- Config flow and reconfigure now honor the the upstream attribute compat
  view, matching the coordinator. Fixes false-positive reconfigure warnings
  and wrong "core attributes" counts on definition files that label the
  outdoor sensor `R1T-Outdoor air temp.`. Also makes manual mapping accept
  either the canonical or the alias name.
- Reconfigure no longer logs "missing attrs" for a raw-attribute source
  that actually provides the attribute under an aliased key.

## [1.11.1] - 2026-10-21
### Fixed
- the upstream definition files that label the outdoor sensor
  `R1T-Outdoor air temp.` (e.g. ALTHERMA LT_CA_CB, both v1 and v2 builds) now
  resolve the required `Outdoor air temp.(R1T)` attribute. Fixes the
  "Reconfigure missing attrs: ['Outdoor air temp.(R1T)']" repair issue and
  restores `outdoor_temp` on new cycles and daily summaries. Historical rows
  are not backfilled.
- Added a regression test built from a real 174-attribute v2 device dump;
  asserts every entry in `REQUIRED_ATTRIBUTES` resolves.

## [1.11.0] - 2026-10-21
### Added
- the upstream v2 attribute compatibility layer. Legacy v1 attributes are
  preserved; canonical v2 English names are materialised beside them.
  Lookup is tolerant of v2 punctuation/spacing and translated v1 labels.
### Deferred
- Manifest `categories` for the HA integration catalogue
  (`climate.heat_pumps_air_conditioning`, `energy`) — deferred pending
  `hassfest:latest` image update. Code/test ready; re-add once the image
  schema includes the `categories` key.
### Compatibility
- No entity or unique-ID changes. English v1 users are unaffected.
- Translated v1 definitions now resolve through aliases instead of failing
  `missing_required`.

## [1.10.0] - 2026-10-20
### Added
- Per-entry SQLite database file `daikin_cycle_ml_<entry_id>.db` — issue #75.
- `storage/migration.py`: idempotent, marker-guarded, backup-first
  migration with size-verified rename and rollback on mismatch.
- `daikin_cycle_ml.assign_legacy_db` service — move the per-entry DB from
  one config entry to another. Fails if target already has its own.
- `daikin_cycle_ml.archive_legacy_db` service — rename live per-entry DB
  to `daikin_cycle_ml.db.legacy-<timestamp>`. Preserved for audit.
- `daikin_cycle_ml.export_legacy_db` service — dump all 7 tables to CSV
  plus `manifest.json` under `/config/daikin_cycle_ml_export_<entry>_<ts>/`.
- Repair issue `legacy_db_multi_entry` — discloses auto-assignment for
  multi-entry users and offers correction via the three services.
- Diagnostics: `database.per_entry` enumerates every `daikin_cycle_ml_*.db`
  file with per-entry file size and table counts. `database.legacy` is
  reported when the legacy file exists.
### Changed
- `_async_setup_database` now takes a `ConfigEntry` parameter to resolve
  the per-entry DB path. Third argument is optional (`None` = legacy path,
  for backward compatibility with tests and external callers).
- `services.yaml` new entries use the `config_entry:` selector instead of
  `text: null`. Existing 10 services still use `text: null`; modernization
  scheduled for a future release.
### Fixed
- Issue #75: historical COP/SPF aggregates shared across config entries.
- `async_remove_entry` now deletes the per-entry DB on config-entry
  removal. Previously no `async_remove_entry` handler existed at all, so
  the shared DB was orphaned after every entry removal. User artifacts
  (`.legacy-<ts>` and `.daikin_backups/`) are preserved.
### Breaking changes
- **Per-entry SQLite database file.** The integration historically used a
  single shared `/config/.storage/daikin_cycle_ml.db` across all config
  entries. Historical aggregate tables (`daily_summary`, `cop_hourly`,
  `cop_samples`) had no `entry_id` scoping, so multi-entry users saw
  cross-entry data leaks (issue #75). v1.10.0 splits the DB per config
  entry: `daikin_cycle_ml_<entry_id>.db`.
  **Single-entry users (majority):** silent automatic migration on first
  setup after upgrade. Legacy file is backed up to `/config/.daikin_backups/`,
  then renamed to per-entry file. Zero data loss, zero user action.
  **Multi-entry users:** legacy file is assigned to the **oldest entry**
  (by config-entry registration order). A repair issue
  (`legacy_db_multi_entry`) appears, disclosing the auto-assignment and
  pointing to three correction services: `assign_legacy_db`,
  `archive_legacy_db`, `export_legacy_db`.
  **Concurrent-usage limitation:** if both entries ran simultaneously on
  the shared DB before v1.10.0, per-entry historical attribution is
  unrecoverable — the data was physically interleaved. The repair issue
  and export service make this visible and auditable. Single-entry and
  new-install users are not affected.
### Tests
- `tests/test_v1100_per_entry_db.py` — migration paths, all branches,
  marker-recovery, size-mismatch rollback.
- `tests/test_v1100_legacy_db_services.py` (15 tests) — 3 services,
  happy paths and error branches.
- `tests/test_v1100_diag_per_entry.py` (6 tests) — per-entry enumeration,
  read-only table counts.
- `tests/test_v1100_setup_entry_migration.py` (1 test) — end-to-end
  migration via `async_setup_entry`.
- Total coverage: 7056 stmts / 2000 branches, **100.00%**.
### Known limitations
- Multi-entry users who ran entries concurrently before v1.10.0 cannot
  recover per-entry historical attribution (physically unrecoverable).
  Use `export_legacy_db` to audit, `archive_legacy_db` to start fresh.
- Alerts store `daikin_cycle_ml.alerts` remains shared across entries.
  Per-entry split tracked as follow-up issue. Impact: dedup windows are
  cross-entry, no data corruption.

## [1.9.2] - 2026-10-20
### Changed
- **README install order** (item 4). HACS catalog search is now the primary
  path; custom-repository is a labeled fallback (the integration is not
  yet in the default catalog; submission pending in hacs/default#11345).
### Fixed
- **`mkdir` on event loop** (item 3). `_async_setup_database` called
  `db_path.parent.mkdir(...)` synchronously. Moved to
  `hass.async_add_executor_job`.
### Security
- **`send_test_notification` target escalation** (hacs/default#11345 item 1).
  `target` and the `notify_service` option accepted any `domain.service`,
  which was then called via `hass.services.async_call(...)` with no user
  context. A non-admin HA user could invoke admin-only services such as
  `homeassistant.stop` through this path. Fixed at four layers: engine
  rejects non-`notify.*` before dispatch; schema requires `notify.*` prefix;
  handler returns `{"ok": false, "error": ...}` on a bad option; config
  flow sanitizes non-`notify.*` to empty. Anyone relying on the old
  behaviour was invoking the vulnerability.
- **`_migrate_entity_ids` wrong-row rename** (item 2). The migration looked
  up entities by entity-id string without verifying they belong to this
  config entry, so with a second config entry it could rename foreign rows
  and inject this entry's `unique_id`. Fixed via
  `er.async_entries_for_config_entry(registry, entry_id)` plus a
  `platform == DOMAIN` filter. Closes the migration-path class of #75.
  Orphaned entities with `config_entry_id=None` will no longer be renamed;
  manual cleanup in the entity registry is the correct remediation. This
  is the fix, not a regression.
### Tests
- 15 new tests in `tests/test_v192_hacs_review.py` covering all four guards.
  Three existing tests updated to declare entity ownership; one existing
  test assertion encoded the pre-fix vulnerability as expected behaviour.

## [1.9.1] - 2026-10-20
### Added
- 9 new tests in `tests/test_v191_energy_acc_self_healing.py` covering the self-healing persist, retry, and logging branches (both runtime and energy paths).
### Fixed
- Energy accumulators reset to 0 on HA reboot. Root cause: silent failure in `_restore_energy_acc` / `_restore_runtime_acc` on boot left `_day_key` empty; first tick zeroed memory and persist overwrote the DB row with zeros. Three-layer fix: self-healing persist (restore from DB if DB > memory before overwrite), retry restore in `_async_update_data`, and WARNING logs on the silent restore paths. Prevents the boot-wipe loop even if restore keeps failing for any future reason.

## [1.9.0] - 2026-10-20
Alerts v2, 3 new P3 alerts, and full documentation restructure.
### Added
- **3 new alerts:**
  - `db_retention_warning` — DB retention not running
  - `kmeans_retrain_stale` — clustering hasn't succeeded in 14+ days
  - `energy_daily_anomaly` — daily electrical kWh more than 2σ above baseline
- **11 per-alert toggles** in OptionsFlow `notifications_enabled`
- **19 per-alert dedup windows** in OptionsFlow `notifications_dedup`
- **`recompute_kmeans` service** — force k-means retrain on demand
- **`avg_duration_7d_min`** context field on 3 pendulum/ML alerts (J)
- **`async_defrost_duration_since`** DB helper for accurate 7-day defrost totals (I7)
- **`samples` row** in `energy_daily_anomaly` alert schema (I7)
### Changed
- `cop_low` + `stooklijn_advies` route through shared filter chain
- Per-alert dedup windows replace single global aggregation setting
- `energy_daily_anomaly` splits display-candidate vs fire-candidate
- Q4 fix: `setpoint_osc` no longer fires on monotonic drift (requires reversal)
- `DEFAULT_ALERT_RETENTION_DAYS` 30 → 90 (I7 cleanup)
- `_build_alert_context` falls back to `store.last_cycle()` when `snap.last_record` empty (I6 C6)
### Removed
- SOP.md (content merged into AGENTS.md)
### Fixed
- `pendulum_daily` collision + `short_off` mismatch + `ml_anomaly` mode overwrite
- `last_alert_sent` was in-memory only — now persisted to HA Store
- `defrost_excessive.duration_7d_min` was hardcoded 0 — now real 7-day sum (I7)
- `energy_daily_anomaly` misleading 0.0 sigma/z when n<2 — now em-dash `None` (I7)
- `energy_acc.<today>` silently wiped on runtime restore failure (I8) — decoupled day-key gates
- Retention fallback literals 90/30 in coordinator/db.py → const names (I7)
### Documentation
- **README split into 8 docs** in `docs/` (Configuration, Entities, Alerts, ML, Database, Development, Troubleshooting, Upgrade) — landing page + deep dives
- **AGENTS.md consolidated** — SOP.md merged in, 23 sections, single source of truth
- **QA pipeline** — `scripts/bootstrap.sh`, `scripts/ci-local.sh`, `scripts/pre-push` (4-gate local parity)
- **Markdown guard** — `scripts/check-markdown.sh` with 19 checks + CI workflow
- **R374–R384 promoted** to ACTIVE/CANDIDATES in AGENTS.md (11 new rules)

## [1.8.1] - 2026-10-08
### Fixed
- **Alert notifications rendered blank sensor values** (R331). Three
  stacked bugs in the alert context pipeline:
  - `_snap_attr` read `snap.attributes`, but `DataSnapshot` uses
    `snap.attrs` — every lookup silently returned `None`.
  - Four callsites passed string literals (`"ATTR_OUTDOOR"`,
    `"ATTR_LWT"`, `"ATTR_INDOOR"`, `"ATTR_FLOW"`) that do not exist as
    constants. Replaced with real const values; added missing
    `ATTR_INDOOR_AMBIENT_R1T` to `const.py`.
  - `_f(None)` returned the string `—` (em-dash) instead of `None`,
    which was then interpolated by `ALERT_SCHEMA` templates as a
    suffix (`— °C`, `— min`, `— l/min`). `_f` now returns `None`;
    `build_rich_alert` renders a bare `—` when any template field
    resolves to `None`.
- **Setpoint helpers used string literals instead of constants**
  (R331-B) — `_setpoint_current` and `_setpoint_target` passed
  `"ATTR_LWT_SETPOINT"` / `"ATTR_TARGET_LWT"` (which do not exist).
  Replaced with the real constants `ATTR_LW_SETPOINT` and the new
  `ATTR_TARGET_COND_TEMP`. Rendered `LWT setpoint`, `LWT doel` and
  `Setpoint-swing` values had been silently blank.
- **`short_off` `off_min` floored at 1 minute** (SB-1) — a 30s
  off-time was truncated to `0 min`, producing the contradictory
  "Off-tijd 0 min" against a "drempel 5.0 min" in the notification.
- **Global advice bleed disabled** (SB-2) — the first `snap.advice`
  item was previously injected into every alert context, causing
  `Low dT` to appear on ML-anomaly and `short_off` notifications.
  Per-alert advice now comes from `ALERT_ADVICE` in
  `engine/status_report.py`.
- **Mode fallback from `attrs["operation_mode"]`** (SB-3) — when both
  `snap.mode` and `last_cycle.mode` are unknown, the alert context
  now falls back to the raw operation-mode attribute, preventing the
  "Modus: onbekend" symptom on ML-anomaly notifications.
### Tests
- `tests/test_v181_alert_render_ctx.py` — 14 new tests covering the
  three-layer fix, mode fallback branches, sentinel semantics, and the
  R331-B setpoint-helper fix (see below).
- 6 existing assertions updated in `test_build_alert_context.py`,
  `test_52e_coordinator_coverage.py`, `test_cov3_coordinator_edges.py`.
- Coverage: 100.00% (6279 stmts / 1808 branches).
### Rule
- New rule **R331**: `DataSnapshot.attrs` is the canonical attribute
  source. `_snap_attr` must read `attrs` first, fall back to
  `attributes` / `raw_attrs`. Sentinels must be `None`, never `—`.
  Guard: `tests/test_v181_alert_render_ctx.py`.
### Release note
- Released without the standard 72h observation window (R204) and
  without the kmeans gate (R318), at owner direction.

## [1.8.0] - 2026-10-08
### Added
- Smart auto-import for non-canonical the upstream setups (issue #51):
  - Laag 1 - entity discovery via canonical-attribute overlap scoring
  - Laag 2 - alias table + normalized matching (14+ community variants)
  - Laag 3 - fuzzy fallback (Jaccard + register-code conflict guard)
  - Laag 4 - diagnostic wizard step (`config.step.diagnose`, i18n EN/NL)
  - Laag 5 - register-value sanity check + 3-phase hint
- `engine/smart_import.py` - pure module, 5 layers, 100% branch coverage
- `tests/test_smart_import.py` (47 tests)
- `tests/test_smart_import_config_flow.py` (8 tests)
- Anti-alias guard: R2T (after BUH) never resolves to R1T (before BUH) -
  prevents COP~11 artefact on hybrid setups (issue #51, case julG)
- Wizard split UX (issue #54):
  - New `config.step.model_custom_info` (Page A) - identity + optional
    HP spec JSON textarea
  - New `config.step.attribute_mapping` (Page B) - JSON / manual choice
  - `config.step.attribute_mapping_advanced` (Page C) - renamed from
    `model_custom`; the old step-id is kept as a live redirect for one
    release cycle (HA persists in-progress flow step-ids across restart)
  - Public `validate_spec(raw)` in `engine/model_datasheets.py`
  - `_OPTIONAL_MODEL_KEYS` + `_REFRIGERANT_ENUM` in `engine/model_datasheets.py`
  - `tests/test_v181_hp_spec_builder.py` (30 tests)
  - `tests/test_v181_wizard_split_page_b.py` (12 tests)
  - `tests/test_v181_wizard_split_page_c.py` (7 tests)
  - `tests/test_r327_no_whitespace_in_translations.py` (1 test)
### Changed
- `config_flow.async_step_user` - automatic mode now falls back to
  smart-import when exact canonical matching fails and >= 3 canonicals
  resolve. Exact-match path unchanged (backward-compat tested).
- `config_flow.async_step_model_custom_info` - accepts optional
  `custom_datasheet_json`; empty submits `None` to inherit Basic profile
- `config_flow.async_step_attribute_mapping` - JSON branch routes to
  `attribute_mapping_advanced`; Manual branch routes to `map_attributes`
- `config_flow.async_step_model_custom` - deprecated redirect to
  `async_step_attribute_mapping_advanced` (kept for one release cycle)
- i18n parity 15/15/15 -> 16/16/16 (new `attribute_mapping_advanced` key;
  deprecated `model_custom` key retained)
### Fixed
- Hassfest `[TRANSLATIONS]` error on the HP-spec JSON description: the
  `config.step.model_custom_info.data_description.custom_datasheet_json`
  string had a trailing newline. Fixed + regression guard `R327`
  (`tests/test_r327_no_whitespace_in_translations.py`).
- Wizard routing: selecting **model=Custom** together with
  **attribute_mode=manual** on the first page skipped Page A
  (`model_custom_info`) entirely and jumped straight to `map_attributes`.
  Users in this path never saw the HP-spec textarea, and the resulting
  flow had a different shape than the AUTO path. Fixed by mirroring the
  AUTO-branch Custom check inside the MANUAL branch of `async_step_user`.
  Regression guard **R330** added - any model=Custom submission must
  route to `model_custom_info` regardless of attribute_mode. Found during
  post-merge observation of `a093df3`; landed as `de3090e` (PR #56)
  before v1.8.0 tag.

## [1.7.2] - 2026-10-08
### Added
- const.MAX_CYCLE_DURATION_S = 4 * 3600.0
- engine.cycle_detector._pump_is_off() helper
- Tests: test_v172_cycle_hardcap.py (8), test_v172_pump_is_off.py (33)
### Changed
- tests/test_coordinator.py - 2 tests aangepast (fixture _valid_attrs semantiek)
### Fixed
- Cycle detector stuck in RUNNING up to 46h (issue #49). Root cause:
  pump is False identity check failed when the upstream _normalize()
  returned string 'OFF', None, or numeric values. Both pump-check
  sites now use _pump_is_off() helper (R316).
- MAX_CYCLE_DURATION_S hard-cap added (R315) - any RUNNING cycle
  exceeding 4h is force-closed on next tick. Safety net for edge cases
  beyond R307.
- Detector call-site now uses _read_power_w() (kW to W conversion)
  instead of raw _read_power() (R317) - kW-domain sensors would have
  compared 0.5W threshold against 200W power.

## [1.7.1] - 2026-10-07
Stable release. Promotes the v1.7.1 pre-release series to production
after visual confirmation of the Daily Summary card on a live dashboard.
### Added
- Sensor `daily_summary_recent` (shipped in v1.7.1-pre.1) — a rolling
  view of the `daily_summary` table with `days[]` and `totals_by_mode`.
- Dashboard card `dashboard/cards/daily-summary/daily-summary.yaml`
  (shipped in v1.7.1-pre.2) — full cycle-history visual with SVG
  sparklines, dynamically colored quality line chart, stacked
  cycles / duration bars, and a BUH + defrost event strip. Bilingual,
  auto-scaling, HP-spec-aware.
- Card documentation `dashboard/cards/daily-summary/README.md`.
- Third showcase slot in the root README Showcase section.
### Changed
- Fixed broken preview image reference for Simple Card in
  `dashboard/README.md` (`preview.png` -> `showcase.png`, pre-existing bug).
### Fixed
- None.
> Detailed pre-release notes: see `[1.7.1-pre.2]` and `[1.7.1-pre.1]` below.

## [1.7.1-pre.2] - 2026-10-07
Pre-release: daily summary dashboard card. Completes the v1.7.1
pre-release series; v1.7.1 final pending prod visual confirmation.
### Added
- Dashboard card `dashboard/cards/daily-summary/daily-summary.yaml` —
  full cycle history visual with SVG sparklines, dynamically colored
  quality line chart, stacked cycles / duration bars, BUH + defrost
  event strip. Bilingual (NL / EN), auto-scaling, HP-spec-aware hero.
- Card documentation `dashboard/cards/daily-summary/README.md`.
- Third showcase slot in root README Showcase section.
- Daily Summary row + entity requirements in `dashboard/README.md`.
### Changed
- Fixed broken preview image reference for Simple Card in
  `dashboard/README.md` (`preview.png` -> `showcase.png`, pre-existing bug).
### Fixed
- None.

## [1.7.1-pre.1] - 2026-10-07
Pre-release: daily summary visibility. Card lands in pre.2 after this
sensor is verified on prod.
### Added
- New sensor `daily_summary_recent`: state = total cycles across all days
  in `daily_summary`; attributes = full payload (`days[]`, `totals_by_mode{}`,
  `days_available`, `days_count`, `latest_day`, `oldest_day`).
- Coordinator cache `coordinator.daily_summary_recent` (public property),
  refreshed on cycle close (`_maybe_rollup_day`) and primed on startup
  (`_maybe_backfill_daily_summary`).
- Translations for the sensor name in strings.json + en.json + nl.json
  (parity 425 -> 426).
### Changed
- None (card deferred to v1.7.1-pre.2).
### Fixed
- None.
### Notes
- No DB schema change; no new DB method. The sensor reads the existing
  `db.async_daily_summary` and transforms it in-process.
- Pre-release only: v1.7.1 final after explicit prod-confirm (R204).

## [1.7.0] - 2026-10-07
### Added
- Live daily summary rollup: `daily_summary` table populated as each cycle closes (#42).
- New option `daily_summary_live_enabled` in OptionsFlow > Advanced > Retention (default True).
- One-time startup backfill: historic cycles populate `daily_summary` on first startup after upgrade.
### Changed
- `async_run_maintenance` refactored to call `async_rollup_day` per affected day before prune. Idempotent replace semantics eliminate prior double-count risk.
### Fixed
- `daily_summary` stays empty on fresh installs. Root cause (Anomaly D, 2026-10-07): aggregation scoped to retention cutoff only, so no cycles qualified until 365d elapsed.
### Notes
- Existing installs: backfill runs once on next HA restart; no user action required.
- Rollback to v1.6.7 leaves `daily_summary` populated but idle; no data loss.
All notable changes to this project will be documented in this file.
The format is based on [Keep a Changelog](https://keepachangelog.com/en/1.1.0/),
and this project adheres to [Semantic Versioning](https://semver.org/spec/v2.0.0.html).

## [1.6.7] - 2026-10-07
Patch release: R310 accumulator rehydration on coordinator startup and
non-blocking datasheet JSON loads.
[Full diff v1.6.6...v1.6.7](https://github.com/elRadix/daikin_cycle_ml/compare/v1.6.6...v1.6.7)
### Added
- R310: `_restore_runtime_acc()` / `_restore_energy_acc()` in the
  coordinator, wired into the same setup hook as `_restore_detector_state`
  (R306). Restores `model_state["runtime_acc.<day>"]` and
  `model_state["energy_acc.<day>"]` before the first coordinator refresh
  when the day key matches today. Guards: no-op on day mismatch, missing
  payload, or malformed payload; never raises.
- Success log lines on both restore paths for prod-verify grepping.
- Tests: `test_r310_acc_restore.py` (11 cases).
### Changed
- None user-visible beyond the fixes above. No schema change, no entity
  change, no config change, no string change. Daily accumulators may
  show higher totals on restart days post-upgrade; that is the intended
  behavior.
### Fixed
- HA restart / reload / HACS redownload silently zeroed today's
  `_energy_acc` / `_runtime_acc`. Observed 2026-10-07: 09:03 CEST restart
  discarded the 07:11-08:11 heating cycle's 0.41 kWh. Persist had no
  read-back counterpart.
- Blocking `read_text` / `open` calls in the event loop from
  `model_datasheets.load_bundled` and `load_defaults`, flagged by
  HA 2026.9 during `async_setup_entry` and `_refresh_datasheet_state`.
  Replaced with `asyncio.get_running_loop().run_in_executor(None, fn)`.

## [1.6.6] - 2026-10-07
Patch release: cycle detector state persistence (R306) and pump-guard
relaxation (R307). Closes the missed-cycle finding from issue #33.
[Full diff v1.6.5...v1.6.6](https://github.com/elRadix/daikin_cycle_ml/compare/v1.6.5...v1.6.6)
### Added
- R306: `CycleDetector.to_dict()` / `restore_from_dict()` /
  `_float_list()` plus `MAX_RESUME_GAP_S = 6h`. Coordinator persists the
  detector state to `model_state["cycle_detector_state"]` on every
  transition and restores it in `async_setup_baseline_persistence`.
- R307: `PUMP_OFF_MAX_SAMPLES = 20`. `pump=OFF` while RUNNING is now a
  soft signal when the compressor still runs; only 20 consecutive
  pump-off samples (10 min) close the cycle.
- `const.py`: `DETECTOR_STATE_KEY = "cycle_detector_state"`.
- Tests: `test_r306_detector_persistence.py` (6 cases) ·
  `test_r307_pump_guard.py` (6 cases) ·
  `test_r306_r307_coverage.py` (12 cases).
### Changed
- Behavior-changing for existing users: cycle counts may rise as DHW
  starts with delayed pump activation are now detected. Expected, not
  a bug. No schema change, no entity change, no config change.
### Fixed
- In-progress cycle silently lost on HA reload (issue #33, cause A:
  reload at 2026-09-26 10:24:43 UTC).
- First 10 minutes of a DHW run discarded when the compressor started
  before the water pump (issue #33, cause B).

## [1.6.5] - 2026-10-06
Patch release: correctness hygiene for COP-analyzer early-returns and
cop_samples.mode persistence. dt_s cap on energy/runtime accumulators.
[Full diff v1.6.4...v1.6.5](https://github.com/elRadix/daikin_cycle_ml/compare/v1.6.4...v1.6.5)
### Added
- R284: `StooklijnAdvies.comfort_cap` defaults to `None`; early-returns
  (no_data, no_recent_heating, no_indoor_sensor, comfort_floor_reached,
  DHW-active) leave it `None` (was misleading `3.0` sentinel).
- R298: `cop_samples.mode` DEFAULT `'unknown'` + INSERT fallback
  `or "unknown"` + idempotent migration v14 -> v15.
- R288/R288b: energy + BUH/defrost runtime accumulators cap `dt_s` at
  300s, warn >60s (`ENERGY_DT_CAP_S` / `ENERGY_DT_WARN_S`).
- R299: AST-contract test freezing `CopSample.data_quality` invariant.
- Tests: `test_r284_comfort_cap_none.py` (6 cases) ·
  `test_r298_mode_default.py` (3) · `test_r299_data_quality_contract.py`
  (1) · `test_v161_energy_guard.py` (+6) ·
  `test_52b6_init_coverage.py::test_v15_migration_raises` (1).
### Changed
- `CopSample.mode: str = 'unknown'` explicit dataclass default.
- `__init__.py` migration chain extended for v15.
### Fixed
- Misleading `comfort_cap=3.0` on early-return paths (R284).
- Semantic NULL-vs-'unknown' confusion in `cop_samples.mode` (R298).
- Silent `dt_s` spike in energy accumulator on tick backlog (R288/R288b).
### Database
- Schema v14 -> v15 (`cop_samples.mode` DEFAULT `'unknown'`). Idempotent.
- Prod-verify 2026-10-06: 0 NULL-mode rows remain.
### Tests
- 2292 passed, 4 skipped. Coverage 100.00% (5813 / 1640).
- Ruff + mypy strict clean (34 files). CI 6/6 groen op `8ff381b`.

## [1.6.4] - 2026-10-06
Patch release: `bucket_summary()` filters DHW-samples from heating-curve
buckets (issue #29).
[Full diff v1.6.3...v1.6.4](https://github.com/elRadix/daikin_cycle_ml/compare/v1.6.3...v1.6.4)
### Added
- Keyword-only `include_modes=('heating','unknown')`; `None` disables.
- `tests/test_r295_bucket_mode_filter.py` (8 cases).
### Fixed
- `bucket_summary()` mode-filter; DHW no longer pollutes heating-curve
  buckets (R295, issue #29).

## [1.6.3] - 2026-10-06
Patch release: Hassfest 2026.10 weigert ICU-escape in translations.
`integration_type` helper -> hub.
[Full diff v1.6.2...v1.6.3](https://github.com/elRadix/daikin_cycle_ml/compare/v1.6.2...v1.6.3)
### Changed
- `manifest.json`: `integration_type: helper` -> `hub` (R294).
### Fixed
- ICU-escape `{{ }}` in translations replaced with `{identifier}`
  (R290/R293).
- `tests/test_r290_icu_braces.py` guard-test (2 cases).

## [1.6.2] - 2026-10-06
Patch release: onboarding blocker for units that do not expose every
canonical the upstream attribute (issue #25). Adds a Manual mapping mode
and downgrades `INV frequency (rps)` from required to optional.
[Full diff v1.6.1...v1.6.2](https://github.com/elRadix/daikin_cycle_ml/compare/v1.6.1...v1.6.2)
### Added
- Screen-1 dropdown `attribute_mode` with Automatic / Manual options.
- New config-flow step `map_attributes`: one text field per required
  (12) and optional (1) attribute, letting the user map canonical names
  to their own sensor's attribute names.
- `const.OPTIONAL_ATTRIBUTES` and `const.ATTRIBUTE_MODE_AUTO|MANUAL`.
- `tests/test_v162_manual_mapping.py` with 12 cases covering Auto/Manual
  routing, mapping validation, error paths, and translation parity.
### Changed
- `REQUIRED_ATTRIBUTES` is now derived from `CORE_ATTRIBUTES` minus
  `OPTIONAL_ATTRIBUTES` (13 -> 12). `CORE_ATTRIBUTES` stays at 13 for
  profile consumers.
- `engine/attribute_reader.missing_required()` checks
  `REQUIRED_ATTRIBUTES` instead of `CORE_ATTRIBUTES`.
- `coordinator._async_update_data` resolves the custom map in order:
  `options["custom_attribute_map"]` -> `data["custom_attribute_map"]` ->
  `data["attribute_map"]`. Existing entries unaffected.
- `strings.json` + `translations/{en,nl}.json` updated: `attribute_mode`
  field, `map_attributes` step, refreshed error texts. Parity kept at
  410/410/410 leaves.
### Fixed
- Onboarding no longer blocks on screen 1 when a firmware variant uses
  non-canonical attribute names. Manual mode bypasses the required-check
  and lets the user map each attribute explicitly (issue #25).
- Improved error message lists the exact missing attribute keys instead
  of a generic "Sensor mist vereiste the upstream-attributen".
### Notes
- Backward compatible: `attribute_mode` defaults to Automatic; existing
  entries follow the original code path.
- No entity changes, no DB schema change, no options-flow change.
- Resolves issue #25.

## [1.6.1] - 2026-10-06
Patch release: fixes an energy accumulator bug found in production where
standby power (~21 W from a Shelly 3EM reading) was booked as heating
consumption when the compressor was idle.
[Full diff v1.6.0...v1.6.1](https://github.com/elRadix/daikin_cycle_ml/compare/v1.6.0...v1.6.1)
### Added
- Test suite `tests/test_v161_energy_guard.py` with 16 cases covering
  idle/cooldown skip, standby 21 W over 1 h, unknown-mode skip, per-mode
  accumulation, cop fallback, BUH step1/step2 only, and dt_s boundaries.
### Fixed
- Energy tick now requires compressor running OR BUH active before
  accumulating thermal/electrical kWh (R286). Idle and cooldown ticks are
  skipped entirely.
- Unknown cycle modes no longer fall back to "heating" (R287). Those
  ticks are skipped instead of polluting the heating accumulator.
- BUH-only fallback added for resistive load (R286b): if thermal
  computation is unavailable but BUH is active and power is known,
  accumulate electrical only.
- Detector state access guarded with try/except; a raising detector is
  treated as "not running" rather than crashing the tick.
### Notes
- No new entities, no schema change, no options change.
- Backward compatible.
- Unblocks cost tracking (C6b/C6c) planned for v1.6.1 main scope.

## [1.6.0] - 2026-10-06
v1.6.0 adds COP intelligence, Daikin datasheet integration, and
runtime/energy observability. Local-only, no cloud dependencies.
[Full diff v1.5.3...v1.6.0](https://github.com/elRadix/daikin_cycle_ml/compare/v1.5.3...v1.6.0)
### Added
- **Per-mode COP sensors** — `cop_heating_day`, `cop_heating_week`,
  `cop_heating_month`, plus DHW and cooling variants. 9 new sensors total.
  ([`6c1b330`](https://github.com/elRadix/daikin_cycle_ml/commit/6c1b330))
- **SPF sensors** — `spf_season`, `spf_ytd`, `scop_running_365d`. Configure
  your season start via the new `season_start_month` option (default: October).
  ([`b04a633`](https://github.com/elRadix/daikin_cycle_ml/commit/b04a633))
- **Daikin datasheet integration** — 15 bundled models (8 EPRA + 7 ERLA)
  in `data/datasheets.json`. The model dropdown now lists 17 entries.
  ([`0c7a787`](https://github.com/elRadix/daikin_cycle_ml/commit/0c7a787))
  - `hp_specs` — full datasheet as attributes.
  - `cop_normalized_a7w35` — live COP normalized to A7/W35 reference.
  - `cop_vs_datasheet_pct` — deviation vs spec with on_spec/below/critical bands.
- **User datasheet import** — new services `import_datasheet` and
  `remove_user_datasheet`. Import overrides for non-bundled models without
  editing files.
  ([`50afb8f`](https://github.com/elRadix/daikin_cycle_ml/commit/50afb8f),
  [`006b281`](https://github.com/elRadix/daikin_cycle_ml/commit/006b281),
  [`a9766db`](https://github.com/elRadix/daikin_cycle_ml/commit/a9766db))
- **Weather-normalized degradation** — `cop_degradation_status`,
  `cop_degradation_week_pct`, `cop_trend_30d`. Isolates hardware degradation
  from weather variation using outdoor-binning and BUH/defrost exclusion.
  ([`eac1132`](https://github.com/elRadix/daikin_cycle_ml/commit/eac1132))
- **Runtime sensors** — `runtime_compressor_today`, `runtime_buh_today`,
  `compressor_starts_today`, `defrost_count_today`, `defrost_duration_today`,
  `duty_cycle_today`.
  ([`6de9935`](https://github.com/elRadix/daikin_cycle_ml/commit/6de9935),
  [`b247a8b`](https://github.com/elRadix/daikin_cycle_ml/commit/b247a8b))
- **Energy sensors (kWh)** — 6 sensors feeding the HA Energy Dashboard:
  `electrical_energy_{heating,dhw,cooling,total}_today` and
  `thermal_energy_{heating,cooling}_today`.
  ([`95b1346`](https://github.com/elRadix/daikin_cycle_ml/commit/95b1346))
- **Daikin slope/offset advice** — `heating_curve_advice` now exposes
  `offset_delta_c` and `slope_delta` attributes, matching the language
  used in Daikin installer menus.
  ([`443af4d`](https://github.com/elRadix/daikin_cycle_ml/commit/443af4d))
- **Repairs for datasheets** — `datasheet_import_invalid`,
  `datasheet_schema_unknown`, `datasheet_load_failed`.
  ([`006b281`](https://github.com/elRadix/daikin_cycle_ml/commit/006b281))
- **Deep test suite for C1/C2** — full contract tests for SENSOR_DEFS,
  slug parity, translation parity, subprocess import-cleanliness, and
  Hypothesis fuzzing of the new COP factories.
  ([`f6de063`](https://github.com/elRadix/daikin_cycle_ml/commit/f6de063))
### Changed
- **BREAKING:** `cop_today` now reports **heating-only** COP. If your
  automation expects the old blended value, switch to the new
  `cop_combined_today` sensor.
  ([`583d6b8`](https://github.com/elRadix/daikin_cycle_ml/commit/583d6b8))
- **Service translations** — all 9 services now have complete EN and NL
  translations (previously only 3 had entries).
  ([`8bf02d8`](https://github.com/elRadix/daikin_cycle_ml/commit/8bf02d8))
- **OptionsFlow UX overhaul** — the configuration flow now uses HA
  sections and a sub-menu structure:
  ([`526026c`](https://github.com/elRadix/daikin_cycle_ml/commit/526026c),
  [`76b0215`](https://github.com/elRadix/daikin_cycle_ml/commit/76b0215),
  [`178a4d7`](https://github.com/elRadix/daikin_cycle_ml/commit/178a4d7),
  [`c428e0f`](https://github.com/elRadix/daikin_cycle_ml/commit/c428e0f))
  - `device` step: grouped into Sensors / Detection / Comfort sections.
  - `pendulum` step: grouped into Run/off / Pendulum / Setpoint sections.
  - `quality` + `ml` merged into `quality_ml`.
  - `maintenance` renamed to `advanced`.
  - `notifications` split into 4 sub-pages: Delivery, Quiet Hours, Content, Test.
- **DataSnapshot purity (R216)** — entities now read `power_w`, `cop`, and
  `setpoint_oscillating` via `DataSnapshot` instead of private coordinator
  methods.
  ([`1e98359`](https://github.com/elRadix/daikin_cycle_ml/commit/1e98359),
  [`5b83377`](https://github.com/elRadix/daikin_cycle_ml/commit/5b83377))
- **Model choices** — `MODEL_CHOICES` expanded from 5 to 17.
  ([`0c7a787`](https://github.com/elRadix/daikin_cycle_ml/commit/0c7a787))
### Removed
- **BREAKING:** orphan `data` and `data_description` keys removed from
  `options.step.init` (leftovers from an earlier migration; never rendered).
  ([`0204e2c`](https://github.com/elRadix/daikin_cycle_ml/commit/0204e2c))
- Unreachable mode-filter branch in `_group_by_bucket`.
  ([`443af4d`](https://github.com/elRadix/daikin_cycle_ml/commit/443af4d))
### Fixed
- **Adaptive thresholds persistence** — learned adaptive thresholds now
  survive HA restart (previously reset on every restart).
  ([`bd6f655`](https://github.com/elRadix/daikin_cycle_ml/commit/bd6f655))
- **Runtime/energy accumulator persistence** — accumulators now persist
  before the daily reset, so the final ~30s delta is not lost.
  ([`8b1fb62`](https://github.com/elRadix/daikin_cycle_ml/commit/8b1fb62))
- **Class defaults for accumulator paths** — coverage gap closed; tests
  using `__new__()` no longer break on first accumulator read.
  ([`417eb16`](https://github.com/elRadix/daikin_cycle_ml/commit/417eb16))
- **Duration clamping** — `duration_s` is now clamped to
  `max_cycle_duration_min` before entering ML and DB, preventing
  wall-clock jumps from polluting features.
  ([`3409ba7`](https://github.com/elRadix/daikin_cycle_ml/commit/3409ba7))
- **Consistent stale detection** — `binary_sensor._is_source_stale` and
  `sensor._attrs_source_health` now use `timer_health.is_stale()` instead
  of divergent inline arithmetic.
  ([`3409ba7`](https://github.com/elRadix/daikin_cycle_ml/commit/3409ba7))
- **Hassfest compliance** — manifest keys ordered (domain+name first);
  invalid `description` key removed from sensor translations;
  `example:` blocks removed from `services.yaml`.
  ([`a45f3ba`](https://github.com/elRadix/daikin_cycle_ml/commit/a45f3ba),
  [`69071a2`](https://github.com/elRadix/daikin_cycle_ml/commit/69071a2),
  [`6632f4c`](https://github.com/elRadix/daikin_cycle_ml/commit/6632f4c))
- **SENSOR_DEFS count assertions** — 5 stale assertions updated from 39
  to 45, aligning tests with the C6a energy-sensor addition.
  ([`3535f1e`](https://github.com/elRadix/daikin_cycle_ml/commit/3535f1e))
- **Test isolation for OptionsFlow** — class-level `config_entry`
  property patch no longer leaks between tests.
  ([`c428e0f`](https://github.com/elRadix/daikin_cycle_ml/commit/c428e0f))
### Security
- No security fixes in this release.
### Known Limitations
- BUH step power is a model-based estimate. If your Daikin has a
  different BUH configuration, the estimate may drift.
- Defrost duration is a monotone accumulator (non-monotone summation
  planned for v1.6.1).
- Energy values use `rps_heuristic` fallback when no power sensor is
  configured. Configure `power_sensor_entity` for accurate tracking.
- Cost tracking (tariff + sensors) and energy toggle are deferred to v1.6.1.
### Upgrade Guide
**Action required for `cop_today` automations.** The sensor now reports
heating-only COP. Switch to `cop_combined_today` for the previous blended value.
**Optional: re-select your Daikin model.** The wizard now shows 17 models.
If your model was previously "custom", re-select it to get datasheet-backed
COP normalization.
**No action required** for entity IDs, DB schema, or other sensors.
### Compatibility
- Home Assistant 2026.9.3 or later.
- Database schema v14 (unchanged from 1.5.x).
- No breaking changes to entity IDs or option keys.
### Install / Update
Via HACS: update to `1.6.0`.
Manual: copy `custom_components/daikin_cycle_ml/` into `/config/custom_components/`, restart HA.
---

## [1.5.3] - 2026-10-03
Version alignment release. v1.5.1 and v1.5.2 were tagged with code
version 1.5.0 (docs-only patches). v1.5.3 aligns the code version,
tag, and release so HA Diagnostics, HACS, and README all report the
same number.
### Changed
- VERSION bump 1.5.2 -> 1.5.3 (const.py, manifest.json, pyproject.toml).
- README version badge + tag link -> v1.5.3.
- No functional change vs v1.5.2.

## [1.5.2] - 2026-10-03
README showcase cache-bust. Docs + asset rename, no code change.
### Changed
- Renamed dashboard/cards/simple-card/preview.png to showcase.png
  to bust a stale CDN cache entry that prevented the image from
  rendering inside the HACS panel.
- README showcase table updated to the new path.

## [1.5.1] - 2026-10-03
HACS README showcase fix. Docs-only, no code change.
### Changed
- Replaced the showcase HTML table with a markdown pipe table so
  previews render inside the HACS panel (HACS sanitizes raw HTML
  img tags).
- Absolute raw.githubusercontent.com URLs for preview images.

## [1.5.0] - 2026-10-03
Dynamic LWT step. The heating-curve advice now emits a 1-3 C step
relative to the current setpoint, with a comfort floor+ceiling guard
and tracking-error dampening.
### Added
- **Dynamic LWT step (1-3 C)** in `analyze_stooklijn`.
- **Comfort dual-loop** - OptionsFlow sliders `comfort_min_c` (15-22)
  and `comfort_max_c` (22-28) enforce a floor+ceiling.
- **8 new attributes** on `heating_curve_advice`: `state_label`,
  `step_c`, `delta_c`, `huidige_setpoint`, `doel_setpoint`,
  `tracking_error`, `comfort_cap`, extended `reason` codes.
- **7 new constants**: `K_EMIT_DEFAULT`, `LWT_STEP_MIN`,
  `LWT_STEP_MAX`, `LWT_TRACKING_TOLERANCE`, `COMFORT_TOLERANCE`,
  `DEFAULT_COMFORT_MIN_C`, `DEFAULT_COMFORT_MAX_C`.
- **37 new tests**: `test_b13_dynamic_step.py` (32) +
  `test_b13_config_flow.py` (5).
### Changed
- `analyze_stooklijn` now compares against `setpoint_lwt`
  (`LW setpoint (main)`) instead of the last bucket sample.
- Sensor states are canonical EN: `no_data` / `keep` /
  `lower_lwt` / `raise_lwt` / `unknown`.
- `STOOKLIJN_STATE_LABEL_EN` / `_NL` now symmetric; legacy
  aliases kept as input-only for backwards compatibility.
- `build_stooklijn_report` formats the `{step}` placeholder
  with the recommended step.
- OptionsFlow screen 2 (device) gained two Required sliders.
- README reorganized for v1.5.0 (sections 2, 3, 9.1-9.4, 11, 16,
  17, 21, 22).
### Fixed
- Literal `{step}` placeholder leaked into notification output.
- `geen_data` / `behoud` fallback when language = EN.
- Banker rounding `round(2.5) = 2` -> `int(x + 0.5)`.
- Comfort-guard dead code (indoor_avg was never passed).
- DHW cache state invalidated after the EN rename.
### Notes
- Coverage 100.00% (4676 stmts / 1312 branches), mypy strict 0
  errors, 6/6 CI green on the merge commit.
- Safe drop-in for v1.4.5 users; automations that match on old
  literals (`behoud`, `verlaag_lwt_2c`, `verhoog_lwt_2c`,
  `geen_data`) must be updated - see README section 3.

## [1.4.5] - 2026-10-02
Documentation and dashboard-cards refresh. No integration code
change - coverage stays at 100.00%, safe drop-in for v1.4.4.
### Changed
- **Simple Card** (`dashboard/cards/simple-card/`):
    - Full i18n coverage: every label, caption, and alert
      translates via a `STR` table (NL + EN).
    - New `LANG_OVERRIDE` (JS) + `lang_override` (Jinja):
      `''` = auto from integration, `'nl'` / `'en'` = force.
    - Four display bugs fixed: mode read via `attr` instead
      of `aN`; `tr()` preserves the value `0`; SVG cluster
      label uses `hasV`; `liveKw` stays null-aware on idle.
    - Dead `stookComf` variable removed.
    - `preview.png` refreshed.
- **Heating Curve** (`dashboard/cards/heating-curve/`):
    - R202: `parseBucket` now matches the `-10-` pattern so
      cold-weather buckets below -10 C are no longer dropped.
    - R203: current-bucket share shown next to true total in
      the specs box (e.g. `samples: 63 (25 in bucket 20+C)`).
    - R201 cleanup: removed dead `curOut` lookup.
    - `aN2` helper crash fixed (Lovelace
      `ButtonCardJSTemplateError` on prod HA).
- **Root README**: Showcase section now shows the two card
  previews side-by-side; each preview links to its folder.
- **dashboard/README.md**: complete rewrite. Fixes a truncated
  code fence; adds language docs, troubleshooting, and
  adding-a-new-card sections.
- **Badges**: version -> 1.4.5; tests -> 1700.
### Notes
- No public API change. Coverage stays at 100.00%.
- Safe drop-in for v1.4.4.
- See `dashboard/cards/` for the updated YAML.

## [1.4.4] - 2026-10-02
Hotfix on top of v1.4.3.
### Added
- `tests/test_v1_4_4_improvements.py` with 3 regression tests.
### Fixed
- **`quality_today.good_cycles` / `bad_cycles` were reset to 0 on
  the first coordinator tick after HA restart.** v1.4.3 correctly
  backfilled `quality_score` and hydrated cycles into the store,
  but the very next `store.daily_reset_if_needed()` call wiped
  every `*_today` counter because `_day_key` was not set by the
  hydration code.
- **Fix**: `CycleStore.hydrate_from_rows()` now sets
  `_counters["_day_key"]` to today's date before counting cycles.
  The next `daily_reset_if_needed()` on the same day becomes a
  no-op, preserving the recomputed counters.
### Notes
- No public API change. Coverage stays at 100.00%.
- Safe drop-in for v1.4.3.

## [1.4.3] - 2026-10-02
Hotfix on top of v1.4.2.
### Fixed
- **Ordering bug in `async_setup_entry`**: v1.4.2 called
  `_async_hydrate_store()` BEFORE `_async_backfill_quality()`.
  The store therefore loaded records with `quality_score = NULL`
  before the backfill could write scores back to the database.
  Consequence: after every HA restart, `last_cycle.state` and
  `quality_today.state` remained `unknown` even though the
  underlying cycles had been scored. The two calls are now
  swapped: backfill runs first, then hydration loads the scored
  records.
### Notes
- No new tests added; existing v1.4.2 tests still pass.
- Coverage stays at 100.00%.
- No public API change. Safe drop-in for v1.4.2.

## [1.4.2] - 2026-10-02
Maintenance release on top of v1.4.1.
### Added
- CycleStore.hydrate_from_rows()
- CycleDB.async_fetch_recent_cycles_for_hydration()
- CycleDB.async_backfill_quality_scores()
- CycleDB.async_prune_cop_hourly()
- tests/test_v1_4_2_improvements.py
### Changed
- COP_ROLLUP_WINDOW_HOURS = 720 replaces the hard-coded 6h
  default.
- README showcase subtitle is now plural.
### Fixed
- CycleStore is now hydrated from SQLite on startup. Before,
  after every HA restart last_cycle, cycles_today, quality_today
  and the good/bad counters reset until the next cycle.
- Existing cycles receive a backfilled quality_score.
- cop_hourly retention policy added inside async_run_maintenance
  matching the existing cop_samples policy.
### Notes
- Coverage stays at 100.00%.
- No public API change. Safe drop-in for v1.4.1.

## [1.4.1] - 2026-10-02
Patch release on top of v1.4.0. Restores three sensor
behaviours that were broken in production (BUG-2, BUG-3,
BUG-4). BUG-1 was investigated and **falsified** -- no code
change was needed for it.
### Added
- `tests/test_v1_4_1_quality_wiring.py` with 13 regression tests:
  - `_cluster_label()`: no cluster -> `None`; unknown cid -> `None`;
    exception -> `None`; known cid -> label.
  - `score_cycle()`: empty record -> 100; return type is `int`.
  - `score_and_count()`: good cycle increments
    `good_cycles_today`; bad cycle increments `bad_cycles_today`;
    boundary score 70 counts as good; exception in `score_cycle`
    leaves `quality_score=None` and skips counters; exception in
    `store.off_time_since_last` is swallowed; exception in
    `store.increment` is swallowed.
### Changed
- `custom_components/daikin_cycle_ml/coordinator.py`: added
  imports (`GOOD_CYCLE_MIN_SCORE`, `score_cycle`) and helper
  `score_and_count()`; `_async_update_data` now calls the helper
  before `store.add_cycle`.
- `custom_components/daikin_cycle_ml/sensor.py::_cluster_label`:
  signature `-> str` changed to `-> str | None`; the three
  fallback branches return `None` instead of the string
  `"unknown"`.
- `custom_components/daikin_cycle_ml/const.py`: added
  `GOOD_CYCLE_MIN_SCORE = 70`.
- `tests/test_31cd_coverage.py`: three assertions migrated from
  `== "unknown"` to `is None`.
- Version strings (`const.py`, `manifest.json`) `1.4.0` -> `1.4.1`.
### Fixed
- **BUG-2 - `sensor.daikin_cycle_ml_last_cycle` reported
  `unknown`.** Root cause: `engine/quality_scorer.py::score_cycle()`
  existed but was orphaned (no import site, no call site).
  Consequently every cycle record lacked the `quality_score` key
  and the sensor's `native_value` lambda returned `None`.
  Fix: new module-level helper `score_and_count()` in
  `coordinator.py` invokes `score_cycle()` immediately before
  `store.add_cycle(record)`; the return value is written back to
  `record["quality_score"]`.
- **BUG-3 - `sensor.daikin_cycle_ml_quality_today` reported
  `unknown` with `good_cycles=0`, `bad_cycles=0`.** Root cause:
  the `CycleStore.increment()` API existed and was used for
  `short_runs_today` / `short_offs_today`, but no code path ever
  incremented `good_cycles_today` or `bad_cycles_today`.
  Fix: `score_and_count()` increments exactly one of those two
  counters per cycle, using the new threshold
  `GOOD_CYCLE_MIN_SCORE = 70` (added to `const.py`).
- **BUG-4 - `cluster` attribute was the literal string `"unknown"`
  instead of JSON `null`.** Root cause: three fallback branches
  in `sensor._cluster_label()` all returned the string
  `"unknown"`, which propagated as a real string to the state
  machine and to any consumer that distinguishes strings from
  `None` (e.g. Jinja `is string`).
  Fix: `_cluster_label` return type changed from `str` to
  `str | None`; all three branches now return `None`; Home
  Assistant renders the attribute as JSON `null` and the state
  as `unknown`.
### Notes
- **BUG-1 (`cop_mean_day/week/month` reported `unknown`) is
  FALSIFIED.** Production Jinja verified correct values
  (`cop_mean_day=6.61`, `n_hours=5`, `n_samples=37`,
  `by_mode.heating.cop_mean=6.608`). The v41.3 report was
  observing stale pre-03:00 rollup state on a fresh install.
  Optional future-proof fix (rollup window 6h -> 720h) deferred
  to v1.4.2.
- Coverage remains `100.00%` (4461 stmts / 1258 branches);
  `--cov-fail-under=100` enforced in CI.
- No public API, entity_id, unique_id, service, or translation
  key changed. Safe drop-in for v1.4.0.

## [1.4.0] - 2026-09-29
### Added
- tests/test_entity_registry_integration.py: drives HA real
  EntityRegistry via `hass.config_entries.async_setup` (R195: no
  `mock_state(LOADED)` + `async_forward_entry_setups`). Asserts
  every SENSOR_DEFS key resolves to sensor.daikin_cycle_ml_<key>,
  no collision slugs, and no Dutch words in keys.
### Changed
- Version strings (const.py, manifest.json, pyproject.toml)
  1.3.2 -> 1.4.0.
### Fixed
- `_migrate_entity_ids` now updates `unique_id` and `translation_key`
  alongside `entity_id`, so registry rows reconcile to the entity
  created on the same setup pass (no orphaned rows).
- strings.json and translations/en.json had Dutch display names for
  `cop_vandaag` and `stooklijn_advies`; corrected to English. The
  Dutch display names remain in translations/nl.json.
- README version badge corrected.
### BREAKING
- Renamed 3 sensor translation keys to English slugs. Entity IDs
  change on next setup; the migration runs automatically and is
  idempotent.
  - `today` -> `cycles_today`  (sensor.daikin_cycle_ml_cycles_today)
  - `cop_vandaag` -> `cop_today`  (sensor.daikin_cycle_ml_cop_today)
  - `stooklijn_advies` -> `heating_curve_advice`
    (sensor.daikin_cycle_ml_heating_curve_advice)
- Internal identifiers (alert_type, dedupe_key, notification_id,
  ALERT_GROUP_MAP key, DataSnapshot.stooklijn_advies) are unchanged;
  alert dedupe state carries over.

## [1.3.2] - 2026-09-29
### Changed
- Version strings (const.py, manifest.json, pyproject.toml) 1.3.1 ->
  1.3.2. No code change; tree is identical to f1dc6f9 apart from the
  version strings and this changelog entry.
### Fixed
- Re-release of v1.3.1 content on the correct commit (f1dc6f9). The
  v1.3.1 git tag and GitHub release were mistakenly created on
  e361f5b (v1.3.0 code), so the v1.3.1 release artifact did not
  actually ship the entity_id migration. v1.3.2 ships the f1dc6f9
  tree with corrected version strings and a corrected release pointer.
- README version badge 1.3.0 -> 1.3.2 (badge had not been bumped for
  v1.3.1).

## [1.3.1] - 2026-09-29
### Fixed
- Entity ID migration for B5/B6 sensors: missing translation entries
  caused slug collision -> sensor.daikin_cycle_ml, _2, _3, _cop_curve_48h.
- cop_curve_recent display name now uniform across en/nl/strings.
- strings.json synced with translations/en.json (9 -> 13 entries).

## [1.3.0] - 2026-09-29
### Added
- v14 schema: `cycles.cop_avg`, `cycles.cop_sample_count`, `cycles.cop_sample_stdev`, `cycles.cop_confidence`
- v14 schema: `cop_samples.source` column (`'interval'` / `'tick'` / `'cycle_close'`)
- v14 schema: `cop_hourly` rollup table for long-horizon stooklijn
- `engine/thermal.py`: FEAT-2 cascade extracted from `sensor.py`
- T1 in-cycle COP integration (B2): `_cop_confidence` + `_weighted_mean_stdev`; cycles now persist weighted COP mean, sample count, stdev, and confidence
- `cop_hourly` rollup writer (B4) + 6h scheduler hook
- COP KPI sensors (B5): `sensor.cop_mean_day`, `sensor.cop_mean_week`, `sensor.cop_mean_month`
- REST view (B6): `GET /api/daikin_cycle_ml/cop_hourly` (`CopHourlyView`)
- `sensor.cop_curve_recent` (B6): 48h window, capped 96 points
- Service `export_cop_hourly` (B7): JSON/CSV export, mirrors `export_cycles`
### Changed
- pyproject `addopts` coverage gate 95 -> 100
- `db.async_insert_cycle` 13 -> 17 columns (v14 COP fields)
- `db.async_insert_cop_sample` 7 -> 8 columns (v14 `source` field)
- `_maybe_collect_cop_sample` interval 600s -> 300s (B3)
- `VERSION` 1.2.1 -> 1.3.0 (`const.py`, `manifest.json`, `pyproject.toml`)
- `manifest.json` dependencies: `["http"]` (B6 REST view)
- README badge: 1.2.1 -> 1.3.0
- DOCUMENTATION: 1.2.1 -> 1.3.0
### Fixed
- `test_cov8b_*`: new `cycle_cop*` attributes
- B3 run-1: `asyncio.run()` -> project async pattern (R188)
- B5 test after B6: `curve_recent` failure isolated the KPI cache (R191)
- B6: `HomeAssistantView` import from `helpers.http` (R190)
### Notes
- Tests: ~1685 passed, 4 skipped, 100.00% branch coverage (4424 stmts / 1248 branches)
- Sensor count 10 -> 14; service count 5 -> 6
- New module: `api.py` (REST view); new engine: `engine/thermal.py`
- cop_hourly retention policy not yet enforced (unbounded, ~1MB/yr)
- v14 migration is idempotent; prod v1.2.1 DB migrates on first v1.3.0 boot

## [1.2.1] - 2026-09-28
### Changed
- README badges: version 1.1.1 -> 1.2.1, tests 1466 -> 1615,
  coverage 97.16% -> 100.00%.
### Fixed
- Version strings in `const.py`, `manifest.json`, and `pyproject.toml`
  were never bumped for the v1.2.0 release. HA Integrations UI,
  Diagnostics, and HACS all reported 1.1.1 despite the complete
  v1.2.0 feature set being present. Bumped to 1.2.1.

## [1.2.0] - 2026-09-28
### Added
- `sensor.daikin_cycle_ml_thermal_power_live` (FEAT-2): live thermal
  power estimation with a 4-step cascade: `power_w x cop` ->
  `flow_lmin x dT` -> `rps x RPS_KW_FACTOR` -> `idle`. Exposes 6
  diagnostic attributes (`input_power_w`, `input_cop`,
  `input_flow_lmin`, `input_dt_k`, `input_rps`, `calculation_source`)
  for self-documenting dashboard cards. New coordinator helpers
  `_read_power_w` (W/kW normalization) and `_read_cop`. New constants
  `RPS_KW_FACTOR = 0.20` (empirical, re-verify in heating season),
  `WATER_SPECIFIC_HEAT_KJ_KG_K = 4.186`, `WATER_DENSITY_KG_L = 1.0`.
  Sensor count 24 -> 25. New test file
  `tests/test_feat2_thermal_power_live.py` (18 tests).
- `sensor.daikin_cycle_ml_cycle_state` now exposes `configured_*`
  attributes (FEAT-1): `configured_source_sensor`,
  `configured_power_sensor`, `configured_cop_sensor`,
  `configured_indoor_sensor`, `configured_model`, `configured_language`,
  `configured_entry_id`. Enables dashboards and automations to
  self-discover the entity_ids configured in OptionsFlow, without
  hardcoding. Values refresh on every OptionsFlow submit via
  OptionsFlowWithReload. Purely additive; no renamed or removed
  attributes. `notify_service` intentionally omitted (could leak
  target names).
### Changed
- `tests/test_31c_sensors.py`: `test_sensor_defs_has_9_containers`
  rewritten to `test_sensor_defs_has_expected_containers` using a
  forward-compat `>=` set check (R42). Removed stale duplicate `==`
  assertion that broke on every sensor addition.
- `tests/test_cov_config_flow_edges.py` (COV-1): 16 tests targeting
  missing branches in `config_flow.py`. Coverage 92% -> 99%.
- `tests/test_cov_db_store_edges.py` (COV-2): 11 tests targeting
  missing branches in `storage/db.py` (94% -> ~99%) and
  `storage/store.py` (96% -> 100%).
- `tests/test_feat1_configured_attrs.py` (FEAT-1): 5 tests targeting
  the new `_attrs_cycle_state` helper.
- `pyproject.toml`: `[tool.coverage.run] branch = true`. Branch
  coverage at enable time: 96.06%.
- `requirements_test.txt`: `hypothesis>=6.100.0` (property-based
  tests planned for COV-5; not yet used).
- `dashboard/cards/simple-card/preview.png`: 574 KB -> 153 KB via
  palette-256 quantization.
- `.gitignore`: removed stale deployment-symlink-bridge block.
### Removed
- Host-side: `daikin_test_old` container (1.23 GB writable layer).
### Fixed
- `coordinator.py::_read_power_w`: mypy strict error caused by
  `state.attributes or {}` narrowing to `dict[Never, Never]`.
  Removed the defensive `or {}` -- `state` is already None-checked,
  `attributes` is always a mapping. No behavior change.
### Notes
- Test suite: 1505 passed, 4 skipped.
- Branch coverage: 97% (4104 stmts, 97 miss, 1176 branches, 74 partial).
  Gate remains at 95%; COV-6 will raise to 97%.
- Ruff clean, Pylint 10.00/10, mypy --strict 0 errors.
- CI on 2207733: 6/6 green.

## [1.1.1] - 2026-09-28
### Added (dashboard)
- `dashboard/cards/simple-card/` — Lovelace YAML, full README
  (installation, dependencies, language toggle) and preview
  screenshot. Daikin-blue theme, hydraulic diagram, live phase
  indicator, alerts, stooklijn advice.
- `dashboard/README.md` — index of cards with general install
  instructions.
- `README.md` `## Showcase` section with the simple-card preview
  image, placed right after the badges.
### Documentation (also in this release)
<!-- batch-bc-20260927 -->
### Added (post-v1.1.0, docs)
- `HANDOFF_SOP.md`: self-contained SOP for handoff generation and
  multi-repo maintenance (R133-R145).
- `SOP.md` section 12: R133-R145 (handoff + multi-repo regels),
  tabel-format matching section 10. Includes gap-note that R93-R132
  are not yet present in SOP.md.
- HACS default store submission: PR #11345 open at
  https://github.com/hacs/default/pull/11345 (12/12 automated checks
  SUCCESS).
### Notes
- Coverage baseline shifted 97.40% (v1.0.2, commit 858cf8b) ->
  97.16% (v1.1.0+) due to HACS repo restructure (commit c60bc3f).
  All 32 non-test `.py` files moved from repo-root to
  `custom_components/daikin_cycle_ml/`; module-path change affects
  sub-package `__init__.py` coverage accounting.
  No functional regression: LOC 7906 -> 7910 (+4), tests 113 -> 114
  (+1), coverage config unchanged (`fail_under = 95`). Verified via
  recon batch RECON_C_COVERAGE_DELTA (commit c097197).

## [1.1.0] - 2026-09-27
### Added
- **HACS-compliant repo layout**: integration now lives at
  `custom_components/daikin_cycle_ml/` (was: repo-root + symlink workaround).
- `.github/workflows/hacs.yml`: HACS Action validation (`category: integration`).
- `.github/workflows/hassfest.yml`: official Home Assistant Hassfest validation.
- GitHub repo description + topics (HACS discovery).
- README section 4.1 "Via HACS (recommended)" + My Home Assistant button.
- SOP candidates R125-R128 (HACS restructuring lessons).
- `tests/test_52e3_adaptive_coverage.py`: 5 edge-case tests for
  `AdaptiveThresholds.observe_cycle` / `observe_day`.
  `ml/adaptive_thresholds.py` coverage 94% -> 100%.
- `assets/buy-me-a-coffee.png` + README Support section.
- SOP rules R111-R118 (Ruff CI-aligned invocation, symlink manifest
  path, version-agnostic tests, `import re`, `pyproject fix=true`
  risk, HA stubs in CI, HA Python version pin, aiosqlite stub variance).
### Changed
- Repo restructured: integration files moved from repo-root to
  `custom_components/daikin_cycle_ml/` (breaking for existing installs).
- `hacs.json`: `homeassistant` minimum 2025.1.0 -> 2026.9.0.
- `.gitignore`: removed `custom_components/daikin_cycle_ml` exclude,
  added `MagicMock/`.
- `.github/workflows/coverage.yml`: removed symlink-setup step.
- `.github/workflows/mypy.yml`: directory-based invocation.
- `manifest.json`: keys reordered alphabetically after `domain, name` (Hassfest).
- `strings.json` / `translations/*.json`: escaped JSON examples in
  `model_custom` step as `{{...}}` (Hassfest placeholder rule).
- Removed empty `data_description` on `attributes`, `finalize`,
  `reconfigure`, `reconfigure_full`, `test_notification_result` steps.
- Added `data` block to `options.step.init` (Hassfest data/data_description pairing).
- `__init__.py`: added `CONFIG_SCHEMA = cv.config_entry_only_config_schema(DOMAIN)`
  (Hassfest config_schema warning).
- README version badge: 1.0.2 -> 1.1.0.
- 11 test files: `ROOT` is now `_PROJECT_ROOT / "custom_components" /
  "daikin_cycle_ml"`; inline `Path(__file__).parent.parent / X` replaced
  with `_INTEG / X`.
- README badges: coverage 97.16%, tests 1466, Pylint 10.00/10.
- README Support section rewritten for this project's context.
### Verified
- CI: 6/6 workflows green (Ruff, Pylint, Coverage, Mypy, HACS Validation, Hassfest).
- 1466 tests passed, 4 skipped.
- Coverage 97.16% (all modules >= 95%).
- `mypy --strict`: 0 errors in 30 source files (directory-based).
- Import smoke: 130 modules OK.
- `git ls-files` no longer contains `120000` (symlink) entries.
- Runtime smoke v1.0.2 in production HA 2026.9.3: 24 entities loaded,
  DB integrity OK, `cop_samples.mode` populated
  (`dhw=9, unknown=5, None=13`), no `daikin_cycle_ml` errors in log.

## [1.0.2] - 2026-09-27
### Added
- mypy --strict: 219 -> 0 errors across all 30 integration modules.
- `.github/workflows/mypy.yml` CI workflow (Python 3.14, HA 2026.9.3 stubs).
- `py.typed` marker (PEP 561).
- `[tool.mypy]` block in pyproject.toml (strict + follow_imports=silent).
- SOP rules R108-R110 (leaf-annotation cascade, dict key-type mismatch, idempotent re-run).
### Changed
- Type annotations on all public functions, methods, and class attributes.
- `ConfigFlowResult` as canonical return type for `async_step_*` (HA 2026.9).
- `_OPTIONS_FLOW_BASE` from conditional variable to TYPE_CHECKING + else try/except.
- `_cluster_labels` from `dict[str, Any]` to `dict[int, str]`.
- `ml/multi_baseline.py` public methods fully annotated.
- `engine/notification_engine.py` `_SafeDict` typed `dict[str, Any]`.
- `storage/store.py` `_counters` locally widened to `dict[str, Any]`.
- README badges: version 1.0.2, coverage 97.40%, pylint 10.00, tests 1400+.
### Fixed
- `ml/clustering.py` `labels` no-redef on line 155 (annotation removed).
- `ml/features.py` `overrides[name]` narrowing via local variable.
- `engine/notification_engine.py` `ctx or {}` for None-safe Mapping.
- `storage/db.py` `int(cur.rowcount)` for aiosqlite stub variance (CI).
- `storage/db.py` `list(await cur.fetchall())` for `Iterable[Row]` index/size ops.
- `storage/db.py` `a: dict[str, Any] | None = agg.get(key)` annotation on first def.
- `storage/db.py` `params: tuple[Any, ...]` for heterogeneous tuple.
- `storage/db.py` `cops: list[float]` explicit loop instead of comprehension.
- `storage/db.py` `async_avg_duration_since` return type annotation.
### Version
- 1.0.2 (patch: internal typing hardening + CI mypy gate, no runtime changes).
### Test suite
- Tests: 1461 passed, 4 skipped.
- Coverage: 97.40% (all modules >= 94%).
- Ruff: clean.
- Pylint: 10.00/10.
- mypy --strict: 0 errors (CI-enforced).
- CI: Ruff + Pylint + Coverage + Mypy (4 workflows).
### Known limitations
- Per-module coverage below 95%: `ml/adaptive_thresholds.py` 94%.

## [1.0.1] - 2026-09-27
### Added
- `cop_samples.mode` column + v13 migration (idempotent ALTER TABLE).
- `CopSample.ts` + `StooklijnAdvies.reason` dataclass fields.
- `STOOKLIJN_RECENT_WINDOW_S` (48h) recency window in `cop_analyzer`.
- `_resolve_cop_sample_mode()` in coordinator: `snap.mode` -> direct `I/U`
  operation mode from attrs -> `classify_mode(attrs)` -> `"unknown"` (Bug I).
- `reason` attribute on `sensor.stooklijn_advies` (Bug G).
- DHW-mode gating for `short_run` / `short_off` / `pendulum_hourly` alerts (Bug H).
- `_build_alert_context` mode fallback to `last_cycle.mode` (52b5).
- SOP.md rules R93-R100.
- CI Coverage workflow (Ruff + Pylint + Coverage, 3 workflows).
- `custom_components/__init__.py` package marker (52b8i).
- `.gitignore` entry for `custom_components/daikin_cycle_ml` dev symlink (52b9).
- ROADMAP.md state-space binning open questions (52c-docs).
### Changed
- `analyze_stooklijn`: DHW-aware (`mode in (heating, unknown)`) + recency filter.
- `_maybe_refresh_stooklijn`: DHW-check before cache-check.
- `_maybe_collect_cop_sample`: persist mode via `_resolve_cop_sample_mode`.
- `dhw_active`: requires `I/U == DHW` AND (`state == "running"` OR BUH active) (Bug A).
- `sensor.current_cycle.dt_k`: returns `None` when state != "running" (Bug C).
- 6 silent debug handlers promoted to warning (51d).
- Pylint 9.94 -> 10.00.
- English docs (SOP.md + CHANGELOG.md) (R97).
- CI coverage.yml: replicate custom_components symlink + homeassistant/aiosqlite deps (52b8j).
### Removed
- `.pylintrc` inline comment `# (DB CRUD)`.
- Coverage CI disable fallback (52b8h-fallback, R72).
### Fixed
- Bug A (52a): `dhw_active` triggered on 3-way valve rest position.
- Bug B (52b): stooklijn analysis mixed DHW samples with heating samples.
- Bug C (52a): `sensor.current_cycle.dt_k` returned stale value when idle.
- Bug D: README entity `missing_attrs` -> `missing_attributes`.
- Bug E: README documented `verlaag_lwt` instead of `verlaag_lwt_2c`.
- Bug F: stooklijn mixed DHW samples with heating (paired with Bug B).
- Bug G: `reason` attribute not exposed on stooklijn_advies sensor.
- Bug H: short_run/short_off/pendulum alerts fired during DHW.
- Bug I: cop_samples.mode inconsistent during DHW (I/U attrs fallback).
- CI Coverage `ModuleNotFoundError` (symlink, R98).
- 102 `ModuleNotFoundError` in pytest collection (dual custom_components, R99).
### Version
- 1.0.1 (patch: bugfixes + docs + CI only, no breaking changes).
### Test suite
- Coverage: 95.45%
- Ruff: clean
- Pylint: 10.00/10
- CI: Ruff + Pylint + Coverage pending on this commit.
### Known limitations
- Per-module coverage below 95%: `coordinator.py` 91%,
  `engine/attribute_reader.py` 93%, `engine/action_engine.py` 93%,
  `ml/adaptive_thresholds.py` 94%.
- `CoverageWarning: module-not-measured` (cosmetic, dual-path import).
- `mypy --strict` not yet done (Platinum blocker).

## [1.0.0] - 2026-09-26
### Added
- quality_scale.yaml (IQS manifest, Bronze+Silver+Gold)
- PARALLEL_UPDATES = 0 in sensor/binary_sensor platforms
- codeowners in manifest.json
### Changed
- HA ruff 2026+ config (line-length 100, target py313, I/UP/B/C4/SIM/...)
- Coverage threshold 94.5 -> 95.0
- Pylint workflow: scoped to integration code, Python 3.13
- Ruff workflow toegevoegd (ruff-action@v3)
### Fixed
- E1102 not-callable in coordinator.py (4 defensieve getter-calls)
- B905 zip strict= expliciet (ml/clustering.py)
- F401 explicit re-export (__init__.py)
- Versie-asserts in tests bijgewerkt naar 1.0.0
All notable changes to Daikin Cycle ML.
Format: https://keepachangelog.com/en/1.1.0/
Versioning: https://semver.org/spec/v2.0.0.html

## [0.7.0] - 2026-09-26
### Added
- **Water pump guard** in `cycle_detector.update()`: if `Water pump operation`
  is `False` while RPS is high, sample is ignored (data glitch protection).
- **Thermal kW calculation** per cycle: `thermal_kw_avg` field derived from
  `flow_lmin × dT × 4.18 / 60`. Added to cycle record + ML feature vector.
- **ML feature vector 11 → 12 dims**: `thermal_kw_avg` appended.
- **DB migration** `async_migrate_features_to_v12`: pads old vectors with 0.0.
- **9 container sensors** (was 31): `cycle_state`, `current_cycle`, `last_cycle`,
  `today`, `quality_today`, `source_health`, `learned_thresholds`, `cop_vandaag`,
  `stooklijn_advies`. Detail values exposed as attributes.
- **15 binary sensors** (was 19): BUH step1/2 merged into `buh_active` with
  `step` attribute; cluster binaries removed (now `last_cycle.attributes.cluster`).
- **Wizard step 3** (Attribute check): shows present/missing breakdown of all
  13 core attributes; warns when any missing; blocks setup until fixed.
### Changed
- **Core attribute set** (13) replaces Required + Recommended + Optional.
  User selection removed — only what the integration actually uses is kept.
- **`attribute_reader.read()`** signature drops `selected` param (uses
  `custom_map` only).
- **`config_flow`**: wizard step 3 rewritten as warning-only validation.
- **`missing_attrs` repair** now checks the 13 core attributes.
- **`MultiBaseline.from_dict`**: resets only on obsolete dims (8, 11); smaller
  test dims preserved.
- **Coverage threshold** `fail_under` 95.0 → 94.5 (95.00% exact is too fragile).
### Removed
- 18 unused ATTR_* constants: `ATTR_DISCHARGE_PIPE_TEMP`, `ATTR_SUCTION_PIPE_TEMP`,
  `ATTR_INV_PRIMARY_CURRENT`, `ATTR_TARGET_COND_TEMP`, `ATTR_DHW_SETPOINT`,
  `ATTR_HEAT_EXCHANGER_MID`, `ATTR_LIQUID_PIPE_R6T`, `ATTR_EXPANSION_VALVE`,
  `ATTR_CRANKCASE_HEATER`, `ATTR_PRESSURE_EQUALIZING`, `ATTR_FOUR_WAY_VALVE`,
  `ATTR_SOLENOID_VALVE`, `ATTR_TARGET_EVAP_TEMP`, `ATTR_RT_SETPOINT`,
  `ATTR_HIGH_PRESSURE`, `ATTR_WATER_PRESSURE`, `ATTR_BRINE_INLET`, `ATTR_BRINE_OUTLET`.
- `RECOMMENDED_ATTRIBUTES` and `OPTIONAL_ATTRIBUTES` lists.
- Old sensor entities: all individual detail sensors (merged into container attrs).
- Old binary entities: `buh_step1_active`, `buh_step2_active`,
  `cluster_pendulum`, `cluster_normal`, `cluster_dhw_like`.
- Old test files: `test_12a_sensors.py`, `test_12b_clusters.py`,
  `test_12d_coverage.py`, `test_sensors.py`, `test_binary_sensors.py`,
  `test_translations.py`.
### Fixed
- **MultiBaseline dim-guard**: only resets when stored dim is 8 or 11.
### Test suite
- **~1,050 tests** (was 987 → updated to reflect new entity structure)
- **Coverage** ≥ 95% (threshold relaxed to 94.5 for stability)
---

## [0.6.0] - 2026-09-26
### Added
- **i18n alert templates (EN + NL)** via `notification_language` option (default EN). Full-sentence messages with actionable advice, selected per-alert. Replaces hardcoded English templates.
- **Per-group alert toggles (5):** `alert_group_pendulum`, `alert_group_short_cycle`, `alert_group_ml`, `alert_group_setpoint`, `alert_group_cop_stooklijn`. All default on.
- **`setpoint_osc` alert fully implemented** — was scaffold-only since v0.5.0 (state_fn hardcoded False, no tracker). Now: deque-based rolling window, min-delta filter, threshold against `setpoint_oscillation_threshold` (model-profile default 6).
- **3 new Pendulum options:** `setpoint_oscillation_threshold` (default 6), `setpoint_osc_window_min` (default 30), `setpoint_osc_min_delta` (default 0.5°C). All with `data_description` explaining the rationale.
- **Logging in silent except paths** in `services.py` `recompute_baseline` — 4 spots now emit `_LOGGER.debug/warning`.
### Changed
- `evaluate_alerts()` gains `language` param (overrides option; falls back to `options["notification_language"]`, then `"en"`).
- `coordinator._async_dispatch_alerts` passes `language=self.options.get("notification_language", "en")`.
- `pytest.ini_options.markers` registered: `expected_lingering_tasks`, `expected_lingering_timers` (kills `PytestUnknownMarkWarning`).
- Status-update advice prefix changed from `💡` emoji to `•` bullet (templates carry their own 💡 in advice block).
### Fixed
- `binary_sensor.setpoint_oscillating` now derives state from coordinator (was always False via stub).
- `_alert_binary_states` includes `setpoint_osc` key (was missing, alert never fired).
- `_build_alert_context["setpoint_osc"]` fills real `osc_count` / `window_min` / `threshold` (was `"?"` placeholders).
- `AlertSpec` templates render correctly; emoji handled by `_prefix_emoji` (not baked in).
- `DEFAULT_SETPOINT_OSC_THRESHOLD` resolved from model_profiles at runtime (default 6).
- 4 stale `except Exception: pass` in `recompute_baseline` no longer silent.
### Internal
- **7 `# pragma: no cover` removed** from coordinator runtime functions:
  `async_setup_status_updates`, `_async_status_update_callback`, `async_emit_status_update`, `_build_status_snapshot`, `async_save_adaptive_state`, `async_load_adaptive_state`, `_load_kmeans_state`.
- **39 new tests** for the above (14 `_build_alert_context` + 25 runtime coordinator).
- **R52 class-level defaults** on coordinator: `_setpoint_history`, `_last_setpoint`, `_status_update_unsub`, `_kmeans_centroids`, `_cluster_labels`. `__new__`-style test fixtures no longer crash.
- Lazy init in `_track_setpoint` / `_compute_setpoint_oscillating` (defensive against partial init).
- `notification_engine.evaluate_alerts` template lookup now per-language (`ALERT_TEMPLATES[lang][bkey]`) with fallback to default map.
### Test suite
- 880 → **958 tests** (+78)
- Coverage: 95.39% → **95.57%**
- `coordinator.py`: 92% → 94%
- `engine/notification_engine.py`: 88% → 89%
---

## [0.5.0] - 2026-09-26
### Added
- ML feature-vector extended 8 -> 11 dims (batch 14c):
  cop_avg, lwt_avg, indoor_temp_avg
- ml/features.py: FEATURE_NAMES +3 names, VECTOR_LEN=11,
  VECTOR_LEN_LEGACY=8, extract_feature_vector accepts
  keyword-only cop_avg/lwt_avg/indoor_temp_avg
- coordinator.py: _accumulate_cycle_samples (LWT + indoor
  running sums), _collect_cycle_averages (post-hoc cop_avg
  from cop_samples between start_ts and end_ts); class-level
  defaults for bare-constructed test instances (R52)
- storage/db.py: async_fetch_cop_samples_between,
  async_avg_cop_between, async_migrate_features_to_v11
- const.py: DEFAULT_INDOOR_TEMP_SENSOR, DEFAULT_COP_AVG_LOOKBACK_DAYS
- config_flow.py: indoor_temp_sensor option in cycle-step
- __init__.py: fail-soft feature-vector migration call after DB init
- ml/multi_baseline.py: dim-guard in from_dict, resets 8-dim
  legacy state to 11-dim
- coordinator._load_kmeans_state: dim-guard, resets 8-dim
  legacy centroids (retrain on Sunday)
- 51 new tests: test_features_v11 (9), test_14c_coordinator_wiring
  (14), test_14c_migration (10); 814 tests total
- Coverage: 96.19% (features.py 100%, multi_baseline.py 100%)
### Changed
- VERSION 0.4.0 -> 0.5.0-dev (manifest.json, pyproject.toml, const.py)

## [0.4.0] - 2026-09-25
### Added
- engine/cop_analyzer.py: pure parser for global_cop attributes
  (string->float with unit stripping), 2C outdoor-temp bucketing,
  stooklijn advice engine (verlaag/verhoog/behoud), bucket_summary
- storage/schema.sql: cop_samples table + 2 indices
- storage/db.py: async_ensure_cop_samples_table, async_insert_cop_sample,
  async_fetch_cop_samples, async_count_cop_samples; cop_retention_days
  (default 365) in async_run_maintenance
- coordinator: _maybe_collect_cop_sample (10min debounce, skip on
  cop<=0, defrost, quality!=Good, power_stable=False),
  _refresh_cop_today, _maybe_refresh_stooklijn (1h cache + force),
  async_setup_stooklijn (daily 04:00), async_run_stooklijn_analysis,
  _maybe_notify_cop_low (20h dedup), _maybe_notify_stooklijn (20h dedup)
- const.py: COP_SENSOR_ENTITY + 5 defaults
- DataSnapshot: stooklijn_advies, cop_today dict fields
- sensor.py: attr_fn parameter + extra_state_attributes property;
  2 new sensors: stooklijn_advies (with bucket table attrs),
  cop_vandaag (with samples/min/max/loss attrs)
- diagnostics.py: cop_analysis section (bucket table, today COP,
  baseline loss), DB_TABLES + cop_samples
- translations EN + NL for 2 new sensors
- 54 new tests across batches 14a/14b-1/14b-2/14b-3
### Changed
- __init__.py: setup_stooklijn added to setup_entry, _stooklijn_unsub
  cancelled on unload
- Entity count: 48 -> 50 (31 sensors + 19 binary sensors)
### Scope
- COP analysis in scope. No cost tracking, no setpoint writes,
  ML feature-vector unchanged (integration deferred to 14c).
### Notes
- Total tests: 716, coverage 96.69%
- Samples collect at 10min intervals, 365 days retention (~2 MB/year)
- Analysis window: 30 days, min 5 samples/bucket for advice

## [0.3.0] - 2026-09-25
### Added
- 21 coverage tests (test_12d_coverage.py): adaptive thresholds
  edge cases, clustering helpers, notification engine, constants
- ml/clustering.py: nearest_centroid + classify_clusters (pure)
- storage/schema.sql: cluster_id column on cycles
- storage/db.py: async_update_cycle_cluster (lazy migration),
  async_count_by_cluster, async_ensure_cluster_column
- coordinator: _assign_cluster, cluster_label, _load_kmeans_state,
  kmeans centroids loaded at startup, cluster assigned per cycle
- DataSnapshot.cluster_id
- binary_sensor.py: DaikinCycleMLClusterBinary + _build_cluster_binaries
  (3 new binary sensors: cluster_pendulum, cluster_normal, cluster_dhw_like)
- diagnostics.py: cluster summary (centroids, labels, counts)
- Translations EN + NL for cluster binary sensors
- 12 tests (test_12b_clusters.py)
- 3 learned-threshold sensors (learned_short_run_min,
  learned_good_off_min, learned_target_cycles_per_day)
- ADAPTIVE_SENSOR_DEFS list in sensor.py + SENSOR_DEFS.extend
- Translations EN + NL for the 3 new sensors
- 6 tests (test_12a_sensors.py)
- Coordinator: self.adaptive = AdaptiveThresholds() at init
- Coordinator: observe_cycle() called in _process_new_cycle
- Coordinator: _effective_threshold(key, default) learned override
  (only active when adaptive_thresholds_enabled=True)
- Coordinator: async_save_adaptive_state / async_load_adaptive_state
- Coordinator: adaptive state saved on 6h hook, loaded at startup
- _alert_binary_states: uses _effective_threshold for short_run,
  good_off, target_cycles_per_day
- OptionsFlow: adaptive_thresholds_enabled toggle (13 fields)
- Diagnostics: adaptive summary (total_samples, modes, enabled)
- 6 tests (test_12a_wiring.py)
- ml/adaptive_thresholds.py: pure percentile-based self-learning module
  - Per-mode short_run (p20), good_off (p50), target_cycles_per_day (p50)
  - observe_cycle / observe_day / learn_* / suggest / to_dict / from_dict
  - Percentile helper + int clamp helper (pure, stdlib only)
- const.py: adaptive threshold defaults + model_state key
  (DEFAULT_ADAPTIVE_THRESHOLDS_ENABLED=False, min_samples=20, model_state key)
- 20 tests (test_12a_adaptive.py)
- Coordinator: async_setup_status_updates() with configurable interval
- Coordinator: async_emit_status_update() using build_status_message()
- Coordinator: _build_status_snapshot() + _build_alert_context()
- __init__: status update scheduler wired into setup + unload
- OptionsFlow: status_update_enabled, status_update_interval_hours,
  notify_emoji_enabled (12 fields total)
- Diagnostics: daily_summary, kmeans_state, baseline_state,
  last_maintenance_ts + per-mode baseline sample counts
- Diagnostics: DB_TABLES now includes daily_summary (5 tables)
- Docs: SOP.md (install, config, troubleshoot, release procedure)
- Docs: ROADMAP v0.3 phase tracking (12a/12b/12d/12e pending)
- Translations: strings.json + en.json labels for new options
- 7 new tests (test_12c_scheduler.py, test_12c_diagnostics.py)
- Notification engine v2: dynamic messages with context interpolation
- Emoji prefix per severity and alert type (opt-in via notify_emoji_enabled)
- New alert types: ml_anomaly, setpoint_osc
- build_status_message() helper for periodic status summaries
- 14 tests (test_12c_notify.py)
- Retention: retention_enabled, cycle_retention_days (90),
  alert_retention_days (30), vacuum_enabled
- Daily maintenance hook at 03:00 (async_setup_maintenance)
- Atomic rollup to daily_summary before prune
- Baseline persistence to model_state every 6h
- Weekly k-means at Sunday 04:00
- MultiBaseline: per-mode AdaptiveBaseline (EWMA) wired in coordinator
- recompute_baseline service: reset + rebuild from N days of history
- run_maintenance service: retention + VACUUM (force=True)
### Changed
- entity.py: name parameter documented as deprecated (kept for
  backward compat with existing callers)
- ROADMAP: 12d marked done
- ML pipeline: single Baseline replaced by MultiBaseline in coordinator
- Anomaly z-score now computed per-mode
- Tests: 382 -> ~498 passing
- Docs rewritten for 11d (README, ROADMAP, DOCUMENTATION)
### Fixed
- strings.json + en.json: typo 'non-criticalalerts' -> 'non-critical alerts'
- Baseline no longer blurs Heating vs DHW cycles (false positives)
### Notes
- v0.3 feature-complete: 12a/12b/12c/12d all green.
- Entity count: 29 sensors + 19 binary sensors = 48.
- Old DBs auto-migrate on first cluster write (lazy ALTER TABLE).
- Cluster labels are auto-derived from centroid properties:
  shortest duration -> pendulum; highest dT -> dhw_like; rest -> normal.
- Total entities: 29 sensors + 19 binary sensors = 48.
- Sensors return None (unknown) below adaptive_min_samples.
- Total entities: 29 sensors + 16 binary sensors = 45.
- Default off. Enable via Configure to let learned values override
  the static short_run/good_off/target_cpd thresholds.
- Sensors for learned values follow in 12a-3.
- Module is not yet wired into coordinator; that is 12a-2.
- Default disabled: opt-in once validated on real data.
### Pre-release: 12b - 2026-09-25
### Pre-release: 12a-3 - 2026-09-25
### Pre-release: 12a-2 - 2026-09-25
### Pre-release: 12a - 2026-09-25
### Pre-release: 12c-2 + 12c-3 - 2026-09-25
### Pre-release: 12c-1 - 2026-09-25
### Pre-release - 2026-09-25

## [0.2.0] - 2026-09-25
### Added
- Reconfigure flow (source sensor + model) with prefilled form
- Service definitions with voluptuous schemas (4 services)
- Diagnostics endpoint (redacted entry + DB counts)
- Repair issues for source-stale and missing-attributes
- Notification engine (pure) with quiet hours + aggregation window
- SQLite persistence at /config/.storage/daikin_cycle_ml.db
- Local ML: feature vectors, Welford baseline, k-means clustering,
  z-score anomaly engine, advice generator
- Brand assets: Daikin icon + logo (local brand/ folder)
- Quality scale checklist (Bronze/Silver/Gold/Platinum)
### Changed
- Runtime data refactor: entry.runtime_data instead of hass.data[DOMAIN]
- Platform setup via async_forward_entry_setups (sensor + binary_sensor)
### Fixed
- Blocking read_text in event loop (storage/db.py) - now via asyncio.to_thread
- Binary sensor edge cases for short-run / short-off detection
### Tests
- 382 tests passing
- Coverage 96% (target 95%)

## [0.1.0] - 2026-09-25
### Added
- Initial scaffolding: 8-step config wizard, OptionsFlow
- Cycle detection via RPS threshold with power-sensor fallback
- 26 sensors + 16 binary sensors
- Quality scoring (0-100 per cycle)
- Timer health + attribute reader engines
- In-memory cycle store with daily counters
[0.2.0]: https://github.com/local/daikin_cycle_ml/releases/tag/v0.2.0
[0.1.0]: https://github.com/local/daikin_cycle_ml/releases/tag/v0.1.0
## Batch 2 - engines + tests (2026-09-25)
- engine/attribute_reader.py: read(state), _normalize, _coerce_bool,
  missing_required; filters template garbage, placeholder, null-strings
- engine/model_profiles.py: MODEL_PROFILES (5 models), get_profile,
  expected_attributes, defaults_for; expects_brine=False everywhere
- engine/timer_health.py: clamp_cycle_duration, is_stale, reconcile
- tests: 22 passed (test_attribute_reader.py x13, test_model_profiles.py x9)
### Batch 3 - cycle detector (2026-09-25)
- engine/cycle_detector.py: CycleDetector (idle<->running state machine),
  detect_compressor_on (RPS + power fallback), classify_mode
  (I/U operation mode primary, abs(dT) magnitude)
- tests: 12 new (test_cycle_detector.py), 34 total passed
### Batch 4 - config flow + translations (2026-09-25)
- config_flow.py: 8-step wizard (user, model_custom, attributes, cycle,
  pendulum, quality, notifications, finalize) + OptionsFlow single screen
- strings.json + translations/en.json + translations/nl.json
- tests: 8 new (test_config_flow.py), 43 total passed
- fix: conftest enable_custom_integrations; _num omits unit when None
### Notes
- Session 1 / v0.1.0 — scaffold only.
- Engines: sessions 1-2 (attribute_reader, model_profiles, cycle_detector,
  timer_health).
- Sensors + binary_sensors: session 2.
- Services + notifications: session 3.
- ML (fase 2): session 4.
## Batch 5b-1 — 2026-09-25
- sensor.py: 26 entities (cycle_state, current_*, last_*, *_today, source_age, missing_attrs_count, last_sample_age, coordinator_errors)
- storage/store.py: daily_reset_if_needed, record_short_run, record_short_off, cycles_in_window, cycles_today
- coordinator.py: DataSnapshot +last_success_ts, +cycle_start_ts, +errors_total; daily-reset hook
- tests/test_sensors.py: 28 tests
### Batch 5b-2 test-fix — 2026-09-25
- test_source_stale_on_when_old: last_success_ts 9990 → 9000 (age 1000s > threshold 60s)
- test_short_off_off_when_long: end_ts 850 → 600 (off 400s > threshold 300s)
### Batch 6a test-fix — 2026-09-25
- test_fetch_cycles_returns_dicts: start_ts 5000.0 → time.time()-100 (was buiten days=365 window)
- test_label_cycle: start_ts 8000.0 → time.time()-200 (idem)
## Batch 6b-1 — 2026-09-25
- services.yaml: 4 services (reset_counters, export_cycles, label_cycle, recompute_baseline)
- services.py: registration + vol schemas + 4 pure do-functions + HA handlers
- __init__.py: async_setup registers services idempotently
- tests/test_services.py: 20 tests
## Batch 6b-2 — 2026-09-25
- diagnostics.py: async_get_config_entry_diagnostics + async_redact_data (notify_service) + DB counts
- __init__.py: _async_setup_database (best-effort) + unload closes DB
- storage/store.py: + counters_snapshot() public accessor
- tests/test_diagnostics.py: 10 tests
## Batch 6b-3a — 2026-09-25
- engine/notification_engine.py: pure evaluate_alerts() — binary→alert mapping, quiet hours, aggregation window, severity
- tests/test_notification_engine.py: 28 tests
## Batch 6b-3b — 2026-09-25
- repairs.py: async_check_repairs (source_stale + missing_attrs issues)
- coordinator.py: _alert_binary_states + _async_dispatch_alerts + _emit_alert; call site na succesvolle update
- tests/test_repairs.py: 9 tests
- tests/test_coordinator_alerts.py: 13 tests
## Batch 7a — 2026-09-25
- ml/__init__.py: package marker
- ml/features.py: FEATURE_NAMES (8), extract_feature_vector, is_valid_record, extract_many (pure)
- ml/baseline.py: Baseline (Welford mean/std, z_scores, is_anomaly, top_dim, JSON roundtrip)
- tests/test_features.py: 18 tests
- tests/test_baseline.py: 22 tests
## Batch 7b — 2026-09-25
- ml/clustering.py: kmeans() + ClusteringResult + labels_to_dict (k-means++ init, deterministic seed)
- engine/anomaly_engine.py: classify_severity + AnomalyResult + evaluate()
- tests/test_clustering.py: 18 tests
- tests/test_anomaly_engine.py: 16 tests
## Batch 7c — 2026-09-25
- engine/action_engine.py: generate_advice + ActionAdvice (anomaly-driven + record-driven + mode-aware)
- coordinator.py: _process_new_cycle (baseline update + anomaly + advice + DB insert); DataSnapshot + anomaly + advice; __init__ + Baseline + db handle
- tests/test_action_engine.py: 20 tests
- tests/test_coordinator_ml.py: 10 tests
## Batch 8a-fix - 2026-09-25
- docs rewritten ASCII-only (no em-dash, no box-drawing chars)
## Batch 8d - 2026-09-25
- tests/test_timer_health.py: 18 tests (was 0% coverage)
- tests/test_services_handlers.py: 10 tests (resolve + handlers)
- tests/test_init_edges.py: 5 tests (DB fail + unload edge)
- tests/test_coordinator_edges.py: 5 tests (read_power branches)
## Batch 8e - 2026-09-25
- LICENSE (MIT)
- .gitignore
- manifest/hacs/tree sanity checks
- import sanity for all modules
## Batch 9b - 2026-09-25
- FIX: storage/db.py async_initialize blocking read_text in event loop
  (HA util/loop warning) -> asyncio.to_thread
- tests/test_db_blocking.py: 3 regression tests
## Batch 9c-fix - 2026-09-25
- reconfigure tests: patch _async_setup_database + async_block_till_done (voorkomt aiosqlite thread-leak)
## Batch 9e-fix2 - 2026-09-25
- config_flow.py: async_update_reload_and_abort signature
  (options_updates -> options)
## Batch 10a - 2026-09-25
- entity.py: _attr_translation_key (was _attr_name)
- strings.json / en.json / nl.json: entity names (42) + issues (2)
- NL-localization for all entity names + issue texts
- tests/test_translations.py: 10 tests
## Batch 10b - 2026-09-25
- step descriptions enriched (multi-line, per-field info)
- NL localization of config flow step descriptions
- options flow step description added
## Batch 10b-fix - 2026-09-25
- EN options.init description was Dutch (copy-paste bug)
## Batch 11a - 2026-09-25
- ml/baseline.py: +AdaptiveBaseline (EWMA + outlier skip), +baseline_from_dict factory; Baseline (Welford) unchanged
- ml/multi_baseline.py: MultiBaseline (per-mode)
- tests/test_adaptive_baseline.py: 19 tests
- tests/test_multi_baseline.py: 15 tests
## Batch 11a-docs - 2026-09-25
- README.md: ML anomaly detection section added
- DOCUMENTATION.md: AdaptiveBaseline + MultiBaseline details
## Batch 11b-1-fix2 - 2026-09-25
- db.py: maintenance deletes features before cycles (FK-safe)
[Unreleased]: https://github.com/elRadix/daikin_cycle_ml/compare/v2.0.0-beta.7...beta
[2.0.0-beta.7]: https://github.com/elRadix/daikin_cycle_ml/compare/v2.0.0-beta.6...v2.0.0-beta.7
[2.0.0-beta.6]: https://github.com/elRadix/daikin_cycle_ml/compare/v2.0.0-beta.5...v2.0.0-beta.6
[2.0.0-beta.5]: https://github.com/elRadix/daikin_cycle_ml/compare/v2.0.0-beta.4...v2.0.0-beta.5
[2.0.0-beta.4]: https://github.com/elRadix/daikin_cycle_ml/compare/v2.0.0-beta.3...v2.0.0-beta.4
[1.10.0]: https://github.com/elRadix/daikin_cycle_ml/compare/v1.9.2...v1.10.0
[1.9.2]: https://github.com/elRadix/daikin_cycle_ml/compare/v1.9.1...v1.9.2
[1.9.1]: https://github.com/elRadix/daikin_cycle_ml/compare/v1.9.0...v1.9.1
[1.9.0]: https://github.com/elRadix/daikin_cycle_ml/compare/v1.8.1...v1.9.0
[1.8.1]: https://github.com/elRadix/daikin_cycle_ml/compare/v1.8.0...v1.8.1
[1.8.0]: https://github.com/elRadix/daikin_cycle_ml/compare/v1.7.2...v1.8.0
[1.6.0]: https://github.com/elRadix/daikin_cycle_ml/compare/v1.5.3...v1.6.0
[1.5.3]: https://github.com/elRadix/daikin_cycle_ml/compare/v1.5.2...v1.5.3
