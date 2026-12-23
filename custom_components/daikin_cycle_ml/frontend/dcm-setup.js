/*
 * Daikin Cycle ML — the Setup tab of every native card (#588).
 *
 * One file for the five cards: a "Setup" button under the card opens a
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
  };
  const DOCS = { ml: "docs/ML.md", entities: "docs/ENTITIES.md", config: "docs/CONFIGURATION.md", models: "docs/MODEL_COMPATIBILITY.md",
    faq: "docs/FAQ.md", reports: "docs/REPORTS.md", building: "docs/BUILDING.md", trouble: "docs/TROUBLESHOOTING.md" };
  const UNITS = { short_run_min: "min", short_off_min: "min", good_run_min: "min", good_off_min: "min", good_dt_k: "K", comfort: "°C",
    rps_threshold: "rps", rps_learned: "rps", buh_kw: "kW" };

  const I18N = {
    pl: {
      setup: "Konfiguracja", back: "Wróć do karty", card: "Karta", integration: "Integracja", model: "Model", missing_n: "Do sprawdzenia: {n}",
      ctl: { manual: "Sterowanie ręczne", blueprint: "Sterowanie przez automatyzacje ({n})", external: "Zmiany z zewnętrznego źródła", mixed: "Automatyzacja z szablonu i ręczne zmiany" }, ctl_title: "Kto steruje pompą ciepła?",
      names: { daily_summary: "Podsumowanie dnia", efficiency: "Sprawność", performance: "Wydajność", reports: "Raporty", building: "Budynek" },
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
        last_final_day: "Ostatni zakończony dzień", heat_loss_days: "Dni ze stabilną pracą", published: "Wyznaczone straty ciepła", method: "Metoda", room_source: "Źródło temperatury w pomieszczeniu" },
      yes: "tak", no: "nie", dflt: "domyślnie {v}", none: "brak", save: "Zapisz", saving: "Zapisywanie…", saved: "Zapisano. Integracja wczytuje nowe ustawienia.",
      nochange: "Brak zmian.", failed: "Nie zapisano: {msg}", admin: "Tylko administrator może zmienić te ustawienia.", where: "Te opcje są też w Ustawienia → Urządzenia i usługi → Daikin Cycle ML → Konfiguruj.",
      loading: "Wczytywanie…", noentry: "Brak wpisu integracji Daikin Cycle ML dla tej karty.", err: "Niedostępne: {msg}",
      doc: { guide: "Instrukcja karty", ml: "Cykle i jakość", entities: "Czujniki i usługi", config: "Konfiguracja", models: "Obsługiwane modele",
        faq: "FAQ", reports: "Raporty", building: "Budynek", trouble: "Rozwiązywanie problemów" },
      issue: "Zgłoś problem", issue_hint: "Otwiera formularz zgłoszenia z nazwą karty, wersjami i modelem. Dołącz dane diagnostyczne dostępne poniżej.",
    },
    de: {
      setup: "Einrichtung", back: "Zurück zur Karte", card: "Karte", integration: "Integration", model: "Modell", missing_n: "{n} zu prüfen",
      ctl: { manual: "Manuelle Steuerung", blueprint: "Steuerung durch {n} Blueprints", external: "Extern geändert", mixed: "Blueprint und manuelle Eingriffe" }, ctl_title: "Wer steuert die Wärmepumpe?",
      names: { daily_summary: "Tageszusammenfassung", efficiency: "Effizienz", performance: "Leistung", reports: "Berichte", building: "Gebäude" },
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
        last_final_day: "Letzter abgeschlossener Tag", heat_loss_days: "Stabile Tage", published: "Wärmeverlust verfügbar", method: "Verfahren", room_source: "Quelle der Raumtemperatur" },
      yes: "ja", no: "nein", dflt: "Standard {v}", none: "keine", save: "Speichern", saving: "Wird gespeichert…", saved: "Gespeichert. Die Integration lädt neu.",
      nochange: "Keine Änderungen.", failed: "Nicht gespeichert: {msg}", admin: "Nur Administratoren können diese Einstellungen ändern.", where: "Auch unter Einstellungen → Geräte & Dienste → Daikin Cycle ML → Konfigurieren.",
      loading: "Wird geladen…", noentry: "Kein passender Eintrag für Daikin Cycle ML gefunden.", err: "Nicht verfügbar: {msg}",
      doc: { guide: "Anleitung zur Karte", ml: "Takte und Qualität", entities: "Sensoren und Dienste", config: "Konfiguration", models: "Modellkompatibilität",
        faq: "Häufige Fragen", reports: "Berichte", building: "Gebäude", trouble: "Fehlerbehebung" },
      issue: "Problem melden", issue_hint: "Öffnet einen Fehlerbericht mit vorausgefüllter Karte, Versionen und Modell. Füge die folgenden Diagnosedaten hinzu.",
    },
    en: {
      setup: "Setup", back: "Back to the card", card: "Card", integration: "Integration", model: "Model", missing_n: "{n} to check",
      ctl: { manual: "Manual control", blueprint: "Controlled by {n} blueprint(s)", external: "Changed from outside", mixed: "Blueprint + changes by hand" }, ctl_title: "Who controls the heat pump",
      names: { daily_summary: "Daily summary", efficiency: "Efficiency", performance: "Performance", reports: "Reports", building: "Building" },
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
        last_final_day: "Last finished day", heat_loss_days: "Steady days", published: "Heat loss published", method: "Method", room_source: "Room temperature from" },
      yes: "yes", no: "no", dflt: "default {v}", none: "none", save: "Save", saving: "Saving…", saved: "Saved: the integration reloads.",
      nochange: "Nothing changed.", failed: "Not saved: {msg}", admin: "Only an administrator can change these settings.", where: "Also in Settings → Devices & services → Daikin Cycle ML → Configure.",
      loading: "Loading…", noentry: "No Daikin Cycle ML entry found for this card.", err: "Not available: {msg}",
      doc: { guide: "This card's guide", ml: "Cycles and quality", entities: "Sensors and services", config: "Configuration", models: "Model compatibility",
        faq: "FAQ", reports: "Reports", building: "Building", trouble: "Troubleshooting" },
      issue: "Report an issue", issue_hint: "Opens a bug report with the card, versions and model filled in. Attach the diagnostics below.",
    },
    nl: {
      setup: "Instellingen", back: "Terug naar de kaart", card: "Kaart", integration: "Integratie", model: "Model", missing_n: "{n} te controleren",
      ctl: { manual: "Handmatige regeling", blueprint: "Geregeld door {n} blueprint(s)", external: "Van buitenaf gewijzigd", mixed: "Blueprint + wijzigingen met de hand" }, ctl_title: "Wie regelt de warmtepomp",
      names: { daily_summary: "Dagoverzicht", efficiency: "Efficiëntie", performance: "Prestaties", reports: "Rapporten", building: "Gebouw" },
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
        last_final_day: "Laatste afgeronde dag", heat_loss_days: "Stabiele dagen", published: "Warmteverlies gepubliceerd", method: "Methode", room_source: "Kamertemperatuur uit" },
      yes: "ja", no: "nee", dflt: "standaard {v}", none: "geen", save: "Opslaan", saving: "Opslaan…", saved: "Opgeslagen: de integratie herlaadt.",
      nochange: "Niets gewijzigd.", failed: "Niet opgeslagen: {msg}", admin: "Alleen een beheerder kan deze instellingen wijzigen.", where: "Ook in Instellingen → Apparaten en diensten → Daikin Cycle ML → Configureren.",
      loading: "Laden…", noentry: "Geen Daikin Cycle ML-installatie gevonden voor deze kaart.", err: "Niet beschikbaar: {msg}",
      doc: { guide: "Handleiding van deze kaart", ml: "Cycli en kwaliteit", entities: "Sensoren en diensten", config: "Configuratie", models: "Modelcompatibiliteit",
        faq: "FAQ", reports: "Rapporten", building: "Gebouw", trouble: "Probleemoplossing" },
      issue: "Probleem melden", issue_hint: "Opent een foutmelding met kaart, versies en model ingevuld. Voeg de diagnose hieronder toe.",
    },
    fr: {
      setup: "Réglages", back: "Retour à la carte", card: "Carte", integration: "Intégration", model: "Modèle", missing_n: "{n} à vérifier",
      ctl: { manual: "Pilotage manuel", blueprint: "Piloté par {n} blueprint(s)", external: "Modifié de l'extérieur", mixed: "Blueprint + changements manuels" }, ctl_title: "Qui pilote la pompe à chaleur",
      names: { daily_summary: "Résumé du jour", efficiency: "Efficacité", performance: "Performances", reports: "Rapports", building: "Bâtiment" },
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
        last_final_day: "Dernier jour terminé", heat_loss_days: "Jours stables", published: "Déperdition publiée", method: "Méthode", room_source: "Température intérieure depuis" },
      yes: "oui", no: "non", dflt: "par défaut {v}", none: "aucun", save: "Enregistrer", saving: "Enregistrement…", saved: "Enregistré : l'intégration se recharge.",
      nochange: "Rien n'a changé.", failed: "Non enregistré : {msg}", admin: "Seul un administrateur peut modifier ces réglages.", where: "Aussi dans Paramètres → Appareils et services → Daikin Cycle ML → Configurer.",
      loading: "Chargement…", noentry: "Aucune installation Daikin Cycle ML trouvée pour cette carte.", err: "Indisponible : {msg}",
      doc: { guide: "Guide de cette carte", ml: "Cycles et qualité", entities: "Capteurs et services", config: "Configuration", models: "Compatibilité des modèles",
        faq: "FAQ", reports: "Rapports", building: "Bâtiment", trouble: "Dépannage" },
      issue: "Signaler un problème", issue_hint: "Ouvre un rapport de bug avec la carte, les versions et le modèle. Joignez le diagnostic ci-dessous.",
    },
    it: {
      setup: "Impostazioni", back: "Torna alla scheda", card: "Scheda", integration: "Integrazione", model: "Modello", missing_n: "{n} da controllare",
      ctl: { manual: "Controllo manuale", blueprint: "Controllata da {n} blueprint", external: "Modificata dall'esterno", mixed: "Blueprint + modifiche manuali" }, ctl_title: "Chi controlla la pompa di calore",
      names: { daily_summary: "Riepilogo giornaliero", efficiency: "Efficienza", performance: "Prestazioni", reports: "Report", building: "Edificio" },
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
        last_final_day: "Ultimo giorno concluso", heat_loss_days: "Giorni stabili", published: "Dispersione pubblicata", method: "Metodo", room_source: "Temperatura ambiente da" },
      yes: "sì", no: "no", dflt: "predefinito {v}", none: "nessuno", save: "Salva", saving: "Salvataggio…", saved: "Salvato: l'integrazione si ricarica.",
      nochange: "Nessuna modifica.", failed: "Non salvato: {msg}", admin: "Solo un amministratore può modificare queste impostazioni.", where: "Anche in Impostazioni → Dispositivi e servizi → Daikin Cycle ML → Configura.",
      loading: "Caricamento…", noentry: "Nessuna installazione di Daikin Cycle ML trovata per questa scheda.", err: "Non disponibile: {msg}",
      doc: { guide: "Guida di questa scheda", ml: "Cicli e qualità", entities: "Sensori e servizi", config: "Configurazione", models: "Compatibilità dei modelli",
        faq: "FAQ", reports: "Report", building: "Edificio", trouble: "Risoluzione dei problemi" },
      issue: "Segnala un problema", issue_hint: "Apre una segnalazione con scheda, versioni e modello compilati. Allega la diagnostica qui sotto.",
    },
  };

  const STYLE = `
    .dsb { display: flex; align-items: center; gap: 8px; flex-wrap: wrap; padding: 8px 16px 12px; font-size: 12px; color: var(--secondary-text-color); }
    .dsb button { font: inherit; font-size: 12px; font-weight: 700; min-height: 32px; padding: 4px 12px; border-radius: 999px; cursor: pointer;
      border: 1px solid var(--divider-color, #ccc); background: var(--card-background-color, #fff); color: var(--primary-text-color); }
    .dsb button[aria-expanded="true"] { background: var(--dcm-accent, #0097E0); border-color: var(--dcm-accent, #0097E0); color: #fff; }
    .dsb .sp { flex: 1; } .dsb .wn { color: #E65100; font-weight: 700; }
    .dsb .ctl { font-weight: 600; } .dsb .ctl.watch { border-color: #FB8C00; color: #E65100; } .dsb .ctl.bad { border-color: #E53935; color: #C62828; }
    .dsp { display: grid; gap: 12px; padding: 12px 14px 4px; color: var(--primary-text-color); font-size: 14px; }
    .dsh { display: flex; flex-wrap: wrap; gap: 6px; align-items: center; }
    .dsh b { font-size: 1.1em; margin-right: 6px; }
    .dsc { border-radius: 999px; padding: 2px 10px; font-size: .78em; font-weight: 700; background: var(--secondary-background-color); color: var(--secondary-text-color); }
    .dss { border: 1px solid var(--divider-color); border-radius: 12px; padding: 10px 12px; display: grid; gap: 8px; min-width: 0; }
    .dss > h5 { margin: 0; font-size: .74em; text-transform: uppercase; letter-spacing: .06em; color: var(--secondary-text-color); }
    .dsk { display: grid; grid-template-columns: auto 1fr auto; gap: 4px 10px; align-items: start; font-size: .9em; }
    .dsk .i { width: 22px; height: 22px; border-radius: 50%; display: inline-flex; align-items: center; justify-content: center; font-size: 12px; font-weight: 800; color: #fff; }
    .dsk .i.ok { background: #2E7D32; } .dsk .i.optional { background: #90A4AE; } .dsk .i.warn { background: #F57C00; } .dsk .i.missing { background: #C62828; }
    .dsk .n { font-weight: 600; line-height: 22px; } .dsk .h { grid-column: 2 / 4; color: var(--secondary-text-color); font-size: .9em; margin-top: -2px; line-height: 1.35; }
    .dsk .s { font-size: .78em; font-weight: 700; line-height: 22px; color: var(--secondary-text-color); text-align: right; overflow-wrap: anywhere; }
    .dsr { display: grid; grid-template-columns: repeat(auto-fit, minmax(190px, 1fr)); gap: 4px 14px; }
    .dsr div { display: flex; justify-content: space-between; gap: 8px; border-bottom: 1px solid var(--divider-color); padding: 3px 0; font-size: .88em; }
    .dsr b { font-variant-numeric: tabular-nums; text-align: right; }
    .dsf { display: grid; grid-template-columns: repeat(2, minmax(0, 1fr)); gap: 10px 14px; }
    .dsf label { display: grid; gap: 3px; min-width: 0; align-content: start; }
    .dsf label > span { font-size: .78em; font-weight: 700; color: var(--secondary-text-color); }
    .dsf .u { display: flex; align-items: center; gap: 6px; } .dsf .u em { font-style: normal; font-size: .8em; color: var(--secondary-text-color); }
    .dsf input, .dsf select { width: 100%; box-sizing: border-box; min-width: 0; min-height: 36px; font: inherit; font-size: .9em; padding: 4px 8px; border-radius: 8px;
      border: 1px solid var(--divider-color); background: var(--card-background-color); color: var(--primary-text-color); }
    .dsf small { color: var(--secondary-text-color); font-size: .76em; line-height: 1.3; }
    .dsa { display: flex; gap: 10px; align-items: center; flex-wrap: wrap; font-size: .86em; }
    .dsa .ok { color: #43A047; } .dsa .err { color: #E53935; }
    .dsbtn { min-height: 36px; padding: 4px 16px; border-radius: 8px; border: 0; background: var(--dcm-accent, #0097E0); color: #fff; font: inherit; font-weight: 700;
      cursor: pointer; text-decoration: none; display: inline-flex; align-items: center; }
    .dsbtn[disabled] { opacity: .5; cursor: default; }
    .dsl { display: flex; flex-wrap: wrap; gap: 6px; }
    .dsl a { font-size: .86em; font-weight: 600; color: var(--dcm-accent, #0097E0); text-decoration: none; border: 1px solid var(--divider-color); border-radius: 999px; padding: 4px 12px; }
    .dsm { color: var(--secondary-text-color); font-size: .84em; line-height: 1.35; }
    @container (max-width: 520px) { .dsf { grid-template-columns: minmax(0, 1fr); } }
  `;

  const esc = (s) => String(s == null ? "" : s).replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
  const fill = (s, o) => String(s).replace(/\{(\w+)\}/g, (_, k) => (o[k] == null ? "" : o[k]));
  const tr = (lang) => I18N[lang] || I18N.en;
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
    if (c.status === "ok") return "";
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
    const note = f.kind === "number" && f.set && String(f.value) !== String(f.default) ? `<small>${esc(fill(T.dflt, { v: f.default + (f.unit ? " " + f.unit : "") }))}</small>` : "";
    return `<label><span>${esc(f.label)}</span>${input}${f.help ? `<small>${esc(f.help)}</small>` : ""}${note}</label>`;
  }

  /* the panel; st = { data, error, form: { msg, err, busy } } */
  function render(card, version, lang, st, hass) {
    const T = tr(lang), d = st.data;
    if (st.error) return `<div class="dsp"><div class="dsm">${esc(st.error)}</div></div>`;
    if (!d) return `<div class="dsp"><div class="dsm">${esc(T.loading)}</div></div>`;
    const admin = !hass || !hass.user || hass.user.is_admin !== false;
    const chips = [`${T.card} ${version}`, `${T.integration} ${d.version}`, d.model ? `${T.model} ${String(d.model).toUpperCase()}` : ""].filter(Boolean)
      .map((c) => `<span class="dsc">${esc(c)}</span>`).join("");
    const checks = d.checks.map((c) => `<span class="i ${c.status}" aria-hidden="true">${ICON[c.status]}</span><span class="n">${esc(T.ck[c.key] || c.key)}</span>`
      + `<span class="s">${esc(T.st[c.status])}</span>` + (hint(c, T) ? `<span class="h">${esc(hint(c, T))}</span>` : "")).join("");
    const rules = Object.entries(d.rules || {}).map(([k, v]) => {
      let val = v;
      if (k === "heat_loss_days" && Array.isArray(v)) val = `${v[0] || 0} / ${v[1]}`;
      if (k === "phases" && v) val = v + "~";
      return `<div><span>${esc(T.rl[k] || k)}</span><b>${esc(fmt(val, T, k === "heat_loss_days" || k === "phases" ? "" : UNITS[k]))}</b></div>`;
    }).join("");
    const doms = Array.from(new Set(d.fields.filter((f) => f.kind === "entity").map((f) => f.domain)));
    const lists = doms.map((dm) => `<datalist id="dsl-${esc(dm)}">` + Object.keys((hass && hass.states) || {}).filter((e) => e.startsWith(dm + "."))
      .sort().map((e) => `<option value="${esc(e)}"></option>`).join("") + `</datalist>`).join("");
    const f = st.form || {};
    const form = `<div class="dsf">${d.fields.map((x) => fieldHtml(x, T, admin)).join("")}</div>${lists}`
      + `<div class="dsa">` + (admin ? `<button type="button" class="dsbtn" data-ds="save"${f.busy ? " disabled" : ""}>${esc(f.busy ? T.saving : T.save)}</button>` : "")
      + (f.msg ? `<span class="${f.err ? "err" : "ok"}" role="status">${esc(f.msg)}</span>` : "")
      + `<span class="dsm">${esc(admin ? T.where : T.admin)}</span></div>`;
    const spec = CARDS[card];
    const docs = [[T.doc.guide, `dashboard/cards/${spec.dir}/README.md`]].concat(spec.docs.concat(["trouble"]).map((k) => [T.doc[k], DOCS[k]]))
      .map(([n, p]) => `<a href="${DOC + p}" target="_blank" rel="noopener noreferrer">${esc(n)}</a>`).join("");
    return `<div class="dsp">`
      + `<div class="dsh"><b>${esc(T.setup)} · ${esc(T.names[card])}</b>${chips}</div>`
      + `<section class="dss"><h5>${esc(T.sec.data)}</h5><div class="dsk">${checks}</div></section>`
      + `<section class="dss"><h5>${esc(T.sec.rules)}</h5><div class="dsr">${rules}</div></section>`
      + `<section class="dss"><h5>${esc(T.sec.settings)}</h5>${form}</section>`
      + `<section class="dss"><h5>${esc(T.sec.docs)}</h5><div class="dsl">${docs}</div></section>`
      + `<section class="dss"><h5>${esc(T.sec.help)}</h5><div class="dsa"><a class="dsbtn" data-ds="issue" href="${esc(issueUrl(card, Object.assign({ card_version: version }, d), hass))}"`
      + ` target="_blank" rel="noopener noreferrer">${esc(T.issue)}</a><span class="dsm">${esc(T.issue_hint)}</span></div></section>`
      + `</div>`;
  }

  /* #574: the control sensor of the card's heat pump (same device as the card's entities) */
  function ctlEntity(hass, ids) {
    const ents = (hass && hass.entities) || {}, states = (hass && hass.states) || {};
    const devs = new Set(Object.values(ids || {}).map((id) => id && ents[id] && ents[id].device_id).filter(Boolean));
    const mine = Object.keys(ents).filter((id) => ents[id] && ents[id].platform === DOMAIN && ents[id].translation_key === "control" && states[id]);
    if (devs.size === 1) return mine.find((id) => devs.has(ents[id].device_id)) || null;
    return devs.size === 0 && mine.length === 1 ? mine[0] : null;
  }

  /* who controls the heat pump: state, number of active blueprints, the worst verdict */
  function ctlOf(hass, ids) {
    const id = ctlEntity(hass, ids), st = id && hass.states[id];
    if (!st || !["manual", "blueprint", "external", "mixed"].includes(st.state)) return null;
    const a = st.attributes || {};
    if (st.state === "manual" && !Object.keys(a.blueprints || {}).length) return null;   /* no blueprint at all: nothing to tell */
    const lvl = a.verdict === "act" ? "bad" : a.verdict === "watch" || st.state === "mixed" ? "watch" : "";
    return { id, state: st.state, n: new Set(Object.values(a.controlled_entities || {})).size, lvl };
  }

  function barHtml(lang, version, open, st, ctl) {
    const T = tr(lang), d = st.data;
    const n = d ? d.checks.filter((c) => c.status === "missing" || c.status === "warn").length : 0;
    const icon = ctl && (ctl.state === "manual" ? "✋ " : ctl.state === "external" ? "↔ " : "🤖 ");
    return `<div class="dsb"><button type="button" data-ds="toggle" aria-expanded="${open}">${esc(open ? "← " + T.back : "⚙ " + T.setup)}</button>`
      + (ctl && !open ? `<button type="button" class="ctl ${ctl.lvl}" data-ds="ctl" title="${esc(T.ctl_title)}">${esc(icon + fill(T.ctl[ctl.state], { n: ctl.n }))}</button>` : "")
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
    let entryVersion = 0, requestVersion = 0;
    const ids = () => (opts.info() || {}).ids;
    const currentEntry = () => el._hass ? opts.entry(el._hass, ids()) || null : null;
    const syncEntry = () => {
      const entry = currentEntry();
      if (entry === st.entry) return false;
      entryVersion += 1;
      Object.assign(st, { entry, data: null, error: null, form: null, at: 0 });
      panel.replaceChildren(); // Even identical field defaults must not keep the old device's draft.
      return true;
    };
    const lang = () => (opts.info() || {}).lang || "en";
    const draw = () => {
      window.dcmPatchSetup(bar, barHtml(lang(), opts.version, st.open, st, ctlOf(el._hass, ids())));
      panel.hidden = !st.open;
      opts.root.hidden = st.open;
      if (opts.diagBox) opts.diagBox.hidden = !st.open;
      if (st.open) window.dcmPatchSetup(panel, render(opts.card, opts.version, lang(), st, el._hass));
    };
    const load = async () => {
      if (syncEntry()) draw();
      const hass = el._hass, T = tr(lang()), entry = st.entry;
      if (!hass || !hass.callWS) return;
      if (!entry) { st.error = T.noentry; draw(); return; }
      st.at = Date.now();
      const version = entryVersion, request = ++requestVersion;
      const isCurrent = () => version === entryVersion && request === requestVersion && entry === currentEntry();
      try {
        const res = await hass.callWS({ type: "call_service", domain: DOMAIN, service: "get_card_setup",
          service_data: { card: opts.card, language: lang(), entry_id: entry }, return_response: true });
        if (!isCurrent()) return;
        st.data = res && res.response && res.response.entry_id === entry ? res.response : null;
        st.error = st.data ? null : T.noentry;
      } catch (err) {
        if (!isCurrent()) return;
        st.error = fill(T.err, { msg: errText(err) });
      }
      draw();
    };
    const refresh = () => {
      const changed = syncEntry();
      if (changed || !st.open) draw();
      if (el._hass && (changed || (!st.data && !st.error && Date.now() - st.at > 60000))) load();
    };
    const save = async () => {
      if (syncEntry()) { draw(); load(); return; }
      const entry = st.entry, version = entryVersion;
      if (!entry || !st.data || st.error || (st.form && st.form.busy)) return;
      const isCurrent = () => version === entryVersion && entry === currentEntry();
      const T = tr(lang()), values = {};
      for (const inp of panel.querySelectorAll("[data-sf]")) values[inp.getAttribute("data-sf")] = inp.value;
      const settings = changes(st.data.fields, values);
      if (!Object.keys(settings).length) { st.form = { msg: T.nochange }; draw(); return; }
      st.form = { busy: true }; draw();
      try {
        await el._hass.callWS({ type: "call_service", domain: DOMAIN, service: "set_card_settings",
          service_data: { card: opts.card, settings, entry_id: entry }, return_response: true });
        if (!isCurrent()) return;
        st.form = { msg: T.saved };
        setTimeout(() => { if (isCurrent()) load(); }, 4000);
      } catch (err) {
        if (!isCurrent()) return;
        st.form = { msg: fill(T.failed, { msg: errText(err) }), err: true };
      }
      draw();
    };
    const click = (ev) => {
      const path = ev.composedPath ? ev.composedPath() : [ev.target];
      const b = path.find((n) => n && n.getAttribute && n.getAttribute("data-ds"));
      const act = b && b.getAttribute("data-ds");
      if (act === "toggle") { syncEntry(); st.open = !st.open; st.form = null; draw(); if (st.open) load(); }
      else if (act === "save") save();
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
    return { draw: refresh, state: st, load };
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
        for (const at of Array.from(x.attributes)) if (!y.hasAttribute(at.name)) x.removeAttribute(at.name);
        for (const at of Array.from(y.attributes)) if (x.getAttribute(at.name) !== at.value) x.setAttribute(at.name, at.value);
        if (val && x.nodeName === "INPUT") x.value = y.getAttribute("value") || "";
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

  window.DcmSetup = { editorLanguage, editorLabel, editorOption, I18N, CARDS, DOCS, render, barHtml, changes, hint, issueUrl, mount, ctlEntity, ctlOf };
  /* cards loaded before this file mount it on their next redraw */
  window.dispatchEvent && window.dispatchEvent(new Event("dcm-setup-ready"));
})();
