# Pre-install Blueprint preview (#1004)

**Historical design / release snapshot.** Retained for context; it is not the current v2 user guide or a statement of current readiness. See [current documentation](../CONTROL.md).

The beta starts a read-only preview when it receives fresh, attributable
room, outdoor and target readings. It uses the installed integration's
normal room observation cadence, not card visits. The comfort trim also
needs a measured water target. A completed Home Assistant date needs at
least 12 distinct half-hour observations to count as an eligible **data
day**. This measures sample coverage: it does not imply continuous
coverage, actions or successful outcomes. The current date does not count
until it ends. An exact change to the preview's source, control binding,
configuration, target, thresholds or official blueprint revision restarts
that candidate's observation window.

The existing open-loop model for Room Start/Stop, Turnover Guard and
Comfort Trim remains a separate historical backtest. The other blueprints
do not have that comparable replay. A modeled backtest is not a prospective
measured score and cannot be substituted for an executed action. Beta
shows zero measured trial outcomes and does not transfer Act/Ask
qualification. Installing a blueprint leaves its existing readiness,
backtest, measured advice score and legacy safety gates unchanged.

## Next slice for exact-match reuse

Start with Room Start/Stop. Introduce a versioned decision-only helper
used by both the official blueprint and the pre-install preview. Resolve
the actual source and actuator ownership, room/setpoint feeds and their
units, normalized blueprint inputs including defaults, house tuning,
minimum on/off intervals, timing sources, weather and season restrictions,
competing controllers, defrost/DHW and frost guards before recording a
decision. The blueprint must still apply its independent write-time
ownership, stale input, arbitration, budget and consent checks.

Do not qualify reuse until offline golden traces show identical decision
and veto results through the **actual installed blueprint** and the
pre-install evaluator for matching revision/configuration. Include restart,
ambiguous actor binding, manual overrides, changed target and guard
thresholds, unavailable data, DST and multiple entries. Then qualify only
fourteen distinct prospective eligible dates with the existing measured
outcome scorer against validated reference dispatch. If no comparable
measured outcome exists, keep the trial as preview-only. A change to any
proof input, stale evidence, or uncertain ownership must refuse transfer;
a matching decision alone must not grant control or bypass any existing
gate. Never copy a score or manufacture an equivalent action.
