# Planner card v2.0: capability audit (#672 Phase 0)

**Historical design / release snapshot.** Retained for context; it is not the current v2 user guide or a statement of current readiness. See [current documentation](../CONTROL.md).

The Planner card is advisory only. It never calls a climate, water heater
or number service. Its Settings tab writes integration options only,
through `daikin_cycle_ml.set_card_settings` (administrators; the same
ranges as Configure; saving reloads the integration). This audit lists
what the backend supports, so the card shows no control that does nothing.

Sources: `card_setup.py` (`FIELDS`, `CARDS["planner"]`), `plan_builder.py`,
`engine/day_plan.py`, `dhw_usage` sensor (`engine/dhw_*`), the
`savings` and `heat_cost_total` sensors.

## 1. Settings the card may edit

All are integration options. Unset = the default in the last column.

| Field | Configure step | Range | Default | What it changes |
|---|---|---|---|---|
| `plan_preheat_k` | Energy | 0 - 3 K, step 0.5 | 1.0 | How far above the room target the house plan may preheat (new in #672) |
| `plan_coast_k` | Energy | 0 - 2 K, step 0.5 | 0.5 | How far below the room target the house plan may let the room cool (new in #672) |
| `capacity_limit_kw` | Energy | 1 - 25 kW | P1 month peak | The heat pump's planned power cap |
| `energy_import_price` / `energy_export_price` | Energy | entity | auto-detect | Price inputs |
| `price_factor` / `price_adder` | Energy | 0.5 - 3 / -0.5 - 1 | 1 / 0 | Tariff formula on the price sensor |
| `solar_share` | Energy | proportional / hp_first | proportional | Green share rule |
| `battery_target_soc` / `battery_target_hour` | Energy | 10 - 100 % / 0 - 23 h | 100 / none | Solar plan battery target |
| `energy_tank` | Energy | 0 - 1000 L | auto / 180 L | Tank size for the hot water model |
| `weather_entity`, `indoor_temp_sensor`, `outdoor_sensor_entity` | Home profile / Device | entity | none | Forecast and room inputs |

`plan_preheat_k` and `plan_coast_k` replace the constants
`day_plan.BAND_HI_K` (1.0) and `BAND_LO_K` (0.5). With both unset the
plan is identical to before (`test_672_planner_settings.py::
test_default_band_is_unchanged`).

### Profiles

The profiles only set these two fields. The card derives the active
profile from the values; nothing else is stored.

| Profile | `plan_preheat_k` | `plan_coast_k` | Effect |
|---|---|---|---|
| Maximum comfort | 0.5 | 0.0 | The room never drops below the target; small preheat |
| Balanced | 1.0 | 0.5 | Today's behaviour (the defaults) |
| Maximum savings | 2.0 | 1.0 | More heat stored in cheap or sunny hours, deeper coasting |
| Custom | any other pair | | |

The before / after preview shows the band (target - coast to target +
preheat). The modelled saving of a new band is known only after the
next plan (every 15 min after the reload); the card says so.

## 2. Read-only values

| Value | Source | Why read-only |
|---|---|---|
| Room target | `resolve_room_setpoint`: `room_setpoint_entity`, else the controller RT setpoint, else `ref_indoor_c` | The integration does not write setpoints |
| Hot water setpoint | `dhw_usage.setpoint_advice.setpoint_c` / `setpoint_source` | The unit's own setting |
| Hot water advice (needed temperature) | `dhw_usage.setpoint_advice.needed_c` / `reason` | Advice only |
| Disinfection (legionella) schedule | `dhw_usage.schedule.legionella` | The unit's own schedule |
| Next reheat, moves | `plan.actions` (`dhw_reheat`) | Advice; acted on only by the Smart hot water blueprint |
| Comfort penalty, minimum saving, preheat threshold | `day_plan` constants | Algorithm internals, not user settings |
| Heat pump planning power | `plan_builder.DEFAULT_HP_KW`, capped by `capacity_limit_kw` | Model value |

## 3. Not available (omitted, never faked)

- Per-hour manual overrides of the plan.
- Writing the room or hot water setpoint, or switching modes.
- A separate quiet / night window for the planner.
- Saving per profile: there is one band at a time.

## 4. Data per tab

| Tab | Data |
|---|---|
| Today | `plan` (next, actions, price, t_out, house, saving_cost), `cycle_state`, `heat_cost_total` |
| Plan | `plan.actions` with `basis` (modelled / measured), price and outdoor per hour |
| Hot Water | `dhw_usage`, `plan.tank` / `tank_plan`, `plan.actions` (`dhw_reheat`) |
| Savings | `savings` (modelled, measured, counterfactual per period), control ledger rows, `heat_cost_total` (kept separate) |
| Settings | `get_card_setup(card="planner")`: fields with value, default, range, labels; checks; rules |

Legacy `default_tab` values: `actions` opens Plan, `water` opens Hot Water.

## 5. Status

| Phase | Result |
|---|---|
| 0 | This audit; the band as two options (`1da21f7`) |
| 1 | Card shell and Today (`9402051`) |
| 2 | Plan, Hot Water, Savings (`da4a09c`) |
| 3 | Settings (`9c4a0d4`): fields of section 1 in six groups, profiles of section 1 on the two band fields only, draft / Save / Cancel / Reset, admin save, read-only for other users |
| 4 | Card README, screenshots, docs |
