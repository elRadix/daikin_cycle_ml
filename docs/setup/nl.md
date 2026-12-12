# Daikin Cycle ML installeren

Van ESPAltherma-sensor tot de eerste bruikbare cijfers. De rest van de
documentatie is in het Engels; de integratie, de kaarten en de meldingen
zijn ook in het Nederlands.

🇬🇧 [English](../GETTING_STARTED.md) · 🇳🇱 Nederlands · 🇫🇷 [Français](fr.md)

## Inhoud

- [1. Wat je nodig hebt](#1-wat-je-nodig-hebt)
- [2. Installeren](#2-installeren)
- [3. De installatiewizard](#3-de-installatiewizard)
- [4. Het eerste uur](#4-het-eerste-uur)
- [5. De kaarten](#5-de-kaarten)
- [6. Hulp](#6-hulp)

## 1. Wat je nodig hebt

- **Home Assistant** 2026.9 of nieuwer, met de **Marketplace** (HACS vóór Home Assistant 2026.11);
- **ESPAltherma** die je warmtepomp uitleest: de klassieke ene sensor
  (v1, meestal `sensor.althermasensors` met alle waarden als attributen)
  of de losse entiteiten van ESPAltherma v2 (`sensor.espaltherma_*`);
- **of** de [P1/P2 MQTT-bridge](https://github.com/Arnold-n/P1P2MQTT) op de
  P1/P2-bus, zonder ESPAltherma: zie [P1/P2 MQTT-bridge](#p1p2-mqtt-bridge)
  (de tabel hieronder geldt alleen voor ESPAltherma).

De definitiebestanden van ESPAltherma zijn sjablonen: de meeste waarden
staan uitgecommentarieerd. Zet minstens deze aan en herstart het ESP-bord:

| Waarde | Waarvoor |
|---|---|
| `Operation Mode`, `I/U operation mode` | Verwarmen, koelen, warm water |
| `Defrost Operation` | Ontdooien |
| `Leaving water temp. after BUH (R2T)` | Aanvoertemperatuur (R1T vóór de bijverwarming wordt eerst gelezen als die er is) |
| `Inlet water temp.(R4T)` | Retourtemperatuur, ΔT, warmteafgifte |
| `Outdoor air temp.(R1T)` | Buitentemperatuur |
| `Flow sensor (l/min)` | Warmteafgifte |
| `Water pump operation`, `BUH Step1`, `BUH Step2`, `LW setpoint (main)` | Pomp, bijverwarming, setpoint (niet nodig voor de cyclusdetectie) |

Aanbevolen: `INV frequency (rps)` (compressortoerental),
`Leaving water temp. before BUH (R1T)`, `3way valve(On:DHW_Off:Space)` (niet
nodig zonder boiler) en `DHW tank temp. (R5T)`. Namen verschillen per model
en firmware; de integratie kent alle varianten. Controleer wat je sensor
publiceert in **Ontwikkelhulpmiddelen → Statussen**.

## 2. Installeren

1. **Instellingen → Marketplace →** zoek **Daikin Cycle ML** → **Downloaden**. Niet
   gevonden? Voeg eerst `https://github.com/elRadix/daikin_cycle_ml` toe als
   aangepaste repository (categorie *Integratie*).
2. **Herstart Home Assistant.**
3. **Instellingen → Apparaten & diensten → Integratie toevoegen →
   Daikin Cycle ML.**

## 3. De installatiewizard

Tik op een schermafbeelding voor het volledige scherm.

| 1. Modelfamilie | 2. Sensor en model | 3. Attribuutcontrole |
|---|---|---|
| [![Modelfamilie](../images/setup/nl/thumb-01-family.png)](../images/setup/nl/01-family.png) | [![Sensor en model](../images/setup/nl/thumb-02-model.png)](../images/setup/nl/02-model.png) | [![Attribuutcontrole](../images/setup/nl/thumb-03-attributes.png)](../images/setup/nl/03-attributes.png) |

1. **Modelfamilie.** Kies de familie van je buitenunit, of **typ een code
   die je kent**: de binnenunit (`EHBX08EF6V`), de buitenunit
   (`ERGA06EAV3`), allebei, of familie en vermogen (`ERGA06`). Wordt een
   binnenunit met meerdere buitenunits verkocht, dan toont het volgende
   scherm alleen die. Leeg laten = basisprofiel. Het brontype wordt voor je
   herkend.
2. **Sensor en model.** De ESPAltherma-sensor, je exacte model (de lijst
   noemt de binnenunits die erbij horen) en de attribuutmodus. Kies
   *Handmatig* alleen als je firmware namen gebruikt die de integratie niet
   kent.
3. **Attribuutcontrole.** Wat er gevonden is en wat ontbreekt. Een
   ontbrekende waarde komt later terug als reparatiemelding; alleen
   waarden die de cyclusdetectie nodig heeft houden de installatie tegen.

| 4. Cyclusdetectie | 5. Pendeldrempels | 6. Kwaliteitsdrempels |
|---|---|---|
| [![Cyclusdetectie](../images/setup/nl/thumb-04-cycle.png)](../images/setup/nl/04-cycle.png) | [![Pendeldrempels](../images/setup/nl/thumb-05-pendulum.png)](../images/setup/nl/05-pendulum.png) | [![Kwaliteitsdrempels](../images/setup/nl/thumb-06-quality.png)](../images/setup/nl/06-quality.png) |

4. **Cyclusdetectie.** Vanaf welk toerental de compressor als draaiend
   telt (standaard 3 rps), een optionele vermogenssensor en een optionele
   kamertemperatuursensor.
5. **Pendeldrempels.** Wat een korte run (20 min) of korte pauze (5 min) is
   en vanaf hoeveel cycli per dag of warmwatercycli per uur je een melding
   krijgt.
6. **Kwaliteitsdrempels.** Hoe een goede run, ΔT en pauze eruitzien voor
   de kwaliteitsscore (0-100) van elke cyclus.

| 7. Meldingen | 8. Bevestigen | 9. Klaar |
|---|---|---|
| [![Meldingen](../images/setup/nl/thumb-07-notifications.png)](../images/setup/nl/07-notifications.png) | [![Bevestigen](../images/setup/nl/thumb-08-confirm.png)](../images/setup/nl/08-confirm.png) | [![Klaar](../images/setup/nl/thumb-09-done.png)](../images/setup/nl/09-done.png) |

7. **Meldingen.** Meldingen in de zijbalk, een optionele notify-entiteit
   (bijvoorbeeld een Telegram-bot of de mobiele app) en stille uren.
8. **Bevestigen** en **9. klaar.** Het apparaat toont je model; kies
   eventueel een ruimte.

De standaardwaarden passen bij de meeste installaties: stel ze bij na een
week met gegevens. Later aanpassen: **Instellingen → Apparaten & diensten →
Daikin Cycle ML → Configureren**. Elk scherm en elke optie:
[Configuration](../CONFIGURATION.md) (Engels).

### P1/P2 MQTT-bridge

Met de P1/P2 MQTT-bridge van Arnold Niessen (geen ESPAltherma nodig):

1. Kies op het eerste scherm de familie van je buitenunit, of typ de code
   van het typeplaatje (bijv. `EDLA04E2V3`) en kies eronder **Add custom
   item** (de `+`-regel). Kies als gegevensbron **P1/P2 MQTT-bridge**. Wordt
   er een bridge gevonden en geen ESPAltherma, dan staat die al
   geselecteerd. *Unitmodel volgens ESPAltherma* blijft `—`: de bridge meldt
   het model niet.
2. Het volgende scherm toont welke entiteit van de bridge welke waarde
   bevat, ingevuld op basis van de namen, met de waarde van nu. Controleer,
   pas aan waar nodig en laat een veld leeg als je unit dat onderdeel niet
   heeft (koeling, bijverwarming, vat, gasketel).
3. Dan kies je het exacte model (een getypte code staat al geselecteerd),
   zonder ESPAltherma-sensor. Staat je model er niet bij: zie
   [Je model staat er niet bij](../MODEL_COMPATIBILITY.md#your-model-is-not-listed) (Engels).
4. Daarna gaat de wizard verder zoals hierboven.

![Stap P1/P2 MQTT-bridge](../images/setup/nl/11-p1p2-map.png)

**Instellingen wijzigen via de bridge** ([#603](https://github.com/elRadix/daikin_cycle_ml/issues/603)): field settings (ook de
stooklijn 1-00..1-03) en de stille modus wijzigen werkt op split hybrides,
mogelijk op de EJHA04* monobloc hybrides, en niet op de meeste of alle
full-electrics. De AWT-offset werkt op alles. De bridge meldt een
genegeerde wijziging niet terug, dus de blueprints schrijven field settings
en stille modus alleen op units die ze aannemen. Kies het juiste model: de
bridge meldt het model niet.

Zet in de bridge de tellers aan (`switch.<prefix>_bridge_counter_request_function`),
dan komen ook de energietellers en de veldinstellingen binnen. Alles over
de bridge: [P1/P2 MQTT bridge](../P1P2.md) (Engels).

## 4. Het eerste uur

**Binnen een minuut:**

- `sensor.daikin_cycle_ml_bron_gezondheid` onder 30 s;
- `binary_sensor.daikin_cycle_ml_bron_verouderd` en
  `binary_sensor.daikin_cycle_ml_ontbrekende_attributen` uit.

**Binnen een uur:** de cyclusstatus wisselt tussen `idle` en `running` met
de compressor, en het aantal cycli van vandaag telt de eerste afgesloten
cyclus.

**Gebeurt er niets?** Draait de compressor echt (thermisch vermogen boven
0)? Komt het toerental boven de drempel (Configureren → Apparaat)? Is de
bron vers en volledig (zie hierboven)? Meer:
[Troubleshooting](../TROUBLESHOOTING.md) (Engels).

Entiteit-id's volgen de taal van Home Assistant; zoek op het einde van de
id als een voorbeeld niet overeenkomt.

**Energie.** Configureren → Energie toont wat Daikin Cycle ML zelf vond:
zonnepanelen, prijzen (ook dynamische, zoals Nord Pool), thuisbatterij,
gas, de P1-kwartierpiek en de boilerinhoud uit de modelcode. Wijzig alleen
wat niet klopt ([Configuration §4.9](../CONFIGURATION.md#49-energy), Engels).

**Warmwaterverbruik.** Met een boiler op R5T meet de sensor
`dhw_usage` elke tapbeurt (val van de boilertemperatuur), de stilstandsverliezen
en de hoogste temperatuur die de warmtepomp zonder elektrisch element haalt.
R5T zit halverwege de boiler: zie de waarden als schatting
([Entities](../ENTITIES.md#hot-water-usage), Engels).

**Besparing.** De sensor `savings` vergelijkt elke afgesloten dag met je
eigen vastgelegde basislijn: wat de warmtepomp van toen bij hetzelfde weer
voor dezelfde warmte en hetzelfde warm water zou hebben verbruikt. Een
getal verschijnt pas na 7 beoordeelde dagen en een meetbaar verschil.
Opnieuw beginnen kan met de actie `daikin_cycle_ml.reset_savings_baseline`
([Reports §9](../REPORTS.md#9-savings), Engels). Het tabblad **Besparing**
van de Rapportenkaart toont het per dag, week, maand of seizoen, met het
lopende totaal en de beste en zwakste dag.
De totalen `savings_total`, `avoided_cost_total`, `heat_cost_total` en
`green_energy_total` houdt Home Assistant jaren bij: zet ze in een
statistiekgrafiek of het Energie-dashboard
([Entities](../ENTITIES.md#totals-for-long-term-statistics), Engels).

**Planning van vandaag.** De sensor `plan` toont de dag per uur: wat er
gemeten is (buitentemperatuur, compressorruns, boilertemperatuur) en
daarna de voorspelling en het plan (stroomprijs met goedkope en dure
uren, zonne-energie, de geplande boilercurve). Acties zijn een
warmwateropwarming in het goedkoopste uur ervoor en uren om voor te
stoken of uit te rollen, elk met de verwachte besparing (berekend, niet
gemeten). Er wordt niets geschakeld
([Entities](../ENTITIES.md#plan), Engels). In de Plannerkaart toont
**⚙ Instellingen** de energiegegevens: afnameprijs, terugleverprijs,
zonneprognose en boiler, elk met waar ze gevonden zijn (Energiedashboard,
een prijsintegratie zoals Nord Pool, de modelcode of je eigen instelling),
met links naar de instellingen van het Energiedashboard en naar
Configureren → Energie.

**Klaar en terugblik.** Voor je een blueprint aanzet toont de sensor
`control` per blueprint wat klaar is (`readiness`, bijvoorbeeld 3 van 4)
en wat hij over je laatste 30 dagen zou hebben gedaan (`backtest`: kWh
bespaard, aantal wijzigingen, koude uren)
([Blueprints](../BLUEPRINTS.md#ready-and-backtest), Engels).

**Eerst advies.** Elke blueprint heeft een instelling *Mode*. Met
*Advise only* verandert hij niets aan de warmtepomp: hij meldt wat hij zou
doen, wanneer, waarom en welk effect je mag verwachten, en de
Efficiency-kaart toont dat onder Control → Advice. De curve-sync kan met
*Propose only* eerst de punten tonen die hij zou wijzigen (oud → nieuw).
Met *Ask* komt het advies als melding met **Toepassen** en **Negeren**;
na Toepassen voert de blueprint precies die stap uit. Een dagelijks
adviesoverzicht zet je aan bij Configureren → Meldingen
([Blueprints](../BLUEPRINTS.md#advice-first), Engels).

## 5. De kaarten

Drie kaarten die de integratie zelf levert, zonder frontendkaarten uit de Marketplace:
**Kaart toevoegen → zoek *Daikin*** → Daily summary, Efficiency of
Performance. Ze volgen de taal van Home Assistant (Nederlands inbegrepen)
en de donkere modus. Na een update ververs je de browser één keer
(`Ctrl`+`Shift`+`R`; in de app: naar beneden trekken).
[Overzicht van de kaarten](../../dashboard/README.md) (Engels).

**Weersverwachting.** De warmtevraag-prognose (Woning-, Efficiency- en
Rapportenkaart) is veel beter met een weersverwachting; zonder vragen de
kaarten erom. Installeer de gratis integratie
[Open-Meteo Enhanced](https://github.com/sayurin/open_meteo_local) (geen
account, geen API-sleutel, bewolking per uur), voeg die toe voor je zone
*Thuis* en kies de `weather.*`-entiteit bij Configureren → Woningprofiel →
*Weersverwachting*.

## 6. Hulp

- Onderaan elke kaart: **Diagnose voor een foutmelding → Downloaden** of
  **Kopiëren**; voeg het bestand toe aan een
  [issue](https://github.com/elRadix/daikin_cycle_ml/issues/new/choose).
- Vragen: [discussies](https://github.com/elRadix/daikin_cycle_ml/discussions)
  of het ESPAltherma-topic op Tweakers.
- [FAQ](../FAQ.md) (Engels).
