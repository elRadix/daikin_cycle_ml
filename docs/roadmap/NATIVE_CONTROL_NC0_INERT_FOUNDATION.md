# NC0 inert foundation: staged extraction and acceptance

**Status: proposed.** Review baseline: beta
`9e589244f361539db1e93ba317e93fbc4978d0b6`.
This supplements the [NC0 ADR](NATIVE_CONTROL_NC0_ADR.md) and tracks
[#1087](https://github.com/elRadix/daikin_cycle_ml/issues/1087) under
[#1086](https://github.com/elRadix/daikin_cycle_ml/issues/1086).
It is not a formal acceptance, activation, or rollout decision.

The integrated scalar simulation exercises scoped authority checks, reservation,
a single fake writer, independent readback, typed restoration, restart recovery
and abrupt process exit. The crash fixture counts zero, zero and one fake
calls at the three cutpoints independently of the journal. This does not
establish actual Home Assistant lifecycle behavior, equipment ownership,
power-loss durability or hardware qualification.

## 1. Extract the contracts first

- The admission boundary compares the exact independently selected request
  and current authority at RESERVE, MARK and FINAL. FINAL additionally
  requires the exact fresh marker for the reserved action. The decision is
  consistency or denial, never a dispatch permit. Reuse the existing pure
  policy, typed scope and observation shapes.
- The journal boundary defines versioned revisions, exact resource/owner
  preconditions and disjoint Ask, Act and restore claims. Differentiate
  acknowledged commits, known not committed, and unknown. A duplicate,
  missing/corrupt known lineage, or ambiguous commit cannot create a fresh
  permit. Unresolved holds and anti-replay claims remain pinned.
- The existing facade, all legacy effects and public compatibility exports
  stay unchanged. These pure contracts do not import Home Assistant,
  register runtime features, or implement a second journal.

The gateway/contract lane owns the admission boundary; the persistence lane
owns the journal contract. Independent tests own separate files. The
architecture lane owns this document; the legacy lane owns the writer
inventory. Integration must not make any shared file multi-writer.

## 2. Package one inert orchestration path

Move reviewed sequencing into one reusable, unregistered gateway. Mocks
delegate to it rather than implement a second sequencer. Inject journal,
admission, evidence and endpoint ports; only test fixtures instantiate the
endpoint. No default writer, concrete backend, scheduler, configuration,
startup integration, production caller or arbitrary service payload.

The unregistered package sequencer is exercised through the existing inert
fixtures. The composition test uses the journal comparison and direct
receipt at MARK, and the boundary comparison against the locked row at
FINAL. Reservation and separately authorized restoration retain their
existing fixture paths. This does not qualify Home Assistant Store
durability, equipment ownership, authority or physical dispatch.

Reserve PREPARED atomically with the typed original, exact claim and the
in-flight resource. Persist DISPATCH_RISK before any admitted fake handoff.
Recheck permissions, exact scope, owner and generation, lifecycle, time and
protected restore reserve immediately before the handoff within the same
authoritative guard. No asynchronous gap between final check and admitting
the inert endpoint. Make that handoff non-reentrant and one-use; an existing
or unknown marker cannot grant another attempt. The Ask claim must be held
by the exact action, not merely appear unconsumed.

A receipt is not readback. Confirm only independently selected, causal,
fresh evidence for the exact endpoint and revision. Restore via separate
authority and a current exact hold. Stale evidence, permission revocation,
manual or legacy takeover (even at the same value), and ambiguous ownership
keep the outcome unresolved rather than reverting blindly.

## 3. Qualify offline Home Assistant lifecycle and storage

Exercise real Home Assistant setup, reload, unload, shutdown and cancellation
in offline fixtures with fake endpoints only. Check missing/corrupt or
unknown storage, interrupted transactions, prior database isolation and
same-actuator alias contention across entries. Fencing a lifecycle
generation must not count as a committed journal outcome.

Do not use the unmodified Home Assistant Store as an authoritative pre-send
acknowledgment. In 2026.2.3 the Store can
[defer writes during shutdown](https://github.com/home-assistant/core/blob/2026.2.3/homeassistant/helpers/storage.py#L441-L457),
[return pending data](https://github.com/home-assistant/core/blob/2026.2.3/homeassistant/helpers/storage.py#L320-L348),
and [return without writing in read-only mode](https://github.com/home-assistant/core/blob/2026.2.3/homeassistant/helpers/storage.py#L544-L567).
Verify committed state from a fresh process, not the same Store instance.
Validate the acknowledgment contract independently:
a positive result identifies the exact committed origin and revision; a
known failure means no commit; cancellation or uncertain results require
read-only reconciliation and never reissue a permit. Prefer existing
repository storage/lifecycle primitives where they can prove the contract.
Do not add a competing database architecture or claim power-loss guarantees.

The mock file journal uses the same private bounded atomic byte helper as
the unregistered snapshot-worker candidate. The worker tests establish
single-operation fencing, no queuing, and no late acknowledgment after
stop or cancellation. The injected worker and its external lease must
drain before another owner can reopen. The offline two-entry test supplies
generation evidence to fake ports manually; it does not wire native
behavior into Home Assistant's lifecycle or qualify a deployed store.

An offline PREPARED-only fixture now runs the same reservation planner and
exact prior-bytes check through Home Assistant's executor under the same
test-owned lease. Cancellation, changed owner and a lost acknowledgment
fence the attempt. It creates no marker or handoff permit. Separately
authorized mock restore also uses the shared sequence; a final-selector
failure retires that exact volatile permit without changing the durable
hold. Neither test registers a lifecycle listener or an equipment route.

The detached executor fixture also exercises MARK through the existing
lease, worker and extracted transition planner. The exact risk row can
persist despite an uncertain result, and reopening it still cannot grant
an allowance. The MARK-only fixture does not call an endpoint.

A separate Ask-only composition invokes the existing fake endpoint once,
using a live direct MARK acknowledgment and exact bytes from the same
protected lease. The allowance is bound to the owning loop and task and is
consumed before final synchronous reselection. Lost acknowledgment,
cancellation and offline HA reload with an explicitly injected fence
produce no fake call. Freshly reopened risk rows remain unresolved and
obtain no allowance. Transport receipt still is not readback; this test
does not persist admission or wire a native lifecycle listener.

Additional offline tests register test-owned callbacks on actual HA entry
unload and stop-event delivery. They fence before the blocked executor
returns, without disturbing another entry or allowing another fake call.
These callbacks are not part of integration setup or proof of full HA
shutdown. One shielded fixture close remains tracked through caller
cancellation; the lease is not released merely because a waiter leaves.

With explicit opt-in, the offline Ask fixture can persist an admission
event from the independent synthetic endpoint after its one counted call.
The exact spent attempt is verified separately from the transport result:
an acknowledgment alone leaves DISPATCH_RISK, and loss of durable
acknowledgment cannot authorize a retry. ADMITTED is not CONFIRMED, does
not release the hold, and cannot authorize restore. An offline registry
test separately verifies that a missing selected role is not borrowed
from a sibling bridge and that routing is not physical pairing.

Detached confirmation requires a later independently issued observation
with the same causal admission, binding, owner and live lease, typed value
and limits, and both a strictly later sequence and time. Confirmation
retains the hold; it does not issue, release or authorize any command.
A bounded fixture stress case verifies one active worker across sixteen
contenders, with no eviction of unresolved rows when capacity is reached.
This is a deterministic offline bound, not a production resource benchmark.

## 4. Specify compound roles without enabling them

A tagged union bounded in members and serialized bytes must distinguish
absolute and relative targets, an
ordered and typed curve vector, DHW schedule versus immediate boost/target,
and numeric power cap versus enable state. Preserve each requested and
independently selected original member, units, selected resource and mode, and an explicit
unknown/unsupported state. A relay demand is not observed compressor state.
Represent incomplete or ambiguous compounds for diagnosis, never admit them
through the scalar gateway. A compound value is not evidence that the device
can apply it atomically. For any future qualified adapter, a failed or
partially observed compound change requires a retained restoration
obligation, not a generic inverse write. There are no compound dispatches
at this stage.

The pure compound comparator now checks exact requested and original
shapes, including explicit false, zero and empty values. It cannot confirm
physical endpoint pairing, hardware limits, dated DST behavior or execution.

## 5. Acceptance checklist evidence

| Boundary | Evidence required |
| --- | --- |
| Pure types | Preserve facade imports and results. Reject stale, substituted, unsupported, or wrong-epoch evidence. Unsupported compounds cannot reach a scalar fake endpoint. |
| Ownership | Verified aliases share one actuator fence; separate resources do not collide. Unknown physical identity, existing holds and unqualified legacy writers veto admission. |
| Authority | Competing Ask, Act and restore attempts admit at most one exact valid fake call. Duplicates, revocation and exhausted protected reserve never produce a second call. |
| Persistence | Failure, missing/corrupt state and restart either retain prior bytes or record unresolved risk. Never synthesize a handoff, claim, or release when evidence is missing. |
| Readback and restore | Optimistic state, transport receipt and same-value external takeover are insufficient. Retain the exact independently selected original and correlate a separately authorized restore. |
| Lifecycle and bounds | Actual offline HA fixtures cover lifecycle and prior database compatibility. Measure event-loop responsiveness, storage, task and resource bounds across entries. Never evict unresolved obligations. |
| Zero live path | Exact source and fixture checks show no newly registered service, arbitrary service dispatch, enabled execution, migration, production storage wiring, or change in legacy defaults/readiness. |
| Final review | Independent acceptance matrix, exact integrated commit, all hosted checks and full combined statement/branch coverage. Record blockers and qualified scope in #1087. |

Unqualified device, backend and firmware combinations stay read-only and
are tracked under the existing capability and binding issues. NC1 is
backlog only until formal NC0 acceptance. No physical writes, real
equipment qualification or cutover are part of these offline fixtures.

## Consolidated NC0.1 architecture decision

This section consolidates the design for the original NC0.1.3 criterion
in [#1087](https://github.com/elRadix/daikin_cycle_ml/issues/1087),
with evidence aligned to beta `acc8d4e`. It is not acceptance of the
implementation or of [#1086](https://github.com/elRadix/daikin_cycle_ml/issues/1086).
The original checklist and exact-CI evidence matrix remain the acceptance
record.

### Identity, installation and typed contracts

Key ownership by the verified installation and canonical physical
component or mutex group, not by an HA entity ID, adapter name, model,
MQTT prefix, or config entry. Select a separate exact endpoint binding:
backend, stable registry/config entry/device/channel, role, capability
fingerprint, and version. Two entries or aliases verified to reach the
same actuator share one canonical owner. Ambiguous pairing, collision,
duplicate route or unknown overlap fails closed. Keep coupled plant,
space heating, tank, and caps in conservative installation interference
scope until narrower exclusions are proven. Unsupported or incomplete data
stay read-only, with no cross-installation fallback.

Versioned immutable contracts distinguish absolute LWT from offset, DHW
target from boost or schedule, cap value from enable, and relay demand
from compressor observation. Keep requested, observed, exact original and
restore operations separate. Evidence uses independently selected current
binding, roles, units and limits, coherent source revision and sequence,
and monotonic lifecycle epoch/expiry; wall time is audit only. Match
does not prove provenance or grant permission. The weekly schedule shape
does not establish dated DST behavior; compound equality is neither an
atomic actuator command nor hardware qualification. Existing planner
and ML behavior remain authoritative for physics.

### Authority, scheduler and ownership

The default is detached and read-only. Off and Advise never gain a native
write path. Ask requires exact one-use consent bound to the current
proposal, principal and expiry. Act requires separately scoped explicit
opt-in, qualification, readiness, backtest and current guards. Neither
substitutes for the other or for independently selected restoration
permission. A future Apply Once operation must meet the same scoped
requirements; this decision does not add that route.

One canonical claim and one protected lease participant serialize attempts.
One bounded off-loop worker slot refuses rather than buffers competing or
reentrant operations. Do not await under the final ownership guard. The
mock final reselects exact owner, lifecycle fence, endpoint and capability,
policy, budget including protected restore reserve, and legacy conflict
facts. It burns a one-use allowance before calling the inert endpoint
synchronously. Equal values do not erase ownership change. No automatic
starts or public service are implied.

### Persistence, lifecycle and recovery

Use a single private stateless byte mechanism: bounded reads, sibling
temporary write, file fsync, atomic replace, and directory fsync. Combine
it with one protected cooperative lease and one versioned journal lineage
per ownership namespace. Do not create a parallel database or replica
writer. A clean directly correlated response for the expected revision,
plus exact full row, claim and lease/epoch validation, can acknowledge a
commit. A reread cannot upgrade a missing acknowledgement or create an
allowance. HA Store pending reads, deferred saves, and stopping/read-only
returns are not commit acknowledgements. No authoritative runtime Store
is qualified by this design or its fixtures.

Persist exact intent and typed undo before marking risk. DISPATCH_RISK
means possible send, not actual send. Only an independently selected
causal event can establish admission and a separate, later causal
observation can confirm state. Transport acknowledgement, optimistic
value, and same-value external takeover are not confirmation. A restore
has its own permit, protected reserve, original/held readback and causal
proof. Only known owned completion may release a hold.

Fence new work at pause, disable, unload, remove and shutdown. Invalidate
the stale generation, drain the actual worker and shield the single close
before allowing a new participant. Reopen can inspect but cannot inherit
an allowance. Missing known state, unknown schema, corruption, exhausted
bounds, possible write or late reply quarantine rather than reseed or
replay. Compact terminal audit without dropping durable anti-replay
fences; unresolved obligations are not evictable. Temporary file and
child process fixtures establish scoped restart/failure behavior, not
power-loss guarantees, external writers ignoring the lease, or full
production HA shutdown.

### Legacy coexistence and trade-offs

Preserve installed blueprints, template inputs, cards, service behavior,
history and settings. Existing direct, indirect and manual writers do
not participate in the mock lock; an absence of observed competing calls
is not evidence of exclusive ownership. A conflicting or unknown legacy
path blocks native eligibility. Do not silently migrate, disable, or
retire it. Future handoff and rollback require verified exclusive
ownership and independent review.

The unregistered package contracts, sequencer and private byte worker
are reusable. The offline executor adapter, selected authority facts,
protected fixture lease and fake endpoint are test-side. Actual offline HA
unload and stop-event delivery improve lifecycle evidence, but are not an
installed lifecycle participant, full shutdown, qualified authoritative
storage, hardware qualification, or a physical route. Single-slot refusal,
conservative grouping and quarantine trade throughput and convenience for
bounded behavior. If evidence becomes insufficient, preserve user and
legacy behavior and expose the unresolved hold instead of guessing.

Formal implementation acceptance still requires the original checklist
crosswalk, exact reviewed tree and CI, legacy parity and effective-input
replay, model- and role-specific refusal evidence, integrated offline
lifecycle/restore failure tests, and measured task/queue/byte/resource
bounds. This decision does not open NC1 or real physical execution.

### Additional offline restore and takeover evidence

The detached scalar restore fixture reselects an independently earmarked
mock reserve, exact restore permission and a newer held-state observation
before recording risk under the same lease. Only the original successful
marker can create the distinct one-use restore allowance. It is burned
before a synchronous fake handoff. A separate exact independent event can
record restore admission; admission still does not release the existing
hold or prove restoration. A matching scalar with a changed owner is not
evidence of continued ownership. The offline HA legacy fixture separately
tests an authenticated same-value event on one exact entity: it retires
only that entry's hold and does not send an additional restore call.
This does not prove indirect writer detection, an actual shared hardware
alias, a deployed control path or the broader legacy criterion.

The completed *scalar test fixture* releases its hold only after the latest
independently selected observation of the exact admitted restore sees the
typed original value. It does not call the endpoint again. A lost
acknowledgement may leave a terminal row on disk; that result is unknown
to the old participant, and reopen quarantines that resource from new
authority. The relevant claims remain recorded.

The inert entry scope comparison can only stop evaluation or defer to the
existing policy. Missing entry data defaults off when global running is
known, an independently selected global pause wins, and stale or missing
pause evidence cannot enable work. Its enum-only hold inspection neither
scopes nor releases a hold. This does not wire runtime settings, diagnostic
export, or pause and release into Home Assistant.

### Pure precedence and bounds (NC0.2.3)

The entry veto depends on the admission-mode enum and observation/shape
checks. The admission policy uses the compatibility facade to reach intent,
observation and shape checks. Intent depends on observation and shapes;
observation and compound checks depend on shapes; the mock backend check
depends on observation and shapes. Those pure leaves use standard-library
types and math, explicitly selected data, and injected monotonic stamps.
They do not read HA, a global clock, storage, hardware, Planner or ML.
The existing Planner and ML own the physics; this evidence does not
introduce a dependency, optimizer, or second policy implementation.

A current global pause vetoes any entry. An unavailable, stale or
mismatched global state cannot permit further checks. A matched current
entry only defers to the existing policy. Exact binding and known
exclusive mock ownership are independent checks; a matching grant does
not override them or any failed guard. Within scalar policy, malformed
context is rejected and OFF exits before proposal checks. After exact
proposal and mode checks, ADVISE remains non-executable. Ask or Act
requires seven distinct typed guards. The canonical reporting order is
pairing, exclusivity, readiness, comfort, OEM safety, dwell and budget.
Within each guard, an invalid binding or revision precedes staleness;
then unknown or blocked evidence vetoes. This order chooses the first
reported reason, not which veto to obey, and never enables a mode
fallback.

Guard length is checked before walking seven members. Compound shapes
cap bindings at two role endpoints, curves at 2–16 knots and weekly DHW
at seven days and 56 total slots. Cap legs retain explicit units and
enable; relay demand remains distinct from compressor state. Unknown
or inconsistent observations do not acquire capability. Scalar
identity, quantity and time inputs have bounded shape checks.

The pure precedence matrix uses the published projections under
pause, stale or unknown state, writer conflict and competing guards.
For both Ask and Act it checks every pair of distinct guard kinds under
conflicting blocked, unknown and stale evidence and reverses the input
order. Dedicated scalar and compound suites cover shape bounds and
refusal. This does not establish qualified hardware, truth of the
selected evidence, a runtime scheduling order or physical permission.
