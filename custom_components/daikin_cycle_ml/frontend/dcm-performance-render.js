/*
 * Daikin Cycle ML — Performance card: texts and HTML.
 * Part of custom:daikin-performance-card (see daikin-performance-card.js).
 * Pure string builders: tested under Node, no DOM.
 */
(function () {
  "use strict";

  const P = (window.DaikinPerformanceCardParts = window.DaikinPerformanceCardParts || {});
  const C = { good: "#3ccf7a", watch: "#ffb020", bad: "#ff4d4d", info: "#4fc3f7" };

  const I18N = {
    pl: {
      house: "Przy {out} °C na zewnątrz budynek potrzebuje około {need} kW (straty ciepła {ua} W/K). Pompa dostarcza teraz {heat} kW.",
      title: "Wydajność", sub: "Moc · sprężarka · COP względem punktu znamionowego", thermal: "Wykorzystanie mocy", electrical: "Moc elektryczna",
      compressor: "Sprężarka", cop_spec: "COP względem punktu znamionowego", spec: "znamionowy", outdoor: "Na zewnątrz", water: "Zasilanie", heat: "Moc cieplna",
      headroom: "REZERWA", little: "MAŁA REZERWA", none: "NA GRANICY MOCY",
      room: "Szacowana rezerwa mocy cieplnej to {kw} kW przy {out} °C na zewnątrz i zasilaniu {lwt} °C.",
      room_none: "Podaj w profilu modelu maksymalną moc dla tych warunków, aby zobaczyć rezerwę w kW.",
      miss_hc: "Brak maksymalnej mocy cieplnej. Uzupełnij ją w profilu modelu.", miss_el: "Wymagana maksymalna moc cieplna i katalogowy COP", miss_f: "Zakres prędkości nie jest jeszcze znany",
      nearest: "Najbliższy punkt: {from}. Dodaj punkt bliższy warunkom {out} °C / {lwt} °C.",
      v_idle: "Sprężarka jest wyłączona. Wskaźniki zaktualizują się przy kolejnym cyklu.", v_defrost: "Trwa odszranianie: ocena ogrzewania jest wstrzymana. Bieżące odczyty są nadal widoczne.",
      v_no_limits: "Brakuje limitów dla tego modelu. Dodaj punkty maksymalnej mocy cieplnej lub zakres prędkości sprężarki w profilu modelu.",
      v_at_limit: "Sprężarka pracuje z pełną prędkością, a zasilanie utrzymuje się ponad 2 K poniżej nastawy. Niższa nastawa zasilania na krzywej grzewczej pozwala odzyskać część mocy cieplnej i poprawić COP.",
      v_at_limit_buh: "Pompa pracuje na granicy mocy i korzysta z grzałki. Niższa nastawa zasilania na krzywej grzewczej pozwala odzyskać część mocy cieplnej i poprawić COP.",
      v_near_limit: "Pompa pracuje blisko szacowanego maksimum dla tej temperatury wody i powietrza.",
      v_surplus: "Woda jest od co najmniej 10 minut dużo cieplejsza od nastawy (teraz +{k} K). Możliwe, że pokoje odbierają mniej ciepła, niż pompa wytwarza. Sprawdź, czy otwartych jest dość klimakonwektorów i zaworów.",
      v_ok_efficient: "Pompa ma rezerwę mocy, a COP osiąga lub przekracza wartość znamionową.",
      v_ok: "Pompa pracuje z rezerwą mocy.",
      profile: "Profil modelu", profile_hint: "Dane dotyczą modelu wybranego w konfiguracji. Możesz uzupełnić braki lub nadpisać wartości. Zmiany obowiązują w całej integracji.",
      p_out: "Temp. zewnętrzna (°C)", p_water: "Temp. wody (°C)", p_hmax: "Maks. moc cieplna (kW)", p_cop: "COP katalogowy", p_src: "Źródło", add: "Dodaj punkt", new_hint: "W ostatnim wierszu możesz dodać punkt z tabeli mocy. Wpisz temperaturę zewnętrzną i temperaturę wody oraz maksymalną moc cieplną lub COP dla tych warunków. Wybierz „Dodaj punkt”.",
      rps_min: "Min. prędkość sprężarki", rps_max: "Maks. prędkość sprężarki", learned_from: "wyznaczono z {n} cykli",
      learned_hmax: "Wyznaczono z cykli przy pełnej prędkości", from_samples: "z {n} pomiarów",
      src: { datasheet: "Karta katalogowa", learned: "Wyuczona", manual: "Wprowadzona ręcznie", estimate: "Szacowana" }, missing: "Brak", reset: "Usuń własną wartość",
      saved: "Zapisano. Wartość obowiązuje w całej integracji.", error: "Nie zapisano: {msg}", not_found: "Brak encji Daikin Cycle ML.",
      room_seen: "Pompa dostarcza więcej ciepła, niż przewidywano. Maksymalna moc wynosi co najmniej {kw} kW.",
      est_max: "Szacunek z maksymalnej mocy Daikin ({kw} kW przy A7/W35), niższy przy mrozie",
      est_nominal: "Szacunek z nominalnej mocy {kw} kW, niższy przy mrozie. Możesz go skorygować w profilu modelu.",
      seen: "Odczyt przekroczył szacunek. Maksimum podniesiono do bieżącej mocy.",
      f_seen: "Maksimum to najwyższa prędkość osiągnięta w co najmniej 3 cyklach",
      el_est: "Szacunek (maksymalna moc cieplna ÷ COP)",
      v_buh_on: "Grzałka pracuje, mimo że pompa ma rezerwę mocy. Decyduje o tym sterownik Daikin. Sprawdź temperaturę równowagi, opóźnienie po starcie, odszranianie i tryb awaryjny.",
      states: { heating: "Ogrzewanie", dhw: "Ciepła woda", off: "Wył." }, house_dhw: "Dom: potrzebuje około {need} kW przy {out} °C (straty ciepła {ua} W/K). Pompa ciepła podgrzewa teraz zasobnik.", cold: "Zimny dzień ({out} °C): dom potrzebuje około {need} kW, a pompa ciepła może dać około {can} kW przy wodzie 35 °C (szacunek).", cold_short: "Brakuje około {kw} kW: musi pomóc grzałka.", v_dhw: "Przygotowanie CWU: ciepło trafia do zasobnika. Wskaźniki pokazują obciążenie pompy ciepła.", est_own: "Szacunek z Twoich pomiarów ({kw} kW przy {at})", seen_rps: "Twoje cykle wskazują około {v} rps. Usuń swoją wartość, aby jej użyć.", calc: "obliczone", settings: "Ustawienia", backup: "Grzałka", on: "Włączone", off: "Wyłączone", v_data_missing: "Bieżące dane są niepełne. Nie można jeszcze ocenić wydajności.", buh_reported: "Grzałka jest włączona.", v_speed_unconfirmed: "Oczekiwanie na prędkość sprężarki z tego samego okresu przed oceną limitu ogrzewania.", v_heating_only: "Zalecenia dla krzywej grzewczej są dostępne tylko podczas potwierdzonego ogrzewania pomieszczeń."
    },
    de: {
      house_dhw: "Gebäude: Bei {out} °C werden etwa {need} kW benötigt (Wärmeverlust {ua} W/K). Die Wärmepumpe erwärmt gerade den Speicher.",
      cold: "Kalter Tag ({out} °C): Das Gebäude braucht etwa {need} kW, die Wärmepumpe schafft rund {can} kW bei 35 °C Wasser (Schätzung).",
      cold_short: "Dann fehlen etwa {kw} kW, die der Heizstab liefern muss.",
      v_dhw: "Warmwasserlauf: Die Wärme geht in den Speicher. Die Anzeigen zeigen, wie stark die Wärmepumpe arbeitet.",
      est_own: "Schätzung aus eigenen Messwerten ({kw} kW bei {at})", seen_rps: "Deine Läufe zeigen etwa {v} rps. Entferne deinen Wert, um das zu verwenden.", calc: "berechnet",
      house: "Gebäude: Bei {out} °C werden etwa {need} kW benötigt (Wärmeverlust {ua} W/K). Die Wärmepumpe liefert derzeit {heat} kW.",
      title: "Leistung", sub: "Auslastung · Verdichter · COP am Nennbetriebspunkt", thermal: "Auslastung", electrical: "Elektrische Leistung",
      compressor: "Verdichter", cop_spec: "COP im Vergleich zum Nennwert", spec: "Nennwert", outdoor: "Außen", water: "Vorlauf", heat: "Heizleistung",
      backup: "Heizstab", on: "Ein", off: "Aus", headroom: "RESERVE", little: "WENIG RESERVE", none: "AM LIMIT",
      room: "Bei {out} °C / {lwt} °C sind schätzungsweise noch {kw} kW Heizleistung verfügbar.",
      room_none: "Ergänze die maximale Heizleistung für diesen Betriebspunkt im Modellprofil, um die Reserve in kW zu sehen.",
      miss_hc: "Maximale Heizleistung unbekannt – im Modellprofil ergänzen", miss_el: "Maximale Heizleistung und Nenn-COP erforderlich", miss_f: "Drehzahlbereich noch unbekannt",
      nearest: "Nächster Punkt: {from} · Ergänze einen Punkt näher an {out} °C / {lwt} °C",
      v_idle: "Verdichter aus. Die Anzeigen werden beim nächsten Lauf aktualisiert.", v_defrost: "Abtauung: Die Bewertung der Heizung ist pausiert. Die Live-Werte bleiben sichtbar.",
      v_no_limits: "Noch keine Grenzwerte für dieses Modell. Ergänze maximale Heizleistungen oder den Drehzahlbereich im Modellprofil.",
      v_at_limit: "Am Limit: Trotz maximaler Drehzahl bleibt der Vorlauf mehr als 2 K unter Soll. Eine niedrigere Heizkurve erhöht verfügbare Leistung und COP.",
      v_at_limit_buh: "Am Limit und Heizstab aktiv. Eine niedrigere Heizkurve erhöht verfügbare Leistung und COP.",
      v_near_limit: "Hohe Last: nahe am geschätzten Maximum für diese Außen- und Wassertemperatur.",
      v_surplus: "Das Wasser ist seit mindestens 10 Minuten viel wärmer als sein Sollwert (jetzt +{k} K). Vielleicht nehmen die Räume weniger Wärme auf, als die Wärmepumpe erzeugt. Prüfe, ob genug Gebläsekonvektoren oder Ventile offen sind.",
      v_ok_efficient: "Leistungsreserve und COP mindestens auf Nennniveau. Die Wärmepumpe arbeitet im effizienten Bereich.",
      v_ok: "Betrieb mit Leistungsreserve.",
      profile: "Modellprofil", profile_hint: "Werte des bei der Einrichtung gewählten Modells. Ergänzungen und Änderungen gelten für die gesamte Integration.",
      p_out: "Außen °C", p_water: "Wasser °C", p_hmax: "Max. Heizleistung kW", p_cop: "Nenn-COP", p_src: "Quelle", add: "Punkt hinzufügen", new_hint: "Ergänze in der letzten Zeile einen Punkt aus der Leistungstabelle. Gib Außen- und Wassertemperatur sowie maximale Heizleistung und/oder COP an und wähle „Punkt hinzufügen“.",
      rps_min: "Mindestdrehzahl", rps_max: "Höchstdrehzahl", learned_from: "aus {n} Läufen erlernt",
      learned_hmax: "Aus Läufen bei Höchstdrehzahl erlernt", from_samples: "aus {n} Messwerten",
      src: { datasheet: "Datenblatt", learned: "Erlernt", manual: "Eigener Wert", estimate: "Schätzung" }, missing: "Fehlt", reset: "Eigenen Wert entfernen",
      saved: "Gespeichert. Gilt für die gesamte Integration.", error: "Nicht gespeichert: {msg}", not_found: "Keine Entitäten für Daikin Cycle ML gefunden.",
      room_seen: "Hier liefert das Gerät mehr als geschätzt. Das Maximum beträgt mindestens {kw} kW.",
      est_max: "Schätzung anhand des Daikin-Maximums ({kw} kW bei A7/W35), bei Frost geringer",
      est_nominal: "Schätzung anhand der Nennleistung von {kw} kW, bei Frost geringer. Im Modellprofil anpassbar.",
      seen: "Leistung über der Schätzung. Das Maximum wurde auf die aktuelle Leistung angehoben.",
      f_seen: "Maximum = höchste Drehzahl, die mindestens 3 Läufe erreichten",
      el_est: "Schätzung (maximale Heizleistung ÷ COP)",
      v_buh_on: "Der Heizstab ist trotz Leistungsreserve aktiv. Der Daikin-Regler entscheidet darüber. Prüfe Bivalenztemperatur, Startverzögerung, Abtauung und Notbetrieb.",
      states: { heating: "Heizen", dhw: "Warmwasser", off: "Aus" }, settings: "Einstellungen", v_data_missing: "Die Live-Daten sind unvollständig. Die Leistung lässt sich noch nicht bewerten.", buh_reported: "Der Heizstab ist in Betrieb.", v_speed_unconfirmed: "Warte auf die im selben Zeitraum gemessene Verdichterdrehzahl, um die Heizgrenze zu bewerten.", v_heating_only: "Heizkurvenempfehlungen gibt es nur während der Raumheizung."
    },
    en: {
      house_dhw: "House: needs about {need} kW at {out} °C (heat loss {ua} W/K). The heat pump is heating the tank now.",
      cold: "Cold day ({out} °C): the house needs about {need} kW, the heat pump can give about {can} kW with 35 °C water (estimate).",
      cold_short: "That is about {kw} kW short: the backup heater has to help.",
      v_dhw: "Hot-water run: the heat goes to the tank. The dials show how hard the heat pump works.",
      est_own: "Estimate from your own measurements ({kw} kW at {at})", seen_rps: "Your runs show about {v} rps. Remove your value to use that.", calc: "calculated",
      settings: "Settings",
      house: "House: needs about {need} kW at {out} °C (heat loss {ua} W/K); the heat pump gives {heat} kW now.",
      title: "Performance", sub: "Capacity · compressor · COP vs rating point", thermal: "Capacity used", electrical: "Electrical power",
      compressor: "Compressor", cop_spec: "COP vs rating point", spec: "rating", outdoor: "Outdoor", water: "Leaving water", heat: "Heat out",
      backup: "Backup heater", on: "On", off: "Off", headroom: "RESERVE", little: "LITTLE RESERVE", none: "AT ITS LIMIT",
      room: "About {kw} kW more heat available from the heat pump at {out} °C / {lwt} °C (estimate).",
      room_none: "Add the max heat for this condition in the model profile to see the kW left.",
      miss_hc: "Max heat unknown · add it in the model profile", miss_el: "Needs max heat and spec COP", miss_f: "Speed range not known yet",
      nearest: "Nearest point: {from} · add a point closer to {out} °C / {lwt} °C",
      v_idle: "The compressor is off. The dials show the next run.", v_defrost: "Defrosting: the heating assessment is paused. Live readings remain visible.",
      v_data_missing: "Live data is incomplete. Performance cannot be assessed yet.", buh_reported: "The backup heater is on.",
      v_speed_unconfirmed: "Waiting for compressor speed from the same period before assessing the heating limit.",
      v_heating_only: "Heating-curve advice is only available during confirmed space heating.",
      v_no_limits: "No limits known for this model yet. Add max heat points or the compressor range in the model profile.",
      v_at_limit: "At its limit: the compressor is at full speed and the water stays more than 2 K below its target. A lower water temperature (heating curve) gives back capacity and COP.",
      v_at_limit_buh: "At its limit and the backup heater is on. A lower water temperature (heating curve) gives back capacity and COP.",
      v_near_limit: "Working hard: close to the estimated maximum at this outdoor and water temperature.",
      v_surplus: "The water has been much warmer than its target for at least 10 minutes (now +{k} K). The rooms may take less heat than the heat pump makes. Check that enough fan coils or valves are open.",
      v_ok_efficient: "Room to spare and a COP at or above the rating point: the efficient part of the curve.",
      v_ok: "Running with room to spare.",
      profile: "Model profile", profile_hint: "From the model chosen in setup. Fill in what is missing or adjust a value: your value is used by the whole integration.",
      p_out: "Outdoor °C", p_water: "Water °C", p_hmax: "Max heat kW", p_cop: "Spec COP", p_src: "Source", add: "Add point", new_hint: "Last row: add a point from your datasheet (capacity table). Fill in the outdoor and water temperature, then the maximum heat and/or the COP at that condition, and press Add point.",
      rps_min: "Compressor minimum", rps_max: "Compressor maximum", learned_from: "learned from {n} runs",
      learned_hmax: "Learned from your runs at full speed", from_samples: "from {n} samples",
      src: { datasheet: "Datasheet", learned: "Learned", manual: "Manual", estimate: "Estimate" }, missing: "Missing", reset: "Remove my value",
      saved: "Saved: used by the whole integration.", error: "Not saved: {msg}", not_found: "Daikin Cycle ML entities not found.",
      room_seen: "It delivers more than the estimate here: the maximum is at least {kw} kW.",
      est_max: "Estimate from Daikin's maximum ({kw} kW at A7/W35), lower in frost",
      est_nominal: "Estimate from the nominal {kw} kW, lower in frost · adjust it in the model profile",
      seen: "Delivers more than the estimate: maximum raised to what it does now",
      f_seen: "Maximum = highest speed at least 3 runs reached",
      el_est: "Estimate (max heat ÷ COP)",
      v_buh_on: "The backup heater is on while the heat pump still has reserve. The Daikin controller decides this (equilibrium temperature, delay after start, defrost or emergency mode): check those settings.",
      states: { heating: "Heating", dhw: "Hot water", off: "Off" },
    },
    nl: {
      house_dhw: "Woning: vraagt ongeveer {need} kW bij {out} °C (warmteverlies {ua} W/K). De warmtepomp verwarmt nu de boiler.",
      cold: "Koude dag ({out} °C): de woning vraagt ongeveer {need} kW, de warmtepomp kan ongeveer {can} kW geven met water van 35 °C (schatting).",
      cold_short: "Dat is ongeveer {kw} kW te weinig: de backup-heater moet dan helpen.",
      v_dhw: "Warmwaterrun: de warmte gaat naar de boiler. De meters tonen hoe hard de warmtepomp werkt.",
      est_own: "Schatting uit je eigen metingen ({kw} kW bij {at})", seen_rps: "Je runs tonen ongeveer {v} rps. Wis je waarde om die te gebruiken.", calc: "berekend",
      settings: "Instellingen",
      house: "Woning: vraagt ongeveer {need} kW bij {out} °C (warmteverlies {ua} W/K); de warmtepomp geeft nu {heat} kW.",
      title: "Prestatie", sub: "Vermogen · compressor · COP t.o.v. meetpunt", thermal: "Benut vermogen", electrical: "Elektrisch vermogen",
      compressor: "Compressor", cop_spec: "COP t.o.v. meetpunt", spec: "meetpunt", outdoor: "Buiten", water: "Aanvoer", heat: "Warmte",
      backup: "Backup-heater", on: "Aan", off: "Uit", headroom: "RESERVE", little: "WEINIG RESERVE", none: "OP ZIJN GRENS",
      room: "Nog ongeveer {kw} kW warmte beschikbaar uit de warmtepomp bij {out} °C / {lwt} °C (schatting).",
      room_none: "Vul het maximale vermogen voor deze situatie in het modelprofiel in om de resterende kW te zien.",
      miss_hc: "Max. vermogen onbekend · vul het in het modelprofiel in", miss_el: "Vraagt max. vermogen en spec-COP", miss_f: "Toerenbereik nog niet bekend",
      nearest: "Dichtstbijzijnd punt: {from} · voeg een punt dichter bij {out} °C / {lwt} °C toe",
      v_idle: "De compressor staat uit. De meters tonen de volgende run.", v_defrost: "Ontdooien: de beoordeling van de verwarming is gepauzeerd. Livemetingen blijven zichtbaar.",
      v_data_missing: "Livegegevens zijn onvolledig. De prestaties kunnen nog niet worden beoordeeld.", buh_reported: "De elektrische bijverwarming staat aan.",
      v_speed_unconfirmed: "Wacht op het compressortoerental uit dezelfde periode om de verwarmingsgrens te beoordelen.",
      v_heating_only: "Advies over de stooklijn is alleen beschikbaar als de ruimteverwarming actief is.",
      v_no_limits: "Nog geen grenzen bekend voor dit model. Vul maximaal-vermogenpunten of het compressorbereik in het modelprofiel in.",
      v_at_limit: "Op zijn grens: de compressor draait op vol toerental en het water blijft meer dan 2 K onder het doel. Een lagere watertemperatuur (stooklijn) geeft vermogen en COP terug.",
      v_at_limit_buh: "Op zijn grens en de backup-heater staat aan. Een lagere watertemperatuur (stooklijn) geeft vermogen en COP terug.",
      v_near_limit: "Werkt hard: dicht bij het geschatte maximum bij deze buiten- en watertemperatuur.",
      v_surplus: "Het water is al minstens 10 minuten veel warmer dan zijn doel (nu +{k} K). Misschien nemen de kamers minder warmte op dan de warmtepomp maakt. Kijk of er genoeg ventilo's of kranen open staan.",
      v_ok_efficient: "Ruim binnen de grens en een COP op of boven het meetpunt: het zuinige deel van de curve.",
      v_ok: "Draait ruim binnen de grens.",
      profile: "Modelprofiel", profile_hint: "Uit het model van de installatie. Vul aan wat ontbreekt of pas een waarde aan: je waarde wordt door de hele integratie gebruikt.",
      p_out: "Buiten °C", p_water: "Water °C", p_hmax: "Max. vermogen kW", p_cop: "Spec-COP", p_src: "Bron", add: "Punt toevoegen", new_hint: "Laatste regel: voeg een punt toe uit je datasheet (vermogenstabel). Vul de buiten- en watertemperatuur in, dan het maximale vermogen en/of de COP bij die condities, en druk op Punt toevoegen.",
      rps_min: "Compressor minimum", rps_max: "Compressor maximum", learned_from: "geleerd uit {n} runs",
      learned_hmax: "Geleerd uit je runs op vol toerental", from_samples: "uit {n} metingen",
      src: { datasheet: "Datasheet", learned: "Geleerd", manual: "Handmatig", estimate: "Schatting" }, missing: "Ontbreekt", reset: "Mijn waarde wissen",
      saved: "Opgeslagen: de hele integratie gebruikt het.", error: "Niet opgeslagen: {msg}", not_found: "Daikin Cycle ML-entiteiten niet gevonden.",
      room_seen: "Hij levert hier meer dan de schatting: het maximum is minstens {kw} kW.",
      est_max: "Schatting uit het Daikin-maximum ({kw} kW bij A7/W35), lager bij vorst",
      est_nominal: "Schatting uit het nominale vermogen {kw} kW, lager bij vorst · aan te passen in het modelprofiel",
      seen: "Levert meer dan de schatting: maximum verhoogd tot wat hij nu doet",
      f_seen: "Maximum = hoogste toerental dat minstens 3 runs haalden",
      el_est: "Schatting (max. warmte ÷ COP)",
      v_buh_on: "De backup-heater staat aan terwijl de warmtepomp nog reserve heeft. Dat beslist de Daikin-regeling (evenwichtstemperatuur, vertraging na de start, ontdooien of noodbedrijf): controleer die instellingen.",
      states: { heating: "Verwarmen", dhw: "Warm water", off: "Uit" },
    },
    fr: {
      house_dhw: "Logement : demande environ {need} kW à {out} °C (déperditions {ua} W/K). La pompe à chaleur chauffe actuellement le ballon.",
      cold: "Jour froid ({out} °C) : le logement demande environ {need} kW, la pompe à chaleur peut fournir environ {can} kW avec une eau à 35 °C (estimation).",
      cold_short: "Il manque environ {kw} kW : l'appoint électrique doit aider.",
      v_dhw: "Cycle d'eau chaude : la chaleur va au ballon. Les cadrans montrent l'effort de la pompe à chaleur.",
      est_own: "Estimation d'après vos propres mesures ({kw} kW à {at})", seen_rps: "Vos cycles indiquent environ {v} rps. Effacez votre valeur pour l'utiliser.", calc: "calculé",
      settings: "Paramètres",
      house: "Logement : demande environ {need} kW à {out} °C (déperditions {ua} W/K) ; la pompe à chaleur donne {heat} kW.",
      title: "Performance", sub: "Puissance · compresseur · COP / point de mesure", thermal: "Puissance utilisée", electrical: "Puissance électrique",
      compressor: "Compresseur", cop_spec: "COP / point de mesure", spec: "point", outdoor: "Extérieur", water: "Départ", heat: "Chaleur",
      backup: "Appoint", on: "Marche", off: "Arrêt", headroom: "RÉSERVE", little: "PEU DE RÉSERVE", none: "À SA LIMITE",
      room: "Encore environ {kw} kW de chaleur disponibles de la pompe à chaleur à {out} °C / {lwt} °C (estimation).",
      room_none: "Ajoutez la puissance max. pour cette condition dans le profil du modèle pour voir les kW restants.",
      miss_hc: "Puissance max. inconnue · ajoutez-la dans le profil du modèle", miss_el: "Demande la puissance max. et le COP de la fiche", miss_f: "Plage de vitesse pas encore connue",
      nearest: "Point le plus proche : {from} · ajoutez un point plus proche de {out} °C / {lwt} °C",
      v_idle: "Le compresseur est à l'arrêt. Les cadrans montrent le prochain cycle.", v_defrost: "Dégivrage : l’évaluation du chauffage est en pause. Les mesures en direct restent visibles.",
      v_data_missing: "Les données en direct sont incomplètes. Les performances ne peuvent pas encore être évaluées.", buh_reported: "L’appoint électrique est en marche.",
      v_speed_unconfirmed: "Attente de la vitesse du compresseur sur la même période pour évaluer la limite de chauffage.",
      v_heating_only: "Les conseils sur la loi d’eau ne sont disponibles que pendant le chauffage des locaux.",
      v_no_limits: "Aucune limite connue pour ce modèle. Ajoutez des points de puissance max. ou la plage du compresseur dans le profil du modèle.",
      v_at_limit: "À sa limite : le compresseur est à pleine vitesse et l'eau reste plus de 2 K sous sa cible. Une eau moins chaude (loi d'eau) rend de la puissance et du COP.",
      v_at_limit_buh: "À sa limite et l'appoint électrique est en marche. Une eau moins chaude (loi d'eau) rend de la puissance et du COP.",
      v_near_limit: "Travaille dur : proche du maximum estimé à cette température extérieure et d'eau.",
      v_surplus: "L'eau est nettement plus chaude que sa cible depuis au moins 10 minutes (maintenant +{k} K). Les pièces prennent peut-être moins de chaleur que la pompe à chaleur n'en produit. Vérifiez qu'assez de ventilo-convecteurs ou de vannes sont ouverts.",
      v_ok_efficient: "De la réserve et un COP égal ou supérieur au point de mesure : la partie efficace de la courbe.",
      v_ok: "Fonctionne avec de la réserve.",
      profile: "Profil du modèle", profile_hint: "Issu du modèle choisi à l'installation. Complétez ce qui manque ou ajustez une valeur : elle est utilisée par toute l'intégration.",
      p_out: "Extérieur °C", p_water: "Eau °C", p_hmax: "Puissance max. kW", p_cop: "COP fiche", p_src: "Source", add: "Ajouter un point", new_hint: "Dernière ligne : ajoutez un point de votre fiche technique (tableau de puissances). Saisissez la température extérieure et de l'eau, puis la puissance max. et/ou le COP à ces conditions, et appuyez sur Ajouter un point.",
      rps_min: "Compresseur minimum", rps_max: "Compresseur maximum", learned_from: "appris sur {n} cycles",
      learned_hmax: "Appris de vos cycles à pleine vitesse", from_samples: "sur {n} mesures",
      src: { datasheet: "Fiche", learned: "Appris", manual: "Manuel", estimate: "Estimation" }, missing: "Manquant", reset: "Effacer ma valeur",
      saved: "Enregistré : utilisé par toute l'intégration.", error: "Non enregistré : {msg}", not_found: "Entités Daikin Cycle ML introuvables.",
      room_seen: "Elle fournit ici plus que l'estimation : le maximum est d'au moins {kw} kW.",
      est_max: "Estimation à partir du maximum Daikin ({kw} kW à A7/W35), plus bas par gel",
      est_nominal: "Estimation à partir des {kw} kW nominaux, plus bas par gel · modifiable dans le profil du modèle",
      seen: "Fournit plus que l'estimation : maximum relevé à ce qu'elle fait maintenant",
      f_seen: "Maximum = vitesse la plus haute atteinte par au moins 3 cycles",
      el_est: "Estimation (chaleur max. ÷ COP)",
      v_buh_on: "L'appoint électrique est en marche alors que la pompe à chaleur a encore de la réserve. C'est la régulation Daikin qui décide (température d'équilibre, délai après le démarrage, dégivrage ou mode secours) : vérifiez ces réglages.",
      states: { heating: "Chauffage", dhw: "Eau chaude", off: "Arrêt" },
    },
    it: {
      house_dhw: "Casa: richiede circa {need} kW a {out} °C (dispersioni {ua} W/K). La pompa di calore sta scaldando il serbatoio.",
      cold: "Giorno freddo ({out} °C): la casa richiede circa {need} kW, la pompa di calore può fornire circa {can} kW con acqua a 35 °C (stima).",
      cold_short: "Mancano circa {kw} kW: deve aiutare la resistenza ausiliaria.",
      v_dhw: "Ciclo acqua calda: il calore va al serbatoio. I quadranti mostrano quanto lavora la pompa di calore.",
      est_own: "Stima dalle tue misure ({kw} kW a {at})", seen_rps: "I tuoi cicli mostrano circa {v} rps. Cancella il tuo valore per usarlo.", calc: "calcolato",
      settings: "Impostazioni",
      house: "Casa: richiede circa {need} kW a {out} °C (dispersioni {ua} W/K); la pompa di calore fornisce {heat} kW.",
      title: "Prestazioni", sub: "Potenza · compressore · COP / punto di misura", thermal: "Potenza usata", electrical: "Potenza elettrica",
      compressor: "Compressore", cop_spec: "COP / punto di misura", spec: "punto", outdoor: "Esterna", water: "Mandata", heat: "Calore",
      backup: "Resistenza", on: "Accesa", off: "Spenta", headroom: "MARGINE", little: "POCO MARGINE", none: "AL LIMITE",
      room: "Ancora circa {kw} kW di calore disponibili dalla pompa di calore a {out} °C / {lwt} °C (stima).",
      room_none: "Aggiungi la potenza max. per questa condizione nel profilo del modello per vedere i kW rimanenti.",
      miss_hc: "Potenza max. sconosciuta · aggiungila nel profilo del modello", miss_el: "Richiede la potenza max. e il COP della scheda tecnica", miss_f: "Campo di velocità non ancora noto",
      nearest: "Punto più vicino: {from} · aggiungi un punto più vicino a {out} °C / {lwt} °C",
      v_idle: "Il compressore è spento. I quadranti mostrano il prossimo ciclo.", v_defrost: "Sbrinamento: la valutazione del riscaldamento è sospesa. Le misurazioni in tempo reale restano visibili.",
      v_data_missing: "I dati in tempo reale sono incompleti. Non è ancora possibile valutare le prestazioni.", buh_reported: "La resistenza ausiliaria è in funzione.",
      v_speed_unconfirmed: "In attesa della velocità del compressore misurata nello stesso periodo per valutare il limite di riscaldamento.",
      v_heating_only: "I consigli sulla curva climatica sono disponibili solo durante il riscaldamento degli ambienti.",
      v_no_limits: "Nessun limite noto per questo modello. Aggiungi punti di potenza max. o il campo del compressore nel profilo del modello.",
      v_at_limit: "Al limite: il compressore è a piena velocità e l'acqua resta più di 2 K sotto il suo obiettivo. Acqua meno calda (curva climatica) restituisce potenza e COP.",
      v_at_limit_buh: "Al limite e la resistenza ausiliaria è in funzione. Acqua meno calda (curva climatica) restituisce potenza e COP.",
      v_near_limit: "Lavora duro: vicino al massimo stimato a questa temperatura esterna e dell'acqua.",
      v_surplus: "L'acqua è molto più calda del suo obiettivo da almeno 10 minuti (ora +{k} K). Forse le stanze assorbono meno calore di quanto la pompa di calore produce. Controlla che ci siano abbastanza ventilconvettori o valvole aperti.",
      v_ok_efficient: "Margine disponibile e un COP pari o superiore al punto di misura: la parte efficiente della curva.",
      v_ok: "Funziona con margine.",
      profile: "Profilo del modello", profile_hint: "Dal modello scelto all'installazione. Completa ciò che manca o modifica un valore: viene usato da tutta l'integrazione.",
      p_out: "Esterna °C", p_water: "Acqua °C", p_hmax: "Potenza max. kW", p_cop: "COP scheda", p_src: "Fonte", add: "Aggiungi punto", new_hint: "Ultima riga: aggiungi un punto dalla tua scheda tecnica (tabella delle potenze). Inserisci la temperatura esterna e dell'acqua, poi la potenza max. e/o il COP a quelle condizioni, e premi Aggiungi punto.",
      rps_min: "Compressore minimo", rps_max: "Compressore massimo", learned_from: "appreso da {n} cicli",
      learned_hmax: "Appreso dai tuoi cicli a piena velocità", from_samples: "da {n} misure",
      src: { datasheet: "Scheda", learned: "Appreso", manual: "Manuale", estimate: "Stima" }, missing: "Mancante", reset: "Cancella il mio valore",
      saved: "Salvato: usato da tutta l'integrazione.", error: "Non salvato: {msg}", not_found: "Entità di Daikin Cycle ML non trovate.",
      room_seen: "Qui fornisce più della stima: il massimo è almeno {kw} kW.",
      est_max: "Stima dal massimo Daikin ({kw} kW a A7/W35), più bassa con il gelo",
      est_nominal: "Stima dai {kw} kW nominali, più bassa con il gelo · modificabile nel profilo del modello",
      seen: "Fornisce più della stima: massimo alzato a quello che fa ora",
      f_seen: "Massimo = velocità più alta raggiunta da almeno 3 cicli",
      el_est: "Stima (calore max. ÷ COP)",
      v_buh_on: "La resistenza ausiliaria è in funzione mentre la pompa di calore ha ancora margine. Decide la regolazione Daikin (temperatura di equilibrio, ritardo dopo l'avvio, sbrinamento o modalità di emergenza): controlla queste impostazioni.",
      states: { heating: "Riscaldamento", dhw: "Acqua calda", off: "Spento" },
    },
  };

  function makeFmt(lang) {
    const loc = lang === "nl" ? "nl-NL" : lang === "fr" ? "fr-FR" : lang === "it" ? "it-IT" : lang === "pl" ? "pl-PL" : lang === "de" ? "de-DE" : "en-GB";
    const nf = (d) => (v) => (v === null || v === undefined || !isFinite(v) ? "—"
      : Number(v).toLocaleString(loc, { minimumFractionDigits: d, maximumFractionDigits: d }));
    return { n0: nf(0), n1: nf(1), n2: nf(2), fill: (tpl, p) => String(tpl).replace(/\{(\w+)\}/g, (_, k) => (p[k] === undefined || p[k] === null ? "—" : p[k])) };
  }

  /* 240° dial, 0-100 %, amber from WATCH, red from BAD */
  function dial(p, title, sub, big, note) {
    const M = P.model, cx = 100, cy = 100, R = 82, a0 = 150, span = 240, has = p !== null && isFinite(p);
    const ang = (v) => (a0 + (Math.max(0, Math.min(100, v)) / 100) * span) * Math.PI / 180;
    const pt = (v, r) => [cx + r * Math.cos(ang(v)), cy + r * Math.sin(ang(v))];
    const arc = (v0, v1, r) => {
      const [x0, y0] = pt(v0, r), [x1, y1] = pt(v1, r), large = (v1 - v0) * span / 100 > 180 ? 1 : 0;
      return `M${x0.toFixed(1)} ${y0.toFixed(1)} A${r} ${r} 0 ${large} 1 ${x1.toFixed(1)} ${y1.toFixed(1)}`;
    };
    let s = `<path d="${arc(0, 100, R)}" fill="none" stroke="#1d2731" stroke-width="10" stroke-linecap="round"/>`
      + `<path d="${arc(M.WATCH, M.BAD, R)}" fill="none" stroke="${C.watch}" stroke-width="10" opacity=".85"/>`
      + `<path d="${arc(M.BAD, 100, R)}" fill="none" stroke="${C.bad}" stroke-width="10" stroke-linecap="round"/>`;
    if (has) s += `<path d="${arc(0, Math.max(0.5, Math.min(100, p)), R)}" fill="none" stroke="${C[M.zone(p)]}" stroke-width="4" stroke-linecap="round"/>`;
    for (let v = 0; v <= 100; v += 5) {
      const major = v % 10 === 0, [x0, y0] = pt(v, R - 9), [x1, y1] = pt(v, R - (major ? 18 : 13));
      s += `<line x1="${x0.toFixed(1)}" y1="${y0.toFixed(1)}" x2="${x1.toFixed(1)}" y2="${y1.toFixed(1)}" class="tk" stroke-width="${major ? 1.6 : 0.8}"/>`;
      if (major && (big || v % 20 === 0)) {
        const [lx, ly] = pt(v, R - 28);
        s += `<text x="${lx.toFixed(1)}" y="${(ly + 3).toFixed(1)}" class="tkl" text-anchor="middle">${v}</text>`;
      }
    }
    const deg = a0 + ((has ? Math.max(0, Math.min(104, p)) : 0) / 100) * span;
    s += `<g class="needle" style="transform-origin:${cx}px ${cy}px;transform:rotate(${deg.toFixed(1)}deg)"><path d="M${cx - 8} ${cy - 2.2} L${cx + R - 14} ${cy} L${cx - 8} ${cy + 2.2}z" fill="${has ? C.bad : "#56626e"}"/></g>`
      + `<circle cx="${cx}" cy="${cy}" r="7" fill="#2a3540" stroke="#0b0f13" stroke-width="2"/>`
      + `<text x="${cx}" y="${cy + 38}" class="val" text-anchor="middle" font-size="${big ? 30 : 26}">${has ? Math.round(p) : "—"}${has ? '<tspan class="unit" dx="2">%</tspan>' : ""}</text>`;
    const esc = M.esc;
    return `<div class="dial${big ? " main" : ""}"><svg viewBox="0 0 200 160" role="img" aria-label="${esc(title)} ${has ? Math.round(p) + " %" : "—"}">${s}</svg>`
      + `<div class="cap">${esc(title)}</div><div class="sub">${esc(sub)}</div>${note ? `<div class="miss">${esc(note)}</div>` : ""}</div>`;
  }

  function srcChip(t, src, what = "") {
    const esc = P.model.esc, known = typeof src === "string" && Object.hasOwn(t.src, src);
    return src ? `<span class="srcchip ${known ? esc(src) : "missing"}">${esc(what)}${esc(known ? t.src[src] : src)}</span>` : `<span class="srcchip missing">${esc(t.missing)}</span>`;
  }

  function profile(m, t, f, ui) {
    const esc = P.model.esc, num = P.model.num, L = m.limits;
    const rpsRow = (k) => {
      const v = num(L[k === "rps_min" ? "fmin" : "fmax"]), src = m.sources[k] || null;
      const seen = num(m.learned[k]);   /* #1568: a value the unit's own runs contradict */
      const odd = src === "manual" && v !== null && seen !== null && (k === "rps_min" ? v < seen / 2 : v < seen);
      const note = odd ? f.fill(t.seen_rps, { v: f.n0(seen) }) : src === "learned" && m.learned.runs ? " · " + f.fill(t.learned_from, { n: m.learned.runs }) : "";
      return `<div class="pf"><label for="pf-${k}">${esc(t[k])}</label><div class="pin"><input id="pf-${k}" type="number" step="any" min="1" max="150" inputmode="decimal" data-field="${k}" value="${v === null ? "" : v}"><span>rps</span></div>`
        + `<div class="pmeta">${srcChip(t, src)}<span class="muted">${esc(note)}</span>${src === "manual" ? `<button type="button" class="lnk" data-act="clear-field" data-k="${k}">${esc(t.reset)}</button>` : ""}</div></div>`;
    };
    const rows = m.points.map((p) => {
      const src = p.src || {}, key = `${p.t_out}|${p.t_lwc}`;
      /* a COP that is not in the profile is calculated from the other points */
      const calc = num(p.cop) === null ? P.model.atCondition(m.points, "cop", num(p.t_out), num(p.t_lwc)) : null;
      const cell = (c) => `<input type="number" step="any" data-pt="${esc(key)}" data-c="${c}" aria-label="${esc(t["p_" + c])} ${esc(p.label || "")}${c === "cop" && calc ? " · " + esc(t.calc) : ""}" ${c === "cop" && calc ? `placeholder="≈ ${f.n2(calc.value)}" title="${esc(t.calc)}" ` : ""}class="${num(p[c]) === null && !(c === "cop" && calc) ? "empty" : ""}" value="${num(p[c]) === null ? "" : p[c]}">`;
      const chips = src.hmax && src.cop && src.hmax !== src.cop
        ? srcChip(t, src.hmax, "kW ") + " " + srcChip(t, src.cop, "COP ") : srcChip(t, src.hmax || src.cop || null);
      const manual = src.hmax === "manual" || src.cop === "manual";
      return `<tr><td>${f.n0(num(p.t_out))}</td><td>${f.n0(num(p.t_lwc))}</td><td>${cell("hmax")}</td><td>${cell("cop")}</td>`
        + `<td>${chips}${src.hmax === "learned" && num(p.hmax_n) ? ` <span class="muted">${esc(f.fill(t.from_samples, { n: f.n0(num(p.hmax_n)) }))}</span>` : ""}${manual ? ` <button type="button" class="lnk" data-act="clear-point" data-pt="${esc(key)}">${esc(t.reset)}</button>` : ""}</td></tr>`;
    }).join("");
    // Keep the draft row separate so publishing a point cannot replace its inputs.
    return `<fieldset class="prof" style="border:0;padding:0;min-width:0;margin:0"${ui.writable === true ? "" : " disabled"}><div class="hint">${esc(t.profile_hint)}</div><div class="pgrid">${rpsRow("rps_min")}${rpsRow("rps_max")}</div>`
      + `<div class="tw"><table><thead><tr><th>${esc(t.p_out)}</th><th>${esc(t.p_water)}</th><th>${esc(t.p_hmax)}</th><th>${esc(t.p_cop)}</th><th>${esc(t.p_src)}</th></tr></thead><tbody>${rows}</tbody><tfoot>`
      + `<tr class="new"><td><input type="number" step="any" id="new-t" placeholder="-7" aria-label="${esc(t.p_out)}"></td><td><input type="number" step="any" id="new-w" placeholder="35" aria-label="${esc(t.p_water)}"></td>`
      + `<td><input type="number" step="any" id="new-hc" placeholder="kW" aria-label="${esc(t.p_hmax)}"></td><td><input type="number" step="any" id="new-cop" placeholder="COP" aria-label="${esc(t.p_cop)}"></td>`
      + `<td><button type="button" class="btn" data-act="add-point">${esc(t.add)}</button></td></tr></tfoot></table></div>`
      + `<div class="hint">${esc(t.new_hint)}</div>`
      + (ui.msg ? `<div class="pmsg ${ui.msgErr ? "err" : ""}">${esc(ui.msg)}</div>` : "") + `</fieldset>`;
  }

  const compare = {
    en: ["Why compare these conditions?", "Compare steady heating at similar outdoor and leaving-water temperatures. Defrost and hot water change the load. A profile value is a reference, not a measured result."],
    nl: ["Waarom deze omstandigheden vergelijken?", "Vergelijk stabiele verwarming bij gelijkaardige buiten- en aanvoertemperaturen. Ontdooien en warm water veranderen de belasting. Een profielwaarde is een referentie, geen meting."],
    fr: ["Pourquoi ces conditions ?", "Comparez un chauffage stable à températures extérieures et de départ similaires. Dégivrage et eau chaude modifient la charge. Le profil fournit une référence théorique."],
    it: ["Perché queste condizioni?", "Confronta il riscaldamento stabile con temperature esterne e di mandata simili. Sbrinamento e acqua calda cambiano il carico. Il profilo è un riferimento teorico."],
    de: ["Warum diese Bedingungen?", "Vergleiche gleichmäßiges Heizen bei ähnlichen Außen- und Vorlauftemperaturen. Abtauen und Warmwasser ändern die Last. Profilwerte dienen als Referenz."],
    pl: ["Dlaczego porównywać te warunki?", "Porównuj stabilne ogrzewanie przy podobnej temperaturze zewnętrznej i zasilania. Odszranianie i CWU zmieniają obciążenie. Wartość z profilu to odniesienie, a nie wynik pomiaru."],
  };

  function render(m, cfg, ui) {
    const M = P.model, esc = M.esc, f = makeFmt(m.lang), L = m.limits, l = m.live;
    let t = I18N[m.lang] || I18N.en;
    const subline = ["Daikin Cycle ML", m.model].filter(Boolean).join(" · ");
    const gear = ui.headerSettings ? `<button class="perf-gear" type="button" aria-label="${esc(t.settings)}" title="${esc(t.settings)}" data-act="settings" data-card-settings aria-expanded="${Boolean(ui.settingsOpen)}">
      <svg aria-hidden="true" width="17" height="17" viewBox="0 0 24 24" fill="none" stroke="currentColor"
        stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round"><path d="M5 3v18m7-18v18m7-18v18M2 9h6m1 6h6m1-8h6"/></svg></button>` : "";
    if (m.key === "surplus") t = { ...t, v_surplus: f.fill(t.v_surplus, { k: f.n1(m.surplus) }) };   /* #1632 */
    const badge = m.ok && t["v_" + m.key] ? `<span class="badge" role="img" aria-label="${esc(t["v_" + m.key])}" style="background:${C[m.lvl]}">`
      + (m.lvl === "good" ? "✓" : m.lvl === "watch" ? "⚠" : m.lvl === "bad" ? "⛔" : "ℹ") + "</span>" : "";
    const head = `<div class="head" data-ds-header><div class="ic" aria-hidden="true"><svg width="17" height="17" viewBox="0 0 24 24" fill="none" stroke="currentColor"
      stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round"><path d="M4.6 18a9 9 0 1 1 14.8 0H4.6zM12 13l4-4M7.5 13h.1M12 6.5v.1M16.5 13h.1"/></svg></div>`
      + `<div class="hm"><div class="ht">${esc((cfg && cfg.title) || t.title)}</div><div class="hs">${esc(subline)}</div></div>${badge}${gear}</div>`;
    if (!m.ok) return head + `<div class="body"><div class="note">${esc(t.not_found)}</div></div>`;
    const cond = { out: f.n0(l.outdoor), lwt: f.n0(l.lwt) };
    const sub = {
      thermal: L.thMax !== null && !(l.heat < 0) ? `${f.n1(l.heat)} / ${f.n1(L.thMax)} kW` : `${f.n1(l.heat)} kW`,
      electrical: L.elMax !== null ? `${f.n2(l.power === null ? null : l.power / 1000)} / ${f.n2(L.elMax)} kW` : `${f.n2(l.power === null ? null : l.power / 1000)} kW`,
      compressor: L.fmin !== null && L.fmax !== null ? `${f.n0(l.rps)} rps · ${f.n0(L.fmin)}–${f.n0(L.fmax)}` : `${f.n0(l.rps)} rps`,
    };
    const note = {
      thermal: L.thMax === null ? (m.key === "data_missing" ? "" : t.miss_hc) : L.thSeen ? t.seen : L.thLearned ? t.learned_hmax
        : L.thRef ? f.fill(t.est_own, { kw: f.n1(L.thRef.hmax), at: L.thRef.label })
        : L.thEstimate ? f.fill(L.basis === "max" ? t.est_max : t.est_nominal, { kw: L.basis === "max" ? f.n2(L.anchor) : f.n0(L.anchor) })
          : !L.thExact ? f.fill(t.nearest, { from: L.thFrom.join(", "), out: cond.out, lwt: cond.lwt }) : "",
      electrical: L.elMax === null ? t.miss_el : L.elEst ? t.el_est : "",
      compressor: L.fmin === null || L.fmax === null ? t.miss_f : L.fSeen ? t.f_seen : "",
    };
    const order = m.primary === "thermal" ? ["compressor", "thermal", "electrical"]
      : m.primary === "electrical" ? ["thermal", "electrical", "compressor"] : ["thermal", "compressor", "electrical"];
    const dials = order.map((k, i) => dial(m.loads[k], t[k], sub[k], i === 1, note[k])).join("");
    const copW = m.copPct === null ? 0 : Math.max(0, Math.min(100, m.copPct - 50));
    const hz = m.atLimit ? "bad" : m.loads.thermal !== null && m.loads.thermal >= M.WATCH ? "watch" : "good";
    const incomplete = m.key === "data_missing" || m.key === "speed_unconfirmed";
    const showReserve = !incomplete && m.key !== "defrost" && !(l.heat < 0);
    const room = L.thSeen ? f.fill(t.room_seen, { kw: f.n1(L.thMax) })
      : m.headroom !== null ? f.fill(t.room, { kw: f.n1(m.headroom), out: cond.out, lwt: cond.lwt }) : t.room_none;
    const cluster = `<div class="cluster"><div class="dials">${dials}</div><div class="strip">`
      + (m.cooling ? `<div class="boost"><div class="row"><span class="k">COP</span><span class="n">${f.n2(l.cop)}</span></div></div>`
        : `<div class="boost"><div class="row"><span class="k">${esc(t.cop_spec)}</span><span class="n">${f.n2(l.cop)} · ${m.copPct === null ? "—" : f.n0(m.copPct) + " %"}</span></div>`
        + `<div class="bar"><i style="width:${copW.toFixed(1)}%"></i><b></b></div><div class="scale"><span>50 %</span><span>${esc(t.spec)} ${f.n2(L.copSpec)}</span><span>150 %</span></div></div>`)
      + `<div class="cond"><div><div class="k">${esc(t.outdoor)}</div><div class="v">${cond.out} °C</div></div><div><div class="k">${esc(t.water)}</div><div class="v">${cond.lwt} °C</div></div>`
      + `<div><div class="k">${esc(t.heat)}</div><div class="v">${l.heat === null && l.reportedHeat != null ? "≈" + f.n1(l.reportedHeat) : f.n1(l.heat)} kW</div></div><div><div class="k">${esc(t.backup)}</div><div class="v">${l.backupStatus === null ? "—" : esc(l.backupStatus ? t.on : t.off)}</div></div></div></div>`
      + (!showReserve ? "" : `<div class="room"><span class="pill" style="background:${C[hz]}">${esc(hz === "bad" ? t.none : hz === "watch" ? t.little : t.headroom)}</span><span>${esc(room)}</span></div>`) + "</div>";
    const verdict = `<div class="vd ${m.lvl}"><span>${m.lvl === "good" ? "✅" : m.lvl === "watch" ? "⚠️" : m.lvl === "bad" ? "⛔" : "ℹ️"}</span><span>${esc(t["v_" + m.key])}${incomplete && l.buh ? " " + esc(t.buh_reported) : ""}</span></div>`;
    const guidance = compare[m.lang] || compare.en;
    const why = `<details class="hint" data-perf-why><summary>${esc(guidance[0])}</summary>${esc(guidance[1])}</details>`;
    const prof = `<button type="button" class="more" data-act="prof" aria-expanded="${ui.prof ? "true" : "false"}">${ui.prof ? "▾" : "▸"} ${esc(t.profile)}</button>` + (ui.prof ? profile(m, t, f, ui) : "");
    const hs = m.house && m.key !== "defrost" && !(l.heat < 0) ? `<div class="house">🏠 ${esc(f.fill(m.key === "dhw" ? t.house_dhw : t.house, { need: f.n1(m.house.needKw), out: cond.out, ua: f.n0(m.house.ua), heat: f.n1(l.heat) }))}</div>` : "";
    const c = m.cold, short = c ? c.need - c.can : 0;
    const cd = c ? `<div class="house">❄️ ${esc(f.fill(t.cold, { out: f.n0(c.out), need: f.n1(c.need), can: f.n1(c.can) }))}${short >= 0.5 ? " " + esc(f.fill(t.cold_short, { kw: f.n1(short) })) : ""}</div>` : "";
    return head + `<div class="body"><div class="hs">${esc([t.sub, m.meta].filter(Boolean).join(" · "))}</div>${cluster}${verdict}${hs}${cd}${why}${prof}</div>`;
  }

  Object.assign(P, { render: { I18N, C, makeFmt, dial, render } });
  if (window.__dcmPerfBoot) window.__dcmPerfBoot();
})();
