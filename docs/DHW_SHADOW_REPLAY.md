# Offline hot-water shadow replay

Compare the existing schedule against one preview plan without connecting to
Home Assistant or sending any commands:

```sh
python3 scripts/dhw_shadow_replay.py /path/to/recorded-day.json
```

This runs a **modeled comparison**, not an evaluation of savings already
delivered, a suggestion to change the setpoint, or permission to enable Act.
There is no automatic conversion from DCM’s tank history or diagnostics:
temperatures alone don't establish draw energy, standing losses, heating
power, or COP at the alternative hour. If these inputs cannot be established
from independent measurements or a documented calibration, omit that day
rather than filling the missing observations with zero. Keep any household
data local.

## Preparing evidence

Supply one JSON object. Use seconds elapsed from that day's local midnight,
not clock labels; on a DST change use 82800 or 90000 elapsed seconds as
appropriate instead of 86400. Choose a regular step of 60–900 seconds dividing
the day. Include a row for every interval from offset zero. Use the same
estimate of usable heat above the service-temperature floor at the beginning
of the day, and the same tank capacity above that floor, for both scenarios.

| Field | Usage |
| --- | --- |
| `evidence` | `recorded_day_inputs` for measurements/calibrated inputs; `synthetic` for an example only. |
| `duration_s`, `step_s` | Day duration and elapsed interval length. |
| `capacity_kwh`, `initial_kwh` | Usable thermal storage and beginning reserve. Neither is the total heat in the whole tank. |
| `normal`, `preview` | Explicit lists of reheat windows. Each item has `start_s`, `end_s` (exclusive) and `source` (`heat_pump` or `backup`). Use empty lists for confirmed no planned reheat. Windows must align with the sample grid and not overlap within a schedule. |
| `intervals` | Each row has `offset_s`, `draw_kwh`, and `loss_kwh` (thermal kWh), including measured/calibrated zero where appropriate. |
| `heat_pump_kw`, `heat_pump_cop` | In each row falling in either scenario's heat-pump window: measured/calibrated electrical operating power in kW and COP representative of that time, not thermal output or whole-day COP. |
| `backup_kw` | In every row falling in either scenario's backup window: resistive electrical input kW. No modeled automatic backup, gas or simultaneous heating; omit days that require those modes, or report only as synthetic. |
| `tariff_per_kwh`, `currency` | Optional per-row marginal import price and a day-level currency. Cost is omitted for both scenarios if any interval consuming electricity lacks a valid price or currency is absent. |

A small, runnable **synthetic** input:

```sh
python3 - <<'PY' > /tmp/dhw-shadow-example.json
import json

print(json.dumps({
    "evidence": "synthetic", "duration_s": 86400, "step_s": 900,
    "capacity_kwh": 5, "initial_kwh": 1, "currency": "EUR",
    "normal": [{"start_s": 3600, "end_s": 4500, "source": "heat_pump"}],
    "preview": [{"start_s": 7200, "end_s": 8100, "source": "heat_pump"}],
    "intervals": [
        {"offset_s": t, "draw_kwh": 2 if t == 10800 else 0, "loss_kwh": 0,
         "heat_pump_cop": 3, "heat_pump_kw": 4,
         "tariff_per_kwh": 0.1 if t == 7200 else 0.4}
        for t in range(0, 86400, 900)
    ],
}))
PY
python3 scripts/dhw_shadow_replay.py /tmp/dhw-shadow-example.json
```

## Reading the result

- Missing or invalid physical evidence returns `insufficient_evidence`, without
  comparative outputs (exit status 2).
- The model removes loss and serves draws before crediting same-interval
  reheating; use a finer grid if event ordering matters. It caps usable storage,
  models resistive backup at COP 1, and counts transitions into modeled active
  heating. These are **not measured starts**, and a zero means zero in the
  modeled schedule, not proof that the equipment never used backup.
- Increased modeled unmet thermal demand, more shortfall intervals, or lower
  end-of-day reserve takes priority over cheaper heating. The model only reports
  a cost-reduction verdict when service is not worse, end reserve is preserved,
  tariff evidence is complete, and modeled cost decreases. A service
  improvement is reported as such, separately from any price estimate.
- This is a one-day sensible-heat balance. Draw timing within a step,
  stratification, minimum run/pause timers, setpoint behavior, defrost, and
  device-specific fallback are not simulated. Use several representative days,
  compare the normal scenario with actual meter/comfort readings, and calibrate
  first; no result by itself establishes readiness for Act.

## Comparing several days

For a batch, supply `{"days": [...]}` with the same day objects and add a
distinct local ISO date, such as `"date": "2026-12-10"`, to each. Choose
representative days before seeing the forecast result. Keep synthetic
examples separate from any recorded-day evidence.

The report pairs both plans on each date, lists excluded dates and any
service regressions, and totals only the comparable days. It does not claim
overall savings when a day worsens service, data is missing, or currencies
differ. A tank diagnostic summary or a count of stored samples is not a
recording of draw timing and cannot fill those gaps.

### Prospective paired shadow comparison (#1704)

The Planner's recorded next-day comparison now freezes the currently selected
incumbent and ordered adaptive shadow candidate together, using the same
learning prefix. The observation cutoff is recorded
separately from issuance. Future-dated samples or refills cannot qualify at an
earlier cutoff; an observed source/configuration transition invalidates pending
predictions. Restart and retry use the first durably saved prediction, not a
new reconstruction. No historical paired results are invented for earlier
journal rows.

Each pair is judged only when the observation cutoff reaches the maturity
window, using the same complete, reconciled inferred draw labels for both
methods. Holidays, incomplete/crossing-midnight days and unreconciled draws
are not scored as comparable. A complete day with no detected draw is an
inferred negative, not proof of no tap use. The retained metrics remain bounded
and do not include event-level predictions. Counts of pending, missing,
unreconciled and unpaired days are visible in quality details. Dense histories are withheld
from the extra ordered shadow solve rather than truncated (at most 32 events
per day and 512 input events overall); the production predictor is unchanged. This is
software-only shadow evidence, not tap-meter precision, causal savings, or
physical commissioning; it grants no authority to alter the live predictor or
reserve/control gates.
