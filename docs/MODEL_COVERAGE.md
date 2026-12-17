# ESPAltherma model coverage

Use this guide to check whether a definition contains labels the integration
recognizes. For a fitted unit, verify the selected source in diagnostics,
the entities actually enabled in Home Assistant and the units of their
readings. A template includes commented labels. A match cannot establish
that the board publishes the value, that the reading is fresh or that a
control is safe to use.

## What the counts mean

The [definition index](MODEL_ATTRIBUTES.json) contains **41 templates and
424 distinct labels**. Its `_meta.commit` records this branch’s ESPAltherma
revision. The [v2 name catalogue](ESPALTHERMA_V2_CATALOG.json) indexes
canonical names separately.

The [coverage test](../tests/test_v2_model_coverage_matrix.py) compares
**34 of 41 templates** against 22 operational labels. It checks normalized
names, aliases and side-specific variants. Seven files are outside that
comparison, including the default, two generic protocol definitions and
four high-temperature (HT) definitions. Their exclusion says nothing
about an individual installation’s availability.

The [resolver](../custom_components/daikin_cycle_ml/engine/espaltherma_v2/resolver.py)
checks 26 consumed labels in total. The matrix leaves out COP, Stats heat
output and the two spellings of Stats estimated electrical input. The
11 required labels form a separate set. Missing optional readings can
limit one feature while cycle detection continues. Missing required
readings can produce a Repair. A missing label alone cannot distinguish
hardware that was never fitted from a disabled sensor or an outage.

| Operational labels matched | Templates |
|---|---:|
| 22 | 11 |
| 21 | 18 |
| 20 | 2 |
| 18 | 2 |
| 17 | 1 |

## Per-template results

The table shows label matches on the pinned definitions. For example, a
single-compressor unit can be missing the second inverter frequency by
design. An empty missing-label list does not certify every operating mode.

| Definition | Matches | Missing operational labels |
|---|---:|---|
| `Altherma 4(EPSK-EPSKS EPBX-EPSX-EPVX-EPVZ series 04-14kW).h` | 20 | INV frequency 2 (rps), Indoor ambient temp. (R1T) |
| `Altherma(EBLA-EDLA D series 4-8kW Monobloc).h` | 21 | INV frequency 2 (rps) |
| `Altherma(EBLA-EDLA D series 9-16kW Monobloc).h` | 21 | INV frequency 2 (rps) |
| `Altherma(EGSAH-X-EWSAH-X-D series 6-10kW GEO3).h` | 17 | INV frequency 2 (rps), Boiler Operation Demand, Boiler DHW Demand, Hybrid Op. Mode, BE COP |
| `Altherma(EGSQH-A series 10kW GEO2).h` | 22 | None |
| `Altherma(EPGA D EAB-EAV-EAVZ D(J) series 11-16kW).h` | 21 | INV frequency 2 (rps) |
| `Altherma(EPRA D ETSH-X 16P30-50 D series 14-16kW-ECH2O).h` | 20 | INV frequency 2 (rps), Leaving water temp. before BUH (R1T) |
| `Altherma(EPRA D ETV16-ETB16-ETVZ16 D series 14-16kW).h` | 21 | INV frequency 2 (rps) |
| `Altherma(EPRA D_D7 ETSH-X 16P30-50 E_E7 series 14-18kW-ECH2O).h` | 21 | INV frequency 2 (rps) |
| `Altherma(EPRA D_D7 ETV16-ETB16-ETVZ16 E_E7 series 14-18kW).h` | 21 | INV frequency 2 (rps) |
| `Altherma(EPRA E ETSH-X 16P30-50 E series 8-12kW-ECH2O).h` | 21 | INV frequency 2 (rps) |
| `Altherma(EPRA E ETV16-ETB16-ETVZ16 E_EJ series 8-12kW).h` | 21 | INV frequency 2 (rps) |
| `Altherma(ERGA D EHSH-X P30-50 D series 04-08kW-ECH2O).h` | 21 | Leaving water temp. before BUH (R1T) |
| `Altherma(ERGA D EHV-EHB-EHVZ DA series 04-08kW).h` | 22 | None |
| `Altherma(ERGA D EHV-EHB-EHVZ DJ series 04-08 kW).h` | 21 | INV frequency 2 (rps) |
| `Altherma(ERGA E EHSH-X P30-50 E_EF series 04-08kW-ECH2O).h` | 21 | INV frequency 2 (rps) |
| `Altherma(ERGA E EHV-EHB-EHVZ E_EJ series 04-08kW).h` | 21 | INV frequency 2 (rps) |
| `Altherma(ERLA D EBSH-X 16P30-50 D SERIES 11-16kW-ECH2O).h` | 21 | INV frequency 2 (rps) |
| `Altherma(ERLA D EBV-EBB-EBVZ D SERIES 11-16kW).h` | 21 | INV frequency 2 (rps) |
| `Altherma(ERLA03 D EHFH-EHFZ DJ series 3kW).h` | 22 | None |
| `Altherma(Hybrid).h` | 21 | Indoor ambient temp. (R1T) |
| `Altherma(LT_CA_CB_04-08kW).h` | 22 | None |
| `Altherma(LT_CA_CB_11-16kW).h` | 21 | INV frequency 2 (rps) |
| `Altherma(LT_CB_04-08kW Bizone).h` | 22 | None |
| `Altherma(LT_CB_11-16kW Bizone).h` | 22 | None |
| `Altherma(LT_EBLQ-EBLQ-CA series 5-7kW Monobloc).h` | 22 | None |
| `Altherma(LT_EBLQ-EDLQ-CA series 11-16kW Monobloc).h` | 21 | INV frequency 2 (rps) |
| `Altherma(LT_Multi_DHWHP).h` | 22 | None |
| `Altherma(LT_Multi_Hybrid).h` | 22 | None |
| `CKHWS-BJV3(Multi DHW tank 2).h` | 18 | INV frequency 2 (rps), Boiler Operation Demand, Boiler DHW Demand, Hybrid Op. Mode |
| `Daikin Mini chiller(EWAA-EWYA D series 4-8kW).h` | 21 | INV frequency 2 (rps) |
| `Daikin Mini chiller(EWAA-EWYA D series 9-16kW).h` | 22 | None |
| `Daikin Mini chiller(EWAQ-EWYQ B series 4-8kW).h` | 22 | None |
| `EKHWET-BAV3(Multi DHW tank).h` | 18 | INV frequency 2 (rps), Boiler Operation Demand, Boiler DHW Demand, Hybrid Op. Mode |

## Reading the results on a real installation

- **Altherma 4 EPSK.** The matrix resolves the outdoor water heat exchanger
  inlet as a return-temperature alias. X10A does not provide the indoor
  R4T reading. Check which water circuit the two probes describe. The
  room reading and some setpoints can be absent. A lower store probe and
  the temperature shown by the user interface can differ. An open tank
  input cannot establish a usable tank temperature.
- **HT ERRQ, ERSQ and EKHBRD.** [Hydrobox tests](../tests/test_189_ht_hydrobox.py)
  cover aliases and heating-run detection. Distinguish the outdoor and
  hydrobox stages. Combining two boards requires verified pairing,
  compatible intervals and separate power boundaries. The matrix cannot
  establish whole-system COP.
- **ECH2O and units without an in-line heater.** Check the location of R1T
  and R2T. A tank coil return can differ from the water delivered by the
  heat exchanger. A reported heater step alone cannot confirm electrical
  consumption. A dedicated power meter can help when available.
- **GEO, LT, ROTEX and dual-zone systems.** Match the exact definition,
  protocol and zone. An air-source label cannot establish ground-loop
  measurements. A main-zone measurement cannot establish mixed-zone
  flow, return temperature or a second pump’s state.
- **DHW-only, hybrid and cooling installations.** Check mode, diverter
  position and the hydraulic boundary. A tank-only unit supplies no
  evidence of space heating. Separate boiler contributions and auxiliary
  loads before comparing performance. Cooling and defrost can reverse
  the water temperature difference.

## Power, counters and setup

All 34 compared templates match the four label groups checked by the
Stats test (flow, leaving water, return water and primary inverter
current). Whether the device actually publishes Stats depends on the
firmware, board, enabled readings and mode. Inspect the live source.
The electrical-power path checks the configured power meter first,
then usable ESPAltherma Stats, then a local estimate when possible.
An estimate depends on phase, voltage, power factor and which loads
are included. No numerical accuracy guarantee follows from these tests.

Native **today** counters require a valid daily reset. Keep them separate
from lifetime Unit meter totals and instantaneous power in W or kW.
Do not add alternate observations of the same consumption together.

The [monitoring inventory](../custom_components/daikin_cycle_ml/model_inventory.py)
adds 214 identifiers for recognition. The [setup eligibility tests](../tests/test_728_model_eligibility.py)
cover the restrictions on new entries. Recognition alone grants no
register, actuator or board-level approval. For multi-unit systems,
verify the installation and endpoint of each target independently.
