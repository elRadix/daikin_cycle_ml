/*
 * Daikin Cycle ML — the Setup tab of every native card (#588).
 *
 * One file for the six cards: a "Setup" button under the card opens a
 * panel with the card and integration versions, the status of every input
 * the card needs (room sensor, weather forecast, power meter, ...), the
 * rules and numbers it judges by, the card's own Configure settings (same
 * labels, help and ranges as Configure; administrators can save them), the
 * documentation, a prefilled issue link and the diagnostics buttons.
 * Data: services get_card_setup / set_card_settings (card_setup.py).
 */
(function () {
  "use strict";
  const DOMAIN = "daikin_cycle_ml";
  const REPO = "https://github.com/elRadix/daikin_cycle_ml";
  const DOC = REPO + "/blob/main/";
  const CARDS = {
    daily_summary: { dir: "daikin-daily-summary-card", area: "Native card: Daily summary", docs: ["ml", "entities", "config"] },
    efficiency: { dir: "daikin-efficiency-card", area: "Native card: Efficiency", docs: ["config", "models", "faq"] },
    performance: { dir: "daikin-performance-card", area: "Native card: Performance / model profile", docs: ["models", "config"] },
    reports: { dir: "daikin-reports-card", area: "Native card: Reports", docs: ["reports", "config"] },
    building: { dir: "daikin-building-card", area: "Native card: Building", docs: ["building", "config"] },
    planner: { dir: "daikin-planner-card", area: "Native card: Planner", docs: ["config", "entities", "building"], ha: ["energy", "configure"], tab: true },   /* #672: settings in its own Settings tab */
  };
  const DOCS = { ml: "docs/ML.md", entities: "docs/ENTITIES.md", config: "docs/CONFIGURATION.md", models: "docs/MODEL_COMPATIBILITY.md",
    faq: "docs/FAQ.md", reports: "docs/REPORTS.md", building: "docs/BUILDING.md", trouble: "docs/TROUBLESHOOTING.md" };
  const UNITS = { short_run_min: "min", short_off_min: "min", good_run_min: "min", good_off_min: "min", good_dt_k: "K", comfort: "°C",
    rps_threshold: "rps", rps_learned: "rps", buh_kw: "kW", tank_litres: "L" };
  /* #658: pages inside Home Assistant (navigated in place) */
  const HA_PAGES = { energy: "/config/energy", configure: "/config/integrations/integration/" + DOMAIN };

  const I18N = {
    pl: {
      setup: "Konfiguracja", back: "Wróć do karty", card: "Karta", integration: "Integracja", model: "Model", missing_n: "Do sprawdzenia: {n}",
      ctl: { manual: "Brak automatycznego sterowania", blueprint: "Sterowanie przez starsze automatyzacje ({n})", external: "Zmiany z zewnętrznego źródła", mixed: "Starsza automatyzacja i ręczne zmiany", native: "Steruje DCM", native_ready: "Tryb automatyczny DCM włączony", native_wait: "DCM czeka na potwierdzenie", native_blocked: "Automatyka DCM zablokowana" }, ctl_title: "Kto steruje pompą ciepła?",
      names: { daily_summary: "Podsumowanie dnia", efficiency: "Sprawność", performance: "Wydajność", reports: "Raporty", building: "Budynek", planner: "Planner"  },
      sec: { data: "Dane wykorzystywane przez kartę", rules: "Zasady i wartości", settings: "Ustawienia", docs: "Dokumentacja", help: "Pomoc i zgłaszanie błędów" },
      st: { ok: "OK", optional: "Opcjonalne", warn: "Sprawdź", missing: "Brak" },
      ck: { source: "Źródło danych ESPAltherma", water: "Temperatury wody", flow: "Przepływ wody", outdoor: "Temperatura zewnętrzna", power: "Licznik mocy",
        buh_power: "Licznik mocy grzałki", room: "Temperatura w pomieszczeniu", weather: "Prognoza pogody", model: "Model pompy ciepła", floor_area: "Powierzchnia podłogi",
        heat_loss_days: "Dni do oceny strat ciepła", history: "Historia raportów" },
      hint: { source: "Brak źródła lub dane są nieaktualne: {v}", water: "W źródle brakuje temperatury zasilania lub powrotu.",
        flow: "Brak odczytu przepływu. Moc cieplna i COP są szacowane.", outdoor: "Ustaw czujnik zewnętrzny lub sprawdź odczyt R1T jednostki.",
        power: "Licznik nie jest używany: {v}. COP jest obliczany z oszacowania jednostki.", power_opt: "Opcjonalny. Bez licznika COP jest obliczany z oszacowania jednostki.", buh_power: "Oddzielny licznik mocy grzałki (opcjonalny).",
        room: "Wybierz czujnik temperatury w pomieszczeniu do oceny komfortu i strat ciepła.", weather: "Brak prognozy. Dane na najbliższe godziny opierają się na dzisiejszej pogodzie.",
        model: "Używany jest profil ogólny. Wybierz model, aby używać limitów z karty katalogowej.", floor_area: "Podaj powierzchnię ogrzewaną w karcie Budynek → Profil, aby otrzymać W/m² i klasę izolacji.",
        heat_loss_days: "Dni ze stabilną pracą: {a} z {b}. Trwa wyznaczanie strat ciepła.", history: "Brak danych z całej zakończonej doby." },
      noread: "Brak odczytu z {v}.",
      rl: { short_run_min: "Próg krótkiego cyklu", short_off_min: "Próg krótkiego postoju", good_run_min: "Minimalny czas pełnej oceny pracy", good_off_min: "Minimalny czas pełnej oceny postoju",
        good_dt_k: "Referencyjna ΔT", target_cycles: "Docelowa liczba cykli na dobę", pendulum_day: "Próg taktowania (cykle na dobę)", cycles_stored: "Zapisane cykle",
        comfort: "Zakres komfortu", cop_source: "Źródło COP", datasheet: "Karta katalogowa", rps_threshold: "Próg pracy sprężarki", rps_learned: "Wyuczony zakres prędkości sprężarki",
        phases: "Fazy zasilania", buh_kw: "Stopnie mocy grzałki", scheme: "Metoda obliczania stopniodni", days: "Liczba zapisanych dni", first_day: "Pierwszy dzień",
        last_final_day: "Ostatni zakończony dzień", heat_loss_days: "Dni ze stabilną pracą", published: "Wyznaczone straty ciepła", method: "Metoda", room_source: "Źródło temperatury w pomieszczeniu", price_kind: "Cena zakupu prądu", price_hours: "Godziny z ceną", house_plan: "Plan domu gotowy"  },
      yes: "tak", no: "nie", dflt: "domyślnie {v}", none: "brak", save: "Zapisz", saving: "Zapisywanie…", saved: "Zapisano. Integracja wczytuje nowe ustawienia.",
      nochange: "Brak zmian.", failed: "Nie zapisano: {msg}", admin: "Tylko administrator może zmienić te ustawienia.", where: "Te opcje są też w Ustawienia → Urządzenia i usługi → Daikin Cycle ML → Konfiguruj.",
      loading: "Wczytywanie…", offline: "Brak połączenia z Home Assistant.", noentry: "Brak wpisu integracji Daikin Cycle ML dla tej karty.", err: "Niedostępne: {msg}",
      doc: { guide: "Instrukcja karty", ml: "Cykle i jakość", entities: "Czujniki i usługi", config: "Konfiguracja", models: "Obsługiwane modele",
        faq: "FAQ", reports: "Raporty", building: "Budynek", trouble: "Rozwiązywanie problemów" },
      issue: "Zgłoś problem", issue_hint: "Otwiera formularz zgłoszenia z nazwą karty, wersjami i modelem. Dołącz dane diagnostyczne dostępne poniżej.", sv: "{p} % energii {per}", sv_per: {"month": "w tym miesiącu", "season": "w tym sezonie"}, sv_title: "Wobec Twojego własnego odniesienia przy tej samej pogodzie (karta Raporty, zakładka Oszczędności)", so: "{p} % zielonej energii {per}", so_title: "Prąd pompy ciepła z Twojej energii słonecznej, bezpośrednio lub przez baterię (karta Raporty, zakładka Słońce)"
    },
    de: {
      setup: "Einrichtung", back: "Zurück zur Karte", card: "Karte", integration: "Integration", model: "Modell", missing_n: "{n} zu prüfen",
      ctl: { native: "Steuerung durch DCM", native_ready: "DCM-Automatik an", native_wait: "DCM wartet auf Bestätigung", manual: "Keine automatische Steuerung", blueprint: "Steuerung durch {n} alte Automation(en)", external: "Extern geändert", mixed: "Alte Automation und manuelle Eingriffe", native_blocked: "DCM-Automatik blockiert" }, ctl_title: "Wer steuert die Wärmepumpe?",
      names: { daily_summary: "Tageszusammenfassung", efficiency: "Effizienz", performance: "Leistung", reports: "Berichte", building: "Gebäude", planner: "Planer" },
      sec: { data: "Daten der Karte", rules: "Regeln und Kennzahlen", settings: "Einstellungen", docs: "Dokumentation", help: "Hilfe und Fehlerberichte" },
      st: { ok: "OK", optional: "Optional", warn: "Prüfen", missing: "Fehlt" },
      ck: { source: "ESPAltherma-Quelle", water: "Wassertemperaturen", flow: "Wasserdurchfluss", outdoor: "Außentemperatur", power: "Leistungsmesser",
        buh_power: "Heizstabzähler", room: "Raumtemperatur", weather: "Wettervorhersage", model: "Wärmepumpenmodell", floor_area: "Beheizte Fläche",
        heat_loss_days: "Messtage für Wärmeverlust", history: "Berichtsverlauf" },
      hint: { source: "Fehlt oder veraltet: {v}", water: "Die Quelle liefert keine Vorlauf- oder Rücklauftemperatur.",
        flow: "Kein Durchflusswert. Heizleistung und COP werden geschätzt.", outdoor: "Wähle einen Außensensor oder prüfe R1T am Gerät.",
        power: "Nicht verwendet: {v}. Ohne Leistungsmesser basiert der COP auf der Geräteschätzung.", power_opt: "Optional. Ohne Leistungsmesser basiert der COP auf der Geräteschätzung.", buh_power: "Separater Zähler für den Heizstab (optional).",
        room: "Für Komfort und Wärmeverlust fehlt ein Raumsensor.", weather: "Keine Vorhersage. Die Prognose schreibt das heutige Wetter fort.",
        model: "Allgemeines Profil. Wähle dein Modell für die Datenblattgrenzen.", floor_area: "Fehlt. Für W/m² und Dämmklasse erforderlich (Gebäude → Profil).",
        heat_loss_days: "{a} von {b} stabilen Tagen. Der Wärmeverlust wird noch erlernt.", history: "Noch kein abgeschlossener Tag." },
      noread: "{v} liefert keinen Messwert.",
      rl: { short_run_min: "Kurze Laufzeit unter", short_off_min: "Kurze Pause unter", good_run_min: "Gute Laufzeit ab", good_off_min: "Gute Pause ab",
        good_dt_k: "Gutes ΔT ab", target_cycles: "Zieltakte pro Tag", pendulum_day: "Taktwarnung ab (Takte/Tag)", cycles_stored: "Gespeicherte Takte",
        comfort: "Komfortbereich", cop_source: "COP-Quelle", datasheet: "Datenblatt", rps_threshold: "Verdichter ein ab", rps_learned: "Erlernter Drehzahlbereich",
        phases: "Netzphasen", buh_kw: "Heizstabstufen", scheme: "Gradtagsverfahren", days: "Gespeicherte Tage", first_day: "Erster Tag",
        last_final_day: "Letzter abgeschlossener Tag", heat_loss_days: "Stabile Tage", published: "Wärmeverlust verfügbar", method: "Verfahren", room_source: "Quelle der Raumtemperatur", price_kind: "Strompreis", price_hours: "Stunden mit Preis", house_plan: "Hausplan bereit" },
      yes: "ja", no: "nein", dflt: "Standard {v}", none: "keine", save: "Speichern", saving: "Wird gespeichert…", saved: "Gespeichert. Die Integration lädt neu.",
      nochange: "Keine Änderungen.", failed: "Nicht gespeichert: {msg}", admin: "Nur Administratoren können diese Einstellungen ändern.", where: "Auch unter Einstellungen → Geräte & Dienste → Daikin Cycle ML → Konfigurieren.",
      loading: "Wird geladen…", offline: "Keine Verbindung zu Home Assistant.", noentry: "Kein passender Eintrag für Daikin Cycle ML gefunden.", err: "Nicht verfügbar: {msg}",
      doc: { guide: "Anleitung zur Karte", ml: "Takte und Qualität", entities: "Sensoren und Dienste", config: "Konfiguration", models: "Modellkompatibilität",
        faq: "Häufige Fragen", reports: "Berichte", building: "Gebäude", trouble: "Fehlerbehebung" },
      issue: "Problem melden", issue_hint: "Öffnet einen Fehlerbericht mit vorausgefüllter Karte, Versionen und Modell. Füge die folgenden Diagnosedaten hinzu.", sv: "{p} % Energie {per}", sv_per: {"month": "diesen Monat", "season": "diese Heizperiode"}, sv_title: "Gegenüber deiner Referenz bei gleichem Wetter (Karte Berichte, Registerkarte Einsparung)", so: "{p} % grün {per}", so_title: "Strom der Wärmepumpe aus deinen Solarmodulen, direkt oder über die Batterie (Karte Berichte, Registerkarte Solar)"
    },
    en: {
      setup: "Setup", back: "Back to the card", card: "Card", integration: "Integration", model: "Model", missing_n: "{n} to check",
      ctl: { native: "Controlled by DCM", native_ready: "DCM automatic mode on", native_wait: "DCM waits for confirmation", manual: "No automatic control", blueprint: "Controlled by {n} older automation(s)", external: "Changed from outside", mixed: "Older automation + changes by hand", native_blocked: "DCM automatic, blocked now" }, ctl_title: "Who controls the heat pump", sv: "{p} % energy {per}", sv_per: {"month": "this month", "season": "this season"}, sv_title: "Against your own baseline at the same weather (Reports card, Savings tab)", so: "{p} % green {per}", so_title: "The heat pump's electricity from your own solar, directly or through the battery (Reports card, Solar tab)",
      names: { daily_summary: "Daily summary", efficiency: "Efficiency", performance: "Performance", reports: "Reports", building: "Building", planner: "Planner" },
      sec: { data: "Data the card uses", rules: "Rules and numbers", settings: "Settings", docs: "Documentation", help: "Help and bug reports" },
      st: { ok: "OK", optional: "Optional", warn: "Check", missing: "Missing" },
      ck: { source: "ESPAltherma source", water: "Water temperatures", flow: "Water flow", outdoor: "Outdoor temperature", power: "Power meter",
        buh_power: "Backup heater meter", room: "Room temperature", weather: "Weather forecast", model: "Heat pump model", floor_area: "Floor area",
        heat_loss_days: "Heat-loss days", history: "Report history" },
      hint: { source: "Missing or stale: {v}", water: "Leaving or return water temperature is not in the source.",
        flow: "No flow reading: heat output and COP are estimated.", outdoor: "Set an outdoor sensor or check the unit's R1T.",
        power: "Not used: {v}. Without a meter the COP uses the unit's own estimate.", power_opt: "Optional: without a meter the COP uses the unit's own estimate.", buh_power: "A separate meter for the backup heater (optional).",
        room: "No room sensor: comfort and heat loss need one.", weather: "No forecast: forecasts repeat today's weather.",
        model: "Generic profile: pick your model for the datasheet limits.", floor_area: "Not set: W/m² and the insulation class need it (Building → Profile).",
        heat_loss_days: "{a} of {b} steady days: the heat loss is still learning.", history: "No finished day yet." },
      noread: "{v} has no reading.",
      rl: { short_run_min: "Short run below", short_off_min: "Short pause below", good_run_min: "Good run from", good_off_min: "Good pause from",
        good_dt_k: "Good ΔT from", target_cycles: "Target cycles per day", pendulum_day: "Pendulum from (cycles/day)", cycles_stored: "Cycles stored",
        comfort: "Comfort band", cop_source: "COP from", datasheet: "Datasheet", rps_threshold: "Compressor on above", rps_learned: "Learned compressor range",
        phases: "Supply phases", buh_kw: "Backup heater steps", scheme: "Degree-day scheme", days: "Days kept", first_day: "First day",
        last_final_day: "Last finished day", heat_loss_days: "Steady days", published: "Heat loss published", method: "Method", room_source: "Room temperature from",
        price_kind: "Import price", price_hours: "Hours with a price", house_plan: "House plan ready" },
      yes: "yes", no: "no", dflt: "default {v}", none: "none", save: "Save", saving: "Saving…", saved: "Saved: the integration reloads.",
      nochange: "Nothing changed.", failed: "Not saved: {msg}", admin: "Only an administrator can change these settings.", where: "Also in Settings → Devices & services → Daikin Cycle ML → Configure.",
      loading: "Loading…", offline: "Home Assistant is disconnected.", noentry: "No Daikin Cycle ML entry found for this card.", err: "Not available: {msg}",
      doc: { guide: "This card's guide", ml: "Cycles and quality", entities: "Sensors and services", config: "Configuration", models: "Model compatibility",
        faq: "FAQ", reports: "Reports", building: "Building", trouble: "Troubleshooting" },
      issue: "Report an issue", issue_hint: "Opens a bug report with the card, versions and model filled in. Attach the diagnostics below.",
    },
    nl: {
      setup: "Instellingen", back: "Terug naar de kaart", card: "Kaart", integration: "Integratie", model: "Model", missing_n: "{n} te controleren",
      ctl: { native: "Geregeld door DCM", native_ready: "DCM automatisch aan", native_wait: "DCM wacht op bevestiging", manual: "Geen automatische regeling", blueprint: "Geregeld door {n} oude automatisering(en)", external: "Van buitenaf gewijzigd", mixed: "Oude automatisering + wijzigingen met de hand", native_blocked: "DCM automatisch, nu geblokkeerd" }, ctl_title: "Wie regelt de warmtepomp", sv: "{p} % energie {per}", sv_per: {"month": "deze maand", "season": "dit seizoen"}, sv_title: "Tegen je eigen basislijn bij hetzelfde weer (Rapportenkaart, tabblad Besparing)", so: "{p} % groen {per}", so_title: "Stroom van de warmtepomp uit je eigen zonnepanelen, direct of via de batterij (Rapportenkaart, tabblad Zon)",
      names: { daily_summary: "Dagoverzicht", efficiency: "Efficiëntie", performance: "Prestaties", reports: "Rapporten", building: "Gebouw", planner: "Planner" },
      sec: { data: "Gegevens die de kaart gebruikt", rules: "Regels en cijfers", settings: "Instellingen", docs: "Documentatie", help: "Hulp en foutmeldingen" },
      st: { ok: "OK", optional: "Optioneel", warn: "Controleren", missing: "Ontbreekt" },
      ck: { source: "ESPAltherma-bron", water: "Watertemperaturen", flow: "Waterdebiet", outdoor: "Buitentemperatuur", power: "Energiemeter",
        buh_power: "Meter backup-verwarming", room: "Kamertemperatuur", weather: "Weersverwachting", model: "Warmtepompmodel", floor_area: "Vloeroppervlak",
        heat_loss_days: "Warmteverliesdagen", history: "Rapportgeschiedenis" },
      hint: { source: "Ontbreekt of verouderd: {v}", water: "Aanvoer- of retourtemperatuur zit niet in de bron.",
        flow: "Geen debiet: warmteafgifte en COP worden geschat.", outdoor: "Stel een buitensensor in of controleer R1T van de unit.",
        power: "Niet gebruikt: {v}. Zonder meter gebruikt de COP de eigen schatting van de unit.", power_opt: "Optioneel: zonder meter gebruikt de COP de eigen schatting van de unit.", buh_power: "Een aparte meter voor de backup-verwarming (optioneel).",
        room: "Geen kamersensor: comfort en warmteverlies hebben er een nodig.", weather: "Geen verwachting: voorspellingen herhalen het weer van vandaag.",
        model: "Algemeen profiel: kies je model voor de datasheetgrenzen.", floor_area: "Niet ingesteld: W/m² en de isolatieklasse hebben het nodig (Gebouw → Profiel).",
        heat_loss_days: "{a} van {b} stabiele dagen: het warmteverlies leert nog.", history: "Nog geen afgeronde dag." },
      noread: "{v} heeft geen meting.",
      rl: { short_run_min: "Korte run onder", short_off_min: "Korte pauze onder", good_run_min: "Goede run vanaf", good_off_min: "Goede pauze vanaf",
        good_dt_k: "Goede ΔT vanaf", target_cycles: "Doel cycli per dag", pendulum_day: "Pendelen vanaf (cycli/dag)", cycles_stored: "Opgeslagen cycli",
        comfort: "Comfortband", cop_source: "COP uit", datasheet: "Datasheet", rps_threshold: "Compressor aan boven", rps_learned: "Geleerd compressorbereik",
        phases: "Fasen", buh_kw: "Stappen backup-verwarming", scheme: "Graaddagenschema", days: "Bewaarde dagen", first_day: "Eerste dag",
        last_final_day: "Laatste afgeronde dag", heat_loss_days: "Stabiele dagen", published: "Warmteverlies gepubliceerd", method: "Methode", room_source: "Kamertemperatuur uit",
        price_kind: "Stroomprijs", price_hours: "Uren met een prijs", house_plan: "Huisplan klaar" },
      yes: "ja", no: "nee", dflt: "standaard {v}", none: "geen", save: "Opslaan", saving: "Opslaan…", saved: "Opgeslagen: de integratie herlaadt.",
      nochange: "Niets gewijzigd.", failed: "Niet opgeslagen: {msg}", admin: "Alleen een beheerder kan deze instellingen wijzigen.", where: "Ook in Instellingen → Apparaten en diensten → Daikin Cycle ML → Configureren.",
      loading: "Laden…", offline: "Geen verbinding met Home Assistant.", noentry: "Geen Daikin Cycle ML-installatie gevonden voor deze kaart.", err: "Niet beschikbaar: {msg}",
      doc: { guide: "Handleiding van deze kaart", ml: "Cycli en kwaliteit", entities: "Sensoren en diensten", config: "Configuratie", models: "Modelcompatibiliteit",
        faq: "FAQ", reports: "Rapporten", building: "Gebouw", trouble: "Probleemoplossing" },
      issue: "Probleem melden", issue_hint: "Opent een foutmelding met kaart, versies en model ingevuld. Voeg de diagnose hieronder toe.",
    },
    fr: {
      setup: "Réglages", back: "Retour à la carte", card: "Carte", integration: "Intégration", model: "Modèle", missing_n: "{n} à vérifier",
      ctl: { native: "Piloté par DCM", native_ready: "Mode auto DCM activé", native_wait: "DCM attend une confirmation", manual: "Aucun pilotage automatique", blueprint: "Piloté par {n} ancienne(s) automatisation(s)", external: "Modifié de l'extérieur", mixed: "Ancienne automatisation + changements manuels", native_blocked: "Auto DCM, bloqué" }, ctl_title: "Qui pilote la pompe à chaleur", sv: "{p} % d'énergie {per}", sv_per: {"month": "ce mois-ci", "season": "cette saison"}, sv_title: "Par rapport à votre propre référence à météo égale (carte Rapports, onglet Économies)", so: "{p} % vert {per}", so_title: "Électricité de la pompe à chaleur issue de vos panneaux, en direct ou via la batterie (carte Rapports, onglet Solaire)",
      names: { daily_summary: "Résumé du jour", efficiency: "Efficacité", performance: "Performances", reports: "Rapports", building: "Bâtiment", planner: "Planificateur" },
      sec: { data: "Données utilisées par la carte", rules: "Règles et chiffres", settings: "Réglages", docs: "Documentation", help: "Aide et rapports de bug" },
      st: { ok: "OK", optional: "Optionnel", warn: "À vérifier", missing: "Manquant" },
      ck: { source: "Source ESPAltherma", water: "Températures d'eau", flow: "Débit d'eau", outdoor: "Température extérieure", power: "Compteur d'énergie",
        buh_power: "Compteur de l'appoint", room: "Température intérieure", weather: "Prévisions météo", model: "Modèle de PAC", floor_area: "Surface habitable",
        heat_loss_days: "Jours de déperdition", history: "Historique des rapports" },
      hint: { source: "Manquant ou ancien : {v}", water: "La température de départ ou de retour n'est pas dans la source.",
        flow: "Pas de débit : puissance et COP sont estimés.", outdoor: "Choisissez une sonde extérieure ou vérifiez la R1T de l'unité.",
        power: "Non utilisé : {v}. Sans compteur, le COP utilise l'estimation de l'unité.", power_opt: "Optionnel : sans compteur, le COP utilise l'estimation de l'unité.", buh_power: "Un compteur séparé pour l'appoint (optionnel).",
        room: "Pas de sonde intérieure : le confort et la déperdition en ont besoin.", weather: "Pas de prévisions : elles répètent la météo du jour.",
        model: "Profil générique : choisissez votre modèle pour les limites de la fiche technique.", floor_area: "Non renseignée : W/m² et la classe d'isolation en ont besoin (Bâtiment → Profil).",
        heat_loss_days: "{a} sur {b} jours stables : la déperdition s'apprend encore.", history: "Pas encore de jour terminé." },
      noread: "{v} n'a pas de mesure.",
      rl: { short_run_min: "Cycle court sous", short_off_min: "Pause courte sous", good_run_min: "Bon cycle dès", good_off_min: "Bonne pause dès",
        good_dt_k: "Bon ΔT dès", target_cycles: "Cycles visés par jour", pendulum_day: "Pompage dès (cycles/jour)", cycles_stored: "Cycles enregistrés",
        comfort: "Plage de confort", cop_source: "COP depuis", datasheet: "Fiche technique", rps_threshold: "Compresseur en marche au-dessus de", rps_learned: "Plage compresseur apprise",
        phases: "Phases", buh_kw: "Étages de l'appoint", scheme: "Méthode des degrés-jours", days: "Jours conservés", first_day: "Premier jour",
        last_final_day: "Dernier jour terminé", heat_loss_days: "Jours stables", published: "Déperdition publiée", method: "Méthode", room_source: "Température intérieure depuis",
        price_kind: "Prix de l'électricité", price_hours: "Heures avec un prix", house_plan: "Plan de la maison prêt" },
      yes: "oui", no: "non", dflt: "par défaut {v}", none: "aucun", save: "Enregistrer", saving: "Enregistrement…", saved: "Enregistré : l'intégration se recharge.",
      nochange: "Rien n'a changé.", failed: "Non enregistré : {msg}", admin: "Seul un administrateur peut modifier ces réglages.", where: "Aussi dans Paramètres → Appareils et services → Daikin Cycle ML → Configurer.",
      loading: "Chargement…", offline: "Home Assistant est déconnecté.", noentry: "Aucune installation Daikin Cycle ML trouvée pour cette carte.", err: "Indisponible : {msg}",
      doc: { guide: "Guide de cette carte", ml: "Cycles et qualité", entities: "Capteurs et services", config: "Configuration", models: "Compatibilité des modèles",
        faq: "FAQ", reports: "Rapports", building: "Bâtiment", trouble: "Dépannage" },
      issue: "Signaler un problème", issue_hint: "Ouvre un rapport de bug avec la carte, les versions et le modèle. Joignez le diagnostic ci-dessous.",
    },
    it: {
      setup: "Impostazioni", back: "Torna alla scheda", card: "Scheda", integration: "Integrazione", model: "Modello", missing_n: "{n} da controllare",
      ctl: { native: "Controllata da DCM", native_ready: "Automatico DCM attivo", native_wait: "DCM attende conferma", manual: "Nessun controllo automatico", blueprint: "Controllata da {n} vecchia/e automazione/i", external: "Modificata dall'esterno", mixed: "Vecchia automazione + modifiche manuali", native_blocked: "Automatico DCM, bloccato" }, ctl_title: "Chi controlla la pompa di calore", sv: "{p} % di energia {per}", sv_per: {"month": "questo mese", "season": "questa stagione"}, sv_title: "Rispetto al tuo riferimento con lo stesso meteo (scheda Report, scheda Risparmio)", so: "{p} % verde {per}", so_title: "Elettricità della pompa di calore dai tuoi pannelli, diretta o tramite la batteria (scheda Report, scheda Solare)",
      names: { daily_summary: "Riepilogo giornaliero", efficiency: "Efficienza", performance: "Prestazioni", reports: "Report", building: "Edificio", planner: "Pianificatore" },
      sec: { data: "Dati usati dalla scheda", rules: "Regole e numeri", settings: "Impostazioni", docs: "Documentazione", help: "Aiuto e segnalazioni" },
      st: { ok: "OK", optional: "Facoltativo", warn: "Da controllare", missing: "Mancante" },
      ck: { source: "Sorgente ESPAltherma", water: "Temperature dell'acqua", flow: "Portata d'acqua", outdoor: "Temperatura esterna", power: "Contatore di energia",
        buh_power: "Contatore resistenza", room: "Temperatura ambiente", weather: "Previsioni meteo", model: "Modello di pompa di calore", floor_area: "Superficie",
        heat_loss_days: "Giorni di dispersione", history: "Storico report" },
      hint: { source: "Mancante o vecchio: {v}", water: "La temperatura di mandata o di ritorno non è nella sorgente.",
        flow: "Nessuna portata: potenza e COP sono stimati.", outdoor: "Imposta un sensore esterno o controlla la R1T dell'unità.",
        power: "Non usato: {v}. Senza contatore il COP usa la stima dell'unità.", power_opt: "Facoltativo: senza contatore il COP usa la stima dell'unità.", buh_power: "Un contatore separato per la resistenza (facoltativo).",
        room: "Nessun sensore ambiente: comfort e dispersione ne hanno bisogno.", weather: "Nessuna previsione: le previsioni ripetono il meteo di oggi.",
        model: "Profilo generico: scegli il tuo modello per i limiti della scheda tecnica.", floor_area: "Non impostata: W/m² e la classe di isolamento ne hanno bisogno (Edificio → Profilo).",
        heat_loss_days: "{a} di {b} giorni stabili: la dispersione sta ancora imparando.", history: "Nessun giorno concluso." },
      noread: "{v} non ha una lettura.",
      rl: { short_run_min: "Ciclo breve sotto", short_off_min: "Pausa breve sotto", good_run_min: "Buon ciclo da", good_off_min: "Buona pausa da",
        good_dt_k: "Buon ΔT da", target_cycles: "Cicli obiettivo al giorno", pendulum_day: "Pendolamento da (cicli/giorno)", cycles_stored: "Cicli salvati",
        comfort: "Fascia di comfort", cop_source: "COP da", datasheet: "Scheda tecnica", rps_threshold: "Compressore acceso sopra", rps_learned: "Intervallo compressore appreso",
        phases: "Fasi", buh_kw: "Stadi della resistenza", scheme: "Schema gradi giorno", days: "Giorni conservati", first_day: "Primo giorno",
        last_final_day: "Ultimo giorno concluso", heat_loss_days: "Giorni stabili", published: "Dispersione pubblicata", method: "Metodo", room_source: "Temperatura ambiente da",
        price_kind: "Prezzo dell'elettricità", price_hours: "Ore con un prezzo", house_plan: "Piano della casa pronto" },
      yes: "sì", no: "no", dflt: "predefinito {v}", none: "nessuno", save: "Salva", saving: "Salvataggio…", saved: "Salvato: l'integrazione si ricarica.",
      nochange: "Nessuna modifica.", failed: "Non salvato: {msg}", admin: "Solo un amministratore può modificare queste impostazioni.", where: "Anche in Impostazioni → Dispositivi e servizi → Daikin Cycle ML → Configura.",
      loading: "Caricamento…", offline: "Home Assistant non è connesso.", noentry: "Nessuna installazione di Daikin Cycle ML trovata per questa scheda.", err: "Non disponibile: {msg}",
      doc: { guide: "Guida di questa scheda", ml: "Cicli e qualità", entities: "Sensori e servizi", config: "Configurazione", models: "Compatibilità dei modelli",
        faq: "FAQ", reports: "Report", building: "Edificio", trouble: "Risoluzione dei problemi" },
      issue: "Segnala un problema", issue_hint: "Apre una segnalazione con scheda, versioni e modello compilati. Allega la diagnostica qui sotto.",
    },
  };

  /* #652 / #658: the Planner's energy inputs (merged into I18N below) */
  const ENERGY = {
    en: {
      ck: { import_price: "Import price", export_price: "Feed-in price", solar: "Solar forecast", tank: "Hot-water tank" },
      hint: { import_price: "No price found: the plan cannot pick cheap hours. Add a price in the Energy dashboard or set one below.",
        export_price: "Not found: sunny hours do not count as cheaper for hot water.",
        solar: "No solar panels in the Energy dashboard: the plan uses prices only.",
        solar_fc: "Solar production found, but no solar forecast in the Energy dashboard: the plan cannot see the sunny hours.",
        tank: "Tank size not found: {v} L assumed. Set the litres below (0 = from the model code).", off: "Switched off in Configure → Energy." },
      src: { energy_dashboard: "From the Energy dashboard: {v}", integration: "Found through the integration: {v}", user: "Set in Configure → Energy: {v}",
        model_code: "From the model code: {v} L", home_assistant: "From Home Assistant: {v}" },
      rl: { solar_hours: "Hours with a solar forecast", export_price: "Feed-in price", tank_litres: "Hot-water tank" },
      ha: { energy: "Energy dashboard settings", configure: "Configure → Energy", rescan: "Re-scan", rescanning: "Searching…" }, diag: "Checks and diagnostics", tab: "The planner's settings are in its Settings tab.", tab_btn: "Open the Settings tab",
    },
    pl: {
      ck: { import_price: "Cena zakupu prądu", export_price: "Cena sprzedaży prądu", solar: "Prognoza słoneczna", tank: "Zasobnik CWU" },
      hint: { import_price: "Nie znaleziono ceny: plan nie może wybrać tanich godzin. Dodaj cenę w panelu Energia lub ustaw ją poniżej.",
        export_price: "Nie znaleziono: słoneczne godziny nie są uznawane za tańsze dla CWU.",
        solar: "Brak paneli słonecznych w panelu Energia: plan korzysta tylko z cen.",
        solar_fc: "Znaleziono produkcję słoneczną, ale w panelu Energia nie ma prognozy: plan nie widzi słonecznych godzin.",
        tank: "Nie znaleziono wielkości zasobnika: przyjęto {v} l. Ustaw pojemność poniżej (0 = według kodu modelu).", off: "Wyłączone w Konfiguruj → Energia." },
      src: { energy_dashboard: "Z panelu Energia: {v}", integration: "Znalezione przez integrację: {v}", user: "Ustawione w Konfiguruj → Energia: {v}",
        model_code: "Z kodu modelu: {v} l", home_assistant: "Z Home Assistant: {v}" },
      rl: { solar_hours: "Godziny z prognozą słoneczną", export_price: "Cena sprzedaży prądu", tank_litres: "Zasobnik CWU" },
      ha: { energy: "Ustawienia panelu Energia", configure: "Konfiguruj → Energia", rescan: "Skanuj ponownie", rescanning: "Wyszukiwanie…" }, diag: "Kontrole i diagnostyka", tab: "Ustawienia planera są na jego karcie Ustawienia.", tab_btn: "Otwórz kartę Ustawienia",
    },
    nl: {
      ck: { import_price: "Afnameprijs", export_price: "Terugleverprijs", solar: "Zonneprognose", tank: "Warmwaterboiler" },
      hint: { import_price: "Geen prijs gevonden: het plan kan geen goedkope uren kiezen. Voeg een prijs toe in het Energiedashboard of stel er hieronder een in.",
        export_price: "Niet gevonden: zonnige uren tellen niet als goedkoper voor warm water.",
        solar: "Geen zonnepanelen in het Energiedashboard: het plan gebruikt alleen prijzen.",
        solar_fc: "Zonneproductie gevonden, maar geen zonneprognose in het Energiedashboard: het plan ziet de zonnige uren niet.",
        tank: "Boilerinhoud niet gevonden: {v} L aangenomen. Vul hieronder de liters in (0 = uit de modelcode).", off: "Uitgezet in Configureren → Energie." },
      src: { energy_dashboard: "Uit het Energiedashboard: {v}", integration: "Gevonden via de integratie: {v}", user: "Ingesteld in Configureren → Energie: {v}",
        model_code: "Uit de modelcode: {v} L", home_assistant: "Uit Home Assistant: {v}" },
      rl: { solar_hours: "Uren met zonneprognose", export_price: "Terugleverprijs", tank_litres: "Warmwaterboiler" },
      ha: { energy: "Instellingen Energiedashboard", configure: "Configureren → Energie", rescan: "Opnieuw zoeken", rescanning: "Zoeken…" }, diag: "Controle en diagnose", tab: "De instellingen van de planner staan in het tabblad Instellingen.", tab_btn: "Open het tabblad Instellingen",
    },
    fr: {
      ck: { import_price: "Prix d'achat", export_price: "Prix de réinjection", solar: "Prévision solaire", tank: "Ballon d'eau chaude" },
      hint: { import_price: "Aucun prix trouvé : le plan ne peut pas choisir les heures bon marché. Ajoutez un prix dans le tableau de bord Énergie ou indiquez-en un ci-dessous.",
        export_price: "Introuvable : les heures ensoleillées ne comptent pas comme moins chères pour l'eau chaude.",
        solar: "Pas de panneaux solaires dans le tableau de bord Énergie : le plan utilise seulement les prix.",
        solar_fc: "Production solaire trouvée, mais pas de prévision solaire dans le tableau de bord Énergie : le plan ne voit pas les heures ensoleillées.",
        tank: "Volume du ballon introuvable : {v} L supposés. Indiquez les litres ci-dessous (0 = d'après le code du modèle).", off: "Désactivé dans Configurer → Énergie." },
      src: { energy_dashboard: "Du tableau de bord Énergie : {v}", integration: "Trouvé via l'intégration : {v}", user: "Réglé dans Configurer → Énergie : {v}",
        model_code: "D'après le code du modèle : {v} L", home_assistant: "De Home Assistant : {v}" },
      rl: { solar_hours: "Heures avec prévision solaire", export_price: "Prix de réinjection", tank_litres: "Ballon d'eau chaude" },
      ha: { energy: "Réglages du tableau de bord Énergie", configure: "Configurer → Énergie", rescan: "Rechercher à nouveau", rescanning: "Recherche…" }, diag: "Vérifications et diagnostic", tab: "Les réglages du planificateur sont dans son onglet Réglages.", tab_btn: "Ouvrir l'onglet Réglages",
    },
    it: {
      ck: { import_price: "Prezzo di acquisto", export_price: "Prezzo di immissione", solar: "Previsione solare", tank: "Bollitore ACS" },
      hint: { import_price: "Nessun prezzo trovato: il piano non può scegliere le ore economiche. Aggiungi un prezzo nella dashboard Energia o impostane uno qui sotto.",
        export_price: "Non trovato: le ore di sole non contano come più economiche per l'acqua calda.",
        solar: "Nessun impianto solare nella dashboard Energia: il piano usa solo i prezzi.",
        solar_fc: "Produzione solare trovata, ma nessuna previsione solare nella dashboard Energia: il piano non vede le ore di sole.",
        tank: "Capacità del bollitore non trovata: si assumono {v} L. Indica i litri qui sotto (0 = dal codice del modello).", off: "Disattivato in Configura → Energia." },
      src: { energy_dashboard: "Dalla dashboard Energia: {v}", integration: "Trovato tramite l'integrazione: {v}", user: "Impostato in Configura → Energia: {v}",
        model_code: "Dal codice del modello: {v} L", home_assistant: "Da Home Assistant: {v}" },
      rl: { solar_hours: "Ore con previsione solare", export_price: "Prezzo di immissione", tank_litres: "Bollitore ACS" },
      ha: { energy: "Impostazioni dashboard Energia", configure: "Configura → Energia", rescan: "Cerca di nuovo", rescanning: "Ricerca…" }, diag: "Controlli e diagnostica", tab: "Le impostazioni del pianificatore sono nella sua scheda Impostazioni.", tab_btn: "Apri la scheda Impostazioni",
    },
    de: {
      ck: { import_price: "Bezugspreis", export_price: "Einspeisevergütung", solar: "Solarprognose", tank: "Warmwasserspeicher" },
      hint: { import_price: "Kein Preis gefunden: Der Plan kann keine günstigen Stunden wählen. Füge im Energie-Dashboard einen Preis hinzu oder stelle unten einen ein.",
        export_price: "Nicht gefunden: Sonnenstunden gelten für Warmwasser nicht als günstiger.",
        solar: "Keine Solaranlage im Energie-Dashboard: Der Plan nutzt nur die Preise.",
        solar_fc: "Solarertrag gefunden, aber keine Solarprognose im Energie-Dashboard: Der Plan sieht die Sonnenstunden nicht.",
        tank: "Speichergröße nicht gefunden: Es werden {v} L angenommen. Gib die Liter unten an (0 = aus dem Modellcode).", off: "Ausgeschaltet unter Konfigurieren → Energie." },
      src: { energy_dashboard: "Aus dem Energie-Dashboard: {v}", integration: "Über die Integration gefunden: {v}", user: "Eingestellt unter Konfigurieren → Energie: {v}",
        model_code: "Aus dem Modellcode: {v} L", home_assistant: "Aus Home Assistant: {v}" },
      rl: { solar_hours: "Stunden mit Solarprognose", export_price: "Einspeisevergütung", tank_litres: "Warmwasserspeicher" },
      ha: { energy: "Einstellungen des Energie-Dashboards", configure: "Konfigurieren → Energie", rescan: "Erneut suchen", rescanning: "Suche…" }, diag: "Steuerungen und Diagnose", tab: "Die Einstellungen des Planers stehen in seiner Registerkarte Einstellungen.", tab_btn: "Registerkarte Einstellungen öffnen",
    },
  };
  for (const [lang, e] of Object.entries(ENERGY)) {
    const T = I18N[lang];
    Object.assign(T.ck, e.ck); Object.assign(T.hint, e.hint); Object.assign(T.rl, e.rl);
    T.src = e.src; T.ha = e.ha; T.diag = e.diag; T.tab = e.tab; T.tab_btn = e.tab_btn;   /* #672 */
  }

  const STYLE = `
    .dsb { display: flex; align-items: center; gap: 8px; flex-wrap: wrap; padding: 8px 16px 12px; font-size: 12px; color: var(--secondary-text-color); }
    .dsb button { font: inherit; font-size: 12px; font-weight: 700; min-height: 32px; padding: 4px 12px; border-radius: 999px; cursor: pointer;
      border: 1px solid var(--divider-color, #ccc); background: var(--card-background-color, #fff); color: var(--primary-text-color); }
    .dsb button[aria-expanded="true"] { background: var(--dcm-action-background, color-mix(in srgb, var(--dcm-accent, #0097E0) 65%, #000)); border-color: var(--dcm-action-background, color-mix(in srgb, var(--dcm-accent, #0097E0) 65%, #000)); color: #fff; }
    [data-ds-screen] > :not([data-ds-header]) { display: none !important; }
    .dsb.ds-header-mode button, .ds-back button { min-height: 44px; }
    .dsb.ds-header-mode .ctl, .dsb.ds-header-mode .sv, .dsb.ds-header-mode .wn { color: var(--primary-text-color); }
    .ds-back { padding: 8px 16px 0; }
    .dsb button:focus-visible, .ds-back button:focus-visible { outline: 2px solid var(--dcm-accent, #0097E0); outline-offset: 2px; }
    .dsb .sp { flex: 1; } .dsb .wn { color: #E65100; font-weight: 700; }
    .dsb .ctl { font-weight: 600; } .dsb .ctl.watch { border-color: #FB8C00; color: #E65100; } .dsb .ctl.bad { border-color: #E53935; color: #C62828; } .dsb .sv { font-weight: 600; border-color: #43A047; color: #2E7D32; } .dsb .sv.watch { border-color: #FB8C00; color: #E65100; } .dsb .so { font-weight: 600; border-color: #F9A825; color: var(--primary-text-color); }
    .dsp { display: grid; gap: 12px; padding: 12px 14px 4px; color: var(--primary-text-color); font-size: 14px; }
    .dsh { display: flex; flex-wrap: wrap; gap: 6px; align-items: center; }
    .dsh b { font-size: 1.1em; margin-right: 6px; }
    .dsc { border-radius: 999px; padding: 2px 10px; font-size: .78em; font-weight: 700; background: var(--secondary-background-color); color: var(--secondary-text-color); }
    .dss { border: 1px solid var(--divider-color); border-radius: 12px; padding: 10px 12px; display: grid; gap: 8px; min-width: 0; }
    .dss > h5 { margin: 0; font-size: .74em; text-transform: uppercase; letter-spacing: .06em; color: var(--secondary-text-color); }
    .dsk { display: grid; grid-template-columns: auto minmax(0, 1fr) auto; gap: 4px 10px; align-items: start; font-size: .9em; }
    .dsk .i { width: 22px; height: 22px; border-radius: 50%; display: inline-flex; align-items: center; justify-content: center; font-size: 12px; font-weight: 800; color: #fff; }
    .dsk .i.ok { background: #2E7D32; } .dsk .i.optional { background: #90A4AE; } .dsk .i.warn { background: #F57C00; } .dsk .i.missing { background: #C62828; }
    .dsk .n { font-weight: 600; line-height: 22px; } .dsk .h { grid-column: 2 / 4; color: var(--secondary-text-color); font-size: .9em; margin-top: -2px; line-height: 1.35; min-width: 0; overflow-wrap: anywhere; }
    .dsk .s { font-size: .78em; font-weight: 700; line-height: 22px; color: var(--secondary-text-color); text-align: right; overflow-wrap: anywhere; }
    .dsr { display: grid; grid-template-columns: repeat(auto-fit, minmax(190px, 1fr)); gap: 4px 14px; }
    .dsr div { display: flex; justify-content: space-between; gap: 8px; border-bottom: 1px solid var(--divider-color); padding: 3px 0; font-size: .88em; }
    .dsr b { font-variant-numeric: tabular-nums; text-align: right; min-width: 0; overflow-wrap: anywhere; }
    .dsf { display: grid; grid-template-columns: repeat(2, minmax(0, 1fr)); gap: 10px 14px; }
    .dsf label { display: grid; gap: 3px; min-width: 0; align-content: start; }
    .dsf label > span { font-size: .78em; font-weight: 700; color: var(--secondary-text-color); }
    .dsf .u { display: flex; align-items: center; gap: 6px; } .dsf .u em { font-style: normal; font-size: .8em; color: var(--secondary-text-color); }
    .dsf input, .dsf select { width: 100%; box-sizing: border-box; min-width: 0; min-height: 36px; font: inherit; font-size: .9em; padding: 4px 8px; border-radius: 8px;
      border: 1px solid var(--divider-color); background: var(--card-background-color); color: var(--primary-text-color); }
    .dsf small { color: var(--secondary-text-color); font-size: .76em; line-height: 1.3; }
    .dsa { display: flex; gap: 10px; align-items: center; flex-wrap: wrap; font-size: .86em; }
    .dsa .ok { color: #43A047; } .dsa .err { color: #E53935; }
    .dsbtn { min-height: 36px; padding: 4px 16px; border-radius: 8px; border: 0; background: var(--dcm-action-background, color-mix(in srgb, var(--dcm-accent, #0097E0) 65%, #000)); color: #fff; font: inherit; font-weight: 700;
      cursor: pointer; text-decoration: none; display: inline-flex; align-items: center; }
    .dsbtn[disabled] { opacity: .5; cursor: default; }
    .dsl { display: flex; flex-wrap: wrap; gap: 6px; }
    .dsl a { font-size: .86em; font-weight: 600; color: var(--dcm-text-accent, color-mix(in srgb, var(--dcm-accent, #0097E0) 45%, var(--primary-text-color, #202020))); text-decoration: none; border: 1px solid var(--divider-color); border-radius: 999px; padding: 4px 12px; }
    .dsm { color: var(--secondary-text-color); font-size: .84em; line-height: 1.35; }
    @container (max-width: 520px) { .dsf { grid-template-columns: minmax(0, 1fr); } }
  `;
  const esc = (s) => String(s == null ? "" : s).replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
  const fill = (s, o) => String(s).replace(/\{(\w+)\}/g, (_, k) => (o[k] == null ? "" : o[k]));
  const tr = (lang) => I18N[lang] || I18N.en;
  const PRICE_KIND = { en: { entity: "price sensor", fixed: "fixed rate" }, nl: { entity: "prijssensor", fixed: "vast tarief" },
    fr: { entity: "capteur de prix", fixed: "tarif fixe" }, it: { entity: "sensore di prezzo", fixed: "tariffa fissa" },
    de: { entity: "Preissensor", fixed: "Festpreis" }, pl: { entity: "czujnik ceny", fixed: "stała cena" } };
  const ICON = { ok: "✓", optional: "○", warn: "!", missing: "✕" };
  function fmt(v, T, unit) {
    if (v === null || v === undefined || v === "") return "–";
    if (typeof v === "boolean") return v ? T.yes : T.no;
    if (Array.isArray(v)) return v.every((x) => x === null || x === undefined) ? "–" : v.map((x) => fmt(x, T, "")).join(" – ") + (unit ? " " + unit : "");
    return String(v) + (unit ? " " + unit : "");
  }
  /* the text under a check that is not OK */
  function hint(c, T) {
    const H = T.hint, v = c.value;
    if (c.status === "ok") return c.from && T.src[c.from] ? fill(T.src[c.from], { v: v == null ? "–" : v }) : "";   /* #658: where it was found */
    if (c.why === "no_forecast") return H.solar_fc;
    if (c.from === "user") return H.off;
    if (c.key === "heat_loss_days") return fill(H.heat_loss_days, { a: (v || [])[0] || 0, b: (v || [])[1] || 14 });
    if (c.key === "source") return fill(H.source, { v: Array.isArray(v) ? v.join(", ") : v });
    if (c.key === "power" && c.status === "optional") return H.power_opt;
    if (c.status === "warn" && typeof v === "string" && /^(sensor|weather)\./.test(v)) return fill(T.noread, { v });
    return fill(H[c.key] || "", { v: v == null ? "–" : v });
  }
  /* what the issue form gets prefilled with */
  function issueUrl(card, data, hass) {
    const q = new URLSearchParams({ template: "bug_report.yml", area: CARDS[card].area,
      model: (data && data.model) || "", ha_version: (hass && hass.config && hass.config.version) || "",
      extra: `Card: ${card} ${data && data.card_version ? data.card_version : ""} · integration ${(data && data.version) || "?"}` });
    return REPO + "/issues/new?" + q.toString();
  }
  function fieldHtml(f, T, admin) {
    const dis = admin ? "" : " disabled";
    let input;
    if (f.kind === "number") {
      input = `<span class="u"><input type="number" data-sf="${esc(f.key)}" min="${f.min}" max="${f.max}" step="${f.step}"`
        + ` value="${f.set ? esc(f.value) : ""}" placeholder="${esc(f.value)}"${dis}>${f.unit ? `<em>${esc(f.unit)}</em>` : ""}</span>`;
    } else if (f.kind === "select") {
      const names = f.choices || {};
      input = `<select data-sf="${esc(f.key)}"${dis}>` + f.options.map((o) => `<option value="${esc(o)}"${String(f.value) === String(o) ? " selected" : ""}>${esc(names[o] || o)}</option>`).join("") + `</select>`;
    } else {
      input = `<input type="text" list="dsl-${esc(f.domain)}" data-sf="${esc(f.key)}" value="${esc(f.value || "")}" placeholder="${esc(f.domain)}.…"${dis}>`;
    }
    const note = f.kind === "number" && f.set && f.default != null && String(f.value) !== String(f.default) ? `<small>${esc(fill(T.dflt, { v: f.default + (f.unit ? " " + f.unit : "") }))}</small>` : "";
    return `<label><span>${esc(f.label)}</span>${input}${f.help ? `<small>${esc(f.help)}</small>` : ""}${note}</label>`;
  }
  /* the panel; st = { data, error, form: { msg, err, busy } } */
  function render(card, version, lang, st, hass, inline = false) {
    const T = tr(lang), d = st.data;
    if (hass?.connected === false) return `<div class="dsp"><div class="dsm">${esc(T.offline)}</div></div>`;
    if (st.error) return `<div class="dsp"><div class="dsm">${esc(st.error)}</div></div>`;
    if (!d) return `<div class="dsp"><div class="dsm">${esc(T.loading)}</div></div>`;
    const admin = hass?.user?.is_admin === true;
    const chips = [`${T.card} ${version}`, `${T.integration} ${d.version}`, d.model ? `${T.model} ${String(d.model).toUpperCase()}` : ""].filter(Boolean)
      .map((c) => `<span class="dsc">${esc(c)}</span>`).join("");
    const checks = d.checks.map((c) => `<span class="i ${c.status}" aria-hidden="true">${ICON[c.status]}</span><span class="n">${esc(T.ck[c.key] || c.key)}</span>`
      + `<span class="s">${esc(T.st[c.status])}</span>` + (hint(c, T) ? `<span class="h">${esc(hint(c, T))}</span>` : "")).join("");
    /* a rule without a label is data for a card, not text for the user (#1881) */
    const rules = Object.entries(d.rules || {}).filter(([k]) => T.rl[k]).map(([k, v]) => {
      let val = v;
      if (k === "heat_loss_days" && Array.isArray(v)) val = `${v[0] || 0} / ${v[1]}`;
      if (k === "phases" && v) val = v + "~";
      if (k === "price_kind") val = (PRICE_KIND[lang] || PRICE_KIND.en)[v] || v;
      return `<div><span>${esc(T.rl[k] || k)}</span><b>${esc(fmt(val, T, k === "heat_loss_days" || k === "phases" ? "" : UNITS[k]))}</b></div>`;
    }).join("");
    const doms = Array.from(new Set(d.fields.filter((f) => f.kind === "entity").map((f) => f.domain)));
    const lists = doms.map((dm) => `<datalist id="dsl-${esc(dm)}">` + Object.keys((hass && hass.states) || {}).filter((e) => e.startsWith(dm + "."))
      .sort().map((e) => `<option value="${esc(e)}"></option>`).join("") + `</datalist>`).join("");
    const f = st.form || {};
    const form = `<div class="dsf">${d.fields.map((x) => fieldHtml(x, T, admin && !f.busy)).join("")}</div>${lists}`
      + `<div class="dsa">` + (admin ? `<button type="button" class="dsbtn" data-ds="save"${f.busy ? " disabled" : ""}>${esc(f.busy ? T.saving : T.save)}</button>` : "")
      + (f.msg ? `<span class="${f.err ? "err" : "ok"}" role="status">${esc(f.msg)}</span>` : "")
      + `<span class="dsm">${esc(admin ? T.where : T.admin)}</span></div>`;
    const spec = CARDS[card];
    const ha = spec.ha ? `<div class="dsl">` + spec.ha.map((k) => `<a href="${HA_PAGES[k]}" data-ds="nav">${esc(T.ha[k])} →</a>`).join("") + (admin && spec.ha.includes("energy") ? `<button type="button" class="dsbtn" data-ds="rescan"${st.scan ? " disabled" : ""}>${esc(st.scan ? T.ha.rescanning : T.ha.rescan)}</button>` : "") + `</div>` : "";   /* #658 */
    const docs = [[T.doc.guide, `dashboard/cards/${spec.dir}/README.md`]].concat(spec.docs.concat(["trouble"]).map((k) => [T.doc[k], DOCS[k]]))
      .map(([n, p]) => `<a href="${DOC + p}" target="_blank" rel="noopener noreferrer">${esc(n)}</a>`).join("");
    return `<div class="dsp">`
      + `<div class="dsh"><b>${esc(T.setup)} · ${esc(T.names[card])}</b>${chips}</div>`
      + `<section class="dss"><h5>${esc(T.sec.data)}</h5><div class="dsk">${checks}</div>${ha}</section>`
      + `<section class="dss"><h5>${esc(T.sec.rules)}</h5><div class="dsr">${rules}</div></section>`
      + (inline ? "" : `<section class="dss"><h5>${esc(T.sec.settings)}</h5>${spec.tab ? `<div class="dsa"><button type="button" class="dsbtn" data-ds="tab">${esc(T.tab_btn)}</button><span class="dsm">${esc(T.tab)}</span></div>` : form}</section>`)
      + `<section class="dss"><h5>${esc(T.sec.docs)}</h5><div class="dsl">${docs}</div></section>`
      + `<section class="dss"><h5>${esc(T.sec.help)}</h5><div class="dsa"><a class="dsbtn" data-ds="issue" href="${esc(issueUrl(card, Object.assign({ card_version: version }, d), hass))}"`
      + ` target="_blank" rel="noopener noreferrer">${esc(T.issue)}</a><span class="dsm">${esc(T.issue_hint)}</span></div></section>`
      + `</div>`;
  }
  /* #574: the control sensor of the card's heat pump (same device as the card's entities) */
  function entityOf(hass, ids, key) {
    const ents = (hass && hass.entities) || {}, states = (hass && hass.states) || {};
    const devs = new Set(Object.values(ids || {}).map((id) => id && ents[id] && ents[id].device_id).filter(Boolean));
    const mine = Object.keys(ents).filter((id) => ents[id] && ents[id].platform === DOMAIN && ents[id].translation_key === key && states[id]);
    if (devs.size === 1) return mine.find((id) => devs.has(ents[id].device_id)) || null;
    return devs.size === 0 && mine.length === 1 ? mine[0] : null;
  }
  const ctlEntity = (hass, ids) => entityOf(hass, ids, "control");
  /* who controls the heat pump: state, number of active blueprints, the worst verdict */
  /* #1557: DCM's own functions. native: it holds a change the heat pump
     confirmed; native_wait: a change without confirmation yet; native_ready:
     Act is on, but nothing is changed now; native_blocked: Act was asked for,
     but the function cannot steer now (#1822). null: none of these. */
  const N_WAIT = ["sending", "sent", "waiting_readback", "readback_timeout", "returning"], N_HELD = ["holding", "confirmed"];
  function nativeState(a) {
    const nc = a.native_control || {}, now = Object.values(nc.functions || {});
    if (now.some((s) => N_WAIT.includes(s))) return "native_wait";
    if (now.some((s) => N_HELD.includes(s))) return "native";
    return nc.mode === "act" || Object.values(nc.function_modes || {}).includes("act") ? "native_ready"
      : Object.values(nc.requested_modes || {}).includes("act") ? "native_blocked" : null;
  }
  function ctlOf(hass, ids) {
    const id = ctlEntity(hass, ids), st = id && hass.states[id];
    if (!st || !["manual", "blueprint", "external", "mixed", "native", "native_ready", "native_wait", "native_blocked"].includes(st.state)) return null;
    const a = st.attributes || {};
    const own = st.state.startsWith("native") ? st.state : st.state === "manual" ? nativeState(a) : null;   /* never over a real external or blueprint change */
    if (own) return { id, state: own, n: 0, lvl: own === "native_wait" || own === "native_blocked" ? "watch" : "" };
    if (st.state === "manual" && !Object.keys(a.blueprints || {}).length) return null;   /* no blueprint at all: nothing to tell */
    const lvl = a.verdict === "act" ? "bad" : a.verdict === "watch" || st.state === "mixed" ? "watch" : "";
    return { id, state: st.state, n: new Set(Object.values(a.controlled_entities || {})).size, lvl };
  }
  /* #639: the savings sensor of the card's heat pump; a badge only when the
     month (or else the season) is measured with medium or high confidence */
  function svOf(hass, ids) {
    const id = entityOf(hass, ids, "savings"), st = id && hass.states[id];
    if (!st || hass.connected === false || typeof st.state !== "string" || st.state === "unavailable") return null;
    const a = st.attributes || {}, per = a.periods || {};
    // The sensor's native value is monthly kWh only; an unmeasured month
    // is unknown even when the independently assessed season is measured.
    // Do not mistake retained measured-month attributes for this exception.
    const numeric = st.state.trim() && Number.isFinite(Number(st.state));
    const seasonOnly = st.state === "unknown" && per.month?.shown === false
      && typeof a.status === "string" && a.status === per.month.status && Number.isFinite(a.ts) && a.ts > 0;
    if (!numeric && !seasonOnly) return null;
    const k = (seasonOnly ? ["season"] : ["month", "season"]).find((x) => per[x] && per[x].shown && Number.isFinite(per[x].saved_pct));
    if (!k) return null;
    const g = per[k].cop_gain;
    return { id, per: k, pct: per[k].saved_pct, cop: Number.isFinite(g) && Math.abs(g) >= 0.05 ? g : null };
  }
  function svText(T, sv) {
    const n = (v, d) => Math.abs(v).toFixed(d);
    return fill(T.sv, { p: (sv.pct >= 0 ? "−" : "+") + n(sv.pct, 0), per: T.sv_per[sv.per] })
      + (sv.cop === null ? "" : " · COP " + (sv.cop >= 0 ? "+" : "−") + n(sv.cop, 1));
  }
  /* #641: the heat pump's green share this month (the solar sensor's state) */
  function soOf(hass, ids) {
    const id = entityOf(hass, ids, "solar"), v = id ? parseFloat(hass.states[id].state) : NaN;
    return isFinite(v) ? { id, pct: v, per: "month" } : null;
  }
  function barHtml(lang, version, open, st, ctl, sv, so, card, headerSettings = false) {
    const T = tr(lang), d = st.data;
    const n = d ? d.checks.filter((c) => c.status === "missing" || c.status === "warn").length : 0;
    const icon = ctl && (ctl.state === "manual" ? "✋ " : ctl.state === "external" ? "↔ " : "🤖 ");
    return `<div class="dsb${headerSettings ? " ds-header-mode" : ""}">`
      + (headerSettings ? "" : `<button type="button" data-ds="toggle" aria-expanded="${open}">${esc(open ? "← " + T.back : "⚙ " + (CARDS[card] && CARDS[card].tab ? T.diag : T.setup))}</button>`)
      + (ctl && !open ? `<button type="button" class="ctl ${ctl.lvl}" data-ds="ctl" title="${esc(T.ctl_title)}">${esc(icon + fill(T.ctl[ctl.state], { n: ctl.n }))}</button>` : "")
      + (sv && !open ? `<button type="button" class="sv${sv.pct < 0 ? " watch" : ""}" data-ds="sv" title="${esc(T.sv_title)}">${esc("📉 " + svText(T, sv))}</button>` : "")
      + (so && !open ? `<button type="button" class="so" data-ds="so" title="${esc(T.so_title)}">${esc("☀ " + fill(T.so, { p: Math.round(so.pct), per: T.sv_per[so.per] }))}</button>` : "")
      + (n && !open ? `<span class="wn">${esc(fill(T.missing_n, { n }))}</span>` : "") + `<span class="sp"></span><span>v${esc(version)}</span></div>`;
  }

  /* the changed settings: an emptied field restores the default (null) */
  function changes(fields, values) {
    const out = {};
    for (const f of fields) {
      if (!(f.key in values)) continue;
      const raw = String(values[f.key] == null ? "" : values[f.key]).trim();
      if (f.kind === "number") {
        if (raw === "") { if (f.set) out[f.key] = null; continue; }
        if (Number(raw) !== Number(f.value)) out[f.key] = Number(raw);     /* the value in use again: nothing to save */
      } else if (f.kind === "entity") {
        if (raw === "") { if (f.value) out[f.key] = null; continue; }
        if (raw !== f.value) out[f.key] = raw;
      } else if (raw !== String(f.value)) out[f.key] = raw;
    }
    return out;
  }

  const errText = (err) => (err && (err.message || (err.body && err.body.message))) || String(err);
  const ownerKey = hass => JSON.stringify([hass?.user?.id ?? null, hass?.user?.is_admin === true]);
  const permissionKey = hass => JSON.stringify([hass?.user?.id ?? null, hass?.user?.is_admin === true, hass?.connected === false]);
  const invalidRestoredDraft = {
    en: "Connection restored. Some incomplete or unavailable edits could not be restored. Review your settings before saving.",
    nl: "Verbinding hersteld. Sommige onvolledige of niet-beschikbare wijzigingen konden niet worden hersteld. Controleer je instellingen voor het opslaan.",
    fr: "Connexion rétablie. Certaines modifications incomplètes ou indisponibles n’ont pas pu être restaurées. Vérifiez vos paramètres avant d’enregistrer.",
    it: "Connessione ripristinata. Alcune modifiche incomplete o non disponibili non sono state ripristinate. Verifica le impostazioni prima di salvare.",
    de: "Verbindung wiederhergestellt. Einige unvollständige oder nicht verfügbare Änderungen konnten nicht wiederhergestellt werden. Prüfe die Einstellungen vor dem Speichern.",
    pl: "Połączenie przywrócone. Nie udało się przywrócić niektórych niepełnych lub niedostępnych zmian. Sprawdź ustawienia przed zapisaniem.",
  };
  const restoredDraft = {
    en: "Connection restored. Your changes are not saved yet.",
    nl: "Verbinding hersteld. Je wijzigingen zijn nog niet opgeslagen.",
    fr: "Connexion rétablie. Vos modifications ne sont pas encore enregistrées.",
    it: "Connessione ripristinata. Le modifiche non sono ancora salvate.",
    de: "Verbindung wiederhergestellt. Deine Änderungen sind noch nicht gespeichert.",
    pl: "Połączenie przywrócone. Zmiany nie zostały jeszcze zapisane.",
  };

  /* card: the element (card._hass); opts: { card, version, root, host, info() -> { lang, ids }, entry(hass, ids), diagBox }
     host: the ha-card; root: the card's own content, hidden while the panel is open; diagBox moves under the panel */
  function mount(el, opts) {
    const shadow = opts.host.getRootNode();
    const style = document.createElement("style");
    style.textContent = STYLE;
    shadow.insertBefore(style, shadow.firstChild);
    const panel = document.createElement("div"), bar = document.createElement("div");
    panel.hidden = true;
    opts.host.insertBefore(panel, opts.diagBox || null);
    opts.host.appendChild(bar);
    if (opts.diagBox) opts.diagBox.hidden = true;
    const st = { open: false, data: null, error: null, form: null, at: 0, entry: null };
    const pending = new Set(); // Save belongs to the entry, not to the visible form.
    let entryVersion = 0, requestVersion = 0, actor = null;
    const actorKey = () => permissionKey(el._hass);
    const draftOwner = () => ownerKey(el._hass);
    const captureDraft = () => {
      if (!st.data || pending.has(st.entry)) return null;
      const fields = new Map((st.data.fields || []).map(f => [f.key, f]));
      const draft = {};
      for (const inp of panel.querySelectorAll("[data-sf]")) {
        const f = fields.get(inp.dataset.sf);
        if (!f) continue;
        const saved = f.kind === "number" && !f.set ? "" : String(f.value ?? "");
        if (inp.validity?.badInput) {
          // A number input cannot expose its incomplete raw text. Do not silently
          // interpret it as an intentional clear when restoring the form.
          draft[f.key] = {kind: f.kind, invalid: true};
        } else if (inp.value !== saved) draft[f.key] = {kind: f.kind, value: inp.value};
      }
      return Object.keys(draft).length ? draft : null;
    };
    const ids = () => (opts.info() || {}).ids;
    const currentEntry = () => el._hass ? opts.entry(el._hass, ids()) || null : null;
    const syncEntry = () => {
      const entry = currentEntry(), key = actorKey(), owner = draftOwner();
      if (entry === st.entry && key === actor) return false;
      const sameOwner = entry && entry === st.entry && owner === st.owner
        && el._hass?.user?.id != null && el._hass.user.is_admin === true;
      const reconnectDraft = sameOwner ? st.reconnectDraft || captureDraft() : null;
      actor = key;
      entryVersion += 1;
      Object.assign(st, { entry, actor: key, owner, reconnectDraft, data: null, error: null, form: null, at: 0, scan: false, lang: null, requestLang: null, loading: false });
      panel.replaceChildren(); // Even identical field defaults must not keep the old device's draft.
      return true;
    };
    const lang = () => (opts.info() || {}).lang || "en";
    const draw = () => {
      const inline = opts.inlineSettings?.() === true;
      const visible = st.open || inline;
      const langKey = lang();
      const headerMode = opts.headerSettings === true;
      window.dcmPatchSetup(bar, barHtml(langKey, opts.version, visible, st, ctlOf(el._hass, ids()), svOf(el._hass, ids()), soOf(el._hass, ids()), opts.card, headerMode));
      panel.hidden = !visible;
      opts.root.hidden = st.open && !headerMode && !inline;
      if (headerMode) {
        opts.root.toggleAttribute("data-ds-screen", st.open && !inline);
        opts.root.querySelector("[data-card-settings]")?.setAttribute("aria-expanded", String(visible));
      }
      if (opts.diagBox) opts.diagBox.hidden = !visible;
      if (visible) {
        const back = headerMode && !inline ? `<div class="ds-back"><button type="button" class="dsbtn" data-ds="close">← ${esc(tr(langKey).back)}</button></div>` : "";
        const restored = st.reconnectDraft && st.data && !st.error && !pending.has(st.entry) && el._hass?.connected !== false;
        let restorable;
        if (restored) {
          const currentFields = new Map((st.data.fields || []).map(f => [f.key, f]));
          restorable = (key, saved) => {
            const f = currentFields.get(key);
            return f && f.kind === saved.kind && !saved.invalid
              && (f.kind !== "select" || (f.options || []).map(String).includes(saved.value));
          };
          const message = Object.entries(st.reconnectDraft).some(([k, v]) => !restorable(k, v)) ? invalidRestoredDraft : restoredDraft;
          st.form = { msg: message[langKey] || message.en };
        }
        const shown = pending.has(st.entry) ? { ...st, form: { ...st.form, busy: true } } : st;
        window.dcmPatchSetup(panel, back + render(opts.card, opts.version, langKey, shown, el._hass, inline));
        if (restored) {
          for (const inp of panel.querySelectorAll("[data-sf]")) {
            const saved = st.reconnectDraft[inp.dataset.sf];
            if (saved && restorable(inp.dataset.sf, saved)) inp.value = saved.value;
            // Keep the new server value for unrepresentable incomplete numeric input.
            // The restored-draft status explicitly tells the user to review before saving.
          }
          st.reconnectDraft = null;
        }
      }
    };
    const load = async (rescan) => {
      if (syncEntry()) draw();
      const requestLang = lang(), hass = el._hass, T = tr(requestLang), entry = st.entry;
      if (!hass || hass.connected === false || !hass.callWS) return;
      if (!entry) { st.error = T.noentry; draw(); return; }
      st.at = Date.now(); st.loading = true; st.requestLang = requestLang;
      const version = entryVersion, request = ++requestVersion;
      const isCurrent = () => version === entryVersion && request === requestVersion && entry === currentEntry() && actor === actorKey();
      try {
        const res = await hass.callWS({ type: "call_service", domain: DOMAIN, service: "get_card_setup",
          service_data: Object.assign({ card: opts.card, language: requestLang, entry_id: entry }, rescan === true ? { rescan: true } : {}), return_response: true });
        if (!isCurrent()) return;
        st.data = res && res.response && res.response.entry_id === entry ? res.response : null;
        st.lang = requestLang;
        st.error = st.data ? null : T.noentry;
      } catch (err) {
        if (!isCurrent()) return;
        st.error = fill(T.err, { msg: errText(err) });
      }
      st.loading = false; st.scan = false; draw();
    };
    const refresh = () => {
      const changed = syncEntry();
      if (changed || !st.open || opts.headerSettings) draw();
      const differentLanguage = (st.loading || st.data || st.error) && st.requestLang !== lang();
      if (el._hass && (changed || differentLanguage || (!st.loading && !st.data && !st.error && Date.now() - st.at > 60000))) load();
    };
    const save = async () => {
      if (el._hass?.connected === false || el._hass?.user?.is_admin !== true) return;
      if (syncEntry()) { draw(); load(); return; }
      const entry = st.entry, version = entryVersion;
      if (!entry || !st.data || st.error || pending.has(entry)) return;
      const isCurrent = () => version === entryVersion && entry === currentEntry() && actor === actorKey();
      const T = tr(lang()), values = {};
      for (const inp of panel.querySelectorAll("[data-sf]")) {
        // Number controls expose malformed input as an empty value, but
        // only an intentional clear should restore the saved default.
        if (inp.validity?.badInput) { inp.reportValidity?.(); return; }
        values[inp.getAttribute("data-sf")] = inp.value;
      }
      const settings = changes(st.data.fields, values);
      if (!Object.keys(settings).length) { st.form = { msg: T.nochange }; draw(); return; }
      pending.add(entry); st.form = null; draw();
      try {
        await el._hass.callWS({ type: "call_service", domain: DOMAIN, service: "set_card_settings",
          service_data: { card: opts.card, settings, entry_id: entry }, return_response: true });
        if (!isCurrent()) return;
        st.form = { msg: T.saved };
        draw();
        // Keep the whole form locked through confirmation, so a newer edit cannot
        // be accepted and then overwritten by the earlier save's readback.
        await new Promise(resolve => setTimeout(resolve, 4000));
        if (isCurrent()) await load();
      } catch (err) {
        if (!isCurrent()) return;
        st.form = { msg: fill(T.failed, { msg: errText(err) }), err: true };
      } finally {
        pending.delete(entry);
        if (st.entry === entry && entry === currentEntry()) {
          draw();
          if (!isCurrent()) load();
        }
      }
    };
    const open = () => {
      if (opts.inlineSettings || st.open) return;
      const changed = syncEntry();
      st.open = true; st.form = null; draw();
      if (!pending.has(st.entry) && (changed || !st.at || st.data || st.error)) load();
    };
    const close = () => {
      if (!st.open) return;
      st.open = false; st.form = null; draw();
      if (opts.headerSettings) opts.root.querySelector("[data-card-settings]")?.focus();
    };
    const toggle = () => st.open ? close() : open();
    const click = (ev) => {
      const path = ev.composedPath ? ev.composedPath() : [ev.target];
      const b = path.find((n) => n && n.getAttribute && n.getAttribute("data-ds"));
      const act = b && b.getAttribute("data-ds");
      if (act === "toggle") toggle();
      else if (act === "close") close();
      else if (act === "save") save(); else if (act === "tab") { st.open = false; draw(); if (opts.onSettings) opts.onSettings(); } else if (act === "rescan" && el._hass?.connected !== false && el._hass?.user?.is_admin === true) { st.scan = true; draw(); load(true); }   /* #658: search the energy inputs again */
      else if (act === "nav") {
        /* #658: a page inside Home Assistant, opened in place as HA's own links do */
        ev.preventDefault();
        window.history.pushState(null, "", b.getAttribute("href"));
        window.dispatchEvent(new CustomEvent("location-changed", { detail: { replace: false } }));
      }
      else if (act === "sv") {
        const v = svOf(el._hass, ids());
        if (v) el.dispatchEvent(new CustomEvent("hass-more-info", { bubbles: true, composed: true, detail: { entityId: v.id } }));
      }
      else if (act === "so") {        /* the reports card opens its Solar tab; the other cards the solar sensor */
        const v = soOf(el._hass, ids());
        if (opts.onSolar) opts.onSolar(); else if (v) el.dispatchEvent(new CustomEvent("hass-more-info", { bubbles: true, composed: true, detail: { entityId: v.id } }));
      }
      else if (act === "ctl") {
        /* the efficiency card opens its Control tab; the other cards the control sensor */
        const c = ctlOf(el._hass, ids());
        if (c && opts.onControl) opts.onControl();
        else if (c) el.dispatchEvent(new CustomEvent("hass-more-info", { bubbles: true, composed: true, detail: { entityId: c.id } }));
      }
    };
    bar.addEventListener("click", click);
    panel.addEventListener("click", click);
    draw();
    return { draw: refresh, state: st, load, open, close, toggle, isOpen: () => st.open || opts.inlineSettings?.() === true,
      refreshPermissions: () => { if (actor !== actorKey() || currentEntry() !== st.entry) refresh(); } };
  }

  /* the same node-by-node update as the cards' DCM-PATCH block (#488) */
  window.dcmPatchSetup = window.dcmPatchSetup || function (root, html) {
    const tpl = document.createElement("template");
    tpl.innerHTML = html;
    (function sync(live, next) {
      const a = Array.from(live.childNodes), b = Array.from(next.childNodes);
      b.forEach((y, i) => {
        const x = a[i];
        if (!x) { live.appendChild(y); return; }
        if (x.nodeType !== y.nodeType || x.nodeName !== y.nodeName) { live.replaceChild(y, x); return; }
        if (x.nodeType !== 1) { if (x.nodeValue !== y.nodeValue) x.nodeValue = y.nodeValue; return; }
        const val = (x.nodeName === "INPUT" || x.nodeName === "SELECT") && x.getAttribute("value") !== y.getAttribute("value");
        const checked = x.nodeName === "INPUT" && ["checkbox", "radio"].includes(y.type) && x.hasAttribute("checked") !== y.hasAttribute("checked");
        for (const at of Array.from(x.attributes)) if (!y.hasAttribute(at.name)) x.removeAttribute(at.name);
        for (const at of Array.from(y.attributes)) if (x.getAttribute(at.name) !== at.value) x.setAttribute(at.name, at.value);
        if (val && x.nodeName === "INPUT") x.value = y.getAttribute("value") || "";
        if (checked) x.checked = y.hasAttribute("checked");
        sync(x, y);
      });
      for (let i = a.length - 1; i >= b.length; i--) live.removeChild(a[i]);
    })(root, tpl.content);
  };

  // The card editors also work standalone, without the shared setup panel.
  const editorDE = {
    device_id: "Wärmepumpe (bei mehreren Geräten)", title: "Titel", language: "Sprache",
    default_tab: "Erste Registerkarte", tabs: "Registerkarten", window: "Angezeigte Tage",
    show_help: "Erklärungen anzeigen", range: "Zeitraum der Live-Diagramme",
    min_flow: "Mindestdurchfluss laut Installationsanleitung (l/min)",
    target_dt: "ΔT-Referenz im Diagramm (K). Leer lassen für die Bewertungsreferenz der Integration. Keine Geräteeinstellung.",
    climate_entity: "Daikin-Entität für Vorlauf oder Verschiebung (climate oder number) zur Änderung der Heizkurve",
    room_entity: "Raumsensor oder Raumthermostat (sensor oder climate)",
    primary_load: "Große Anzeige", period_type: "Zeitraum", mode: "Betriebsart", compare: "Vergleichen mit",
    pv_entity: "PV-Leistungssensor (optional)", emitters: "Heizflächen im Erdgeschoss",
    upstairs: "Heizflächen im Obergeschoss", night: "Nachthimmel", boiler: "Gaskessel (Schornstein)",
  };
  const editorOptionsDE = {
    "Auto (Home Assistant)": "Automatisch (Home Assistant)", Compressor: "Verdichter",
    "Thermal load": "Thermische Last", "Electrical load": "Elektrische Last",
    "Auto (home profile)": "Automatisch (Gebäudeprofil)", Underfloor: "Fußbodenheizung",
    Radiators: "Heizkörper", "Underfloor + radiators": "Fußbodenheizung + Heizkörper",
    "Fan coils": "Gebläsekonvektoren", "Underfloor + fan coils": "Fußbodenheizung + Gebläsekonvektoren",
    "Radiators + fan coils": "Heizkörper + Gebläsekonvektoren",
    "Underfloor + radiators + fan coils": "Fußbodenheizung + Heizkörper + Gebläsekonvektoren",
    "None (one storey)": "Keine (eingeschossig)", "Auto (after sunset)": "Automatisch (nach Sonnenuntergang)",
    Always: "Immer", Never: "Nie", "Auto (hybrid unit)": "Automatisch (Hybridgerät)", Yes: "Ja", No: "Nein",
  };
  const editorOptionsPL = {
    "Auto (Home Assistant)": "Auto (Home Assistant)",
    "Compressor": "Sprężarka",
    "Thermal load": "Obciążenie cieplne",
    "Electrical load": "Obciążenie elektryczne",
    "Auto (home profile)": "Auto (profil budynku)",
    "Underfloor": "Ogrzewanie podłogowe",
    "Radiators": "Grzejniki",
    "Underfloor + radiators": "Ogrzewanie podłogowe + grzejniki",
    "Fan coils": "Klimakonwektory",
    "Underfloor + fan coils": "Ogrzewanie podłogowe + klimakonwektory",
    "Radiators + fan coils": "Grzejniki + klimakonwektory",
    "Underfloor + radiators + fan coils": "Ogrzewanie podłogowe + grzejniki + klimakonwektory",
    "None (one storey)": "Brak (budynek parterowy)",
    "Auto (after sunset)": "Auto (po zachodzie słońca)",
    "Always": "Zawsze",
    "Never": "Nigdy",
    "Auto (hybrid unit)": "Auto (jednostka hybrydowa)",
    "Yes": "Tak",
    "No": "Nie",
  };

  const editorPL = {
    device_id: "Pompa ciepła (jeśli masz kilka)", title: "Tytuł", language: "Język",
    default_tab: "Karta początkowa", tabs: "Karty", window: "Liczba wyświetlanych dni",
    show_help: "Pokaż objaśnienia", range: "Zakres wykresów na żywo",
    min_flow: "Minimalny przepływ z instrukcji montażu (l/min)",
    target_dt: "Referencyjna ΔT na wykresie (K). Puste pole używa wartości odniesienia integracji. Nie zmienia ustawień urządzenia.",
    climate_entity: "Encja Daikin do regulacji temperatury zasilania lub przesunięcia krzywej (climate lub number)",
    room_entity: "Czujnik temperatury w pomieszczeniu lub termostat (sensor lub climate)",
    primary_load: "Główny wskaźnik", period_type: "Okres", mode: "Tryb pracy", compare: "Porównaj z",
    pv_entity: "Czujnik mocy PV (opcjonalny)", emitters: "Odbiorniki ciepła na parterze",
    upstairs: "Odbiorniki ciepła na piętrze", night: "Nocne niebo", boiler: "Kocioł gazowy (komin)",
  };
  function editorLanguage(editor) {
    const h = editor._hass;
    return String(editor._config?.language || h?.locale?.language || h?.language || "en").toLowerCase().slice(0, 2);
  }

  const editorLabel = (language, key) => (language === "pl" ? editorPL : language === "de" ? editorDE : {})[key];
  const editorOption = (language, key) => (language === "pl" ? editorOptionsPL : language === "de" ? editorOptionsDE : {})[key] || key;

  window.DcmSetup = { editorLanguage, editorLabel, editorOption, editorDE, editorOptionsDE, I18N, CARDS, DOCS, HA_PAGES, render, barHtml, changes, hint, issueUrl, mount, permissionKey, ownerKey, ctlEntity, ctlOf, nativeState, svOf, svText, soOf };
  /* cards loaded before this file mount it on their next redraw */
  window.dispatchEvent && window.dispatchEvent(new Event("dcm-setup-ready"));
})();
