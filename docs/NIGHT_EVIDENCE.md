# Night heating diagnostics

Download the integration diagnostics to compute night_evidence on demand. No
label means no history read. Labels are entity labels in Home Assistant.
Use label IDs beginning with dcm_ followed by the lowercase DCM config entry
ID, an underscore and one suffix from the table. Use the actual label ID.
For example, dcm_abc_r0 and dcm_abc_f0 pair room zero with its fan for
entry abc. Each signal needs its own entity. Duplicate bindings stop the report.

| Suffix | Entity and unit |
| --- | --- |
| r0 through r11 | Room climate with current and desired temperatures in °C |
| f0 through f11 | Matching fan with percentage feedback |
| unit | Cumulative compressor starts |
| compressor_running, heating_active, dhw_active, defrost_active | On/off binary sensors |
| compressor_starts_today | Native daily starts |
| buh_w, buh_kwh | Reported heater watts and metered daily kWh |
| lwt, rps | Measured supply °C and compressor revolutions per second |
| offset, trim | Applied water offset and proposed correction in K |

Use a consistent local time zone and ensure Recorder retains the relevant
entities. The report covers today and the preceding seven days plus today.
It exports slot numbers and summaries. No hardware commands are issued.

## Reading the results

- The daily counter sensor also reports native_minus_observed. The diagnostic
  comparison confirms starts only when unit deltas and observed off-to-on
  edges agree. A brief unavailable cumulative reading is accepted only when
  the unchanged value returns within one minute. Counter resets invalidate
  the comparison. Never replace protective counters with a lower estimate.
- Heater stage watts are integrated as a step signal only for completed runs.
  Compare this with metered energy. Stage commands may represent nominal
  ratings. The difference is not a correction to billing or measured COP.
- Room statistics use a five-minute grid, a twenty-minute temperature
  freshness limit and five minutes for fan reports. Check sample counts.
  The high fan band begins at 80%. A local shortfall needs at least twelve
  valid samples for the affected room and two peers, a median deficit of
  at least 1 K and a peer median at most 0.4 K. Check airflow, water flow and
  envelope losses locally before considering a shared curve change.
- A fall of at least 6 rps in fifteen minutes to 22 rps or less is a warning.
  A concurrent thirty-minute fall of 2 K and 5 rps outside hot water and
  defrost is a modulation event. Check offset stability, lead times and the
  number of warnings actually followed by events. These are associations.
- The one-hour temperature changes require a stable target. Compare absolute
  error before and one hour after measured offset changes with uninterrupted
  readings and no recorded hot-water or defrost disturbance. A proposed
  correction by itself supplies no proof of an applied change.
- Room loss estimates use the median peak increase in deficit over an hour.
  At least three eligible events of the same kind are needed for a prediction.
  Overlapping events can share causes. Validate on later days before drawing
  conclusions. No automatic adjustment follows from this report.
