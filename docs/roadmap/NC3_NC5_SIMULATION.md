# NC3 to NC5 offline replay

This is the simulated path for [#1086](https://github.com/elRadix/daikin_cycle_ml/issues/1086).
Run `bash scripts/check-nc-hardware.sh` from the repository test environment.
The script includes the diagnostic corpus, both P1/P2 captures, the hybrid
template, Onecta dumps, device states, archived YAML, card data, and the
EPRA database. The sample cases below describe which data each path uses.
Physical enablement and changes to real Home Assistant automations stay off.

## NC3 feature coverage

The inventory matches the SHA-256 digest, domain and path of seven current
automations, the P1/P2 script and five archived files. It resolves version
defaults, retains explicitly supplied values and copies entity references.
Inputs are data only. Each remaining dependency must match the chosen entry
and zone before comparison. Unknown content, duplicate controllers and
unsupported combinations defer. An Act default cannot confer authority.

| Function | What the replay verifies | What stays on the existing path |
| --- | --- | --- |
| Comfort Trim | [NC2](NC2_OFFSET_REPLAY.md) compares a single explicit Onecta number, one step and return. | Adaptive targets, other endpoints and live device control |
| Room start/stop and turnover | Compare manual dwell and temperature decisions with installed HA blueprints using mocked climate and quiet-mode endpoints. | Hardware policies, cap ownership and restore |
| Learning guard | Suppress decisions during learning. Run installed pause, resume and unknown-owner regressions. | Changes to other automations |
| Smart Hot Water | Pass supported targets, existing schedules, draws and reserve to the joint planner. | Disinfection, physical reserve verification and actuation |
| Solar Boost | Check remaining PV, peak clearance, battery readiness and available energy for the selected tank action. | Additional commands or duplicate solar allocations |
| Cheap Hours | Compare a proposed earlier space slot within room limits and recheck forecast revision. | Real heating schedules and comfort qualification |
| P1/P2 curve sync | Compare four main-zone readings with the installed script. The hybrid capture differs at the cold-weather water point, 33 °C observed and 35 °C configured. | Permanent field changes and offset resets |
| Hybrid pricing | Compare energy prices only for a supplied verified fuel boundary and COP. | Switching sources or inferring co-fire splits |
| Defrost | Withhold new decisions during defrost and preserve the original controller’s protections. | Forecast optimization and any change to equipment protection |

## NC4 comparison

The read-only scheduler uses the joint space and hot-water planner. A plan
expires with the sample, forecast, selected installation, manual override or
policy revision. It cannot allocate one slot to two demands. Native reheat
slots remain available when the hot-water function is disabled.

The held-out test selects a slot before scoring a different draw trajectory.
It compares import cost and foregone exports over the same windows and
checks terminal room temperature, arriving heat, tank reserve, starts and
unserved demand. It withholds a comparison on missing prices, unsafe
temperatures or unmatched endpoints. The example uses synthetic weather,
rates and draws. Unknown backup heat stays unknown. No measured savings
or field performance are implied.

## NC5 rehearsal

An eligible synthetic Comfort Trim owner goes through import, a private
backup, disable, verification, activation and optional removal. Independent
simulated persistence confirms deletion. Without deletion support the
disabled copy remains available. The fixture reopens SQLite at each
transition, records an action claim before dispatch, and tests a duplicate
after restart. During hot-water demand the trim step is withheld.

One simulated adjustment and its independent return use the NC2 journal.
Rollback fences the native owner, reconstructs the original where needed
and restores the prior enabled state. Unconfirmed readback, manual takeover
or unresolved restoration prevents legacy reactivation. Missing authority or
permissions leave the original in place.

Only the tested synthetic offset has a complete simulated round trip.
Other features remain advisory or inventory-only. No production migration
worker or hardware adapter is enabled. Real upgrade rollout still needs
verified device identity, per-role readback and restore, equivalent authority,
and supported HA permissions to preserve references and recover the original.
