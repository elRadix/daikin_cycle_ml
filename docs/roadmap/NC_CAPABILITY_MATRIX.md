# Native control capability matrix

Revision 2 · beta · 19 December 2026 · [Acceptance tracker #1355](https://github.com/elRadix/daikin_cycle_ml/issues/1355)

Start in **Planner → Control** with monitoring or advice. Every profile defaults to Off.
Select the installation and the **main zone**. A hardware family or an entity name alone
cannot identify a writable endpoint. The table lists routes implemented in software.
Each physical installation starts unqualified. ESPAltherma v1 is read-only throughout.

## What can this installation request?

| Goal | P1/P2 MQTT | ESPAltherma v2 | Onecta | When a change is withheld |
| --- | --- | --- | --- | --- |
| Comfort Trim | Weather-dependent LWT deviation in K | Temporary RAM water target in °C | Leaving-water offset in K | Unknown feedback, local override, cooldown or unsupported room settings |
| Start or stop room heating | Room climate | Room climate | Room climate | Unpaired demand, inadequate rest/run time or heating protection |
| Limit mild-weather cycling | Quiet selector on verified split hybrid | — | — | Unknown model, unsupported options or competing room control |
| Protect curve learning | Internal | Internal | Internal | No equipment command. Pause starts until two fresh clear observations |
| Smart hot water | Bounded boost switch | RAM tank target | Schedule move or bounded performance mode | Low reserve, unverified disinfection clearance or ambiguous method |
| Solar surplus | Climate offset | — | Number offset or room setpoint | Insufficient measured surplus, battery priority, peak limit or conflicting target |
| Heating timing | Climate offset | — | Number offset or room setpoint | Invalid window, conflicting solar demand, comfort veto or unqualified tariff |
| Curve synchronization | Verified split hybrid, four ordered points | — | — | No explicit request, insufficient budget, stale readings or less than seven days since sync |
| Quiet Hours | Quiet selector on verified split hybrid | — | — | Active room or turnover control, insufficient hold time or low room temperature |
| Hybrid source choice | Cost advice | Cost advice | Cost advice | Source selection requires a separate verified actuator. Curve access grants no switching rights |
| Defrost planning | Heating protection | Heating protection | Heating protection | Never delay or disable equipment defrost. Predictive shifting needs calibrated evidence |

A dash means no native write for this route. Monitoring remains available if telemetry
exists. The nine profiles cover the first nine rows. Efficient Heating Timing shares
the preheat profile. The learning guard offers Off, Advise and internal Act. Other
profiles require a supported route for Ask or Act. Ask requires approval of the
specific step. Act permits bounded adjustments and verified restoration. Saving a
preference alone does not grant either permission.

- **Hot water** — eligible P1/P2 switch and Onecta performance mode use a fresh verified
  native plan or an authorized EMHASS tank interval on the optional EMHASS route. Both
  need an independent device-enforced maximum and readback. An Onecta schedule change
  must match the current schedule. ESP working memory must be explicitly confirmed.
- **Heating timing** — distinguish energy efficiency from price differences. A flat
  quote cannot demonstrate a cheaper hour. Review the effective mode and evidence
  before using any proposed window.
- **Existing installation** — an explicitly selected target must match the verified
  device. Do not duplicate the original automation. Wait for a confirmed return
  and handback before changing owners. A config-entry reload and a controller
  journal replay cover different failure modes.

## Quiet hours

Open **Control → Quiet Hours** and set a local 24-hour window such as
`22:00-06:00`. Save **Off** to disable it. The separate mild-weather guard
reacts to cycling risk. Both use the same physical selector. Stop the current
owner and verify the return before changing owners. Room start/stop also
conflicts with both. Only a verified P1/P2 split hybrid can qualify.

A previously scheduled native guard keeps any live permission and outstanding
return until stopped. After a safe stop, its window moves to Quiet Hours on
the same binding. An inactive schedule stays off. An enabled window moves
to advice only, with a new observation period and separate consent. Imported
automations and changed bindings never supply a Quiet Hours permit.

The HA time zone determines the window. Repeated local minutes fall in the
same clock window. Missing minutes in spring are skipped. The controller checks
that the remaining real time covers the minimum hold. It avoids starting when
comfort or outdoor temperature is marginal and requests a return at the end or
when comfort requires it. In Ask, review the ordinary return in Control.

## Pairing and evidence

1. Confirm the adapter, main zone, device and configuration entry. Reject duplicate
   or ambiguous targets. Keep settings separate on multi-pump systems. Check
   [P1/P2 model capabilities](../../custom_components/daikin_cycle_ml/engine/p1p2_writes.py)
   for each model including the exact indoor/outdoor pairing. A tentative model
   match cannot qualify field settings or quiet mode.
2. Follow [gateway setup](NC_DEVICE_REPORTS.md#connect-a-gateway). Compare the
   target with the independent sensor. P1/P2 needs a received bus value and write
   budget, ESP v2 needs a RAM readback, and Onecta needs a fresh gateway poll.
   Cached values, command echoes and service success cannot confirm a change.
3. Check advice days, model readiness, observation history and limits. Confirm
   the change and its return fit the available budget. Keep the original value,
   local recovery method and verified controller identity available.
4. Test with supervision. If feedback fails, stop new adjustments, inspect the unit
   and follow [recovery instructions](../CONTROL.md). Keep manufacturer protection,
   frost limits and disinfection enabled. Never erase an unresolved journal.

## More than one adapter or heat pump

Keep one writer for each pump. Configure a separate DCM entry per pump
and a distinct [pump ID](NC_DEVICE_REPORTS.md#multiple-installations)
when reporting for several entries. Check the physical labels locally.
A missing or different serial does not prove that two pumps are distinct.

Under **Configure → Main and backup controller**, an administrator can
review Onecta or ESPAltherma v2 candidates with separate feedback, or the
P1/P2 main-zone heating deviation. For P1/P2, select the climate and its
separate deviation sensor. The bridge write budget must carry the same bridge
name in its MQTT unique ID, belong to the same MQTT entry, and sit on a
`_Bridge` device with the same discovery name as the `_LWT` device. That
discovery name can differ from the bridge name only when DCM reads its main
data from that bridge. Confirm that the telemetry source and bridge
are physically connected to the same pump. The P1/P2 review reports the
age of both offset and budget; unchanged, retained or old state is not
independent confirmation. A review never grants write authority. Native
Comfort Trim, Solar Boost and Cheap Hours still require a separately trusted
bus-report gateway, commissioning, availability and all existing safety
gates. No unsupported quiet-mode or curve writes are enabled. Before initial
native enrollment, Comfort Trim and the heating-offset functions can choose
an alternative reviewed Onecta offset if the P1/P2 route lacks valid feedback
or budget. A reviewed ESPAltherma absolute RAM heating target is not an
equivalent weather-dependent offset and is not automatically substituted.
It requires proven release to the current device curve, including after
bridge loss, before it can qualify as that fallback. Existing pinned absolute
routes keep their original binding for recovery. Native hot-water extra
can consider a reviewed RAM-only ESPAltherma target or Onecta performance mode
only when the requested method and tank constraints allow it. The original
imported blueprint, active mandate, field pin, or unresolved return never
switches adapters. Alternate discovery still requires independent reports,
readiness, and explicit enrollment before a write. Stop native control and
confirm any required return before unlinking a route.
If a binding disappears during a command, the pending recovery remains blocked
until the original binding or verified local recovery is available.
Check for competing entries on both the source and destination if the
review is rejected. Recheck the device and permissions before retrying.

In Planner, check each row for the requested and effective modes. The
header shows the highest effective mode across functions. An Act badge
does not authorize every function. Resolve any [pending return or manual
override](NC_FIELD_RECOVERY.md#interrupted-handoffs) before resuming.

| Situation | Expected result | Software evidence |
| --- | --- | --- |
| Two installations share an HA device or a serial | Block conflicting control. An alternate route needs review again. | [Pairing](../../tests/test_1338_native_pairing.py) |
| Separate pumps, manual override on one | Recovery on the first, verified return on the other | [Parallel installations](../../tests/test_1355_parallel_pumps.py) |
| Solar and tariff both claim one offset | Defer both until the target is unambiguous | [Shared targets](../../tests/test_1355_parallel_pumps.py) |
| Interruption at a transfer boundary | Reconcile saved intent and the observed original before proceeding | [Recovery](../../tests/test_1355_recovery.py) |
| Stable and beta upgrades | Preserve settings and check effective automation status across restarts | [Installed HA](../../tests/ha_installed.py) |

## Qualification record

Maintain **one private row per physical route and software revision**. No model or
firmware combination inherits approval from another. Store only sanitized evidence
references in the tracker.

| Field | Record for each trial |
| --- | --- |
| Installation | Pseudonymous installation, indoor/outdoor model, controller and gateway firmware, backend, zone |
| Software | Beta SHA, HA version, policy revision, trial time and reviewer |
| Authority | Function, requested and effective modes, role, units, limits, target and separate feedback source |
| Interaction | Other writers, conflicting preferences, original ownership, available write and return budget |
| Outcome | Before, requested, observed, restored, readback times, veto reason, override or interruption |
| Decision | Supervised, unattended and removal verdicts separately, with evidence and expiry |

## Repeatable software evidence

- [Fresh Trim](../../tests/test_native_standalone_act.py) and [other standalone profiles](../../tests/test_native_function_act.py)
- [Imported Onecta Solar Boost](../../tests/test_upgrade_takeover.py) and [fresh-process fleet recovery](../../tests/test_imported_recovery.py)
- [Equipment feedback](../../tests/test_1086_device_reports.py) and [migration recovery](../../tests/test_1086_field_recovery.py)
- [Field gates](NC_DEVICE_REPORTS.md#release-decision) and [hardware replay](../../scripts/check-nc-hardware.sh)

The nine simulated checks are three release decisions on each of three adapters.
They cannot qualify a physical route or approve automatic retirement.

## Upgrade and source-choice replay

The [Home Assistant shadow test](../../tests/test_1086_nc1_trim_shadow.py)
checks the published Comfort Trim blueprint bytes from [v1.41.1](https://github.com/elRadix/daikin_cycle_ml/tree/8ed7e7ed3542c4f4eca81f0c420ec4e259595615)
and [v2.0.0-beta.8](https://github.com/elRadix/daikin_cycle_ml/tree/5aa53fe98fbdd9562e09d137a5409fcf5c809476).
The older version has no run mode. Its absence cannot authorize a write.
DCM attempts a private settings snapshot before disabling that unguarded
writer in the entity registry. The original YAML and identity remain in place.
The newer Advise automation stays enabled.
The automation test exercises configuration and automation reload. Separate
[CLI boots](../../tests/ha_installed.py) check the same installed entry,
database availability and registry identities in two HA Core processes.
[Release replay](../../tests/ha_integrity.py) loads the integration from
1.41.1, beta.6 and beta.8 in isolated containers and checks history through
upgrade and restart. Its pending-command scenarios use simulated equipment
snapshots. Neither test establishes physical power-loss behavior.

The [hybrid replay](../../tests/test_1355_source_shadow.py) exercises
`source_shadow` with a known active source, source start time, metered
efficiency and COP, comparable energy tariffs, a validity deadline, a minimum
dwell and a relative cost margin. The sample values in the test are examples.
Unknown or simultaneous sources cannot qualify. Insufficient comfort,
capacity constraints and defrost risk defer to equipment control.
There is no approved source selector on these routes, so this offline
comparison grants no Ask or Act permission.

## How to verify a route

The [gateway matrix](../../tests/test_1355_routes.py) covers 18 command
contracts in Ask and Act. The published curve script only supports Act or
Advise. Curve Ask uses the standalone profile and never upgrades the original
script to Act. It begins after discovery. It checks refusal
without independent evidence, approval expiry, readback, rollback and handback.
For actual binding rules see [route discovery](../../tests/test_1086_live_routes.py)
and [signed reports](../../tests/test_1086_device_reports.py). For the separate
Trim path see [standalone control](../../tests/test_standalone_control.py).
Validate each model and firmware on the installed main zone. A P1/P2 bus
receive report, ESPAltherma v2 RAM readback or Onecta gateway poll must match
the pinned route. An echoed command is insufficient.

During an eligible imported handoff, a veto defers disabling the original.
This does not re-enable a blocked, unguarded v1 automation. Check the local
schedule first. After interruption, wait for a fresh independent report
before retrying. Stop requests a controlled return. Manual changes require
reconciliation. Never infer a restored value from an approval.

Tank reservations take priority over solar and tariff heating. Solar takes
priority over tariff heating. A plan cannot authorize two writers on one
actuator. Room and turnover conflict. Quiet and turnover use one selector.
Curve and offset adjustments are coupled. The separately verified ESP RAM
heating and tank pair runs serially. Unknown ownership blocks new writers.
See [meter comparisons](NC_OUTCOME_REPLAY.md) for retrospective estimates.

### Profile and gateway coverage

Use the main zone only. The table describes simulated command contracts
after route selection. It cannot certify discovery, a particular model or
a firmware version. Each equipment row requires a distinct signed device
report and the paired target. Off and Advise never issue new commands.
A pending return still needs reconciliation. See
[consent and expiry](../../tests/test_native_function_act.py) and
[activation after an upgrade](../../tests/test_upgrade_takeover.py).

| Function | Adapter and target | Imported | Fresh profile | Independent observation |
| --- | --- | --- | --- | --- |
| Room start/stop | P1/P2, ESP v2, Onecta climate | Ask, Act | Ask, Act | Heating mode |
| Room start/stop | P1/P2, ESP v2, Onecta switch | Ask, Act | Blocked | Switch state |
| Turnover | P1/P2 selector | Ask, Act | Ask, Act | Selected option |
| Quiet Hours | P1/P2 selector | No legacy profile | Ask, Act | Selected option and confirmed return |
| Curve synchronization | P1/P2 field settings | Act | Ask, Act | Each point in order |
| Hot water | Onecta performance mode | Ask, Act | Ask, Act | Water heater mode |
| Hot water | Onecta schedule | Ask, Act | Ask, Act | Exact saved and applied schedules |
| Hot water | ESP v2 RAM target | Ask, Act | Ask, Act | Tank target in °C |
| Hot water | P1/P2 boost switch | Ask, Act | Ask, Act | Boost state |
| Solar or heating timing | Onecta number or P1/P2 climate | Ask, Act | Ask, Act | Water offset in K |
| Solar or heating timing | Onecta room climate | Ask, Act | Ask, Act | Room setpoint in °C |

Fresh room profiles use climate control. A switch on the same device
cannot substitute for it. For switch-only installations leave the native
function off and check the local schedule. An imported switch contract can be simulated, but discovery excludes
the global Altherma switch even when explicitly selected. Room and boost
feedback on P1/P2 require a separate operation-specific registry identity.
Sharing the actuator's object name is insufficient. The curve script supports
Advise and Act. Native Ask reviews one point at a time. A release during
a sequence returns only confirmed points, in reverse order.

[Route tests](../../tests/test_1355_routes.py) require 210 scenarios.
The original 144 cover Ask and Act for 18 contracts, including normal
return, lost application and return feedback, and standalone eligibility.
The remaining 66 check lost feedback at both steps on 16 supported native
routes in both modes and a normal Quiet Hours loop in each mode. They also
exercise late reports and recovery. The six native switch refusals and
the legacy Curve Sync Ask refusal remain mandatory. Comfort Trim and the
internal Learning Guard run in their own suites.
[Dispatch tests](../../tests/test_1355_dispatch.py) repeat conflicting
requests in both orders and interrupt storage and permission checks.
[Process recovery](../../tests/test_imported_recovery.py) reopens the
journal in a separate process before both readbacks for seven functions.
Learning Guard is internal. It has no Ask mode or physical route.

### Interpreting a deferral

Manufacturer protections and unresolved returns take precedence over a
new plan. Learning pauses changes. For optional solar and tariff heating,
recheck the selected Onecta schedule at dispatch. A comfort block can
admit preheat, an eco block can admit coast. The remaining action must
fit in that block. An unreadable active schedule, or an away or vacation
preset on the target, vetoes the adjustment. A schedule reflects comfort
preferences and cannot prove actual presence.

Check the site-specific room minimum on and off times, turnover minimum
hold, curve interval and write reserve before each trial. A new demand
cannot bypass a hold. Conflicts defer both writers until ownership is
clear. Return confirmation takes priority over new opportunities.
See [per-function evidence](NC_DEVICE_REPORTS.md#field-inventory).

A tank reservation overlapping either boundary of the rolling day still
blocks optional heat during that overlap. Partial slots cannot be moved.
A cached, partial or unavailable PV or dynamic price forecast blocks the
corresponding new action. Fixed-rate timing requires measured efficiency
evidence. When a heat-arrival forecast is used, it must cover the entire
requested interval. Review again when readings change. A release blocks
a new adjustment, even if a previous proposal was approved.

### Fresh installation simulation

The HA Docker suite requires 25 fresh cases covering nine profiles. Each case
runs three cycles and exercises restart, stale input, outage, local override
and Stop. The checks depend on the kind of control.

| Scope | Cases | What the simulation checks |
| --- | ---: | --- |
| Comfort Trim | 3 | One per backend, signed observations, config entry reload, verified return and withdrawal of unattended permission |
| Learning Guard | 3 | One per backend, config entry reload, stale or missing learning signal, local learning resumption, two clear samples before release and no equipment writes |
| Room, turnover, Quiet Hours, water, solar, dynamic and fixed timing, curve | 19 | Fresh profiles in SQLite, service dispatch, separate HA feedback sensors, controller reconstruction during a pending write, confirmed returns and local takeover followed by Stop |

The 19 service scenarios supply simulated qualifications and planning inputs.
They cover three room routes, two uses of the quiet selector, four water methods, three
solar routes, three routes for each tariff basis and one four-point curve.
Curve requests represent separate eligible windows. These tests do not
measure elapsed field qualification time. The HA process restart and upgrade
jobs run separately. A fresh switch-only room profile must refuse control.

To reproduce the [HA acceptance suite](../../tests/run_nco_acceptance.py),
run `bash scripts/test-emhass-pair.sh` from the repository root with Docker.
The first stage runs HA and EMHASS on an isolated network. The last stage
runs HA tests without the solver and fails if a selected test is skipped.
Use the separate CI jobs for HA CLI boots, published-version upgrades,
browser captures, blueprint binding and coverage. None of these jobs
authorizes automatic removal or unattended control at an installation.
