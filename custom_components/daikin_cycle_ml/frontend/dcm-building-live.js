/*
 * Daikin Cycle ML — Building card: the Live tab. Part of
 * custom:daikin-building-card. A cross-section of the house with what
 * happens now: water from the heat pump to the heat emitters (underfloor
 * loops seen in section, radiators, fan coils, or a mix), heat leaving
 * through the roof and walls, the floor as a battery, solar panels on the
 * roof (optional power sensor) and a night sky after sunset. Every part is
 * a button with an explanation. Pure functions: tested under Node.
 */
(function () {
  "use strict";

  const P = (window.DaikinBuildingCardParts = window.DaikinBuildingCardParts || {});
  const EMITTERS = ["auto", "underfloor", "radiators", "mixed", "fan_coils", "underfloor+fan_coils", "radiators+fan_coils", "underfloor+radiators+fan_coils"];
  const HOT = "#E53935", COLD = "#1E88E5", DEFROST = "#29B6F6";

  /* texts: same keys and placeholders in every language (test_495_building_live.py) */
  const T = {
    pl: {
      out: "Na zewnątrz", room: "Pomieszczenie", hp: "Pompa ciepła", sup: "Temperatura zasilania", ret: "Temperatura powrotu", floor: "Ciepło w podłodze",
      rad: "Grzejnik", fc: "Klimakonwektor", walls: "Straty ciepła", pv: "Panele fotowoltaiczne", in_: "Pompa ciepła", loses: "Straty ciepła budynku", solar: "Fotowoltaika",
      bal_c: "Podłoga gromadzi ciepło", bal_d: "Podłoga oddaje ciepło", bal_s: "Równowaga cieplna", bal_cw: "Budynek się nagrzewa", bal_dw: "Budynek się wychładza",
      t_ua: "Straty ciepła", t_peak: "Szczytowe obciążenie", t_keeps: "Przewidywany czas utrzymania temperatury", t_dd: "Stopniodni", t_pv: "Z fotowoltaiki", grid: "Szacowany pobór z sieci:",
      share: "Fotowoltaika pokrywa do {p} % poboru pompy", tap: "Dotknij elementu budynku, aby zobaczyć szczegóły", close: "Zamknij", h: "{h} h",
      to_floor: "ogrzewania podłogowego", to_rad: "grzejników", to_fc: "klimakonwektorów", and: " oraz ",
      p_hp: "Pompa dostarcza teraz {heat} kW ciepła. Przepływ wody: {flow} l/min, różnica temperatur ΔT: {dt} K.", p_buh: " Pracę wspomaga grzałka.",
      p_off: "Sprężarka jest wyłączona.", p_keeps: " Podłoga będzie oddawać ciepło przez około {d}.",
      p_defrost: "Trwa odszranianie. Urządzenie przez kilka minut pobiera część ciepła z wody w obiegu. Wpływ na temperaturę w pomieszczeniu jest niewielki.",
      p_water_unknown: "Brak potwierdzenia bieżącego przepływu lub przekazywania ciepła w obiegu ogrzewania pomieszczeń.",
      p_unknown_scope: "Nie można potwierdzić bieżącego ogrzewania pomieszczeń.",
      p_non_space: "Ogrzewanie pomieszczeń nie przekazuje teraz ciepła do budynku.",
      p_sup: "Woda o temperaturze {lwt} °C (nastawa {sp} °C) płynie do {to} z przepływem {flow} l/min. Im szybszy puls na wskaźniku, tym większy przepływ.",
      p_ret: "Woda wraca z temperaturą {ret} °C, o {dt} K niższą. Ta różnica odpowiada ciepłu oddanemu w budynku.",
      p_floor_none: "Grzejniki i klimakonwektory magazynują niewiele ciepła. Po wyłączeniu sprężarki pomieszczenie szybko zaczyna stygnąć. Wylewka ogrzewania podłogowego może oddawać ciepło przez kilka godzin.",
      p_floor_set: "W karcie Profil wybierz ogrzewanie podłogowe i podaj powierzchnię oraz grubość wylewki, aby zobaczyć, ile ciepła gromadzi podłoga.",
      p_floor: "Podłoga zmagazynowała {stored} z {cap} kWh ({lvl} %).", p_floor_c: " Pompa dostarcza więcej ciepła, niż budynek traci. Podłoga gromadzi nadwyżkę.",
      p_floor_d: " Budynek traci więcej ciepła, niż dostarcza pompa. Podłoga oddaje zmagazynowane ciepło.",
      p_rad: "Woda o temperaturze {lwt} °C oddaje ciepło w grzejnikach i wraca z temperaturą {ret} °C. Grzejniki wymagają zwykle cieplejszej wody niż ogrzewanie podłogowe. Obniżenie krzywej o 1 °C zwiększa COP o około 2–3 %.",
      p_fc: "Wentylator przepuszcza powietrze przez wymiennik z wodą o temperaturze {lwt} °C. Klimakonwektor szybko ogrzewa, a latem chłodzi. Gromadzi niewiele ciepła.",
      p_room: "W pomieszczeniu jest {room} °C (nastawa {sp} °C). Zyski ciepła wynoszą około {gains} W od osób i urządzeń oraz do {solar} W od słońca.",
      p_walls_learn: "Trwa wyznaczanie strat ciepła. Zebrano {n} z {min} dni ogrzewania z prawidłowymi danymi. Gdy wynik będzie znany, długość strzałek będzie odpowiadać wielkości strat.",
      p_walls: "Straty ciepła wynoszą {ua} W na stopień różnicy temperatur (± {sig}). Przy {out} °C na zewnątrz odpowiada to teraz {loss} kW. Dla temperatury obliczeniowej {design} °C budynek potrzebuje {peak} kW.",
      p_out: "Na zewnątrz jest {out} °C. Powyżej {limit} °C budynek może obyć się bez ogrzewania. Powyżej {turn} °C minimalna moc pompy przekracza zapotrzebowanie, więc urządzenie zaczyna taktować. Dzisiejsze stopniodni: {dd}.",
      p_pv_none: "Brak bieżącego odczytu mocy fotowoltaiki.", p_pv_dark: "Panele nie wytwarzają teraz prądu.",
      p_pv_off: "Panele wytwarzają {pv} kW. Sprężarka i grzałka ogrzewania nie pracują; brak oszacowania udziału fotowoltaiki.",
      p_pv: "Panele wytwarzają {pv} kW, a pompa pobiera {el} kW. Fotowoltaika może pokryć do {share} % tego poboru. Obliczenie pomija inne urządzenia w budynku.",
      p_pv_grid: "Szacowany pobór pompy ciepła z sieci: {g} kW.",
      today: "Dzisiaj",
      t_today: "Ogrzewanie pomieszczeń · dzisiaj do tej pory", t_cov: "Zmierzono {p} %", t_el_part: "Prąd: dziś zmierzono {p} %, rzeczywiste zużycie może być wyższe", t_heat: "Zużycie prądu / oczekiwane", t_thermal: "Ciepło netto / zapotrzebowanie",
      heat_line: "Prognoza ciepła: dziś {dayHeat} kWh · jutro {tmHeat} kWh",
      today_line: "Prognoza prądu: dziś {day} kWh · jutro {tm} kWh (COP ogrzewania {cop})",
      p_today: "Prąd (pomiar lub szacunek): odnotowany {act} kWh, prognozowany {exp} kWh. Ciepło netto (szacunek przepływ × ΔT): {th} kWh; zapotrzebowanie modelu {need} kWh, pokrycie pomiarami {coverage} %. Brak wiarygodnego podziału energii lub danych cieplnych oznacza wartość niedostępną. Źródło prognozy dziś: {srcToday}; jutro: {srcTomorrow}.",
      src_persistence: "Prognoza na podstawie dzisiejszej pogody", src_forecast: "Prognoza z serwisu pogodowego",
      wx_none: "Nie ustawiono prognozy. Obliczenia na resztę dnia i jutro używają dzisiejszej pogody. Wybierz encję pogody, np. z Open-Meteo Enhanced, w Konfiguruj → Profil budynku → Prognoza pogody.", wx_err: "Nie udało się odczytać prognozy pogody ({e}). Obliczenia użyją dzisiejszej pogody.",
      conf_learning: "w trakcie uczenia", conf_low: "niska", conf_medium: "średnia", conf_high: "wysoka", p_keeps_house: " Dom utrzyma temperaturę z dokładnością do 1 °C przez około {d}.", p_floor_s: " Ciepło dostarczone i straty ciepła są w przybliżeniu równe.", p_pv_input_none: "Panele dają {pv} kW. Pobór mocy pompy ciepła jest niedostępny.", p_pv_input_zero: "Panele dają {pv} kW. Zgłoszony pobór mocy pompy ciepła to {el} kW."
    },
    de: {
      out: "Außen", room: "Raum", hp: "Wärmepumpe", sup: "Vorlauf", ret: "Rücklauf", floor: "Fußbodenspeicher",
      rad: "Heizkörper", fc: "Gebläsekonvektor", walls: "Wärmeverlust", pv: "PV-Module", in_: "Wärmepumpe", loses: "Wärmeverlust", solar: "Solarstrom",
      bal_c: "Boden lädt", bal_d: "Boden gibt Wärme ab", bal_s: "Im Gleichgewicht", bal_cw: "Haus wird wärmer", bal_dw: "Haus kühlt ab",
      t_ua: "Wärmeverlust", t_peak: "Spitzenlast", t_keeps: "Hält warm", t_dd: "Gradtage", t_pv: "Aus PV", grid: "Geschätzter Netzbezug:",
      share: "{p} % des Wärmepumpenstroms aus PV", tap: "Tippe für eine Erklärung auf einen Teil des Hauses", close: "Schließen", h: "{h} h",
      to_floor: "Fußbodenheizung", to_rad: "Heizkörper", to_fc: "Gebläsekonvektoren", and: " und ",
      p_hp: "Aktuelle Wärmeleistung {heat} kW bei {flow} l/min Durchfluss und {dt} K Spreizung.", p_buh: " Der Heizstab unterstützt den Betrieb.",
      p_off: "Verdichter aus.", p_keeps: " Der Boden hält den Raum noch etwa {d} warm.",
      p_defrost: "Beim Abtauen entzieht das Gerät dem Wasser kurzzeitig etwas Wärme. Im Haus ist das kaum spürbar.",
      p_water_unknown: "Der aktuelle Durchfluss oder Wärmeübergang im Heizkreis ist nicht bestätigt.",
      p_unknown_scope: "Die aktuelle Raumheizung ist nicht verifiziert.",
      p_non_space: "Die Raumheizung liefert derzeit keine Wärme an das Gebäude.",
      p_sup: "Vorlauf {lwt} °C (Soll {sp} °C) mit {flow} l/min. Ziel: {to}. Je schneller der Impuls, desto höher der Durchfluss.",
      p_ret: "Rücklauf {ret} °C, also {dt} K kälter. Die Wärme ist im Haus geblieben.",
      p_floor_none: "Heizkörper und Gebläsekonvektoren speichern wenig Wärme. Nach dem Verdichterstopp kühlt der Raum bald ab. Estrich speichert Wärme für Stunden.",
      p_floor_set: "Gib unter „Profil“ die Fläche, Fußbodenheizung und Estrichdicke an, um den Boden als Wärmespeicher zu sehen.",
      p_floor: "Gespeichert: {stored} von {cap} kWh ({lvl} %).", p_floor_c: " Die Wärmepumpe liefert mehr Wärme, als das Haus verliert. Der Boden lädt.",
      p_floor_d: " Das Haus verliert mehr Wärme, als die Wärmepumpe liefert. Der Boden gibt Wärme ab.",
      p_rad: "Das Wasser gibt bei {lwt} °C Wärme an den Raum ab und fließt mit {ret} °C zurück. Heizkörper benötigen wärmeres Wasser als eine Fußbodenheizung. Pro Grad Absenkung der Heizkurve steigt der COP um etwa 2–3 %.",
      p_fc: "Ein Gebläse führt Raumluft über einen Wärmetauscher mit {lwt} °C warmem Wasser. Das heizt oder kühlt schnell, speichert aber kaum Wärme.",
      p_room: "Raum {room} °C (Soll {sp} °C). Zusätzliche Wärme: etwa {gains} W von Personen und Geräten, bis zu {solar} W von der Sonne.",
      p_walls_learn: "Wärmeverlust wird erlernt: {n} von {min} gültigen Heiztagen. Danach wächst die Pfeilgröße mit dem Verlust.",
      p_walls: "Dein Haus verliert {ua} W pro °C (± {sig}). Bei {out} °C außen sind das derzeit {loss} kW. Am kältesten Tag ({design} °C) benötigt es {peak} kW.",
      p_out: "Außen {out} °C. Über {limit} °C entfällt der Heizbedarf. Über {turn} °C liefert selbst die niedrigste Verdichterdrehzahl zu viel Wärme und das Gerät taktet. Gradtage heute: {dd}.",
      p_pv_none: "Der PV-Leistungssensor liefert derzeit keinen Wert.", p_pv_dark: "Die PV-Anlage liefert derzeit keinen Strom.",
      p_pv_off: "Die PV-Anlage liefert {pv} kW. Verdichter und Heizstab der Raumheizung sind nicht aktiv; kein geschätzter PV-Anteil.",
      p_pv: "Die PV-Anlage liefert {pv} kW, die Wärmepumpe benötigt {el} kW: Die Sonne kann bis zu {share} % davon decken. Andere Verbraucher im Haus bleiben unberücksichtigt.",
      p_pv_input_none: "Die PV-Anlage liefert {pv} kW. Die Leistungsaufnahme der Wärmepumpe ist derzeit unbekannt.",
      p_pv_input_zero: "Die PV-Anlage liefert {pv} kW. Für die Wärmepumpe werden {el} kW Leistungsaufnahme angezeigt.",
      p_pv_grid: "Geschätzter Netzbezug der Wärmepumpe: {g} kW.",
      today: "Heute",
      t_today: "Raumheizung · heute bisher", t_cov: "{p} % gemessen", t_el_part: "Strom: heute {p} % gemessen, der echte Verbrauch kann höher sein", t_heat: "Stromverbrauch / erwartet", t_thermal: "Nettowärme / Wärmebedarf",
      heat_line: "Wärmeprognose: heute {dayHeat} kWh · morgen {tmHeat} kWh",
      today_line: "Stromprognose: heute {day} kWh · morgen {tm} kWh (Heiz-COP {cop})",
      p_today: "Strom (gemessen oder geschätzt): erfasst {act} kWh, erwartet {exp} kWh. Nettowärme (Schätzung aus Durchfluss × ΔT): {th} kWh; modellierter Bedarf {need} kWh, Messabdeckung {coverage} %. Ohne verlässliche Energieaufteilung oder Wärmedaten bleibt der Wert unbekannt. Prognosequelle heute: {srcToday}; morgen: {srcTomorrow}.",
      src_persistence: "Prognose anhand des heutigen Wetters", src_forecast: "Prognose vom Wetterdienst",
      wx_none: "Keine Wettervorhersage eingerichtet. Für den Rest des Tages und morgen gilt das heutige Wetter. Füge z. B. Open-Meteo Enhanced kostenlos ohne Konto oder API-Schlüssel hinzu und wähle die Wetterentität unter Konfigurieren → Gebäudeprofil → Wettervorhersage.", wx_err: "Wettervorhersage ({e}) nicht abrufbar. Die Prognose verwendet das heutige Wetter.",
      conf_learning: "Lernphase", conf_low: "niedrig", conf_medium: "mittel", conf_high: "hoch", p_keeps_house: " Das Haus hält den Raum noch etwa {d} innerhalb von 1 °C.", p_floor_s: " Zugeführte und verlorene Wärme sind ungefähr im Gleichgewicht."
    },
    en: {
      out: "Outside", room: "Room", hp: "Heat pump", sup: "Leaving water", ret: "Return water", floor: "Floor battery",
      rad: "Radiator", fc: "Fan coil", walls: "Heat loss", pv: "Solar panels", in_: "Heat pump", loses: "House loses", solar: "Solar",
      bal_c: "Charging the floor", bal_d: "The floor gives heat", bal_s: "In balance", bal_cw: "The house warms up", bal_dw: "The house cools down",
      t_ua: "Heat loss", t_peak: "Peak load", t_keeps: "Keeps warm", t_dd: "Degree days", t_pv: "From solar", grid: "Estimated grid draw:",
      share: "{p} % of the heat pump from solar", tap: "Tap a part of the house for an explanation", close: "Close", h: "{h} h",
      to_floor: "the floor", to_rad: "the radiators", to_fc: "the fan coils", and: " and ",
      p_hp: "Delivers {heat} kW of heat now: water flow {flow} l/min × ΔT {dt} K.", p_buh: " The backup heater helps.",
      p_off: "Compressor off.", p_keeps: " The floor keeps the room warm for about {d}.", p_keeps_house: " The house keeps the room within 1 °C for about {d}.",
      p_defrost: "Defrost: the unit takes a little heat back from the water for a few minutes. The house hardly notices.",
      p_water_unknown: "Current space-heating water flow or heat transfer is not confirmed.",
      p_unknown_scope: "Current space heating is not verified.",
      p_non_space: "Space heating is not delivering heat to the building now.",
      p_sup: "{lwt} °C (target {sp} °C) goes to {to} at {flow} l/min. The faster the pulse, the higher the flow.",
      p_ret: "Comes back at {ret} °C, {dt} K colder: that heat stayed in the house.",
      p_floor_none: "Radiators and fan coils hold little heat: the room cools soon after the compressor stops. An underfloor screed stores hours of heat.",
      p_floor_set: "Set the floor area, underfloor heating and the screed thickness in the Profile tab to see the floor as a battery.",
      p_floor: "Stored {stored} of {cap} kWh ({lvl} %).", p_floor_c: " The heat pump gives more than the house loses: the floor charges.",
      p_floor_d: " The house loses more than the heat pump gives: the floor gives back its heat.",
      p_floor_s: " Heat supplied and heat loss are roughly in balance.",
      p_rad: "Water at {lwt} °C gives its heat to the room and comes back at {ret} °C. Radiators need warmer water than a floor: every °C lower on the heating curve raises the COP by about 2–3 %.",
      p_fc: "A fan blows room air over a coil with water at {lwt} °C: quick heat (and cooling in summer), but almost no storage.",
      p_room: "Room {room} °C (setpoint {sp} °C). Free heat: about {gains} W from people and appliances, up to {solar} W from the sun.",
      p_walls_learn: "Still learning the heat loss: {n} of {min} valid heating days. The arrows grow with the loss once it is known.",
      p_walls: "Your house loses {ua} W per °C (± {sig}). At {out} °C outside that is {loss} kW now; on the coldest day ({design} °C) it needs {peak} kW.",
      p_out: "Outside {out} °C. Above {limit} °C the house needs no heat; above {turn} °C even the lowest compressor speed gives too much and the unit starts and stops. Degree days today: {dd}.",
      p_pv_none: "The solar power sensor has no value now.", p_pv_dark: "The panels give no power now.",
      p_pv_off: "The panels give {pv} kW. No heating compressor or backup heater is active; no solar share is estimated.",
      p_pv: "The panels give {pv} kW, the heat pump uses {el} kW: the sun can cover up to {share} % of it. Other loads in the house are not counted.",
      p_pv_input_none: "The panels give {pv} kW. The heat pump’s electrical draw is unavailable.",
      p_pv_input_zero: "The panels give {pv} kW. The heat pump’s reported electrical draw is {el} kW.",
      p_pv_grid: "Estimated grid draw for the heat pump: {g} kW.",
      today: "Today",
      t_today: "Space heating · today so far", t_cov: "{p} % measured", t_el_part: "Electricity: {p} % of today measured, the real use may be higher", t_heat: "Electricity used / expected", t_thermal: "Net heat delivered / demand",
      heat_line: "Heat forecast: today {dayHeat} kWh · tomorrow {tmHeat} kWh",
      today_line: "Electricity forecast: today {day} kWh · tomorrow {tm} kWh (heating COP {cop})",
      p_today: "Electricity (metered or inferred) recorded {act} kWh, expected {exp} kWh. Net heat (estimated from flow × ΔT): {th} kWh; modelled demand {need} kWh, observation coverage {coverage} %. Missing reliable energy separation or heat evidence means the value is unavailable. Forecast source today: {srcToday}; tomorrow: {srcTomorrow}.",
      src_persistence: "Forecast from today's weather", src_forecast: "Forecast from the weather service",
      wx_none: "No weather forecast set up: the rest of today and tomorrow are forecast from today's weather. Add a free one, e.g. Open-Meteo Enhanced (no account or API key), and pick its weather entity under Configure → Home profile → Weather forecast.", wx_err: "The weather forecast ({e}) could not be read: the forecast falls back to today's weather.",
      conf_learning: "learning", conf_low: "low", conf_medium: "medium", conf_high: "high",
    },
    nl: {
      out: "Buiten", room: "Kamer", hp: "Warmtepomp", sup: "Aanvoer", ret: "Retour", floor: "Vloerbatterij",
      rad: "Radiator", fc: "Ventiloconvector", walls: "Warmteverlies", pv: "Zonnepanelen", in_: "Warmtepomp", loses: "Woning verliest", solar: "Zon",
      bal_c: "De vloer laadt op", bal_d: "De vloer geeft warmte af", bal_s: "In evenwicht", bal_cw: "De woning warmt op", bal_dw: "De woning koelt af",
      t_ua: "Warmteverlies", t_peak: "Piekvermogen", t_keeps: "Houdt warm", t_dd: "Graaddagen", t_pv: "Uit zon", grid: "Geschatte netafname:",
      share: "{p} % van de warmtepomp uit zon", tap: "Tik op een deel van het huis voor uitleg", close: "Sluiten", h: "{h} u",
      to_floor: "de vloer", to_rad: "de radiatoren", to_fc: "de ventiloconvectoren", and: " en ",
      p_hp: "Levert nu {heat} kW warmte: debiet {flow} l/min × ΔT {dt} K.", p_buh: " De bijverwarming helpt mee.",
      p_off: "Compressor uit.", p_keeps: " De vloer houdt de kamer nog ongeveer {d} warm.", p_keeps_house: " De woning houdt de kamer nog ongeveer {d} binnen 1 °C.",
      p_defrost: "Ontdooien: de unit haalt een paar minuten wat warmte terug uit het water. De woning merkt het nauwelijks.",
      p_water_unknown: "Actuele watercirculatie of warmteafgifte in het verwarmingscircuit is niet bevestigd.",
      p_unknown_scope: "Ruimteverwarming is nu niet bevestigd.",
      p_non_space: "Ruimteverwarming levert nu geen warmte aan de woning.",
      p_sup: "{lwt} °C (doel {sp} °C) stroomt met {flow} l/min naar {to}. Hoe sneller de puls, hoe hoger het debiet.",
      p_ret: "Komt terug op {ret} °C, {dt} K kouder: die warmte bleef in de woning.",
      p_floor_none: "Radiatoren en ventiloconvectoren houden weinig warmte vast: de kamer koelt snel af als de compressor stopt. Een dekvloer met vloerverwarming slaat uren warmte op.",
      p_floor_set: "Vul het vloeroppervlak, vloerverwarming en de dekvloerdikte in op het tabblad Profiel om de vloer als batterij te zien.",
      p_floor: "Opgeslagen {stored} van {cap} kWh ({lvl} %).", p_floor_c: " De warmtepomp geeft meer dan de woning verliest: de vloer laadt op.",
      p_floor_d: " De woning verliest meer dan de warmtepomp geeft: de vloer geeft zijn warmte af.",
      p_floor_s: " De aangevoerde warmte en het warmteverlies zijn ongeveer in evenwicht.",
      p_rad: "Water van {lwt} °C geeft zijn warmte af aan de kamer en komt terug op {ret} °C. Radiatoren hebben warmer water nodig dan een vloer: elke °C lager op de stooklijn verhoogt de COP met ongeveer 2–3 %.",
      p_fc: "Een ventilator blaast kamerlucht over een batterij met water van {lwt} °C: snel warm (en koeling in de zomer), maar bijna geen opslag.",
      p_room: "Kamer {room} °C (setpoint {sp} °C). Gratis warmte: ongeveer {gains} W van mensen en apparaten, tot {solar} W van de zon.",
      p_walls_learn: "Het warmteverlies wordt nog geleerd: {n} van {min} geldige stookdagen. De pijlen groeien mee zodra het bekend is.",
      p_walls: "Je woning verliest {ua} W per °C (± {sig}). Bij {out} °C buiten is dat nu {loss} kW; op de koudste dag ({design} °C) is {peak} kW nodig.",
      p_out: "Buiten {out} °C. Boven {limit} °C heeft de woning geen warmte nodig; boven {turn} °C geeft zelfs het laagste toerental te veel en gaat de unit pendelen. Graaddagen vandaag: {dd}.",
      p_pv_none: "De zonnesensor heeft nu geen waarde.", p_pv_dark: "De panelen leveren nu niets.",
      p_pv_off: "De panelen leveren {pv} kW. Compressor en bijverwarming voor ruimteverwarming zijn niet actief; geen geschat aandeel zonnestroom.",
      p_pv: "De panelen leveren {pv} kW, de warmtepomp verbruikt {el} kW: de zon kan tot {share} % daarvan dekken. Ander verbruik in huis telt niet mee.",
      p_pv_input_none: "De panelen leveren {pv} kW. Het stroomverbruik van de warmtepomp is nu onbekend.",
      p_pv_input_zero: "De panelen leveren {pv} kW. Het gerapporteerde stroomverbruik van de warmtepomp is {el} kW.",
      p_pv_grid: "Geschatte netafname van de warmtepomp: {g} kW.",
      today: "Vandaag",
      t_today: "Ruimteverwarming · vandaag tot nu", t_cov: "{p} % gemeten", t_el_part: "Stroom: {p} % van vandaag gemeten, het echte verbruik kan hoger zijn", t_heat: "Stroom verbruikt / verwacht", t_thermal: "Netto geleverde warmte / warmtevraag",
      heat_line: "Warmteprognose: vandaag {dayHeat} kWh · morgen {tmHeat} kWh",
      today_line: "Stroomprognose: vandaag {day} kWh · morgen {tm} kWh (verwarmings-COP {cop})",
      p_today: "Stroom (gemeten of afgeleid) geregistreerd {act} kWh, verwacht {exp} kWh. Netto warmte (schatting uit debiet × ΔT): {th} kWh; berekende warmtevraag {need} kWh, meetdekking {coverage} %. Zonder betrouwbare energiesplitsing of warmtegegevens is de waarde onbekend. Prognosebron vandaag: {srcToday}; morgen: {srcTomorrow}.",
      src_persistence: "Prognose op basis van het weer van vandaag", src_forecast: "Prognose op basis van de weersverwachting",
      wx_none: "Geen weersverwachting ingesteld: de rest van vandaag en morgen worden voorspeld met het weer van vandaag. Voeg een gratis bron toe, bv. Open-Meteo Enhanced (geen account of API-sleutel), en kies de weer-entiteit bij Configureren → Woningprofiel → Weersverwachting.", wx_err: "De weersverwachting ({e}) kon niet gelezen worden: de prognose valt terug op het weer van vandaag.",
      conf_learning: "lerend", conf_low: "laag", conf_medium: "middel", conf_high: "hoog",
    },
    fr: {
      out: "Extérieur", room: "Pièce", hp: "Pompe à chaleur", sup: "Départ", ret: "Retour", floor: "Batterie du sol",
      rad: "Radiateur", fc: "Ventilo-convecteur", walls: "Déperditions", pv: "Panneaux solaires", in_: "Pompe à chaleur", loses: "Le logement perd", solar: "Soleil",
      bal_c: "Le sol se charge", bal_d: "Le sol rend sa chaleur", bal_s: "En équilibre", bal_cw: "Le logement se réchauffe", bal_dw: "Le logement se refroidit",
      t_ua: "Déperditions", t_peak: "Puissance de pointe", t_keeps: "Garde au chaud", t_dd: "Degrés-jours", t_pv: "Du soleil", grid: "Prélèvement réseau estimé :",
      share: "{p} % de la pompe à chaleur par le soleil", tap: "Touchez une partie de la maison pour une explication", close: "Fermer", h: "{h} h",
      to_floor: "le sol", to_rad: "les radiateurs", to_fc: "les ventilo-convecteurs", and: " et ",
      p_hp: "Fournit {heat} kW de chaleur : débit {flow} l/min × ΔT {dt} K.", p_buh: " L'appoint électrique aide.",
      p_off: "Compresseur à l'arrêt.", p_keeps: " Le sol garde la pièce au chaud encore environ {d}.", p_keeps_house: " Le logement garde la pièce à 1 °C près encore environ {d}.",
      p_defrost: "Dégivrage : l'unité reprend un peu de chaleur à l'eau pendant quelques minutes. Le logement le remarque à peine.",
      p_water_unknown: "La circulation ou le transfert de chaleur dans le circuit de chauffage n’est pas confirmé.",
      p_unknown_scope: "Le chauffage actuel des pièces n’est pas confirmé.",
      p_non_space: "Le chauffage des pièces ne fournit actuellement aucune chaleur au bâtiment.",
      p_sup: "{lwt} °C (consigne {sp} °C) va vers {to} à {flow} l/min. Plus l'impulsion est rapide, plus le débit est élevé.",
      p_ret: "Revient à {ret} °C, {dt} K plus froid : cette chaleur est restée dans le logement.",
      p_floor_none: "Radiateurs et ventilo-convecteurs stockent peu de chaleur : la pièce se refroidit vite à l'arrêt du compresseur. Une chape chauffante stocke des heures de chaleur.",
      p_floor_set: "Indiquez la surface, le plancher chauffant et l'épaisseur de chape dans l'onglet Profil pour voir le sol comme une batterie.",
      p_floor: "Stocké {stored} sur {cap} kWh ({lvl} %).", p_floor_c: " La pompe à chaleur donne plus que le logement ne perd : le sol se charge.",
      p_floor_d: " Le logement perd plus que la pompe à chaleur ne donne : le sol rend sa chaleur.",
      p_floor_s: " La chaleur fournie et les déperditions sont à peu près en équilibre.",
      p_rad: "L'eau à {lwt} °C cède sa chaleur à la pièce et revient à {ret} °C. Les radiateurs demandent une eau plus chaude qu'un sol : chaque °C de moins sur la loi d'eau augmente le COP d'environ 2–3 %.",
      p_fc: "Un ventilateur souffle l'air de la pièce sur une batterie à {lwt} °C : chaleur rapide (et rafraîchissement l'été), mais presque pas de stockage.",
      p_room: "Pièce {room} °C (consigne {sp} °C). Chaleur gratuite : environ {gains} W des occupants et appareils, jusqu'à {solar} W du soleil.",
      p_walls_learn: "Les déperditions sont encore en apprentissage : {n} sur {min} jours de chauffage valides. Les flèches grandissent dès qu'elles sont connues.",
      p_walls: "Votre logement perd {ua} W par °C (± {sig}). À {out} °C dehors cela fait {loss} kW ; le jour le plus froid ({design} °C) il faut {peak} kW.",
      p_out: "Dehors {out} °C. Au-dessus de {limit} °C le logement n'a pas besoin de chauffage ; au-dessus de {turn} °C même la vitesse minimale du compresseur donne trop et l'unité fait des cycles. Degrés-jours aujourd'hui : {dd}.",
      p_pv_none: "Le capteur solaire n'a pas de valeur.", p_pv_dark: "Les panneaux ne produisent rien.",
      p_pv_off: "Les panneaux produisent {pv} kW. Le compresseur et l’appoint du chauffage sont inactifs ; aucune part solaire n’est estimée.",
      p_pv: "Les panneaux donnent {pv} kW, la pompe à chaleur consomme {el} kW : le soleil peut en couvrir jusqu'à {share} %. Les autres consommations ne sont pas comptées.",
      p_pv_input_none: "Les panneaux donnent {pv} kW. La puissance électrique de la pompe à chaleur est indisponible.",
      p_pv_input_zero: "Les panneaux donnent {pv} kW. La puissance électrique indiquée pour la pompe à chaleur est de {el} kW.",
      p_pv_grid: "Prélèvement réseau estimé pour la pompe à chaleur : {g} kW.",
      today: "Aujourd'hui",
      t_today: "Chauffage des pièces · aujourd’hui jusqu’ici", t_cov: "{p} % mesuré", t_el_part: "Électricité : {p} % du jour mesuré, la consommation réelle peut être plus élevée", t_heat: "Électricité consommée / attendue", t_thermal: "Chaleur nette fournie / besoin",
      heat_line: "Prévision thermique : aujourd’hui {dayHeat} kWh · demain {tmHeat} kWh",
      today_line: "Prévision électrique : aujourd’hui {day} kWh · demain {tm} kWh (COP chauffage {cop})",
      p_today: "Électricité (mesurée ou estimée) enregistrée {act} kWh, attendue {exp} kWh. Chaleur nette (estimation débit × ΔT) : {th} kWh ; besoin modélisé {need} kWh, couverture des observations {coverage} %. Sans ventilation fiable des énergies ou données thermiques, la valeur est indisponible. Source de prévision aujourd’hui : {srcToday} ; demain : {srcTomorrow}.",
      src_persistence: "Prévision d'après la météo du jour", src_forecast: "Prévision d'après le service météo",
      wx_none: "Aucune prévision météo configurée : le reste de la journée et demain sont prévus avec la météo du jour. Ajoutez-en une gratuite, p. ex. Open-Meteo Enhanced (sans compte ni clé API), et choisissez son entité météo dans Configurer → Profil du logement → Prévisions météo.", wx_err: "Les prévisions météo ({e}) n'ont pas pu être lues : la prévision reprend la météo du jour.",
      conf_learning: "en apprentissage", conf_low: "faible", conf_medium: "moyenne", conf_high: "élevée",
    },
    it: {
      out: "Esterna", room: "Stanza", hp: "Pompa di calore", sup: "Mandata", ret: "Ritorno", floor: "Batteria del pavimento",
      rad: "Radiatore", fc: "Ventilconvettore", walls: "Dispersione", pv: "Pannelli solari", in_: "Pompa di calore", loses: "La casa perde", solar: "Sole",
      bal_c: "Il pavimento si carica", bal_d: "Il pavimento rilascia calore", bal_s: "In equilibrio", bal_cw: "La casa si scalda", bal_dw: "La casa si raffredda",
      t_ua: "Dispersione", t_peak: "Carico di picco", t_keeps: "Mantiene caldo", t_dd: "Gradi giorno", t_pv: "Dal sole", grid: "Prelievo stimato dalla rete:",
      share: "{p} % della pompa di calore dal sole", tap: "Tocca una parte della casa per una spiegazione", close: "Chiudi", h: "{h} h",
      to_floor: "il pavimento", to_rad: "i radiatori", to_fc: "i ventilconvettori", and: " e ",
      p_hp: "Fornisce {heat} kW di calore: portata {flow} l/min × ΔT {dt} K.", p_buh: " La resistenza ausiliaria aiuta.",
      p_off: "Compressore spento.", p_keeps: " Il pavimento mantiene la stanza calda ancora per circa {d}.", p_keeps_house: " La casa mantiene la stanza entro 1 °C ancora per circa {d}.",
      p_defrost: "Sbrinamento: l'unità riprende un po' di calore dall'acqua per qualche minuto. La casa quasi non se ne accorge.",
      p_water_unknown: "La circolazione o il trasferimento di calore nel circuito di riscaldamento non è confermato.",
      p_unknown_scope: "Il riscaldamento attuale degli ambienti non è confermato.",
      p_non_space: "Il riscaldamento degli ambienti non fornisce attualmente calore all’edificio.",
      p_sup: "{lwt} °C (obiettivo {sp} °C) va verso {to} a {flow} l/min. Più veloce è l'impulso, più alta è la portata.",
      p_ret: "Torna a {ret} °C, {dt} K più fredda: quel calore è rimasto in casa.",
      p_floor_none: "Radiatori e ventilconvettori accumulano poco calore: la stanza si raffredda presto quando il compressore si ferma. Un massetto radiante accumula ore di calore.",
      p_floor_set: "Imposta la superficie, il riscaldamento a pavimento e lo spessore del massetto nella scheda Profilo per vedere il pavimento come batteria.",
      p_floor: "Accumulati {stored} di {cap} kWh ({lvl} %).", p_floor_c: " La pompa di calore dà più di quanto la casa perde: il pavimento si carica.",
      p_floor_d: " La casa perde più di quanto la pompa di calore dà: il pavimento rilascia il suo calore.",
      p_floor_s: " Il calore fornito e quello disperso sono più o meno in equilibrio.",
      p_rad: "L'acqua a {lwt} °C cede il calore alla stanza e torna a {ret} °C. I radiatori richiedono acqua più calda di un pavimento: ogni °C in meno sulla curva climatica alza il COP di circa il 2–3 %.",
      p_fc: "Un ventilatore soffia l'aria della stanza su una batteria con acqua a {lwt} °C: calore rapido (e raffrescamento d'estate), ma quasi nessun accumulo.",
      p_room: "Stanza {room} °C (setpoint {sp} °C). Calore gratuito: circa {gains} W da persone e apparecchi, fino a {solar} W dal sole.",
      p_walls_learn: "La dispersione è ancora in apprendimento: {n} di {min} giorni di riscaldamento validi. Le frecce crescono quando è nota.",
      p_walls: "La tua casa perde {ua} W per °C (± {sig}). Con {out} °C fuori sono {loss} kW ora; nel giorno più freddo ({design} °C) servono {peak} kW.",
      p_out: "Esterna {out} °C. Sopra {limit} °C la casa non ha bisogno di calore; sopra {turn} °C anche la velocità minima del compressore dà troppo e l'unità si accende e spegne. Gradi giorno oggi: {dd}.",
      p_pv_none: "Il sensore solare non ha un valore ora.", p_pv_dark: "I pannelli non producono ora.",
      p_pv_off: "I pannelli producono {pv} kW. Compressore e resistenza del riscaldamento non sono attivi; nessuna quota solare è stimata.",
      p_pv: "I pannelli danno {pv} kW, la pompa di calore usa {el} kW: il sole può coprirne fino al {share} %. Gli altri consumi della casa non sono contati.",
      p_pv_input_none: "I pannelli danno {pv} kW. La potenza elettrica della pompa di calore non è disponibile.",
      p_pv_input_zero: "I pannelli danno {pv} kW. La potenza elettrica indicata per la pompa di calore è di {el} kW.",
      p_pv_grid: "Prelievo stimato dalla rete per la pompa di calore: {g} kW.",
      today: "Oggi",
      t_today: "Riscaldamento ambienti · oggi finora", t_cov: "{p} % misurato", t_el_part: "Elettricità: misurato il {p} % di oggi, il consumo reale può essere più alto", t_heat: "Elettricità consumata / attesa", t_thermal: "Calore netto fornito / fabbisogno",
      heat_line: "Previsione termica: oggi {dayHeat} kWh · domani {tmHeat} kWh",
      today_line: "Previsione elettrica: oggi {day} kWh · domani {tm} kWh (COP riscaldamento {cop})",
      p_today: "Elettricità (misurata o stimata) registrata {act} kWh, attesa {exp} kWh. Calore netto (stima portata × ΔT): {th} kWh; fabbisogno simulato {need} kWh, copertura osservazioni {coverage} %. Se manca una separazione energetica affidabile o la misura termica, il valore non è disponibile. Fonte previsione oggi: {srcToday}; domani: {srcTomorrow}.",
      src_persistence: "Previsione dal meteo di oggi", src_forecast: "Previsione dal servizio meteo",
      wx_none: "Nessuna previsione meteo configurata: il resto di oggi e domani sono previsti con il meteo di oggi. Aggiungine una gratuita, ad es. Open-Meteo Enhanced (senza account né chiave API), e scegli la sua entità meteo in Configura → Profilo abitazione → Previsioni meteo.", wx_err: "Le previsioni meteo ({e}) non sono state lette: la previsione torna al meteo di oggi.",
      conf_learning: "in apprendimento", conf_low: "bassa", conf_medium: "media", conf_high: "alta",
    },
  };

  const num = (v) => P.model.num(v);
  /* HA can change the displayed unit of a POWER entity. Legacy snapshots
     without unit metadata use this integration's native thermal unit, kW. */
  const POWER_TO_KW = new Map([["mW", 1e-6], ["W", 1e-3], ["kW", 1], ["MW", 1e3], ["GW", 1e6], ["TW", 1e9]]);
  function thermalKw(state, unit) {
    const value = num(state), factor = POWER_TO_KW.get(unit ?? "kW");
    const kw = value === null || factor === undefined ? null : value * factor;
    return Number.isFinite(kw) ? kw : null;
  }
  const flags = (str) => {
    const parts = String(str || "").replace("mixed", "underfloor+radiators").split("+").map((x) => x.trim());
    return { floor: parts.includes("underfloor"), rad: parts.includes("radiators"), fc: parts.includes("fan_coils") };
  };

  /* the live view model, from the integration's states and the card options */
  // Only an explicit display payload can cross a measurement hold. Never
  // revive retained attributes, compute COP or combine asynchronous readings.
  function displayInputs(state, attrs, now) {
    const out = {};
    if (state === "unavailable" || !attrs?.report_hold) return out;
    for (const key of ["input_power_w", "input_rps", "reported_heat_kw", "input_flow_lmin", "lwt_c", "return_c", "outdoor_c", "lw_setpoint_c"]) {
      const pair = attrs.display_readings?.[key];
      if (!Array.isArray(pair)) continue;
      const [value, ts] = pair;
      if (Number.isFinite(value) && Number.isFinite(ts) && ts <= now && now - ts <= 120) out[key] = value;
    }
    return out;
  }

  function model(hass, config, ids, m) {
    const st = (role) => (ids[role] && hass.states[ids[role]]) || null;
    const on = (role) => !!st(role) && st(role).state === "on";
    const livePower = st("thermal_power_live");
    const attrs = livePower?.attributes || {};
    const tp = attrs.report_hold ? displayInputs(livePower.state, attrs, Date.now() / 1000)
      : livePower?.state === "unavailable" ? {} : attrs;
    const b = m.battery, cfg = config || {};
    const nonSpace = on("dhw_active") || on("cooling_active") || b.mode === "hot_water";
    const compressorOn = on("compressor_running"), backupOn = on("buh_active");
    // Floor storage can discharge passively. Only a current heating/defrost
    // signal, or operating equipment with independently delivered space heat,
    // qualifies water temperatures as part of the room-heating circuit.
    const spaceKnown = !nonSpace && (on("heating_active") || on("defrost_active")
      || ((compressorOn || backupOn) && ["charging", "discharging", "full"].includes(b.mode) && b.heat > 0));
    const modeUncertain = ["heating_active", "defrost_active", "dhw_active", "cooling_active", "buh_active"]
      .some(role => st(role) && !["on", "off"].includes(st(role).state));
    const unknownScope = !nonSpace && !spaceKnown && (st("compressor_running")?.state !== "off" || backupOn || modeUncertain);
    const hideWater = !spaceKnown;
    const run = compressorOn && spaceKnown, buh = backupOn && spaceKnown;
    const electricActive = run || buh, defrost = on("defrost_active") && spaceKnown;
    const actuationUnknown = spaceKnown && !electricActive && ["compressor_running", "buh_active"].some(role => !["on", "off"].includes(st(role)?.state));
    if (nonSpace || (!spaceKnown && !unknownScope)) {
      b.heat = 0;
      b.balance = b.loss === null ? null : -b.loss;
      b.flow = b.loss === null ? null : b.loss > 0.2 ? "discharging" : "steady";
    } else if (unknownScope) {
      b.heat = null;
      b.balance = null;
      if (b.flow === "charging") b.flow = null;
    }
    const flow = hideWater ? null : num(tp.input_flow_lmin), lwt = hideWater ? null : num(tp.lwt_c), ret = hideWater ? null : num(tp.return_c);
    let dt = hideWater ? null : num(tp.input_dt_k);
    if (!attrs.report_hold && dt === null && lwt !== null && ret !== null) dt = lwt - ret;
    let heat = unknownScope ? null : !spaceKnown ? 0 : b.heat;
    const split = livePower?.state === "unavailable" ? null : attrs.split_power;
    const atTime = Date.now() / 1000;
    const total = split && Number.isFinite(split.total_until) && atTime <= split.total_until ? num(split.total_w) : null;
    const cop = split && Number.isFinite(split.cop_until) && atTime <= split.cop_until ? num(split.cop) : null;
    if (spaceKnown && (heat === null || (buh && !run && heat === 0))) {
      heat = split && attrs.calculation_source === "power_cop"
        ? (split.cop_scope === "paired_total" && total > 0 && cop > 0 ? total * cop / 1000 : null)
        : thermalKw(livePower && livePower.state, attrs.unit_of_measurement);
    }
    /* #547: today so far against expected, from the heat forecast sensor */
    const hf = st("heat_forecast"), fa = (hf && hf.attributes) || {};
    /* #1879: electricity measured for a small part of the day gets its own line */
    const elCov = num(fa.heating_electricity_coverage_pct);
    const elPart = num(fa.building_heating_so_far_kwh) !== null && elCov !== null && elCov < 90 ? elCov : null;
    const today = hf && hf.state !== "unavailable" && [fa.heating_expected_so_far_kwh, fa.building_heating_so_far_kwh,
      fa.heating_thermal_so_far_kwh].some(v => num(v) !== null) ? {
      exp: num(fa.heating_expected_so_far_kwh), act: num(fa.building_heating_so_far_kwh), pct: num(fa.building_heating_delta_pct),
      th: num(fa.heating_thermal_so_far_kwh), need: num(fa.heating_expected_so_far_heat_kwh),
      coverage: num(fa.heating_thermal_coverage_pct),
      elPart,
      /* #1736: the part of the day behind the values shown */
      measured: [[elPart === null ? fa.building_heating_so_far_kwh : null, fa.heating_electricity_coverage_pct], [fa.heating_thermal_so_far_kwh, fa.heating_thermal_coverage_pct]]
        .filter(([v, c]) => num(v) !== null && num(c) !== null).reduce((m, [, c]) => Math.min(m, num(c)), 100),
      day: num(fa.heating_today_el_kwh), tm: num(fa.heating_tomorrow_el_kwh), cop: num(fa.tomorrow_cop),
      dayHeat: num(fa.heating_today_heat_kwh), tmHeat: num(fa.heating_tomorrow_heat_kwh),
      srcToday: fa.today_source || "persistence", srcTomorrow: fa.tomorrow_source || "persistence",
    } : null;
    /* no weather entity, or one that could not be read: the card asks for one */
    const wx = !hf ? null : !fa.weather_entity ? { k: "none" } : fa.weather_error ? { k: "err", e: String(fa.weather_entity) } : null;
    /* heat emitters: the card option, else the home profile */
    let sys = String(cfg.emitters || "auto");
    if (sys === "auto") sys = String((m.profile.find((p) => p.k === "heating_system") || {}).v || "unknown");
    const ground = flags(sys);
    if (!ground.floor && !ground.rad && !ground.fc) { ground.floor = b.level !== null; ground.rad = !ground.floor; }
    /* a second storey with its own emitters (card option), e.g. radiators upstairs */
    const up = cfg.upstairs ? flags(cfg.upstairs) : null;
    const has = (k) => ground[k] || (!!up && up[k]);
    const floor = has("floor"), rad = has("rad"), fc = has("fc");
    /* a chimney for a gas boiler: hybrid units (hybrid_mode sensor), or the card option */
    const hy = st("hybrid_mode");
    const boiler = cfg.boiler === "on" || (cfg.boiler !== "off" && !!hy && hy.state !== "unavailable");
    /* solar panels: W, kW or MW */
    const pvSt = cfg.pv_entity ? hass.states[cfg.pv_entity] : null;
    let pv = null;
    if (pvSt) {
      const raw = thermalKw(pvSt.state, pvSt.attributes?.unit_of_measurement ?? "W");
      if (raw !== null) pv = Math.max(0, raw);
    }
    const watts = num(tp.input_power_w);
    const el = unknownScope || actuationUnknown ? null : !electricActive ? 0 : split ? (total !== null && total >= 0 ? total / 1000 : null)
      : watts !== null && watts >= 0 ? watts / 1000 : null;
    const sunny = pv !== null && pv > 0.05;
    const sun = hass.states["sun.sun"];
    const night = cfg.night === "on" || (cfg.night !== "off" && !!sun && sun.state === "below_horizon");
    const flowing = spaceKnown && flow !== null && flow > 0;
    const delivering = electricActive || flowing;
    return {
      today,
      wx,
      run, defrost, nonSpace, unknownScope, spaceKnown, buh, electricActive, delivering, flowing, flow, lwt, ret, dt, heat, reportedHeat: hideWater ? null : num(tp.reported_heat_kw), rps: hideWater ? null : num(tp.input_rps),
      sp: hideWater ? null : num(tp.lw_setpoint_c), room: b.indoor !== null ? b.indoor : num(tp.room_c), roomSp: num(tp.room_setpoint_c),
      out: b.outdoor !== null ? b.outdoor : num(tp.outdoor_c),
      /* seconds per pulse along the loops: faster at a higher flow */
      dur: flowing ? Math.max(0.6, Math.min(4, 24 / flow)) : 0,
      floor, rad, fc, ground, up, boiler, hasPv: !!cfg.pv_entity, pv, sunny, el,
      /* the sun covers the heat pump: the outdoor unit turns green */
      solarCovers: sunny && electricActive && el > 0 && pv >= el,
      share: sunny && el > 0 ? Math.min(100, pv / el * 100) : null,
      grid: el > 0 && pv !== null ? Math.max(0, el - pv) : null,
      night, pop: m.ui && m.ui.pop ? m.ui.pop : null,
    };
  }

  const mix = (a, b, k) => {
    const h = (c, i) => parseInt(c.substr(1 + 2 * i, 2), 16);
    return "rgb(" + [0, 1, 2].map((i) => Math.round(h(a, i) + (h(b, i) - h(a, i)) * k)).join(",") + ")";
  };

  function scene(m, L, t, f) {
    const E = P.model.esc, b = m.battery, hot = L.defrost ? DEFROST : HOT;
    const btn = (k, inner) => `<g class="hot${L.pop === k ? " sel" : ""}" data-pop="${k}" role="button" tabindex="0" aria-label="${E(t[k] || k)}">${inner}</g>`;
    const lossK = m.published && b.loss !== null && m.peak.kw ? Math.max(0.2, Math.min(1, b.loss / m.peak.kw)) : 0.25;
    const side = L.ground.rad || L.ground.fc, rx = side ? 245 : 225;
    let s = `<svg class="lv${L.night ? " night" : ""}" viewBox="0 0 360 250" role="img" aria-label="${E(t.walls)}">`
      + `<defs><linearGradient id="lvSky" x1="0" y1="0" x2="0" y2="1"><stop offset="0" class="s1"/><stop offset="1" class="s2"/></linearGradient>`
      + `<linearGradient id="lvRoof" x1="0" y1="0" x2="0" y2="1"><stop offset="0" stop-color="#78909C"/><stop offset="1" stop-color="#455A64"/></linearGradient>`
      + `<pattern id="lvTile" width="9" height="6" patternUnits="userSpaceOnUse"><path d="M0,5.5 H9 M4.5,0 V5.5" stroke="rgba(0,0,0,.18)" stroke-width="1"/></pattern>`
      + `<linearGradient id="lvPanel" x1="0" y1="0" x2="1" y2="1"><stop offset="0" stop-color="#1E3A8A"/><stop offset=".55" stop-color="#1565C0"/><stop offset="1" stop-color="#0D2A6B"/></linearGradient>`
      + `<marker id="lvAr" viewBox="0 0 10 10" refX="5" refY="5" markerWidth="5" markerHeight="5" orient="auto-start-reverse"><path d="M0,0 L10,5 L0,10 z" fill="#FB8C00"/></marker></defs>`
      + `<rect width="360" height="250" fill="url(#lvSky)"/><rect y="215" width="360" height="35" class="gr"/>`;
    /* sky: sun or moon and stars */
    const sky = L.night
      ? [[150, 18], [250, 14], [300, 30], [340, 12], [190, 10], [16, 70]].map((q, i) => `<circle cx="${q[0]}" cy="${q[1]}" r="1.3" class="star" style="animation-delay:${i * 0.5}s"/>`).join("")
        + `<circle cx="28" cy="30" r="11" fill="#FFF8E1"/><circle cx="33" cy="26" r="10" class="mn"/>`
      : `<g class="sun">` + [0, 45, 90, 135, 180, 225, 270, 315].map((a) => `<line x1="28" y1="14" x2="28" y2="10" transform="rotate(${a} 28 30)" class="ray"/>`).join("")
        + `</g><circle cx="28" cy="30" r="11" fill="#FDD835"/>`;
    s += btn("out", `<rect x="4" y="6" width="96" height="62" fill="transparent"/>${sky}<text x="46" y="27" class="lb">${E(t.out)}</text><text x="46" y="45" class="bg">${L.out === null ? "—" : f(L.out, 1) + "°"}</text>`);
    /* the house; heat leaving through the roof and walls */
    s += btn("walls", ``
      + (L.boiler ? `<rect x="288" y="44" width="14" height="34" class="chim"/><rect x="286" y="41" width="18" height="5" rx="1" class="chim"/>` : "")
      + `<rect x="120" y="95" width="210" height="120" class="wall"/>`
      + `<rect x="122" y="98" width="2.6" height="117" class="ins"/><rect x="325.4" y="98" width="2.6" height="117" class="ins"/><rect x="122" y="96.6" width="206" height="2.4" class="ins"/>`
      + `<polygon points="104,98 225,30 346,98" fill="url(#lvRoof)"/><polygon points="104,98 225,30 346,98" fill="url(#lvTile)"/>`
      + `<path d="M104,98 L225,30 L346,98" class="fascia"/><circle cx="225" cy="30.5" r="2.2" class="ridge"/>`
      + `<g style="opacity:${lossK.toFixed(2)}">` + ["M144,64 L130,46", "M225,25 L225,7", "M310,66 L324,48", "M100,108 L80,108", "M100,134 L80,134", "M332,130 L352,130", "M332,165 L352,165"]
        .map((d, i) => `<path d="${d}" class="la" style="animation-delay:${(i * 0.25).toFixed(2)}s" marker-end="url(#lvAr)"/>`).join("") + `</g>`);
    if (L.hasPv) {
      /* the panels lie on the left slope, eave (104,98) to ridge (225,30), raised on their frames */
      const len = Math.hypot(121, 68), ux = 121 / len, uy = -68 / len, nx = uy, ny = -ux;
      const at = (d, h) => (104 + ux * d + nx * h).toFixed(1) + "," + (98 + uy * d + ny * h).toFixed(1);
      let pan = "";
      for (let i = 0; i < 4; i++) {
        const s0 = len * (0.1 + i * 0.2), s1 = s0 + len * 0.185;
        pan += `<polygon points="${[at(s0, 1.5), at(s1, 1.5), at(s1, 8.5), at(s0, 8.5)].join(" ")}" class="pnl"/>`
          + [1, 2].map((c) => { const d = s0 + (s1 - s0) * c / 3; return `<line x1="${at(d, 1.5).split(",")[0]}" y1="${at(d, 1.5).split(",")[1]}" x2="${at(d, 8.5).split(",")[0]}" y2="${at(d, 8.5).split(",")[1]}" class="cell"/>`; }).join("")
          + (L.sunny ? `<polygon points="${[at(s0, 1.5), at(s1, 1.5), at(s1, 8.5), at(s0, 8.5)].join(" ")}" class="glint" style="animation-delay:${(i * 0.35).toFixed(2)}s"/>` : "");
      }
      s += btn("pv", pan);
      if (L.sunny && !L.night) s += [[150, 70], [172, 58], [196, 45]].map((q, i) => `<path d="M30,17 Q${(30 + q[0]) / 2},-6 ${q[0]},${q[1] - 6}" class="beam" style="animation-delay:${i * 0.3}s"/>`).join("");
    }
    s += `<rect x="126" y="100" width="198" height="88" class="in"/>`
      + (L.up ? `<rect x="126" y="100" width="198" height="112" class="in"/>` : "")
      + `<rect x="288" y="${L.up ? 106 : 110}" width="28" height="${L.up ? 28 : 34}" rx="2" class="win"/><path d="M302,${L.up ? 106 : 110} v${L.up ? 28 : 34} M288,${L.up ? 120 : 127} h28" class="winf"/><rect x="286" y="${L.up ? 134 : 144}" width="32" height="3" rx="1" class="sill"/>`;
    /* storeys: one, or two with the ground floor below a slab */
    const two = !!L.up;
    const G = two ? { top: 152, bot: 196 } : { top: 100, bot: 188 };
    const sup = [], rtn = [];
    const lvl = b.level === null || !L.ground.floor ? 0 : Math.max(0, Math.min(1, b.level / 100));
    /* one storey's emitters, next to the riser: fan coil high, radiator low (right of the fan coil when both) */
    const emit = (F, y0, y1) => {
      let o = "";
      if (F.fc) {
        const cy = y0 + 15, fx = F.rad ? 176 : 134, fm = fx + 21;
        sup.push(`M84,176 H112 V${cy - 6} H${fx}`); rtn.push(`M${fx},${cy + 2} H116 V198 H84`);
        o += btn("fc", `<rect x="${fx}" y="${y0 + 4}" width="42" height="24" rx="4" class="unit"/><circle cx="${fm}" cy="${cy + 1}" r="8" class="ring"/>`
          + `<g class="${L.flowing ? "fan" : ""}" style="transform-origin:${fm}px ${cy + 1}px"><path d="M${fm},${cy + 1} l0,-7 M${fm},${cy + 1} l6,3.5 M${fm},${cy + 1} l-6,3.5" class="blade"/></g>`
          + (L.flowing ? [cy - 3, cy + 6].map((y, i) => `<path d="M${fx + 46},${y} L${fx + 64},${y}" class="air" style="animation-delay:${i * 0.6}s" marker-end="url(#lvAr)"/>`).join("") : ""));
      }
      if (F.rad) {
        const h = Math.min(38, (y1 - y0) * (F.fc ? 0.42 : 0.55)), ry1 = y1 - 5, ry0 = ry1 - h, rx0 = 140;
        sup.push(`M84,176 H112 V${(ry0 + 5).toFixed(0)} H${rx0}`); rtn.push(`M${rx0},${(ry1 - 4).toFixed(0)} H116 V198 H84`);
        o += btn("rad", `<rect x="${rx0}" y="${ry0.toFixed(1)}" width="30" height="${h.toFixed(1)}" rx="3" class="rad"/>`
          + [6, 12, 18, 24].map((d) => `<line x1="${rx0 + d}" y1="${(ry0 + 3).toFixed(1)}" x2="${rx0 + d}" y2="${(ry1 - 3).toFixed(1)}" class="fin"/>`).join("")
          + (L.flowing && !F.fc ? [6, 15, 24].map((d, i) => `<path d="M${rx0 + d},${(ry0 - 4).toFixed(0)} q3,-5 0,-10 q-3,-5 0,-10" class="rise" style="animation-delay:${i * 0.5}s"/>`).join("") : ""));
      }
      return o;
    };
    /* underfloor loops in section, from the manifold (hot) to the far end (cooled) */
    const loops = (cy, r, mani) => {
      let o = mani ? `<rect x="128" y="${cy - 11}" width="9" height="22" rx="2" class="mani"/>` : "";
      const xs = [];
      for (let x = 148; x <= 314; x += 14) xs.push(x);
      xs.forEach((x, i) => {
        const c = L.flowing ? mix(hot, COLD, i / (xs.length - 1)) : "#90A4AE";
        o += `<circle cx="${x}" cy="${cy}" r="${r}" fill="${c}" class="loop"/>`;
        if (L.flowing) o += `<circle cx="${x}" cy="${cy}" r="${r}" class="pring" stroke="${c}" style="animation-duration:${(L.dur * 2).toFixed(2)}s;animation-delay:${(i * L.dur * 2 / xs.length).toFixed(2)}s"/>`;
      });
      return o;
    };
    /* upper storey */
    if (two) {
      s += `<rect x="126" y="146" width="198" height="6" class="slab"/>`;
      if (L.up.floor) {
        sup.push("M84,176 H112 V147 H128"); rtn.push("M128,151 H116 V198 H84");
        s += btn("floor", loops(149, 2.4, false));
      }
      s += emit(L.up, 100, 146);
    }
    /* ground floor: room, emitters, screed */
    s += btn("room", `<rect x="${side ? 186 : 150}" y="${G.top + 6}" width="${side ? 120 : 150}" height="${G.bot - G.top - 12}" fill="transparent"/>`
      + `<text x="${rx}" y="${G.top + (two ? 15 : 32)}" text-anchor="middle" class="lb">${E(t.room)}</text>`
      + `<text x="${rx}" y="${G.top + (two ? 38 : 60)}" text-anchor="middle" class="${two ? "tin2" : "tin"}">${L.room === null ? "—" : f(L.room, 1) + "°"}</text>`);
    s += emit(L.ground, G.top, G.bot);
    const sTop = G.bot, sH = 212 - G.bot, cyL = sTop + sH / 2;
    let fl = `<rect x="126" y="${sTop}" width="198" height="${sH}" class="screed"/>`
      + `<rect x="126" y="${(212 - sH * lvl).toFixed(1)}" width="198" height="${(sH * lvl).toFixed(1)}" class="lvl ${b.flow === "charging" ? "chg" : b.flow === "discharging" ? "dis" : ""}" style="opacity:${(0.25 + 0.6 * lvl).toFixed(2)}"/>`;
    if (L.ground.floor) {
      sup.push(`M84,176 H112 V${(cyL - 7).toFixed(0)} H128`); rtn.push(`M128,${(cyL + 6).toFixed(0)} H116 V198 H84`);
      fl += loops(cyL, two ? 3.4 : 4.2, true);
      if (L.flowing || b.flow === "discharging") {
        fl += [176, 218, 260, 302].map((x, i) => `<path d="M${x},${sTop - 4} q4,-6 0,-12 q-4,-6 0,-12" class="rise" style="animation-delay:${(i * 0.4).toFixed(1)}s"/>`).join("");
      }
      if (b.level !== null) fl += `<rect x="280" y="${sTop - 18}" width="40" height="15" rx="7" class="bdg"/><text x="300" y="${sTop - 7}" text-anchor="middle" class="sm b">🔋 ${f(b.level, 0)}%</text>`;
    }
    s += btn("floor", fl);
    /* outdoor unit */
    const fanS = L.run && L.rps ? Math.max(0.2, Math.min(2, 20 / L.rps)) : 0;
    s += btn("hp", `<rect x="14" y="160" width="70" height="52" rx="6" class="ou${L.solarCovers ? " sol" : ""}"/>`
      + `<text x="49" y="169.5" text-anchor="middle" class="brand">DAIKIN</text>`
      + [0, 1, 2, 3].map((i) => `<line x1="${21 + i * 5}" y1="175" x2="${21 + i * 5}" y2="207" class="ogr"/>`).join("")
      + `<circle cx="33" cy="191" r="13" class="oring"/>`
      + `<g class="${fanS ? "fan" : ""}" style="transform-origin:33px 191px${fanS ? ";animation-duration:" + fanS.toFixed(2) + "s" : ""}"><path d="M33,191 L33,180 M33,191 L42.5,196.5 M33,191 L23.5,196.5" class="oblade"/></g>`
      + `<text x="66" y="192" text-anchor="middle" class="rps">${L.run && L.rps !== null ? f(L.rps, 0) : "—"}</text><text x="66" y="202" text-anchor="middle" class="ou-s">rps</text>`
      + (L.defrost ? `<text x="62" y="210" class="frost">❄</text>` : "")
      + `<text x="8" y="229" class="sm b">${E(m.model || t.hp)}${L.heat === null && L.reportedHeat != null ? " · ≈" + f(L.reportedHeat, 1) + " kW" : L.delivering ? " · " + f(L.heat, 1) + " kW" : ""}</text>`
      + `<text x="8" y="243" class="sm">ΔT ${L.dt === null ? "—" : f(L.dt, 1) + " K"}${L.flow === null ? "" : " · " + f(L.flow, 1) + " l/min"}</text>`);
    /* pipes with the flow, drawn in its direction */
    const pipe = (arr, col, cls, extra) => arr.map((d) => `<path d="${d}" class="${cls}" stroke="${col}"${extra}/>`).join("");
    const mv = L.flowing ? ` style="animation-duration:${L.dur.toFixed(2)}s${L.defrost ? ";animation-direction:reverse" : ""}"` : "";
    s += pipe(sup, hot, "pipe", "") + pipe(rtn, COLD, "pipe", "")
      + (L.flowing ? pipe(sup.concat(rtn), "#fff", "dots mv", mv) : "");
    s += btn("sup", `<path d="M84,176 H106" class="hit"/><text x="86" y="170" class="sm b" style="fill:${hot}">${L.lwt === null ? "—" : f(L.lwt, 1) + "°"}</text>`);
    s += btn("ret", `<path d="M84,198 H98" class="hit"/><text x="88" y="216" class="sm b" style="fill:${COLD}">${L.ret === null ? "—" : f(L.ret, 1) + "°"}</text>`);
    return s + `</svg>`;
  }

  function balanceState(balance) {
    return balance === null ? null : balance > 0.2 ? "c" : balance < -0.2 ? "d" : "s";
  }

  function popText(m, L, t, f) {
    const F = P.model.fill, b = m.battery, hrs = (min) => F(t.h, { h: f(min / 60, 1) });
    const to = [L.floor ? t.to_floor : null, L.rad ? t.to_rad : null, L.fc ? t.to_fc : null].filter(Boolean).join(t.and);
    switch (L.pop) {
      case "hp":
        if (L.unknownScope) return t.p_unknown_scope;
        if (L.nonSpace) return t.p_non_space;
        if (L.defrost) return t.p_defrost;
        if (!L.delivering) return t.p_off + (b.keeps ? F(b.keepsFrom === "house" ? t.p_keeps_house : t.p_keeps, { d: hrs(b.keeps) }) : "");
        return (!L.run ? t.p_off + " " : "") + F(t.p_hp, { heat: f(L.heat, 1), flow: f(L.flow, 1), dt: f(L.dt, 1) }) + (L.buh ? t.p_buh : "");
      case "sup": return L.unknownScope ? t.p_unknown_scope : !L.spaceKnown ? t.p_non_space : (!L.flowing) ? t.p_water_unknown : F(t.p_sup, { lwt: f(L.lwt, 1), sp: f(L.sp, 1), to, flow: f(L.flow, 1) });
      case "ret": return L.unknownScope ? t.p_unknown_scope : !L.spaceKnown ? t.p_non_space : (!L.flowing || L.dt === null || L.dt <= 0) ? t.p_water_unknown : F(t.p_ret, { ret: f(L.ret, 1), dt: f(L.dt, 1) });
      case "floor": {
        if (!L.floor) return t.p_floor_none;
        if (b.level === null) return t.p_floor_set;
        const state = balanceState(b.balance);
        return F(t.p_floor, { stored: f(b.stored, 1), cap: f(b.capacity, 1), lvl: f(b.level, 0) })
          + (state ? t["p_floor_" + state] : "") + (b.keeps ? F(b.keepsFrom === "house" ? t.p_keeps_house : t.p_keeps, { d: hrs(b.keeps) }) : "");
      }
      case "rad": return L.unknownScope ? t.p_unknown_scope : !L.spaceKnown ? t.p_non_space : (!L.flowing || L.dt === null || L.dt <= 0) ? t.p_water_unknown : F(t.p_rad, { lwt: f(L.lwt, 1), ret: f(L.ret, 1) });
      case "fc": return L.unknownScope ? t.p_unknown_scope : !L.spaceKnown ? t.p_non_space : (!L.flowing) ? t.p_water_unknown : F(t.p_fc, { lwt: f(L.lwt, 1) });
      case "room": return F(t.p_room, { room: f(L.room, 1), sp: f(L.roomSp, 1), gains: f(m.fit.gains, 0), solar: f(m.fit.solar, 0) });
      case "walls":
        if (!m.published) return F(t.p_walls_learn, { n: m.validDays, min: m.minDays });
        return F(t.p_walls, { ua: f(m.ua, 0), sig: f(m.fit.sigma, 0), out: f(L.out, 1), loss: f(b.loss, 1), design: f(m.peak.design, 0), peak: f(m.peak.kw, 1) })
          + (m.specific.w_m2 !== null ? " " + f(m.specific.w_m2, 0) + " W/m²" + (m.specific.cls ? ": " + m.T.cls[m.specific.cls] : "") + "." : "")
          + (m.specific.suspect ? " " + F(m.T.area_check, { a: f(m.specific.checkedArea, 0) }) : "")
          + (m.installer ? " " + m.T.installer + ": " + F(m.T.inst[m.installer], { p: (m.peak.diff > 0 ? "+" : "") + f(m.peak.diff, 0) + " %" }) : "");
      case "out": return F(t.p_out, { out: f(L.out, 1), limit: f(b.limit, 1), turn: f(b.turnover, 1), dd: f(m.dd.today, 1) });
      case "pv": {
        if (L.pv === null) return t.p_pv_none;
        const estimatedGrid = L.grid === null ? "" : " " + F(t.p_pv_grid, { g: f(L.grid, 2) });
        if (!L.sunny) return t.p_pv_dark + estimatedGrid;
        if (L.unknownScope) return t.p_unknown_scope;
        if (!L.electricActive) return F(t.p_pv_off, { pv: f(L.pv, 2) });
        if (L.el === null) return F(t.p_pv_input_none, { pv: f(L.pv, 2) });
        if (L.el === 0) return F(t.p_pv_input_zero, { pv: f(L.pv, 2), el: f(L.el, 2) });
        return F(t.p_pv, { pv: f(L.pv, 2), el: f(L.el, 2), share: f(L.share, 0) }) + estimatedGrid;
      }
      case "today": {
        const d = L.today;
        if (!d) return "";
        return F(t.p_today, { act: f(d.act, 1), exp: f(d.exp, 1), th: f(d.th, 1), need: f(d.need, 1),
          coverage: f(d.coverage, 0), srcToday: t["src_" + d.srcToday] || t.src_persistence,
          srcTomorrow: t["src_" + d.srcTomorrow] || t.src_persistence });
      }
      default: return "";
    }
  }

  function render(m) {
    const E = P.model.esc, F = P.model.fill, L = m.live, b = m.battery, f = P.render.fmt(m.lang);
    const t = T[m.lang] || T.en;
    let h = scene(m, L, t, f);
    /* balance: heat in, heat out, solar */
    const max = Math.max(L.heat || 0, b.loss || 0, 0.1);
    const bar = (k, lab, v, col, live, dec) => `<div class="lvr hot${L.pop === k ? " sel" : ""}" data-pop="${k}" role="button" tabindex="0"><span>${E(lab)}</span><div class="lvb"><i class="${live ? "live" : ""}" style="width:${(100 * Math.max(0, v || 0) / max).toFixed(0)}%;background-color:${col}"></i></div><b>${f(v, dec)} kW</b></div>`;
    const bl = b.balance, state = balanceState(bl);
    const bt = state ? t["bal_" + state + (!L.floor && state !== "s" ? "w" : "")] : "";
    h += `<div class="lvbal">` + bar("hp", t.in_, L.unknownScope ? null : L.delivering ? L.heat : 0, HOT, L.delivering, 1) + bar("walls", t.loses, b.loss, "#FB8C00", false, 1)
      + (L.hasPv ? bar("pv", "☀ " + t.solar, L.pv, "#FBC02D", L.sunny, 2) : "")
      + `<div class="muted">${E(bt)}${bl === null ? "" : " · " + (bl > 0 ? "+" : "") + f(bl, 1) + " kW"}${L.share !== null ? " · " + E(F(t.share, { p: f(L.share, 0) })) : ""}</div></div>`;
    /* #547: today so far against what the house and the weather called for */
    const d = L.today;
    if (d) {
      const top = Math.max(d.day || 0, d.act || 0, d.exp || 0, 0.1);
      const cls = d.pct === null || Math.abs(d.pct) <= 5 ? "n" : d.pct > 0 ? "b" : "g";
      h += `<div class="lvtd hot${L.pop === "today" ? " sel" : ""}" data-pop="today" role="button" tabindex="0">`
        + `<div class="muted">${E(t.t_today)}${Math.floor(d.measured) < 100 ? " · " + E(F(t.t_cov, { p: f(Math.floor(d.measured), 0) })) : ""}</div><div class="lvtdh"><span>${E(t.t_heat)}</span><b>${f(d.act, 1)} / ${f(d.exp, 1)} kWh</b>`
        + (d.pct !== null ? `<span class="chg ${cls}">${(d.pct > 0 ? "+" : "") + f(d.pct, 0)} %</span>` : "") + `</div>`
        + (d.act === null || d.exp === null ? "" : `<div class="lvb lvtdb"><i style="width:${(100 * Math.max(0, d.act) / top).toFixed(0)}%;background-color:${HOT}"></i>`
          + `<u style="left:${(100 * Math.max(0, d.exp) / top).toFixed(0)}%"></u></div>`)
        + (d.elPart !== null ? `<div class="muted">${E(F(t.t_el_part, { p: f(Math.floor(d.elPart), 0) }))}</div>` : "")
        + `<div class="lvtdh"><span>${E(t.t_thermal)}</span><b>${f(d.th, 1)} / ${f(d.need, 1)} kWh</b></div>`
        + `<div class="muted">${E(F(t.today_line, { day: f(d.day, 1), tm: f(d.tm, 1), cop: f(d.cop, 1) }))}</div>`
        + `<div class="muted">${E(F(t.heat_line, { dayHeat: f(d.dayHeat, 1), tmHeat: f(d.tmHeat, 1) }))}</div></div>`;
    }
    if (L.wx) h += `<div class="note lvwx">${E(L.wx.k === "none" ? t.wx_none : F(t.wx_err, { e: L.wx.e }))}</div>`;
    /* tiles, each opens its explanation */
    const tl = (k, lab, v, sub, raw) => `<div class="tile hot${L.pop === k ? " sel" : ""}" data-pop="${k}" role="button" tabindex="0"><div class="tk">${E(lab)}</div><div class="tv">${v}</div><div class="ts">${raw ? sub : E(sub || "")}</div></div>`;
    const cls = m.specific.cls, CC = P.render.CLS_COL || {};
    const uaSub = m.published ? (m.fit.sigma !== null ? "± " + f(m.fit.sigma, 0) + " W/K" : "")
      : m.learning !== null ? F(m.T.learning_value, { v: f(m.learning, 0) }) : F(m.T.learning, { n: m.validDays, min: m.minDays });
    const pkSub = (m.specific.w_m2 === null ? "" : E(f(m.specific.w_m2, 0) + " W/m²"))
      + (cls ? ` <span class="pill" style="background:${CC[cls] || "#7CB342"}">${E(m.T.cls[cls])}</span>` : "");
    h += `<div class="tiles t4">`
      + tl("walls", t.t_ua, m.published ? f(m.ua, 0) + " <small>W/K</small>" : "—", uaSub)
      + tl("walls", t.t_peak, m.peak.kw === null ? "—" : f(m.peak.kw, 1) + " <small>kW</small>", pkSub, true)
      + (L.floor ? tl("floor", b.keeps ? t.t_keeps : t.floor, b.keeps ? E(F(t.h, { h: f(b.keeps / 60, 1) })) : b.level !== null ? f(b.level, 0) + " <small>%</small>" : "—", b.keeps && b.level !== null ? f(b.level, 0) + " %" : "")
        : tl(L.fc && !L.rad ? "fc" : "rad", L.fc && !L.rad ? t.fc : t.rad, f(L.lwt, 1) + " <small>°C</small>", "→ " + f(L.ret, 1) + " °C"))
      + (L.hasPv ? tl("pv", t.t_pv, L.share !== null ? f(L.share, 0) + " <small>%</small>" : f(L.pv, 2) + " <small>kW</small>", L.grid !== null ? t.grid + " " + f(L.grid, 2) + " kW" : "")
        : tl("out", t.t_dd, f(m.dd.today, 1), L.out === null ? "" : f(L.out, 1) + " °C"))
      + `</div>`;
    const txt = L.pop ? popText(m, L, t, f) : "";
    h += txt ? `<div class="lvpop" role="status"><div class="lvph"><b>${E(t[L.pop] || "")}</b><button type="button" class="lvx" data-pop="" aria-label="${E(t.close)}">✕</button></div><div>${E(txt)}</div></div>`
      : `<div class="muted lvhint">${E(t.tap)}</div>`;
    return h;
  }

  P.live = { T, EMITTERS, model, render, scene, popText };
  if (window.__dcmBuildingBoot) window.__dcmBuildingBoot();
})();
