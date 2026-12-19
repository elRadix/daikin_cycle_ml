# Model Compatibility

A listed model or manufacturer performance record cannot establish
write support. For each main-zone route, verify model, firmware, adapter,
target and independent sensor against the [field inventory](roadmap/NC_DEVICE_REPORTS.md#field-inventory).
Unknown combinations remain unqualified. ESPAltherma v1 is read-only.

For firmware control support (not performance ratings), see [ESPAltherma v2 control compatibility](ESPALTHERMA_CONTROL_COMPATIBILITY.md).

Which Daikin Altherma models work with Daikin Cycle ML, which ESPAltherma
definition labels are required, and how the compatibility matrix is
regenerated.

Cross-references: [DATABASE.md](DATABASE.md) (cop_samples semantics), [CONFIGURATION.md](CONFIGURATION.md) (attribute mapping), [DEVELOPMENT.md](DEVELOPMENT.md) (CI workflows).

---

## Checking a model for native control

Use this list to identify telemetry. For an adjustment, check the
[route matrix](roadmap/NC_CAPABILITY_MATRIX.md) separately. Record the
installed model and firmware, adapter, zone, target and independent
feedback source for each pump. A matching label alone cannot establish
write support. ESPAltherma v1 remains read-only. If two adapters expose
the same physical target, verify ownership before enabling either route.

## 1. Why this document exists

Daikin's ESPAltherma project publishes definition files (definitions/*.h)
per heat-pump family. Each definition contains a LabelDef struct init per
ESPAltherma attribute. Users uncomment the labels they need. The union of
commented + uncommented labels is the compatibility set Daikin Cycle ML
must accept.

The integration resolves those labels through engine/attribute_compat.py
(ALIAS_GROUPS). The engine works with CANONICAL labels. ESPAltherma
upstream sometimes renames a label (v1 beta renamed
"Outdoor air temp.(R1T)" to "R1T-Outdoor air temp." for 34 of 40 models
in the #150 window). ALIAS_GROUPS bridges both spellings so users on
either upstream beta stay functional.

This document is the source of truth for:

- Which canonical labels the integration needs
- Which models publish them (per label)
- Which models have known gaps (partial support)
- How the compatibility matrix stays current

---

## 2. Canonical sensors

11 labels are canonical. The engine uses them by name; ALIAS_GROUPS
maps known alternates. Every label here is covered by
tests/test_model_compat.py.

| Canonical label | Purpose |
|---|---|
| Operation Mode | Cycle classification (heating/cooling/DHW/defrost) |
| Thermostat ON/OFF | Demand detection |
| Defrost Operation | Cycle exclusion gate |
| Leaving water temp. before BUH (R1T) | Heat-side primary signal (dT, COP) |
| Leaving water temp. after BUH (R2T) | BUH state and post-BUH temperature |
| Inlet water temp.(R4T) | Return water (heating dT cold side) |
| Outdoor air temp.(R1T) | Weather normalization (Carnot, SPF) |
| Refrig. Temp. liquid side (R3T) | Physics sanity check |
| DHW tank temp. (R5T) | DHW-side dT cold side |
| Flow sensor (l/min) | Thermal power calculation |
| INV frequency (rps) | Compressor workload |

---

## 3. Variant union

ESPAltherma v1 (translated labels, punctuation drift) and v2 (English-
only) produce different attribute spellings for the same physical
sensor. The compat layer materializes every alias spelling as soon as
one member of the alias group is present, and it tolerates whitespace
and punctuation drift.

Concrete examples from ALIAS_GROUPS:

| Canonical | Known alternates (v1, translations, renames) |
|---|---|
| Leaving water temp. before BUH (R1T) | Leaving water temp.(R1T), Leaving water temp. (R1T), Vorlauf vor BUH (R1T), [HPSU] Tv inflow Temp (R1T) |
| Inlet water temp.(R4T) | Inlet water temp. (R4T), Inlet water temp.(C), [HPSU] Tr return Temp (R4T), Inlet temperature(R4T) |
| Outdoor air temp.(R1T) | R1T-Outdoor air temp., Outdoor air temp. (R1T), Outdoor air temp.(C) |
| DHW tank temp. (R5T) | DHW tank temp.(R5T), DHW temperature(R5T) |
| Operation Mode | Betriebsart, Mode de fonctionnement |
| Thermostat ON/OFF | Thermostat EIN/AUS |
| Defrost Operation | Abtauung |

The alias list is authoritative in engine/attribute_compat.py
(ALIAS_GROUPS). Adding a new alias is a code change, not a doc change.

---

## 4. Mandatory attributes and coverage

The engine requires 12 attributes for full heating support, imported
from const.REQUIRED_ATTRIBUTES (see const.py). The full list is:

- Operation Mode
- I/U operation mode
- 3way valve(On:DHW_Off:Space)
- Defrost Operation
- Leaving water temp. after BUH (R2T)
- Inlet water temp.(R4T)
- Outdoor air temp.(R1T)
- Flow sensor (l/min)
- Water pump operation
- BUH Step1
- BUH Step2
- LW setpoint (main)

24 of 31 heating models cover all 12. The remaining 7 have documented
gaps (see section 6). The partition is enforced by tests:

- tests/test_model_compat.py::test_required_attrs_fully_covered (24 tests)
- tests/test_model_compat.py::test_partial_models_match_expected (7 tests)
- tests/test_model_compat.py::test_heating_partition_complete (1 test)

If upstream removes a required label for a full model, CI fails before
merge. This is the fail-safe against the #150 class.

---

## 5. Per-model matrix

6 key R-label attributes, alias-aware. Y means the model publishes at
least one known spelling of that label. Regenerated from
docs/MODEL_ATTRIBUTES.json.

| Model | Before BUH R1T | After BUH R2T | Inlet R4T | DHW R5T | Outdoor R1T | Flow |
|---|---|---|---|---|---|---|
| 4(EPSK-EPSKS EPBX-EPSX-EPVX-EPVZ series 04...) | Y | Y | - | Y | Y | Y |
| EBLA-EDLA D series 4-8kW Monobloc | Y | Y | Y | Y | Y | Y |
| EBLA-EDLA D series 9-16kW Monobloc | Y | Y | Y | Y | Y | Y |
| EGSAH-X-EWSAH-X-D series 6-10kW GEO3 | Y | Y | Y | Y | Y | Y |
| EGSQH-A series 10kW GEO2 | Y | Y | Y | Y | Y | Y |
| EPGA D EAB-EAV-EAVZ D(J) series 11-16kW | Y | Y | Y | Y | Y | Y |
| EPRA D ETSH-X 16P30-50 D series 14-16kW-ECH2O | - | - | Y | Y | Y | Y |
| EPRA D ETV16-ETB16-ETVZ16 D series 14-16kW | Y | Y | Y | Y | Y | Y |
| EPRA D_D7 ETSH-X 16P30-50 E_E7 series 14-1... | Y | Y | Y | Y | Y | Y |
| EPRA D_D7 ETV16-ETB16-ETVZ16 E_E7 series 1... | Y | Y | Y | Y | Y | Y |
| EPRA E ETSH-X 16P30-50 E series 8-12kW-ECH2O | Y | Y | Y | Y | Y | Y |
| EPRA E ETV16-ETB16-ETVZ16 E_EJ series 8-12kW | Y | Y | Y | Y | Y | Y |
| EVLQ05CV3 Hybrid 5kW | Y | Y | Y | Y | Y | Y |
| EVLQ08CV3 Hybrid 8kW | Y | Y | Y | Y | Y | Y |
| ERGA D EHSH-X P30-50 D series 04-08kW-ECH2O | - | - | Y | Y | Y | Y |
| ERGA D EHV-EHB-EHVZ DA series 04-08kW | Y | Y | Y | Y | Y | Y |
| ERGA D EHV-EHB-EHVZ DJ series 04-08 kW | Y | Y | Y | Y | Y | Y |
| ERGA E EHSH-X P30-50 E_EF series 04-08kW-E... | Y | Y | Y | Y | Y | Y |
| ERGA E EHV-EHB-EHVZ E_EJ series 04-08kW | Y | Y | Y | Y | Y | Y |
| ERLA D EBSH-X 16P30-50 D SERIES 11-16kW-ECH2O | Y | Y | Y | Y | Y | Y |
| ERLA D EBV-EBB-EBVZ D SERIES 11-16kW | Y | Y | Y | Y | Y | Y |
| ERLA03 D EHFH-EHFZ DJ series 3kW | Y | Y | Y | Y | Y | Y |
| HT EKHBRD-ERRQ series 11-16kW protocol S | - | - | - | - | - | - |
| HT EKHBRD-ERRQ series 11-16kW | - | - | - | - | - | - |
| HT ERRQ-ERSQ outdoor unit 11-16kW | - | - | - | - | - | - |
| Hybrid | - | - | Y | Y | - | Y |
| LT_CA_CB_04-08kW | Y | Y | Y | Y | Y | Y |
| LT_CA_CB_11-16kW | Y | Y | Y | Y | Y | Y |
| LT_CB_04-08kW Bizone | Y | Y | Y | Y | Y | Y |
| LT_CB_11-16kW Bizone | Y | Y | Y | Y | Y | Y |
| LT_EBLQ-EBLQ-CA series 5-7kW Monobloc | - | - | Y | Y | Y | Y |
| LT_EBLQ-EDLQ-CA series 11-16kW Monobloc | Y | Y | Y | Y | Y | Y |
| LT_Multi_DHWHP | Y | Y | Y | Y | Y | Y |
| LT_Multi_Hybrid | Y | Y | Y | Y | Y | Y |
| CKHWS-BJV3(Multi DHW tank 2) | Y | Y | Y | Y | Y | Y |
| DEFAULT | - | - | Y | Y | - | - |
| Daikin Mini chiller(EWAA-EWYA D series 4-8kW) | Y | Y | Y | Y | Y | Y |
| Daikin Mini chiller(EWAA-EWYA D series 9-16kW) | Y | Y | Y | Y | Y | Y |
| Daikin Mini chiller(EWAQ-EWYQ B series 4-8kW) | - | - | Y | Y | Y | Y |
| EKHWET-BAV3(Multi DHW tank) | Y | Y | Y | Y | Y | Y |
| PROTOCOL_S | - | - | - | - | - | - |
| PROTOCOL_S_ROTEX | - | Y | - | - | - | - |


## 6. Special-case models

### 6.1 Cooling-only (3 models)

Daikin Mini Chiller (EWAA-EWYA D 4-8kW, EWAA-EWYA D 9-16kW,
EWAQ-EWYQ B 4-8kW). Publish R4T, R5T, flow, and refrigerant labels
but no heating/BUH attributes. Supported for cooling; skipped from the
heating coverage check.

### 6.2 DHW-tank only (2 models)

CKHWS-BJV3 (Multi DHW tank 2) and EKHWET-BAV3 (Multi DHW tank).
Multi-DHW tanks, no compressor cycle. Publish only tank temperatures.

### 6.3 Alternative protocols (2 models)

PROTOCOL_S.h and PROTOCOL_S_ROTEX.h publish a distinct label set
(entirely different attribute names). Used for protocol-S installations.
The integration detects schema via detect_schema() and reports missing
required attributes as a repair issue, not a crash.

### 6.4 Empty template (1 model)

DEFAULT.h is a skeleton with no labels. Parsed but contributes zero
attributes. Skipped from all coverage checks.

### 6.5 Partial heating models (8 models)

Documented gaps per model. Maintained in tests/test_model_compat.py
(PARTIAL_MODELS dict). Any change must be justified by re-analysis of
the upstream .h file:

- Altherma 4 (EPSK-EPSKS EPBX-EPSX-EPVX-EPVZ 04-14kW): missing R4T.
  Header: "the indoor unit's inlet (R4T) is not on the wire".
- Altherma (EPRA D ETSH-X 16P30-50 D 14-16kW ECH2O): missing R2T.
  Water heat exchanger in outdoor unit, no BUH-only sensor.
- Altherma (ERGA D EHSH-X P30-50 D 04-08kW ECH2O): missing R2T. Same reason.
- Altherma (HT EKHBRD-ERRQ 11-16kW protocol S): missing 11 of 12 required.
  HT-protocol exposes a minimal set; setup reports missing_attributes.
- Altherma (HT EKHBRD-ERRQ 11-16kW): missing all 12. HT-protocol variant.
- Altherma (HT ERRQ-ERSQ outdoor unit 11-16kW): the hydrobox water
  temperatures ("Leaving water temp. (hydrobox)", "Inlet water temp.
  (hydrobox)") and the compressor ("INV Comp. Frequency(Hz)") are read
  since #189, so cycles are detected. No flow, R2T, BUH, 3-way valve, pump
  or setpoint on the wire: no thermal power or COP from flow, and the
  missing_attributes repair lists them. "R2T (discharge)" and "R4T
  (deicer)" are refrigerant sensors on this unit and are not read as water.
  The compressor value is in Hz and read as is (start threshold 3; the
  compressor range is learned per install).
- Altherma (Hybrid): missing R2T and outdoor R1T. Hybrid uses a different
  cold-side sensor; R1T outdoor not published on the wire.
- Altherma (LT_EBLQ-EBLQ-CA 5-7kW Monobloc): missing R2T. CA-series
  Monobloc without BUH after sensor.

---

### 6.6 Hybrid (2 models)

EVLQ05CV3 (5 kW) and EVLQ08CV3 (8 kW) are bivalent heat pumps that share
control with an Intergas gas boiler (NHYKOMB33AA / EHYKOMB33AA). Their
`ALTHERMA(HYBRID).h` profile adds boiler-specific attributes and uses
non-standard R-label spellings that the integration resolves via
`ALIAS_GROUPS`:

| Canonical | Hybrid spelling |
|---|---|
| Leaving water temp. before BUH (R1T) | `Outlet Water Heat Exch. Temp. (R1T)` |
| Leaving water temp. after BUH (R2T) | `Outlet Water BUH Temp. (R2T)` |
| DHW tank temp. (R5T) | `DHW tank temp (R5T)` (no dot) |

**R5T sentinel.** On hybrid installs the DHW tank is handled by the
Intergas boiler, so the Daikin R5T probe reports `-40.7°C` (disconnected).
The integration treats values `< -20°C` as `None` before surfacing them.

**Boiler-cycle detection (R561).** When `Boiler Operation Demand` or
`Boiler DHW Demand` is ON and the HP compressor is OFF, the cycle detector
skips HP cycle detection entirely. Prevents phantom short-cycle alerts
during boiler-only operation.

**COP isolation.** Co-fire samples (HP + boiler both active) are stored with
`boiler_active=1` and excluded from `cop_today` / `cop_hourly` / heating
curve analysis. The `boiler_contribution_today_pct` sensor exposes co-fire
frequency. This keeps `cop_today` datasheet-comparable.

**Bivalent modes.** `Hybrid Op. Mode` reports the current controller mode:

- `H/P only` — heat pump alone (boiler standby), most common
- `Hybrid` — both sources active based on controller efficiency calculation
- `Boiler only` — heat pump off, boiler carrying the load (typically low outdoor temp)

**Energies (Keymark).** Both models carry EN 14825 W35 curves in
`datasheets.json`:

- EVLQ05CV3: 4.4 kW, COP 5.04 @ A7/W35 nominal, SCOP 4.50
- EVLQ08CV3: 7.4 kW, COP 4.45 @ A7/W35 nominal, SCOP 4.25

**Non-hybrid isolation.** All hybrid-only entities return `unavailable` on
non-hybrid installations. DB columns exist with DEFAULT 0 (functionally no-op).

## 7. Decoy register

These labels resemble canonical sensors but are NOT. Never promote them
to canonical, never substring-match on R4T/R5T/R1T to find them.

| Decoy | Why it looks right | Why it is wrong |
|---|---|---|
| Heat exchanger mid-temp.(R5T) | Contains R5T | Refrigerant mid-temp, not DHW tank |
| O/U Heat Exch. Temp.(R4T) | Contains R4T | Refrigerant heat exchanger, not inlet water |
| Indoor ambient temp. (R1T) | Contains R1T | Indoor ambient, not outdoor air |
| Leaving water temp. before BUH (R1T) | Contains R1T | Leaving water, not outdoor air |

The 4th is canonical for a DIFFERENT sensor (the leaving-water side).
It appears in CANONICAL_LABELS and is not a decoy in that context. When
searching for "the R1T attribute", always use exact match against the
canonical name; never grep for 'R1T'.

tests/test_model_compat.py::test_decoy_not_canonical guards the first 3.

---

## 8. Whitespace and punctuation contract

normalize_key() (engine/attribute_compat.py) collapses whitespace and
tolerates punctuation drift. Concretely:

- Multiple spaces = one space
- " (R4T)" and "(R4T)" are equivalent
- "[HPSU] Tr return Temp (R4T)" resolves via ALIAS_GROUPS, not via regex

The parser (tools/parse_espaltherma_defs.py) preserves raw label text
from .h files. Whitespace normalization happens at resolution time, not
at parse time. This means MODEL_ATTRIBUTES.json is a faithful index of
upstream spelling; the compat layer handles drift.

---

## 9. Regeneration workflow

When ESPAltherma upstream publishes new definitions:

    git clone --depth 1 --branch beta \
      https://github.com/raomin/ESPAltherma /tmp/espaltherma-beta

    python3 tools/parse_espaltherma_defs.py \
      --source /tmp/espaltherma-beta \
      --branch beta \
      --out docs/MODEL_ATTRIBUTES.json

    pytest tests/test_model_compat.py -q --no-cov

If all 130 tests pass, commit the regen. If any fail, the change is
either a new label (extend ALIAS_GROUPS) or a renamed/removed label
(investigate). Never edit MODEL_ATTRIBUTES.json by hand.

For minor upstream moves (SHA change, no label diff), the weekly drift
workflow opens an issue automatically (see section 10).

### 9.1 ESPAltherma v2 catalog names (#413)

MODEL_ATTRIBUTES.json holds the definition-file names: that is what
ESPAltherma v1 publishes. ESPAltherma v2 (beta.30+) publishes the names
listed in data/catalog_names.txt, which are its MQTT keys and Home
Assistant ids (sensor.espaltherma_<key>). They differ where a name exists
on both the outdoor (< 0x60) and the indoor registries: v2 adds the side,
"I/U Thermostat ON/OFF" / "O/U Thermostat ON/OFF" (plus " (0xNN)" when
doubled on one side). Translated names are display only; ids stay English.

docs/ESPALTHERMA_V2_CATALOG.json is the pinned snapshot of that file plus
the firmware-computed values (Stats). Regenerate it with:

    python3 tools/parse_espaltherma_catalog.py \
      --source /tmp/espaltherma-beta \
      --branch beta \
      --out docs/ESPALTHERMA_V2_CATALOG.json

    pytest tests/test_413_v2_catalog.py -q --no-cov

The v2 resolver and the compat view try a label, its aliases, then its
side names (indoor first), so a future side rename upstream keeps
resolving. A side name that is itself a name the integration reads is
never used ("I/U Operation Mode" is the id of "I/U operation mode").

tests/test_413_v2_catalog.py asserts against the snapshot: every
required value resolves for each definition (HT and Protocol S
definitions listed as known gaps, #189 / #175), every consumed value is
published by at least one definition, and every sensor.espaltherma_* id
in the cards and docs exists in v2.

To compare two snapshots (removed names the integration reads first):

    python3 tools/parse_espaltherma_catalog.py --diff OLD.json NEW.json

---

## 10. CI gate

Two workflows in .github/workflows/model-compat.yml:

### pr-gate

Triggered when a PR touches:
- docs/MODEL_ATTRIBUTES.json
- tools/parse_espaltherma_defs.py
- engine/attribute_compat.py
- const.py (REQUIRED_ATTRIBUTES)

Steps:
1. Clone ESPAltherma at _meta.branch
2. Re-parse into /tmp/regen.json
3. Assert set(tracked.labels) == set(regen.labels)
4. Assert 11 canonical labels resolvable
5. Assert 3 decoys not canonical
6. Assert 40 models present
7. Assert SHA in _meta.commit matches the cloned SHA
8. Regenerate docs/ESPALTHERMA_V2_CATALOG.json at its pinned commit and
   assert it is unchanged (#413)

Fails the PR if any assertion fails. Human must fix ALIAS_GROUPS or
regen in the PR branch.

### weekly-drift

Cron: Monday 06:00 UTC.

1. git ls-remote refs/heads/beta -> upstream_sha
2. Read _meta.commit from MODEL_ATTRIBUTES.json -> pinned_sha
3. If equal: exit 0 (silent)
4. If different: open (or update) issue labeled model-compat
5. Diff the v2 catalog (section 9.1) between the snapshot and upstream
   and add it to the issue: removed names the integration reads first

The issue is idempotent: an existing open issue with the same label is
edited, not duplicated. The workflow never auto-merges or auto-regenerates.

---

## Bundled model datasheet reference

Public Daikin datasheet values per model family (the bundled file covers 65 models; codes and indoor units resolve to them, see [Getting started](GETTING_STARTED.md)). COP values are nominal (EN 14511). Where a value is not cleanly published across regional datasheets it is marked `—`.

### LT monobloc — EDLQ and EBLQ CV3 (R-410A)

The existing EDLQ and EBLQ CV3 keys refer to the CAV3 columns in Daikin's
[EDLQ 05/07](https://www.daikin-ce.com/en_us/products/product.table.html/EDLQ-CV3.html),
[EDLQ 011/014/016](https://www.daikin-ce.com/en_us/products/product.table.html/EDLQ011-016CV3.html),
[EBLQ 05/07](https://www.daikin-ce.com/en_us/products/product.table.html/EBLQ-CV3.html),
and [EBLQ 011/014/016](https://www.daikin-ce.com/en_us/products/product.table.html/EBLQ011-016CV3.html)
product tables. They share the following values. The listed LWT range is for
space heating, not the separate domestic-hot-water range.

| EDLQ/EBLQ CAV3 size | COP A7/W35 | COP A7/W45 | Nom. heating (kW) at A7/W35 | Space-heating LWT | R-410A charge |
|---|---|---|---|---|---|
| 05 | 5.00 | 3.58 | 4.40 | 15–55 °C | 1.30 kg |
| 07 | 4.52 | 3.42 | 7.00 | 15–55 °C | 1.45 kg |
| 011 | 4.61 | 3.55 | 11.2 | 25–55 °C | 3.40 kg |
| 014 | 4.30 | 3.32 | 14.5 | 25–55 °C | 3.40 kg |
| 016 | 4.26 | 3.26 | 16.0 | 25–55 °C | 3.40 kg |

The three EBLQ CAW1 variants (011/014/016) share the corresponding ratings and charge above, per the [CW1 product table](https://www.daikin-ce.com/en_us/products/product.table.html/eblq011-016cw1.html) and ECPEN18-723B p. 7. Their separate model keys are `eblq11cw1`, `eblq14cw1`, and `eblq16cw1`; full CAW1 codes resolve as aliases. SCOP is omitted pending revision reconciliation.

### HT split — EKHBRD ADV17/ADY17 + ERRQ (R-410A)

These figures are for the specific indoor/outdoor pairing in
[Daikin ECPEN17-767, p. 2](https://www.daikin.es/content/dam/document-library/catalogues/heat/air-to-water-heat-pump-flex-type/EKHBRD-ADV17_ADY17_ERRQ-AV1_AY1_ERSQ_AV1_AY1_ECPEN17-767_Procuct%20catalogues_English.pdf#page=2).

| Model | COP A7/W65 | COP A7/W80 | COP A7/W35 | Nom. heating A7/W65 (kW) |
|---|---|---|---|---|
| EKHBRD011 + ERRQ011 | 2.97 | 2.50 | 4.20 | 11.3 |
| EKHBRD014 + ERRQ014 | 2.89 | 2.48 | 3.72 | 14.5 |
| EKHBRD016 + ERRQ016 | 2.73 | 2.41 | 3.72 | 16.0 |

### HT outdoor — generic ERRQ (R-410A)

The generic outdoor-unit keys do not identify the indoor unit.
[Daikin ECPEN15-767, p. 2](https://www.daikin.eu/content/dam/document-library/catalogues/heat/air-to-water-heat-pump-high-temperature/ekhbrd-acv1/EKHBRD-ACV1_Y1_ECPEN15-767_Product%20Catalogues_English.pdf#page=2)
lists different A7/W65 COPs for the older EKHBRD ACV1/ACY1 pairing and
only assigns its A7/W35 COPs to ERSQ. Both catalogues agree on the
A7/W80 ratings and the ERRQ factory charge of 4.5 kg of R-410A.
The generic entries retain those shared values without a nominal A7/W35 COP.

| Model | COP A7/W80 | Nom. heating A7/W80 (kW) |
|---|---|---|
| ERRQ011 AV1/AY1 | 2.50 | 11.0 |
| ERRQ014 AV1/AY1 | 2.48 | 14.0 |
| ERRQ016 AV1/AY1 | 2.41 | 16.0 |

### Altherma 4 H — EPSK AW1 (R-290)

| Model | COP A7/W35 | SCOP | Max LWT |
|---|---|---|---|
| EPSK06AW1 | 5.19 (unverified) | — | Unverified |
| EPSK08AW1 | 5.01 | — | Unverified |
| EPSK10AW1 | 4.94 | — | Unverified |
| EPSK12AW1 | 5.50 | 5.14 | 70 °C |
| EPSK14AW1 | 5.50 | 4.96 | 70 °C |

### H HT monobloc — EDLA D3V3 (R-32)

| Model | COP A7/W35 | COP A7/W45 | Nom. heating (kW) | Max LWT |
|---|---|---|---|---|
| EDLA09D3V3 | 4.91 | 3.71 | 9.4 | 65 °C |
| EDLA11D3V3 | 4.83 | 3.66 | 11.0 | 65 °C |
| EDLA14D3V3 | 4.87 | 3.64 | 14.0 | 65 °C |
| EDLA16D3V3 | 4.53 | 3.51 | 16.0 | 65 °C |

### Altherma 3 M low capacity monobloc — EDLA EV3, heating only (R-32)

| Model | COP A7/W35 | COP A7/W45 | Nom. heating A7/W35 (kW) | SCOP 35 °C / 55 °C | Max LWT |
|---|---|---|---|---|---|
| EDLA04EV3 | 5.10 | 3.65 | 4.30 | 4.48 / 3.26 | 55 °C |
| EDLA06EV3 | 4.85 | 3.50 | 6.00 | 4.47 / 3.26 | 55 °C |
| EDLA08EV3 | 4.60 | 3.50 | 7.50 | 4.56 / 3.32 | 55 °C |

Source: Daikin UK brochure *Daikin Altherma 3 Low Capacity Monobloc*
(EB(D)LA04-08EV3), EN 14511 at A7/W35 and A7/W45, SCOP EN 14825 average
climate, 55 °C leaving water at −15 °C outdoor. The plate codes
**EDLA0xE2V3** (no backup heater) and **EDLA0xE3V3** (3 kW backup heater)
both resolve to these models: the heat-pump values are the same (#533).

### LT monobloc — EBLA EV3, reversible (R-32)

| Model | COP A7/W35 | COP A7/W45 | Nom. heating (kW) | Max LWT |
|---|---|---|---|---|
| EBLA04EV3 | 5.10 | 3.65 | 4.3 | 55 °C |
| EBLA06EV3 | 4.85 | 3.50 | 6.0 | 55 °C |
| EBLA08EV3 | 4.60 | 3.50 | 7.5 | 55 °C |
| EBLA09DA3W1 | 4.91 | 3.71 (A7/W45) | 9.37 | 60 °C |
| EBLA14D3W1 | 4.87 | 3.64 | 12.0 | 60 °C |

**EBLA14D3W1 (#670):** A7/W35 and A7/W45 are Daikin rated points
(12.0 kW and 12.5 kW). Heat Pump KEYMARK confirms 11.87 kW and COP 2.89
at A7/W55 (EN 14511 medium-temperature rating). The class-14 maximum at A7/W35 is 13.69 kW
including defrost, not the nominal rating. Average-climate SCOP is
4.70 at W35 and 3.42 at W55. The Daikin product-table code
**EBLA14DA3W1** selects this same profile. Sources:
[Daikin EU product table](https://www.daikin.eu/en_us/products/product.table.html/ebla09-14d3w1.html),
[Daikin Belgium residential heating catalogue, p. 63](https://www.daikin.be/content/dam/Affiliates/DAB/DAB/document-library/catalogues/catalogues-dab/Catalogue%20chauffage%20Solutions%20residentielles.pdf#page=63),
and [Heat Pump KEYMARK 011-1W0425, p. 5](https://www.heatpumpkeymark.com/en/?cHash=c94ebfcb8344f941fff24ade2ce612d1&tx_pskeymark_frontend%5Baction%5D=downloadPdf&tx_pskeymark_frontend%5Bcontroller%5D=Frontend&tx_pskeymark_frontend%5Bsubtype%5D=2141&type=109126#page=5).

### LT split — ERGA EAV3 (R-32)

| Model | COP A7/W35 | COP A-7/W35 | COP A7/W45 | COP A-7/W45 | COP A7/W55 | COP A-7/W55 | Max LWT |
|---|---|---|---|---|---|---|---|
| ERGA04EAV3 | 5.10 | 3.01 | 3.65 | 2.30 | 2.65 | 1.60 | 65 °C |
| ERGA06EAV3 | 4.85 | 2.91 | 3.50 | 2.32 | 2.70 | 1.74 | 65 °C |
| ERGA08EAV3 | 4.60 | 2.80 | 3.50 | 2.31 | 2.70 | 1.83 | 65 °C |

A7/W35 and A7/W45: daikin.eu product table. A-7 points and A7/W55: Daikin
Altherma 3 R W brochure (Daikin Belgium, ERGA04EV / ERGA06EVH /
ERGA08EVH7), shared in discussion #493. The table previously listed the
W45 values under W55.

### Altherma 3 H — EPGA DAV3 (R-32)

The [Daikin certification sheet 3D121031A, p. 1](https://www.daikin.es/content/dam/MDM/TechnicalDrawings/HEATING/EPGA011-016DV/EN/EPGA011-016DV_certification_3D121031A_EN.pdf#page=1)
gives the exact EN 14511 ratings below. The [outdoor-unit table](https://www.daikin-ce.com/en_us/products/product.table.html/EPGA011-016DV.html)
specifies 3.50 kg of R-32 for all three models. EPGA10DAV3 is kept only for
configurations that already use it; it has no verified rating.

| Model | COP A7/W35 | COP A2/W35 | COP A−7/W35 | COP A7/W45 | COP A7/W55 |
|---|---|---|---|---|---|
| EPGA11DAV3 | 5.15 | 3.47 | 3.06 | 3.88 | — |
| EPGA14DAV3 | 4.99 | 3.30 | 2.81 | 3.65 | — |
| EPGA16DAV3 | 4.78 | 3.20 | 2.79 | 3.71 | 3.06 |

### HT split — EPRA18 (R-32)

| Model | COP A7/W35 | COP A7/W55 |
|---|---|---|
| EPRA18EAV3 | 5.00 | — |

### Excluded families — reference only

GEO2/GEO3 and water-source identifiers are selectable for basic monitoring only. Brine-specific performance models and verified B0/W35 comparisons remain outside scope.

| Model | COP B0/W35 | COP B0/W55 |
|---|---|---|
| EGSQH10A9W | 4.35 | 3.29 |
| EGSAH06D9W | 4.51 | — |
| EGSAH10D9W | 4.70 | — |

Chillers (EWAA/EWYA/EWAQ/EWYQ), Hybrid, Multi, DHW tanks and PROTOCOL_S templates are not single-model heat pumps and are not listed here.

## Extended model identification and installation metadata

The [model inventory](../custom_components/daikin_cycle_ml/model_inventory.py) lists 214 additional exact monitoring-only codes and 15 aliases. These supplement the three verified EBLQ CW1 additions and 18 catalogue aliases. Source: [ESPAltherma board catalogue, pinned f1fbfca4](https://github.com/raomin/ESPAltherma/blob/f1fbfca4b4c870b9424f0894e5c9cae8fc1babb9/data/as_numbers.json). Outdoor variants not explicitly listed in that board catalogue require separate manufacturer confirmation. No COP, SCOP, refrigerant or capacity ratings are inferred from shared firmware.

| Code convention | Installation metadata |
|---|---|
| Outdoor V3 / V37 | Single-phase default |
| Outdoor W1 / W17 / W18 | Three-phase default |
| Indoor 3V / 6V / 9W | Auxiliary heater designation; not outdoor phase |
| Indoor S18 / SU18 | 180 L conventional cylinder |
| Indoor S23 / SU23 | 230 L conventional cylinder |
| Indoor S26 / SU26 | 260 L conventional cylinder |
| ECH2O P30 / P50 | Thermal store, not potable cylinder volume |

Explicit installation settings take precedence. External cylinders need their nameplate volume; ambiguous or truncated codes do not establish tank size. Beta's Hot Water usage and comfort calculations use the original indoor code and manual energy_tank override. Unknown sizes do not establish a comfort reserve; legacy usage estimates retain their fallback.

## Runtime COP curve coverage

The `data/datasheets.json` file drives the `cop_vs_datasheet_low` alert and the `cop_vs_datasheet_pct` sensor. Coverage per model:

| Curve status | Models | Reference for `cop_vs_datasheet_pct` |
|---|---|---|
| **3 or more points** | `ebla09da3w1`, `ebla14d3w1`, `ekhbrd011`, `ekhbrd014`, `ekhbrd016`, `epga11dav3`, `epga14dav3`, `epga16dav3`, `epra08eav3`, `epra10eav3`, `epra12eav3`, `erga04eav3`, `erga06eav3`, `erga08eav3`, `erga08evh7`, `erla11dav3`, `erla14dav3`, `erla16dav3`, `erra08eav3`, `erra10eav3`, `erra12eav3`, `evlq05cv3`, `evlq08cv3` | The nearest datasheet points at the live outdoor and water temperature, bridged with the Carnot ratio (#175) |
| **two points** | `ebla04ev3`, `ebla06ev3`, `ebla08ev3`, `eblq05cv3`, `eblq07cv3`, `eblq11cv3`, `eblq14cv3`, `eblq16cv3`, `eblq11cw1`, `eblq14cw1`, `eblq16cw1`, `edla09d3v3`, `edla11d3v3`, `edla14d3v3`, `edla16d3v3`, `edlq05cv3`, `edlq07cv3`, `edlq11cv3`, `edlq14cv3`, `edlq16cv3` | The same, from two points |
| **A7/W35 only** | `epra14dav3`, `epra14daw17`, `epra16dav3`, `epra18dav3`, `epsk06aw1`, `epsk08aw1`, `epsk10aw1`, `epsk12aw1`, `epsk14aw1` | A7/W35 carried to the live point with the Carnot ratio (less accurate far from A7/W35) |
| **A7/W80 only** | `errq011`, `errq014`, `errq016` | Rated point retained; no A7/W35-based datasheet comparison without the matching indoor unit |
| **not in Daikin's catalogue** (`verified: false`) | `epga10dav3`, `epra04eav3`, `epra06eav3`, `epra11eav3`, `epra14eav3`, `epra16eav3`, `epra18eav3`, `erla04dav3`, `erla06dav3`, `erla08dav3`, `erla12dav3` | Kept so existing setups load; values unverified |

**Verification (#392, #397).** Models with `verified: true` carry Daikin product-table or certification-sheet values (EN14511 nominal and EN14825 SCOP average climate where published) and a source in `ref`: `ebla04ev3`, `ebla06ev3`, `ebla08ev3`, `ebla14d3w1`, `eblq05cv3`, `eblq07cv3`, `eblq11cv3`, `eblq14cv3`, `eblq16cv3`, `eblq11cw1`, `eblq14cw1`, `eblq16cw1`, `edla09d3v3`, `edla11d3v3`, `edla14d3v3`, `edla16d3v3`, `edlq05cv3`, `edlq07cv3`, `edlq11cv3`, `edlq14cv3`, `edlq16cv3`, `ekhbrd011`, `ekhbrd014`, `ekhbrd016`, `epga11dav3`, `epga14dav3`, `epga16dav3`, `epra08eav3`, `epra10eav3`, `epra12eav3`, `epra14dav3`, `epra16dav3`, `epra18dav3`, `epsk12aw1`, `epsk14aw1`, `erga04eav3`, `erga06eav3`, `erga08eav3`, `erga08evh7`, `erla11dav3`, `erla14dav3`, `erla16dav3`, `erra08eav3`, `erra10eav3`, `erra12eav3`, `evlq05cv3`, `evlq08cv3`. Values without a source are left unchanged and are not marked verified. Each `hc` in a point is a published Daikin heating capacity at that condition: a rating point, used as a lower bound of the maximum heat; the maximum itself is estimated from `hc_max_a7` (Daikin product-table maximum at A7/W35, where published) or the nominal kW (#478, see CONFIGURATION). EPRA08/10/12 EAV3 points follow Daikin certification sheet 4D133543C. ERRA08/10/12 EAV3 (Altherma 3 R MT, #522): all points from the Daikin Europe databook ERRA08-12EV3 (section 4-1, EN 14511 certification data); SCOP for the X indoor units (ELBX / ELVX; ELBH / ELVH read 4.69-4.71 / 3.34-3.44). Capacities that could not be confirmed for the exact model are still used and named in the entry's `note`: `epsk06aw1` (single-phase ARV3 table; exact AW1 code not established). EPSK08/10 AW1 nominal ratings and 1.00 kg charge are supported by the exact ARW1 outdoor and EPBX10A9W pairing tables; operating limits remain unverified.

### Supplying your own datasheet

Add the datasheet points of your model (outdoor temperature, water temperature, COP, maximum heat) in **Configure → Model profile**, on the Performance card, or with `daikin_cycle_ml.set_model_profile`; `import_datasheet` imports a whole datasheet. Your values win over the bundled ones.


## Your model is not listed

Everything except the datasheet comparisons works with any Daikin
Altherma: cycle detection, COP, energy, alerts, the reports and the
Building values come from the live data. Until your model is added:

1. Pick the **closest model of the same family** (same series letter,
   nearest size), or **Basic profile**.
2. Correct the values in **Configure → Model profile** (nominal heat
   output, compressor range, datasheet points). Your values win over the
   bundled ones.

**What happens with a wrong or larger model?** Nothing is written to the
heat pump and no measurement changes. Only the comparisons shift: the
capacity limits (a larger model shows more reserve than you have), the
COP against the rating point and the datasheet alert, and the default
thresholds of the family. Correct it any time with
[How to change your model](#how-to-change-your-model).

**To get your model added**, open a
[discussion](https://github.com/elRadix/daikin_cycle_ml/discussions) or an
issue with:

| What | Where to find it |
|---|---|
| The outdoor unit code, and the indoor unit code if any | The rating plate (outside and inside), or the Daikin app |
| A Daikin datasheet, databook or brochure (link or PDF) | daikin.eu product tables, your installer, or the brochure for your country |
| From that datasheet: nominal heating capacity and COP at A7/W35 and A7/W45 (or A7/W55), SCOP at 35 °C and 55 °C, the leaving-water range, the refrigerant and charge | The specification table; the footnotes give the conditions (for example "Heating 1: A7 W35") |
| Optionally: capacity and COP at A2 and A−7, the minimum flow | The databook's capacity tables |
| A diagnostics file | Settings → Devices & services → Daikin Cycle ML → ⋮ → Download diagnostics, or the Diagnostics row on any native card |

Only published Daikin values are bundled (each entry names its source).

## Changing your model

### EPRA14DAW17 with ETBH16EF9W7 (Altherma 3 H HT)

Select **EPRA → EPRA14DAW17**. This R32 hydrosplit is a distinct model,
not an alias of EPRA14EAV3 or the older R410A EKHBRD/ERRQ HT cascade.
Its operational attributes are already covered by the EPRA D/D7
ETV16-ETB16-ETVZ16 E/E7 definition and existing ESPAltherma v2 aliases.
Cycle detection keeps the standard EPRA defaults; no unverified HT
cycle-time or delta-T overrides are introduced.

The bundled specification uses the exact ETBH16EF9W7 / EPRA14DAW17
column of [Daikin's specification table](https://www.daikin.eu/en_us/products/product.table.html/ETBH16E9W7---EPRA14-18DW7.html):

- A7/W35 nominal heating capacity **5.90 kW**, electrical input **1.23 kW**,
  and COP **4.79** (EN 14511, outdoor DB/WB 7/6°C, leaving water 35°C,
  water delta-T 5 K).
- Average-climate SCOP **4.71 at W35** and **3.57 at W55**. These seasonal
  values are metadata, not additional instantaneous COP curve points.

`kw` and the point's `hc` store the published **nominal A7/W35** capacity,
not the `14` in the model code, nor a maximum output at another condition.
The heating setpoint envelope is 15–70°C according to the main-zone
setpoint-range section of the [installer guide, 4P644736-1D](https://www.daikin.eu/content/dam/document-library/Installer-reference-guide/heat/air-to-water-heat-pump-high-temperature/epra14-18dw7/EPRA014-018D%28V.W%29.EPRA14-18D%28V.W%297.ETBH16E%286V.9W%29%287%29.ETBX16E%286V.9W%29%287%29_Installer%20reference%20guide_4PEN644736-1D_English.pdf).
The upper limit is emitter-dependent: underfloor/fancoil configurations
are capped at 55°C. This metadata changes no installed controller limit.

**Coverage is one reference point only.** Normalized COP comparisons use
the existing Carnot approximation; they are not a manufacturer-tested
full outdoor-temperature/LWT map or proof of a fault. No W55 COP, cold-
weather COP, or refrigerant charge is inferred. A measured power sensor
remains preferable to an inverter-current estimate; set supply phases and
backup-heater stages to the actual installation when using that fallback.
An ETBH indoor model alone is not an alias because it can be paired with
several outdoor units. No existing entry is migrated automatically.

Your model code is **config entry data** (setup-time configuration), not
a runtime option. Changing it is a reconfiguration, not an options
change — this follows Home Assistant's
[config entry data vs. options](https://developers.home-assistant.io/docs/config_entries_config_flow_handler/)
guideline.

### How to change your model

1. Go to **Settings → Devices & Services → Daikin Cycle ML**
2. Click **Reconfigure** on your entry
3. Choose **Source sensor and model only (quick)** — the fast path
   (or **Full wizard (all settings)** if you also want to review
   sensors, thresholds, or notifications)
4. Pick the new model from the dropdown
5. Save — the integration reloads automatically

The model controls:

- Behavioural profile (`MODEL_PROFILES` — thresholds, cycle targets)
- Datasheet curve lookup (`cop_vs_datasheet_pct`,
  `cop_vs_datasheet_low` alert)
- Wizard defaults for new setups

### Why not the OptionsFlow?

OptionsFlow manages `entry.options` (runtime behaviour: notifications,
thresholds). The model is `entry.data` (setup configuration) — the two
are intentionally separate per Home Assistant guidelines. A model change
invalidates cached profiling and datasheet lookups, so it requires a
full reload — which reconfigure handles natively.


## Sources & attribution

Attribute name mapping and model definitions are derived from upstream [ESPAltherma beta/definitions](https://github.com/raomin/ESPAltherma/tree/beta/definitions) by [@raomin](https://github.com/raomin) (MIT-licensed). Our datasheet COP curves are compiled from official Daikin service manuals and available for reuse with attribution (see `data/datasheets.json` `_meta`).
