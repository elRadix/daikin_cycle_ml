# NC0.1: Architecture decision and safety evidence

**GO to draft NC0.2 pure contracts and synthetic fixtures only. NO-GO for execution implementation, public services, runtime or persistence changes, migration, native activation, release, or real equipment.** Local review candidate, not an accepted NC0 exit record. [NC0 #1087](https://github.com/elRadix/daikin_cycle_ml/issues/1087) blocks [native control #1086](https://github.com/elRadix/daikin_cycle_ml/issues/1086) and extends [beta roadmap #653](https://github.com/elRadix/daikin_cycle_ml/issues/653). No release/date assumed.

**Author attribution:** Architecture and pure contracts authored decision v2; Guarded Gateway authored the mock acceptance matrix; Journal and Recovery authored the durability findings, failure-injection matrix and this consolidation. Integration and independent assessment remain distinct from implementer acceptance.

## 1. Audited baseline and boundaries

Audited beta [ae518ab](https://github.com/elRadix/daikin_cycle_ml/tree/ae518ab40addf7f4f1af2996097a926b61b4b3b7), tree 27fc624a90e2d61229d1d0193aacecb4a32fc63e. [Baseline beta CI](https://github.com/elRadix/daikin_cycle_ml/actions/runs/49614714816) audited 11,759 items with a 100% combined statement/branch gate. 63 existing pure and mocked Home Assistant tests passed in 9.69 s: test_646_control_hold.py, test_646_failsafe_release.py, test_893_shared_dhw.py and test_894_dhw_one_off.py. These establish legacy behavior only, not a native journal, physical identity corroboration, restart recovery on hardware, or native authorization.

| Surface | Audit anchor and boundary |
|---|---|
| Catalog | [Shipped blueprint versions and domains](https://github.com/elRadix/daikin_cycle_ml/blob/ae518ab40addf7f4f1af2996097a926b61b4b3b7/custom_components/daikin_cycle_ml/engine/blueprint_tuning.py#L21-L44) and [mapping of roles](https://github.com/elRadix/daikin_cycle_ml/blob/ae518ab40addf7f4f1af2996097a926b61b4b3b7/custom_components/daikin_cycle_ml/engine/control_tracker.py#L35-L54): Room Start/Stop, Comfort Trim, Mild-Weather Turnover Guard, Learning Phase Guard, P1/P2 Curve Sync, Smart Hot Water, Solar Boost, Efficient Heating Timing (internally Cheap Hours Preheat). Catalog names and model labels are not bindings or authorization. |
| Public/legacy paths | [UI control discovery](https://github.com/elRadix/daikin_cycle_ml/blob/ae518ab40addf7f4f1af2996097a926b61b4b3b7/custom_components/daikin_cycle_ml/blueprint_support.py#L140-L232) isn't a native binding; [manual card service path](https://github.com/elRadix/daikin_cycle_ml/blob/ae518ab40addf7f4f1af2996097a926b61b4b3b7/custom_components/daikin_cycle_ml/frontend/daikin-efficiency-card.js#L398-L405) is outside the proposed lock. [Legacy report/approve/release and guarded service wrappers](https://github.com/elRadix/daikin_cycle_ml/blob/ae518ab40addf7f4f1af2996097a926b61b4b3b7/custom_components/daikin_cycle_ml/control.py#L1248-L1397) remain unchanged. [One-off queue](https://github.com/elRadix/daikin_cycle_ml/blob/ae518ab40addf7f4f1af2996097a926b61b4b3b7/custom_components/daikin_cycle_ml/services.py#L854-L865) is not direct writes. |
| Guarded DHW, budget and persistence | [Actuator lock and method allowlist](https://github.com/elRadix/daikin_cycle_ml/blob/ae518ab40addf7f4f1af2996097a926b61b4b3b7/custom_components/daikin_cycle_ml/dhw_actuator.py#L17-L91), [budget/reserve](https://github.com/elRadix/daikin_cycle_ml/blob/ae518ab40addf7f4f1af2996097a926b61b4b3b7/custom_components/daikin_cycle_ml/engine/control_budget.py#L121-L188), [per-entry Store](https://github.com/elRadix/daikin_cycle_ml/blob/ae518ab40addf7f4f1af2996097a926b61b4b3b7/custom_components/daikin_cycle_ml/control.py#L424-L480), [legacy report/hold and guarded DHW persist-before-await](https://github.com/elRadix/daikin_cycle_ml/blob/ae518ab40addf7f4f1af2996097a926b61b4b3b7/custom_components/daikin_cycle_ml/control.py#L711-L850), and [one-off durable claim](https://github.com/elRadix/daikin_cycle_ml/blob/ae518ab40addf7f4f1af2996097a926b61b4b3b7/custom_components/daikin_cycle_ml/dhw_one_off.py#L371-L388). Entry hold plus optional independent queue claim is not a single native journal transaction. |
| Override, restore and stop | [User/state tracking](https://github.com/elRadix/daikin_cycle_ml/blob/ae518ab40addf7f4f1af2996097a926b61b4b3b7/custom_components/daikin_cycle_ml/control.py#L545-L599), [DHW vs general fail-safe restoration](https://github.com/elRadix/daikin_cycle_ml/blob/ae518ab40addf7f4f1af2996097a926b61b4b3b7/custom_components/daikin_cycle_ml/control.py#L349-L421), [failure retention](https://github.com/elRadix/daikin_cycle_ml/blob/ae518ab40addf7f4f1af2996097a926b61b4b3b7/custom_components/daikin_cycle_ml/engine/control_hold.py#L195-L223), [unload/remove and per-entry SQLite cleanup](https://github.com/elRadix/daikin_cycle_ml/blob/ae518ab40addf7f4f1af2996097a926b61b4b3b7/custom_components/daikin_cycle_ml/__init__.py#L461-L522). Preserve legacy behavior; a successful HA service return is not device readback. |

Out of scope: edits to cards, blueprints, current automations or legacy permissions; physical/cloud/MQTT calls, real data, DB migration, main, release, any second planner/solver/coordinator or newly deployed storage service. Device-binding and observed state concerns such as [#1072](https://github.com/elRadix/daikin_cycle_ml/issues/1072) and [#1074](https://github.com/elRadix/daikin_cycle_ml/issues/1074) require role-specific evidence; their issue state alone cannot certify native control.

## 2. Architecture decision v2

**Identity and scope.** Opaque persistent server-wide physical ResourceKey = (installation, component, mutex group). Evidence-validated EndpointRef = (backend, registry/config-entry/device identity, exact channel/component, typed role). A selected entry authorizes scope; it does not define physical identity. Verified aliases sharing one resource contend for one lock; model, prefix, candidate list, firmware label or installed automation cannot prove pairing. Fail closed on ambiguity. Default to installation-level admission until independence is proven: whole-unit HVAC and curve, single tank across all DHW modes/schedules/boosts, whole-unit cap value plus enable. Distinguish LWT offset from absolute LWT, tank target from schedule, and relay demand from compressor observation. OEM safety, manual authority and recovery take precedence over optimization.

**NC0.2-only seam.** Draft immutable versioned observations, capabilities, intents, exact structural authorizations, commands, readback and outcomes. Fence = (epoch, generation, owner revision); capability binds fingerprint and supported range/step/units. Intent includes expected prior sequence, issued time, monotonic TTL and mode. Command carries idempotency key and admission sequence; readback couples observation and admission sequence. Role, binding, freshness/quality, reasons and unknown/unsupported states are explicit. Inject clocks; audit wall time separately, use monotonic deadlines only in a reboot-scoped epoch. Pure normalization/decision uses caller-supplied values, rejects invalid/nonfinite inputs, and has no ambient wall clock, I/O, HA listener, real adapter, or journal code. Reuse existing planning physics, coordinator and one bounded/coalescing scheduler design; no additional polling/solver.

**Proposed authority/gateway, blocked pending a separate gate.** One guarded path under canonical mutex group. Off/Advise = zero sends. Ask needs exact server-approved expiring one-use proposal equality including target/value/mode, binding/fingerprint, generation/scope/current state and explicit consent. Distinct actions cannot reuse one consent. Act = explicit opt-in plus capability/readiness/backtest/safety/dwell/comfort/budget/restore reserve, rechecked immediately before fake admission. Apply-once obeys the same constraints. No free-text service payload from the UI or untrusted intent. Known or uncertain legacy/user overlap vetoes native eligibility: native locks cannot fence legacy/manual direct writes. Existing report or approval history is not native authority.

**One versioned ownership namespace; no implementation approved.** Proposed server-wide journal/index via existing HA Store abstraction, without changing legacy per-entry stores/one-off SQLite state. Persist an exact original typed snapshot and compound undo for curve endpoints, cap value + enable, DHW schedule versus target, etc. Unsupported/newer, malformed, incomplete, unreadable or formerly initialized-but-missing state quarantines native execution read-only. Verify storage atomicity and complete supported prior-state validation before promotion; on migration failure retain original intact. Terminal audit retention is separate from durable replay tombstones or high-water proof which permanently retires a generation/contiguous keys; compaction must not make any still-admissible token executable. Never prune unresolved obligations on capacity, reset or removal; backpressure instead. Diagnostics expose scoped/sanitized status, not credentials or full schedules.

**Durability and handoff.** Proposed → authorized → durable PREPARED → durable MAY_HAVE_SENT admission reservation → final synchronous fence/authority check plus fake handoff (no intervening await) → optional ACK → independently corroborated outcome or unknown → owned/rejected/unresolved → release pending → corroborated release or unresolved. Persist original/undo, digest, canonical key, endpoint fingerprint, generation, owner revision, expected evidence and idempotency data before I/O. If durability fails, do not send. On recovery a durable reservation without certainty blocks replay; no ACK is not evidence that no send occurred. Only affirmative same-live-generation proof of no adapter admission permits a definitive no-send tombstone. Work already handed off may resolve but cannot start another send or mutate a later generation. No end-to-end exactly-once or guaranteed external restoration if transport guarantees are absent.

**Readback, undo and legacy lifecycle.** ACK and optimistic HA state/echo are not corroboration. Missing ACK is unknown unless independent proof correlates to current physical binding/role, active fence/owner revision and sufficiently fresh post-admission evidence sequence with no intervening override. Failed outcome save leaves durable uncertainty and blocks duplicate. Before authorized, bounded, budgeted fake restore, re-read exact ownership, generation, state, role and original typed undo. A same-value user/foreign legacy command supersedes prior ownership. Ambiguous/manual/offline situations do not restore blindly; no external transport-race guarantee without verified device interlock. Startup is read-only while rehydrating; pause/disable/unload/reload/remove/shutdown fence queued work, retire prior runtime authorization, drain or retain admitted uncertainty. Existing automations, tracker, reporting/approval/release, schemas, behavior and user options stay unchanged; no secret updating/enabling/disabling, migration, permission transfer or automated handoff. Explicit rollback/handoff is for a later gate.

## 3. Guarded Gateway acceptance matrix (mock only, later gate)

Count admission, fake adapter entry and real-service calls separately. With an explicit barrier, assertions evaluate event order, exact counts, persisted snapshot and reasons, not merely a successful response.

| ID | Input / interleaving | Required result |
|---|---|---|
| B1 | Off/Advise/unsupported/unready/missing or stale/ambiguous ownership; denied Ask, expired/mismatched authorization, exhausted budget/reserve | Admitted = sent = 0, specific reason. |
| B2 | Two concurrent callbacks for one sealed Ask; second action ID using same consumed consent; mutate resource, endpoint, role, value, mode, capability or generation | One durable admission and one fake send for the identical valid proposal; duplicate receives recorded/pending outcome. Different action IDs cannot renew consent. Changed proposal sends zero. |
| B3 | Act with explicit opt-in, capability, readiness, backtest, dwell and safety; flip each predicate across prepare/admission barriers | Zero calls for each predicate changed before final admission. |
| B4 | Two entries or aliases on same ResourceKey contend; independent proven keys; active or unresolved legacy owner / newer manual observation | Maximum one in-flight admission for a shared key, no overlap. Independent proven keys may overlap. Legacy/manual ownership inhibits new native sends. |
| B5 | Pause/reload/unload during prepare or durable admission-marker await; handoff already started; late completion | Fenced reason and zero calls when handoff has not occurred. If MAY_HAVE_SENT persisted, preserve durable unresolved obligation or proven-denied tombstone, not just bounded audit. Work already handed off may finish; no new admission after fence and no stale generation mutation. |
| B6 | Failed pre-I/O persist; possible send then ACK/timeout/cancel or failed outcome write; delayed ACK or optimistic state | Zero for failed pre-I/O persistence; otherwise at most one call, no automatic retry/replay, unknown until verified readback. ACK/optimistic state never confirms. |

Trace: claim < durable prepare < durable admission marker < synchronous final fence/recheck + fake handoff < observed outcome. Gateway owns admission, predicate fencing and one-use consent; journal owns durable record and recovery. No real service calls in any case.

## 4. Journal and Recovery: normative six boundaries

Use a counted fake adapter and journal with barriers around prepare, reservation, fake handoff, ACK, independent readback and persistence. Simulate restart by constructing a new runtime from the last durable snapshot. Verify both transitions and exact fake call counts; real services, device, bridge paths and cloud calls must always remain zero.

1. **Prepare save fails (B6).** Fail before commit and simulate ambiguous local write completion. No fake handoff, confirmed or followed result. A recovered PREPARED record is unsent only if the protocol proves no durable reservation. Invalid/unknown/prior-initialized missing state quarantines; preserve legacy history and old hold.
2. **Crash/cancel/timeout around admission (B5/B6).** Stop before reservation, after reservation but before fake handoff, after fake send with absent ACK. At most one fake send. MAY_HAVE_SENT survives restart and blocks replay even if the device might never have received it. No blind retry. Definitive pre-send rejection requires affirmative live-generation non-admission proof; preserve a durable tombstone and never infer it from missing ACK.
3. **ACK versus confirmed (B6).** Feed optimistic/cache state, ACK-only, mismatched role/unit/generation/fingerprint, stale sequence and late stale callback. No new send and none confirms. Independent fresh same-role post-admission evidence with exact ownership and binding may corroborate without an ACK; disagreement remains unknown until ownership or no effect is proven.
4. **Outcome save fails (B6).** Fake send once, then fail terminal save after observed success; cold restart from last admitted record must see unknown and deny replay. No diagnostic reports durable completion before save success. Repeat for a restore and retain its obligation. Compaction must preserve unresolved records and prevent renewed admission once bounded terminal audit is removed.
5. **User/legacy takeover before restore (B4).** Interleave an override, including a same-value manual command, while storage/reconcile is at a barrier. Recheck revision and ownership immediately before fake restore handoff; newer owner wins, zero restore sends. Offline, ambiguous or rebound targets remain visible but not executable. Verified still-owned restoration obeys limits, original typed undo and bounded restore reserve.
6. **Restart and lifecycle with unresolved claims (B5).** Pause/disable/unload/reload/remove/shutdown across barriers. Fence new decisions, drain or quarantine admitted work, prevent late old-generation callbacks from sending or confirming. Exercise older/unsupported, corrupt, missing-after-bootstrap, pending and terminal snapshots, atomic version-acceptance failures and compaction/replay. No automatic ownership or permission on startup. Reset/removal must not erase pending obligations. Wall-clock rollback/DST/reboot must not extend consent or allow duplicates.

## 5. Open proof points and decision gates

- **ADR-level disposition:** GO for A v2 and the B/C contract direction, conditional only on the normative durable-replay and conservative-admission semantics above being kept. Current authorization is to draft pure NC0.2 contracts/mocks; no adapter, storage schema/migration, write gate, HA service registration, control scheduler/lifecycle change, actual hardware work or release.
- **Unresolved storage proof:** atomicity and crash durability of the chosen existing abstraction (including partial writes, cancellation, rollback, schema/version upgrade/downgrade and genuine initial bootstrap), unique ownership index, safe bound on live memory/storage, compaction safety and replay tombstone eviction proof. Preserve legacy stores and histories. Do not equate application-save completion with hard-crash durability without evidence.
- **Unresolved control proof:** stable physical alias pairing and role-level evidence under multi-entry/legacy overlap, device-specific correlated readback and hardware safety/interlocks, native optimistic-state separation, typed restore for compound operations, pause fences under actual async lifecycle, scheduler responsiveness, budget and reserve handling. Mock adapter and zero actual services must be independently verified before any gate change.
- **Review requirements:** exact commit + native mock test inventory, old/missing/corrupt snapshot and storage-failure tests, restore/override cases, lifecycle and freeze/jump/reboot coverage, parity regressions with current blueprints, no unbounded task/queue growth, exact hosted CI+100% combined coverage and HACS/Hassfest/required gates. Owners: architecture/pure types, guarded gateway B, journal/recovery C, integration and independent review separate. The 63 existing tests do not satisfy these acceptance gates. Field recovery, outages and real pairing remain unverified; any future real equipment gate needs distinct authorization and field evidence, not merely green CI.

## 6. Isolated reservation specification

The test-side fake store specifies an atomic PREPARED reservation, including
its one-use consent claim and independently seeded owner. Its tests cover
pre-commit rollback, loss of a commit acknowledgment, and owner turnover.
The specification provides no evidence of real persistence, permission to write,
or dispatch safety.

## 7. Pure contract module boundaries

`native_control_shapes.py` owns roles, units, canonical identity, quantities, and
monotonic time. `native_control_observation.py` owns bindings and consistency
checks for observations and capabilities. `native_control_intent.py` owns
proposal and Ask consent matching. Put new contracts in their owning layer;
dependencies run from intent to observation and shapes, never in reverse.
`native_control_contracts.py` remains the compatibility facade and re-exports
the same public objects. Extracted modules must not import the facade.
None of these modules admits, persists, or sends a command.

## 8. First integrated mock admission

The integration fixture composes pure eligibility, exact scoped Ask consent,
independently selected capability limits, and the isolated single-writer
journal. Before any fake handoff, the journal retains the typed original value,
claims the nonce, and persists the simulated dispatch-risk marker. A new
acknowledged marker permits at most one synchronous fake handoff after current
ownership, evidence, and expiry are checked again. Legacy and external writers
block admission, including same-value takeover.

This slice is Ask-only at the fake admission boundary. Act scope comparison
does not admit commands. A fake ACK is not a readback, and unresolved work
retains its nonce and typed original across simulated restart. Correlated
outcome proof and a separately authorized typed restoration remain open.
This is not evidence of production storage durability or permission to write.

## 9. Correlated mock outcome and typed restore specification

The test-only endpoint distinguishes a transport acknowledgment, an admission
identity issued by the endpoint, and an independently selected later sample.
The journal pins the selected route, ownership fence, and limits at the risk
marker. Only a fresh sample linked to the exact admitted action can confirm
its outcome. A matching value alone is not evidence that the action ran.

Restoration uses the same fake dispatch boundary with its own scoped permit,
action identity, typed original value, and pre-handoff risk marker. A later
sample of the held value and an unchanged owner are required before handoff.
Only independent evidence for the restore itself can clear the active fence.
Consumed actions and consents remain recorded. Ambiguous results are not retried.

This specifies a scalar path under one process-local fixture lock. A
reconstructed in-memory snapshot is not a disk-crash, Home Assistant lifecycle,
device readback, or cross-process locking test. Compound roles, actual backend
qualification, and Act admission remain outside this slice.

## 10. Explicitly opted-in mock Act admission

The Act fixture uses a separate typed action claim, not an Ask consent or
restore permit. It reserves the exact prior value, ownership fence, resource,
and action in the same journal before using the existing fake endpoint. An
exact retry cannot acquire a second handoff permit. Restoring remains a
separately permitted action.

This test slice allows only absolute leaving-water temperature. It requires
fresh readiness and backtest evidence, explicit current opt-in, and evidence
that the operation fits while preserving the separately protected restore
reserve. The final guarded check rejects stale evidence and ownership changes.
A scalar cap value is not proof of safe enablement or restoration of a cap.

No production Act mode, readiness or budget rules, or executable capability
are enabled by this specification. File-backed restart and lifecycle proof
remain separate acceptance work.

## 11. Temporary-file restart proof

The existing test journal can use a bounded, typed temporary-file snapshot with
an explicit initialization marker and a cooperative writer lease. The fixture
writes a temporary sibling, syncs it, replaces the current file, and syncs the
directory before acknowledging a commit. Its tests distinguish a refused save,
an uncertain replacement, and a committed state whose acknowledgment was lost.
Fresh subprocesses read the same bytes without re-creating run-time permits.
Missing, invalid, or oversized origin and state evidence fences the fixture.

This tests selected process-reopen and injected-failure boundaries. It does not
prove power-loss durability, non-cooperating writers, the Home Assistant Store
or lifecycle, or eligibility to dispatch to an actual device.

## 12. Abrupt mock process-death cutpoints

The integrated fixture also exits a test-owned child abruptly before the
reservation commits, after the durable dispatch-risk marker but before the
fake endpoint, and after one independently counted fake handoff but before
journaling admission or outcome. A fresh process reopens the existing bytes.
Before reservation it sees the prior snapshot. After either marked exit it
retains the unresolved hold and action claim, cannot recover a handoff permit,
and neither repeats nor releases the action. The externally recorded fake call
counts are zero, zero, and one respectively.

This completes the tested scalar mock crash matrix only. It is not a power-loss
or Home Assistant runtime proof, a field qualification, or an authorization to
introduce a native production execution route.

## 13. Future legacy handoff and rollback (NC5 design only)

This contract does not add a service, writer, observer, stored setting, or
permission. NC0 stays default-off and no existing automation is enabled,
disabled, migrated, removed, or given to another owner. Explicit authority
below concerns a future change in **who may write this resource**, not a new
opt-in for automatic settings migration. Future rollout and physical
qualification are separate gates.

### Before a handoff

- Define the exact installation, physical actuator, typed role and complete
  affected alias/operation set. Independently establish their binding and
  current writer owner/fence. Home Assistant entity identity, state equality,
  a shared label or bridge receipt does not establish physical identity.
- Inventory the supported legacy and native writers, including indirect
  targets, user or external writes, versions, exact relevant input/settings
  and enabled state, plus queued work, pending holds, reservations and
  restore obligations. Compare the candidate topology and owner revisions
  against that inventory. An unrecognized writer, missing observation,
  unbound alias, incomplete scope, or retained or stale observation makes
  ownership unknown. A quiet event stream is not proof of exclusivity.
- While legacy configuration is unchanged, establish quiescence and the
  absence of overlapping unresolved obligations. Record a scoped, durable
  before-image: exact configuration and role-specific original, the
  canonical resource/owner/fence revisions and journal high-water mark.
  Preserve existing options, enable state, history, and unrelated entries;
  do not include unnecessary private values in evidence.
- A future handoff decision and future rollback authority must be explicitly
  scoped to that installation, role, owner and revision, with expiration
  and revocation. Neither carries an Ask, Act or restore grant to a different
  owner. Check the same facts again under the canonical claim and verified
  legacy exclusion before admitting anything. If the owner, source, scope,
  or observation changes, or an old writer cannot be excluded, stay off.
  The mock lease by itself cannot quiesce or exclude a legacy writer.

### Abort or rollback

First withdraw future admission authority, fence the prior generation, and
drain the worker, or retain its unresolved obligation if the outcome is
unknown. Reload, unload, partial transition, timeout, and late completion
do not restore a spent permit. Compare against current scope and state
before undoing or re-enabling anything.

| Point of failure | Allowed result |
| --- | --- |
| Affirmative proof that no send was possible, all relevant work is quiescent, and the same fence applies | Abort without inventing a write or a restore obligation. Preserve the existing legacy configuration and any still-applicable claims or tombstones. |
| A send was possible, proof is missing, or a worker/result no longer matches the current fence | Keep the exact pending hold and anti-replay evidence across reopen; expose unresolved. Do not retry, release, transfer ownership, restore blindly, or re-enable legacy based on silence. |
| Fresh independent evidence proves the exact current role/value is still owned and a separate typed restore grant and protected budget remain valid | A future bounded restore may use only the captured exact original and the current resource/owner/fence. Check authority and source again at the actual admission boundary. No generic inverse, inferred original, or use of a neighboring observation. |
| A newer independently selected causal observation proves the original and the exact durable journal completion was acknowledged | Release only that scoped hold, preserving replay protection. A transport ACK, optimistic value echo, or terminal bytes without the matching completion acknowledgment do not by themselves establish release. |

An authenticated same-value manual or foreign write is ownership evidence,
not proof the old owner still holds the resource. Rebound, stale, changed,
ambiguous, unsupported, or externally owned scope remains unresolved rather
than being automatically restored. Any later legacy reactivation is a
separate compare-safe transition: current verified ownership, unchanged
configuration or an authorized exact revision, and no overlapping pending
hold. If that cannot be shown, leave the original configuration intact and
report the blocker; do not make a best guess.

The offline evidence exercises a real Home Assistant registry rebind, an
installed legacy writer and hold, exact versus unrelated authenticated
manual intent, and guarded mock Act/restore behavior. Registry-to-resource
associations, the ownership evidence selector, readiness, journal, and
endpoints are fixtures. The tests do not establish exhaustive recognition
of custom or indirect writers, an installed observer or writer interlock,
physical pairing or readback, production storage durability, or a safe
real handoff or rollback.
