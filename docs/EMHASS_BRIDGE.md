# Optional EMHASS bridge (beta)

[English](#quick-start) · [Nederlands](#nederlands) ·
[Français](#français) · [Italiano](#italiano)

Daikin Cycle ML's native Planner keeps working without EMHASS. This optional
bridge helps you use locally learned Daikin values in your own EMHASS model.
It does not install EMHASS, change its configuration, or control the heat pump.

Target: [EMHASS 0.20.0](https://github.com/davidusb-geek/emhass/releases/tag/v0.20.0)
and the [Home Assistant app/add-on 0.20.0](https://github.com/davidusb-geek/emhass-add-on/releases/tag/v0.20.0).
The schema in this guide is pinned to the
[0.20.0 heat topology reference](https://github.com/davidusb-geek/emhass/blob/v0.20.0/docs/heat_topology.md),
not the upstream development branch.

## Quick start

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

This beta does not watch EMHASS plans on a live installation or add a line to
the Savings ledger. The [comparison verifier](roadmap/EMHASS_PLAN_COMPARISON.md)
is tested offline against the 0.20.0 API shape. A real meter and a verified plan
received **before** its slot are both needed for field results.

Turn the diagnostic sensor off again if you no longer want to export these
values. Nothing needs to be removed from Daikin's native Planner. Keep any
home-specific model, entity identifiers, tariffs and credentials private.

## Nederlands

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
