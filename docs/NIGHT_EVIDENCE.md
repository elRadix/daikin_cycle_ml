# Night heating diagnostics

Download the integration diagnostics to compute night_evidence on demand. No
label means no history read. Labels are entity labels in Home Assistant.
Use label IDs beginning with dcm_ followed by the lowercase DCM config entry
ID, an underscore and one suffix from the table. Use the actual label ID.
For example, use dcm_abc_unit for entry abc. Each signal needs its own entity. Duplicate bindings stop the report.

| Suffix | Entity and unit |
| --- | --- |
| unit | Cumulative compressor starts |
| compressor_running, heating_active, dhw_active, defrost_active | On/off binary sensors |
| compressor_starts_today | Native daily starts |
| buh_w, buh_kwh | Reported heater watts and metered daily kWh |
| lwt, rps | Measured supply °C and compressor revolutions per second |
| offset | Applied water offset in K |

Use a consistent local time zone and ensure Recorder retains the relevant
entities. The report covers today so far and the preceding seven local calendar days.
It is computed on demand in the downloaded diagnostics JSON (`night_evidence`),
not by a nightly job. Only the listed equipment signals are queried. It is
separate from the Planner’s accepted-night learning progress, does not train
the room model, adds no sensors and issues no hardware commands.

## Reading the results

- The daily counter sensor also reports native_minus_observed. The diagnostic
  comparison confirms starts only when unit deltas and observed off-to-on
  edges agree. A brief unavailable cumulative reading is accepted only when
  the unchanged value returns within one minute. Counter resets invalidate
  the comparison. Never replace protective counters with a lower estimate.
- `buh_steps_starting_in_defrost` counts observed transitions from zero to
  positive watts during defrost. Repeated readings and changes between
  positive stages do not start a new run.
- Heater stage watts are integrated as a step signal only for completed runs.
  Compare this with metered energy. Stage commands may represent nominal
  ratings. The difference is not a correction to billing or measured COP.
- Defrost and hot water starts use recorded off-to-on transitions, even
  between five-minute samples. Active or unknown periods exclude overlapping
  warning, scoring and modulation windows.
- A fall of at least 6 rps in fifteen minutes to 22 rps or less is a warning.
  A concurrent thirty-minute fall of 2 K and 5 rps outside hot water and
  defrost is a modulation event. Check offset stability, lead times and the
  number of warnings actually followed by events. These are associations.
- Offset changes count measured transitions. They do not prove that a
  command was issued or that an adjustment was effective.
