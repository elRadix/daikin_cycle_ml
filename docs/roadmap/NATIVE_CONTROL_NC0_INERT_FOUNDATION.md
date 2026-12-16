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
