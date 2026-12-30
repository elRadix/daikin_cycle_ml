/*
 * Daikin Cycle ML — Planner card: the Settings tab (#672 Phase 3). Part of
 * custom:daikin-planner-card (see daikin-planner-card.js).
 *
 * The planner's own settings, read from get_card_setup (labels, help, ranges
 * and the values in use come from the integration, in the card's language)
 * and saved with set_card_settings (administrators only; the integration
 * reloads). Changes stay in a draft until Save: Cancel drops the draft,
 * "Reset to defaults" only fills the draft with the defaults. A comfort
 * profile sets the two safe band fields (plan_preheat_k / plan_coast_k) and
 * shows the room band before and after. Nothing here writes to the heat
 * pump: setpoints, hot water and legionella stay read-only.
 */
(function () {
  "use strict";

  const P = (window.DaikinPlannerCardParts = window.DaikinPlannerCardParts || {});
  const DOMAIN = "daikin_cycle_ml";
  /* profile -> [pre-heat K, coast K]; the planner's band around the room target */
  const PROFILES = { comfort: [0.5, 0], balanced: [1, 0.5], savings: [2, 1] };
  const PROFILE_ORDER = ["comfort", "balanced", "savings", "custom"];
  const BAND = ["plan_preheat_k", "plan_coast_k"];
  /* after a save: read the settings back at these delays (ms) until they hold the saved values */
  const RELOAD_MS = [700, 1000, 1500, 2000, 3000, 4000, 5000];
  const GROUPS = [
    ["prices", ["energy_import_price", "energy_export_price", "price_factor", "price_adder"]],
    ["solar", ["solar_share", "battery_target_soc", "battery_target_hour", "battery_reserve_soc", "battery_charge_efficiency_pct"]],
    ["grid", ["capacity_limit_kw"]],
    ["water", ["energy_tank"]],
    ["sensors", ["indoor_temp_sensor", "outdoor_sensor_entity", "weather_entity"]],
  ];

  const I18N = {
    en: {
      eyebrow: "Installation and diagnostics", title: "Settings", sources: "Energy sources", sources_edit: "Source settings", water_storage: "Hot water and storage", advanced: "Advanced settings and diagnostics", weather: "Weather source", source_auto: "Automatic selection", source_detected: "Detected, not configured", forecast_available: "Forecast available",
      intro: "What the planner may assume when it plans your day. Saved in the integration (Configure → Energy); nothing here switches the heat pump.",
      g: { band: "Comfort or savings", prices: "Electricity price", solar: "Solar and battery", grid: "Grid peak", water: "Hot water", sensors: "Sensors" },
      prof: { comfort: ["Maximum comfort", "The room stays close to the target: a little pre-heat, no coasting."],
        balanced: ["Balanced", "The default: pre-heat up to 1 K, coast down to 0.5 K."],
        savings: ["Maximum savings", "Moves the most heat to cheap hours; the room varies more."],
        custom: ["Custom", "Your own limits in the two fields below."] },
      band: "Room band: {lo} – {hi}", band_k: "−{lo} K … +{hi} K around the room target", now: "Now", after: "After saving", target: "target {t}",
      grid_note: "Information only: the planner points out hours that would raise your monthly peak. It never limits the heat pump.",
      water_ro: "Read-only here: the hot-water setpoint, the reheat advice and the legionella cycle stay with the heat pump and Smart hot water.",
      auto: "found automatically", dflt: "default {v}", dirty: "Unsaved changes", save: "Save", saving: "Saving…", cancel: "Cancel", reset: "Reset to defaults",
      reset_note: "Reset fills the form with the defaults; nothing is saved until you press Save.",
      saved: "Saved: the integration reloads and the plan is rebuilt.", nochange: "Nothing changed.", failed: "Not saved: {msg}. Your changes are kept.",
      admin: "Only an administrator can change these settings; you see the values in use.", loading: "Loading…",
      noentry: "No Daikin Cycle ML entry found for this card.", err: "Not available: {msg}", retry: "Try again", e: { num: "Enter a number.", range: "Between {min} and {max}.", step: "In steps of {step}.", entity: "A {d}.… entity id.", unknown: "{v} is not in Home Assistant.", choice: "Pick one of the options." },
      fix: "Not saved: correct the marked fields first.", reloading: "Saved; waiting for the integration to reload…", unconfirmed: "Saved, but the reloaded values could not be read yet. Open this tab again in a minute to check.",
      more: "Review checks, documentation and download diagnostics at the end of this tab.",
    },
    pl: {
      eyebrow: "Instalacja i diagnostyka", title: "Ustawienia", sources: "Źródła energii", sources_edit: "Ustawienia źródeł", water_storage: "Ciepła woda i magazynowanie", advanced: "Ustawienia zaawansowane i diagnostyka", weather: "Źródło pogody", source_auto: "Wybór automatyczny", source_detected: "Wykryto, nie skonfigurowano", forecast_available: "Prognoza dostępna",
      intro: "Co planer może przyjąć, planując Twój dzień. Zapisywane w integracji (Konfiguruj → Energia); nic tutaj nie przełącza pompy ciepła.",
      g: { band: "Komfort lub oszczędność", prices: "Cena prądu", solar: "Słońce i bateria", grid: "Szczyt poboru z sieci", water: "Ciepła woda", sensors: "Czujniki" },
      prof: { comfort: ["Maksymalny komfort", "Temperatura pozostaje blisko zadanej: niewielkie grzanie na zapas, bez obniżania."],
        balanced: ["Zrównoważone", "Domyślnie: grzanie na zapas do 1 K, spadek do 0,5 K."],
        savings: ["Maksymalna oszczędność", "Przenosi najwięcej ciepła na tanie godziny; temperatura bardziej się zmienia."],
        custom: ["Własne", "Twoje granice w dwóch polach poniżej."] },
      band: "Zakres w pomieszczeniu: {lo} – {hi}", band_k: "−{lo} K … +{hi} K wokół temperatury zadanej", now: "Teraz", after: "Po zapisaniu", target: "cel {t}",
      grid_note: "Tylko informacja: planer wskazuje godziny, które podniosłyby miesięczny szczyt poboru. Nigdy nie ogranicza pompy ciepła.",
      water_ro: "Tutaj tylko do odczytu: temperatura zadana CWU, zalecenia dogrzewania i cykl antylegionellowy pozostają po stronie pompy ciepła i funkcji Inteligentna CWU.",
      auto: "znaleziono automatycznie", dflt: "domyślnie {v}", dirty: "Niezapisane zmiany", save: "Zapisz", saving: "Zapisywanie…", cancel: "Anuluj", reset: "Przywróć domyślne",
      reset_note: "Pola zostaną wypełnione wartościami domyślnymi; nic nie zapisze się, dopóki nie naciśniesz Zapisz.",
      saved: "Zapisano: integracja wczytuje się ponownie, a plan jest tworzony od nowa.", nochange: "Nic nie zmieniono.", failed: "Nie zapisano: {msg}. Twoje zmiany zostały zachowane.",
      admin: "Te ustawienia może zmienić tylko administrator; widzisz używane wartości.", loading: "Wczytywanie…",
      noentry: "Nie znaleziono wpisu Daikin Cycle ML dla tej karty.", err: "Niedostępne: {msg}", retry: "Spróbuj ponownie", e: { num: "Wpisz liczbę.", range: "Od {min} do {max}.", step: "Co {step}.", entity: "Identyfikator encji {d}.…", unknown: "{v} nie istnieje w Home Assistant.", choice: "Wybierz jedną z opcji." },
      fix: "Nie zapisano: najpierw popraw zaznaczone pola.", reloading: "Zapisano; oczekiwanie na ponowne wczytanie integracji…", unconfirmed: "Zapisano, ale nie udało się jeszcze odczytać nowych wartości. Otwórz tę kartę ponownie za minutę, aby je sprawdzić.",
      more: "Sprawdzenia, dokumentację i pobieranie diagnostyki znajdziesz na końcu tej karty.",
    },
    nl: {
      eyebrow: "Installatie en diagnose", title: "Instellingen", sources: "Energiebronnen", sources_edit: "Broninstellingen", water_storage: "Warm water en opslag", advanced: "Geavanceerde instellingen en diagnose", weather: "Weerbron", source_auto: "Automatische selectie", source_detected: "Gedetecteerd, niet ingesteld", forecast_available: "Voorspelling beschikbaar",
      intro: "Wat de planner mag aannemen bij het plannen van je dag. Opgeslagen in de integratie (Configureren → Energie); hier wordt niets aan de warmtepomp geschakeld.",
      g: { band: "Comfort of besparing", prices: "Stroomprijs", solar: "Zon en batterij", grid: "Netpiek", water: "Warm water", sensors: "Sensoren" },
      prof: { comfort: ["Maximaal comfort", "De kamer blijft dicht bij het doel: weinig voorstoken, niet uitrollen."],
        balanced: ["Gebalanceerd", "De standaard: voorstoken tot 1 K, uitrollen tot 0,5 K."],
        savings: ["Maximale besparing", "Verschuift de meeste warmte naar goedkope uren; de kamer schommelt meer."],
        custom: ["Eigen", "Je eigen grenzen in de twee velden hieronder."] },
      band: "Kamerband: {lo} – {hi}", band_k: "−{lo} K … +{hi} K rond het kamerdoel", now: "Nu", after: "Na opslaan", target: "doel {t}",
      grid_note: "Alleen informatie: de planner wijst uren aan die je maandpiek zouden verhogen. De warmtepomp wordt nooit begrensd.",
      water_ro: "Hier alleen te lezen: het warmwater-setpoint, het opwarmadvies en de legionellacyclus blijven bij de warmtepomp en Slim warm water.",
      auto: "automatisch gevonden", dflt: "standaard {v}", dirty: "Niet opgeslagen wijzigingen", save: "Opslaan", saving: "Opslaan…", cancel: "Annuleren", reset: "Standaardwaarden",
      reset_note: "Standaardwaarden vult het formulier met de standaarden; er wordt pas iets opgeslagen als je op Opslaan drukt.",
      saved: "Opgeslagen: de integratie herlaadt en het plan wordt opnieuw opgebouwd.", nochange: "Niets gewijzigd.", failed: "Niet opgeslagen: {msg}. Je wijzigingen blijven staan.",
      admin: "Alleen een beheerder kan deze instellingen wijzigen; je ziet de waarden die in gebruik zijn.", loading: "Laden…",
      noentry: "Geen Daikin Cycle ML-installatie gevonden voor deze kaart.", err: "Niet beschikbaar: {msg}", retry: "Opnieuw", e: { num: "Vul een getal in.", range: "Tussen {min} en {max}.", step: "In stappen van {step}.", entity: "Een {d}.…-entiteit.", unknown: "{v} bestaat niet in Home Assistant.", choice: "Kies een van de opties." },
      fix: "Niet opgeslagen: verbeter eerst de gemarkeerde velden.", reloading: "Opgeslagen; wachten tot de integratie herladen is…", unconfirmed: "Opgeslagen, maar de herladen waarden zijn nog niet gelezen. Open dit tabblad over een minuut opnieuw om te controleren.",
      more: "Controles, documentatie en diagnose downloaden staan onderaan dit tabblad.",
    },
    fr: {
      eyebrow: "Installation et diagnostic", title: "Réglages", sources: "Sources d’énergie", sources_edit: "Réglages des sources", water_storage: "Eau chaude et stockage", advanced: "Réglages avancés et diagnostic", weather: "Source météo", source_auto: "Sélection automatique", source_detected: "Détectée, non configurée", forecast_available: "Prévision disponible",
      intro: "Ce que le planificateur peut supposer pour planifier votre journée. Enregistré dans l'intégration (Configurer → Énergie) ; rien ici ne pilote la pompe à chaleur.",
      g: { band: "Confort ou économies", prices: "Prix de l'électricité", solar: "Soleil et batterie", grid: "Pointe réseau", water: "Eau chaude", sensors: "Capteurs" },
      prof: { comfort: ["Confort maximal", "La pièce reste proche de la consigne : un peu de préchauffe, pas de roue libre."],
        balanced: ["Équilibré", "Par défaut : préchauffe jusqu'à 1 K, roue libre jusqu'à 0,5 K."],
        savings: ["Économies maximales", "Déplace le plus de chaleur vers les heures bon marché ; la pièce varie davantage."],
        custom: ["Personnalisé", "Vos propres limites dans les deux champs ci-dessous."] },
      band: "Plage de la pièce : {lo} – {hi}", band_k: "−{lo} K … +{hi} K autour de la consigne", now: "Actuel", after: "Après enregistrement", target: "consigne {t}",
      grid_note: "Information seulement : le planificateur signale les heures qui augmenteraient votre pointe mensuelle. Il ne limite jamais la pompe à chaleur.",
      water_ro: "En lecture seule ici : la consigne d'eau chaude, le conseil de réchauffe et le cycle anti-légionelle restent à la pompe à chaleur et à Eau chaude intelligente.",
      auto: "trouvé automatiquement", dflt: "par défaut {v}", dirty: "Modifications non enregistrées", save: "Enregistrer", saving: "Enregistrement…", cancel: "Annuler", reset: "Valeurs par défaut",
      reset_note: "Les valeurs par défaut remplissent le formulaire ; rien n'est enregistré avant Enregistrer.",
      saved: "Enregistré : l'intégration se recharge et le plan est recalculé.", nochange: "Rien n'a changé.", failed: "Non enregistré : {msg}. Vos modifications sont conservées.",
      admin: "Seul un administrateur peut modifier ces réglages ; vous voyez les valeurs utilisées.", loading: "Chargement…",
      noentry: "Aucune installation Daikin Cycle ML trouvée pour cette carte.", err: "Indisponible : {msg}", retry: "Réessayer", e: { num: "Saisissez un nombre.", range: "Entre {min} et {max}.", step: "Par pas de {step}.", entity: "Une entité {d}.…", unknown: "{v} n'existe pas dans Home Assistant.", choice: "Choisissez une des options." },
      fix: "Non enregistré : corrigez d'abord les champs signalés.", reloading: "Enregistré ; en attente du rechargement de l'intégration…", unconfirmed: "Enregistré, mais les valeurs rechargées ne sont pas encore lisibles. Rouvrez cet onglet dans une minute pour vérifier.",
      more: "Les vérifications, la documentation et le téléchargement du diagnostic se trouvent en bas de cet onglet.",
    },
    it: {
      eyebrow: "Installazione e diagnostica", title: "Impostazioni", sources: "Fonti di energia", sources_edit: "Impostazioni delle fonti", water_storage: "Acqua calda e accumulo", advanced: "Impostazioni avanzate e diagnostica", weather: "Fonte meteo", source_auto: "Selezione automatica", source_detected: "Rilevata, non configurata", forecast_available: "Previsione disponibile",
      intro: "Cosa può supporre il pianificatore quando pianifica la giornata. Salvato nell'integrazione (Configura → Energia); qui nulla comanda la pompa di calore.",
      g: { band: "Comfort o risparmio", prices: "Prezzo dell'elettricità", solar: "Sole e batteria", grid: "Picco di rete", water: "Acqua calda", sensors: "Sensori" },
      prof: { comfort: ["Massimo comfort", "La stanza resta vicina all'obiettivo: poco preriscaldamento, niente inerzia."],
        balanced: ["Bilanciato", "Il predefinito: preriscalda fino a 1 K, inerzia fino a 0,5 K."],
        savings: ["Massimo risparmio", "Sposta più calore nelle ore economiche; la stanza varia di più."],
        custom: ["Personalizzato", "I tuoi limiti nei due campi qui sotto."] },
      band: "Fascia della stanza: {lo} – {hi}", band_k: "−{lo} K … +{hi} K intorno all'obiettivo", now: "Ora", after: "Dopo il salvataggio", target: "obiettivo {t}",
      grid_note: "Solo informazione: il pianificatore indica le ore che alzerebbero il picco mensile. Non limita mai la pompa di calore.",
      water_ro: "Qui in sola lettura: il setpoint dell'acqua calda, il consiglio di riscaldo e il ciclo antilegionella restano alla pompa di calore e ad Acqua calda intelligente.",
      auto: "trovato automaticamente", dflt: "predefinito {v}", dirty: "Modifiche non salvate", save: "Salva", saving: "Salvataggio…", cancel: "Annulla", reset: "Valori predefiniti",
      reset_note: "I valori predefiniti riempiono il modulo; nulla è salvato finché non premi Salva.",
      saved: "Salvato: l'integrazione si ricarica e il piano viene ricostruito.", nochange: "Nulla è cambiato.", failed: "Non salvato: {msg}. Le modifiche restano.",
      admin: "Solo un amministratore può modificare queste impostazioni; vedi i valori in uso.", loading: "Caricamento…",
      noentry: "Nessuna installazione di Daikin Cycle ML trovata per questa scheda.", err: "Non disponibile: {msg}", retry: "Riprova", e: { num: "Inserisci un numero.", range: "Tra {min} e {max}.", step: "A passi di {step}.", entity: "Un'entità {d}.…", unknown: "{v} non esiste in Home Assistant.", choice: "Scegli una delle opzioni." },
      fix: "Non salvato: correggi prima i campi segnalati.", reloading: "Salvato; in attesa che l'integrazione si ricarichi…", unconfirmed: "Salvato, ma i valori ricaricati non sono ancora leggibili. Riapri questa scheda tra un minuto per controllare.",
      more: "Controlli, documentazione e download della diagnostica sono in fondo a questa scheda.",
    },
    de: {
      eyebrow: "Installation und Diagnose", title: "Einstellungen", sources: "Energiequellen", sources_edit: "Einstellungen der Quellen", water_storage: "Warmwasser und Speicher", advanced: "Erweiterte Einstellungen und Diagnose", weather: "Wetterquelle", source_auto: "Automatische Auswahl", source_detected: "Erkannt, nicht eingerichtet", forecast_available: "Vorhersage verfügbar",
      intro: "Was der Planer bei der Tagesplanung annehmen darf. Gespeichert in der Integration (Konfigurieren → Energie); hier steuert nichts die Wärmepumpe.",
      g: { band: "Komfort oder Sparen", prices: "Strompreis", solar: "Sonne und Batterie", grid: "Netzspitze", water: "Warmwasser", sensors: "Sensoren" },
      prof: { comfort: ["Maximaler Komfort", "Der Raum bleibt nah am Ziel: wenig Vorheizen, kein Ausnutzen der Trägheit."],
        balanced: ["Ausgewogen", "Standard: Vorheizen bis 1 K, Trägheit bis 0,5 K."],
        savings: ["Maximales Sparen", "Verlagert mehr Wärme in günstige Stunden; der Raum schwankt stärker."],
        custom: ["Benutzerdefiniert", "Deine Grenzen in den beiden Feldern unten."] },
      band: "Raumbereich: {lo} – {hi}", band_k: "−{lo} K … +{hi} K um das Ziel", now: "Jetzt", after: "Nach dem Speichern", target: "Ziel {t}",
      grid_note: "Nur zur Information: Der Planer zeigt die Stunden, die die Monatsspitze erhöhen würden. Er begrenzt die Wärmepumpe nie.",
      water_ro: "Hier nur lesbar: Warmwasser-Sollwert, Aufheizempfehlung und Legionellenschutz bleiben bei der Wärmepumpe und Intelligentes Warmwasser.",
      auto: "automatisch gefunden", dflt: "Standard {v}", dirty: "Nicht gespeicherte Änderungen", save: "Speichern", saving: "Speichern…", cancel: "Abbrechen", reset: "Standardwerte",
      reset_note: "Die Standardwerte füllen das Formular; gespeichert wird erst mit Speichern.",
      saved: "Gespeichert: Die Integration wird neu geladen und der Plan neu erstellt.", nochange: "Nichts geändert.", failed: "Nicht gespeichert: {msg}. Die Änderungen bleiben erhalten.",
      admin: "Nur ein Administrator kann diese Einstellungen ändern; du siehst die verwendeten Werte.", loading: "Laden…",
      noentry: "Keine Installation von Daikin Cycle ML für diese Karte gefunden.", err: "Nicht verfügbar: {msg}", retry: "Erneut versuchen", e: { num: "Gib eine Zahl ein.", range: "Zwischen {min} und {max}.", step: "In Schritten von {step}.", entity: "Eine Entität {d}.…", unknown: "{v} existiert in Home Assistant nicht.", choice: "Wähle eine der Optionen." },
      fix: "Nicht gespeichert: Korrigiere zuerst die markierten Felder.", reloading: "Gespeichert; warte auf das Neuladen der Integration…", unconfirmed: "Gespeichert, aber die neu geladenen Werte sind noch nicht lesbar. Öffne diese Registerkarte in einer Minute erneut, um zu prüfen.",
      more: "Prüfungen, Dokumentation und Download der Diagnose stehen unten auf dieser Registerkarte.",
    },
  };

  /* #1584: messages about what the functions do */
  const NOTIFY = ["native_notifications_enabled", "native_notify_target", "native_notify_modes", "notification_language", "quiet_hours_enabled", "standing_loss_alerts_enabled"];
  const NOTIFY_WORDS = {
    en: { h: "Messages", note: "You get one message when a function changes something and the heat pump confirms it, and one when that fails. The Logbook tab keeps every action, also with messages off. To approve from Telegram or your phone, link your account in Configure → Notifications.",
      test: "Send a test message", sent: "Test message sent to {t}.", fail: "Test message not delivered to {t}. Check the destination.", body: "Daikin Cycle ML: this is a test message. Messages about your heat pump arrive here.", unsaved: "Save first, then send a test message.",
      f: [["Messages about the functions", "For example: heating switched off, hot-water schedule moved."], ["Send to", "A Telegram bot or phone, for example notify.telegram_bot."], ["Which messages", ""], ["Language of the messages", ""], ["No messages at night", "Advice and planning wait. Actions always come through."], ["Repeated cylinder cooling alerts", "Optional health alert after repeated qualified faster cooling. Uses Configure > Notifications > Delivery (general alerts, not the native message target) and quiet hours; no settings changed."]],
      m: ["Advice", "Ask", "Automatic actions", "Off and stopped", "Planning"] },
    pl: { h: "Powiadomienia", note: "Otrzymasz jedno powiadomienie, gdy funkcja coś zmieni i pompa ciepła to potwierdzi, oraz jedno, gdy się to nie uda. Karta Dziennik zapisuje każde działanie, także przy wyłączonych powiadomieniach. Aby zatwierdzać z Telegrama lub telefonu, połącz konto w Konfiguruj → Powiadomienia.",
      test: "Wyślij powiadomienie testowe", sent: "Wysłano powiadomienie testowe do {t}.", fail: "Nie dostarczono powiadomienia testowego do {t}. Sprawdź odbiorcę.", body: "Daikin Cycle ML: to jest powiadomienie testowe. Tutaj będą przychodzić informacje o Twojej pompie ciepła.", unsaved: "Najpierw zapisz, a potem wyślij powiadomienie testowe.",
      f: [["Powiadomienia o funkcjach", "Na przykład: wyłączono ogrzewanie, przesunięto harmonogram CWU."], ["Wyślij do", "Bot Telegram lub telefon, na przykład notify.telegram_bot."], ["Które powiadomienia", ""], ["Język powiadomień", ""], ["Bez powiadomień w nocy", "Zalecenia i planowanie czekają. Działania są zawsze zgłaszane."], ["Alarmy szybszego stygnięcia zasobnika", "Opcjonalne ostrzeżenie po powtarzającym się szybszym stygnięciu potwierdzonym danymi. Używa Konfiguruj > Powiadomienia > Dostarczanie (ogólne alerty, nie odbiorca wiadomości regulacji) i godzin ciszy; nie zmienia ustawień."]],
      m: ["Zalecenie", "Pytaj", "Działania automatyczne", "Wyłączone i zatrzymane", "Planowanie"] },
    nl: { h: "Meldingen", note: "Je krijgt één melding als een regeling iets wijzigt en de warmtepomp dat bevestigt, en één als dat mislukt. Het tabblad Logboek bewaart elke actie, ook als meldingen uitstaan. Wil je vanuit Telegram of je telefoon goedkeuren? Koppel dan je account via Configureren → Meldingen.",
      test: "Stuur een testmelding", sent: "Testmelding verstuurd naar {t}.", fail: "Testmelding niet bezorgd bij {t}. Controleer de bestemming.", body: "Daikin Cycle ML: dit is een testmelding. Meldingen over je warmtepomp komen hier binnen.", unsaved: "Sla eerst op en stuur dan een testmelding.",
      f: [["Meldingen over de regelingen", "Bijvoorbeeld: verwarming uitgeschakeld, warmwaterschema verplaatst."], ["Versturen naar", "Een Telegram-bot of telefoon, bijvoorbeeld notify.telegram_bot."], ["Welke meldingen", ""], ["Taal van de meldingen", ""], ["’s Nachts geen meldingen", "Advies en planning wachten. Acties komen altijd door."], ["Meldingen snellere afkoeling warmwatervat", "Optionele gezondheidsmelding na herhaaldelijk aangetoonde snellere afkoeling. Gebruikt Configureren > Meldingen > Bezorging (algemene waarschuwingen, niet de bestemming van regelmeldingen) en stille uren; past geen instellingen aan."]],
      m: ["Advies", "Vragen", "Automatische acties", "Uit en gestopt", "Planning"] },
    fr: { h: "Notifications", note: "Vous recevez un message quand une fonction change un réglage et que la pompe à chaleur le confirme, et un autre en cas d’échec. L’onglet Journal garde chaque action, même sans notifications. Pour approuver depuis Telegram ou votre téléphone, liez votre compte dans Configurer → Notifications.",
      test: "Envoyer un message de test", sent: "Message de test envoyé à {t}.", fail: "Message de test non remis à {t}. Vérifiez la destination.", body: "Daikin Cycle ML : ceci est un message de test. Les messages sur votre pompe à chaleur arrivent ici.", unsaved: "Enregistrez d’abord, puis envoyez un message de test.",
      f: [["Messages sur les fonctions", "Par exemple : chauffage arrêté, programme d’eau chaude déplacé."], ["Envoyer à", "Un bot Telegram ou un téléphone, par exemple notify.telegram_bot."], ["Quels messages", ""], ["Langue des messages", ""], ["Pas de messages la nuit", "Conseils et planning attendent. Les actions passent toujours."], ["Alertes de refroidissement du ballon", "Alerte facultative après des refroidissements répétés plus rapides et étayés. Utilise Configurer > Notifications > Diffusion (alertes générales, pas la destination des messages de régulation) et les heures silencieuses ; aucun réglage modifié."]],
      m: ["Conseil", "Demander", "Actions automatiques", "Arrêt", "Planification"] },
    it: { h: "Notifiche", note: "Ricevi un messaggio quando una funzione cambia qualcosa e la pompa di calore lo conferma, e uno se non riesce. La scheda Registro conserva ogni azione, anche con le notifiche spente. Per approvare da Telegram o dal telefono, collega il tuo account in Configura → Notifiche.",
      test: "Invia un messaggio di prova", sent: "Messaggio di prova inviato a {t}.", fail: "Messaggio di prova non consegnato a {t}. Controlla la destinazione.", body: "Daikin Cycle ML: questo è un messaggio di prova. I messaggi sulla pompa di calore arrivano qui.", unsaved: "Prima salva, poi invia un messaggio di prova.",
      f: [["Messaggi sulle funzioni", "Per esempio: riscaldamento spento, programma acqua calda spostato."], ["Invia a", "Un bot Telegram o un telefono, per esempio notify.telegram_bot."], ["Quali messaggi", ""], ["Lingua dei messaggi", ""], ["Nessun messaggio di notte", "Consigli e piano aspettano. Le azioni arrivano sempre."], ["Avvisi di raffreddamento del serbatoio", "Avviso facoltativo dopo ripetuti raffreddamenti più rapidi con dati validi. Usa Configura > Notifiche > Consegna (avvisi generali, non il destinatario dei messaggi di regolazione) e le fasce silenziose; non modifica impostazioni."]],
      m: ["Consiglio", "Chiedi", "Azioni automatiche", "Spento e fermato", "Pianificazione"] },
    de: { h: "Benachrichtigungen", note: "Du bekommst eine Nachricht, wenn eine Funktion etwas ändert und die Wärmepumpe das bestätigt, und eine, wenn es nicht klappt. Der Tab Logbuch behält jede Aktion, auch ohne Benachrichtigungen. Für Freigaben per Telegram oder Handy verknüpfst du dein Konto unter Konfigurieren → Benachrichtigungen.",
      test: "Testnachricht senden", sent: "Testnachricht an {t} gesendet.", fail: "Testnachricht an {t} nicht zugestellt. Prüfe das Ziel.", body: "Daikin Cycle ML: Das ist eine Testnachricht. Meldungen zu deiner Wärmepumpe kommen hier an.", unsaved: "Erst speichern, dann eine Testnachricht senden.",
      f: [["Nachrichten zu den Funktionen", "Zum Beispiel: Heizung ausgeschaltet, Warmwasser-Zeitplan verschoben."], ["Senden an", "Ein Telegram-Bot oder Handy, zum Beispiel notify.telegram_bot."], ["Welche Nachrichten", ""], ["Sprache der Nachrichten", ""], ["Nachts keine Nachrichten", "Empfehlungen und Planung warten. Aktionen kommen immer durch."], ["Meldungen bei schnellerer Speicherabkühlung", "Optionaler Hinweis nach wiederholt belegter schnellerer Abkühlung. Nutzt Konfigurieren > Benachrichtigungen > Zustellung (allgemeine Warnungen, nicht das Ziel der Regelmeldungen) und Ruhezeiten; keine Einstellungen werden geändert."]],
      m: ["Beraten", "Fragen", "Automatische Aktionen", "Aus und gestoppt", "Planung"] },
  };
  const LANGUAGE_NAMES = { en: "English",
  pl: "Polski", nl: "Nederlands", fr: "Français", it: "Italiano", de: "Deutsch" };

  const fill = (s, v) => String(s).replace(/\{(\w+)\}/g, (_, k) => (v[k] === undefined || v[k] === null ? "" : v[k]));
  const tr = (lang) => I18N[lang] || I18N.en;
  const errText = (err) => (err && (err.message || (err.body && err.body.message))) || String(err);
  const isAdmin = (hass) => hass?.connected !== false && hass?.user?.is_admin === true;

  /* the raw text a field shows: the draft first, then the stored value */
  function shown(f, draft) {
    if (draft && f.key in draft) return String(draft[f.key] == null ? "" : draft[f.key]);
    if (f.kind === "number") return f.set ? String(f.value) : "";
    return f.value == null ? "" : String(f.value);
  }
  /* the value a field would have after Save (an emptied number = its default) */
  function effective(f, draft) {
    const raw = shown(f, draft).trim();
    if (f.kind !== "number") return raw;
    if (raw === "") return f.set && !(draft && f.key in draft) ? Number(f.value) : (f.default == null ? null : Number(f.default));
    return Number(raw);
  }
  /* the settings to send: only what differs from the stored values */
  function changes(fields, draft) {
    const out = {};
    for (const f of fields) {
      if (!draft || !(f.key in draft)) continue;
      const raw = String(draft[f.key] == null ? "" : draft[f.key]).trim();
      if (f.kind === "number") {
        if (raw === "") { if (f.set && Number(f.value) !== Number(f.default)) out[f.key] = null; continue; }   /* back to the default */
        if (!Number.isFinite(Number(raw))) continue;
        if (!f.set || Number(raw) !== Number(f.value)) out[f.key] = Number(raw);
      } else if (f.kind === "entity") {
        if (raw === "") { if (f.value) out[f.key] = null; continue; }
        if (raw !== f.value) out[f.key] = raw;
      } else if (raw !== String(f.value)) out[f.key] = f.kind === "many" && raw === "" ? "none" : raw;
    }
    return out;
  }
  /* #672: what is wrong with a typed value (null = fine or empty) */
  const ENTITY_RE = /^[a-z_]+\.[a-z0-9_]+$/;
  function invalid(f, raw, hass, T, lang) {
    const r = String(raw == null ? "" : raw).trim();
    if (r === "" || f.kind === "switch" || f.kind === "many") return null;
    if (f.kind === "number") {
      const x = Number(r), loc = (n) => Number(n).toLocaleString(lang);
      if (!Number.isFinite(x)) return T.e.num;
      if (x < f.min || x > f.max) return fill(T.e.range, { min: loc(f.min), max: loc(f.max) });
      const k = (x - f.min) / f.step;
      if (f.step && Math.abs(k - Math.round(k)) > 1e-6) return fill(T.e.step, { step: loc(f.step) });
      return null;
    }
    if (f.kind === "entity") {
      if (!ENTITY_RE.test(r) || r.split(".")[0] !== f.domain) return fill(T.e.entity, { d: f.domain });
      return hass && hass.states && (hass.entities?.[r]?.disabled_by || (!hass.states[r] && !(f.domain === "notify" && hass.services?.notify?.[r.slice(7)]))) ? fill(T.e.unknown, { v: r }) : null;
    }
    return (f.options || []).map(String).includes(r) ? null : T.e.choice;
  }
  /* every field changed in the draft that cannot be saved: { key: text } */
  function errors(fields, draft, hass, T, lang) {
    const out = {};
    for (const f of fields) {
      if (!draft || !(f.key in draft)) continue;
      const e = invalid(f, draft[f.key], hass, T, lang);
      if (e) out[f.key] = e;
    }
    return out;
  }
  /* the reloaded fields hold what was saved (null = back to the default) */
  function applied(fields, settings) {
    return Object.keys(settings).every((k) => {
      const f = fields.find((x) => x.key === k), want = settings[k];
      if (!f) return false;
      if (f.kind === "many") return String(f.value) === (want === "none" ? "" : want);
      if (want === null) return !f.set || String(f.value) === String(f.default);
      return f.kind === "number" ? Number(f.value) === Number(want) : String(f.value) === String(want);
    });
  }
  function profileOf(pre, coast) {
    for (const k of Object.keys(PROFILES)) if (PROFILES[k][0] === pre && PROFILES[k][1] === coast) return k;
    return "custom";
  }
  /* the draft a profile makes: the two band fields only */
  function profileDraft(fields, name) {
    const v = PROFILES[name], out = {};
    if (!v) return out;
    BAND.forEach((k, i) => { if (fields.some((f) => f.key === k)) out[k] = String(v[i]); });
    return out;
  }
  /* reset: every field back to its default, in the draft only */
  function defaultsDraft(fields) {
    const out = {};
    for (const f of fields) if (!NOTIFY.includes(f.key)) out[f.key] = f.kind === "select" ? String(f.default) : "";
    return out;
  }

  /* the view model of the tab: m.stg = { data, error, busy, msg, err, draft } kept by the card */
  function model(m) {
    const st = m.stg || {}, T = tr(m.lang), d = st.data;
    const v = { T, admin: isAdmin(m.hass), st };
    if (!d) return v;
    const fields = Array.isArray(d.fields) ? d.fields : [];
    const by = {};
    fields.forEach((f) => { by[f.key] = f; });
    const draft = st.draft || {};
    const band = (k, dr) => (by[k] ? effective(by[k], dr) : null);
    const before = [band("plan_preheat_k", null), band("plan_coast_k", null)];
    const after = [band("plan_preheat_k", draft), band("plan_coast_k", draft)];
    const house = (m.house || {});
    v.fields = fields; v.by = by; v.draft = draft;
    const imp = by.energy_import_price;
    const selected = imp && (imp.key in draft ? shown(imp, draft) : imp.value || imp.selected_source);
    v.beAllIn = (d.rules?.be_price_contracts || []).some(c => c.import_entity === selected);
    v.before = before; v.after = after;
    v.profile = before[0] === null ? null : profileOf(after[0], after[1]);
    v.target = P.model.num(house.target_c);
    v.dirty = Object.keys(changes(fields, draft)).length > 0;
    v.errs = errors(fields, draft, m.hass, T, m.lang);
    return v;
  }

  function fieldHtml(f, v, lang) {
    const esc = P.model.esc, T = v.T, val = shown(f, v.draft), err = (v.errs || {})[f.key];
    const id = "stf-" + f.key, dis = (v.admin && !v.st.busy && !(v.beAllIn && ["price_factor", "price_adder"].includes(f.key)) ? "" : " disabled") + (err ? ` aria-invalid="true" aria-describedby="${id}-e"` : "");
    const nw = NOTIFY_WORDS[lang] || NOTIFY_WORDS.en, own = nw.f[NOTIFY.indexOf(f.key)];
    if (own) f = Object.assign({}, f, { label: own[0], help: own[1], choices: f.key === "notification_language" ? LANGUAGE_NAMES : f.choices });
    if (f.kind === "switch") {
      return `<label class="sf sw${v.draft && f.key in v.draft ? " ch" : ""}" for="${id}"><span>${esc(f.label)}</span>`
        + `<input id="${id}" type="checkbox" role="switch" data-sf="${esc(f.key)}"${val === "on" ? " checked" : ""}${dis}>${f.help ? `<small>${esc(f.help)}</small>` : ""}</label>`;
    }
    if (f.kind === "many") {
      const on = val.split(",");
      return `<div class="sf many${v.draft && f.key in v.draft ? " ch" : ""}" role="group" aria-labelledby="${id}-l"><span id="${id}-l">${esc(f.label)}</span><div>`
        + (f.options || []).map((o, i) => `<label><input id="${id}-${esc(o)}" type="checkbox" data-sf="${esc(f.key)}" data-choice="${esc(o)}"${on.includes(o) ? " checked" : ""}${dis}>${esc(nw.m[i] || o)}</label>`).join("")
        + `</div></div>`;
    }
    let input;
    if (BAND.includes(f.key) && f.kind === "number") {          /* #672: the band as a slider with its value */
      const x = effective(f, v.draft), txt = (x === null ? "—" : x.toLocaleString(lang)) + " " + (f.unit || "");
      input = `<span class="u rg"><input id="${id}" type="range" data-sf="${esc(f.key)}" min="${f.min}" max="${f.max}" step="${f.step}"`
        + ` value="${esc(x === null ? "" : x)}" aria-valuetext="${esc(txt)}"${dis}><output for="${id}">${esc(txt)}</output></span>`;
    } else if (f.kind === "number") {
      const ph = f.value == null ? "—" : String(f.value);            /* empty: the help says what happens */
      input = `<span class="u"><input id="${id}" type="number" inputmode="decimal" data-sf="${esc(f.key)}" min="${f.min}" max="${f.max}" step="${f.step}"`
        + ` value="${esc(val)}" placeholder="${esc(ph)}"${dis}>${f.unit ? `<em>${esc(f.unit)}</em>` : ""}</span>`;
    } else if (f.kind === "select") {
      const names = f.choices || {};
      input = `<select id="${id}" data-sf="${esc(f.key)}"${dis}>` + (f.options || []).map((o) => `<option value="${esc(o)}"${val === String(o) ? " selected" : ""}>`
        + `${esc(names[o] || o)}</option>`).join("") + `</select>`;
    } else {
      input = `<input id="${id}" type="text" list="stl-${esc(f.domain)}" data-sf="${esc(f.key)}" value="${esc(val)}" placeholder="${esc(f.key.startsWith("energy_") ? T.auto : "—")}" autocomplete="off"${dis}>`;
    }
    const source = !val && (f.selected_source || f.detected_source) ? `<small data-settings-auto-source>${esc(f.selected_source ? T.source_auto : T.source_detected)}: ${esc(f.selected_source || f.detected_source)}</small>` : "";
    const dflt = f.kind === "number" && f.default != null && f.set ? `<small>${esc(fill(T.dflt, { v: Number(f.default).toLocaleString(lang) + (f.unit ? " " + f.unit : "") }))}</small>` : "";
    return `<label class="sf${v.draft && f.key in v.draft ? " ch" : ""}${err ? " bad" : ""}" for="${id}"><span>${esc(f.label || f.key)}</span>${input}`
      + `${err ? `<small class="fe" id="${id}-e" role="alert">${esc(err)}</small>` : ""}${f.help ? `<small>${esc(f.help)}</small>` : ""}${source}${dflt}</label>`;
  }

  /* the band preview: a scale of ±3 K around the target with the band now and after */
  function bandHtml(v, lang) {
    const esc = P.model.esc, T = v.T, fmt = (x) => P.model.fmt(x, 1, lang);
    if (v.before[0] === null || v.before[1] === null) return "";
    const pos = (k) => Math.max(0, Math.min(100, ((k + 3) / 6) * 100));
    const bar = (b, cls) => `<span class="bb ${cls}" style="left:${pos(-b[1]).toFixed(1)}%;width:${(pos(b[0]) - pos(-b[1])).toFixed(1)}%"></span>`;
    const txt = (b) => (v.target === null ? fill(T.band_k, { lo: fmt(b[1]), hi: fmt(b[0]) })
      : fill(T.band, { lo: fmt(v.target - b[1]) + " °C", hi: fmt(v.target + b[0]) + " °C" }));
    const changed = v.after[0] !== v.before[0] || v.after[1] !== v.before[1];
    const rows = [[T.now, v.before, "b0"]].concat(changed && v.after[0] !== null && v.after[1] !== null ? [[T.after, v.after, "b1"]] : []);
    return `<div class="bandp" aria-live="polite">` + rows.map(([n, b, c]) => `<div class="br"><span class="bn">${esc(n)}</span>`
      + `<span class="bs" aria-hidden="true">${bar(b, c)}<i class="bt"></i></span><span class="bx">${esc(txt(b))}</span></div>`).join("")
      + (v.target !== null ? `<div class="muted">${esc(fill(T.target, { t: fmt(v.target) + " °C" }))}</div>` : "") + `</div>`;
  }

  const ZONNEPLAN = {
    en: ["Zonneplan sources", "Detected options for linked devices only. Choose your contract and meters in Energy or Source settings. Zonneplan owns its battery and charging schedules. DCM does not control them. Return and EPEX rates are estimates, not verified future feed-in compensation. PV meters are not forecasts.",
      ["Quarter-hour import","Hourly import","Legacy import","Estimated export","Market price only","Grid import today","Grid export today","PV today","PV total","Battery SoC","Battery delivery","Battery production","Dynamic charging","Battery mode","Powerplay scenario","EV power","EV session energy","Gas meter","Gas price"]],
    nl: ["Zonneplan-bronnen", "Alleen gevonden opties voor gekoppelde apparaten. Kies je contract en meters in Energie of Broninstellingen. Zonneplan beheert de batterij en laadschema’s; DCM stuurt die niet aan. Teruglever- en EPEX-prijzen zijn schattingen, geen bevestigde toekomstige vergoeding. PV-meters zijn geen voorspelling.",
      ["Kwartiertarief afname","Uurtarief afname","Oud afnametarief","Geschatte terugleverprijs","Alleen marktprijs","Netafname vandaag","Netlevering vandaag","PV vandaag","PV totaal","Batterijlading","Batterij afname","Batterij productie","Dynamisch laden","Batterijmodus","Powerplay-scenario","EV-vermogen","EV-sessie-energie","Gasmeter","Gasprijs"]],
    fr: ["Sources Zonneplan","Options détectées des appareils associés uniquement. Choisissez contrat et compteurs dans Énergie ou les réglages des sources. Zonneplan gère sa batterie et les horaires de recharge ; DCM ne les pilote pas. Les prix de retour et EPEX sont des estimations, pas des compensations futures confirmées. Les compteurs PV ne sont pas des prévisions.",
      ["Achat au quart d’heure","Achat horaire","Ancien tarif d’achat","Injection estimée","Prix de marché seul","Prélèvement réseau aujourd’hui","Injection réseau aujourd’hui","PV aujourd’hui","PV total","Charge batterie","Livraison batterie","Production batterie","Recharge dynamique","Mode batterie","Scénario Powerplay","Puissance VE","Énergie session VE","Compteur gaz","Prix gaz"]],
    it: ["Fonti Zonneplan","Solo opzioni rilevate per dispositivi collegati. Scegli contratto e contatori in Energia o nelle impostazioni delle fonti. Zonneplan gestisce batteria e orari di ricarica; DCM non li controlla. Prezzi di immissione ed EPEX sono stime, non compensi futuri verificati. I contatori FV non sono previsioni.",
      ["Acquisto quartorario","Acquisto orario","Vecchia tariffa acquisto","Immissione stimata","Solo prezzo di mercato","Prelievo rete oggi","Immissione rete oggi","FV oggi","FV totale","Carica batteria","Consegna batteria","Produzione batteria","Ricarica dinamica","Modalità batteria","Scenario Powerplay","Potenza EV","Energia sessione EV","Contatore gas","Prezzo gas"]],
    de: ["Zonneplan-Quellen","Nur erkannte Optionen verknüpfter Geräte. Wähle Vertrag und Zähler im Energie-Dashboard oder in den Quelleneinstellungen. Zonneplan verwaltet Batterie und Ladepläne; DCM steuert diese nicht. Rückspeise- und EPEX-Preise sind Schätzungen, keine bestätigte zukünftige Vergütung. PV-Zähler sind keine Prognosen.",
      ["Viertelstunden-Bezug","Stunden-Bezug","Alter Bezugstarif","Geschätzte Einspeisung","Nur Marktpreis","Netzbezug heute","Netzeinspeisung heute","PV heute","PV gesamt","Batterieladung","Batteriebezug","Batterieproduktion","Dynamisches Laden","Batteriemodus","Powerplay-Szenario","EV-Leistung","EV-Sitzungsenergie","Gaszähler","Gaspreis"]],
    pl: ["Źródła Zonneplan","Tylko wykryte opcje powiązanych urządzeń. Wybierz umowę i liczniki w panelu Energia lub ustawieniach źródeł. Zonneplan zarządza baterią i harmonogramami ładowania; DCM nimi nie steruje. Ceny eksportu i EPEX to szacunki, nie potwierdzone przyszłe wynagrodzenie. Liczniki PV nie są prognozami.",
      ["Zakup kwartalny","Zakup godzinowy","Stara taryfa zakupu","Szacowany eksport","Tylko cena rynkowa","Pobór z sieci dziś","Oddanie do sieci dziś","PV dziś","PV łącznie","Naładowanie baterii","Dostawa baterii","Produkcja baterii","Ładowanie dynamiczne","Tryb baterii","Scenariusz Powerplay","Moc EV","Energia sesji EV","Licznik gazu","Cena gazu"]]
  };
  const ZONNEPLAN_ROLES = ["import_quarter","import_hour","import_legacy","export_estimate","market_only","grid_import","grid_export","pv_today","pv_total","battery_soc","battery_delivery","battery_production","battery_dynamic","battery_mode","battery_scenario","ev_power","ev_session","gas_meter","gas_price"];
  function zonneplanSources(m, data) {
    const found = data?.rules?.zonneplan_sources, esc = P.model.esc;
    if (!found || typeof found !== "object") return "";
    const [title, note, labels] = ZONNEPLAN[m.lang] || ZONNEPLAN.en;
    const rows = ZONNEPLAN_ROLES.map((role,i) => {
      const ids = Array.isArray(found[role]) ? found[role].filter(id => typeof id === "string") : [];
      return ids.length ? `<div data-zonneplan-role="${role}"><dt>${esc(labels[i])}</dt><dd>${ids.map(id=>esc(m.hass?.states?.[id]?.attributes?.friendly_name || id)).join(", ")}</dd></div>` : "";
    }).join("");
    return `<details class="tlx" data-settings-disclosure="zonneplan"><summary>${esc(title)}</summary><p class="muted">${esc(note)}</p>${rows ? `<dl class="st-summary">${rows}</dl>` : ""}</details>`;
  }


  const BE_CONTRACTS = {
    en: ["Belgian electricity contract", "Choose an installed contract for DCM's pricing and press Save. This does not change your actual supplier. The matched injection tariff is used if available; a separately selected non-Belgian export source is kept. Import prices already include charges; DCM does not add another factor or surcharge. Variable injection is not treated as a fixed export price.", "Other / choose a contract", "No injection tariff"],
    nl: ["Belgisch elektriciteitscontract", "Kies een geïnstalleerd contract voor de prijzen in DCM en druk op Opslaan. Je werkelijke leverancier verandert niet. Het bijbehorende injectietarief wordt gebruikt indien beschikbaar; een afzonderlijk gekozen niet-Belgische terugleverbron blijft behouden. Aankoopprijzen zijn inclusief kosten; DCM past geen extra factor of toeslag toe. Variabele injectie geldt niet als vaste terugleverprijs.", "Andere / kies een contract", "Geen injectietarief"],
    fr: ["Contrat d’électricité belge", "Sélectionnez un contrat installé pour les prix DCM puis enregistrez. Votre fournisseur réel ne change pas. Le tarif d’injection correspondant est utilisé si disponible ; une source d’injection non belge sélectionnée séparément est conservée. Les prix d’achat incluent déjà les frais ; DCM ignore tout supplément ou coefficient. Une injection variable n’est pas assimilée à un prix fixe.", "Autre / choisir un contrat", "Pas de tarif d’injection"],
    it: ["Contratto elettrico belga", "Scegli un contratto installato per i prezzi DCM e salva. Il tuo fornitore effettivo non cambia. Viene usata la tariffa di immissione corrispondente, se disponibile; una fonte non belga scelta separatamente viene mantenuta. I prezzi di acquisto includono già gli oneri; DCM non applica altri coefficienti o supplementi. La tariffa variabile di immissione non vale come prezzo fisso.", "Altro / scegli un contratto", "Nessuna tariffa di immissione"],
    de: ["Belgischer Stromvertrag", "Wähle einen installierten Vertrag für DCM-Preise und speichere. Dein tatsächlicher Anbieter ändert sich nicht. Der passende Einspeisetarif wird verwendet, falls vorhanden; eine separat gewählte nicht belgische Einspeisequelle bleibt erhalten. Bezugspreise enthalten bereits Gebühren; DCM ignoriert weitere Faktoren oder Aufschläge. Variable Einspeisepreise gelten nicht als Festpreis.", "Andere / Vertrag wählen", "Kein Einspeisetarif"],
    pl: ["Belgijska umowa na energię", "Wybierz zainstalowaną umowę dla cen DCM i zapisz. Faktyczny dostawca pozostaje bez zmian. Pasująca stawka za oddawanie energii zostanie użyta, jeśli jest dostępna; osobno wybrane źródło spoza Belgii zostanie zachowane. Ceny zakupu zawierają już opłaty; DCM pomija dodatkowy współczynnik i dopłatę. Zmienna stawka za oddawanie energii nie jest ceną stałą.", "Inna / wybierz umowę", "Brak stawki za oddawanie energii"]
  };

  function belgianContracts(m, v) {
    const contracts = v.st.data?.rules?.be_price_contracts, esc = P.model.esc;
    if (!Array.isArray(contracts) || !contracts.length || !v.by.energy_import_price || !v.by.energy_export_price) return "";
    const [title, note, empty, none] = BE_CONTRACTS[m.lang] || BE_CONTRACTS.en;
    const field = v.by.energy_import_price;
    const selected = field.key in v.draft ? shown(field, v.draft) : field.value || field.selected_source;
    const dis = v.admin && !v.st.busy ? "" : " disabled";
    return `<div class="sf" data-be-contracts><label for="stf-be-contract">${esc(title)}</label>`
      + `<select id="stf-be-contract" data-sf="be_contract"${dis}><option value="">${esc(empty)}</option>`
      + contracts.map(c => `<option value="${esc(c.import_entity)}"${selected === c.import_entity ? " selected" : ""}>`
        + `${esc([c.supplier, c.name, c.import_entity].filter(Boolean).join(" · "))}${c.export_entity ? "" : " · " + esc(none)}</option>`).join("")
      + `</select><small>${esc(note)}</small></div>`;
  }


  function render(m, help = "") {
    const support = (P.tour?.footer(m) || "") + help;
    const esc = P.model.esc, v = model(m), T = v.T, st = v.st;
    if (m.hass?.connected === false) return `<div class="muted" role="status">${esc(window.DcmSetup?.I18N?.[m.lang]?.offline || window.DcmSetup?.I18N?.en?.offline || T.loading)}</div>` + support;
    if (st.error) {
      return `<div class="note warn" role="alert">${esc(st.error)}</div><button type="button" class="btn" data-st="retry">${esc(T.retry)}</button>` + support;
    }
    if (!st.data) return `<div class="muted" role="status">${esc(T.loading)}</div>` + support;
    const dis = v.admin && !st.busy ? "" : " disabled";
    const profiles = v.profile === null ? "" : `<div class="prof" role="radiogroup" aria-label="${esc(T.g.band)}">` + PROFILE_ORDER.map((k) => {
      const on = v.profile === k, p = PROFILES[k];
      const sub = p ? `+${p[0].toLocaleString(m.lang)} K / −${p[1].toLocaleString(m.lang)} K` : "";
      return `<button type="button" class="pc2${on ? " on" : ""}" role="radio" aria-checked="${on}" data-stp="${k}"${dis}>`
        + `<b>${esc(T.prof[k][0])}</b><span>${esc(T.prof[k][1])}</span>${sub ? `<em>${esc(sub)}</em>` : ""}</button>`;
    }).join("") + `</div>`;
    const bandFields = BAND.filter((k) => v.by[k]).map((k) => fieldHtml(v.by[k], v, m.lang)).join("");
    const sect = (key, body) => `<section class="sg"><h4>${esc(T.g[key])}</h4>${body}</section>`;
    const groups = Object.fromEntries(GROUPS);
    const sectionFields = (key, keys = groups[key], extra = "") => {
      const fields = keys.filter((k) => v.by[k]).map((k) => fieldHtml(v.by[k], v, m.lang)).join("");
      return fields || extra ? sect(key, `<div class="sfs">${fields}</div>${extra}`) : "";
    };
    const muted = (message) => `<div class="muted">${esc(message)}</div>`;
    const fold = (id, label, keys, body) => {
      const open = m.settingsOpen?.has(id) || keys.some((k) => v.errs[k]);
      return body ? `<details class="tlx" data-settings-disclosure="${id}"${open ? " open" : ""}>`
        + `<summary>${esc(label)}</summary>${body}</details>` : "";
    };
    const stateOf = (k) => v.by[k]?.value || "";
    const sourceName = (k) => {
      const id = stateOf(k) || v.by[k]?.selected_source;
      const candidate = v.by[k]?.detected_source;
      return (id && (m.hass?.states?.[id]?.attributes?.friendly_name || id)) || (candidate ? T.source_detected + ": " + candidate : T.source_auto);
    };
    const inputs = m.T?.inputFreshness;
    const sourceStatus = (kind) => {
      const row = m.inputFreshness?.find((input) => input.kind === kind);
      return row && (row.scopeAmbiguous ? inputs?.scopeAmbiguous : row.partlyCached ? inputs?.partlyCached : inputs?.status?.[row.status]);
    };
    const flat = m.today?.win?.flat;
    const price = !m.today?.stale && Number.isFinite(flat) ? m.cash(flat) + "/kWh"
      : sourceName("energy_import_price");
    const solar = !m.today?.stale && m.tl?.solar?.some((r) => Number.isFinite(r.kw));
    const rows = [
      ...(v.by.energy_import_price ? [[T.g.prices, price, sourceStatus("price")]] : []),
      ...(v.by.energy_export_price?.selected_source || v.by.energy_export_price?.value ? [[v.by.energy_export_price.label, sourceName("energy_export_price")]] : []),
      ...(inputs ? [[inputs.sources.pv, sourceStatus("pv") || (solar ? T.forecast_available : "—")]] : []),
      ...(v.by.weather_entity ? [[T.weather, sourceName("weather_entity"), sourceStatus("weather")]] : []),
    ];
    const overview = rows.length ? `<dl class="st-summary">` + rows.map(([label, value, status]) =>
      `<div><dt>${esc(label)}</dt><dd>${esc(value)}${status && value !== status
        ? ` <span class="settings-source-status">${esc(status)}</span>` : ""}</dd></div>`).join("") + `</dl>` : "";
    const sourceKeys = [...groups.prices, "weather_entity"];
    const comfortSensorKeys = groups.sensors.filter((k) => k !== "weather_entity");
    const L = P.words(m.lang), K = P.look, wrong = (keys) => keys.some((k) => v.errs[k]);
    let h = "";
    if (!v.admin) h += `<div class="note" role="note">${esc(T.admin)}</div>`;
    const sources = !overview ? "" : `<section class="sg">${overview}`
      + belgianContracts(m, v) + fold("sources", T.sources_edit, sourceKeys, sectionFields("prices") + sectionFields("sensors", ["weather_entity"])) + zonneplanSources(m, st.data) + `</section>`;
    const nw = NOTIFY_WORDS[m.lang] || NOTIFY_WORDS.en;
    if (v.by.native_notifications_enabled) {
      const notify = `<section class="sg" data-settings-notify><div class="sfs">`
        + NOTIFY.filter((k) => v.by[k]).map((k) => fieldHtml(v.by[k], v, m.lang)).join("") + `</div>${muted(nw.note)}`
        + (v.admin && v.by.native_notify_target.value ? `<div class="sbar"><button type="button" class="btn" data-st="notify"${dis}>${esc(nw.test)}</button>`
          + (st.note ? `<div class="smsg ${st.noteErr ? "err" : "ok"}" role="status">${esc(st.note)}</div>` : "") + `</div>` : "") + `</section>`;
      h += K.fold(m, "s-notify", L.f_notify, L.f_notify_s, K.old(notify), true);
    }
    const roles = m.hass?.states?.[m.ids?.cycle_state]?.attributes?.controls || {}, names = { espaltherma_v2: "ESPAltherma", onecta: "Onecta", p1p2: "P1/P2" };
    const native = m.hass?.states?.[m.ids?.control]?.attributes?.native_control || {};
    const used = [...Object.values(native.function_backends || {}), ...Object.values(native.function_connections || {}).flat()];
    const links = Object.entries(names).filter(([key]) => used.includes(key) || Object.values(roles[key] || {}).some((id) => typeof id === "string" && id));
    const status = P.render.nativePresentation(m), guide = m.status === "ok" && P.control?.commissioningGuide;
    h += K.fold(m, "s-links", L.f_links, links.length ? P.model.fill(L.f_links_s, { n: links.length }) : L.f_links_none, K.table(links.map(([, name]) => [name, L.can_control]))
      + (guide ? `<button type="button" class="btn" data-tab="control">${esc(status.owner)}</button><a class="pc-action" href="${guide}" target="_blank" rel="noopener noreferrer">${esc(status.guide)} ↗</a>` : ""), true);
    h += K.fold(m, "s-sensors", L.f_sensors, L.f_sensors_s, K.old(sources + fold("advanced", T.advanced, comfortSensorKeys, sectionFields("sensors", comfortSensorKeys) + muted(T.more))), wrong([...sourceKeys, ...comfortSensorKeys]));
    h += K.fold(m, "s-comfort", L.f_comfort, L.f_comfort_s, K.old(`<section class="sg">${bandHtml(v, m.lang)}${profiles}<div class="sfs">${bandFields}</div></section>`), wrong(BAND));
    h += K.fold(m, "s-grid", L.f_grid, L.f_grid_s, K.old(sectionFields("solar") + sectionFields("water", groups.water, muted(T.water_ro)) + sectionFields("grid", groups.grid, muted(T.grid_note))), wrong([...groups.solar, ...groups.water, ...groups.grid]));
    h += K.fold(m, "s-view", L.f_view, L.f_view_s, `<p>${esc(L.f_view_p)}</p>`);
    h += K.fold(m, "s-help", L.f_help, L.f_help_s, `<p>${esc(T.more)}</p>${support}`);
    const doms = Array.from(new Set(v.fields.filter((f) => f.kind === "entity").map((f) => f.domain)));
    h += doms.map((dm) => `<datalist id="stl-${esc(dm)}">` + Object.keys((m.hass && m.hass.states) || {}).filter((e) => e.startsWith(dm + "."))
      .sort().map((e) => `<option value="${esc(e)}"></option>`).join("") + `</datalist>`).join("");
    if (v.admin) {
      h += `<div class="sbar">` + (v.dirty ? `<span class="dirty">● ${esc(T.dirty)}</span>` : "")
        + `<span class="sp"></span><button type="button" class="btn" data-st="reset"${st.busy ? " disabled" : ""}>${esc(T.reset)}</button>`
        + `<button type="button" class="btn" data-st="cancel"${st.busy || !Object.keys(v.draft).length ? " disabled" : ""}>${esc(T.cancel)}</button>`
        + `<button type="button" class="btn pri" data-st="save"${st.busy ? " disabled" : ""}>${esc(st.busy ? T.saving : T.save)}</button></div>`
        + (st.phase === "reloading" ? `<div class="smsg ok" role="status">${esc(T.reloading)}</div>` : "")
        + (st.msg ? `<div class="smsg ${st.err ? "err" : "ok"}" role="status">${esc(st.msg)}</div>` : "")
        + `<div class="muted">${esc(T.reset_note)}</div>`;
    }
    h += `<p class="dp-note">${esc([m.today?.updated, P.model.fill(L.version, { v: window.DaikinPlannerCard?.version || "" })].filter(Boolean).join(" · "))}</p>`;
    return h;
  }

  /* State identity is the generation: even A → B → A invalidates old work. */
  const ownerKey = card => window.DcmSetup?.ownerKey?.(card._hass)
    ?? JSON.stringify([card._hass?.user?.id ?? null, card._hass?.user?.is_admin === true]);
  const permissionKey = card => window.DcmSetup?.permissionKey?.(card._hass)
    ?? JSON.stringify([card._hass?.user?.id ?? null, card._hass?.user?.is_admin === true, card._hass?.connected === false]);
  function syncEntry(card, entry) {
    entry = entry || null;
    const previous = card._stg, actor = permissionKey(card), owner = ownerKey(card);
    if (previous && previous.entry === entry && previous.actor === actor) return previous;
    if (previous && previous.wait) clearTimeout(previous.wait);
    const sameOwner = entry && previous?.entry === entry && previous.owner === owner
      && card._hass?.user?.id != null && card._hass.user.is_admin === true;
    return (card._stg = { entry, actor, owner,
      draft: sameOwner && !previous.busy ? {...previous.draft} : {},
      unconfirmedSettings: sameOwner ? previous.unconfirmedSettings : null });
  }

  function languageGeneration(st, lang) {
    if (st.requestedLang !== lang) {
      st.requestedLang = lang;
      st.languageGeneration = (st.languageGeneration || 0) + 1;
    }
    return st.languageGeneration;
  }

  /* the card's side: load once per language, save the draft, keep it on errors */
  async function load(card, entry) {
    const st = syncEntry(card, entry), hass = card._hass, lang = (card._m && card._m.lang) || "en", T = tr(lang);
    const generation = languageGeneration(st, lang);
    if (!hass || hass.connected === false || !hass.callWS || st.loading) return;
    if (st.lang !== lang) st.error = null;
    st.lang = lang;
    if (!entry) { st.error = T.noentry; card._draw(true); return; }
    st.loading = true;
    const isCurrent = () => card._stg === st && st.languageGeneration === generation
      && ((card._m && card._m.lang) || "en") === lang;
    try {
      const res = await hass.callWS({ type: "call_service", domain: DOMAIN, service: "get_card_setup",
        service_data: { card: "planner", language: lang, entry_id: entry }, return_response: true });
      if (!isCurrent()) return;
      st.data = res && res.response && res.response.entry_id === entry ? res.response : null; st.error = st.data ? null : fill(T.err, { msg: "-" });
      share(card, st.data);
      if (st.data && st.unconfirmedSettings && applied(st.data.fields || [], st.unconfirmedSettings)) {
        st.unconfirmedSettings = null; st.msg = T.saved; st.err = false;
      }
    } catch (err) {
      if (!isCurrent()) return;
      st.error = fill(T.err, { msg: errText(err) });
    } finally {
      if (card._stg === st) {
        // Even EN → NL → EN cannot revive an earlier request.
        if (!isCurrent()) { st.lang = null; st.error = null; }
        st.loading = false;
        card._draw(true);
      }
    }
  }

  const wait = (ms) => new Promise((r) => setTimeout(r, ms));
  /* the planner's settings once more; null while the integration reloads */
  async function fetchSetup(card, entry, lang) {
    if (card._hass?.connected === false) return null;
    try {
      const res = await card._hass.callWS({ type: "call_service", domain: DOMAIN, service: "get_card_setup",
        service_data: { card: "planner", language: lang, entry_id: entry }, return_response: true });
      return res && res.response && res.response.entry_id === entry ? res.response : null;
    } catch (err) { return null; }                            /* the entry is reloading: try again */
  }
  /* the Setup panel shows the same response (one request for both) */
  function share(card, data) {
    const su = card._setup && card._setup.state;
    if (su && data && su.entry === data.entry_id && su.actor === card._stg?.actor) { su.data = data; su.lang = card._stg.lang; if (!su.loading) su.requestLang = su.lang; su.error = null; su.at = Date.now(); }
  }

  /* Save: validate, send the changes, then hold the form until the reloaded
     integration reports the saved values (no fixed delay, no second save) */
  async function save(card) {
    const st = card._stg, entry = st.entry, T = tr(st.lang), fields = (st.data && st.data.fields) || [];
    if (syncEntry(card, entry) !== st) { card._draw(true); return; }
    if (!isAdmin(card._hass) || st.busy || st.loading || !entry || !st.data || st.data.entry_id !== entry) return;                       /* one save at a time */
    const bad = Object.keys(errors(fields, st.draft, card._hass, T, st.lang));
    if (bad.length) {
      st.msg = T.fix; st.err = true; card._draw(true);
      const i = card.shadowRoot && card.shadowRoot.getElementById("stf-" + bad[0]);
      if (i && i.focus) i.focus();
      return;
    }
    const settings = changes(fields, st.draft);
    if (!Object.keys(settings).length) { st.msg = T.nochange; st.err = false; card._draw(true); return; }
    st.busy = true; st.phase = "saving"; st.msg = null; card._draw(true);
    if (card._stg !== st) return;
    try {
      await card._hass.callWS({ type: "call_service", domain: DOMAIN, service: "set_card_settings",
        service_data: { card: "planner", settings, entry_id: entry }, return_response: true });
    } catch (err) {
      if (card._stg !== st) return;
      st.busy = false; st.phase = null; st.msg = fill(T.failed, { msg: errText(err) }); st.err = true;
      card._draw(true);
      return;
    }
    if (card._stg !== st) return;
    st.phase = "reloading"; card._draw(true);
    let ok = false;
    for (const ms of RELOAD_MS) {
      await wait(ms);
      if (card._stg !== st) return;
      const data = await fetchSetup(card, entry, st.lang);
      if (card._stg !== st) return;
      if (!data) continue;
      st.data = data; share(card, data);
      if (applied(data.fields || [], settings)) { ok = true; break; }
    }
    st.busy = false; st.phase = null; st.err = false;
    st.draft = {};
    st.msg = ok ? T.saved : T.unconfirmed;
    st.unconfirmedSettings = ok ? null : settings;
    card._draw(true);
  }

  /* a test message to the saved destination; the answer says whether it was delivered */
  async function testMessage(card) {
    const st = card._stg, w = NOTIFY_WORDS[st.lang] || NOTIFY_WORDS.en;
    if (syncEntry(card, st.entry) !== st) { card._draw(true); return; }
    const say = (text, bad) => { st.note = text; st.noteErr = bad; card._draw(true); };
    const target = st.data?.fields?.find((f) => f.key === "native_notify_target")?.value;
    if (!isAdmin(card._hass) || !target) return;
    if (NOTIFY.some((k) => k in st.draft)) { say(w.unsaved, true); return; }
    let ok = false;
    try {
      const res = await card._hass.callWS({ type: "call_service", domain: DOMAIN, service: "send_test_notification",
        service_data: { entry_id: st.entry, target, message: w.body }, return_response: true });
      ok = res?.response?.ok === true;
    } catch (err) { ok = false; }
    if (card._stg === st) say(fill(ok ? w.sent : w.fail, { t: target }), !ok);
  }

  /* a click inside the tab; true when handled */
  function click(card, el) {
    const st = card._stg, act = el.getAttribute("data-st"), prof = el.getAttribute("data-stp");
    if (syncEntry(card, st.entry) !== st) { card._draw(true); return true; }
    if (st.busy && act !== null) return true;               /* the form is held while saving */
    if (prof !== null) {
      if (!st.data || st.busy || !isAdmin(card._hass)) return true;
      if (prof !== "custom") Object.assign(st.draft, profileDraft(st.data.fields || [], prof));
      st.msg = null; card._draw(true);
      if (prof === "custom") { const i = card.shadowRoot.getElementById("stf-plan_preheat_k"); if (i && i.focus) i.focus(); }
      return true;
    }
    if (!act) return false;
    if (act === "save") save(card);
    else if (act === "notify") testMessage(card);
    else if (act === "cancel") { st.draft = {}; st.msg = null; card._draw(true); }
    else if (act === "reset") { st.draft = defaultsDraft((st.data && st.data.fields) || []); st.msg = null; card._draw(true); }
    else if (act === "retry") { st.error = null; load(card, st.entry); }
    return true;
  }

  /* typing: the draft follows every keystroke; the tab redraws on change (no lost caret) */
  function input(card, el, redraw) {
    const key = el.getAttribute("data-sf");
    if (!key || !isAdmin(card._hass)) return;
    const st = card._stg;
    if (syncEntry(card, st.entry) !== st) { card._draw(true); return; }
    if (st.busy) return;
    if (key === "be_contract") {
      if (!redraw) return;
      const all = st.data?.rules?.be_price_contracts || [], choice = all.find(c => c.import_entity === el.value);
      if (!choice) { card._draw(true); return; }
      const fields = st.data.fields, exp = fields.find(f => f.key === "energy_export_price");
      if (!exp) return;
      const old = exp.key in st.draft ? shown(exp, st.draft) : exp.value || exp.selected_source;
      st.draft.energy_import_price = choice.import_entity;
      delete st.draft.price_factor; delete st.draft.price_adder;
      if (!old || old === st.data.rules.be_price_previous_export || all.some(c => c.export_entity === old)) st.draft.energy_export_price = choice.export_entity || "";
      st.msg = null; card._draw(true); return;
    }
    if (el.type === "checkbox") {
      const f = card._stg.data?.fields?.find((x) => x.key === key), choice = el.getAttribute("data-choice");
      if (!f || !redraw) return;
      if (choice) {
        const on = shown(f, card._stg.draft).split(",");
        card._stg.draft[key] = f.options.filter((o) => (o === choice ? el.checked : on.includes(o))).join(",");
      } else card._stg.draft[key] = el.checked ? "on" : "off";
    } else {
      // Number inputs report an empty string while a user types an incomplete
      // value (e.g. "1e"). That is invalid input, not a deliberate reset.
      card._stg.draft[key] = el.type === "number" && el.validity?.badInput ? "NaN" : el.value;
    }
    card._stg.note = null;
    if (redraw && card._settingsSaveGesture) {
      // Blur during a real Save click/tap updates the draft, not the DOM under
      // the pointer. The eventual click still runs normal validation and save.
      card._settingsSaveGesture.deferred = true;
    } else if (redraw || el.type === "range") card._draw(true);       /* a slider moves the band preview live */
  }

  /* called on every redraw while the tab is open */
  function ensure(card, entry) {
    const st = syncEntry(card, entry), lang = (card._m && card._m.lang) || "en";
    languageGeneration(st, lang);
    if (card._hass?.connected === false || st.loading || st.busy) return;
    // Reopening an unconfirmed save must actually re-read, never repeat a write.
    if (st.refreshUnconfirmed) { st.refreshUnconfirmed = false; load(card, entry); return; }
    if (st.data && st.lang === lang) return;
    if (st.lang !== lang || !st.error || st.data) {
      const su = card._setup && card._setup.state;           /* one get_card_setup for the tab and the Setup panel */
      if (su && su.entry === st.entry && su.actor === st.actor && su.data && su.data.entry_id === st.entry && su.data.fields && su.lang === lang && st.lang !== lang) {
        st.data = su.data; st.lang = lang; st.error = null;
        if (st.unconfirmedSettings && applied(st.data.fields, st.unconfirmedSettings)) {
          st.unconfirmedSettings = null; st.msg = tr(lang).saved; st.err = false;
        }
        card._draw(true); return;
      }
      if (st.entry && su && su.entry === st.entry && su.actor === st.actor && su.loading && su.requestLang === lang && !su.error && su.at && Date.now() - su.at < 15000) {
        if (!st.wait) st.wait = setTimeout(() => { st.wait = null; if (card._stg === st) card._draw(true); }, 250);
        return;
      }
    }
    if ((!st.data && !st.error) || st.lang !== lang) load(card, entry);
  }

  P.settings = { render, model, changes, errors, invalid, applied, RELOAD_MS, effective, shown, profileOf, profileDraft, defaultsDraft, load, save, click, input, ensure, syncEntry, PROFILES, I18N };
  if (window.__dcmPlannerBoot) window.__dcmPlannerBoot();
})();
