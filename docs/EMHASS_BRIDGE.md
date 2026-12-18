# Optional EMHASS bridge (beta)

[English](#quick-start) · [Nederlands](#nederlands) ·
[Français](#français) · [Italiano](#italiano)

Daikin Cycle ML's native Planner keeps working without EMHASS. This optional
bridge helps you use locally learned Daikin values in your own EMHASS model.
An optional [automatic connection](#automatic-connection) can also read plans
and submit runtime settings to a dedicated optimizer.

Target: [EMHASS 0.20.0](https://github.com/davidusb-geek/emhass/releases/tag/v0.20.0)
and the [Home Assistant app/add-on 0.20.0](https://github.com/davidusb-geek/emhass-add-on/releases/tag/v0.20.0).
The schema in this guide is pinned to the
[0.20.0 heat topology reference](https://github.com/davidusb-geek/emhass/blob/v0.20.0/docs/heat_topology.md),
not the upstream development branch.

## Quick start

### Connect from Home Assistant without YAML

1. Start EMHASS 0.20.0 with working forecasts, tariffs and an authenticated
   HTTPS API trusted by Home Assistant. Have its API token (at least 16
   characters) and a dedicated heat-pump electricity meter ready.
2. Open **Settings → Devices & services → Daikin Cycle ML → Configure →
   EMHASS → Test connection and configure** on the correct heat pump.
   Check any address suggested from HA device or integration metadata.
   If none is advertised, enter the HTTPS origin, for example
   `https://emhass.example.org`. Check the host before entering the token.
3. Choose the dedicated Wh or kWh cumulative electricity sensor and confirm
   what it measures. A whole-house, PV or battery counter would distort the
   results. Select the zero-based deferrable load and interval from EMHASS.
   Leave both study inputs empty unless you have independent evidence.
4. Start read-only. For [runtime sync](#optional-automatic-model-sync), use
   load 0 and 30 minutes and confirm both switches only on an isolated
   optimizer. Submitting the form checks the run and plan APIs using GET.
   Review the address, load, meter and sync choice before saving.
5. Saving enables the diagnostic sensor. Open **Planner & Control → EMHASS**.
   A successful connection may have no plan yet. In read-only mode run your
   existing optimization. In sync mode check the house export is ready.
   Wait for a complete interval captured in advance to see a comparison.

DCM samples the meter every minute. Without exact hardware timestamps it uses
fresh reports within 90 seconds of each boundary and labels results as estimates.
After three qualifying prior days, the chart compares the same local time
across the last 14 days using the median. This is a historical reference.
Only independent [study evidence](#results-and-evidence) can verify savings.
Use the sensor's `bridge.mapping` for the current study identifiers.

Home Assistant private storage holds the connection and up to 15 days of
meter history. Protect HA backups. Restarting clears active plan comparisons
and keeps the history. Saving again starts a new mapping. **EMHASS → Disconnect**
removes the saved connection and history. UI choices override legacy YAML,
including after disconnect.

### Manual export only


1. In Home Assistant, open **Settings → Devices & services → Entities**,
   include disabled entities, and enable the **EMHASS** diagnostic sensor
   belonging to the desired Daikin device. It is disabled by default.
2. In **Developer tools → States**, find the enabled entity. Its ID is normally
   `sensor.daikin_cycle_ml_emhass`; on multiple units, use the entity listed
   under the correct device. Check `status`, `missing`, and the values in
   `house`, `heat_pump`, and `tank`. When the status is `ready`, copy the
   JSON text from `heat_topology_json`. If it is `partial`, read the missing
   entries and don't fill them with zero.
3. In the EMHASS web UI, open **Configuration** and find **Heat topology**.
   Back up the current configuration. Use the export as a house-only draft,
   not a replacement for existing device mappings. The text area expects the
   JSON *object*, without an enclosing `"heat_topology"` key. Review the
   electrical input limits, room temperature bounds, current starting
   temperature and horizon before saving. The exported draft uses 48 steps of
   30 minutes. For any other horizon, adapt the temperature-bound arrays to
   your own run. The comfort bounds come from the Daikin Planner settings.
   For a runtime configuration, EMHASS instead expects `heat_topology` as a top-level parameter.
4. With any existing equipment-dispatch automations disabled for this trial,
   run an optimization manually in the EMHASS web UI. Verify the starting
   room reading and look at the planned power and predicted temperature.
   A valid graph or successful solve does not establish that the schedule
   is good for your house. Do not bind a plan sensor to a switch as part of
   this check.

## Worked example: one heat pump and one building zone

Illustrative values only, for a 4-step trial. Replace all values with
reviewed values for your installation. Repeat the upper bound for **every**
step in your configured horizon. For example, 24 hours at 30-minute
resolution requires 48 maximum-temperature values; EMHASS 0.20.0 extends a
short lower-bound list but not a short upper-bound list.

```json
{
  "sources": [
    {
      "id": "hp",
      "type": "heatpump",
      "nominal_power": 2500,
      "min_power": 500,
      "treat_as_semi_cont": false,
      "supply_temperature": 35,
      "carnot_efficiency": 0.38
    }
  ],
  "storage": [
    {
      "id": "house",
      "thermal_mass": 8.5,
      "loss_coefficient": 0.24,
      "start_temperature": 20.5,
      "min_temperatures": [20.0],
      "max_temperatures": [21.5, 21.5, 21.5, 21.5],
      "desired_temperatures": 20.5
    }
  ],
  "flows": [{ "from": "hp", "to": "house" }]
}
```

A published UA of **240 W/K** maps to **0.24 kW/K**. The source powers are
**electrical input in W**, not delivered thermal output. Check them against
your electrical meter or specifications. A compressor's minimum speed or
the #631 datasheet fallback in **thermal kW** is not an electrical power
limit. A fixed supply temperature keeps the example simple; do not infer
a heating curve from a single setpoint.

EMHASS uses Kelvin in its Carnot formula. Review the export's fit error and
evidence before using its efficiency factor outside the observed conditions.
Daikin's learned first-order heat arrival is not an EMHASS pure delay.
Do not paste it as `thermal_inertia`. The bridge does not add a tank flow
automatically. If you have one physical heat pump shared by the house and
tank, review EMHASS's
[shared actuator constraints](https://github.com/davidusb-geek/emhass/blob/v0.20.0/docs/heat_topology.md#shared-actuators)
before modelling both. The native hot-water schedule and disinfection
remain under their existing controls.

## Read the result and troubleshoot

| If you see… | Check… |
|---|---|
| No EMHASS sensor | Show disabled entities, select the correct Daikin device, and enable that entity. |
| Partial export or no house draft | Read `missing`; check room data, a published heat-loss fit, thermal mass and electrical measurements. Use the native Planner while evidence is missing. |
| Unexpected EMHASS load number | A source flow becomes a deferrable load; compare the exact flow and load index, particularly if your topology also includes other loads. |
| No predicted room temperature | Check the load is thermal and mapped to the house, the solve succeeded and the expected output was published. |
| Infeasible solve | Check the starting room reading, units, rated limits, comfort bounds and number of slots. Use the existing native schedule; do not bypass equipment limits. |
| Plan visible but no measured result | EMHASS's published `p_deferrable{k}` and `temp_predicted{k}` are plans, not proof of dispatch. Keep missing comparison data, cost and savings unscored. |

## Automatic connection

Legacy YAML is optional. To use it instead of the wizard, enable the sensor
above, configure one mapping per DCM config entry in Home Assistant's
`configuration.yaml`, then restart Home Assistant. Replace the sample entry ID
with the actual config entry ID, available from the HA template function
`config_entry_id('sensor.daikin_cycle_ml_emhass')`. Store the **EMHASS** API
token in `secrets.yaml`. Use a trusted HTTPS origin with a valid certificate.
DCM sends the token only to that origin and refuses redirects.

```yaml
daikin_cycle_ml:
  emhass:
    "REPLACE_WITH_ENTRY_ID":
      origin: https://optimizer.example.org:5000
      token: !secret emhass_api_token
      revision: "living-room-v1"
      load_index: 0
      step_seconds: 1800
      meter: sensor.heat_pump_energy
      dedicated_meter_confirmed: true
      counter_id: "REPLACE_WITH_HARDWARE_UNIQUE_ID"
      sync: false
```

Check the actual load mapping and dedicated electricity meter before enabling.
Use the hardware unique ID from the entity registry. Change the revision and
restart when the mapping, meter or optimizer changes. Use 300, 600, 900, 1800
or 3600 seconds matching the run. The server must serialize runs. Its API has
second-resolution timestamps and cannot prove identity across simultaneous
optimizers. Never use a whole-home, estimated or shared meter.

### Optional automatic model sync

For a **dedicated, isolated EMHASS 0.20.0 instance only**, select both sync
and isolation in the wizard or set both
`sync: true` and `isolated_optimizer: true` in the mapping. First disable
continual publishing, other optimization jobs and dispatch automations on
that instance. Verify its saved forecasting and tariff settings and review
the exported power limits. A solve **replaces the latest EMHASS plan**.
Keep the existing instance read-only if anything uses its plan for control.

With a ready, house-only model DCM submits fresh runtime heat topology to
`/action/dayahead-optim` at most every 30 minutes per session. This uses load
0 and half-hour slots over one local calendar day (usually 48, but 46 or 50
across a one-hour daylight-saving change). Use the same time zone in EMHASS
and Home Assistant to verify a shortened or extended civil-day horizon.
Saved EMHASS settings stay intact. DCM checks the new run timestamp and
returned grid. No tank, hybrid, whole-home or device
mapping is pushed. Partial exports suppress submissions. No equipment command,
publish-data action or blueprint change is issued.

### Results and evidence

The sensor's `bridge` attribute refreshes every minute. Check `status`, `last_sync`,
`generated` and `plan` (UTC epoch seconds and W). A failed read clears the displayed
schedule. A previously captured slot can still be scored. The rolling 24-hour
comparison lists eligible and paired slots, coverage, paired kWh totals and
mean absolute error. Each slot belongs to the last run captured before it
began. A reload, restart or disabling the sensor clears the local window.
No plan, token or study input is saved to the DCM database.

- **Counter mode** requires a dedicated HA energy sensor with state class
  `total_increasing`, Wh or kWh and a hardware `sample_utc` timestamp at each
  exact boundary on the accepted plan's time grid. Keep each boundary
  available until the next poll. Missing samples, counter decreases or a
  changed reset marker invalidate the interval. If a replacement plan uses a
  shifted grid, overlapping intervals are not counted twice.
  A counter without timestamps cannot provide this evidence.
- **Interval mode** omits `counter_id`. The bound sensor must publish completed
  interval kWh with UTC ISO timestamps `start` and `end`, plus `entry_id`,
  `load_index`, `revision`, `meter` (the configured entity ID), `complete: true`
  and `reset: false`. Use an independent producer that checks continuity.
- **Savings studies** optionally add two distinct sensor IDs, `baseline` and
  `witness`. Both use the same interval fields. The independent baseline must
  publish expected kWh before the slot with `independent: true`, a `study` ID
  and `eur_per_kwh`. The first accepted value is frozen. After the slot the
  witness must report the metered kWh, same study and marginal tariff, the
  exact run's UTC `generated_at` and true flags for `executed`, `exclusive`,
  `matched_conditions`, `comfort_met` and `tariff_verified`. These attestations
  must come from an independent monitoring system. DCM validates their
  consistency and cannot establish their physical accuracy. Never hard-code them.
  For PV, batteries or variable prices, leave savings unavailable unless the
  same marginal rate genuinely applies to both cases for the full slot.

Only matched study slots contribute to `saved_kwh` (baseline minus metered)
and `saved_eur` (the signed difference times the slot tariff). Losses remain
negative. With no valid study these values stay null. The Savings ledger
exposes this snapshot under `external.emhass` at its next refresh, separately
from blueprint totals. See the [verification contract](roadmap/EMHASS_PLAN_COMPARISON.md).
Physical field verification remains open in #877.

Turn the diagnostic sensor off again if you no longer want to export these
values. Nothing needs to be removed from Daikin's native Planner. Keep any
home-specific model, entity identifiers, tariffs and credentials private.

## Nederlands

Zonder YAML kies je **Daikin Cycle ML → Configureren → EMHASS**. Controleer het HTTPS-adres, vul het API-token in en kies de aparte warmtepompmeter. Start alleen-lezen. Hieronder staat de handmatige export.

Automatisch plannen ophalen is optioneel. Gebruik synchronisatie alleen op een aparte EMHASS-installatie zonder aansturing. Besparingen vereisen onafhankelijke meetgegevens. [Configuration](#automatic-connection)

1. Open in Home Assistant **Instellingen → Apparaten en diensten → Entiteiten**.
   Toon uitgeschakelde entiteiten en schakel de EMHASS-sensor van de juiste
   Daikin in. Bekijk `status` en `missing` in **Ontwikkelaarshulpmiddelen →
   Statussen**.
2. Open **Configuration → Heat topology** in EMHASS 0.20.0 en bewaar eerst je
   huidige configuratie. Gebruik het exportobject als concept. Vervang de
   voorbeeldwaarden, controleer het **elektrische vermogen in W** en geef
   voor elke tijdstap een maximale kamertemperatuur op.
3. Start een testoptimalisatie in EMHASS met eventuele aansturingsautomatiseringen
   uitgeschakeld. Controleer het beginpunt en de voorspelde temperaturen.
   Een plan is geen bewijs van uitvoering of besparing. Je kunt de sensor
   weer uitschakelen; de ingebouwde Planner blijft werken.

## Français

Sans YAML, choisissez **Daikin Cycle ML → Configurer → EMHASS**. Vérifiez l’adresse HTTPS, saisissez le jeton API et choisissez le compteur dédié. Commencez en lecture seule. Export manuel ci-dessous.

La lecture des plans est facultative. Réservez la synchronisation à une instance EMHASS isolée sans commande des appareils. Les économies exigent des mesures indépendantes. [Configuration](#automatic-connection)

1. Dans Home Assistant, ouvrez **Paramètres → Appareils et services → Entités**.
   Affichez les entités désactivées et activez le capteur EMHASS du bon appareil
   Daikin. Consultez `status` et `missing` dans **Outils de développement →
   États**.
2. Dans EMHASS 0.20.0, sauvegardez la configuration actuelle puis ouvrez
   **Configuration → Heat topology**. Utilisez l'objet exporté comme brouillon.
   Remplacez les valeurs de l'exemple, vérifiez la **puissance électrique en W**
   et renseignez une température ambiante maximale pour chaque pas.
3. Lancez une optimisation d'essai en laissant les automatismes de commande
   désactivés. Vérifiez la température de départ et les prévisions. Un plan
   ne prouve ni l'exécution ni les économies. Désactiver le capteur ne change
   pas le fonctionnement du planificateur natif.

## Italiano

Senza YAML, scegli **Daikin Cycle ML → Configura → EMHASS**. Verifica l’indirizzo HTTPS, inserisci il token API e scegli il contatore dedicato. Inizia in sola lettura. Esportazione manuale di seguito.

Il recupero dei piani è facoltativo. Attiva la sincronizzazione solo su una istanza EMHASS isolata senza comandi ai dispositivi. I risparmi richiedono misure indipendenti. [Configuration](#automatic-connection)

1. In Home Assistant apri **Impostazioni → Dispositivi e servizi → Entità**.
   Mostra le entità disabilitate e attiva il sensore EMHASS del dispositivo
   Daikin corretto. Controlla `status` e `missing` in **Strumenti per
   sviluppatori → Stati**.
2. In EMHASS 0.20.0 salva una copia della configurazione e apri
   **Configuration → Heat topology**. Usa l'oggetto esportato come bozza.
   Sostituisci i valori di esempio, verifica la **potenza elettrica in W**
   e imposta una temperatura ambiente massima per ciascun intervallo.
3. Esegui un'ottimizzazione di prova lasciando disattivate le automazioni
   di comando. Verifica la temperatura iniziale e le previsioni. Un piano
   non dimostra l'esecuzione o il risparmio. Disattivare il sensore non
   modifica il pianificatore nativo.
