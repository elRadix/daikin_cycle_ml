# Connect EMHASS to Daikin Cycle ML

[Quick start](#quick-start) · [Read the chart](#read-the-planner-chart) ·
[Troubleshooting](#read-the-result-and-troubleshoot) · [Advanced setup](#automatic-connection)

[Nederlands](#nederlands) · [Français](#français) · [Italiano](#italiano)

**Start in read-only mode.** EMHASS calculates the heating schedule. Daikin
Cycle ML (DCM) retrieves it and compares planned electricity use with your
heat-pump meter. The bridge sends no commands to your heat pump. You can
keep using the native DCM Planner without EMHASS.

## Quick start

Use a DCM beta build that includes [#1297](https://github.com/elRadix/daikin_cycle_ml/pull/1297).
The published beta.8 predates the wizard. **No YAML is needed for the DCM connection.**
The screenshots show the beta interface with a demo meter, simulated API
responses and illustrative readings. Labels may vary with your HA version.

Before opening the wizard, check that you have the following.

- A running [EMHASS 0.20.0](https://github.com/davidusb-geek/emhass/releases/tag/v0.20.0)
  server or [Home Assistant app](https://github.com/davidusb-geek/emhass-add-on/releases/tag/v0.20.0)
  with a trusted HTTPS API, its own token, forecasts and tariffs. The wizard
  connects to an existing installation. It does not install EMHASS.
- A cumulative electricity meter dedicated to this heat pump. If you have
  only a whole-home meter, you can still [export the model](#manual-export-only).
- For manual mapping, the heating load number and time step used by EMHASS. Check the load
  assignment in your EMHASS configuration before choosing a number.

### 1. Open the wizard

In Home Assistant, go to **Settings → Devices & services → Daikin Cycle ML**.
Choose **Configure** beside the correct heat pump. Select **EMHASS** below
**Energy**. Choose the existing installation option for automatic detection or
**Test connection and configure** for manual mapping.

![Daikin Cycle ML options with EMHASS below Energy](images/emhass/configure.png)

![EMHASS menu with Test connection and configure and Disconnect](images/emhass/menu.png)

### Existing installation with one heat pump

Choose **Existing installation · one heat pump**. For a saved
`heat_topology` with one pump feeding one house, start with **Monitor**.
DCM reads the interval and the house load, including the offset for existing
loads. An EV can remain load 0. Check the detected house ID and load before
confirming. For a numbered thermal battery use **Thermal battery**. For other numbered
loads use manual monitoring below with both switches off. DCM cannot identify a heat pump from watts.

![Home Assistant form for an existing EMHASS server with one heat pump](images/emhass/shared.png)

Use a meter covering the entire pump. DCM adds the electrical loads of
all flows from this pump for the comparison, including tank heating even
when tank updates are off. Other heat sources are excluded. The optional
native trim checks only space heating.

Enter the server, token and meter as in step 2. The two optional study
sensors are explained in step 3. Choose the following settings.

| Setting | What changes |
|---|---|
| **Monitor** (default) | Your current automation runs as usual. DCM checks each pump flow against a unique set of minimum and maximum temperatures. Missing or ambiguous limits leave the plan unverified. Native restrictions require a preview, so keep them off here. |
| **Enrich** | Review the original and proposed values in each pair. The schedule can request fresh house heat loss, thermal mass, room temperature and heat pump efficiency for each run. |
| **Append** | Only if the pump is absent, EMHASS has no saved topology and the interval is 30 minutes. Review the learned power, comfort bounds and new load index. DCM adds its complete heating draft after existing electrical loads for this request. Recheck the mapping before any automation uses the new column. |
| **Thermal battery** | For an automation that supplies a single heat pump as `def_load_config[].thermal_battery` without a saved topology. Only the fitted Carnot efficiency changes. Existing volume, restrictions and demand remain under your control. |
| **Thermal battery load number** | Enter the existing zero-based index only for Thermal battery. Select 1 for the second load. DCM rejects an absent, ambiguous, constant-efficiency or cooling model. |
| **Include learned hot water use** | Optional for Enrich with Include hot water. Requires a learned profile and a tank without another demand source. DCM checks the start of the 48 half-hour estimates against the preview and skips the update on a mismatch. |
| **Include hot water** | Use only with Enrich and one confirmed domestic tank connected to this pump. Allows tank volume, standing heat loss and current temperature. Existing temperature limits and draw schedules stay in place. |
| **Restrict native control** | Optional veto for an already authorized native trim. An increase needs a positive heating slot and a decrease needs zero watts. A missing slot, changed configuration or report older than two minutes blocks new trims. Restoration stays available. |

**Connecting a schedule is optional.** Saving the form never edits EMHASS
or an automation. For Enrich, Append and Thermal battery, add one action before the existing forecast
request. The example uses an existing request dictionary called
`original_request`. Replace the entity ID with your DCM EMHASS sensor ID.

```yaml
- action: daikin_cycle_ml.emhass_runtime
  data:
    entry_id: "{{ config_entry_id('sensor.daikin_cycle_ml_emhass') }}"
    action: dayahead-optim
    payload: "{{ original_request }}"
    compare: false
  response_variable: dcm_run
  continue_on_error: true
```

Pass `{{ (dcm_run | default({})).get('payload', original_request) | to_json }}`
as the JSON body of your existing request. Omit `to_json` for a dictionary
input. For MPC use `naive-mpc-optim` in both places. Keep authentication in
the existing HTTP action. Keep its forecast, battery and tariff inputs,
timing and publish steps. Send exactly the returned request. Include MPC
horizon and charge state in the original dictionary before asking for a preview.

### Check the result before enabling native restrictions

DCM calls the [EMHASS dry-run endpoint](https://emhass.readthedocs.io/en/latest/passing_data.html)
once per prepared request. This uses solver time. It does not publish or
replace the live plan. Setting `compare: true` adds a second preview using
your original inputs. The Planner displays forecast grid costs before and
after enrichment in the configured tariff currency, including export revenue.
These are forecasts. They do not prove savings. The optimizer can shift EV
and battery schedules even when their settings are unchanged.

- `ready` means the request passed the preview. Only your automation starts the live solve.
- **Preview matched** means the live day-ahead or MPC run has a new timestamp within three minutes of the preview and the same pump power, predicted temperatures and grid of times for every pump flow. The API does not provide a unique request ID. A changed forecast can prevent a match.
- **Plan unverified** means the preview is missing or different, or the passive temperature check failed. DCM withholds the plan and blocks new trims when the optional restriction is enabled. Check the sensor’s `bridge.validation` and the automation response. A competing run, changed load order or an automation bypassing the action can cause this.
- `review`, `conflict`, `busy` and `inactive` return the original request. If your model uses `building_demand`, DCM leaves the heat-loss calculation to that consumer. A request supplying a different topology is never rewritten.

DCM saves the reviewed original values privately in Home Assistant. Only
reviewed fields may change on later runs. A conflicting topology in the
request, a changed saved configuration or a failed check returns the original
request. Review the connection again after changing EMHASS. To roll back,
set `rollback: true` in the action or select Monitor. The next request uses
the original inputs. A plan already published stays in effect until replaced.

### Manual connection or dedicated optimizer

### 2. Connect the server and meter

![First half of the form with an example HTTPS address, masked token, dedicated meter and heating load 0](images/emhass/connection.png)

| Field | What to enter |
|---|---|
| **HTTPS address** | Check the suggested server before entering a token. If HA has no matching device or integration address, type your own and choose **Add custom item**. Use only the origin, for example `https://emhass.example.org:5000`. Omit paths such as `/api/v1/plan` and HA dashboard links. The certificate must be trusted by HA. |
| **EMHASS API token** | Enter the token configured on that EMHASS server, at least 16 characters without spaces. Keep your Home Assistant access token out of this field. |
| **Heat pump electricity meter** | Select the physical sensor that totals electricity consumed by this heat pump, such as `sensor.heat_pump_energy`. It must report Wh or kWh. A live power reading in W, solar production or grid import will give the wrong comparison. |
| **This meter measures only this heat pump** | Check this required box only after verifying the meter wiring or source. Automatic discovery can identify compatible sensors but cannot tell what they measure. |
| **Heating load index** | Enter the number after `P_deferrable` for the heating load. For example, choose **0** for `P_deferrable0` or **2** for `P_deferrable2`. If load 0 is an EV charger, choose the actual heating load instead. |

### 3. Choose the interval and operating mode

Scroll down in the **same form**. For a first connection, match the plan
interval, leave both switches off and leave both optional sensors blank.

![Second half of the form with 30 minutes selected, sync off and both study sensors blank](images/emhass/options.png)

| Field | What to choose |
|---|---|
| **Plan interval** | Match the EMHASS optimization time step. Choose 5, 10, 15, 30 or 60 minutes. A 24-hour plan with 48 equal slots uses **30 min**. This is separate from DCM’s one-minute polling interval. |
| **Sync the learned model every 30 minutes** | **Off** reads your existing plan. **On** lets DCM submit its learned house model when ready and ask EMHASS for a new day-ahead plan. Each successful solve replaces the latest plan on that server. |
| **Dedicated optimizer with publishing and dispatch off** | Leave off for read-only mode. Check only after you have disabled competing jobs, continual publishing and device-control automations on a separate optimizer. The checkbox confirms that you did this. It does not disable anything for you. |
| **Independent baseline sensor (optional)** | Leave blank for the automatic historical comparison. For a savings study, select a separate sensor that predicts electricity use without the intervention **before** each slot. |
| **Execution and comfort witness (optional)** | Leave blank unless running a study. Select a different sensor that independently confirms execution, comfort, exclusivity, metered use and the tariff **after** the slot. Both study sensors must follow the [evidence requirements](#results-and-evidence). |

**Using a shared EMHASS server?** Keep both switches off. If you have a
[dedicated optimizer](#optional-automatic-model-sync), use load **0**, select
**30 min** and enable both switches together. Sync uses temporary run settings
and leaves the saved EMHASS configuration intact.

### 4. Test and save

Select **Next**. DCM checks the run and plan APIs without starting a new
optimization. If a plan exists, DCM also checks the load and interval. If there is
no run yet, only the connection can be tested. Check the address, load number and meter before saving.

![Connection successful with load 0 and runtime sync set to False](images/emhass/confirm.png)

For read-only mode, check that **Runtime sync enabled = False**. Select
**Submit** to save. DCM enables its EMHASS diagnostic sensor automatically.

Open **Planner & Control → EMHASS**. In read-only mode, let your existing
EMHASS schedule run or start an optimization in EMHASS. In sync mode, DCM
waits until the house model is ready. Expand **Upcoming heating plan** to
see planned power in watts. The comparison needs one complete interval
that DCM received before it began.

### When does the EMHASS tab appear?

The Planner and its default-tab picker show **EMHASS** only for a heat pump
with a configured bridge. Enabling the export sensor alone leaves it hidden.
If you disconnect while viewing EMHASS, the Planner returns to **Today**.

![Broken chain on the EMHASS tab and Connection broken in the card header](images/emhass/disconnected.png)

- **⛓️‍💥 Connection broken** means the bridge is configured but the API check
  failed. DCM hides the upcoming schedule and retries automatically. Check
  the server, HTTPS certificate and token. The warning clears on recovery.
- **Connected · No current plan** means the API responded but DCM could
  not use a schedule. Check for a successful optimization, the heating
  load number and the interval. You can leave the connection configured.

## Read the Planner chart

![EMHASS chart showing 12 paired intervals, 3.6 kWh planned, 3.63 kWh metered and no verified savings](images/emhass/planner.png)

In this example, the heat pump used **0.03 kWh more than planned** across
12 intervals. It also used **0.36 kWh less than the historical baseline**.
Both can be true because the two comparisons answer different questions.

| Display | How to read it |
|---|---|
| Blue, green and orange bars | Blue is planned energy. Green is a measured interval with exact timestamps. Orange marks an estimate based on HA report times. Expand **Intervals (kWh)** for individual values. |
| **Exact pairs** and **Mean error** | The totals compare only intervals with exact matches. Here all 12 matched. Mean error averages the absolute difference per interval, so positive and negative errors cannot cancel. |
| Black marks and **Historical comparison** | DCM uses the median for the same local time on at least three prior days within the last 14 days. The comparison can include estimates. A positive value means lower use than usual. |
| **Verified savings** | Historical differences alone cannot establish savings. This remains empty until exact readings and both independent study sensors agree. A negative result indicates a loss. |

### Change or disconnect

Return to **Configure → EMHASS → Test connection and configure** to edit the
connection. Re-enter the token and review both switches. Saving creates a
new mapping, so the historical comparison starts over. A normal restart
keeps up to 15 days of meter history and clears active plan comparisons.

**Disconnect** removes the stored connection and history. It also prevents
an older YAML mapping from reconnecting automatically. Protect HA backups
because the connection is stored in private Home Assistant storage.

## Read the result and troubleshoot

| If you see… | Check… |
|---|---|
| No EMHASS option | Check that your installed build includes #1297 and that you opened the integration options for the correct pump. |
| Connection test fails | Check HTTPS, the certificate, the EMHASS token and version 0.20.0. Redirects are rejected. For sync, check both confirmations, load 0 and 30 minutes. |
| Meter missing from the list | In Developer tools → States, check for device class `energy`, state class `total_increasing` and Wh or kWh. The entity needs a unique ID in the entity registry. Template, integration, DCM and utility meter sensors are excluded. |
| Connected but no plan | Check the latest successful EMHASS run, selected load and interval. A successful API test can occur before the first optimization. |
| Estimated bars but no exact pairs | A regular cumulative meter may lack exact `sample_utc` boundary timestamps. DCM polls every minute and uses fresh reports within 90 seconds of a boundary for estimates. Missing or stale readings can leave gaps. |
| No EMHASS sensor | Show disabled entities, select the correct Daikin device, and enable that entity. |
| Partial export or no house draft | Read `missing`; check room data, a published heat-loss fit, thermal mass and electrical measurements. Use the native Planner while evidence is missing. |
| Unexpected EMHASS load number | A source flow becomes a deferrable load; compare the exact flow and load index, particularly if your topology also includes other loads. |
| No predicted room temperature | Check the load is thermal and mapped to the house, the solve succeeded and the expected output was published. |
| Infeasible solve | Check the starting room reading, units, rated limits, comfort bounds and number of slots. Use the existing native schedule; do not bypass equipment limits. |
| Plan visible but no measured result | EMHASS's published `p_deferrable{k}` and `temp_predicted{k}` are plans, not proof of dispatch. Keep missing comparison data, cost and savings unscored. |

## Manual export only

Skip this section if you use the wizard. Use this alternative to copy a house model without connecting the two systems. The example targets the [0.20.0 heat topology schema](https://github.com/davidusb-geek/emhass/blob/v0.20.0/docs/heat_topology.md).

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

## Automatic connection

The wizard handles the connection automatically. [Runtime sync](#optional-automatic-model-sync) and [evidence requirements](#results-and-evidence) apply to either setup method.

### Legacy YAML mapping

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
began. For existing installations, HA private storage retains a bounded
window of pre-issued pump slots and the last preview fingerprint. Restart
restores elapsed comparisons for the same mapping. Future plans require a
fresh API read. No command authority or verified savings carry over.
Disconnect removes the local history and preview. No full household plan,
token or study input is saved to the DCM database.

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

Automatisch plannen ophalen is optioneel. Gebruik synchronisatie alleen op een aparte EMHASS-installatie zonder aansturing. Besparingen vereisen onafhankelijke meetgegevens. [Instellen met schermafbeeldingen](#quick-start)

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

La lecture des plans est facultative. Réservez la synchronisation à une instance EMHASS isolée sans commande des appareils. Les économies exigent des mesures indépendantes. [Configuration](#quick-start)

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

Il recupero dei piani è facoltativo. Attiva la sincronizzazione solo su una istanza EMHASS isolata senza comandi ai dispositivi. I risparmi richiedono misure indipendenti. [Configurazione con schermate](#quick-start)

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
