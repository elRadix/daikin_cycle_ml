# Hot water policy replay

Run `python -m scripts.dhw_policy_replay private.json --profile balanced` from the repository root.
This is opt-in offline research. No Home Assistant service, equipment write,
schedule export or automatic promotion is available. Keep private fixtures outside Git.

## Evidence contract

Use the [day replay](DHW_SHADOW_REPLAY.md) interval format in both
`forecast` and `outcome`. Both days must describe the same installation, currency,
capacity, time grid and evidence class. Use an archived forecast as issued and the
later complete observation separately. The caller must establish timestamps and
provenance independently. The program cannot certify a measurement or detect a
forecast reconstructed from later data.

- Provide the same `backend` (espaltherma_v1, espaltherma_v2, p1p2 or onecta),
  `model`, `route`, `primary`, `upper`, `epoch`, `litres`, `volume_verified`
  and `mapping_verified` on the envelope, both days and each run.
- Include Unix seconds `issued`, `start` and `as_of`, the existing positive
  `reserve_floor_kwh`, verified `limits_verified` and `native_safety_clear`,
  and a fresh forecast (`fresh`). A trusted input producer must pre-screen
  each schedule against installer, hygiene, room comfort, minimum run/rest and
  ownership restrictions. Mark only eligible intervals `allowed`.
- Supply `schedules` as an array of up to 32 lists of heat-pump windows.
  The first is the forecast's normal schedule. For each active interval give
  `pv_kwh`, `home_kwh`, `battery_reserved_kwh`, `export_per_kwh` and
  `battery_value_per_kwh`. Only excess generation after home and battery
  reservation is available. Its modeled price uses the higher of export and
  battery opportunity value. There is no battery dispatch or weather inference.
  Interval COP and standing loss come from the day input. The model assumes
  the same loss trace across schedules and cannot qualify an uplift in tank temperature.
- Supply 1–336 ordered, non-overlapping `cycles` with `start`, `end`,
  `recorded`, `lower_c`, `upper_c`, `planned_c`, `final_c`, `outside_c`,
  `probe_age_s`, `heat_kwh`, `electric_kwh`, `loss_kw`, `delivered_kwh`
  (independently measured usable reserve), `full`, `independent_meter`,
  `compressor_only`, `defrost` and `auxiliary`. Use a consistent endpoint
  and draw protocol. Four prior comparable probe gaps and at least one other
  gap are required. Errors are withheld below eight scored runs. The temperature
  gap is a stratification proxy. It cannot verify probe position.

## Reading the result

Economy ranks permitted alternatives by shortfall, reserve deficit and opportunity
cost. Balanced also protects the native minimum stock. Comfort ranks minimum stock
ahead of price. All alternatives must preserve the floor, ending reserve, modeled
service and start count. Index zero keeps the native reference even if no alternative
qualifies. Examine `service_preserved` and both held-out results before interpreting
cost. An energy deficit is a proxy for comfort. Actual taps, equipment recovery
and bill savings require independent measurement. A synthetic input remains synthetic.
