# Building: heat loss, degree days and the thermal battery

Current v2 separates electricity from net delivered space heat and space-heating demand. The live chart and tomorrow forecast can show a persistence fallback when no weather source is configured. Linked window contacts with missing or uncertain evidence exclude that learning window conservatively, separately from an observed open window. Unknown is never assumed closed. See [the beta guide](BETA.md) for accepted-night learning progress and [equipment night evidence](NIGHT_EVIDENCE.md) for separate on-demand diagnostics.

Daikin Cycle ML measures **your house** from the data your heat pump already
sends: how much heat it loses per degree (the heat-loss coefficient **UA**),
the heat it needs on the coldest day, how it compares with the installer's
calculation, the weather-corrected consumption (degree days) and, with
underfloor heating, how much heat the floor stores.

Nothing extra is needed to start. The home profile (floor area and a few
more fields) only adds W/m², the insulation class and the comparisons.

**[What you get](#1-what-you-get)** · **[What it needs](#2-what-it-needs)** · **[Setup](#3-setup)** · **[How UA is measured](#4-how-the-heat-loss-ua-is-measured)** · **[When a value appears](#5-when-a-value-appears)** · **[Peak load and class](#6-peak-load-wm²-and-class)** · **[Thermal battery](#7-the-thermal-battery-heat-balance-and-turnover-point)** · **[Degree days](#8-degree-days)** · **[The card](#9-the-building-card)** · **[Sensors](#10-sensors)** · **[Services](#11-services)** · **[Repairs](#12-repair-notice)** · **[Data and privacy](#13-where-the-data-lives)** · **[Troubleshooting](#14-troubleshooting)** · **[FAQ](#15-faq)**

---

## 1. What you get

| Value | Meaning | Example |
|---|---|---|
| **Heat loss (UA)** | Watts the house loses per °C between inside and outside | 260 W/K ± 4 |
| **Peak load** | Heat needed at the design temperature (for example −7 °C outside, 20 °C inside) | 7.0 kW |
| **W/m² and class** | Peak load per m² of floor, with the insulation class | 35 W/m², well insulated |
| **Installer comparison** | The measured peak against the installer's heat-loss calculation | −10 % |
| **Internal gains** | Heat from people, appliances and the sun that the heat pump does not have to give | 220 W |
| **Heating limit** | Outdoor temperature above which the house needs no heating | 20 °C |
| **Turnover point** | Outdoor temperature above which even the lowest compressor speed gives more heat than the house needs: the heat pump starts switching on and off | 10 °C |
| **Heat balance** | Heat the heat pump gives now minus what the house loses now | −4.2 kW |
| **Thermal battery** | Heat stored in the screed of an underfloor system, and how long it keeps the room warm | 12.7 kWh, 3 h |
| **Degree days** | How cold a day or season was, and heat per degree day (consumption corrected for the weather) | 5.3 kWh/DD |

## 2. What it needs

| Data | From | Needed for |
|---|---|---|
| Water flow | ESPAltherma `Flow sensor (l/min)`, the P1/P2 bridge, or a mapped flow entity | Heat loss, peak load, balance, battery |
| Leaving and return water | ESPAltherma R2T / R1T and R4T, or the P1/P2 bridge | Same |
| Outdoor temperature | The unit's R1T, or an outdoor sensor from the home profile | Everything |
| Room temperature | The room sensor chosen in the setup, the unit's own reading, or the P1/P2 thermostat | Heat loss, battery |
| Floor area | Home profile | W/m², class, battery |
| Heat emitters, screed | Home profile | Battery |

**Heat is always measured as flow × (leaving − return water).** Electricity ×
COP is never used for the heat loss: in the simulation it was 15 to 43 % off.
Without a flow measurement the heat loss stays unknown and a repair notice
says so ([§ 12](#12-repair-notice)).

Hot water and cooling are left out. A defrost counts negative: it takes heat
back from the water. A hybrid's own gas boiler heats the same water before the
R2T sensor, so its heat counts: the house needs it, whoever makes it. Time with
an external boiler is left out, because its heat is not in the measurement.

## 3. Setup

Nothing to do for the heat loss itself: it starts on the first heating day
after the update. On the first start the integration also fills earlier
days from the history it keeps (COP samples and the room temperature of
each run); those days are marked *rebuilt from history*. Their defrost
correction is an estimate (spread over the gaps between samples, #1566).

**Configure → Home profile** (all optional; 0 or *Unknown* = not set):

| Field | Used for |
|---|---|
| Heated floor area (m²) | W/m², the class, the thermal battery |
| Type of home, build period | Shown on the card; not used in the calculation |
| Heat emitters | *Underfloor* or *Mixed* turn on the thermal battery |
| Screed thickness (cm) | The battery's capacity (6 cm when not set) |
| Floor heating area (m²) | Only the floor with heating pipes ([#655](https://github.com/elRadix/daikin_cycle_ml/issues/655)). Set it on a mixed house (radiators plus a heated kitchen floor) or wherever only part of the floor is heated; 0 = the heated floor area × the share of the heat emitters |
| Design outdoor temperature (°C) | The peak load. Belgium and the Netherlands: about −7 to −10 °C. Default −7 |
| Reference indoor temperature (°C) | The peak load. Default 20 |
| Calculated heat loss (W) | The installer's or EPB value at the design temperature, compared with the measured peak |
| Outdoor sensor | A sensor in the shade, used instead of the unit's own outdoor sensor (sun on the unit and defrosts bias that one) |
| Room temperature from | *Automatic*: the room sensor from the setup, or without one the unit's or P1/P2 thermostat's own reading. While a chosen room sensor is unavailable the room is unknown. *Room sensor only*, *Heat pump / thermostat only*, or *Mean of both* (the average of the two when they are within 3 K: two rooms say more about the whole house) |

The same fields can be edited on the Building card (Profile tab, the same
fields in the same order, under the headings Home, Heating, Design and
installer, Sensors and forecast) or with the service
`daikin_cycle_ml.set_home_profile` ([§ 11](#11-services)). Saving reloads
the integration, as saving Configure does, and the tab then shows the saved
values (#571).

The room sensor itself is chosen in the setup (Configure → Device → *Indoor
temperature sensor*). A sensor in the main living space works best.

### Which floor area counts?

Include all floors inside the insulated shell, even rooms without their own
heater. A house with 120 m² inside the insulation and 9 m² of kitchen floor
heating has a whole-home area of **120 m²** and a floor heating area of
**9 m²**. The usable area on the energy label can help if it covers the
same spaces. Configure flags a saved area below 30 m² or a matching load
above 250 W/m². Check the figure and keep it if it is correct.

**EN** Include bedrooms kept at 15 °C, the hall, stairs, landings and toilet, even without radiators. Exclude an unheated garage, shed, crawl space, cold attic above an insulated floor and conservatory outside the insulation. Cooler rooms can lower the apparent W/K and W/m² when the warmer living room is the reference. Compare homes at similar room temperatures.

**NL** Tel slaapkamers op 15 °C, hal, trap, overloop en toilet mee, ook zonder radiator. Laat een onverwarmde garage, schuur, kruipruimte, koude zolder boven een geïsoleerde vloer en serre buiten de isolatie weg. Koelere kamers kunnen de W/K en W/m² lager doen lijken als de warmere woonkamer de referentie is. Vergelijk woningen bij vergelijkbare kamertemperaturen.

**FR** Comptez les chambres à 15 °C, le hall, les escaliers, les paliers et les toilettes, même sans radiateur. Excluez le garage non chauffé, la remise, le vide sanitaire, les combles froids au-dessus d’un plancher isolé et la véranda hors de l’enveloppe isolée. Si le séjour plus chaud sert de référence, des pièces plus fraîches peuvent réduire les valeurs apparentes en W/K et W/m². Comparez les logements à températures intérieures similaires.

**IT** Includi camere a 15 °C, ingresso, scale, pianerottoli e bagno, anche senza radiatori. Escludi garage non riscaldato, capanno, vespaio, sottotetto freddo sopra un solaio isolato e veranda fuori dall’involucro isolato. Se il soggiorno più caldo è il riferimento, le stanze più fresche possono ridurre i valori apparenti in W/K e W/m². Confronta case con temperature interne simili.

## 4. How the heat loss (UA) is measured

**One point per day.** Each day gives:

- the mean space-heating power over the day (flow × ΔT, kW);
- the mean room minus outdoor temperature (K);
- the sun (hours at full height, from Home Assistant's `sun`).

**One line through the points.** A weighted fit of

    power = UA × (room − outdoor) − internal gains − sun gain × sun

gives UA (the slope, W/K), the internal gains (W) and the sun gain. Recent
days weigh more (60-day half-life), so the value follows insulation work.
The sun term is only fitted on days with a measured sun: at least 7 of
them, varying enough between the days. Days rebuilt from history have no
sun value and take the mean of the measured days, so they never steer the
sun gain; a negative sun gain (the sun cannot cool the house) drops the
term.
The fit uses the last 120 days.

**A day counts when:**

| Check | Why |
|---|---|
| Heat measured for at least 90 % of the day (hot-water time and a stopped pump count as measured: the house gets no heat then; a day rebuilt from history counts when 90 % of its heating runtime was measured) | A partly measured day under-counts the heat |
| Room drifted at most 0.5 K; with underfloor heating and a floor area in the home profile, at most 2 K, and the heat the screed stored or gave back (screed capacity × drift) is taken off the day's heat | A changing room temperature means heat went into or came out of the floor. Once the whole house's heat storage is learned from night cooling (below), that capacity replaces the screed's |
| Defrost at most 10 % of the day | Long defrosts disturb the measurement |
| Room − outdoor at least 3 K | On mild days the gains dominate |
| The unit gave heat that day (otherwise: *Heating was off*) | Without heat only the cooling down of the room is left |

Days left out are counted per reason (card: Heat loss tab, sensor attribute
`rejected`).

**Steady nights, a cross-check.** Nights between 00:00 and 07:00 have no sun
and few gains. A night counts when it is almost fully measured, the room
drifted at most 0.2 K, defrost took at most 10 % and it was at least 10 K
colder outside. The median over 5 or more such nights is shown next to the
daily fit (`ua_night_w_k`). Internal gains are not counted, so it is a lower
limit: the heat loss should be above it. A fit below it is doubtful.

**The whole house's heat storage, learned from cooling** (#655). Walls,
floors and furniture store heat too, not only the screed. On nights when the
compressor is off for at least 2 hours, the room falls towards the outdoor
temperature as

    T(t) = T_out + (T_0 − T_out) × e^(−t / tau)

A night counts when the room sensor (hourly statistics of the recorder)
falls steadily for at least 3 hours between 21:00 and 07:00 (skipping the
first half hour after the stop, no rise above 0.1 K, at least 0.2 K in all)
and stays at least 3 K above outside (the outdoor sensor of the home
profile, else the day's mean). `tau` (hours) is the house's time constant;
its median over the last 60 days is published from 3 nights (confidence
low, medium from 6, high from 12). With the heat loss: whole-house
capacity C = tau × (UA − gains ÷ (room − outdoor)) in kWh/K, used by the drift correction above and by
the "keeps warm" time of radiator and mixed homes (§7). Values: model_state
`house_cooldown`, diagnostics section `house_cooldown`, attributes
`house_tau_h`, `house_capacity_kwh_k`, `house_cools_1k_h` of the heat
balance sensor. A room sensor is needed; a night with a window open, a
stove or sun gives a tau outside 5 to 500 h and is left out.

**Uncertainty.** `sigma_w_k` is the standard error of UA. It shrinks with
more days and a wider outdoor range: a few frost days help a lot.

**Every day against the fit.** Once the heat loss is published, each
finished day gets its own heat loss, the heat the house should have needed
and the electricity the heat pump should have used, next to the actual, plus
a forecast made only from the day before. Week, month, year, season and any
date range add them up. See [Reports: expected against actual](REPORTS.md#11-expected-against-actual).

## 5. When a value appears

The heat loss is published once:

- there are at least **14 valid days**;
- the outdoor temperature varied by at least **6 K** between them;
- the line explains the data (**r² ≥ 0.4**), or the heat loss itself is
  known within 5 % while single days scatter around the line (a floor
  that stores heat, a fixed flow temperature that overheats mild days):
  the attribute `scatter` is then true.

Internal gains cannot be negative. When the free fit gives negative gains
(the house got more heat on mild days than the line says, typical of a
flat curve) the line is fitted through zero and `gains_clamped` is true.

Until then the sensor `building_heat_loss` is *unknown*, the provisional
value is in its attribute `ua_w_k_learning`, the card shows *Learning: n of
14 valid days* with the reason, and the chart's line is dashed.

| Reason | Meaning |
|---|---|
| `too_few_days` | Fewer than 14 valid days |
| `small_outdoor_spread` | Not enough colder and milder days yet |
| `poor_fit` | The days do not fit one line yet |
| `no_spread` | All valid days are alike |
| `no_flow_measurement` | No day had a flow value |

## 6. Peak load, W/m² and class

    peak load = UA × (reference indoor − design outdoor)

At 260 W/K, 20 °C inside and −7 °C outside: 260 × 27 = 7.0 kW.
`at_comfort_kw` uses your measured room temperature instead of 20 °C.

**W/m²** = peak load ÷ floor area. The class is shown only when the
uncertainty is at most 15 % of UA:

| W/m² at the design temperature | Class |
|---|---|
| ≤ 15 | Passive house |
| ≤ 30 | Very well insulated |
| ≤ 50 | Well insulated |
| ≤ 80 | Moderately insulated |
| > 80 | Poorly insulated |

**Installer comparison**: with *Calculated heat loss* set,
`installer_diff_pct` = (measured − calculated) ÷ calculated. Within 15 % is
close. A calculation is usually a little high: it assumes no internal gains
and a colder room-to-room situation.

## 7. The thermal battery, heat balance and turnover point

**Heat balance** (sensor `building_heat_balance`, every 30 s):

    balance = heat the heat pump gives now − what the house loses now
    house loses now = UA × (room − outdoor) − internal gains

Positive: the floor charges. Negative: the floor discharges (compressor off,
or less heat than the house loses).

**Stored heat** (underfloor or mixed heating with a floor area):

    capacity = floor area × screed thickness × 0.556 kWh/(m³ K) × 3 K

(screed about 2000 kg/m³ and 1 kJ/(kg K); the floor may run about 3 K above
the room before you feel it). Mixed systems count half the area, unless
the *Floor heating area* is set: then that area counts, for any heat
emitters (a mixed house of 130 m² with 9 m² of floor heating: 0.9 kWh
instead of 6.5 kWh; `floor_from`: `floor_heating_area` or `share`). The stored
heat is the running sum of the balance, kept between empty and full. It
starts as an estimate (half full) and is exact once the floor has been full
or empty once (`settled`). It survives a restart.

**Keeps the room warm for** = stored heat ÷ what the house loses now
(underfloor heating). On radiator and mixed homes, once the whole house's
heat storage C is learned (§4), it is C ÷ what the house loses now: how long
the room takes to fall about 1 °C (`keeps_from`: `floor` or `house`). The
card also says how fast the house cools: 1 °C in `house_cools_1k_h` hours
with the heating off, at 15 °C above outside.

**States**: *Charging* (more heat in than out), *Full* (the floor is full,
or in balance), *Compressor off* (the floor gives back its heat).

**Turnover point**: the outdoor temperature where the heat at the lowest
compressor speed equals what the house needs. It is learned from your own
runs at minimum speed (COP samples of space heating, within 15 % of the
learned minimum speed, or the slowest tenth of the samples), fitted against
the outdoor temperature:

    UA × (room − T) − gains = heat at minimum speed (T)

Above it the heat pump cannot run slowly enough and starts switching on and
off; a lower water temperature or a wider room-thermostat band helps. It
appears after about 20 readings at minimum speed.

Until then, the card can show an explicitly labelled **datasheet
estimate** for these exact outdoor models:

| Outdoor nameplate | Minimum heat at A7/W35 | Daikin source |
|---|---:|---|
| ERLQ004CAV3, ERLQ006CAV3, ERLQ008CAV3 | 1.80 kW | [Installer reference guide 4PEN384973-1A, §14.7.1, p. 101](https://www.daikin.eu/content/dam/document-library/Installer-reference-guide/heat/air-to-water-heat-pump-low-temperature/ERLQ004-008CV3-CW1%2C%20EHVH-CB%2C%20EHVX-CB_4PEN384973-1A_Installer%20reference%20guide_English.pdf#page=101), with listed EHBH/X or EHVH/X indoor units |
| EDLQ05CAV3, EDLQ07CAV3, EBLQ05CAV3, EBLQ07CAV3 | 1.80 kW | [Installer reference guide 4PEN405544-1A, §14.7.1, p. 107](https://www.daikin.co.uk/content/dam/document-library/installation-manuals/heat/air-to-water-heat-pump-low-temperature/eblq-cv3/EBLQ-CV3_EDLQ-CV3_4PEN405544-1A_Installation%20Manuals_English.pdf#page=107), Condition 1(a) |
| EVLQ05CAV3, EVLQ08CAV3 | 1.80 kW | [Hybrid installer guide 4PNL355634-1A, §15.7.1, p. 118](https://www.daikin.eu/content/dam/document-library/Installer-reference-guide/heat/hybrid-heat-pump/EVLQ-CV3%2CEHYHBH-AV32%2CEHYHBX-AV3_EHYKOMB-AA_4PNL355634-1A_Installer%20reference%20guide_Dutch.pdf#page=118), Condition 1(a), [heat pump with boiler bypassed](https://www.daikin.eu/content/dam/document-library/catalogues/heat/hybrid-heat-pump/ehyhbh-av3/Daikin%20Altherma%20hybrid%20heat%20pump_ECPEN14-729_Catalogues_English.pdf#page=10) |

A7/W35 here is 7 °C outdoor dry bulb / 6 °C wet bulb and 35 °C leaving
water, with a 5 K water temperature difference. The monobloc and hybrid entries use
the matching CV3 app model keys when the outdoor unit was selected
directly. A hybrid indoor code alone cannot establish the outdoor rating.
The estimate has no role in boiler switching. A conflicting typed code, another size, a phase variant, or a
size inferred from a family name is not a match. Nominal and maximum
heating output, cooling output and minimum flow are not substitutes.
The estimate treats the minimum rating as constant and is shown only
within the outdoor range of a published, non-scattered UA fit. Actual
minimum output can vary with outdoor and water temperatures. A measured turnover point takes
precedence. If neither source is available, the card waits and existing
automation fallbacks remain unchanged. The estimate never controls
blueprints, the heating season or forecast trim.

The **heating limit** is a
different value: the outdoor temperature where the house needs no heat at
all (room − gains ÷ UA).

## 8. Degree days

Degree days say how cold a day was; heat per degree day compares periods
with different weather (lower is better). The method follows the country
of Home Assistant or Configure → Advanced → Season (`nl18`, `nl18w`,
`be1515`, `be165`, `fr18`, `fr17`, `fr15`; see
[Reports](REPORTS.md#5-degree-days)).

| Sensor | Shows |
|---|---|
| `degree_days_today` | So far today (live); every method, yesterday and the season as attributes |
| `heat_per_degree_day` | Heating kWh per degree day over the last 7 days; 30 days, the season and the same period last season as attributes |

## 9. The Building card

Add it with **Edit dashboard → + Add card → Daikin Cycle ML · Building**, or:

    type: custom:daikin-building-card

| Tab | Shows |
|---|---|
| Live | A cross-section of the house as it runs now: the water from the outdoor unit to your heat emitters (underfloor loops, radiators, fan coils, a mix, or two storeys), heat leaving through roof and walls, the floor battery, solar panels and a night sky. Every part, tile and bar opens an explanation with your live numbers |
| Overview | Heat loss, peak load, W/m² with the class, heat per degree day, degree days today; the installer comparison |
| Thermal battery | The house with the room and outdoor temperature and the floor as a battery; the heat balance; how long the floor keeps the room warm; the turnover point and heating limit; the state |
| Heat loss | Every valid day as a dot with the fitted line (newest orange, rebuilt days as rings, days measured less than 95 % paler); the fit; the steady-night check; the days left out and why |
| Degree days | Today, yesterday, the season; kWh per degree day over 7 / 30 days, the season and the same period last season |
| Profile | The home profile as a form: change a field and press *Save* (needs an administrator) |

Options: `default_tab`, `title`, `language`, `device_id`, and for the Live tab
`emitters`, `upstairs`, `pv_entity`, `boiler`, `night`. More in the
[card's README](../dashboard/cards/daikin-building-card/README.md). The
Performance card shows one line from the same data: what the house needs at
today's outdoor temperature next to what the heat pump gives.

## 10. Sensors

| Sensor | State | Main attributes |
|---|---|---|
| `building_heat_loss` | W/K (when published) | `ua_w_k_learning`, `sigma_w_k`, `gains_w`, `solar_w`, `r2`, `balance_point_c`, `valid_days`, `rejected`, `reconstructed_days`, `ua_night_w_k`, `nights`, `turnover_c`, `turnover_advice` (source and advisory estimate), `pmin`, `points` (one per valid day, not recorded) |
| `building_peak_load` | kW | `at_comfort_kw`, `design_temp_c`, `ref_indoor_c`, `installer_calc_w`, `installer_diff_pct`, `profile` |
| `building_specific_load` | W/m² | `class`, `floor_area_m2` |
| `building_heat_balance` | kW | `mode`, `heat_pump_kw`, `house_loss_kw`, `stored_kwh`, `capacity_kwh`, `level_pct`, `keeps_warm_min`, `turnover_c`, `heating_limit_c`, `settled` |
| `degree_days_today` | DD | `today_all`, `yesterday`, `season_dd`, `season_since` |
| `heat_forecast` | kWh today (expected) | `expected_so_far_kwh`, `actual_so_far_kwh`, `delta_kwh`, `delta_pct`, `today_heat_kwh`, `tomorrow_el_kwh`, `tomorrow_cop`, `forecast_error_pct`, `confidence`, `hourly` (not recorded); see [Reports](REPORTS.md#12-the-heat-forecast-sensor) |
| `heat_per_degree_day` | kWh/DD | `week`, `month`, `season`, `last_season` |

The heat loss is refitted every night after the reports are built, at
startup and with the service `recompute_building`.

## 11. Services

**`daikin_cycle_ml.set_home_profile`**: change the home profile. Fields
left out keep their value; `null` clears one.

    service: daikin_cycle_ml.set_home_profile
    data:
      floor_area_m2: 185
      heating_system: underfloor
      screed_thickness_cm: 7
      floor_heating_area_m2: 0
      design_temp_c: -8
      calc_heat_loss_w: 8500
      room_source: combined

**`daikin_cycle_ml.recompute_building`**: fill days that still miss
building values from the history kept, and refit the heat loss now. When
days changed, their expected-against-actual blocks are judged again (#583).
Returns
`rebuilt_days`, `valid_days`, `published`, `ua_w_k`, `reason` and
`ua_night_w_k`.

## 12. Repair notice

*Heat loss needs a flow measurement* appears in Settings → Repairs when the
heat-loss fit found no day with a flow value. Check that ESPAltherma reads
`Flow sensor (l/min)` (or that the P1/P2 bridge publishes `sensors_flow`).
It disappears by itself once a day is measured.

## 13. Where the data lives

- One row per day in the integration's database, table `daily_stats` (the
  same rows as the [Reports](REPORTS.md)): `indoor_mean`, `indoor_drift`,
  `heat_sh_signed_kwh`, `heat_sh_s`, `sun_h`, `outdoor_building_mean` and
  the `night_*` fields. Rebuilt days carry `building_reconstructed`. See
  [Database](DATABASE.md).
- The running day and the floor's stored heat are saved every 15 minutes
  and restored after a restart.
- The home profile is in the integration's options. The floor area is not
  in the diagnostics.
- Everything stays local.

## 14. Troubleshooting

| Symptom | Check |
|---|---|
| *Learning* for weeks | The heat loss needs colder and milder days; check *Days left out* on the Heat loss tab |
| Many days *Heat measured less than 90 %* | The flow or water temperatures were missing for part of the day (source offline, no flow sensor). Hot water and pump stops count as zero heat, not as missing |
| Many days *No room or outdoor temperature* | Days rebuilt from before the room sensor was set. Check the room sensor in Configure: after the change (or with *Recompute building*) the days get their room temperature from the sensor's long-term statistics |
| Many days *Room temperature drifted* | A setback schedule or a sun-heated room: use a sensor in a steady room, or *Mean of both* |
| UA looks too high | Check the room sensor (a cold room raises UA) and use an outdoor sensor in the shade |
| The night check differs a lot from the daily fit | Large gains during the day (sun, cooking, fireplace); the night value is closer to the bare heat loss |
| No battery on the Thermal battery tab | Set *Heat emitters* to underfloor (or mixed) and the floor area |
| *Turnover point* stays empty | It needs about 20 samples at the lowest compressor speed: mild weather brings them |
| No room temperature at all | Choose a room sensor in Configure → Device, or set *Room temperature from* to the heat pump / thermostat reading |

## 15. FAQ

**My house is well insulated but the card says poor.** Check the area shown
under *Peak load*: use all heated rooms, not only the floor with heating
pipes. Below 30 m² or above 250 W/m² the card hides the insulation class and
links to *Profile*. These are sanity checks, not a judgment about small homes.
Radiators and underfloor heating both use the same delivered-heat calculation;
the floor area with pipes is a separate input for floor heat storage.

**Heat loss went up during the first week.** An early estimate is provisional.
Sun and internal gains may not be separated yet, so the first estimate can be
low. A published estimate with a scatter warning is useful as a broad guide,
but should not be used by itself for equipment sizing. At a 28 K indoor-to-
outdoor design difference, 50 W/m² corresponds to about 179 W/K for 100 m²
or 268 W/K for 150 m².

**NL. Waarom staat er ‘slecht geïsoleerd’ of stijgt het warmteverlies?**
Vul de totale verwarmde oppervlakte in, niet alleen de vloer met buizen.
Een eerste schatting kan laag zijn zolang de zonnewarmte en interne
warmtewinsten nog niet apart zijn bepaald.

**FR. Pourquoi la classe est-elle mauvaise ou les déperditions augmentent-elles ?**
Indiquez toute la surface chauffée, pas seulement la surface avec des tuyaux.
La première estimation peut être basse tant que les apports solaires et
internes ne sont pas séparés.

**IT. Perché la classe è bassa o le dispersioni aumentano?**
Inserisci la superficie di tutte le stanze riscaldate, non solo il pavimento
con tubazioni. La prima stima può essere bassa prima che il modello separi
gli apporti solari da quelli interni.


**Does it change anything on my heat pump?** No. It only reads.

**Why not use the electricity and COP?** The COP from electricity has its own
errors; the heat loss would be 15 to 43 % off. Flow × ΔT is the heat itself.

**Does it work with the P1/P2 bridge?** Yes: the bridge provides flow,
leaving and return water, outdoor, defrost and mode; its room-thermostat
temperature is used when no room sensor is set.

**Does a hybrid with a gas boiler work?** Yes. On a hybrid the leaving
water is measured after the boiler (R2T), so the heat of both counts towards
the heat loss of the house. Without an R2T value, or with an external boiler,
boiler time counts as not measured.

**How accurate is it?** In the simulation (two houses, five seasons), the
daily fit was within 1 to 5 % of the true value after 60 days. On a real
installation the first month gave 260 W/K, the same as a separate
calibration.
