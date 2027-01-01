# Native manual extra-hot-water request (#1703, remaining stage)

**Historical design / release snapshot.** Retained for context; it is not the current v2 user guide or a statement of current readiness. See [current documentation](../CONTROL.md).

The native Extra automatic forecast can follow a verified schedule without
EMHASS when the independently signed mode limit exactly matches its target.
This does not make the legacy one-off queue a native writer. The manual button requires an admitted native Extra profile in Ask or Act.
Off, Advice and other strategies remain preview-only. A pending manual request
never belongs to the legacy dispatcher.

## Durable transaction boundary

The existing native fleet journal persists effects before service dispatch and
is on the same SQLite database as `dhw_one_off_v1`. A new native queue row must
carry a distinct source, request ID, exact route binding, native profile
revision, target entity, method, mode, start/end/deadline and bounded target.
No device permission is acquired by queuing. The enrolled native adapter still
checks the physical binding, independent live feedback, safety and budget;
Ask requires explicit approval of the temporary effect, including its bounded exact return.
Cancellation, completion or expiry restores the independently confirmed DCM-owned
change without a second approval. The same binding, independent readback, safety
gates and return reserve still apply; an offline HA or gateway cannot guarantee
physical restoration, so the durable pending ownership is retained for recovery.
For example, approving a verified 52 °C boost at 12:00 also permits DCM to
return that same setting before its 13:00 limit, or earlier on cancellation.
You do not need to be online a second time. No response to the initial Ask
means no forward command is sent; its existing 30-minute consent lifetime
does not extend the boost window. A known profile identity change expires an
unclaimed request immediately, freeing normal native planning. Temporary
missing controller evidence instead leaves it waiting until its deadline.

The `tank:oneoff:<id>:<start>:<end>:<target>` request key must be stored with
the native fleet journal transition. Capture a candidate only after normal
native enrollment admits the Extra profile; a displayed status or entity
name is not sufficient. A changed route, mode, profile revision, revoked
permit, deadline, stale data, competing writer, EMHASS tank link or hygiene
window invalidates the request. The legacy blueprint signal must never consume
a row with native source. The scheduled native signal must not start before
its revalidated window and must preserve the earliest start and hard deadline.

Only after all native gates and any Ask approval pass should the fleet's
existing `BEGIN IMMEDIATE` transaction claim the matching queue row and record
the native pending effect together. No new service dispatcher. Hold the queue
lock over the fleet send transaction and resynchronize the queue row afterwards
so a stale in-memory cancellation/replan cannot overwrite the durable claim.
If the pre-send fence changes after commit, never replay the claim: reconcile
or mark it unconfirmed until the journal proves its state.

Use the native fleet journal's exact request key, pending direction, count,
confirmed timestamp and recovery phase for progress, not the legacy
`tracker.state["held"]` map. Report Active only after independent application
readback plus observed DHW running; report returned only after independent
return readback. A cancellation is a request to return, not proof it has returned.
After restart, correlate the durable record with the journal before advancing.
Never restart a dispatched request after loss or replacement of its journal.
For an unclaimed request, any configuration-revision/authorization change
(including Stop and reauthorization) must expire it; if that evidence cannot
be established after restart, expire rather than silently requeue.

## Required acceptance before enabling the native manual button

- Fresh native-only profile, no blueprint or EMHASS; qualified and authorized
  Ask/Act, all mandatory safety gates. Off/Advise remains preview-only.
- Native ESPAltherma temporary target, P1/P2 boost and Onecta performance mode
  independently verified; same strict enabled/target/return capabilities already
  required for the respective route. A switch/mode command cannot impose an
  arbitrary numeric target or lower the unit's independently signed ceiling.
- Two simultaneous requests acquire one durable request and at most one
  application; cancellation, replan, changed target, changed profile, lost
  consent and stale telemetry between proposal and send never write.
- Crash before claim, after durable claim and before send, after send and
  before confirmation, while held, during return, and after return; no double
  dispatch and no lost recovery obligation. Real SQLite, HA service mocks and
  independently simulated readback for all paths; no live equipment operation.
- Defrost, hygiene, backup heater, native schedule, room/space heat ownership,
  native learned plan, EMHASS, and external/manual overrides have precedence.
  No changes to Daikin hygiene configuration and no catch-up past deadline.
- Localized Planner messages show preview, scheduled, Ask pending, waiting for
  independent readback, actually heating, return pending, recovery, expired,
  cancelled and satisfied only when the corresponding evidence warrants it.

This implementation attaches the claim to the native fleet transaction and
uses its independent readback and return state. Synthetic tests do not
qualify any actual physical installation: test each eligible adapter, native
schedule, reserve, observed tank response and fail-safe return on hardware
under separate supervision before describing unattended field behavior.
