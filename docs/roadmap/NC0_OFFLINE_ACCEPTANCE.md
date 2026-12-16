# NC0 offline acceptance review

[Issue #1087](https://github.com/elRadix/daikin_cycle_ml/issues/1087) records the disposition, reviewed revision, hosted runs and inventory. This review covers the [inert foundation](NATIVE_CONTROL_NC0_INERT_FOUNDATION.md) on beta. The maintainer assigned review to the implementer and waived a separate reviewer. This is a self-review. It does not certify equipment or enable a subsequent phase.

## Execution boundary

The synthetic routes are Ask and Apply Once for a DHW target and explicit Act for absolute leaving-water temperature. Restore has its own permit. The fixture accepts typed requests, selects its own endpoint, and emits only a typed mock envelope. The simulation owns the clock, identity, writer catalogue, readiness, backtest result and budget. No code in the integration imports the harness. No HA setting, service, automation, adapter or journal is installed by this work.

An entry policy defaults to Off. Only a selected version, entry, owner, mode, revision and route can reach the existing decision policy. A session retains the first owner of a mock resource, including after retirement. Global pause fences all attached leases. Restart requires separate selection and recovery. No callback can unpause an old lease. Public fixture status exposes counts, pause and schema only. A missing live view means unknown. Release remains a separately protected operation.

## Original acceptance criteria

File names below identify suites under `tests/`. The short names in the table use the prefix `test_1087_nc0_` unless a full name is shown.

| ID | Evidence and review conclusion |
| --- | --- |
| NC0.1.1 | [Writer inventory](NATIVE_CONTROL_NC0_LEGACY_WRITERS.md) and `writer_inventory` cover shipped writers, consumers and ownership. |
| NC0.1.2 | [Baseline guarantees](NATIVE_CONTROL_NC0_BASELINE_GUARANTEES.md) and archived room, trim, cap and DHW replays distinguish observed behavior from unsupported capabilities. |
| NC0.1.3 | The [consolidated ADR](NATIVE_CONTROL_NC0_INERT_FOUNDATION.md) specifies identity, lifecycle, persistence and fallback. The mock path retains its restrictions. |
| NC0.2.1 | `test_native_control_contracts.py`, `test_native_control_journal_contract.py`, `live_lifecycle` and `apply_once_recovery` link the selected versioned data to a scoped V2/V3 record, terminal reason and UTC audit time. Only monotonic evidence controls expiry. |
| NC0.2.2 | `alias_ownership_deadline`, `registry_rebind_during_final`, `onecta_absolute_lwt_evidence`, `cap_pair_evidence` and `compound_restore` reject substituted roles, aliases and unselected routes. Physical equivalence is an explicit fixture input. |
| NC0.2.3 | `pure_precedence` and `entry_session` exercise deterministic precedence, including 189 guard pairs for each of three authorization paths. |
| NC0.3.1 | `entry_session`, `selected_gateway`, `alias_ownership_deadline` and `installed_legacy_act_conflict` connect scope, reservation, final selection, single ownership and writer vetoes. Separate journals cannot acquire an alias in the same session. |
| NC0.3.2 | `selected_gateway`, `apply_once_recovery`, `detached_act_gateway` and `test_1087_native_mock_gateway_act.py` cover Off, Advise, one-use consent, distinct claims and explicit Act qualification. |
| NC0.3.3 | `entry_session`, `selected_gateway` and `restore_manual_takeover` check dwell, comfort, safety, readiness, stale inputs, operation cost and the protected restore reserve. |
| NC0.3.4 | `test_1087_native_mock_endpoint.py` and `selected_gateway` constrain admitted routes and reject arbitrary payloads. There is no physical service translator. |
| NC0.4.1 | `preinvoke_durable_intent`, `scoped_cold_inspection` and `mixed_journal_retention` preserve typed originals, claims and obligations under failure and capacity pressure. |
| NC0.4.2 | `ha_optimistic_readback`, `latest_ask_readback`, `detached_act_confirm` and `apply_once_recovery` require the latest independent causal sample. No transport reply or cold inspection proves completion. |
| NC0.4.3 | `compound_restore` preserves an entire curve, cap plus switch, or zoned weekly schedule. Signed offsets use delta units. Only supported scalar mocks may attempt a restore. Missing evidence, external ownership and unsupported compounds cannot cause an inverse write. |
| NC0.4.4 | `apply_once_recovery`, `offline_startup_holds`, `ha_shutdown_deadline`, `ha_admission_deadline` and `ha_close_deadline` cover interruption, worker drain and read-only recovery. Automatic retries are zero. |
| NC0.5.1 | `installed_legacy_act_conflict` runs archived Trim with two pre-v14 databases. `legacy_direct_dhw_release`, `legacy_dhw_restore`, `legacy_cap_refresh`, `legacy_room_parity` and `test_1159_legacy_ask_retrigger.py` exercise published interfaces. |
| NC0.5.2 | `writer_coverage`, `installed_legacy_writer_guard` and `offline_ha_takeover` veto active, unknown and same-value external writers. No automatic handoff occurs. |
| NC0.5.3 | `entry_session`, `two_entry_legacy_coexistence`, `previous_db_preservation` and `scoped_legacy_schedule_release` check default-off policy, pause, scoped release, redaction, prior rows, advice and options. |
| NC0.6.1 | The full suite, model compatibility check, four-shard inventory, local Chromium replay and bounded two-entry exercise supply the integrated matrix. See the linked issue for the run-specific results. |
| NC0.6.2 | The state review below pairs every commit with the allowed calls. HA event listeners check zero unintended service calls. Historical blueprint calls terminate at explicitly mocked services and have exact call counts. |
| NC0.6.3 | Maintainer-delegated self-review covers the combined tree. The final disposition and any exceptions belong to #1087. No independent sign-off is claimed. |

## State transition review

Each row describes a durable commit. The count is the maximum cumulative mock invocations when interrupted at that commit, including a possible restore. No physical invocation is allowed.

| Step | Persisted fact | Mock calls | Consequence of interruption |
| --- | --- | ---: | --- |
| 1 | Original and claim prepared | 0 | Never derive a permit from prepared bytes. |
| 2 | Dispatch risk marked | 0 | A lost acknowledgement leaves possible risk. Never replay it. |
| 3 | Causal admission recorded | 1 | Await an independent reading, including if transport timed out. |
| 4 | Held value confirmed | 1 | Preserve the obligation. Require current ownership, a fresh held value and a new permit. |
| 5 | Restore prepared | 1 | Retain both claims. No borrowed command consent. |
| 6 | Restore risk marked | 1 | Recheck the latest value, ownership and reserve before the optional second call. |
| 7 | Restore admission recorded | 2 | Require independent readback of the exact original. |
| 8 | Release recorded | 2 | Retain the tombstone. Cold bytes cannot reconstruct the lost live acknowledgement. |

The recovery matrix interrupts all eight transitions on failure before commit, lost acknowledgement, a fence, entry reload, unload, disable, removal, HA stop event and global pause. Separate core-shutdown tests exercise actual cancellation deadlines. Replay spans both Brussels DST transitions and a backwards wall-clock change. A recomputed checksum cannot legitimize overlapping, reversed or missing transition revisions. The revision check allows unrelated interleaved commits.

## Bounds and residual risks

The session is capped at the journal row limit. Each lease has one worker slot and refuses competing work without a queue. The two-entry test holds both slots, tries 256 more requests, schedules 16 loop callbacks, checks for extra tasks and verifies bytes before and after read-only inspection. It measures local CPU and storage without assuming a hardware latency guarantee. Unresolved rows are never evicted.

A hard crash may leave an unresolved obligation indefinitely. An offline device cannot be restored by this code. File locks, mock pairing, qualified limits, simulated readiness and synthetic timing do not establish controller behavior in the field. The local weekly shape has no dated execution semantics. [#1072](https://github.com/elRadix/daikin_cycle_ml/issues/1072) and [#1074](https://github.com/elRadix/daikin_cycle_ml/issues/1074) own model and backend qualification. [#1086](https://github.com/elRadix/daikin_cycle_ml/issues/1086) owns future runtime integration, field validation and migration. Keep unsupported combinations blocked and existing automations unchanged.
