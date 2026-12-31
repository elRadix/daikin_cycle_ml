/* #1006: Planner's read-only management hub. Home Assistant owns all writes. */
(function () {
  "use strict";
  const P = (window.DaikinPlannerCardParts = window.DaikinPlannerCardParts || {});
  const IDS = ["room_temp_climate_start_stop", "damped_lwt_comfort_trim", "mild_weather_turnover_guard",
    "cheap_hours_preheat", "smart_hot_water", "solar_boost", "learning_phase_guard", "p1p2_curve_sync"];
  const T = {
    en: {
      trim: {
        snapshot: {
          saved: "Current settings match the first private copy. This does not confirm migration.",
          changed: "Settings or device details differ. The first copy was kept.",
          missing: "No copy saved yet.",
          unavailable: "The saved copy could not be checked.",
          unverified: "The bridge or a linked entity could not be verified.",
        },
        off: "Native control stays off.",
        unchanged: "Your Home Assistant automation was not changed.",
        binding_pending: "Version {version} · {saved} saved · {defaults} defaults. This preview does not confirm the device connection.",
        conflicting_instances: "Several automations could control this heat pump.",
        no_match: "The saved automation could not be found.",
        unrecognized_source: "The older automation could not be verified.",
        unverified_identity: "The automation or heat pump could not be verified.",
        unsupported_input: "The saved inputs are unsupported or differ from the loaded settings.",
        inconsistent_limits: "Check the temperature limits.",
      },
      title: "Your automations",
      summary: "{n} linked",
      updates: "{n} updates",
      review: "Review older automations",
      linked: "Linked to this heat pump",
      next: "Historical estimate",
      more: "Other estimates",
      none: "No automations linked to this heat pump yet.",
      sensorMissing: "This heat pump’s control data is unavailable.",
      admin: "An administrator can review the older automations.",
      loading: "Reading Home Assistant…",
      retryInventory: "Retry inventory",
      readFailed: "Home Assistant couldn’t return this information.",
      noApply: "Local YAML could not be verified. No update is applied here.",
      preview: "Preview",
      previewFooter: "These estimates are for reference. Review native settings above.",
      diagnostics: "Open control diagnostics",
      view: "Review settings",
      native: "Read-only copy for migration and recovery.",
      inputs: "Current inputs",
      potential: "{n} kWh historical potential, not measured savings.",
      noPotential: "No usable historical savings estimate.",
      trialDays: "{n} eligible days · {s} scored.",
      trialOnly: "Preview only; does not count towards Act.",
      otherName: "Automation",
      ha: "A saved mode does not authorize native control.",
      owner: {"manual": "You control the heat pump.", "blueprint": "Older automations control the heat pump.", "mixed": "An older automation and outside changes were detected.", "external": "Control was changed from outside DCM.", "unknown": "Current control is unknown."},
      mode: {"off": "Off", "advise": "Advise", "ask": "Ask", "act": "Automatic", "enabled": "Enabled"},
      version: {"missing": "Not installed", "current": "Current", "update_available": "Update available", "newer": "Newer local version", "unverified": "Unverified", "unavailable": "Unavailable"},
      names: {"room_temp_climate_start_stop": "Room start / stop", "damped_lwt_comfort_trim": "Comfort trim", "mild_weather_turnover_guard": "Mild-weather guard", "cheap_hours_preheat": "Efficient Heating Timing", "smart_hot_water": "Smart hot water", "solar_boost": "Solar boost", "learning_phase_guard": "Learning-phase guard", "p1p2_curve_sync": "Heating-curve sync", "quiet_hours": "Quiet Hours"},
      fixedHint: "A fixed tariff has no cheaper hours. Only a small efficiency gain may be possible. Advice and plan changes stay in the log without notifications.",
    },
    pl: {
      trim: {
        snapshot: {
          saved: "Obecne ustawienia zgadzają się z pierwszą prywatną kopią. Nie potwierdza to przeniesienia.",
          changed: "Ustawienia lub dane urządzenia się różnią. Zachowano pierwszą kopię.",
          missing: "Nie zapisano jeszcze kopii.",
          unavailable: "Nie udało się sprawdzić zapisanej kopii.",
          unverified: "Nie udało się zweryfikować mostka lub połączonej encji.",
        },
        off: "Sterowanie wbudowane pozostaje wyłączone.",
        unchanged: "Twoja automatyzacja Home Assistant nie została zmieniona.",
        binding_pending: "Wersja {version} · zapisane: {saved} · domyślne: {defaults}. Ten podgląd nie potwierdza połączenia z urządzeniem.",
        conflicting_instances: "Tą pompą ciepła może sterować kilka automatyzacji.",
        no_match: "Nie znaleziono zapisanej automatyzacji.",
        unrecognized_source: "Nie udało się zweryfikować starszej automatyzacji.",
        unverified_identity: "Nie udało się zweryfikować automatyzacji lub pompy ciepła.",
        unsupported_input: "Zapisane dane wejściowe nie są obsługiwane lub różnią się od wczytanych ustawień.",
        inconsistent_limits: "Sprawdź granice temperatury.",
      },
      title: "Twoje automatyzacje",
      summary: "połączone: {n}",
      updates: "aktualizacje: {n}",
      review: "Sprawdź starsze automatyzacje",
      linked: "Połączone z tą pompą ciepła",
      next: "Szacunek historyczny",
      more: "Inne szacunki",
      none: "Z tą pompą ciepła nie połączono jeszcze żadnych automatyzacji.",
      sensorMissing: "Dane sterowania tej pompy ciepła są niedostępne.",
      admin: "Starsze automatyzacje może sprawdzić administrator.",
      loading: "Odczytywanie z Home Assistant…",
      retryInventory: "Spróbuj odczytać ponownie",
      readFailed: "Home Assistant nie mógł zwrócić tych informacji.",
      noApply: "Nie udało się zweryfikować lokalnego pliku YAML. Nic nie jest tu aktualizowane.",
      preview: "Podgląd",
      previewFooter: "Te szacunki służą do porównania. Sprawdź ustawienia wbudowane powyżej.",
      diagnostics: "Otwórz diagnostykę sterowania",
      view: "Sprawdź ustawienia",
      native: "Kopia tylko do odczytu, do przeniesienia i odzyskiwania ustawień.",
      inputs: "Obecne dane wejściowe",
      potential: "{n} kWh potencjału z danych historycznych, a nie zmierzona oszczędność.",
      noPotential: "Brak przydatnego historycznego szacunku oszczędności.",
      trialDays: "Odpowiednie dni: {n} · ocenione: {s}.",
      trialOnly: "Tylko podgląd; nie liczy się do trybu automatycznego.",
      otherName: "Automatyzacja",
      ha: "Zapisany tryb nie zezwala na sterowanie wbudowane.",
      owner: {"manual": "Pompą ciepła sterujesz Ty.", "blueprint": "Pompą ciepła sterują starsze automatyzacje.", "mixed": "Wykryto starszą automatyzację i zmiany z zewnątrz.", "external": "Zmieniono sterowanie poza DCM.", "unknown": "Nie wiadomo, co teraz steruje."},
      mode: {"off": "Wyłączone", "advise": "Zalecenia", "ask": "Pytaj", "act": "Automatycznie", "enabled": "Włączona"},
      version: {"missing": "Nie zainstalowano", "current": "Aktualna", "update_available": "Dostępna aktualizacja", "newer": "Nowsza wersja lokalna", "unverified": "Niezweryfikowana", "unavailable": "Niedostępna"},
      names: {"room_temp_climate_start_stop": "Start / stop według pomieszczenia", "damped_lwt_comfort_trim": "Korekta komfortu", "mild_weather_turnover_guard": "Ochrona przy łagodnej pogodzie", "cheap_hours_preheat": "Ogrzewanie w najlepszym czasie", "smart_hot_water": "Inteligentna CWU", "solar_boost": "Doładowanie słoneczne", "learning_phase_guard": "Ochrona etapu uczenia", "p1p2_curve_sync": "Synchronizacja krzywej grzewczej", "quiet_hours": "Godziny ciszy"},
      fixedHint: "Przy stałej taryfie nie ma tańszych godzin. Możliwa jest jedynie niewielka poprawa sprawności. Zalecenia i zmiany planu trafiają tylko do dziennika, bez powiadomień.",
    },
    nl: {
      trim: {
        snapshot: {
          saved: "De instellingen komen overeen met de eerste privékopie. Dit bevestigt geen migratie.",
          changed: "De instellingen of apparaatgegevens verschillen. De eerste kopie is bewaard.",
          missing: "Er is nog geen kopie opgeslagen.",
          unavailable: "De opgeslagen kopie kon niet worden gecontroleerd.",
          unverified: "De bridge of een gekoppelde entiteit kon niet worden geverifieerd.",
        },
        off: "De ingebouwde regeling blijft uit.",
        unchanged: "Je Home Assistant-automatisering is niet gewijzigd.",
        binding_pending: "Versie {version} · {saved} opgeslagen · {defaults} standaardwaarden. Dit voorbeeld bevestigt de apparaatkoppeling niet.",
        conflicting_instances: "Meerdere automatiseringen kunnen deze warmtepomp regelen.",
        no_match: "De opgeslagen automatisering is niet gevonden.",
        unrecognized_source: "De oude automatisering kon niet worden gecontroleerd.",
        unverified_identity: "De automatisering of warmtepomp kon niet worden geverifieerd.",
        unsupported_input: "De opgeslagen invoer wordt niet ondersteund of wijkt af van de geladen instellingen.",
        inconsistent_limits: "Controleer de temperatuurgrenzen.",
      },
      title: "Jouw automatiseringen",
      summary: "{n} gekoppeld",
      updates: "{n} updates",
      review: "Oude automatiseringen bekijken",
      linked: "Gekoppeld aan deze warmtepomp",
      next: "Historische schatting",
      more: "Andere schattingen",
      none: "Er zijn nog geen automatiseringen aan deze warmtepomp gekoppeld.",
      sensorMissing: "De regelgegevens van deze warmtepomp zijn niet beschikbaar.",
      admin: "Een beheerder kan de oude automatiseringen bekijken.",
      loading: "Home Assistant uitlezen…",
      retryInventory: "Inventaris opnieuw ophalen",
      readFailed: "Home Assistant kon deze gegevens niet ophalen.",
      noApply: "De lokale YAML kon niet worden gecontroleerd. Hier wordt niets bijgewerkt.",
      preview: "Voorbeeld",
      previewFooter: "Deze schattingen zijn ter informatie. Bekijk de ingebouwde regeling hierboven.",
      diagnostics: "Diagnose openen",
      view: "Instellingen bekijken",
      native: "Alleen-lezenkopie voor migratie en herstel.",
      inputs: "Huidige invoer",
      potential: "{n} kWh mogelijke besparing volgens het model, niet gemeten.",
      noPotential: "Geen bruikbare historische besparingsschatting.",
      trialDays: "{n} geschikte dagen · {s} beoordeeld.",
      trialOnly: "Alleen een voorbeeld; telt niet mee voor Uitvoeren.",
      otherName: "Automatisering",
      ha: "Een opgeslagen modus geeft geen toestemming voor de ingebouwde regeling.",
      owner: {"manual": "Je regelt de warmtepomp zelf.", "blueprint": "Oude automatiseringen regelen de warmtepomp.", "mixed": "Een oude automatisering en wijzigingen van buitenaf zijn gedetecteerd.", "external": "De regeling is van buiten DCM gewijzigd.", "unknown": "De huidige regeling is onbekend."},
      mode: {"off": "Uit", "advise": "Advies", "ask": "Vragen", "act": "Automatisch", "enabled": "Ingeschakeld"},
      version: {"missing": "Niet geïnstalleerd", "current": "Actueel", "update_available": "Update beschikbaar", "newer": "Nieuwere lokale versie", "unverified": "Niet geverifieerd", "unavailable": "Niet beschikbaar"},
      names: {"room_temp_climate_start_stop": "Kamerregeling", "damped_lwt_comfort_trim": "Comfortcorrectie", "mild_weather_turnover_guard": "Bewaking bij zacht weer", "cheap_hours_preheat": "Slim verwarmen op het juiste uur", "smart_hot_water": "Slim warm water", "solar_boost": "Zonneboost", "learning_phase_guard": "Bewaking leerfase", "p1p2_curve_sync": "Stooklijn synchroniseren", "quiet_hours": "Stille uren"},
      fixedHint: "Bij een vast tarief zijn er geen goedkopere uren. Alleen een kleine rendementswinst is mogelijk. Advies en planwijzigingen staan in het logboek, zonder meldingen.",
    },
    fr: {
      trim: {
        snapshot: {
          saved: "Les paramètres correspondent à la première copie privée. Cela ne confirme pas une migration.",
          changed: "Les paramètres ou l’appareil ont changé. La première copie a été conservée.",
          missing: "Aucune copie enregistrée pour le moment.",
          unavailable: "Impossible de vérifier la copie enregistrée.",
          unverified: "Impossible de vérifier la passerelle ou une entité liée.",
        },
        off: "La régulation intégrée reste désactivée.",
        unchanged: "Votre automatisation Home Assistant n’a pas été modifiée.",
        binding_pending: "Version {version} · {saved} valeurs enregistrées · {defaults} par défaut. Cet aperçu ne confirme pas la liaison avec l’appareil.",
        conflicting_instances: "Plusieurs automatisations pourraient piloter cette pompe à chaleur.",
        no_match: "L’automatisation enregistrée est introuvable.",
        unrecognized_source: "Impossible de vérifier l’ancienne automatisation.",
        unverified_identity: "Impossible de vérifier l’automatisation ou la pompe à chaleur.",
        unsupported_input: "Les paramètres enregistrés sont incompatibles ou diffèrent des paramètres chargés.",
        inconsistent_limits: "Vérifiez les limites de température.",
      },
      title: "Vos automatisations",
      summary: "{n} liées",
      updates: "{n} mises à jour",
      review: "Voir les anciennes automatisations",
      linked: "Liées à cette pompe à chaleur",
      next: "Estimation historique",
      more: "Autres estimations",
      none: "Aucune automatisation n’est encore liée à cette pompe à chaleur.",
      sensorMissing: "Les données de pilotage de cette pompe à chaleur sont indisponibles.",
      admin: "Un administrateur peut consulter les anciennes automatisations.",
      loading: "Lecture de Home Assistant…",
      retryInventory: "Réessayer l’inventaire",
      readFailed: "Home Assistant n’a pas pu fournir ces informations.",
      noApply: "Le YAML local n’a pas pu être vérifié. Aucune mise à jour n’est appliquée ici.",
      preview: "Aperçu",
      previewFooter: "Ces estimations sont indicatives. Consultez les réglages natifs ci-dessus.",
      diagnostics: "Ouvrir les diagnostics",
      view: "Consulter les réglages",
      native: "Copie en lecture seule pour la migration et la restauration.",
      inputs: "Paramètres actuels",
      potential: "{n} kWh d’économie potentielle estimée, pas mesurée.",
      noPotential: "Aucune estimation historique exploitable.",
      trialDays: "{n} jours admissibles · {s} évalués.",
      trialOnly: "Aperçu uniquement ; ne compte pas pour le mode Action.",
      otherName: "Automatisation",
      ha: "Le mode enregistré ne donne aucune autorisation de commande native.",
      owner: {"manual": "Vous pilotez la pompe à chaleur.", "blueprint": "D’anciennes automatisations pilotent la pompe à chaleur.", "mixed": "Une ancienne automatisation et des changements externes ont été détectés.", "external": "Le pilotage a été modifié hors de DCM.", "unknown": "Le pilotage actuel est inconnu."},
      mode: {"off": "Désactivé", "advise": "Conseil", "ask": "Demander", "act": "Automatique", "enabled": "Activé"},
      version: {"missing": "Non installé", "current": "À jour", "update_available": "Mise à jour disponible", "newer": "Version locale plus récente", "unverified": "Non vérifié", "unavailable": "Indisponible"},
      names: {"room_temp_climate_start_stop": "Démarrage / arrêt sur la température ambiante", "damped_lwt_comfort_trim": "Ajustement confort", "mild_weather_turnover_guard": "Protection par temps doux", "cheap_hours_preheat": "Chauffer au bon moment", "smart_hot_water": "Eau chaude intelligente", "solar_boost": "Boost solaire", "learning_phase_guard": "Protection de l’apprentissage", "p1p2_curve_sync": "Synchronisation de la courbe de chauffe", "quiet_hours": "Heures silencieuses"},
      fixedHint: "Un tarif fixe n’a pas d’heures moins chères. Seul un faible gain de rendement est possible. Les conseils et modifications du plan restent dans le journal, sans notification.",
    },
    it: {
      trim: {
        snapshot: {
          saved: "Le impostazioni corrispondono alla prima copia privata. Questo non conferma la migrazione.",
          changed: "Le impostazioni o i dati del dispositivo sono cambiati. La prima copia è stata conservata.",
          missing: "Nessuna copia salvata.",
          unavailable: "Impossibile verificare la copia salvata.",
          unverified: "Impossibile verificare il bridge o un’entità collegata.",
        },
        off: "Il controllo integrato resta disattivato.",
        unchanged: "La tua automazione Home Assistant non è stata modificata.",
        binding_pending: "Versione {version} · {saved} valori salvati · {defaults} predefiniti. Questa anteprima non conferma il collegamento al dispositivo.",
        conflicting_instances: "Più automazioni potrebbero controllare questa pompa di calore.",
        no_match: "Automazione salvata non trovata.",
        unrecognized_source: "Impossibile verificare la vecchia automazione.",
        unverified_identity: "Impossibile verificare l’automazione o la pompa di calore.",
        unsupported_input: "I valori salvati non sono supportati o differiscono dalle impostazioni caricate.",
        inconsistent_limits: "Controlla i limiti di temperatura.",
      },
      title: "Le tue automazioni",
      summary: "{n} collegate",
      updates: "{n} aggiornamenti",
      review: "Vedi le vecchie automazioni",
      linked: "Collegate a questa pompa di calore",
      next: "Stima storica",
      more: "Altre stime",
      none: "Nessuna automazione è ancora collegata a questa pompa di calore.",
      sensorMissing: "I dati di controllo di questa pompa di calore non sono disponibili.",
      admin: "Un amministratore può consultare le vecchie automazioni.",
      loading: "Lettura di Home Assistant…",
      retryInventory: "Riprova a caricare l’inventario",
      readFailed: "Home Assistant non ha potuto fornire queste informazioni.",
      noApply: "Impossibile verificare lo YAML locale. Qui non viene applicato alcun aggiornamento.",
      preview: "Anteprima",
      previewFooter: "Queste stime sono indicative. Controlla le impostazioni native qui sopra.",
      diagnostics: "Apri la diagnostica",
      view: "Controlla le impostazioni",
      native: "Copia di sola lettura per migrazione e ripristino.",
      inputs: "Parametri attuali",
      potential: "{n} kWh di risparmio potenziale stimato, non misurato.",
      noPotential: "Nessuna stima storica utilizzabile.",
      trialDays: "{n} giorni idonei · {s} valutati.",
      trialOnly: "Solo anteprima; non conta per la modalità Azione.",
      otherName: "Automazione",
      ha: "La modalità salvata non autorizza il controllo nativo.",
      owner: {"manual": "Controlli tu la pompa di calore.", "blueprint": "Le vecchie automazioni controllano la pompa di calore.", "mixed": "Sono stati rilevati una vecchia automazione e cambiamenti esterni.", "external": "Il controllo è stato modificato fuori da DCM.", "unknown": "Il controllo attuale non è noto."},
      mode: {"off": "Disattivato", "advise": "Consiglio", "ask": "Chiedi", "act": "Automatico", "enabled": "Attivo"},
      version: {"missing": "Non installato", "current": "Aggiornato", "update_available": "Aggiornamento disponibile", "newer": "Versione locale più recente", "unverified": "Non verificato", "unavailable": "Non disponibile"},
      names: {"room_temp_climate_start_stop": "Avvio / arresto su temperatura ambiente", "damped_lwt_comfort_trim": "Correzione comfort", "mild_weather_turnover_guard": "Protezione per clima mite", "cheap_hours_preheat": "Riscaldamento al momento giusto", "smart_hot_water": "Acqua calda intelligente", "solar_boost": "Boost solare", "learning_phase_guard": "Protezione fase di apprendimento", "p1p2_curve_sync": "Sincronizzazione curva climatica", "quiet_hours": "Ore silenziose"},
      fixedHint: "Con una tariffa fissa non ci sono ore più economiche. È possibile solo un piccolo guadagno di efficienza. Consigli e modifiche del piano restano nel registro, senza notifiche.",
    },
    de: {
      trim: {
        snapshot: {
          saved: "Die Einstellungen entsprechen der ersten privaten Kopie. Das bestätigt die Migration nicht.",
          changed: "Die Einstellungen oder Gerätedaten haben sich geändert. Die erste Kopie wurde aufbewahrt.",
          missing: "Keine gespeicherte Kopie.",
          unavailable: "Die gespeicherte Kopie kann nicht geprüft werden.",
          unverified: "Die Bridge oder eine verknüpfte Entität kann nicht geprüft werden.",
        },
        off: "Die integrierte Steuerung bleibt ausgeschaltet.",
        unchanged: "Deine Home-Assistant-Automation wurde nicht geändert.",
        binding_pending: "Version {version} · {saved} gespeicherte Werte · {defaults} Standardwerte. Diese Vorschau bestätigt nicht die Verbindung zum Gerät.",
        conflicting_instances: "Mehrere Automationen könnten diese Wärmepumpe steuern.",
        no_match: "Gespeicherte Automation nicht gefunden.",
        unrecognized_source: "Die alte Automation kann nicht geprüft werden.",
        unverified_identity: "Automation oder Wärmepumpe können nicht geprüft werden.",
        unsupported_input: "Die gespeicherten Werte werden nicht unterstützt oder weichen von den geladenen Einstellungen ab.",
        inconsistent_limits: "Prüfe die Temperaturgrenzen.",
      },
      title: "Deine Automationen",
      summary: "{n} verknüpft",
      updates: "{n} Aktualisierungen",
      review: "Alte Automationen ansehen",
      linked: "Mit dieser Wärmepumpe verknüpft",
      next: "Historische Schätzung",
      more: "Weitere Schätzungen",
      none: "Noch ist keine Automation mit dieser Wärmepumpe verknüpft.",
      sensorMissing: "Die Steuerungsdaten dieser Wärmepumpe sind nicht verfügbar.",
      admin: "Ein Administrator kann die alten Automationen einsehen.",
      loading: "Home Assistant wird gelesen…",
      retryInventory: "Inventar erneut laden",
      readFailed: "Home Assistant konnte diese Informationen nicht liefern.",
      noApply: "Das lokale YAML kann nicht geprüft werden. Hier wird keine Aktualisierung angewendet.",
      preview: "Vorschau",
      previewFooter: "Diese Schätzungen sind Richtwerte. Prüfe die nativen Einstellungen oben.",
      diagnostics: "Diagnose öffnen",
      view: "Einstellungen prüfen",
      native: "Nur lesbare Kopie für Migration und Wiederherstellung.",
      inputs: "Aktuelle Parameter",
      potential: "{n} kWh geschätzte mögliche Einsparung, nicht gemessen.",
      noPotential: "Keine verwertbare historische Schätzung.",
      trialDays: "{n} geeignete Tage · {s} bewertet.",
      trialOnly: "Nur Vorschau; zählt nicht für den Modus Handeln.",
      otherName: "Automation",
      ha: "Der gespeicherte Modus gibt die native Steuerung nicht frei.",
      owner: {"manual": "Du steuerst die Wärmepumpe.", "blueprint": "Alte Automationen steuern die Wärmepumpe.", "mixed": "Eine alte Automation und externe Änderungen wurden erkannt.", "external": "Die Steuerung wurde außerhalb von DCM geändert.", "unknown": "Die aktuelle Steuerung ist nicht bekannt."},
      mode: {"off": "Aus", "advise": "Beraten", "ask": "Fragen", "act": "Automatisch", "enabled": "Aktiv"},
      version: {"missing": "Nicht installiert", "current": "Aktuell", "update_available": "Aktualisierung verfügbar", "newer": "Neuere lokale Version", "unverified": "Nicht geprüft", "unavailable": "Nicht verfügbar"},
      names: {"room_temp_climate_start_stop": "Start / Stopp nach Raumtemperatur", "damped_lwt_comfort_trim": "Komfortkorrektur", "mild_weather_turnover_guard": "Schutz bei mildem Wetter", "cheap_hours_preheat": "Zum richtigen Zeitpunkt heizen", "smart_hot_water": "Intelligentes Warmwasser", "solar_boost": "Solar-Boost", "learning_phase_guard": "Schutz der Lernphase", "p1p2_curve_sync": "Abgleich der Heizkurve", "quiet_hours": "Ruhezeiten"},
      fixedHint: "Bei einem Festtarif gibt es keine günstigeren Stunden. Nur ein kleiner Effizienzgewinn ist möglich. Empfehlungen und Planänderungen bleiben ohne Benachrichtigung im Protokoll.",
    },
  };
  const parity = {
    en: ["Review what is enabled and what is in Advise.", "Review all updates ({n})", "1 suggestion", "Collapsed",
      "This automation is off", "Efficiency shows performance and history", "Version review", "Metadata only", "Configured mode"],
    pl: ["Sprawdź, co jest włączone, a co tylko doradza.", "Sprawdź wszystkie aktualizacje ({n})", "1 sugestia", "Zwinięte",
      "Ta automatyzacja jest wyłączona", "Karta Sprawność pokazuje wydajność i historię", "Sprawdzenie wersji", "Tylko metadane", "Ustawiony tryb"],
    nl: ["Bekijk wat actief is en wat op advies wacht.", "Alle updates bekijken ({n})", "1 suggestie", "Ingeklapt",
      "Automatisering is uitgeschakeld", "Rendement toont prestaties en historie", "Updates controleren", "Alleen versiegegevens", "Ingestelde modus"],
    fr: ["Voyez ce qui est activé et ce qui reste en mode Conseil.", "Voir toutes les mises à jour ({n})", "1 suggestion", "Replié",
      "Cette automatisation est désactivée", "Rendement affiche les performances et l’historique", "Vérifier les versions", "Métadonnées seulement", "Mode configuré"],
    it: ["Vedi cosa è attivo e cosa resta in modalità Consiglio.", "Vedi tutti gli aggiornamenti ({n})", "1 suggerimento", "Compresso",
      "Questa automazione è disattivata", "Rendimento mostra prestazioni e cronologia", "Controlla le versioni", "Solo metadati", "Modalità configurata"],
    de: ["Sieh, was aktiv ist und was im Modus Beraten bleibt.", "Alle Aktualisierungen ansehen ({n})", "1 Hinweis", "Komprimiert",
      "Diese Automation ist deaktiviert", "Leistung zeigt Leistung und Verlauf", "Versionen prüfen", "Nur Metadaten", "Eingestellter Modus"],
  };
  const COMMISSIONING_GUIDE = "https://github.com/elRadix/daikin_cycle_ml/blob/c0f08043ef213c52ceab6e836da8c5d26b1c2d28/docs/roadmap/NC_COMMISSIONING.md#automatic-checks-in-planner--control";
  const TRIM = "damped_lwt_comfort_trim";
  const ACTIVE_PHASES = ["active", "sending", "held", "returning"];
  const FUNCTIONS = [TRIM, "smart_hot_water", "solar_boost", "cheap_hours_preheat", "room_temp_climate_start_stop",
    "mild_weather_turnover_guard", "learning_phase_guard", "p1p2_curve_sync", "quiet_hours"];
  /* What a pause can hold; the same list as HOURS in native_pause.py. Comfort trim has its own stop. */
  const WAITS = ["smart_hot_water", "room_temp_climate_start_stop", "mild_weather_turnover_guard", "quiet_hours", "solar_boost", "cheap_hours_preheat"];
  const setupText = {
    en: ["Set up built-in functions", "Planner & Control", "Native advice",
      "Choose a function", "Open a function to adjust its advice. Live control is authorized separately.",
      "View settings", "Back to Control", "Older automations", "Linked to this heat pump", "Advisory settings copied and backed up",
      "Some connections still need confirmation", "Waiting for a safe handoff", "No safe handoff has been confirmed. This status does not show who is controlling the heat pump.",
      "New installation?", "Nothing to import. Choose a function and start with advice.", "Handoff confirmed",
      "Handoff or recovery in progress", "Status unavailable"],
    pl: ["Skonfiguruj wbudowane funkcje", "Planner i sterowanie", "Zalecenia wbudowane",
      "Wybierz funkcję", "Otwórz funkcję, aby zmienić jej zalecenia. Na rzeczywiste sterowanie zezwalasz osobno.",
      "Pokaż ustawienia", "Wróć do sterowania", "Starsze automatyzacje", "Połączone z tą pompą ciepła", "Ustawienia zaleceń skopiowane i zabezpieczone kopią",
      "Niektóre połączenia wymagają jeszcze potwierdzenia", "Oczekiwanie na bezpieczne przejęcie", "Nie potwierdzono bezpiecznego przejęcia. Ten stan nie pokazuje, kto steruje pompą ciepła.",
      "Nowa instalacja?", "Nie ma nic do zaimportowania. Wybierz funkcję i zacznij od zaleceń.", "Przejęcie potwierdzone",
      "Trwa przejęcie lub przywracanie", "Stan niedostępny"],
    nl: ["Ingebouwde functies instellen", "Planner & regeling", "Ingebouwd advies",
      "Kies een functie", "Open een functie om het advies in te stellen. Toestemming voor bediening staat daar los van.",
      "Instellingen bekijken", "Terug naar Regeling", "Oude automatiseringen", "Gekoppeld aan deze warmtepomp", "Adviesinstellingen en back-up opgeslagen",
      "Sommige koppelingen zijn nog niet bevestigd", "Wacht op veilige overdracht", "Er is geen veilige overdracht bevestigd. Deze status zegt niet wie de warmtepomp aanstuurt.",
      "Nieuwe installatie?", "Je hoeft niets te importeren. Kies een functie en begin met advies.", "Overdracht bevestigd",
      "Overdracht of herstel bezig", "Status niet beschikbaar"],
    fr: ["Configurer les fonctions intégrées", "Planificateur et pilotage", "Conseils intégrés",
      "Choisir une fonction", "Ouvrez une fonction pour régler ses conseils. La commande exige une autorisation distincte.",
      "Voir les réglages", "Retour au pilotage", "Anciennes automatisations", "Associés à cette pompe à chaleur", "Conseils copiés et sauvegardés",
      "Certaines associations restent à confirmer", "En attente d’un transfert sûr", "Aucun transfert sûr n’est confirmé. Cet état n’indique pas qui commande la pompe à chaleur.",
      "Nouvelle installation ?", "Rien à importer. Choisissez une fonction et commencez par le mode Conseil.", "Transfert confirmé",
      "Transfert ou restauration en cours", "État indisponible"],
    it: ["Configura le funzioni integrate", "Pianificazione e controllo", "Consigli integrati",
      "Scegli una funzione", "Apri una funzione per impostare i consigli. Il controllo richiede un’autorizzazione separata.",
      "Vedi impostazioni", "Torna a Controllo", "Vecchie automazioni", "Collegati a questa pompa di calore", "Impostazioni dei consigli copiate e salvate",
      "Alcuni collegamenti restano da confermare", "In attesa di un passaggio sicuro", "Non è stato confermato un passaggio sicuro. Questo stato non indica chi controlla la pompa di calore.",
      "Nuova installazione?", "Non occorre importare nulla. Scegli una funzione e inizia dai consigli.", "Passaggio confermato",
      "Passaggio o ripristino in corso", "Stato non disponibile"],
    de: ["Integrierte Funktionen einrichten", "Planung und Steuerung", "Integrierte Empfehlungen",
      "Wähle eine Funktion", "Öffne eine Funktion, um die Empfehlungen einzustellen. Die Steuerung braucht eine separate Freigabe.",
      "Einstellungen ansehen", "Zurück zu Steuerung", "Alte Automationen", "Mit dieser Wärmepumpe verknüpft", "Empfehlungseinstellungen kopiert und gespeichert",
      "Einige Verknüpfungen sind noch zu bestätigen", "Warte auf einen sicheren Übergang", "Ein sicherer Übergang wurde nicht bestätigt. Dieser Status sagt nicht, wer die Wärmepumpe steuert.",
      "Neue Installation?", "Nichts zu importieren. Wähle eine Funktion und beginne mit den Empfehlungen.", "Übergang bestätigt",
      "Übergang oder Wiederherstellung läuft", "Status nicht verfügbar"],
  };
  const setupStyle = `<style>
    .pc-setup-title,.pc-setup-grid{display:grid;gap:14px}
    .pc-setup-title{grid-template-columns:minmax(0,1fr) auto;align-items:center;margin-bottom:4px}
    .pc-setup-title .pc-chip{max-width:none;white-space:nowrap}
    .pc-setup-title h3,.pc-setup-box h4{margin:0 0 4px}
    .pc-setup-title p,.pc-setup-box p{margin:0;color:var(--secondary-text-color);line-height:1.45}
    .pc-setup-grid{grid-template-columns:minmax(0,1.4fr) minmax(0,1fr)}
    .pc-setup-grid.pc-one{grid-template-columns:minmax(0,1fr)}
    .pc-setup-box{border:1px solid var(--divider-color,#dce7ef);border-radius:13px;padding:13px;min-width:0}
    .pc-hero a:not(.pc-action){color:var(--primary-color,#057bac);text-decoration:underline}
    .pc-health [data-trim-advice]{border-bottom:1px solid var(--divider-color,#aaa);padding-bottom:8px;margin-bottom:10px}
    .pc-health [data-trim-advice] h4{font-size:1.13em}
    .pc-health input{vertical-align:middle;accent-color:var(--primary-color,#057bac)}
    .pc-health dl{display:grid;grid-template-columns:repeat(auto-fit,minmax(min(126px,100%),1fr));gap:10px;margin:6px 0}
    .pc-health dt{font-size:.87em;color:var(--secondary-text-color);line-height:1.45}
    .pc-health dd{font-weight:600;margin:2px 0;overflow-wrap:anywhere}
    .pc-health summary{cursor:pointer;padding:7px 0;font-weight:600}
    .pc-setup-grid ul{margin:8px 0 0}
    .pc-setup-grid .pc-versions li{flex-wrap:wrap}
    .pc-setup-grid .pc-versions details{font-size:.92em;overflow-wrap:anywhere}
    .pc-setup-grid .pc-versions summary{color:var(--primary-color,#057bac);cursor:pointer;padding:4px 0}
    .pc-setup-grid .pc-versions details a{color:var(--primary-color,#057bac)}
    .pc-setup-grid .pc-versions li{align-items:flex-start;padding:11px}
    .pc-setup-grid .pc-versions li .pc-grow{min-width:110px}
    .pc-setup-grid .pc-versions li .pc-grow b{font-size:1em}
    .pc-setup-grid .pc-versions li .pc-gear{flex:0 0 44px;width:44px;height:44px;margin:-8px -8px -8px 0;padding:0;display:grid;place-items:center;border:0;border-radius:50%;background:none;color:var(--secondary-text-color);cursor:pointer}
    .pc-setup-grid .pc-versions li .pc-gear svg{width:20px;height:20px}
    .pc-setup-grid .pc-versions li .pc-gear:hover,.pc-setup-grid .pc-versions li .pc-gear:focus-visible{color:var(--primary-color,#057bac);background:color-mix(in srgb,currentColor 12%,transparent)}
    .pc-setup-grid .pc-versions .pc-todo{color:var(--primary-text-color);border-inline-start:3px solid #df9116;padding-inline-start:7px;margin-top:6px}
    .pc-setup-grid .pc-versions [data-pc-resume]{margin-top:8px;border:1px solid var(--secondary-text-color,#5f6b76)}
    .pc-foot{flex:1 0 100%;margin-top:-6px;display:flex;flex-wrap:wrap;gap:4px 12px;align-items:center}
    .pc-foot details{flex:1 1 130px;min-width:0}
    .pc-foot details[open]{flex-basis:100%}
    .pc-foot details small{display:block;margin-top:5px}
    .pc-foot summary{min-height:36px;align-content:center}
    .pc-setup-aside{display:grid;gap:12px;align-content:start}
    .pc-setup-aside ol{margin:9px 0 0;padding-inline-start:18px;display:grid;gap:7px}
    .pc-setup-aside li::marker{color:var(--primary-color,#057bac)}
    .pc-setup-back{justify-self:start}
    @container (max-width:620px){.pc-setup-grid,.pc-setup-title{grid-template-columns:minmax(0,1fr)}.pc-setup-title .pc-chip{justify-self:start}}
    :host(.hw-narrow) .pc-setup-grid{grid-template-columns:minmax(0,1fr)}
  </style>`;
  const nativeText = {
    en: {
      title: "Native control", mode: "Effective mode", unknown: "Not verified",
      off: "DCM is not issuing native commands. Existing automations keep their own settings.",
      active: "A supervised Comfort Trim trial is attached. This does not grant automatic control.",
      missing: "The Control sensor has no verified native status for this installation.",
      recover: "A control transition or recovery still needs confirmation. Do not retry blindly.",
      unqualified: "The connection and safe return have not been independently confirmed.",
      current: "This trial still requires fresh evidence for each step.",
      pending: "Live installation data is not available yet.",
      approvals: "Approvals", noApproval: "No native approval available from Planner.",
      externalApproval: "Review and confirm in the commissioning card. Pending requests are not reported here.",
      features: "Functions", noFunctions: "No function has a verified native or linked status yet.",
      nativeOwner: "Controlled by DCM", sourceUnknown: "No connection chosen yet",
      legacyOwner: "Older automation · {n} enabled", matched: "Installed function recognized",
      legacy: "Older automations", guide: "Read the commissioning guide ↗",
      other: "Other functions", notQualified: "Not available for native control",
    },
    pl: {
      title: "Sterowanie wbudowane", mode: "Rzeczywisty tryb", unknown: "Niezweryfikowane",
      off: "DCM nie wysyła własnych poleceń. Istniejące automatyzacje zachowują swoje ustawienia.",
      active: "Trwa nadzorowana próba korekty komfortu. Nie daje ona zgody na sterowanie automatyczne.",
      missing: "Czujnik Sterowanie nie ma zweryfikowanego stanu tej instalacji.",
      recover: "Zmiana sterowania lub przywrócenie wymaga jeszcze potwierdzenia. Nie powtarzaj polecenia bez sprawdzenia.",
      unqualified: "Połączenie i bezpieczny powrót nie zostały niezależnie potwierdzone.",
      current: "Ta próba nadal wymaga nowych odczytów na każdym etapie.",
      pending: "Bieżące dane instalacji nie są jeszcze dostępne.",
      approvals: "Zgody", noApproval: "W karcie Planner nie ma prośby do zatwierdzenia.",
      externalApproval: "Sprawdź i potwierdź w karcie uruchamiania. Oczekujące prośby nie są tu pokazywane.",
      features: "Funkcje", noFunctions: "Żadna funkcja nie ma jeszcze zweryfikowanego stanu.",
      nativeOwner: "Steruje DCM", sourceUnknown: "Nie wybrano jeszcze połączenia",
      legacyOwner: "Starsza automatyzacja · włączone: {n}", matched: "Rozpoznano zainstalowaną funkcję",
      legacy: "Starsze automatyzacje", guide: "Przeczytaj instrukcję uruchamiania ↗",
      other: "Inne funkcje", notQualified: "Niedostępne dla sterowania wbudowanego",
    },
    nl: {
      title: "Native regeling", mode: "Effectieve modus", unknown: "Niet geverifieerd",
      off: "DCM stuurt geen native opdrachten. Bestaande automatiseringen behouden hun instellingen.",
      active: "Er loopt een begeleide Comfortcorrectie-proef. Dit geeft geen toestemming voor automatische regeling.",
      missing: "De regelsensor heeft geen geverifieerde native status voor deze installatie.",
      recover: "Een overdracht of herstel moet nog worden bevestigd. Probeer niet blind opnieuw.",
      unqualified: "De koppeling en het veilig terugzetten zijn niet onafhankelijk bevestigd.",
      current: "Voor elke stap van deze proef blijft actuele bevestiging nodig.",
      pending: "Actuele installatiegegevens zijn nog niet beschikbaar.",
      approvals: "Goedkeuringen", noApproval: "Vanuit Planner is geen native goedkeuring beschikbaar.",
      externalApproval: "Gebruik de inbedrijfstellingskaart voor controle en bevestiging. Openstaande aanvragen staan hier niet.",
      features: "Functies", noFunctions: "Er is nog geen functie met een geverifieerde native of gekoppelde status.",
      nativeOwner: "Geregeld door DCM", sourceUnknown: "Nog geen verbinding gekozen",
      legacyOwner: "Oude automatisering · {n} ingeschakeld", matched: "Geïnstalleerde functie herkend",
      legacy: "Oude automatiseringen", guide: "Lees de gids voor inbedrijfstelling ↗",
      other: "Overige functies", notQualified: "Niet beschikbaar voor native regeling",
    },
    fr: {
      title: "Pilotage intégré", mode: "Mode effectif", unknown: "Non vérifié",
      off: "DCM n’envoie pas de commande intégrée. Les automatisations existantes conservent leurs réglages.",
      active: "Un essai supervisé de correction du confort est rattaché. Cela n’autorise pas le pilotage automatique.",
      missing: "Le capteur de pilotage ne fournit pas de statut intégré vérifié pour cette installation.",
      recover: "Un transfert ou une restauration reste à confirmer. Ne relancez pas la commande à l’aveugle.",
      unqualified: "Le lien et la restauration sûre n’ont pas été confirmés indépendamment.",
      current: "Chaque étape de cet essai exige des données récentes.",
      pending: "Les données actuelles de l’installation ne sont pas encore disponibles.",
      approvals: "Approbations", noApproval: "Aucune approbation du pilotage intégré disponible dans le Planificateur.",
      externalApproval: "Vérifiez et confirmez dans la carte de mise en service. Les demandes en attente ne sont pas affichées ici.",
      features: "Fonctions", noFunctions: "Aucune fonction n’a encore un statut intégré ou associé vérifié.",
      nativeOwner: "Piloté par DCM", sourceUnknown: "Aucune liaison choisie",
      legacyOwner: "Ancienne automatisation · {n} activée(s)", matched: "Fonction installée reconnue",
      legacy: "Anciennes automatisations", guide: "Lire le guide de mise en service ↗",
      other: "Autres fonctions", notQualified: "Non disponible pour le pilotage intégré",
    },
    it: {
      title: "Controllo integrato", mode: "Modalità effettiva", unknown: "Non verificato",
      off: "DCM non invia comandi integrati. Le automazioni esistenti conservano le proprie impostazioni.",
      active: "È collegata una prova supervisionata di correzione comfort. Questo non autorizza il controllo automatico.",
      missing: "Il sensore di controllo non fornisce uno stato integrato verificato per questa installazione.",
      recover: "Un passaggio di controllo o un ripristino attende conferma. Non ripetere il comando alla cieca.",
      unqualified: "Il collegamento e il ripristino sicuro non sono stati confermati in modo indipendente.",
      current: "Per ogni fase della prova servono riscontri aggiornati.",
      pending: "I dati attuali dell’installazione non sono ancora disponibili.",
      approvals: "Approvazioni", noApproval: "Nessuna approvazione del controllo integrato disponibile nel Pianificatore.",
      externalApproval: "Controlla e conferma nella scheda di messa in servizio. Le richieste in sospeso non sono visibili qui.",
      features: "Funzioni", noFunctions: "Nessuna funzione ha ancora uno stato integrato o associato verificato.",
      nativeOwner: "Gestito da DCM", sourceUnknown: "Nessun collegamento scelto",
      legacyOwner: "Vecchia automazione · {n} attiva/e", matched: "Funzione installata riconosciuta",
      legacy: "Vecchie automazioni", guide: "Leggi la guida alla messa in servizio ↗",
      other: "Altre funzioni", notQualified: "Non disponibile per il controllo integrato",
    },
    de: {
      title: "Integrierte Steuerung", mode: "Tatsächlicher Modus", unknown: "Nicht geprüft",
      off: "DCM sendet keine integrierten Befehle. Bestehende Automationen behalten ihre Einstellungen.",
      active: "Ein überwachter Test der Komfortkorrektur ist verknüpft. Das gibt die automatische Steuerung nicht frei.",
      missing: "Der Steuerungssensor liefert für diese Installation keinen geprüften integrierten Status.",
      recover: "Ein Steuerungsübergang oder eine Wiederherstellung wartet auf Bestätigung. Wiederhole den Befehl nicht blind.",
      unqualified: "Verknüpfung und sichere Wiederherstellung wurden nicht unabhängig bestätigt.",
      current: "Jede Testphase braucht aktuelle Rückmeldungen.",
      pending: "Die aktuellen Daten der Installation sind noch nicht verfügbar.",
      approvals: "Freigaben", noApproval: "Im Planer sind keine Freigaben für die integrierte Steuerung verfügbar.",
      externalApproval: "Prüfe und bestätige in der Inbetriebnahmekarte. Offene Anfragen sind hier nicht sichtbar.",
      features: "Funktionen", noFunctions: "Noch keine Funktion hat einen geprüften integrierten oder verknüpften Status.",
      nativeOwner: "Von DCM verwaltet", sourceUnknown: "Noch keine Verbindung gewählt",
      legacyOwner: "Alte Automation · {n} aktiv", matched: "Installierte Funktion erkannt",
      legacy: "Alte Automationen", guide: "Anleitung zur Inbetriebnahme lesen ↗",
      other: "Weitere Funktionen", notQualified: "Nicht verfügbar für die integrierte Steuerung",
    },
  };
  const GLYPH = {
    moon: "M20 15a9 9 0 0 1-11-11 9 9 0 1 0 11 11Z",
    house: "M3 10l9-7 9 7v10H3z m6 10v-6h6v6",
    water: "M12 2C10 6 6 10 6 15a6 6 0 0 0 12 0c0-5-4-9-6-13zm-3 13c0 1 1 3 2 3",
    sun: "M12 2v2m0 16v2M2 12h2m16 0h2M5 5l1 1m12 12 1 1M5 19l1-1M18 6l1-1M12 7a5 5 0 1 0 0 10 5 5 0 0 0 0-10",
    bolt: "M13 2 5 14h6l-1 8 9-12h-6z",
  };
  const glyph = (id) => {
    const key = id === "quiet_hours" ? "moon" : id === "smart_hot_water" ? "water" : id === "solar_boost" ? "sun" : id === "cheap_hours_preheat" ? "bolt" : "house";
    return `<span class="pc-glyph" aria-hidden="true"><svg width="17" height="17" viewBox="0 0 24 24" fill="none" stroke="currentColor"
      stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round"><path d="${GLYPH[key]}"/></svg></span>`;
  };
  const statusOf = (state) => state && ["manual", "blueprint", "mixed", "external", "native", "native_ready", "native_wait", "native_blocked"].includes(state) ? state : "unknown";
  const get = (o, key) => o && Object.hasOwn(o, key) ? o[key] : undefined;
  const deviceNames = {
    en:["Controlled via ","no active control"],
    pl:["Sterowanie przez ","brak aktywnego sterowania"],
    nl:["Aangestuurd via ","geen actieve aansturing"],
    fr:["Piloté via ","aucune commande active"],
    it:["Controllo tramite ","nessun controllo attivo"],
    de:["Gesteuert über ","keine aktive Steuerung"]
  };
  function adapterLabel(lang, state, id, active) {
    const [via, inactive] = deviceNames[lang] || deviceNames.en;
    const names = {onecta:"Onecta",p1p2:"P1/P2",espaltherma_v2:"ESPAltherma v2",ha:"Home Assistant"};
    const name = get(names,get(state?.backends,id));
    const links = get(state?.connections,id);
    const connected = Array.isArray(links) ? links.map(key=>get(names,key)).filter(Boolean).join(" / ") : "";
    return name ? (active ? via+name : name+" · "+inactive) : connected ? connected+" · "+inactive : "";
  }
  const manager = () => window.DCMBlueprintManager;

  const routes = {
    "en": {
      "judging": "Stays on advice until DCM could judge one of its own suggestions. That takes a suitable moment first. You don't have to do anything.",
      "requirements": "Stays on advice: a sensor, measurement or connection it needs is still missing. Check its settings.",
      "advice_only": "This function only gives advice. Choose Ask or Automatic in its settings to let it control.",
      "schedule_unconfirmed": "Smart hot water wants to move the Onecta schedule, but Onecta cannot confirm it here. In the Daikin Onecta integration, enable the button “Refresh” and the schedule selection of the tank (version 6.2 or newer). Or choose “Extra reheat besides the schedule”.",
      "p1p2_step": "P1/P2 can work on its own once DCM has seen your heat pump act on it. Change the water offset by 1 K on the heat pump’s own control, wait 3 minutes, and put it back. Do this while it heats. DCM only watches.",
      "quota_unknown": "Daikin allows a limited number of calls per day. DCM moves a hot-water time only when it knows that enough calls are left to put your own time back. In Home Assistant, open the Daikin Onecta integration and enable the sensor “Rate limit remaining day”.",
      "cloud_check": "Smart hot water first fetches the latest schedule from Daikin, so a change you made in the app is never overwritten. This takes a minute or two.",
      "tank_curve": "ESPAltherma remembers an older hot-water curve than the one your heat pump uses now. After a run it would put that older curve back. In ESPAltherma, press “Restore the unit’s curve” once, then set your own curve on the heat pump again. DCM can set the tank temperature after that.",
      "tank_memory": "DCM may only set a tank temperature that disappears by itself. In ESPAltherma open Settings → Experimental and turn on “Keep the targets in the unit’s working memory only”. The memory of your heat pump is then never written.",
      "function_running": "Another DCM function already controls the heating. This one waits until you turn that off.",
      "weather": "The heat pump sets the tank temperature from the outdoor temperature and ignores a fixed target. Use hot-water boost.",
      "connect": "Not connected yet. Open Configure → Main and backup controller → Connect a controller.",
      "no_control": "No compatible control found. Check the adapter and operation.",
      "missing": "No independent sensor. Continue with advice or check another adapter.",
      "ambiguous": "Several sensors match. Check for duplicate devices.",
      "stale": "Report older than 120 s. Wait for a new device report.",
      "unavailable": "Reading unavailable. Check the adapter connection.",
      "untrusted": "Origin unverified. Wait for a direct device report.",
      "zone": "Check the main zone, operating mode or tank.",
      "owner": "Another installation owns this route. Review ownership before switching.",
      "budget": "Check the bridge write budget and reserve for return.",
      "mismatch": "Setting and report disagree. Check the device locally.",
      "unsupported": "Unsupported operation. Choose a different function.",
      "unverified": "Connection unverified. Check the adapter and device.",
      "review": "Ready for review only. No control granted.",
      "changed": "Connection changed. Review it again.",
      "waiting": "Waiting for verified measurements.",
      "details": "More info",
      "open": "Check connections",
      "help": "Setup guide",
      "learning": "Learning in progress. Wait for valid heating observations.",
      "recovery": "Return pending. Verify the original setting locally before resuming.",
      "pair": "No unique feedback sensor. Check connections for missing or duplicate reports.",
      "health": "Installation status",
      "advice": "Advice",
      "disabled": "Legacy automation disabled",
      "pause": "Review which Home Assistant automations may pause. No heat-pump target is needed.",
      "schedule": "Review the Onecta tank schedule. A boost is a different operation.",
      "monitor": "Monitoring",
      "active": "Receiving data",
      "unknown": "Unverified",
      "control": "Control mode",
      "history": "Finalized days",
      "heating": "Building · heating days",
      "observation": "Comfort Trim observation",
      "waiting_period": "Observation days begin with the first valid measurement. Stored measurements count too, and changing settings or controllers loses none.",
      "adviceOnly": "Advice only",
      "keepAdvice": "DCM makes no adjustments. Keep using advice while you check connections.",
      "onectaOffset": "Onecta needs a separate offset reading in K, or the main-zone deviation from a reviewed P1/P2 bridge on the same heat pump. Leave the field empty if only the writable number appears. ESPAltherma’s water setpoint (°C) also moves with the weather and cannot verify this offset.",
      "noHistory": "No observation history available.",
      "age": "Report age",
      "compare": "The report is too old or differs from the setting. Wait for a new reading and compare both values.",
      "past": "Days from stored measurements",
      "not_started": "Not started. Waiting for the first valid measurement.",
      "collecting": "Collecting",
      "paused": "Paused until a valid heating observation",
      "complete": "Observation period complete",
      "scope": "Restarted after the heat pump or a main sensor changed",
      "since": "Started",
      "last": "Last valid reading",
      "score": "Advice evaluated",
      "backtest": "Historical check",
      "ok": "Passed",
      "pending": "Pending",
      "permission": "Finishing observation never grants control. Approval is separate.",
      "before": "Original",
      "wanted": "Requested change",
      "confirmed": "Device confirmed",
      "restore": "Return target",
      "routes": "Connections to review",
      "caution": "Check the pump and zone. Detection does not authorize control or change your preferred connection.",
      "room": "Room control",
      "space": "Space heating on/off",
      "quiet": "Quiet mode",
      "offset": "Heating offset",
      "water": "Hot water",
      "heat": "Heating target",
      "legacy": "Imported settings from 1.5.3 can be reviewed. Linked automatic control requires verified 1.9.3 settings. Keep the old automation disabled."
    },
    "pl": {
      "judging": "Pozostaje przy zaleceniach, dopóki DCM nie oceni jednej ze swoich propozycji. Najpierw musi pojawić się odpowiedni moment. Nie musisz nic robić.",
      "requirements": "Pozostaje przy zaleceniach: nadal brakuje potrzebnego czujnika, pomiaru lub połączenia. Sprawdź ustawienia funkcji.",
      "advice_only": "Ta funkcja tylko doradza. Aby mogła sterować, wybierz w jej ustawieniach Pytaj lub Automatycznie.",
      "schedule_unconfirmed": "Inteligentna CWU chce przesunąć harmonogram Onecta, ale Onecta nie może tego potwierdzić. W integracji Daikin Onecta włącz przycisk „Refresh” i wybór harmonogramu zasobnika (wersja 6.2 lub nowsza). Możesz też wybrać „Dodatkowe dogrzewanie poza harmonogramem”.",
      "p1p2_step": "P1/P2 może działać samodzielnie, gdy DCM zobaczy, że pompa ciepła na to reaguje. Zmień korektę temperatury wody o 1 K na sterowniku pompy ciepła, odczekaj 3 minuty i przywróć poprzednią wartość. Zrób to podczas ogrzewania. DCM tylko obserwuje.",
      "quota_unknown": "Daikin dopuszcza ograniczoną liczbę wywołań dziennie. DCM przesuwa porę CWU tylko wtedy, gdy wie, że zostało dość wywołań, by przywrócić Twoją porę. W Home Assistant otwórz integrację Daikin Onecta i włącz czujnik „Rate limit remaining day”.",
      "cloud_check": "Inteligentna CWU najpierw pobiera najnowszy harmonogram z Daikin, aby nigdy nie nadpisać zmiany wprowadzonej w aplikacji. Trwa to minutę lub dwie.",
      "tank_curve": "ESPAltherma pamięta starszą krzywą CWU niż ta, której używa teraz pompa ciepła. Po cyklu przywróciłaby starszą krzywą. W ESPAltherma naciśnij raz „Restore the unit’s curve”, a potem ponownie ustaw swoją krzywą w pompie ciepła. Następnie DCM będzie mogło ustawiać temperaturę zasobnika.",
      "tank_memory": "DCM może ustawić tylko taką temperaturę zasobnika, która sama zniknie. W ESPAltherma otwórz Settings → Experimental i włącz „Keep the targets in the unit’s working memory only”. Pamięć trwała pompy ciepła nie będzie wtedy zapisywana.",
      "function_running": "Ogrzewaniem steruje już inna funkcja DCM. Ta czeka, aż tamtą wyłączysz.",
      "weather": "Pompa ciepła ustala temperaturę zasobnika na podstawie temperatury zewnętrznej i ignoruje stałą wartość. Użyj doładowania CWU.",
      "connect": "Jeszcze nie połączono. Otwórz Konfiguruj → Sterownik główny i zapasowy → Połącz sterownik.",
      "no_control": "Nie znaleziono zgodnego sterowania. Sprawdź połączenie i rodzaj działania.",
      "missing": "Brak niezależnego czujnika. Korzystaj dalej z zaleceń lub sprawdź inne połączenie.",
      "ambiguous": "Pasuje kilka czujników. Sprawdź, czy urządzenia się nie powtarzają.",
      "stale": "Odczyt starszy niż 120 s. Poczekaj na nowy odczyt z urządzenia.",
      "unavailable": "Odczyt niedostępny. Sprawdź połączenie.",
      "untrusted": "Niezweryfikowane pochodzenie. Poczekaj na bezpośredni odczyt z urządzenia.",
      "zone": "Sprawdź strefę główną, tryb pracy lub zasobnik.",
      "owner": "Tego połączenia używa inna instalacja. Sprawdź to przed przełączeniem.",
      "budget": "Sprawdź limit zapisów mostka i zostaw rezerwę na powrót.",
      "mismatch": "Ustawienie i odczyt się nie zgadzają. Sprawdź urządzenie na miejscu.",
      "unsupported": "Nieobsługiwane działanie. Wybierz inną funkcję.",
      "unverified": "Niezweryfikowane połączenie. Sprawdź połączenie i urządzenie.",
      "review": "Gotowe tylko do sprawdzenia. Nie udzielono zgody na sterowanie.",
      "changed": "Połączenie się zmieniło. Sprawdź je ponownie.",
      "waiting": "Oczekiwanie na zweryfikowane pomiary.",
      "details": "Więcej informacji",
      "open": "Sprawdź połączenia",
      "help": "Instrukcja konfiguracji",
      "learning": "Trwa uczenie. Poczekaj na prawidłowe obserwacje ogrzewania.",
      "recovery": "Oczekiwanie na powrót. Przed wznowieniem sprawdź na miejscu pierwotne ustawienie.",
      "pair": "Brak jednoznacznego czujnika potwierdzającego. Sprawdź, czy odczytów nie brakuje lub czy się nie powtarzają.",
      "health": "Stan instalacji",
      "advice": "Zalecenie",
      "disabled": "Starsza automatyzacja wyłączona",
      "pause": "Sprawdź, które automatyzacje Home Assistant można wstrzymać. Nie trzeba wskazywać wartości w pompie ciepła.",
      "schedule": "Sprawdź harmonogram zasobnika w Onecta. Doładowanie to inne działanie.",
      "monitor": "Monitorowanie",
      "active": "Odbieranie danych",
      "unknown": "Niezweryfikowana",
      "control": "Tryb sterowania",
      "history": "Zakończone dni",
      "heating": "Budynek · dni grzewcze",
      "observation": "Obserwacja korekty komfortu",
      "waiting_period": "Dni obserwacji liczą się od pierwszego prawidłowego pomiaru. Zapisane pomiary też się liczą, a zmiana ustawień lub sterownika niczego nie kasuje.",
      "adviceOnly": "Tylko zalecenia",
      "keepAdvice": "DCM niczego nie zmienia. Podczas sprawdzania połączeń korzystaj z zaleceń.",
      "onectaOffset": "Onecta wymaga osobnego odczytu przesunięcia w K lub odczytu przesunięcia strefy głównej ze sprawdzonego mostka P1/P2 tej samej pompy ciepła. Jeśli widzisz tylko zapisywalną wartość, pozostaw pole puste. Temperatura zadana zasilania w ESPAltherma (°C) zmienia się też z pogodą i nie potwierdza przesunięcia.",
      "noHistory": "Brak historii obserwacji.",
      "age": "Wiek odczytu",
      "compare": "Odczyt jest zbyt stary lub różni się od ustawienia. Poczekaj na nowy odczyt i porównaj obie wartości.",
      "past": "Dni z zapisanych pomiarów",
      "not_started": "Nie rozpoczęto. Oczekiwanie na pierwszy prawidłowy pomiar.",
      "collecting": "Zbieranie danych",
      "paused": "Wstrzymane do prawidłowej obserwacji ogrzewania",
      "complete": "Okres obserwacji zakończony",
      "scope": "Rozpoczęto od nowa po zmianie pompy ciepła lub głównego czujnika",
      "since": "Rozpoczęto",
      "last": "Ostatni prawidłowy odczyt",
      "score": "Oceniono zalecenie",
      "backtest": "Sprawdzenie na danych historycznych",
      "ok": "Zaliczone",
      "pending": "Oczekuje",
      "permission": "Zakończenie obserwacji nigdy nie daje zgody na sterowanie. Zgody udzielasz osobno.",
      "before": "Pierwotnie",
      "wanted": "Żądana zmiana",
      "confirmed": "Potwierdzone przez urządzenie",
      "restore": "Wartość powrotna",
      "routes": "Połączenia do sprawdzenia",
      "caution": "Sprawdź pompę i strefę. Samo wykrycie nie daje zgody na sterowanie ani nie zmienia preferowanego połączenia.",
      "room": "Sterowanie pokojowe",
      "space": "Włączanie/wyłączanie ogrzewania pomieszczeń",
      "quiet": "Tryb cichy",
      "offset": "Przesunięcie ogrzewania",
      "water": "Ciepła woda",
      "heat": "Temperatura zadana ogrzewania",
      "legacy": "Można sprawdzić ustawienia zaimportowane z wersji 1.5.3. Połączone sterowanie automatyczne wymaga zweryfikowanych ustawień 1.9.3. Starsza automatyzacja musi pozostać wyłączona."
    },
    "nl": {
      "judging": "Blijft op advies tot DCM één eigen advies achteraf kon beoordelen. Daarvoor is eerst een geschikt moment nodig. Je hoeft niets te doen.",
      "requirements": "Blijft op advies: er ontbreekt nog een sensor, meting of verbinding. Bekijk de instellingen.",
      "advice_only": "Deze regeling geeft alleen advies. Kies Vragen of Automatisch in de instellingen om haar te laten sturen.",
      "schedule_unconfirmed": "Slim warm water wil het Onecta-schema verplaatsen, maar Onecta kan dat hier niet bevestigen. Zet in de integratie Daikin Onecta de knop ‘Vernieuwen’ en de schemakeuze van de tank aan (versie 6.2 of nieuwer). Of kies ‘Extra opwarming naast het schema’.",
      "p1p2_step": "P1/P2 kan het alleen doen zodra DCM heeft gezien dat uw warmtepomp erop reageert. Wijzig de waterafwijking 1 K op de bediening van de warmtepomp, wacht 3 minuten en zet haar terug. Doe dit terwijl hij verwarmt. DCM kijkt alleen mee.",
      "quota_unknown": "Daikin staat per dag een beperkt aantal aanroepen toe. DCM verschuift een warmwatertijd alleen als het zeker weet dat er genoeg over zijn om je eigen tijd terug te zetten. Open in Home Assistant de integratie Daikin Onecta en zet de sensor ‘Rate limit remaining day’ aan.",
      "cloud_check": "Slim warm water haalt eerst het nieuwste schema bij Daikin op, zodat een wijziging die je in de app deed nooit wordt overschreven. Dat duurt één à twee minuten.",
      "tank_curve": "ESPAltherma onthoudt een oudere warmwatercurve dan die je warmtepomp nu gebruikt. Na een run zou het die oude curve terugzetten. Druk in ESPAltherma één keer op ‘Restore the unit’s curve’ en stel daarna je eigen curve opnieuw in op de warmtepomp. Daarna kan DCM de tanktemperatuur instellen.",
      "tank_memory": "DCM mag alleen een tanktemperatuur instellen die vanzelf weer verdwijnt. Open in ESPAltherma Settings → Experimental en zet ‘Keep the targets in the unit’s working memory only’ aan. Het geheugen van je warmtepomp wordt dan nooit beschreven.",
      "function_running": "Een andere DCM-regeling stuurt de verwarming al. Deze wacht tot je die uitzet.",
      "weather": "De warmtepomp bepaalt de tanktemperatuur zelf uit de buitentemperatuur en negeert een vaste waarde. Gebruik de warmwaterboost.",
      "connect": "Nog niet gekoppeld. Open Configureren → Hoofd- en reserveregelaar → Regelaar koppelen.",
      "no_control": "Geen passende regeling gevonden. Controleer adapter en functie.",
      "missing": "Geen onafhankelijke sensor. Behoud advies of controleer een andere adapter.",
      "ambiguous": "Meerdere sensoren passen. Controleer op dubbele apparaten.",
      "stale": "Meting ouder dan 120 s. Wacht op een nieuwe toestelmeting.",
      "unavailable": "Meting niet beschikbaar. Controleer de adapterverbinding.",
      "untrusted": "Herkomst onzeker. Wacht op een directe toestelmeting.",
      "zone": "Controleer hoofdzone, bedrijfsmodus of boiler.",
      "owner": "Een andere installatie beheert deze verbinding. Controleer eerst het beheer.",
      "budget": "Controleer het schrijfbudget en de reserve voor herstel.",
      "mismatch": "Instelling en meting verschillen. Controleer het toestel ter plaatse.",
      "unsupported": "Functie niet ondersteund. Kies een andere functie.",
      "unverified": "Verbinding niet bevestigd. Controleer adapter en toestel.",
      "review": "Klaar voor controle. Geen toestemming voor aansturing.",
      "changed": "Verbinding gewijzigd. Controleer ze opnieuw.",
      "waiting": "Wacht op bevestigde metingen.",
      "details": "Meer info",
      "open": "Verbindingen controleren",
      "help": "Installatiegids",
      "learning": "Leerfase actief. Wacht op geldige verwarmingsmetingen.",
      "recovery": "Herstel in afwachting. Controleer eerst lokaal de oorspronkelijke instelling.",
      "pair": "Geen unieke terugmeldsensor. Controleer de verbindingen op ontbrekende of dubbele metingen.",
      "health": "Installatiestatus",
      "advice": "Advies",
      "disabled": "Oude automatisering uitgeschakeld",
      "pause": "Controleer welke Home Assistant-automatiseringen mogen pauzeren. Er is geen warmtepompdoel nodig.",
      "schedule": "Controleer het boilerschema in Onecta. Een boost is een andere functie.",
      "monitor": "Monitoring",
      "active": "Ontvangt gegevens",
      "unknown": "Niet bevestigd",
      "control": "Regelstand",
      "history": "Afgesloten dagen",
      "heating": "Gebouw · verwarmingsdagen",
      "observation": "Observatie Comfort Trim",
      "waiting_period": "Observatiedagen starten bij de eerste geldige meting. Opgeslagen metingen tellen mee en je verliest niets als je instellingen of regelaars wijzigt.",
      "adviceOnly": "Alleen advies",
      "keepAdvice": "DCM voert geen aanpassingen uit. Gebruik advies terwijl je de verbindingen controleert.",
      "onectaOffset": "Onecta vereist een aparte offsetmeting in K of de hoofdzone-afwijking van een gecontroleerde P1/P2-brug op dezelfde warmtepomp. Laat het veld leeg als je alleen het schrijfbare getal ziet. Het watersetpoint van ESPAltherma (°C) verandert ook met het weer en kan de offset niet bevestigen.",
      "noHistory": "Geen observatiegeschiedenis beschikbaar.",
      "age": "Leeftijd meting",
      "compare": "De meting is te oud of wijkt af van de instelling. Wacht op een nieuwe meting en vergelijk beide waarden.",
      "past": "Dagen uit opgeslagen metingen",
      "not_started": "Niet gestart. Wacht op de eerste geldige meting.",
      "collecting": "Bezig",
      "paused": "Gepauzeerd tot een geldige verwarmingsmeting",
      "complete": "Observatieperiode voltooid",
      "scope": "Herstart na wijziging van warmtepomp of hoofdsensor",
      "since": "Gestart",
      "last": "Laatste geldige meting",
      "score": "Advies beoordeeld",
      "backtest": "Historische controle",
      "ok": "Geslaagd",
      "pending": "In afwachting",
      "permission": "Na observatie blijft aparte toestemming voor regeling vereist.",
      "before": "Oorspronkelijk",
      "wanted": "Gevraagde wijziging",
      "confirmed": "Bevestigd door toestel",
      "restore": "Hersteldoel",
      "routes": "Te controleren verbindingen",
      "caution": "Controleer toestel en zone. Detectie geeft geen toestemming en wijzigt je voorkeur niet.",
      "room": "Kamerregeling",
      "space": "Verwarming aan/uit",
      "quiet": "Stille modus",
      "offset": "Verwarmingscorrectie",
      "water": "Warm water",
      "heat": "Verwarmingsdoel",
      "legacy": "Instellingen uit 1.5.3 zijn in te zien. Gekoppelde automatische regeling vereist bevestigde instellingen van 1.9.3. Laat de oude automatisering uit."
    },
    "fr": {
      "judging": "Reste en conseil tant que DCM n’a pas pu évaluer un de ses propres conseils. Il faut d’abord un moment favorable. Vous n’avez rien à faire.",
      "requirements": "Reste en conseil : il manque encore un capteur, une mesure ou une connexion. Vérifiez les réglages.",
      "advice_only": "Cette fonction donne seulement des conseils. Choisissez Demander ou Automatique dans ses réglages pour la laisser agir.",
      "schedule_unconfirmed": "Eau chaude intelligente veut déplacer le programme Onecta, mais Onecta ne peut pas le confirmer ici. Dans l'intégration Daikin Onecta, activez le bouton « Actualiser » et le choix de programme du ballon (version 6.2 ou plus récente). Ou choisissez « Chauffe en plus du programme ».",
      "p1p2_step": "P1/P2 peut fonctionner seul dès que DCM a vu votre pompe à chaleur y réagir. Modifiez le décalage de l’eau de 1 K sur la commande de la pompe à chaleur, attendez 3 minutes, puis remettez-le. Faites-le pendant le chauffage. DCM ne fait qu’observer.",
      "quota_unknown": "Daikin autorise un nombre limité d’appels par jour. DCM ne déplace une heure d’eau chaude que s’il sait qu’il en reste assez pour remettre la vôtre. Dans Home Assistant, ouvrez l’intégration Daikin Onecta et activez le capteur « Rate limit remaining day ».",
      "cloud_check": "Eau chaude intelligente demande d'abord le dernier programme à Daikin, afin de ne jamais écraser un changement fait dans l'application. Cela prend une à deux minutes.",
      "tank_curve": "ESPAltherma garde une courbe d’eau chaude plus ancienne que celle utilisée maintenant. Après une chauffe, il remettrait cette ancienne courbe. Dans ESPAltherma, appuyez une fois sur « Restore the unit’s curve », puis réglez à nouveau votre courbe sur la pompe à chaleur. DCM pourra ensuite régler la température du ballon.",
      "tank_memory": "DCM ne peut régler qu’une température de ballon qui disparaît d’elle-même. Dans ESPAltherma, ouvrez Settings → Experimental et activez « Keep the targets in the unit’s working memory only ». La mémoire de votre pompe à chaleur n’est alors jamais écrite.",
      "function_running": "Une autre fonction DCM régule déjà le chauffage. Celle-ci attend que vous la désactiviez.",
      "weather": "La pompe à chaleur règle la température du ballon selon la température extérieure et ignore une consigne fixe. Utilisez le boost d’eau chaude.",
      "connect": "Pas encore connecté. Ouvrez Configurer → Régulateur principal et de secours → Associer un régulateur.",
      "no_control": "Aucune commande compatible. Vérifiez l’adaptateur et la fonction.",
      "missing": "Aucun capteur indépendant. Gardez les conseils ou vérifiez un autre adaptateur.",
      "ambiguous": "Plusieurs capteurs possibles. Vérifiez les appareils en double.",
      "stale": "Mesure de plus de 120 s. Attendez une nouvelle mesure de l’appareil.",
      "unavailable": "Mesure indisponible. Vérifiez la connexion de l’adaptateur.",
      "untrusted": "Origine incertaine. Attendez une mesure directe de l’appareil.",
      "zone": "Vérifiez la zone principale, le mode ou le ballon.",
      "owner": "Une autre installation utilise cette voie. Vérifiez qui la pilote.",
      "budget": "Vérifiez le quota d’écriture et la réserve pour le retour.",
      "mismatch": "La consigne et la mesure diffèrent. Vérifiez l’appareil sur place.",
      "unsupported": "Opération indisponible. Choisissez une autre fonction.",
      "unverified": "Connexion non vérifiée. Vérifiez l’adaptateur et l’appareil.",
      "review": "Vérification possible. Aucune commande autorisée.",
      "changed": "Connexion modifiée. Vérifiez-la à nouveau.",
      "waiting": "En attente de mesures vérifiées.",
      "details": "Plus d’infos",
      "open": "Vérifier les connexions",
      "help": "Guide de configuration",
      "learning": "Apprentissage en cours. Attendez des mesures de chauffage valides.",
      "recovery": "Retour en attente. Vérifiez le réglage initial sur place avant de reprendre.",
      "pair": "Pas de capteur unique. Vérifiez les retours manquants ou en double.",
      "health": "État de l’installation",
      "advice": "Conseil",
      "disabled": "Ancienne automatisation désactivée",
      "pause": "Vérifiez les automatisations Home Assistant à suspendre. Aucune commande de pompe requise.",
      "schedule": "Vérifiez le programme du ballon dans Onecta. Le mode boost est distinct.",
      "monitor": "Suivi",
      "active": "Données reçues",
      "unknown": "Non vérifié",
      "control": "Mode de pilotage",
      "history": "Jours finalisés",
      "heating": "Bâtiment · jours de chauffe",
      "observation": "Observation Comfort Trim",
      "waiting_period": "Les jours d’observation commencent à la première mesure valide. Les mesures enregistrées comptent et modifier un réglage ou un contrôleur n’en fait perdre aucun.",
      "adviceOnly": "Conseils uniquement",
      "keepAdvice": "DCM ne modifie aucun réglage. Gardez les conseils et vérifiez les connexions.",
      "onectaOffset": "Onecta exige une mesure distincte du décalage en K ou la mesure de la zone principale d’une passerelle P1/P2 vérifiée sur la même pompe à chaleur. Si seul le nombre modifiable apparaît, laissez le champ vide. La consigne de départ d’eau d’ESPAltherma (°C) varie aussi avec la météo et ne peut pas confirmer le décalage.",
      "noHistory": "Historique d’observation indisponible.",
      "age": "Âge du relevé",
      "compare": "Le relevé est trop ancien ou diffère de la consigne. Attendez une nouvelle mesure et comparez les deux valeurs.",
      "past": "Jours issus des mesures enregistrées",
      "not_started": "Non démarrée. En attente de la première mesure valide.",
      "collecting": "En cours",
      "paused": "En pause jusqu’à une mesure de chauffage valide",
      "complete": "Période d’observation terminée",
      "scope": "Reprise après un changement de pompe à chaleur ou de sonde principale",
      "since": "Début",
      "last": "Dernière mesure valide",
      "score": "Conseil évalué",
      "backtest": "Vérification historique",
      "ok": "Réussi",
      "pending": "En attente",
      "permission": "La fin de l’observation ne donne aucune autorisation de pilotage.",
      "before": "Initial",
      "wanted": "Modification demandée",
      "confirmed": "Confirmé par l’appareil",
      "restore": "Valeur de retour",
      "routes": "Connexions à vérifier",
      "caution": "Vérifiez la pompe et la zone. La détection ne donne aucune autorisation et conserve votre préférence.",
      "room": "Commande d’ambiance",
      "space": "Chauffage marche/arrêt",
      "quiet": "Mode silencieux",
      "offset": "Décalage de chauffe",
      "water": "Eau chaude",
      "heat": "Consigne de chauffage",
      "legacy": "Les réglages 1.5.3 restent consultables. Le pilotage lié exige les réglages 1.9.3 vérifiés. Gardez l’ancienne automatisation désactivée."
    },
    "it": {
      "judging": "Resta su consiglio finché DCM non ha potuto valutare un proprio consiglio. Serve prima un momento adatto. Non devi fare nulla.",
      "requirements": "Resta su consiglio: manca ancora un sensore, una misura o un collegamento. Controlla le impostazioni.",
      "advice_only": "Questa funzione dà solo consigli. Scegli Chiedi o Automatico nelle impostazioni per lasciarla agire.",
      "schedule_unconfirmed": "Acqua calda intelligente vuole spostare il programma Onecta, ma qui Onecta non può confermarlo. Nell'integrazione Daikin Onecta attiva il pulsante “Aggiorna” e la scelta del programma del serbatoio (versione 6.2 o successiva). Oppure scegli “Riscaldamento extra oltre al programma”.",
      "p1p2_step": "P1/P2 può lavorare da solo quando DCM ha visto la pompa di calore reagire. Cambia lo scostamento dell’acqua di 1 K sul comando della pompa di calore, aspetta 3 minuti e rimettilo com’era. Fallo mentre riscalda. DCM osserva soltanto.",
      "quota_unknown": "Daikin consente un numero limitato di chiamate al giorno. DCM sposta un orario dell’acqua calda solo se sa che ne restano abbastanza per rimettere il tuo. In Home Assistant apri l’integrazione Daikin Onecta e attiva il sensore “Rate limit remaining day”.",
      "cloud_check": "Acqua calda intelligente chiede prima a Daikin l'ultimo programma, così una modifica fatta nell'app non viene mai sovrascritta. Richiede uno o due minuti.",
      "tank_curve": "ESPAltherma ricorda una curva dell’acqua calda più vecchia di quella in uso. Dopo un ciclo rimetterebbe quella vecchia. In ESPAltherma premi una volta “Restore the unit’s curve”, poi imposta di nuovo la tua curva sulla pompa di calore. In seguito DCM può impostare la temperatura del serbatoio.",
      "tank_memory": "DCM può impostare solo una temperatura del serbatoio che sparisce da sola. In ESPAltherma apri Settings → Experimental e attiva “Keep the targets in the unit’s working memory only”. La memoria della pompa di calore non viene mai scritta.",
      "function_running": "Un’altra funzione DCM regola già il riscaldamento. Questa attende che tu la disattivi.",
      "weather": "La pompa di calore regola il serbatoio in base alla temperatura esterna e ignora un valore fisso. Usa il boost dell’acqua calda.",
      "connect": "Non ancora collegato. Apri Configura → Controllore principale e di riserva → Collega un controllore.",
      "no_control": "Nessun comando compatibile. Verifica adattatore e funzione.",
      "missing": "Nessun sensore indipendente. Mantieni i consigli o verifica un altro adattatore.",
      "ambiguous": "Più sensori compatibili. Controlla i dispositivi duplicati.",
      "stale": "Misura più vecchia di 120 s. Attendi una nuova lettura dal dispositivo.",
      "unavailable": "Lettura non disponibile. Controlla la connessione dell’adattatore.",
      "untrusted": "Origine incerta. Attendi un dato diretto dal dispositivo.",
      "zone": "Verifica zona principale, modalità o serbatoio.",
      "owner": "Un altro impianto usa questo collegamento. Verifica chi lo controlla.",
      "budget": "Verifica il limite di scrittura e la riserva per il ripristino.",
      "mismatch": "Impostazione e misura diverse. Verifica il dispositivo sul posto.",
      "unsupported": "Operazione non supportata. Scegli un’altra funzione.",
      "unverified": "Collegamento non verificato. Controlla adattatore e dispositivo.",
      "review": "Verifica possibile. Nessuna autorizzazione al controllo.",
      "changed": "Collegamento cambiato. Verificalo di nuovo.",
      "waiting": "In attesa di misure verificate.",
      "details": "Altre informazioni",
      "open": "Verifica collegamenti",
      "help": "Guida alla configurazione",
      "learning": "Apprendimento in corso. Attendi dati di riscaldamento validi.",
      "recovery": "Ripristino in attesa. Verifica prima l’impostazione originale sul posto.",
      "pair": "Nessun sensore univoco. Verifica letture mancanti o duplicate.",
      "health": "Stato impianto",
      "advice": "Consiglio",
      "disabled": "Automazione precedente disattivata",
      "pause": "Controlla quali automazioni di Home Assistant sospendere. Non serve un comando della pompa.",
      "schedule": "Controlla il programma del serbatoio in Onecta. Il boost è un’altra funzione.",
      "monitor": "Monitoraggio",
      "active": "Dati ricevuti",
      "unknown": "Non verificato",
      "control": "Modalità controllo",
      "history": "Giorni consolidati",
      "heating": "Edificio · giorni di riscaldamento",
      "observation": "Osservazione Comfort Trim",
      "waiting_period": "I giorni di osservazione iniziano con la prima misura valida. Contano anche le misure salvate e cambiare impostazioni o controller non ne fa perdere.",
      "adviceOnly": "Solo consigli",
      "keepAdvice": "DCM non modifica le impostazioni. Continua con i consigli e controlla i collegamenti.",
      "onectaOffset": "Onecta richiede una lettura separata dello scostamento in K o la lettura della zona principale di un ponte P1/P2 verificato sulla stessa pompa di calore. Se vedi solo il numero modificabile, lascia il campo vuoto. Il setpoint di mandata di ESPAltherma (°C) varia anche con il meteo e non può confermare lo scostamento.",
      "noHistory": "Cronologia delle osservazioni non disponibile.",
      "age": "Età della lettura",
      "compare": "La lettura è troppo vecchia o diversa dal valore impostato. Attendi una nuova lettura e confronta i valori.",
      "past": "Giorni da misure salvate",
      "not_started": "Non avviata. In attesa della prima misura valida.",
      "collecting": "In corso",
      "paused": "In pausa fino a una misura di riscaldamento valida",
      "complete": "Periodo di osservazione completato",
      "scope": "Riavvio dopo cambio della pompa di calore o di un sensore principale",
      "since": "Inizio",
      "last": "Ultima misura valida",
      "score": "Consiglio valutato",
      "backtest": "Verifica storica",
      "ok": "Superato",
      "pending": "In attesa",
      "permission": "Al termine serve un’autorizzazione separata per il controllo.",
      "before": "Originale",
      "wanted": "Modifica richiesta",
      "confirmed": "Confermato dal dispositivo",
      "restore": "Valore da ripristinare",
      "routes": "Collegamenti da verificare",
      "caution": "Verifica pompa e zona. Il rilevamento non autorizza il controllo e non cambia la preferenza.",
      "room": "Controllo ambiente",
      "space": "Riscaldamento acceso/spento",
      "quiet": "Modalità silenziosa",
      "offset": "Scostamento riscaldamento",
      "water": "Acqua calda",
      "heat": "Obiettivo riscaldamento",
      "legacy": "Puoi verificare le impostazioni 1.5.3. Il controllo collegato richiede quelle verificate della 1.9.3. Lascia disattivata la vecchia automazione."
    },
    "de": {
      "judging": "Bleibt bei Empfehlung, bis DCM eine eigene Empfehlung auswerten konnte. Dafür braucht es erst einen passenden Moment. Du musst nichts tun.",
      "requirements": "Bleibt bei Empfehlung: Ein Sensor, eine Messung oder eine Verbindung fehlt noch. Prüfe die Einstellungen.",
      "advice_only": "Diese Funktion gibt nur Empfehlungen. Wähle in den Einstellungen Fragen oder Automatisch, damit sie steuert.",
      "schedule_unconfirmed": "Intelligentes Warmwasser will den Onecta-Zeitplan verschieben, aber Onecta kann das hier nicht bestätigen. Aktiviere in der Integration Daikin Onecta die Taste „Aktualisieren“ und die Zeitplanauswahl des Speichers (Version 6.2 oder neuer). Oder wähle „Zusätzliches Aufheizen neben dem Zeitplan“.",
      "p1p2_step": "P1/P2 kann allein arbeiten, sobald DCM gesehen hat, dass Ihre Wärmepumpe darauf reagiert. Ändern Sie die Wasserabweichung um 1 K am Bedienteil der Wärmepumpe, warten Sie 3 Minuten und stellen Sie sie zurück. Tun Sie das, während sie heizt. DCM sieht nur zu.",
      "quota_unknown": "Daikin erlaubt eine begrenzte Zahl von Aufrufen pro Tag. DCM verschiebt eine Warmwasserzeit nur, wenn sicher genug übrig sind, um deine eigene Zeit zurückzusetzen. Öffne in Home Assistant die Integration Daikin Onecta und aktiviere den Sensor „Rate limit remaining day“.",
      "cloud_check": "Intelligentes Warmwasser holt zuerst den neuesten Zeitplan von Daikin, damit eine Änderung aus der App nie überschrieben wird. Das dauert ein bis zwei Minuten.",
      "tank_curve": "ESPAltherma merkt sich eine ältere Warmwasserkurve als die, die deine Wärmepumpe jetzt nutzt. Nach einem Lauf würde es die alte Kurve zurücksetzen. Drücke in ESPAltherma einmal „Restore the unit’s curve“ und stelle danach deine eigene Kurve an der Wärmepumpe neu ein. Danach kann DCM die Speichertemperatur setzen.",
      "tank_memory": "DCM darf nur eine Speichertemperatur setzen, die von selbst wieder verschwindet. Öffne in ESPAltherma Settings → Experimental und aktiviere „Keep the targets in the unit’s working memory only“. Der Speicher der Wärmepumpe wird dann nie beschrieben.",
      "function_running": "Eine andere DCM-Funktion regelt die Heizung bereits. Diese wartet, bis du sie ausschaltest.",
      "weather": "Die Wärmepumpe bestimmt die Speichertemperatur selbst nach der Außentemperatur und ignoriert einen festen Wert. Nutze den Warmwasser-Boost.",
      "connect": "Noch nicht verbunden. Öffne Konfigurieren → Haupt- und Ersatzregler → Regler verbinden.",
      "no_control": "Keine passende Steuerung. Prüfe Adapter und Funktion.",
      "missing": "Kein unabhängiger Sensor. Nutze die Beratung oder prüfe einen anderen Adapter.",
      "ambiguous": "Mehrere passende Sensoren. Prüfe doppelte Geräte.",
      "stale": "Messung älter als 120 s. Warte auf eine neue Gerätemeldung.",
      "unavailable": "Messwert fehlt. Prüfe die Adapterverbindung.",
      "untrusted": "Herkunft unklar. Warte auf eine direkte Gerätemeldung.",
      "zone": "Prüfe Hauptzone, Betriebsart oder Speicher.",
      "owner": "Eine andere Anlage nutzt diesen Weg. Prüfe die Zuständigkeit.",
      "budget": "Prüfe Schreibbudget und Reserve für die Rückkehr.",
      "mismatch": "Einstellung und Messung weichen ab. Prüfe das Gerät vor Ort.",
      "unsupported": "Funktion nicht unterstützt. Wähle eine andere.",
      "unverified": "Verbindung ungeprüft. Prüfe Adapter und Gerät.",
      "review": "Zur Prüfung bereit. Keine Steuerfreigabe.",
      "changed": "Verbindung geändert. Prüfe sie erneut.",
      "waiting": "Warte auf geprüfte Messungen.",
      "details": "Mehr Infos",
      "open": "Verbindungen prüfen",
      "help": "Einrichtungshilfe",
      "learning": "Lernphase aktiv. Warte auf gültige Heizdaten.",
      "recovery": "Rückkehr ausstehend. Prüfe vor dem Fortsetzen den Ausgangswert am Gerät.",
      "pair": "Kein eindeutiger Rückmeldesensor. Prüfe fehlende oder doppelte Meldungen.",
      "health": "Anlagenstatus",
      "advice": "Beratung",
      "disabled": "Bisherige Automation deaktiviert",
      "pause": "Prüfe, welche Home Assistant-Automationen pausieren dürfen. Kein Wärmepumpenziel nötig.",
      "schedule": "Prüfe den Speicherzeitplan in Onecta. Boost ist eine andere Funktion.",
      "monitor": "Überwachung",
      "active": "Daten empfangen",
      "unknown": "Ungeprüft",
      "control": "Steuerungsmodus",
      "history": "Abgeschlossene Tage",
      "heating": "Gebäude · Heiztage",
      "observation": "Comfort Trim beobachten",
      "waiting_period": "Beobachtungstage beginnen mit der ersten gültigen Messung. Gespeicherte Messungen zählen mit, und geänderte Einstellungen oder Regler kosten keine Tage.",
      "adviceOnly": "Nur Beratung",
      "keepAdvice": "DCM nimmt keine Änderungen vor. Nutze weiter die Beratung und prüfe die Verbindungen.",
      "onectaOffset": "Onecta braucht eine separate Offset-Messung in K oder den Abweichungswert der Hauptzone einer geprüften P1/P2-Brücke an derselben Wärmepumpe. Erscheint nur der beschreibbare Wert, lass das Feld leer. Der Vorlaufsollwert von ESPAltherma (°C) ändert sich auch mit dem Wetter und kann den Versatz nicht bestätigen.",
      "noHistory": "Kein Beobachtungsverlauf verfügbar.",
      "age": "Alter der Meldung",
      "compare": "Die Meldung ist zu alt oder weicht vom Sollwert ab. Warte auf eine neue Meldung und vergleiche beide Werte.",
      "past": "Tage aus gespeicherten Messungen",
      "not_started": "Noch nicht gestartet. Warte auf die erste gültige Messung.",
      "collecting": "Läuft",
      "paused": "Pausiert bis zur nächsten gültigen Heizmessung",
      "complete": "Beobachtungszeit abgeschlossen",
      "scope": "Neustart nach Wechsel der Wärmepumpe oder eines Hauptsensors",
      "since": "Beginn",
      "last": "Letzte gültige Messung",
      "score": "Empfehlung ausgewertet",
      "backtest": "Rücktest",
      "ok": "Bestanden",
      "pending": "Ausstehend",
      "permission": "Nach der Beobachtung ist eine separate Freigabe erforderlich.",
      "before": "Ausgangswert",
      "wanted": "Angeforderte Änderung",
      "confirmed": "Vom Gerät bestätigt",
      "restore": "Rückkehrwert",
      "routes": "Verbindungen prüfen",
      "caution": "Prüfe Gerät und Zone. Erkennung erteilt keine Freigabe und ändert deine Auswahl nicht.",
      "room": "Raumregelung",
      "space": "Heizung ein/aus",
      "quiet": "Leiser Betrieb",
      "offset": "Heizversatz",
      "water": "Warmwasser",
      "heat": "Heizsollwert",
      "legacy": "Einstellungen aus 1.5.3 sind einsehbar. Verknüpfte Automatik erfordert geprüfte Einstellungen aus 1.9.3. Lass die alte Automation deaktiviert."
    }
  };

  const commissioning = {
    en: {
      source: "Check the source and saved Comfort Trim settings. Keep other controllers unchanged.",
      preferences: "Review the imported settings and fixed room target in Control.",
      target: "Select the mode and heating target explicitly in Control.",
      title: "Automatic checks",
      ready: "Pairing, feedback and ownership checked. No test command sent.",
      verifying: "Checking the equipment response. Further changes are on hold.",
      verified: "The independent reading confirmed the adjustment.",
      monitoring: "DCM is monitoring Comfort Trim.",
      waiting: "No new adjustment is needed or allowed now.",
      blocked: "Control blocked",
      pair: "Check the paired device and its independent feedback sensor.",
      ownership: "Another writer or an unverified owner prevents control.",
      failed: "The equipment response could not be verified. Further writes are blocked. Check the device before recovery.",
      consent: "Choose Act to allow automatic Comfort Trim adjustments and returns. DCM takes over from the linked automation.",
      act: "Use Act",
      ask: "Approve change",
      restore: "Approve return to",
      stop: "Stop automatic control",
      error: "The request could not be applied. Review the current status.",
      safety: "Waiting for a fresh reading or a safe heating window.",
      owner: "DCM owns Comfort Trim",
      sent: "Request sent. Waiting for the next update.",
      readonly: "No equipment changes in this mode.",
    },
    pl: {
      source: "Sprawdź źródło i zapisane ustawienia korekty komfortu. Innych sterowników nie zmieniaj.",
      preferences: "Sprawdź zaimportowane ustawienia i stałą temperaturę pokojową na karcie Sterowanie.",
      target: "Wybierz tryb i temperaturę ogrzewania na karcie Sterowanie.",
      title: "Kontrole automatyczne",
      ready: "Sprawdzono połączenie, odczyt i prawo do sterowania. Nie wysłano polecenia testowego.",
      verifying: "Sprawdzanie reakcji urządzenia. Dalsze zmiany są wstrzymane.",
      verified: "Niezależny odczyt potwierdził zmianę.",
      monitoring: "DCM monitoruje korektę komfortu.",
      waiting: "Nowa zmiana nie jest teraz potrzebna lub dozwolona.",
      blocked: "Sterowanie zablokowane",
      pair: "Sprawdź połączone urządzenie i jego niezależny czujnik potwierdzający.",
      ownership: "Sterowanie blokuje inny kontroler lub brak potwierdzenia, kto steruje.",
      failed: "Nie udało się potwierdzić reakcji urządzenia. Dalsze zapisy są zablokowane. Przed przywróceniem sprawdź urządzenie.",
      consent: "Wybierz Automatycznie, aby zezwolić na automatyczne korekty komfortu i ich cofanie. DCM przejmie sterowanie od połączonej automatyzacji.",
      act: "Użyj trybu automatycznego",
      ask: "Zatwierdź zmianę",
      restore: "Zatwierdź powrót do",
      stop: "Zatrzymaj sterowanie automatyczne",
      error: "Nie udało się wykonać prośby. Sprawdź aktualny stan.",
      safety: "Oczekiwanie na nowy odczyt lub bezpieczne okno ogrzewania.",
      owner: "DCM steruje korektą komfortu",
      sent: "Wysłano prośbę. Oczekiwanie na kolejną aktualizację.",
      readonly: "W tym trybie urządzenie nie jest zmieniane.",
    },
    nl: {
      source: "Controleer de bron en de opgeslagen Comfort Trim-instellingen. Laat andere regelaars ongewijzigd.",
      preferences: "Controleer de geïmporteerde instellingen en het vaste kamerdoel in Regeling.",
      target: "Kies in Regeling uitdrukkelijk de stand en het verwarmingsdoel.",
      title: "Automatische controle",
      ready: "Koppeling, terugmelding en beheer gecontroleerd. Geen testopdracht verstuurd.",
      verifying: "De reactie van het toestel wordt gecontroleerd. Verdere wijzigingen zijn gepauzeerd.",
      verified: "De onafhankelijke meting bevestigt de aanpassing.",
      monitoring: "DCM bewaakt Comfort Trim.",
      waiting: "Er is nu geen aanpassing nodig of toegestaan.",
      blocked: "Regeling geblokkeerd",
      pair: "Controleer het gekoppelde toestel en de onafhankelijke terugmeldsensor.",
      ownership: "Een andere regeling of onduidelijk beheer verhindert de overname.",
      failed: "De reactie kon niet worden bevestigd. Verdere opdrachten zijn geblokkeerd. Controleer het toestel voor herstel.",
      consent: "Kies Uitvoeren voor automatische aanpassingen en herstel met Comfort Trim. DCM neemt de gekoppelde automatisering over.",
      act: "Uitvoeren inschakelen",
      ask: "Wijziging toestaan",
      restore: "Herstel toestaan naar",
      stop: "Automatische regeling stoppen",
      error: "De aanvraag is niet uitgevoerd. Controleer de huidige status.",
      safety: "Wachten op een recente meting of veilige verwarming.",
      owner: "DCM beheert Comfort Trim",
      sent: "Aanvraag verzonden. Wachten op de volgende update.",
      readonly: "In deze modus wijzigt DCM niets aan het toestel.",
    },
    fr: {
      source: "Vérifiez la source et les réglages enregistrés de Comfort Trim. Laissez les autres commandes en place.",
      preferences: "Vérifiez les réglages importés et la consigne ambiante fixe dans Pilotage.",
      target: "Sélectionnez le mode et la cible de chauffage dans Pilotage.",
      title: "Contrôle automatique",
      ready: "Appairage, mesure et pilotage vérifiés. Aucune commande de test envoyée.",
      verifying: "Vérification de la réponse de l’appareil. Les autres modifications sont suspendues.",
      verified: "La mesure indépendante confirme le réglage.",
      monitoring: "DCM surveille Comfort Trim.",
      waiting: "Aucun réglage nécessaire ou permis pour le moment.",
      blocked: "Pilotage bloqué",
      pair: "Vérifiez l’appareil associé et son capteur de retour indépendant.",
      ownership: "Un autre pilote ou une commande non identifiée empêche la prise en charge.",
      failed: "Réponse non vérifiée. Les commandes sont bloquées. Vérifiez l’appareil avant la reprise.",
      consent: "Choisissez Agir pour autoriser les réglages et retours automatiques. DCM remplace l’automatisation liée pour Comfort Trim.",
      act: "Activer Agir",
      ask: "Autoriser le réglage",
      restore: "Autoriser le retour à",
      stop: "Arrêter le pilotage automatique",
      error: "Échec de la demande. Vérifiez l’état actuel.",
      safety: "En attente d’une mesure récente ou de conditions de chauffe sûres.",
      owner: "DCM pilote Comfort Trim",
      sent: "Demande envoyée. Mise à jour en attente.",
      readonly: "Ce mode ne modifie aucun réglage de l’appareil.",
    },
    it: {
      source: "Verifica la fonte e le impostazioni salvate di Comfort Trim. Lascia invariati gli altri controlli.",
      preferences: "Verifica le impostazioni importate e la temperatura ambiente fissa in Controllo.",
      target: "Scegli esplicitamente la modalità e il comando del riscaldamento in Controllo.",
      title: "Controllo automatico",
      ready: "Associazione, riscontro e gestione verificati. Nessun comando di prova inviato.",
      verifying: "Verifica della risposta del dispositivo. Modifiche sospese.",
      verified: "La misura indipendente conferma la regolazione.",
      monitoring: "DCM monitora Comfort Trim.",
      waiting: "Nessuna regolazione necessaria o consentita ora.",
      blocked: "Controllo bloccato",
      pair: "Verifica il dispositivo associato e il sensore di riscontro indipendente.",
      ownership: "Un altro controllo o una gestione incerta impedisce il passaggio.",
      failed: "Risposta non verificata. Ulteriori comandi bloccati. Controlla il dispositivo prima del ripristino.",
      consent: "Scegli Agisci per autorizzare regolazioni e ripristini automatici. DCM sostituisce l’automazione collegata per Comfort Trim.",
      act: "Attiva Agisci",
      ask: "Autorizza modifica",
      restore: "Autorizza ripristino a",
      stop: "Ferma controllo automatico",
      error: "Richiesta non riuscita. Controlla lo stato attuale.",
      safety: "In attesa di una misura recente o di condizioni sicure.",
      owner: "DCM gestisce Comfort Trim",
      sent: "Richiesta inviata. Aggiornamento in attesa.",
      readonly: "Questa modalità non modifica il dispositivo.",
    },
    de: {
      source: "Prüfe die Quelle und die gespeicherten Comfort-Trim-Einstellungen. Lass andere Regler unverändert.",
      preferences: "Prüfe die übernommenen Einstellungen und den festen Raumsollwert unter Steuerung.",
      target: "Wähle unter Steuerung den Modus und das Heizziel ausdrücklich aus.",
      title: "Automatische Steuerung",
      ready: "Verknüpfung, Rückmeldung und Verwaltung geprüft. Kein Testbefehl gesendet.",
      verifying: "Antwort des Geräts wird geprüft. Änderungen ausgesetzt.",
      verified: "Die unabhängige Messung bestätigt die Anpassung.",
      monitoring: "DCM überwacht Comfort Trim.",
      waiting: "Jetzt ist keine Anpassung nötig oder erlaubt.",
      blocked: "Steuerung blockiert",
      pair: "Prüfe das verknüpfte Gerät und den unabhängigen Rückmeldesensor.",
      ownership: "Eine andere Steuerung oder eine unsichere Verwaltung verhindert den Übergang.",
      failed: "Antwort nicht geprüft. Weitere Befehle blockiert. Prüfe das Gerät vor der Wiederherstellung.",
      consent: "Wähle Handeln, um automatische Anpassungen und Wiederherstellungen freizugeben. DCM ersetzt die verknüpfte Automation für Comfort Trim.",
      act: "Handeln aktivieren",
      ask: "Änderung freigeben",
      restore: "Wiederherstellung freigeben auf",
      stop: "Automatische Steuerung stoppen",
      error: "Anfrage fehlgeschlagen. Prüfe den aktuellen Status.",
      safety: "Warte auf eine aktuelle Messung oder sichere Bedingungen.",
      owner: "DCM verwaltet Comfort Trim",
      sent: "Anfrage gesendet. Warte auf Aktualisierung.",
      readonly: "Dieser Modus ändert nichts am Gerät.",
    },
  };

  const detailText = {
    en: ["Decline","Room and target","Return to the original setting after independent confirmation. Ask requires a second decision for the return.","Verify local recovery","Enter the original value measured on the unit after all commands have finished. This verifies recovery and can re-enable the original automation.","Installation","Target","Feedback","Declined. No change was sent.","Stop new adjustments and check the unit locally. Do not retry an uncertain command.","Saved","Effective","Refresh checks","No active permission. Confirm the original automation and its settings."],
    pl: ["Odrzuć","Pomieszczenie i temperatura zadana","Powrót do pierwotnego ustawienia po niezależnym potwierdzeniu. W trybie Pytaj powrót wymaga drugiej decyzji.","Sprawdź przywrócenie na miejscu","Po zakończeniu wszystkich poleceń wpisz pierwotną wartość odczytaną na urządzeniu. Potwierdzi to przywrócenie i pozwoli ponownie włączyć pierwotną automatyzację.","Instalacja","Wartość docelowa","Potwierdzenie","Odrzucono. Nie wysłano żadnej zmiany.","Zatrzymaj nowe zmiany i sprawdź urządzenie na miejscu. Nie powtarzaj niepewnego polecenia.","Zapisany","Rzeczywisty","Odśwież kontrole","Brak aktywnej zgody. Sprawdź pierwotną automatyzację i jej ustawienia."],
    nl: ["Weigeren","Kamer en doel","Terug naar de oorspronkelijke waarde na onafhankelijke bevestiging. Vraag vereist opnieuw toestemming voor herstel.","Lokaal herstel controleren","Voer na alle opdrachten de oorspronkelijke waarde in die u op het toestel meet. Dit kan de oorspronkelijke automatisering weer inschakelen.","Installatie","Doel","Terugmelding","Geweigerd. Geen wijziging verstuurd.","Stop nieuwe aanpassingen en controleer het toestel. Herhaal geen onzekere opdracht.","Opgeslagen","Effectief","Opnieuw controleren","Geen actieve toestemming. Controleer de oorspronkelijke automatisering en instellingen."],
    fr: ["Refuser","Pièce et consigne","Retour au réglage initial après confirmation indépendante. Le mode Demander exige une nouvelle décision pour le retour.","Vérifier la reprise locale","Une fois les commandes terminées, saisissez la valeur initiale mesurée sur l’appareil. Cette vérification peut réactiver l’automatisation initiale.","Installation","Cible","Retour de mesure","Refusé. Aucune modification envoyée.","Arrêtez les réglages et vérifiez l’appareil. Ne répétez pas une commande incertaine.","Enregistré","Effectif","Actualiser les contrôles","Aucune autorisation active. Vérifiez l’automatisation d’origine et ses réglages."],
    it: ["Rifiuta","Ambiente e obiettivo","Ripristino dopo conferma indipendente. In modalità Chiedi occorre approvare anche il ripristino.","Verifica ripristino locale","A comandi conclusi inserisci il valore originale misurato sul dispositivo. La verifica può riattivare l’automazione originale.","Impianto","Destinazione","Riscontro","Rifiutato. Nessuna modifica inviata.","Ferma le regolazioni e controlla il dispositivo. Non ripetere comandi incerti.","Salvato","Effettivo","Aggiorna controlli","Nessuna autorizzazione attiva. Controlla l’automazione originale e le impostazioni."]
  ,
    de: ["Ablehnen","Raum und Ziel","Wiederherstellung nach unabhängiger Bestätigung. Im Modus Fragen muss auch die Wiederherstellung genehmigt werden.","Lokale Wiederherstellung prüfen","Gib nach Abschluss der Befehle den am Gerät gemessenen Ausgangswert ein. Die Prüfung kann die ursprüngliche Automation wieder aktivieren.","Anlage","Ziel","Rückmeldung","Abgelehnt. Keine Änderung gesendet.","Stoppe die Anpassungen und prüfe das Gerät. Wiederhole keine unsicheren Befehle.","Gespeichert","Tatsächlich","Prüfungen aktualisieren","Keine aktive Freigabe. Prüfe die ursprüngliche Automation und die Einstellungen."]
  };
  function resetPanel(card) {
    clearTimeout(card._fieldExpiry);
    clearTimeout(card._nativeTimer);
    card._nativeTimer = null;
    card._nativeRead = null;
    card._nativePanel?.remove();
    card._nativePanel = null;
    card._profileFooter?.remove();
    card._profileFooter = null;
    if (card._pc) card._pc.detail = card._pc.field = null;
    card._nativeKey = null;
  }

  function mount(card) {
    const m = card._m, pc = m.pc;
    const native = m.control?.attributes?.native_control;
    // The first-use Settings view can be scoped to a real installation
    // before a usable plan exists. It must not mount native controls yet.
    const valid = pc.admin && pc.entry && native && nativeStatus(m) && card._hass.connected !== false;
    if (!valid && pc.held && card._nativePanel) {
      card._nativePanel.offline?.(true);
      card.shadowRoot.querySelector("#root .planner-footer")?.remove();
      return;
    }
    // Backend status and binding are language-independent. Keep the same native
    // profile mounted so its own relocalization can retain an unsaved draft.
    const key = valid && JSON.stringify([pc.key, m.tab]);
    if (key !== card._nativeKey) {
      resetPanel(card);
      card._nativeKey = key;
    }
    if (!valid) return;
    if ((m.tab === "control" || (m.tab === "settings" && native.commissioning)) && native.planner_api === 1
        && !pc.pendingNative && !card._nativeRead && !card._nativeTimer) {
      const token = card._nativeRead = {};
      if (m.tab === "control" && native.field_api === 1) {
        const started = performance.now();
        card._hass.callWS({type:"daikin_cycle_ml/native_commission", entry_id:pc.entry, action:"field_status"})
          .catch(() => null).then(data => {
            if (card._nativeKey !== key || card._pc !== pc || pc.fieldRequest !== token) return;
            pc.field = data?.entry === pc.entry ? data : null;
            pc.fieldAt = started;
            clearTimeout(card._fieldExpiry);
            const deadlines = Object.values(pc.field?.backends || {}).flatMap(row =>
              [row.supervised, row.autonomous, row.removal].filter(g => g?.status === "GO" && g.expires > data.checked)
                .map(g => (g.expires - data.checked)*1000));
            const remaining = Math.min(30000,...deadlines) - (performance.now()-started);
            if (deadlines.length) card._fieldExpiry = setTimeout(() => {
              if (card._pc === pc && pc.field === data && pc.fieldAt === started) {
                pc.field = null;
                card._draw(true);
              }
            }, Math.max(0, remaining));
            card._draw(true);
          });
        pc.fieldRequest = token;
      }
      card._hass.callWS({type:"daikin_cycle_ml/native_commission", entry_id:pc.entry, action:"planner_status"})
        .then(data => {
          if (card._nativeRead !== token) return;
          pc.detail = data?.entry === pc.entry ? data : null;
          pc.reportAt = performance.now();
        }, () => { if (card._nativeRead === token) pc.detail = null; })
        .finally(() => {
          if (card._nativeRead !== token || card._pc !== pc) return;
          card._nativeRead = null;
          card._nativeTimer = setTimeout(() => {
            card._nativeTimer = null;
            if (card.isConnected) card._draw(true);
          }, 15000);
          card._draw(true);
        });
    }
    const resume = m.tab === "control" && pc.detail?.state === "supervised" && pc.detail.feedback;
    const feature = m.tab === "control" ? pc.profile : null;
    if (!feature && card._profileFooter) {
      card._profileFooter.remove();
      card._profileFooter = null;
    }
    const name = feature ? "dcm-native-preferences" : resume ? "dcm-native-commission" : null;
    const panelKey = JSON.stringify([name, feature, pc.sensor, resume]);
    if (card._nativePanel && card._nativePanelKey !== panelKey) {
      card._nativePanel.remove();
      card._nativePanel = null;
    }
    if (!name) {
      card._nativePanel?.remove();
      card._nativePanel = null;
      return;
    }
    if (!customElements.get(name)) {
      customElements.whenDefined(name).then(() => { if (card._nativeKey === key) card._draw(true); });
      return;
    }
    if (!card._nativePanel) {
      const panel = card._nativePanel = document.createElement(name);
      panel.dataset.plannerEmbedded = "true";
      panel.setConfig({entity:pc.sensor, feedback:resume, feature, fixedFeature:!!feature,
        title:feature ? P.words(m.lang)["n_" + feature] || (T[m.lang] || T.en).names[feature] : undefined});
      card._nativePanelKey = panelKey;
      card.shadowRoot.querySelector("ha-card").append(panel);
    }
    // The state of this function on top, and its explanation in a fold (#1828).
    card._nativePanel.hero = !feature ? null : () => {
      const now = describe(card._m,feature,[]), L = P.words(card._m.lang), K = P.look, [icon,color] = P.pages.icon(feature);
      return K.hero(icon,K.C[color],now.chip,"",`<p${now.attrs}>${P.model.esc(now.line)}</p>`) + now.after
        + `<details class="dp-fold"><summary><span><b>${P.model.esc(L.f_about)}</b><small>${P.model.esc(L.f_about_s)}</small></span></summary><div class="dp-db pc-about">${now.about}</div></details>`;
    };
    if (feature) card._nativePanel.heading = P.words(m.lang)["n_" + feature] || (T[m.lang] || T.en).names[feature];
    card._nativePanel.hass = card._hass;
    card._nativePanel.showHero?.();
    card._nativePanel.offline?.(false);
    if (feature) {
      const footer = card.shadowRoot.querySelector("#root .planner-footer");
      if (footer && !card._profileFooter) {
        card._profileFooter = footer;
        footer.style.margin = "0 14px 14px";
        card._nativePanel.after(footer);
      } else if (footer) footer.remove();
    }
    if (feature && pc.focusProfile) {
      pc.focusProfile = false;
      card._nativePanel.querySelector("[data-profile-heading]")?.focus({preventScroll:true});
      const top = card._nativePanel.getBoundingClientRect?.().top;
      if (top < 64 || top > window.innerHeight / 2) card._nativePanel.scrollIntoView({block:"start"});
    }
  }


  const problems = {
      missing_or_ambiguous_feedback:"pair", independent_feedback_required:"pair", untrusted_feedback:"untrusted",
      feedback_disagrees:"mismatch", binding_changed:"changed", unverified_main_zone:"zone",
      write_budget:"budget", write_reserve:"budget", learning_paused:"learning", recovery_required:"recovery",
      target_offline:"unavailable", missing_target:"no_control", review_required:"connect", tank_weather_dependent:"weather", unsupported_operation:"unsupported",
    competing_owner:"owner", schedule_unconfirmed:"schedule_unconfirmed", quota_unknown:"quota_unknown", p1p2_step_needed:"p1p2_step", cloud_check:"cloud_check", tank_curve_changed:"tank_curve", ram_target_unverified:"tank_memory", schedule_unavailable:"schedule", function_running:"function_running", unverified_reference:"untrusted", missing_budget:"budget",
    invalid_readback:"untrusted", device_mismatch:"changed", feedback_disagrees_or_stale:"compare",
    unavailable_or_optimistic:"unavailable", feedback_stale_or_untrusted:"untrusted", p1p2_receipt_unavailable:"untrusted", unit_not_following:"waiting",
  };

  function explain(m, reason) {
    const t = commissioning[m.lang] || commissioning.en, hint = routes[m.lang] || routes.en;
    const why = reason === "unverified_source" ? t.source
        : reason === "unsupported_preferences" ? t.preferences
        : reason === "explicit_mode_and_target" ? t.target
        : ["uncertain_command", "interrupted_handoff", "feedback_mismatch", "manual_takeover"].includes(reason) ? t.failed
        : ["other_writer", "competing_or_unknown_owner", "owner_lost"].includes(reason) ? t.ownership
        : ["no_safe_step", "heating_protection", "readiness_or_override", "write_budget"].includes(reason) ? t.safety : hint.unverified;
    return hint[get(problems,reason)] || why;
  }

  function reportAge(m, check) {
    // The admin response belongs to this tab, user and installation. Never
    // infer freshness from a command, last_changed or a previous tab.
    if (!m.pc?.admin || !check?.feedback || check !== m.pc.detail || check.entry !== m.pc.entry) return null;
    const age = check.feedback_age_s, elapsed = (performance.now() - m.pc.reportAt) / 1000;
    return Number.isFinite(age) && age >= 0 && elapsed >= 0 && elapsed < 30 ? Math.floor(age + elapsed) : null;
  }

  function feedbackProblem(check) {
    return check?.state === "blocked"
      && ["missing_or_ambiguous_feedback","independent_feedback_required"].includes(check.reason);
  }

  function background(m, check) {
    const words = detailText[m.lang] || detailText.en;
    const t = commissioning[m.lang] || commissioning.en, esc = P.model.esc;
    const valid = ["ready", "waiting", "verifying", "monitoring", "verified", "blocked"];
    const phase = valid.includes(check.state) ? check.state : "blocked";
    const reason = check.reason;
    const hint = routes[m.lang] || routes.en;
    let text = t[phase];
    if (phase === "waiting" && reason === "advice_only") text = hint.advice_only || text;
    if (phase === "blocked") {
      const match = feedbackProblem(check) && ["missing","ambiguous"].includes(check.feedback_status);
      text += ". " + (match ? hint[check.feedback_status] : explain(m,reason));
      if (feedbackProblem(check) && check.backend === "onecta") text += " " + hint.onectaOffset;
    }
    const pc = m.pc;
    const button = (action, label) => `<button class="pc-action pc-action-primary" data-pc-native="${action}"`
      + ` data-revision="${esc(check.ticket || "")}"${pc.pendingNative ? " disabled" : ""}>${esc(label)}</button>`;
    let action = "";
    if (pc?.admin && pc.entry) {
      const unit = {kelvin_delta:"K", celsius:"°C"}[check.unit];
      const offer = unit && Number.isFinite(check.baseline) && /^[a-f0-9]{32}$/.test(check.ticket);
      if (check.enrolled) {
        if (check.configured === "ask" && phase === "verified" && offer)
          action = button("ask_return", t.restore + " " + check.baseline + " " + unit);
        else if (check.configured === "act") action = button("stop_unattended", t.stop);
      } else if (phase === "ready" && offer) {
        if (check.configured === "act") action = `<p>${esc(t.consent)}</p>` + button("select_act", t.act);
        if (check.configured === "ask" && Number.isFinite(check.requested))
          action = button("select_ask", t.ask + " " + check.baseline + " → " + check.requested + " " + unit);
      }
    }
    if (check.entry && pc?.admin) {
      if (check.configured === "ask" && check.ticket && action)
        action += button("decline", words[0]);
      if (check.enrolled && check.configured === "ask" && phase === "blocked") action = button("stop_unattended", t.stop);
      if (check.stopping) action = check.pending && check.recovery !== null ? button("reconcile_stopped", words[3]) : "";
      if (check.reason === "declined" || (check.configured === "ask" && check.ticket === "")) text = words[8];
      if (check.pending && phase === "blocked") text += " " + words[9];
      const adjustment = check.adjustment;
      if (adjustment && Number.isFinite(adjustment.before) && Number.isFinite(adjustment.wanted)) {
        const unit = {kelvin_delta:"K",celsius:"°C"}[adjustment.unit] || "";
        const fact = (key, value) => `<p>${esc(hint[key])} · ${esc(value)} ${unit}</p>`;
        action += fact("before",adjustment.before) + fact("wanted",adjustment.wanted)
          + (adjustment.confirmed === true ? fact("confirmed",adjustment.wanted) : "")
          + fact("restore",adjustment.before);
        if (adjustment.confirmed === true && Number.isFinite(adjustment.applied_at)) {
          const time = new Date(adjustment.applied_at*1000).toLocaleString(m.lang,{timeZone:m.hass.config?.time_zone, hourCycle: "h23"});
          action += `<p>${esc((advancedText[m.lang] || advancedText.en)[5])} · ${esc(time)}</p>`;
        }
      }
      const age = reportAge(m, check);
      if (reason === "feedback_disagrees_or_stale" && age !== null && check.backend !== "p1p2") {
        text = t.blocked + ". " + (age > 120 ? hint.stale : hint.compare);
      }
      const lines = [[words[5], check.entry], [words[6], check.target], [words[7], check.feedback]]
        .filter(([, value]) => value).map(([label, value]) => label + " · " + value);
      if (age !== null) lines.push(hint.age + " · " + age + " s");
      if (Number.isFinite(check.room)) lines.push(words[1] + " · " + check.room + " → " + check.setpoint + " °C");
      if (check.configured === "ask") lines.push(words[2]);
      action = lines.map(line => `<p style="overflow-wrap:anywhere">${esc(line)}</p>`).join("") + action;
    }
    if (["off", "advise"].includes(check.configured)) text += " " + t.readonly;
    if (phase === "blocked") {
      const connection = pc?.admin ? `<a class="pc-action" href="/config/integrations/integration/daikin_cycle_ml">${esc(hint.open)}</a>` : "";
      const code = /^[a-z][a-z0-9_]{0,60}$/.test(reason || "") ? esc(reason) : "—";
      action += `<p>${connection} <a href="${COMMISSIONING_GUIDE}" target="_blank" rel="noopener noreferrer">${esc(hint.help)}</a></p>`
        + (advanced(m) ? `<details data-pc-disclosure="reason"${m.controlClosed?.has("reason") ? "" : " open"}><summary>${esc(hint.details)}</summary><code style="overflow-wrap:anywhere">${code}</code></details>` : "");
    }
    const feedback = pc?.responseFor === check && pc.response;
    return `<section class="pc-hero" data-pc-check="${phase}"><small>${esc(t.title)} · Comfort Trim</small>`
      + `<p role="status">${esc(text)}</p>${action}` + (feedback ? `<p role="status">${esc(t[feedback])}</p>` : "") + "</section>";
  }


  function nativeStatus(m) {
    // The redacted runtime payload carries no identifiers. Read it only from
    // the same registered installation and device as the selected cycle.
    const hass = m.hass;
    if (hass?.connected === false) return null;
    const cycleId = m.ids?.cycle_state, controlId = m.ids?.control;
    const cycle = hass?.entities?.[cycleId], control = hass?.entities?.[controlId];
    const cycleState = hass?.states?.[cycleId], controlState = hass?.states?.[controlId];
    const entry = cycleState?.attributes?.configured_entry_id;
    if (typeof entry !== "string" || !entry || !cycle?.device_id
      || cycle.device_id !== control?.device_id
      || cycle.platform !== "daikin_cycle_ml" || cycle.translation_key !== "cycle_state"
      || control.platform !== "daikin_cycle_ml" || control.translation_key !== "control"
      || statusOf(controlState?.state) === "unknown"
      || ["unknown", "unavailable"].includes(cycleState.state)) return null;
    const device = hass.devices?.[cycle.device_id];
    const fallback = device?.config_entry_id
      || (device?.config_entries?.length === 1 ? device.config_entries[0] : null);
    if ((cycle.config_entry_id || fallback) !== entry || (control.config_entry_id || fallback) !== entry
      || (m.pc?.entry && m.pc.entry !== entry)) return null;
    const raw = controlState.attributes?.native_control;
    if (!raw || typeof raw !== "object" || !["off", "ask", "act"].includes(raw.mode)
      || (raw.mode !== "off" && !ACTIVE_PHASES.includes(raw.phase))) return null;
    const managed = raw.planner_api === 1 && m.pc?.admin && m.tab === "control";
    const detail = managed && m.pc.detail;
    const check = managed ? detail || {...raw.commissioning, ticket:null, enrolled:false} : raw.commissioning;
    return {
      check: check?.state && check.state !== "supervised" ? check : null,
      functions: {...(raw.function_modes || {}),
        ...(raw.trim_advice === true && raw.mode === "off" ? {[TRIM]:"advise"} : {})},
      backends: raw.function_backends || {},
      connections: raw.function_connections || {},
      requests: raw.requested_modes || {},
      outcomes: raw.functions || {},
      progress: raw.function_progress || {},
      feedback: raw.function_feedback || {},
      unsuitable: raw.unsuitable_functions || {},
      paused: raw.paused_functions || {},      /* #1613 */
      undo: WAITS.filter(id => ["holding","confirmed"].includes(get(raw.functions,id)) && !get(raw.paused_functions,id)
        && ["ask","act"].includes(get(raw.function_modes,id))),      /* a change that is still in force */
      stopping: Array.isArray(raw.stopping_functions) ? raw.stopping_functions : [],
      advice: raw.native_advice?.decisions || {},
      roomStop: raw.native_advice?.room_stop || null,
      roomNight: raw.native_advice?.room_night || null,      /* #1642 */
      trimGate: raw.native_trim,
      preferences: raw.preferences,
      migration: raw.migration_phases,
      settingsStatus: raw.settings_status,
      mode: detail?.mode || raw.mode, starting: ["starting", "no_source"].includes(raw.phase),
      recovery: raw.recovery_pending === true || raw.phase === "recovery_required",
      qualification: ["unverified", "requires_current_evidence"].includes(raw.qualification) ? raw.qualification : null,
      features: new Set(Array.isArray(raw.features) ? raw.features.filter(id => FUNCTIONS.includes(id)) : []),
    };
  }

  const pausedText = {
    en: ["Paused at your request until {t}.", "Let DCM continue", "That did not work. Try again."],
    pl: ["Wstrzymano na Twoją prośbę do {t}.", "Pozwól DCM działać dalej", "Nie udało się. Spróbuj ponownie."],
    nl: ["Gepauzeerd op jouw verzoek tot {t}.", "Laat DCM weer regelen", "Dat lukte niet. Probeer opnieuw."],
    fr: ["En pause à votre demande jusqu’à {t}.", "Laisser DCM continuer", "Cela n’a pas fonctionné. Réessayez."],
    it: ["In pausa su tua richiesta fino alle {t}.", "Lascia continuare DCM", "Non ha funzionato. Riprova."],
    de: ["Auf deinen Wunsch pausiert bis {t}.", "DCM weiter regeln lassen", "Das hat nicht geklappt. Versuche es erneut."],
  };

  function pausedLine(m, state, id) {
    const until = Object.hasOwn(state?.paused || {}, id) ? state.paused[id] : null;
    if (!Number.isFinite(until) || until * 1000 <= Date.now()) return "";
    const zone = m.hass?.config?.time_zone, L = pausedText[m.lang] || pausedText.en, esc = P.model.esc, asked = m.pc?.resume;
    const now = asked?.id === id && asked.until === until ? asked.state : "";
    if (now === "done") return "";
    const line = L[0].replace("{t}", new Date(until * 1000).toLocaleTimeString(m.lang,
      { hour: "2-digit", minute: "2-digit", hourCycle: "h23", ...(zone ? { timeZone: zone } : {}) }));
    return `<small class="pc-todo" data-pc-paused role="status">${esc(line)}${now === "failed" ? " " + esc(L[2]) : ""}</small>`
      + (m.pc?.admin && m.pc.entry ? `<button type="button" class="btn" data-pc-resume="${id}"${now === "sending" ? " disabled" : ""}>${esc(L[1])}</button>` : "");
  }

  const followUp = {
    en: ["Chosen", "Now", "Wait for independent readback. Do not repeat the command.", "Check the original setting and verify the return.", "Check the device locally. Resolve any override before resuming.", "Another controller may own this target. Check pairing before enabling.", "Wait for the original controller to be verified.", "Matched meter windows", "Estimated cost saved", "No comparable reading", "Return verified", "Wait for a compatible forecast and fresh inputs.", "Hot water has priority. Check the tank reserve and schedule.", "Solar heating has priority over tariff heating.", "Waiting for learning to finish and readings to settle.", "Check model and adapter support for this action.", "Check the active heating schedule and away preset.", "Waiting: the heat pump and the house together could go over your power limit."],
    pl: ["Wybrane", "Teraz", "Poczekaj na niezależny odczyt. Nie powtarzaj polecenia.", "Sprawdź pierwotne ustawienie i potwierdź powrót.", "Sprawdź urządzenie na miejscu. Przed wznowieniem usuń ręczne zmiany.", "Tą wartością może sterować inny kontroler. Przed włączeniem sprawdź połączenie.", "Poczekaj na potwierdzenie pierwotnego kontrolera.", "Zgodne okna pomiarowe licznika", "Szacowany zaoszczędzony koszt", "Brak porównywalnego odczytu", "Powrót potwierdzony", "Poczekaj na odpowiednią prognozę i nowe dane.", "Pierwszeństwo ma CWU. Sprawdź zapas w zasobniku i harmonogram.", "Ogrzewanie energią słoneczną ma pierwszeństwo przed ogrzewaniem według taryfy.", "Oczekiwanie na koniec uczenia i ustabilizowanie odczytów.", "Sprawdź, czy model i połączenie obsługują to działanie.", "Sprawdź aktywny harmonogram ogrzewania i tryb nieobecności.", "Oczekiwanie: pompa ciepła i dom razem mogłyby przekroczyć Twój limit mocy."],
    nl: ["Gekozen", "Nu", "Wacht op onafhankelijke bevestiging. Herhaal de opdracht niet.", "Controleer de oorspronkelijke instelling en bevestig het herstel.", "Controleer het toestel lokaal. Los handmatige wijzigingen op voor je hervat.", "Mogelijk stuurt een andere regeling dit doel aan. Controleer de koppeling.", "Wacht op verificatie van de oorspronkelijke regeling.", "Vergelijkbare meetperiodes", "Geschatte kostenbesparing", "Geen vergelijkbare meting", "Herstel bevestigd", "Wacht op een passende voorspelling en actuele gegevens.", "Warm water heeft voorrang. Controleer de voorraad en het schema.", "Verwarmen met zonne-energie krijgt voorrang op tariefsturing.", "Wacht tot de leerperiode voorbij is en de metingen stabiel zijn.", "Controleer of dit model en deze adapter de actie ondersteunen.", "Controleer het verwarmingsschema en de afwezigheidsstand.", "Wacht: de warmtepomp en het huis samen kunnen boven je piekgrens komen."],
    fr: ["Choisi", "Actuel", "Attendez une lecture indépendante. Ne répétez pas la commande.", "Vérifiez la valeur initiale et confirmez le retour.", "Vérifiez l’appareil sur place et toute intervention manuelle avant de reprendre.", "Une autre commande peut agir sur cette cible. Vérifiez le couplage.", "Attendez la vérification de la commande initiale.", "Périodes de mesure comparables", "Économie estimée", "Aucune mesure comparable", "Retour confirmé", "Attendez une prévision compatible et des données récentes.", "L’eau chaude est prioritaire. Vérifiez la réserve et le programme.", "Le chauffage solaire passe avant le tarif.", "Attendez la fin de l’apprentissage et des mesures stables.", "Vérifiez la compatibilité du modèle et de l’adaptateur.", "Vérifiez le programme de chauffage et le mode absence.", "En attente : la pompe à chaleur et la maison pourraient dépasser votre limite de puissance."],
    it: ["Scelto", "Ora", "Attendi una lettura indipendente. Non ripetere il comando.", "Verifica il valore iniziale e conferma il ripristino.", "Verifica il dispositivo e gli interventi manuali prima di riprendere.", "Un altro comando potrebbe agire sullo stesso obiettivo. Verifica l’abbinamento.", "Attendi la verifica del controllo originale.", "Periodi di misura comparabili", "Risparmio stimato", "Nessuna misura comparabile", "Ripristino confermato", "Attendi previsioni compatibili e dati aggiornati.", "L’acqua calda ha la priorità. Verifica riserva e programma.", "Il riscaldamento solare ha priorità sulla tariffa.", "Attendi la fine dell’apprendimento e misure stabili.", "Verifica se modello e adattatore supportano questa azione.", "Verifica il programma di riscaldamento e la modalità assenza.", "In attesa: la pompa di calore e la casa insieme potrebbero superare il tuo limite di potenza."]
  ,
    de: ["Gewählt", "Aktuell", "Warte auf einen unabhängigen Messwert. Wiederhole den Befehl nicht.", "Prüfe den Ausgangswert und bestätige die Wiederherstellung.", "Prüfe das Gerät und manuelle Eingriffe, bevor du fortfährst.", "Ein anderer Befehl könnte auf dasselbe Ziel wirken. Prüfe die Verknüpfung.", "Warte auf die Prüfung der ursprünglichen Steuerung.", "Vergleichbare Messzeiträume", "Geschätzte Einsparung", "Keine vergleichbare Messung", "Wiederherstellung bestätigt", "Warte auf passende Vorhersagen und aktuelle Daten.", "Warmwasser hat Vorrang. Prüfe Reserve und Zeitplan.", "Solares Heizen hat Vorrang vor dem Tarif.", "Warte auf das Ende der Lernphase und stabile Messungen.", "Prüfe, ob Modell und Adapter diese Aktion unterstützen.", "Prüfe den Heizzeitplan und den Abwesenheitsmodus.", "Wartet: Wärmepumpe und Haus könnten zusammen deine Leistungsgrenze überschreiten."]
  };

  // Mode describes what DCM is permitted to do, never that a command was sent.
  const modeDetails = {
    en: {requested:"Requested", effective:"Effective", blocked:"Requested mode is not active yet.", off:"No new actions.", advise:"Recommendations only. No new device changes.", ask:"New device changes require your approval.", act:"May act automatically, only while safety checks pass.", unknown:"No verified effective mode.", guard:"Internal protection only, no device command.", consent:"Review the connection and authorize in this function’s settings.", waiting:"Waiting for the conditions required by this function."},
    nl: {requested:"Gevraagd", effective:"Actief", blocked:"Gevraagde stand is nog niet actief.", off:"Geen nieuwe acties.", advise:"Alleen advies. Geen nieuwe toestelwijzigingen.", ask:"Nieuwe toestelwijzigingen vereisen je toestemming.", act:"Kan automatisch sturen, alleen als de veiligheidscontroles slagen.", unknown:"Geen bevestigde actieve stand.", guard:"Alleen interne beveiliging, geen toestelopdracht.", consent:"Controleer de koppeling en geef toestemming in de instellingen van deze functie.", waiting:"Wacht op de voorwaarden voor deze functie."},
    fr: {requested:"Demandé", effective:"Effectif", blocked:"Le mode demandé n’est pas encore actif.", off:"Aucune nouvelle action.", advise:"Conseils uniquement. Aucune nouvelle modification de l’appareil.", ask:"Toute nouvelle modification nécessite votre accord.", act:"Peut agir automatiquement, uniquement si les contrôles de sécurité réussissent.", unknown:"Aucun mode effectif confirmé.", guard:"Protection interne uniquement, aucune commande de l’appareil.", consent:"Vérifiez la liaison et autorisez le pilotage dans les réglages de cette fonction.", waiting:"Attente des conditions requises par cette fonction."},
    it: {requested:"Richiesto", effective:"Effettivo", blocked:"La modalità richiesta non è ancora attiva.", off:"Nessuna nuova azione.", advise:"Solo consigli. Nessuna nuova modifica al dispositivo.", ask:"Le nuove modifiche richiedono la tua approvazione.", act:"Può agire automaticamente, solo se i controlli di sicurezza sono superati.", unknown:"Nessuna modalità effettiva verificata.", guard:"Solo protezione interna, nessun comando al dispositivo.", consent:"Verifica il collegamento e autorizza il controllo nelle impostazioni della funzione.", waiting:"In attesa delle condizioni richieste dalla funzione."},
    de: {requested:"Gewünscht", effective:"Wirksam", blocked:"Der gewünschte Modus ist noch nicht aktiv.", off:"Keine neuen Aktionen.", advise:"Nur Empfehlungen. Keine neuen Geräteänderungen.", ask:"Neue Geräteänderungen benötigen deine Freigabe.", act:"Kann automatisch steuern, nur wenn die Sicherheitsprüfungen erfolgreich sind.", unknown:"Kein bestätigter wirksamer Modus.", guard:"Nur interner Schutz, kein Gerätebefehl.", consent:"Prüfe die Verknüpfung und erteile die Freigabe in den Einstellungen dieser Funktion.", waiting:"Warte auf die erforderlichen Bedingungen dieser Funktion."},
    pl: {requested:"Żądany", effective:"Efektywny", blocked:"Żądany tryb nie jest jeszcze aktywny.", off:"Brak nowych działań.", advise:"Tylko zalecenia. Bez nowych zmian urządzenia.", ask:"Nowe zmiany urządzenia wymagają Twojej zgody.", act:"Może działać automatycznie tylko po pomyślnych kontrolach bezpieczeństwa.", unknown:"Brak potwierdzonego trybu efektywnego.", guard:"Tylko ochrona wewnętrzna, bez polecenia do urządzenia.", consent:"Sprawdź połączenie i udziel zgody w ustawieniach tej funkcji.", waiting:"Oczekiwanie na warunki wymagane przez tę funkcję."}
  };

  /* Ask or Automatic of one function in the card's language; null while it only advises, is off or is unknown. */
  function actingMode(m, id) {
    const mode = nativeStatus(m)?.functions?.[id];
    return ["ask", "act"].includes(mode)
      ? {mode, label: (T[m.lang] || T.en).mode[mode], text: (modeDetails[m.lang] || modeDetails.en)[mode]} : null;
  }

  function profileModeText(lang, t, requested, effective, id, blocked) {
    const {esc} = P.model, w = modeDetails[lang] || modeDetails.en, n = nativeText[lang] || nativeText.en;
    const valid = ["off","advise","ask","act"].includes(requested);
    const reason = id === "learning_phase_guard" && effective === "act" ? w.guard : w[effective] || w.unknown;
    return (valid ? `<small data-pc-requested="${requested}">${esc(w.requested)}: ${esc(t.mode[requested])}</small>` : "")
      + `<small data-pc-effective="${effective}">${esc(w.effective)}: ${esc(t.mode[effective] || n.unknown)} · ${esc(reason)}</small>`
      + (blocked ? `<small data-pc-blocked>${esc(w.blocked)}</small>` : "");
  }


  function nextCheck(phase, result) {
    if (phase === "recovery" || ["manual_takeover","recovery_required","readback_timeout"].includes(result)) return 4;
    if (["competing_owner","resource_in_use","conflicting_owner","owner_lost"].includes(result)) return 5;
    if (phase === "readback_pending") return 2;
    if (phase === "return_pending" || result === "release_pending") return 3;
    if (["disabling","deleting","recreating","enabling","handback_pending"].includes(phase)) return 6;
    if (["forecast_conflict","unverified_prediction","defrost_rescheduled"].includes(result)) return 11;
    if (["hot_water_priority","protect_tank_reserve","scheduled_reheat_overlap"].includes(result)) return 12;
    if (result === "heating_schedule") return 16;
    if (result === "solar_priority") return 13;
    if (result === "peak_limit") return 17;
    if (result === "learning_paused") return 14;
    if (["unsupported_mapping","unsupported_operation","p1p2_capability_unverified"].includes(result)) return 15;
    return 0;
  }

  // Match FUNCTIONS in display order. No adapter gains eligibility from this text.
  const guidance = {
    en: [
      "Check the heating offset and its independent reading, or a supported temporary water target.",
      "Check tank reserve and disinfection first. Match the boost, temporary target or Onecta schedule to its own device report.",
      "Check measured surplus, battery priority and peak demand. Verify the offset or Onecta room target independently.",
      "Check the forecast and tariff window. A fixed price needs an efficiency gain. Verify the offset or Onecta room target.",
      "Connect heating on/off under Configure → Main and backup controller. Any room sensor works. Check room demand and minimum run and rest times.",
      "Limit cycling when it is mild and the room is warm enough. A hybrid on P1/P2 uses quiet mode. On other models DCM turns space heating off and on through Onecta or P1/P2. Hot water keeps running.",
      "Pause new actions during learning. Two fresh readings outside learning allow starts again. No device command.",
      "Check all four ordered points on a P1/P2 hybrid, the weekly interval and write budget. All-electric field settings are unsupported.",
      "Use local Home Assistant time. Check room comfort and minimum hold. Only a verified P1/P2 hybrid can use this selector. Stop mild-weather control first."
    ],
    pl: [
      "Sprawdź przesunięcie ogrzewania i jego niezależny odczyt albo obsługiwaną tymczasową temperaturę wody.",
      "Najpierw sprawdź zapas w zasobniku i dezynfekcję. Doładowanie, tymczasowa temperatura lub harmonogram Onecta muszą mieć własny odczyt z urządzenia.",
      "Sprawdź zmierzoną nadwyżkę, priorytet baterii i szczytowy pobór. Osobno potwierdź przesunięcie lub temperaturę pokojową w Onecta.",
      "Sprawdź prognozę i okno taryfowe. Przy stałej cenie potrzebny jest zysk sprawności. Potwierdź przesunięcie lub temperaturę pokojową w Onecta.",
      "Połącz włączanie i wyłączanie ogrzewania w Konfiguruj → Sterownik główny i zapasowy. Wystarczy dowolny czujnik pokojowy. Sprawdź zapotrzebowanie pomieszczenia oraz minimalny czas pracy i przerwy.",
      "Ogranicza taktowanie, gdy jest łagodnie i wystarczająco ciepło w pomieszczeniu. Hybryda na P1/P2 używa trybu cichego. W innych modelach DCM wyłącza i włącza ogrzewanie pomieszczeń przez Onecta lub P1/P2. CWU działa dalej.",
      "Wstrzymuje nowe działania podczas uczenia. Dwa nowe odczyty poza uczeniem pozwalają je wznowić. Nie wysyła polecenia do urządzenia.",
      "Sprawdź cztery uporządkowane punkty na hybrydzie z P1/P2, odstęp tygodniowy i limit zapisów. Ustawienia instalatora w modelach całkowicie elektrycznych nie są obsługiwane.",
      "Używany jest czas lokalny Home Assistant. Sprawdź komfort w pomieszczeniu i minimalny czas utrzymania. Tego przełącznika może używać tylko zweryfikowana hybryda na P1/P2. Najpierw wyłącz ochronę przy łagodnej pogodzie."
    ],
    nl: [
      "Controleer de verwarmingscorrectie met een onafhankelijke meting of kies een ondersteund tijdelijk waterdoel.",
      "Controleer de tankreserve en desinfectie. Koppel de boost, het tijdelijke doel of het Onecta-schema aan de juiste terugmelding.",
      "Controleer het gemeten overschot, de batterijprioriteit en de piek. Verifieer de correctie of het Onecta-kamerdoel onafhankelijk.",
      "Controleer de voorspelling en het tariefvenster. Een vast tarief vereist efficiëntiewinst. Verifieer de correctie of het Onecta-kamerdoel.",
      "Koppel verwarming aan/uit via Configureren → Hoofd- en reserveregelaar. Elke kamersensor werkt. Controleer de warmtevraag en de minimale draai- en rusttijd.",
      "Beperk pendelen als het zacht is en de kamer warm genoeg is. Een hybride op P1/P2 gebruikt de stille modus. Bij andere modellen zet DCM de verwarming uit en aan via Onecta of P1/P2. Warm water blijft werken.",
      "Pauzeer nieuwe acties tijdens het leren. Twee verse metingen buiten de leerfase laten starten weer toe. Geen toestelcommando.",
      "Controleer de vier geordende punten op een P1/P2-hybride, de weektermijn en het schrijfbudget. Geen veldinstellingen voor volledig elektrische toestellen.",
      "Gebruik de lokale tijd van Home Assistant. Controleer het kamercomfort en de minimumduur. Alleen voor een geverifieerde P1/P2-hybride. Stop eerst de pendelbeperking."
    ],
    fr: [
      "Vérifiez la correction de chauffage avec une mesure indépendante ou une consigne d’eau temporaire compatible.",
      "Vérifiez la réserve et la désinfection du ballon. Associez la marche forcée, la consigne temporaire ou le programme Onecta au bon retour.",
      "Vérifiez le surplus mesuré, la priorité batterie et la pointe. Confirmez la correction ou la consigne ambiante Onecta par une mesure indépendante.",
      "Vérifiez les prévisions et le tarif. Un prix fixe exige un gain de rendement. Vérifiez la correction ou la consigne ambiante Onecta.",
      "Associez le chauffage marche/arrêt via Configurer → Régulateur principal et de secours. Tout capteur de pièce convient. Vérifiez la demande et les durées minimales de marche et de repos.",
      "Limitez les cycles quand il fait doux et que la pièce est assez chaude. Un hybride sur P1/P2 utilise le mode silencieux. Sur les autres modèles, DCM coupe et relance le chauffage par Onecta ou P1/P2. L’eau chaude continue.",
      "Suspendez les démarrages pendant l’apprentissage. Deux relevés récents hors apprentissage autorisent la reprise. Aucune commande à la pompe.",
      "Vérifiez les quatre points ordonnés sur un hybride P1/P2, le délai hebdomadaire et le budget. Réglages terrain indisponibles en tout électrique.",
      "Utilisez l’heure locale de Home Assistant. Vérifiez le confort et la durée minimale. Hybride P1/P2 vérifié uniquement. Arrêtez d’abord la protection mi-saison."
    ],
    it: [
      "Controlla la correzione con una lettura indipendente o usa una temperatura dell’acqua temporanea compatibile.",
      "Verifica riserva e disinfezione del serbatoio. Abbina il boost, il valore temporaneo o il programma Onecta alla rispettiva lettura.",
      "Verifica surplus misurato, priorità della batteria e picco. Conferma la correzione o la temperatura ambiente Onecta con una lettura indipendente.",
      "Verifica previsioni e tariffa. A prezzo fisso serve un guadagno di efficienza. Conferma la correzione o la temperatura ambiente Onecta.",
      "Collega riscaldamento acceso/spento in Configura → Controllore principale e di riserva. Va bene qualsiasi sensore ambiente. Verifica la richiesta e i tempi minimi di funzionamento e riposo.",
      "Limita i cicli quando è mite e la stanza è abbastanza calda. Un ibrido su P1/P2 usa la modalità silenziosa. Sugli altri modelli DCM spegne e riaccende il riscaldamento tramite Onecta o P1/P2. L’acqua calda continua.",
      "Sospendi gli avvii durante l’apprendimento. Due letture recenti fuori dalla fase di apprendimento consentono la ripresa. Nessun comando alla pompa.",
      "Controlla i quattro punti in ordine su un ibrido P1/P2, l’intervallo settimanale e il budget. Impostazioni di campo non disponibili sui modelli elettrici puri.",
      "Usa l’ora locale di Home Assistant. Controlla comfort e durata minima. Solo per ibridi P1/P2 verificati. Ferma prima la protezione clima mite."
    ],
    de: [
      "Prüfe die Heizkorrektur mit einer unabhängigen Messung oder nutze einen unterstützten temporären Wassersollwert.",
      "Prüfe Speicherreserve und Desinfektion. Ordne Boost, temporären Sollwert oder Onecta-Zeitplan der passenden Rückmeldung zu.",
      "Prüfe Überschuss, Batterievorrang und Spitzenlast. Bestätige Korrektur oder Onecta-Raumsollwert unabhängig.",
      "Prüfe Prognose und Tarifzeit. Ein Festpreis erfordert einen Effizienzgewinn. Prüfe Korrektur oder Onecta-Raumsollwert.",
      "Verbinde Heizung ein/aus unter Konfigurieren → Haupt- und Ersatzregler. Jeder Raumsensor funktioniert. Prüfe Wärmebedarf sowie Mindestlauf- und Ruhezeit.",
      "Begrenze Takten, wenn es mild und der Raum warm genug ist. Ein Hybrid an P1/P2 nutzt den leisen Modus. Bei anderen Modellen schaltet DCM die Heizung über Onecta oder P1/P2 aus und ein. Warmwasser läuft weiter.",
      "Pausiere Starts während des Lernens. Zwei frische Messungen außerhalb der Lernphase erlauben neue Starts. Kein Gerätebefehl.",
      "Prüfe vier geordnete Punkte am P1/P2-Hybridgerät, Wochenfrist und Schreibbudget. Keine Feldeinstellungen bei rein elektrischen Geräten.",
      "Nutze die Ortszeit von Home Assistant. Prüfe Raumkomfort und Mindestdauer. Nur für geprüfte P1/P2-Hybridgeräte. Beende zuerst den Schutz bei mildem Wetter."
    ]
  };
  const reviewStop = {en:"Review or stop",
  pl:"Sprawdź lub zatrzymaj",nl:"Nakijken of stoppen",fr:"Vérifier ou arrêter",it:"Verifica o arresta",de:"Prüfen oder stoppen"};
  function functionHelp(lang, id, result, phase, stopping, gate, zone) {
    const h = routes[lang] || routes.en, actions = followUp[lang] || followUp.en;
    const why = nextCheck(phase,result);
    const reason = get({fresh_reports_required:"waiting", waiting_for_independent_report:"waiting",
      waiting_for_learning_state:"waiting", qualification_required:"unverified", ambiguous_target:"ambiguous",
      return_reserve:"budget", authority_changed:"changed", binding_changed:"changed", missing_identity:"unverified",
      waiting_readback:"waiting", sending:"waiting", returning:"recovery"},result) || get(problems,result);
    const g = gate?.progress, met = g && g.ready !== false && g.backtest === true && gate.advise_days >= gate.need_days;
    const held = result === "readiness_required" ? h[met && g.scored === false ? "judging" : "requirements"] : "";
    const next = stopping ? h.recovery : why ? actions[why] : reason ? h[reason] : result === "awaiting_consent" ? (modeDetails[lang] || modeDetails.en).consent : held;
    const hint = (guidance[lang] || guidance.en)[FUNCTIONS.indexOf(id)] || h.unverified;
    const p = gate?.progress, learning = [];
    if (p && Number.isInteger(gate.advise_days) && Number.isInteger(gate.need_days)) {
      const date = stamp => Number.isFinite(stamp) ? new Date(stamp * 1000).toLocaleString(lang, {
        timeZone:zone, month:"short",day:"numeric",hour:"2-digit",minute:"2-digit", hourCycle: "h23"}) : "—";
      learning.push(h.advice+" · "+gate.advise_days+"/"+gate.need_days+" · "+
        (gate.advise_days >= gate.need_days ? h.complete : !p.last ? h.pending : p.collecting ? h.collecting : h.paused));
      if (p.reset === "scope") learning.push(h.scope);
      if (p.past > 0) learning.push(h.past+" · "+p.past);
      learning.push(h.since+" · "+date(p.since), h.last+" · "+date(p.last),
        h.score+" · "+(p.scored ? h.ok : h.pending), h.backtest+" · "+(p.backtest ? h.ok : h.pending), h.permission);
    }
    const n = nativeText[lang] || nativeText.en;
    return {hint, next, learning, owner:n.nativeOwner, unknown:n.sourceUnknown, stop:reviewStop[lang] || reviewStop.en};
  }


  function overallMode(state) {
    if (!state) return "unknown";
    const modes = [state.mode, ...FUNCTIONS.map(id => get(state.functions, id))];
    return ["act", "ask", "advise"].find(value => modes.includes(value)) || state.mode;
  }

  function advancedKey(m) {
    const id = m.hass?.user?.id;
    return id ? "dcm.planner.advanced.v1." + id : null;
  }

  function advanced(m) {
    if (m.pc?.advanced !== undefined) return m.pc.advanced;
    const key = advancedKey(m);
    try { return !!key && window.localStorage.getItem(key) === "1"; }
    catch (_) { return false; }
  }

  // This preference changes presentation only. The status, return and stop
  // controls remain outside disclosures, including during a profile review.
  const advancedText = {
    en:["Show more info by default","Last decision","Awaiting approval","Confirmed","Returned","Applied at"],
    pl:["Domyślnie pokazuj więcej informacji","Ostatnia decyzja","Oczekuje na zgodę","Potwierdzono","Przywrócono","Zastosowano o"],
    nl:["Meer info standaard tonen","Laatste beslissing","Wacht op toestemming","Bevestigd","Hersteld","Toegepast om"],
    fr:["Afficher plus d’infos par défaut","Dernière décision","En attente d’accord","Confirmé","Rétabli","Appliqué à"],
    it:["Mostra sempre altre informazioni","Ultima decisione","In attesa di consenso","Confermato","Ripristinato","Applicato alle"],
    de:["Mehr Infos standardmäßig anzeigen","Letzte Entscheidung","Freigabe ausstehend","Bestätigt","Zurückgesetzt","Angewendet um"]
  };

  const feedbackText = {
    en:["Sent. Waiting for the heat pump to confirm","Original setting sent back. Waiting for the heat pump to confirm",
      "The heat pump has not confirmed this yet. After 30 minutes without confirmation, DCM sends your own setting back","Confirmed by the heat pump after {n} s"],
    pl:["Wysłano. Oczekiwanie na potwierdzenie z pompy ciepła","Wysłano przywrócenie pierwotnego ustawienia. Oczekiwanie na potwierdzenie z pompy ciepła",
      "Pompa ciepła jeszcze tego nie potwierdziła. Po 30 minutach bez potwierdzenia DCM wyśle z powrotem Twoje ustawienie","Pompa ciepła potwierdziła po {n} s"],
    nl:["Verstuurd. Wacht op bevestiging van de warmtepomp","Oude instelling teruggestuurd. Wacht op bevestiging van de warmtepomp",
      "De warmtepomp heeft dit nog niet bevestigd. Na 30 minuten zonder bevestiging stuurt DCM je eigen instelling terug","Bevestigd door de warmtepomp na {n} s"],
    fr:["Envoyé. En attente de la confirmation de la pompe à chaleur","Réglage d’origine renvoyé. En attente de la confirmation de la pompe à chaleur",
      "La pompe à chaleur n’a pas encore confirmé. Après 30 minutes sans confirmation, DCM renvoie votre propre réglage","Confirmé par la pompe à chaleur après {n} s"],
    it:["Inviato. In attesa della conferma della pompa di calore","Impostazione originale rinviata. In attesa della conferma della pompa di calore",
      "La pompa di calore non ha ancora confermato. Dopo 30 minuti senza conferma, DCM rinvia la tua impostazione","Confermato dalla pompa di calore dopo {n} s"],
    de:["Gesendet. Warte auf die Bestätigung der Wärmepumpe","Ursprüngliche Einstellung zurückgesendet. Warte auf die Bestätigung der Wärmepumpe",
      "Die Wärmepumpe hat das noch nicht bestätigt. Nach 30 Minuten ohne Bestätigung sendet DCM deine eigene Einstellung zurück","Von der Wärmepumpe bestätigt nach {n} s"]
  };

  const unsuitableText = {
    en:{chip:"Not available",all_electric:"Your model is all-electric. Most or all of those ignore this setting from P1/P2, while the bridge shows it as done. That is why DCM keeps this function off.",
      model_unconfirmed:"Off: DCM only knows for certain that hybrids take over this setting from P1/P2, and your chosen model is not one of them. Check the model in the DCM settings.",
      no_tank:"Off: DCM found no hot-water tank. If you do have one, set hot water to present in the DCM settings."},
    pl:{chip:"Niedostępne",all_electric:"Twój model jest całkowicie elektryczny. Większość takich modeli lub wszystkie ignorują to ustawienie z P1/P2, choć mostek pokazuje, że je wykonano. Dlatego DCM pozostawia tę funkcję wyłączoną.",
      model_unconfirmed:"Wyłączone: DCM ma pewność tylko co do hybryd, że przyjmują to ustawienie z P1/P2, a wybrany model nią nie jest. Sprawdź model w ustawieniach DCM.",
      no_tank:"Wyłączone: DCM nie znalazło zasobnika CWU. Jeśli go masz, zaznacz w ustawieniach DCM, że ciepła woda jest dostępna."},
    nl:{chip:"Niet beschikbaar",all_electric:"Je model is volledig elektrisch. De meeste of alle daarvan negeren deze instelling via P1/P2, terwijl de brug ze als uitgevoerd toont. Daarom houdt DCM deze functie uit.",
      model_unconfirmed:"Uit: DCM weet alleen zeker dat hybrides deze instelling via P1/P2 overnemen, en je gekozen model hoort daar niet bij. Controleer het model in de DCM-instellingen.",
      no_tank:"Uit: DCM vond geen boiler. Heb je er wel een, zet warm water dan op aanwezig in de DCM-instellingen."},
    fr:{chip:"Non disponible",all_electric:"Votre modèle est tout électrique. La plupart ou la totalité d’entre eux ignorent ce réglage par P1/P2, alors que la passerelle l’affiche comme effectué. DCM laisse donc cette fonction désactivée.",
      model_unconfirmed:"Désactivé : DCM est seulement certain que les hybrides reprennent ce réglage par P1/P2, et votre modèle n’en fait pas partie. Vérifiez le modèle dans les réglages DCM.",
      no_tank:"Désactivé : DCM n’a trouvé aucun ballon. Si vous en avez un, indiquez eau chaude présente dans les réglages DCM."},
    it:{chip:"Non disponibile",all_electric:"Il tuo modello è solo elettrico. La maggior parte o tutti ignorano questa impostazione via P1/P2, mentre il ponte la mostra come eseguita. Per questo DCM tiene spenta la funzione.",
      model_unconfirmed:"Spenta: DCM sa con certezza solo che gli ibridi applicano questa impostazione via P1/P2, e il modello scelto non è tra questi. Controlla il modello nelle impostazioni DCM.",
      no_tank:"Spenta: DCM non ha trovato un serbatoio. Se lo hai, imposta acqua calda come presente nelle impostazioni DCM."},
    de:{chip:"Nicht verfügbar",all_electric:"Dein Modell ist rein elektrisch. Die meisten oder alle davon ignorieren diese Einstellung über P1/P2, während die Brücke sie als ausgeführt zeigt. Deshalb lässt DCM diese Funktion aus.",
      model_unconfirmed:"Aus: DCM weiß nur bei Hybriden sicher, dass sie diese Einstellung über P1/P2 übernehmen, und dein gewähltes Modell gehört nicht dazu. Prüfe das Modell in den DCM-Einstellungen.",
      no_tank:"Aus: DCM hat keinen Warmwasserspeicher gefunden. Falls du einen hast, stelle Warmwasser in den DCM-Einstellungen auf vorhanden."}
  };

  // What happened to the last command, in place of the general "wait" line.
  /* #1606: DCM learned how fast this room cools and warms up. [too short a rest, too short a run, learned, hour, minute] */
  const waitText = {
    en: ["Heating stays on for now: after a stop the room would be below {on} °C again in about {cool} min, and a stop lasts at least {rest} min. DCM stops from {stop} °C.",
      "Heating stays on for now: after a stop the next run would last only about {warm} min, and the shortest run is {run} min. This protects the compressor. DCM stops from {stop} °C.",
      "Learned from your home: after a stop at {stop} °C the room gets below {on} °C after {cool}. Warming up again takes {warm}."],
    nl: ["De verwarming blijft nog aan: na een stop zou de kamer in ongeveer {cool} min weer onder {on} °C zijn, en een stop duurt minstens {rest} min. DCM stopt vanaf {stop} °C.",
      "De verwarming blijft nog aan: na een stop zou de volgende beurt maar ongeveer {warm} min duren, en de kortste beurt is {run} min. Zo spaart DCM de compressor. DCM stopt vanaf {stop} °C.",
      "Geleerd van je huis: na een stop bij {stop} °C komt de kamer na {cool} onder {on} °C. Weer opwarmen duurt {warm}."],
    fr: ["Le chauffage reste en marche : après un arrêt, la pièce repasserait sous {on} °C en environ {cool} min, et un arrêt dure au moins {rest} min. DCM arrête à partir de {stop} °C.",
      "Le chauffage reste en marche : après un arrêt, le cycle suivant ne durerait qu’environ {warm} min, et le plus court est de {run} min. Cela ménage le compresseur. DCM arrête à partir de {stop} °C.",
      "Appris de votre maison : après un arrêt à {stop} °C, la pièce passe sous {on} °C après {cool}. La réchauffer prend {warm}."],
    it: ["Il riscaldamento resta acceso: dopo una pausa la stanza tornerebbe sotto {on} °C in circa {cool} min e una pausa dura almeno {rest} min. DCM spegne da {stop} °C.",
      "Il riscaldamento resta acceso: dopo una pausa il ciclo successivo durerebbe solo circa {warm} min e il più breve è di {run} min. Così DCM protegge il compressore. DCM spegne da {stop} °C.",
      "Appreso dalla tua casa: dopo una pausa a {stop} °C la stanza scende sotto {on} °C dopo {cool}. Per riscaldarla: {warm}."],
    de: ["Die Heizung bleibt noch an: Nach einer Pause wäre der Raum in etwa {cool} min wieder unter {on} °C, und eine Pause dauert mindestens {rest} min. DCM schaltet ab {stop} °C aus.",
      "Die Heizung bleibt noch an: Nach einer Pause würde der nächste Lauf nur etwa {warm} min dauern, und der kürzeste Lauf ist {run} min. Das schont den Verdichter. DCM schaltet ab {stop} °C aus.",
      "Von deinem Haus gelernt: Nach einer Pause bei {stop} °C kommt der Raum nach {cool} unter {on} °C. Das Aufwärmen dauert {warm}."],
    pl: ["Ogrzewanie pozostaje włączone: po przerwie w pokoju byłoby znowu poniżej {on} °C po około {cool} min, a przerwa trwa co najmniej {rest} min. DCM wyłącza od {stop} °C.",
      "Ogrzewanie pozostaje włączone: po przerwie następny cykl trwałby tylko około {warm} min, a najkrótszy to {run} min. To chroni sprężarkę. DCM wyłącza od {stop} °C.",
      "Wyuczone z Twojego domu: po przerwie przy {stop} °C temperatura w pokoju spada poniżej {on} °C – czas: {cool}. Ponowne ogrzanie – czas: {warm}."],
  };

  /* #1642: [by day, until heating is off, night, below the turnover limit] */
  const nightText = {
    en: ["Night target {night} °C from {from}.", "Night target {night} °C · waits until heating is off.", "Night target {night} °C until {until}.", "Too cold outside: the night target {night} °C does not count now, DCM keeps the day target."],
    nl: ["Nachtdoel {night} °C vanaf {from}.", "Nachtdoel {night} °C · wacht tot de verwarming uit is.", "Nachtdoel {night} °C tot {until}.", "Te koud buiten: het nachtdoel {night} °C telt nu niet, DCM houdt het dagdoel aan."],
    fr: ["Consigne de nuit {night} °C à partir de {from}.", "Consigne de nuit {night} °C · attend l’arrêt du chauffage.", "Consigne de nuit {night} °C jusqu’à {until}.", "Trop froid dehors : la consigne de nuit {night} °C ne compte pas, DCM garde la consigne de jour."],
    it: ["Obiettivo notturno {night} °C dalle {from}.", "Obiettivo notturno {night} °C · attende che il riscaldamento sia spento.", "Obiettivo notturno {night} °C fino alle {until}.", "Troppo freddo fuori: l’obiettivo notturno {night} °C ora non vale, DCM mantiene l’obiettivo diurno."],
    de: ["Nachtziel {night} °C ab {from} Uhr.", "Nachtziel {night} °C · wartet, bis die Heizung aus ist.", "Nachtziel {night} °C bis {until} Uhr.", "Zu kalt draußen: Das Nachtziel {night} °C zählt jetzt nicht, DCM behält das Tagesziel bei."],
    pl: ["Temperatura nocna {night} °C od {from}.", "Temperatura nocna {night} °C · czeka na wyłączenie ogrzewania.", "Temperatura nocna {night} °C do {until}.", "Za zimno na zewnątrz: temperatura nocna {night} °C teraz nie obowiązuje, DCM utrzymuje temperaturę dzienną."],
  };

  /* #1642: a proposal from what this home showed. [warm again, stays warm enough, saving] */
  const nightAdvice = {
    en: ["After {until} the room needs about {min} min to get back to {day} °C, so around {ready}. Want it warm sooner? Set “Day target again from” to an earlier time.", "The room stays warm enough at night: it does not need heat right away at {until}.", "Estimated saving: {kwh} kWh of electricity for a night in which heating can stay off."],
    nl: ["Na {until} heeft de kamer ongeveer {min} min nodig om weer {day} °C te halen, dus tot rond {ready}. Wil je het vroeger warm? Zet ‘Dagdoel weer vanaf’ dan vroeger.", "De kamer blijft ’s nachts warm genoeg: om {until} is niet meteen warmte nodig.", "Geschatte besparing: {kwh} kWh stroom in een nacht waarin de verwarming uit kan blijven."],
    fr: ["Après {until}, la pièce met environ {min} min à revenir à {day} °C, donc vers {ready}. Vous la voulez chaude plus tôt ? Avancez « Consigne de jour à nouveau à partir de ».", "La pièce reste assez chaude la nuit : elle n’a pas besoin de chaleur dès {until}.", "Économie estimée : {kwh} kWh d’électricité pour une nuit où le chauffage peut rester arrêté."],
    it: ["Dopo le {until} la stanza impiega circa {min} min per tornare a {day} °C, quindi verso le {ready}. La vuoi calda prima? Anticipa «Obiettivo diurno di nuovo dalle».", "Di notte la stanza resta abbastanza calda: alle {until} non serve subito calore.", "Risparmio stimato: {kwh} kWh di elettricità in una notte in cui il riscaldamento può restare spento."],
    de: ["Nach {until} Uhr braucht der Raum etwa {min} min, um wieder {day} °C zu erreichen, also bis etwa {ready} Uhr. Soll es früher warm sein? Stelle „Tagesziel wieder ab“ früher ein.", "Der Raum bleibt nachts warm genug: Um {until} Uhr braucht er nicht sofort Wärme.", "Geschätzte Ersparnis: {kwh} kWh Strom in einer Nacht, in der die Heizung aus bleiben kann."],
    pl: ["Po {until} pokój potrzebuje około {min} min, aby wrócić do {day} °C, czyli do około {ready}. Ma być ciepło wcześniej? Ustaw wcześniejszą godzinę w polu „Temperatura dzienna ponownie od”.", "W nocy pokój pozostaje wystarczająco ciepły: o {until} nie potrzebuje od razu ciepła.", "Szacowana oszczędność: {kwh} kWh prądu w noc, w której ogrzewanie może pozostać wyłączone."],
  };

  /* #1923: [when the warm-up starts, still learning] */
  const nightReady = {
    en: ["DCM starts to warm up around {until}, so that the room is at its day target around {ready}.", "DCM does not know yet how fast your room warms up. Until then the day target returns at {ready}."],
    nl: ["DCM begint rond {until} op te warmen, zodat de kamer rond {ready} haar dagdoel haalt.", "DCM weet nog niet hoe snel je kamer opwarmt. Tot dan geldt het dagdoel weer vanaf {ready}."],
    fr: ["DCM commence à chauffer vers {until}, pour que la pièce atteigne sa consigne de jour vers {ready}.", "DCM ne sait pas encore à quelle vitesse la pièce se réchauffe. D’ici là, la consigne de jour revient à {ready}."],
    it: ["DCM inizia a riscaldare verso le {until}, così la stanza raggiunge l’obiettivo diurno verso le {ready}.", "DCM non sa ancora quanto velocemente si scalda la stanza. Fino ad allora l’obiettivo diurno torna alle {ready}."],
    de: ["DCM beginnt gegen {until} Uhr aufzuheizen, damit der Raum gegen {ready} Uhr sein Tagesziel erreicht.", "DCM weiß noch nicht, wie schnell dein Raum warm wird. Bis dahin gilt das Tagesziel wieder ab {ready} Uhr."],
    pl: ["DCM zacznie ogrzewać około {until}, aby pokój osiągnął temperaturę dzienną około {ready}.", "DCM nie wie jeszcze, jak szybko nagrzewa się pokój. Do tego czasu temperatura dzienna wraca o {ready}."],
  };

  /* #1952: how the last morning went. [warm at, still too cold two hours later] */
  const nightLast = {
    en: ["Last warm-up: warm at {warm}, goal {goal}.", "Last warm-up: not yet warm two hours after {goal}."],
    nl: ["Laatste keer: warm om {warm}, doel {goal}.", "Laatste keer: twee uur na {goal} nog niet warm."],
    fr: ["Dernière fois : chaud à {warm}, objectif {goal}.", "Dernière fois : pas encore chaud deux heures après {goal}."],
    it: ["Ultima volta: caldo alle {warm}, obiettivo {goal}.", "Ultima volta: non ancora caldo due ore dopo le {goal}."],
    de: ["Letztes Mal: warm um {warm} Uhr, Ziel {goal} Uhr.", "Letztes Mal: zwei Stunden nach {goal} Uhr noch nicht warm."],
    pl: ["Ostatnim razem: ciepło o {warm}, cel {goal}.", "Ostatnim razem: dwie godziny po {goal} nadal za zimno."],
  };

  function nightTips(m, state, id) {
    const w = id === "room_temp_climate_start_stop" ? state?.roomNight : null, a = w?.advice;
    const text = nightAdvice[m.lang] || nightAdvice.en, {fill, fmt} = P.model;
    const own = !w?.ready || w.phase === "cold" || w.lead_min === 0 ? "" : fill((nightReady[m.lang] || nightReady.en)[w.lead_min ? 0 : 1], w);
    const last = w?.last ? fill((nightLast[m.lang] || nightLast.en)[w.last.warm ? 0 : 1], w.last) : "";
    if (!a) return [own, last].filter(Boolean);
    return [own || (a.warm_min === 0 ? fill(text[1], {until: w.until}) : a.ready && !w.ready
      ? fill(text[0], {until: w.until, min: a.warm_min, day: fmt(a.day_c, 1, m.lang), ready: a.ready}) : ""),
    last, a.saved_kwh > 0 ? fill(text[2], {kwh: fmt(a.saved_kwh, 1, m.lang)}) : ""].filter(Boolean);
  }

  function roomNight(m, state, id) {
    const w = id === "room_temp_climate_start_stop" ? state?.roomNight : null, step = ["day", "waiting", "night", "cold"].indexOf(w?.phase);
    return step < 0 || !Number.isFinite(w.night_c) ? "" : P.model.fill((nightText[m.lang] || nightText.en)[step],
      {night: P.model.fmt(w.night_c, 1, m.lang), from: w.from, until: w.until});
  }

  const spans = {en: ["about", "more than"], nl: ["ongeveer", "meer dan"], fr: ["environ", "plus de"], it: ["circa", "oltre"],
    de: ["etwa", "mehr als"], pl: ["około", "ponad"]};

  /* #1893: EMHASS sets the time. [planned rest, planned heating] */
  const plannedText = {
    en: ["EMHASS plans a rest now: heating may stop from {stop} °C.", "EMHASS plans heating now: after a stop, heating may come back below {target} °C."],
    nl: ["EMHASS plant nu rust: de verwarming mag stoppen vanaf {stop} °C.", "EMHASS plant nu warmte: na een stop mag de verwarming onder {target} °C weer aan."],
    fr: ["EMHASS prévoit une pause : le chauffage peut s’arrêter à partir de {stop} °C.", "EMHASS prévoit du chauffage : après un arrêt, il peut reprendre sous {target} °C."],
    it: ["EMHASS prevede una pausa: il riscaldamento può fermarsi da {stop} °C.", "EMHASS prevede calore: dopo una pausa il riscaldamento può ripartire sotto {target} °C."],
    de: ["EMHASS plant jetzt eine Pause: Die Heizung darf ab {stop} °C stoppen.", "EMHASS plant jetzt Wärme: Nach einer Pause darf die Heizung unter {target} °C wieder starten."],
    pl: ["EMHASS planuje teraz przerwę: ogrzewanie może się wyłączyć od {stop} °C.", "EMHASS planuje teraz ogrzewanie: po przerwie może wrócić poniżej {target} °C."],
  };

  /* #1912: the same from DCM's own plan, with the time until which this block lasts. */
  const ownText = {
    en: ["DCM plans a rest until {until}: heating may stop from {stop} °C.", "DCM plans heating until {until}: after a stop, heating may come back below {target} °C."],
    nl: ["DCM plant rust tot {until}: de verwarming mag stoppen vanaf {stop} °C.", "DCM plant warmte tot {until}: na een stop mag de verwarming onder {target} °C weer aan."],
    fr: ["DCM prévoit une pause jusqu’à {until} : le chauffage peut s’arrêter à partir de {stop} °C.", "DCM prévoit du chauffage jusqu’à {until} : après un arrêt, il peut reprendre sous {target} °C."],
    it: ["DCM prevede una pausa fino alle {until}: il riscaldamento può fermarsi da {stop} °C.", "DCM prevede calore fino alle {until}: dopo una pausa il riscaldamento può ripartire sotto {target} °C."],
    de: ["DCM plant eine Pause bis {until}: Die Heizung darf ab {stop} °C stoppen.", "DCM plant Wärme bis {until}: Nach einer Pause darf die Heizung unter {target} °C wieder starten."],
    pl: ["DCM planuje przerwę do {until}: ogrzewanie może się wyłączyć od {stop} °C.", "DCM planuje ogrzewanie do {until}: po przerwie może wrócić poniżej {target} °C."],
  };

  /* #1912: several targets a day against one target all day. An expectation, not a measured saving. */
  const compareText = {
    en: ["Expected per day: {kwh} kWh less than with {base} °C all day.", "Expected per day: {kwh} kWh more than with {base} °C all day.", "Expected: almost no difference with {base} °C all day.", "About {cash} cheaper.", "About {cash} more expensive."],
    nl: ["Verwacht per dag: {kwh} kWh minder dan met de hele dag {base} °C.", "Verwacht per dag: {kwh} kWh meer dan met de hele dag {base} °C.", "Verwacht: bijna geen verschil met de hele dag {base} °C.", "Ongeveer {cash} goedkoper.", "Ongeveer {cash} duurder."],
    fr: ["Prévu par jour : {kwh} kWh de moins qu’avec {base} °C toute la journée.", "Prévu par jour : {kwh} kWh de plus qu’avec {base} °C toute la journée.", "Prévu : presque aucune différence avec {base} °C toute la journée.", "Environ {cash} de moins.", "Environ {cash} de plus."],
    it: ["Previsto al giorno: {kwh} kWh in meno rispetto a {base} °C tutto il giorno.", "Previsto al giorno: {kwh} kWh in più rispetto a {base} °C tutto il giorno.", "Previsto: quasi nessuna differenza rispetto a {base} °C tutto il giorno.", "Circa {cash} in meno.", "Circa {cash} in più."],
    de: ["Erwartet pro Tag: {kwh} kWh weniger als mit {base} °C den ganzen Tag.", "Erwartet pro Tag: {kwh} kWh mehr als mit {base} °C den ganzen Tag.", "Erwartet: fast kein Unterschied zu {base} °C den ganzen Tag.", "Etwa {cash} günstiger.", "Etwa {cash} teurer."],
    pl: ["Oczekiwane na dzień: {kwh} kWh mniej niż przy {base} °C przez cały dzień.", "Oczekiwane na dzień: {kwh} kWh więcej niż przy {base} °C przez cały dzień.", "Oczekiwane: prawie bez różnicy wobec {base} °C przez cały dzień.", "Około {cash} taniej.", "Około {cash} drożej."],
  };

  function targetsCompared(m, w) {
    const c = w?.compared;
    if (!c || ![c.kwh, c.base_c].every(Number.isFinite)) return "";
    const text = compareText[m.lang] || compareText.en, {fill, fmt, money} = P.model, base = fmt(c.base_c, 1, m.lang);
    const paid = Number.isFinite(c.cost) && Math.abs(c.cost) >= 0.05;
    const energy = Math.abs(c.kwh) < 0.2 ? fill(text[2], {base})
      : fill(text[c.kwh > 0 ? 1 : 0], {kwh: fmt(Math.abs(c.kwh), 1, m.lang), base});
    return energy
      + (paid ? " " + fill(text[c.cost > 0 ? 4 : 3], {cash: money(m.hass, m.lang)(Math.abs(c.cost))}) : "");
  }

  function ownPlanned(m, w) {
    const step = ["rest", "heat"].indexOf(w?.planned), deg = v => P.model.fmt(v, 1, m.lang);
    if (step < 0 || w.own_plan !== true || ![w.stop_c, w.target_c, w.until].every(Number.isFinite) || w.until <= Date.now() / 1000) return "";
    return P.model.fill((ownText[m.lang] || ownText.en)[step], {until: m.hhmm(w.until), stop: deg(w.stop_c), target: deg(w.target_c)});
  }

  /* For the EMHASS tab: what its plan means for the rooms now. */
  function roomPlanned(m) {
    const w = nativeStatus(m)?.roomStop, step = ["rest", "heat"].indexOf(w?.planned);
    if (step < 0 || w.own_plan === true || ![w.stop_c, w.target_c].every(Number.isFinite)) return "";
    const deg = v => P.model.fmt(v, 1, m.lang);
    return P.model.fill((plannedText[m.lang] || plannedText.en)[step], {stop: deg(w.stop_c), target: deg(w.target_c)});
  }

  function roomLearned(m, state, id) {
    const w = id === "room_temp_climate_start_stop" ? state?.roomStop : null, none = {wait: "", learned: ""};
    if (!w || ![w.on_below_c, w.stop_c, w.rest_min, w.run_min].every(Number.isFinite)) return none;
    const text = waitText[m.lang] || waitText.en, {fill, fmt} = P.model;
    const long = n => n < 100 ? n + " min" : fmt(n / 60, 1, m.lang) + ({nl: " uur", de: " Std.", pl: " godz."}[m.lang] || " h");
    const span = (minutes, ok, least) => { const words = spans[m.lang] || spans.en;
      return Number.isFinite(minutes) ? words[0] + " " + long(minutes) : ok ? words[1] + " " + long(least) : null; };
    const cool = span(w.cool_min, w.rest_ok, w.rest_min), warm = span(w.warm_min, w.run_ok, w.run_min);
    const base = {on: fmt(w.on_below_c, 1, m.lang), stop: fmt(w.stop_c, 1, m.lang), rest: w.rest_min, run: w.run_min};
    const waits = w.wait === "rest" && Number.isFinite(w.cool_min) || w.wait === "run" && Number.isFinite(w.warm_min);
    return {
      wait: waits ? fill(text[w.wait === "run" ? 1 : 0], {...base, cool: w.cool_min, warm: w.warm_min}) : ownPlanned(m, w),
      learned: !w.wait && cool && warm ? fill(text[2], {...base, cool, warm}) : "",
    };
  }

  function feedbackLine(m, state, id) {
    const info = get(state?.feedback,id), words = feedbackText[m.lang] || feedbackText.en;
    if (!info) return "";
    const by = get({p1p2:"P1/P2",espaltherma:"ESPAltherma",onecta:"Onecta"},info.by);
    const late = info.rescue && Number.isFinite(info.since) && Date.now()/1000 - info.since > 300;
    const line = info.state === "waiting" ? words[late && !info.returning ? 2 : info.returning ? 1 : 0]
      : info.state === "confirmed" && Number.isFinite(info.seconds) ? P.model.fill(words[3],{n:info.seconds}) : "";
    return line && line + (by ? " · " + by : "");
  }

  function healthPanel(m, state, mode) {
    if (!state) return "";
    const {esc} = P.model, h = routes[m.lang] || routes.en, t = T[m.lang] || T.en;
    const gate = state.trimGate, p = gate?.progress;
    const preference = `<label style="display:block;margin-top:8px;font-size:.88em"><input type="checkbox" data-pc-advanced${advanced(m) ? " checked" : ""}> ${esc((advancedText[m.lang] || advancedText.en)[0])}</label>`;
    const stale = m.hass.states[m.ids.cycle_state]?.attributes?.entity_map?.binary_sensor?.source_stale;
    const live = m.today?.live?.observed && (!stale || m.hass.states[stale]?.state === "off");
    const count = (value, total) => Number.isInteger(value) ? value + " / " + total : "—";
    const yes = ok => ok ? h.ok : h.pending;
    const date = stamp => Number.isFinite(stamp) ? new Date(stamp * 1000).toLocaleString(m.lang, {
      timeZone:m.hass.config?.time_zone, month:"short",day:"numeric",hour:"2-digit",minute:"2-digit", hourCycle: "h23"}) : "—";
    const row = (key, value) => `<div><dt>${esc(h[key])}</dt><dd>${esc(value)}</dd></div>`;
    const recovery = state.recovery || state.check?.stopping || state.check?.phase === "returning";
    const advice = FUNCTIONS.some(id => get(state.functions,id) === "advise");
    const summary = row("monitor", live ? h.active : h.unknown)
      + row("advice",advice ? t.mode.enabled : h.unknown)
      + row("control", mode === "advise" ? t.mode.off : t.mode[mode] || h.unknown);
    const missing = feedbackProblem(state.check);
    const trimAdvice = missing && !recovery && !state.check.enrolled && state.mode === "off"
      && get(state.functions,TRIM) === "advise";
    const owner = adapterLabel(m.lang, state, TRIM, false) || (nativeText[m.lang] || nativeText.en).sourceUnknown;
    const headline = trimAdvice ? `<div data-trim-advice><h4>Comfort Trim · ${esc(h.adviceOnly)}</h4>
      <p><b>${esc(owner)}.</b> ${esc(h.keepAdvice)}</p></div>` : "";
    const progress = !p ? (missing && !state.check?.enrolled
      ? `<p>${esc(h.observation)} · ${esc(h.noHistory)} ${esc(h.waiting_period)}</p>` : "") : `<details data-pc-disclosure="learning"${(m.controlOpen?.has("learning") || (advanced(m) && !m.controlClosed?.has("learning"))) ? " open" : ""}>
      <summary>${esc(h.observation)} · ${esc(count(gate.advise_days,gate.need_days))}</summary>
      <p>${esc(gate.advise_days >= gate.need_days ? h.complete : !p.last ? h.not_started : p.collecting ? h.collecting : h.paused)}</p>
      ${p.reset === "scope" ? `<p>${esc(h.scope)}</p>` : ""}
      <dl>${row("history",count(p.history,p.history_need))}${row("heating",count(p.heating,p.heating_need)+" · "+yes(p.model))}
        ${p.past > 0 ? row("past",p.past) : ""}${row("since",date(p.since))}${row("last",date(p.last))}${row("score",yes(p.scored))}${row("backtest",yes(p.backtest))}</dl>
      <p>${esc(h.permission)}</p></details>`;
    return `<section class="pc-setup-box pc-health" data-pc-health>${headline}<h4>${esc(h.health)}</h4><dl>${summary}</dl>
      ${recovery ? `<p role="status"><b>${esc(h.recovery)}</b></p>` : ""}${progress}${preference}</section>`;
  }

  /* Everything there is to say about one function: a single line for the list, the rest for its own page (#1828). */
  function describe(m, id, installed) {
    const {esc, fill} = P.model, t = T[m.lang] || T.en, n = nativeText[m.lang] || nativeText.en, state = nativeStatus(m), check = state?.check;
    const labels = commissioning[m.lang] || commissioning.en, enabled = id => installed.filter(([, bp]) => bp.blueprint === id && bp.enabled === true).length;
    const rawMode = get(state?.functions, id);
    const ownMode = ["off","advise","ask","act"].includes(rawMode) ? rawMode : null;
    const confirmed = ownMode === "act" || ownMode === "ask" || (state !== null && state.mode !== "off" && id === TRIM);
    const owner = confirmed ? (id === TRIM && check ? labels.owner : n.nativeOwner) : enabled(id) ? fill(n.legacyOwner, {n: enabled(id)})
      : state?.features.has(id) ? n.matched : n.sourceUnknown;
    const active = confirmed && !state?.stopping.includes(id) && !state?.recovery && !state?.starting;
    const device = adapterLabel(m.lang, state, id, active);
    const requested = get(state?.requests, id);
    const fixedNote = id === "cheap_hours_preheat" && m.priceKind === "fixed"
      ? `<small data-pc-fixed-tariff>${esc(t.fixedHint)}</small>` : "";
    const deferredReason = get(state?.preferences?.deferred, id);
    const effective = ownMode || (confirmed ? state.mode : deferredReason || requested === "off" || state?.mode === "off" ? "off" : "unknown");
    const phase = get(state?.migration,id), result = get(state?.outcomes,id) || deferredReason || get(state?.advice,id);
    const why = nextCheck(phase,result);
    const no = unsuitableText[m.lang] || unsuitableText.en, code = get(state?.unsuitable,id), unfit = get(no,code);
    const L = P.words(m.lang), name = L["n_" + id] || t.names[id];
    if (unfit && !confirmed && !state.stopping.includes(id)) return {id, name, mode:"off", unfit:true, chip:no.chip, line:unfit, attrs:" data-pc-unsuitable", after:"", paused:false,
      about:profileModeText(m.lang,t,requested,"off",id,requested && requested !== "off") + fixedNote};
    // Comfort trim keeps its observation in its own gate; every function explains itself the same way.
    const seen = get(state?.progress,id) || (id === TRIM ? state?.trimGate : null);
    const guide = functionHelp(m.lang,id,result,phase,state?.stopping.includes(id),seen,m.hass?.config?.time_zone);
    const decisions = advancedText[m.lang] || advancedText.en;
    const decision = get({ask_pending:2,confirmed:3,restored:4},get(state?.outcomes,id));
    const last = decision ? `<small>${esc(decisions[1])} · ${esc(decisions[decision])}</small>` : "";
    const mismatched = ["off","ask","act","advise"].includes(requested) && requested !== effective;
    const saved = profileModeText(m.lang,t,requested,effective,id,mismatched);
    // Off needs no to-do line; the setup text stays under More info.
    const sent = feedbackLine(m,state,id), told = get(state?.feedback,id)?.state;
    // Waiting has its own line. A confirmed change that DCM still holds needs no action.
    const settled = !!sent && (told === "waiting" || (!state.stopping.includes(id) && ["holding","confirmed"].includes(result)));
    const paused = pausedLine(m,state,id);
    const w = modeDetails[m.lang] || modeDetails.en;
    const featureNote = paused !== "" || (effective === "off" && (!requested || requested === "off") && !why && !deferredReason) || settled ? ""
      : guide.next || (mismatched ? w.waiting : "");
    const learnedRoom = roomLearned(m,state,id), night = effective === "off" ? "" : roomNight(m,state,id), byDay = state?.roomNight?.phase === "day" && !state.roomNight.advice;
    const days = seen;   // show the count only while it still counts
    const learningLine = Number.isInteger(days?.advise_days) && days.advise_days < days.need_days ? fill(L.learns,{n:days.advise_days, d:days.need_days}) : "";
    const code2 = deferredReason || result, stop = id === "room_temp_climate_start_stop" ? state?.roomStop : null, deg = v => P.model.fmt(v,1,m.lang) + "°";
    const [line, attrs] = sent ? [sent, " data-pc-feedback role=\"status\""]
      : learningLine && (result === "readiness_required" || (featureNote && !guide.next)) ? [learningLine, " data-pc-learning-progress"]
      : featureNote ? [featureNote, ` data-pc-next-check="${why}" data-pc-reason="${esc(typeof code2 === "string" && /^[a-z0-9_]+$/.test(code2) ? code2 : "")}"`]
      : ["ask","act","advise"].includes(effective) && learnedRoom.wait ? [learnedRoom.wait, " data-pc-room-wait"]
      : night && !byDay ? [night, ` data-pc-room-night="${esc(state.roomNight.phase)}"`]
      : learningLine ? [learningLine, " data-pc-learning-progress"]
      : effective !== "off" && Number.isFinite(stop?.on_below_c) && Number.isFinite(stop.stop_c) ? [fill(L.room_range,{on:deg(stop.on_below_c), off:deg(stop.stop_c)}), ""]
      : [get({sun:L.waits_sun, act:id === "smart_hot_water" ? L.works_water : L.works, ask:L.asks, advise:id === "solar_boost" && result === "no_opportunity" ? L.waits_sun : L.only_tells, off:L.is_off},result === "waiting_for_sun" ? "sun" : effective) || n.unknown, ""];
    const compared = effective === "off" ? "" : targetsCompared(m, stop);
    const small = (text, extra = "") => text ? `<small${extra}>${esc(text)}</small>` : "";
    return {id, name, mode:effective, chip:t.mode[effective] || n.unknown, line, attrs, after:paused ? `<div class="dp-pw">${paused}</div>` : compared ? `<small class="dp-cmp" data-pc-compared>${esc(compared)}</small>` : "", paused:paused !== "",
      about:small(guide.hint) + (line === featureNote ? "" : small(featureNote," data-pc-next-check")) + small(device || owner) + saved + fixedNote + guide.learning.map(x => small(x)).join("") + last
        + small(learnedRoom.learned," data-pc-room-learned") + small(learnedRoom.wait) + small(night) + nightTips(m,state,id).map(x => small(x," data-pc-night-tip")).join("")
        /* the internal code is for support: the line already explains it */
        + (result && advanced(m) ? small(decisions[1] + " · " + result) : "")};
  }

  function renderNative(m, t, installed, field) {
    const n = nativeText[m.lang] || nativeText.en, {esc, fill} = P.model, state = nativeStatus(m);
    const u = setupText[m.lang] || setupText.en, pc = m.pc;
    const mode = overallMode(state);
    const perFunction = state?.mode === "off" && mode !== "off";
    const guidance = ({
      en: "Check each function’s effective mode. Open its settings to review requests.",
      pl: "Sprawdź rzeczywisty tryb każdej funkcji. Otwórz jej ustawienia, aby zobaczyć prośby.",
      nl: "Controleer de effectieve stand per functie. Open de instellingen om aanvragen te bekijken.",
      fr: "Vérifiez le mode effectif de chaque fonction. Consultez ses demandes dans les réglages.",
      it: "Controlla la modalità effettiva di ogni funzione. Apri le impostazioni per vedere le richieste."
    ,
      de: "Prüfe den tatsächlichen Modus jeder Funktion. Öffne die Einstellungen, um die Anfragen zu sehen."
    })[m.lang] || "Check the effective mode of each function.";
    const check = state?.check, labels = commissioning[m.lang] || commissioning.en;
    const note = perFunction ? guidance : check?.enrolled ? labels.monitoring : !state ? n.missing : mode !== "off" ? n.active : n.off;
    const qualification = check || perFunction ? "" : state?.recovery ? n.recover : state?.starting ? n.pending
      : state?.qualification === "unverified" ? n.unqualified
        : state?.qualification === "requires_current_evidence" ? n.current : "";
    const legacy = id => installed.filter(([, bp]) => bp.blueprint === id);
    const installedFeatures = FUNCTIONS.filter(id => legacy(id).length > 0);
    // Journal phases are entry scoped but keyed by function, not automation.
    // A terminal record cannot identify the live owner of a competing instance.
    const tracked = FUNCTIONS.filter(id => installedFeatures.includes(id) || (!state?.functions?.[id] && typeof get(state?.migration, id) === "string"));
    const phases = tracked.map(id => get(state?.migration, id));
    const deferred = state?.settingsStatus === "deferred"
      || tracked.some(id => get(state?.preferences?.deferred, id));
    const underway = state?.recovery || phases.some(phase =>
      ["disabling", "deleting", "recreating", "enabling", "handback_pending", "readback_pending", "return_pending", "recovery"].includes(phase));
    const verified = !!state && !state.starting && !deferred && !underway && tracked.every((id, i) => {
      const current = legacy(id);
      // A removed automation must be absent; a retained or native handoff
      // requires exactly one installed automation that is explicitly disabled.
      if (phases[i] === "removed") return current.length === 0;
      return ["native", "retained"].includes(phases[i]) && current.length === 1 && current[0][1].enabled === false;
    });
    const imported = state?.preferences?.imported;
    // Switched-off older automations need no attention once nothing is moving.
    const idle = !underway && !deferred && !phases.some(Boolean) && installed.every(([, bp]) => bp.enabled === false);
    const linked = tracked.length && !idle ? `<section class="pc-setup-box" data-pc-handoff>
      <h4>${esc(u[7])}</h4>
      <ol>${installedFeatures.length ? `<li>${esc(u[8])} · ${installedFeatures.length}</li>` : ""}
      ${Number.isInteger(imported) && imported > 0 ? `<li>${esc(u[9])} · ${imported}</li>` : ""}
      ${deferred ? `<li>${esc(u[10])}</li>` : ""}
      <li><b>${esc(underway ? u[16] : verified ? u[15] : state && !state.starting ? u[11] : u[17])}</b></li></ol>
      ${!verified ? `<p>${esc(u[12])}</p>` : ""}</section>` : "";
    const gate = state?.trimGate;
    const steps = {
      en: ["Advice days","Check the room sensor and heat-loss model","Backtest pending","Waiting for a persistent room deviation"],
      pl: ["Dni zaleceń","Sprawdź czujnik pokojowy i model strat ciepła","Oczekiwanie na test na danych historycznych","Oczekiwanie na utrzymującą się odchyłkę temperatury w pomieszczeniu"],
      nl: ["Adviesdagen","Controleer de kamersensor en het warmteverliesmodel","Terugtest in afwachting","Wacht op een aanhoudende afwijking van de kamertemperatuur"],
      fr: ["Jours de conseil","Vérifiez la sonde et les déperditions","Test sur historique en attente","Écart de température durable attendu"],
      it: ["Giorni di consiglio","Verifica il sensore e le dispersioni","Verifica storica in attesa","In attesa di uno scostamento persistente"]
    ,
      de: ["Tage Beraten","Sensor und Wärmeverlust prüfen","Historische Prüfung ausstehend","Warte auf eine anhaltende Abweichung"]
    };
    const step = steps[m.lang] || steps.en;
    const progress = gate && Number.isInteger(gate.advise_days) && Number.isInteger(gate.need_days)
      ? `<p data-pc-trim-progress>` + esc([t.names[TRIM], step[0] + " " + gate.advise_days + "/" + gate.need_days,
        ...["readiness","backtest","shadow_score"].map((k,i) => gate.reasons?.includes(k) && step[i+1])].filter(Boolean).join(" · ")) + "</p>" : "";
    const urgent = state?.recovery || state?.check?.enrolled || state?.check?.stopping || check?.state === "ready";
    const status = healthPanel(m,state,mode) + (check ? background(m, check) : "");
    const tech = (urgent ? "" : status) + linked + `<section class="pc-hero" data-pc-native-status>${progress}<small>${esc(n.title)} · ${esc(n.mode)}</small>`
      + `<h3 data-native-mode="${mode}">${esc(t.mode[mode] || n.unknown)}</h3><p>${esc(note)}</p>`
      + (qualification ? `<p data-native-qualification>${esc(qualification)}</p>` : "")
      + "</section>"
      + (check || perFunction ? "" : `<section class="pc-update-head"><h4>${esc(n.approvals)}</h4><small>${esc(state && mode !== "off" ? n.externalApproval : n.noApproval)}</small></section>`) + field;
    return setupStyle + P.pages.control(m, FUNCTIONS.map(id => describe(m,id,installed)),
      {urgent:urgent ? `<div class="dp-old pc-hub">${status}</div>` : "", none:state ? "" : n.missing, tech});
  }

  const incomplete = pc => ["unavailable", "partial"].includes(pc.inventory?.status);

  function sync(card, m, entry) {
    const hass = card._hass, attributes = m.control?.attributes || {}, catalog = attributes.blueprint_catalog || {};
    const admin = hass?.user?.is_admin === true && hass.connected !== false;
    const user = hass?.user?.id ?? null;
    const key = JSON.stringify([entry, m.ids.cycle_state, m.ids.control, user, admin, catalog]);
    if (card._pc && card._pc.key !== key) {
      m.controlOpen?.clear();
      m.controlClosed?.clear();
    }
    // A short outage or restart must not close the function being edited (#1559).
    const before = card._pc, same = before && user !== null && before.user === user && hass?.user?.is_admin === true
      && (!entry || !before.entry || before.entry === entry);
    const held = same && before.profile && (hass.connected === false || !nativeStatus(m));
    if (held) { before.held = true; m.pc = before; return; }
    if (before) before.held = false;
    if (card._pc?.key !== key) card._pc = { key, user, profile: same ? before.profile : null, entry, admin, sensor: m.ids.cycle_state, inventory: null, request: null };
    const pc = card._pc, api = manager();
    m.pc = pc;
    const retry = incomplete(pc) && (pc.tab !== m.tab || pc.retry);
    pc.retry = false;
    if (m.tab !== "control") pc.profile = null;
    pc.tab = m.tab;
    if (api && pc.inventory) m.pcReview = api.review(pc.inventory, catalog, attributes.blueprints || {}, {held: attributes.held});
    if (nativeStatus(m) || m.tab !== "control" || !api || !admin || !entry || !pc.sensor || !Object.keys(attributes.blueprints || {}).length || !Object.keys(catalog).length || (pc.inventory && !retry) || pc.loading) return;
    pc.loading = true;
    api.load(hass, catalog, pc.inventory).then((value) => {
      if (card._pc === pc) pc.inventory = value;
    }, () => {
      if (card._pc === pc) pc.inventory ??= {status: "unavailable", domains: {}};
    }).finally(() => { pc.loading = false; if (card._pc === pc) card._draw(true); });
  }

  const fieldLabels = {
    en: ["Field acceptance","Supervised","Autonomous","Managed removal","No paired route","Two fresh signed readings","Field window or permission","Resolve pending work","Verify configuration owner","Recreation and handback","Concurrent edit refusal","Act mode","Two verified cycles","Safe manual override not verified","Safe outage recovery not verified","Safe restart not verified","Safe stop not verified","Check protections and binding","Evidence expired","Completed cycles","Evidence only. No actions are triggered.","Write reserve","Verified return","No current evidence"],
    pl: ["Odbiór w instalacji","Nadzorowane","Samodzielne","Kontrolowane usunięcie","Brak połączonej trasy","Dwa nowe podpisane odczyty","Okno testowe lub zgoda","Dokończ oczekujące działania","Sprawdź, kto zarządza konfiguracją","Odtworzenie i oddanie sterowania","Odmowa równoczesnej edycji","Tryb automatyczny","Dwa zweryfikowane cykle","Bezpieczna zmiana ręczna niezweryfikowana","Bezpieczne przywrócenie po awarii niezweryfikowane","Bezpieczny restart niezweryfikowany","Bezpieczne zatrzymanie niezweryfikowane","Sprawdź zabezpieczenia i powiązanie","Dane są nieaktualne","Zakończone cykle","Tylko dane. Żadne działanie nie jest uruchamiane.","Rezerwa zapisów","Potwierdzony powrót","Brak aktualnych danych"],
    nl: ["Praktijktest","Onder toezicht","Autonoom","Beheerd verwijderen","Geen gekoppelde route","Twee actuele ondertekende metingen","Testperiode of toestemming","Openstaande actie oplossen","Configuratiebeheer verifiëren","Herstel en teruggave","Gelijktijdige wijziging geweigerd","Act-modus","Twee bevestigde cycli","Veilige handmatige overname nog niet bevestigd","Veilig herstel na uitval nog niet bevestigd","Veilige herstart nog niet bevestigd","Veilig stoppen nog niet bevestigd","Controleer beveiliging en koppeling","Bewijs verlopen","Voltooide cycli","Alleen bewijs. Er wordt niets uitgevoerd.","Schrijfreserve","Terugkeer bevestigd","Geen actueel bewijs"],
    fr: ["Validation sur site","Supervisé","Autonome","Suppression gérée","Aucune liaison","Deux relevés signés récents","Période ou autorisation","Action en attente","Vérifier le gestionnaire","Recréation et restitution","Refus de modification simultanée","Mode Act","Deux cycles vérifiés","Reprise manuelle sûre non vérifiée","Récupération après panne non vérifiée","Redémarrage sûr non vérifié","Arrêt sûr non vérifié","Vérifier protections et liaison","Preuve expirée","Cycles terminés","Consultation seule. Aucune action déclenchée.","Réserve d’écriture","Retour vérifié","Aucune preuve récente"],
    it: ["Verifica sul campo","Supervisione","Autonomia","Rimozione gestita","Nessun collegamento","Due letture firmate recenti","Periodo o permessi","Azione in sospeso","Verificare il gestore","Ripristino e restituzione","Rifiuto modifica simultanea","Modalità Act","Due cicli verificati","Intervento manuale sicuro non verificato","Ripristino dopo guasto non verificato","Riavvio sicuro non verificato","Arresto sicuro non verificato","Verificare protezioni e collegamento","Prova scaduta","Cicli completati","Sola lettura. Nessuna azione avviata.","Riserva di scrittura","Ritorno verificato","Nessuna prova recente"]
  ,
    de: ["Prüfung vor Ort","Überwachung","Autonomie","Verwaltete Entfernung","Keine Verbindung","Zwei aktuelle signierte Messwerte","Zeitraum oder Berechtigungen","Ausstehende Aktion","Verwalter prüfen","Wiederherstellung und Rückgabe","Ablehnung gleichzeitiger Änderung","Modus Handeln","Zwei geprüfte Takte","Sicherer manueller Eingriff nicht geprüft","Wiederherstellung nach Störung nicht geprüft","Sicherer Neustart nicht geprüft","Sicherer Stopp nicht geprüft","Schutzfunktionen und Verbindung prüfen","Test abgelaufen","Abgeschlossene Takte","Nur lesen. Keine Aktion gestartet.","Schreibreserve","Rückkehr geprüft","Kein aktueller Test"]
  };

  const fieldCopy = {
    en: ["Control readiness","Supervised Comfort Trim","Automatic Comfort Trim","Legacy automation recovery",
      "Available","Not available yet","Verified","Not verified yet","No recent results for this installation.",
      "No linked connection was found for this installation.","Other connections","Not in use here","What still needs to be checked"],
    pl: ["Gotowość do sterowania","Nadzorowana korekta komfortu","Automatyczna korekta komfortu","Przywracanie starszej automatyzacji",
      "Dostępne","Jeszcze niedostępne","Zweryfikowane","Jeszcze niezweryfikowane","Brak najnowszych wyników dla tej instalacji.",
      "Nie znaleziono połączenia dla tej instalacji.","Inne połączenia","Tutaj nieużywane","Co trzeba jeszcze sprawdzić"],
    nl: ["Gereedheid voor regeling","Comfortbijsturing onder toezicht","Automatische comfortbijsturing","Herstel van bestaande automatisering",
      "Beschikbaar","Nog niet beschikbaar","Bevestigd","Nog niet bevestigd","Geen actuele resultaten voor deze installatie.",
      "Geen gekoppelde verbinding gevonden voor deze installatie.","Andere verbindingen","Hier niet in gebruik","Wat nog gecontroleerd moet worden"],
    fr: ["État de préparation","Ajustement confort supervisé","Ajustement confort automatique","Restauration de l’automatisation existante",
      "Disponible","Pas encore disponible","Vérifiée","Pas encore vérifiée","Aucun résultat récent pour cette installation.",
      "Aucune connexion associée à cette installation.","Autres connexions","Non utilisée ici","Vérifications restantes"],
    it: ["Preparazione al controllo","Regolazione comfort supervisionata","Regolazione comfort automatica","Ripristino dell’automazione esistente",
      "Disponibile","Non ancora disponibile","Verificato","Non ancora verificato","Nessun risultato recente per questa installazione.",
      "Nessuna connessione associata a questa installazione.","Altre connessioni","Non in uso qui","Controlli ancora da completare"]
  ,
    de: ["Vorbereitung der Steuerung","Überwachte Komfortkorrektur","Automatische Komfortkorrektur","Wiederherstellung der bestehenden Automation",
      "Verfügbar","Noch nicht verfügbar","Geprüft","Noch nicht geprüft","Kein aktuelles Ergebnis für diese Installation.",
      "Keine Verbindung mit dieser Installation verknüpft.","Weitere Verbindungen","Hier nicht in Gebrauch","Noch abzuschließende Prüfungen"]
  };

  function attributionCost(value, hass) {
    const pairs = value?.comparisons;
    if (!Array.isArray(pairs) || !pairs.length || value.matched !== pairs.length
        || value.currency_status !== "confirmed" || !P.model.currencyMatches(value, hass)
        || !Number.isFinite(value.estimated_cost_saved)) return null;
    let sum = 0;
    for (const pair of pairs) {
      if (pair?.currency_status !== "confirmed" || !P.model.currencyMatches(pair, hass)) return null;
      const baseline = pair.baseline_cost ?? pair.baseline?.cost;
      const actual = pair.actual_cost ?? pair.actual?.cost;
      if (![baseline, actual].every(Number.isFinite)) return null;
      sum += baseline - actual;
    }
    // Back-end pair costs and deltas are rounded independently to five places.
    if (Math.abs(sum - value.estimated_cost_saved) > (pairs.length + 1) * 0.00001) return null;
    return value.estimated_cost_saved;
  }

  function fieldPanel(m, t, open) {
    const pc = m.pc;
    if (!pc?.admin || !nativeStatus(m) || m.control.attributes.native_control.field_api !== 1) return "";
    const l = fieldLabels[m.lang] || fieldLabels.en, esc = P.model.esc;
    const c = fieldCopy[m.lang] || fieldCopy.en;
    const reasons = ["route","reports","invalid_window","pending","owner","recovery","edit_refused","act","cycles","override","outage","restart","stop"];
    const blocks = {
      en:["Check readiness or manual override","Heating protection active","Insufficient write budget","Waiting for independent confirmation","Verify removal and recovery"],
      pl:["Sprawdź gotowość lub zmianę ręczną","Ochrona ogrzewania aktywna","Za mały limit zapisów","Oczekiwanie na niezależne potwierdzenie","Sprawdź usunięcie i przywrócenie"],
      nl:["Controleer gereedheid of handmatige ingreep","Verwarmingsbeveiliging actief","Onvoldoende schrijfbudget","Wacht op onafhankelijke bevestiging","Controleer verwijdering en herstel"],
      fr:["Vérifier disponibilité ou intervention","Protection chauffage active","Budget d’écriture insuffisant","Attente de confirmation indépendante","Vérifier suppression et récupération"],
      it:["Verificare disponibilità o intervento","Protezione riscaldamento attiva","Scritture insufficienti","In attesa di conferma indipendente","Verificare rimozione e ripristino"]
    ,
      de:["Verfügbarkeit oder Eingriff prüfen","Heizungsschutz aktiv","Zu wenige Schreibvorgänge","Warte auf unabhängige Bestätigung","Entfernung und Wiederherstellung prüfen"]
    };
    const proof = ({
      en:["Stale reading test","Verified returns","Model and firmware unverified"],
      pl:["Test nieaktualnego odczytu","Potwierdzone powroty","Model i oprogramowanie niezweryfikowane"],
      nl:["Test met verouderde meting","Bevestigd herstel","Model en firmware niet bevestigd"],
      fr:["Test de mesure périmée","Retours vérifiés","Modèle et micrologiciel non vérifiés"],
      it:["Test con lettura obsoleta","Ripristini verificati","Modello e firmware non verificati"]
    ,
      de:["Test mit veraltetem Messwert","Geprüfte Wiederherstellungen","Modell und Firmware nicht geprüft"]
    })[m.lang] || ["Stale reading test","Verified returns","Model and firmware unverified"];
    const label = k => k === "stale" ? proof[0] : (blocks[m.lang] || blocks.en)[["readiness_or_override","heating_protection","write_budget","waiting_for_independent_report","recovery"].indexOf(k)]
      || l[reasons.includes(k) ? reasons.indexOf(k)+4 : 17];
    const age = performance.now() - pc.fieldAt;
    const data = age >= 0 && age < 30000 && pc.field?.entry === pc.entry ? pc.field : null;
    const when = ts => {
      if (!Number.isFinite(ts) || Math.abs(ts) > 8640000000000) return "—";
      const opts = {timeZone:m.hass?.config?.time_zone || "UTC", hourCycle:"h23", timeZoneName:"shortOffset"};
      try { return esc(new Date(ts*1000).toLocaleString(m.lang, opts)); }
      catch { return esc(new Date(ts*1000).toISOString()); }
    };
    const meter = ({
      en:["Latest comparison","Baseline","Actual","Mean room temperature","Heat","Electricity","Gas","Solar used","Estimated cost"],
      pl:["Ostatnie porównanie","Okres odniesienia","Rzeczywiście","Średnia temperatura w pomieszczeniu","Ciepło","Prąd","Gaz","Wykorzystana energia słoneczna","Szacowany koszt"],
      nl:["Laatste vergelijking","Referentie","Gemeten","Gemiddelde kamertemperatuur","Warmte","Elektriciteit","Gas","Zonverbruik","Geschatte kosten"],
      fr:["Dernière comparaison","Référence","Mesure","Température ambiante moyenne","Chaleur","Électricité","Gaz","Solaire utilisé","Coût estimé"],
      it:["Ultimo confronto","Riferimento","Misura","Temperatura ambiente media","Calore","Elettricità","Gas","Solare usato","Costo stimato"]
    ,
      de:["Letzter Vergleich","Referenz","Messung","Mittlere Raumtemperatur","Wärme","Strom","Gas","Genutzter Solarstrom","Geschätzte Kosten"]
    })[m.lang];
    const cash = m.cash || P.model.money(m.hass, m.lang);
    const comparison = (pair, key) => {
      if (!pair || !meter) return "";
      const cells = [["room_mean_c","°C"],["heat_kwh","kWh"],["electricity_kwh","kWh"],
                     ["gas_kwh","kWh"],["solar_kwh","kWh"],["cost",""]];
      const rows = cells.map(([field,unit], i) => {
        const values = ["baseline","actual"].map(side => pair[side+"_"+field] ?? pair[side]?.[field]);
        if (unit && !values.every(Number.isFinite)) return "";
        const show = v => unit ? v.toLocaleString(m.lang,{maximumFractionDigits:3})+" "+unit
          : values.every(Number.isFinite) && pair.currency_status === "confirmed"
            && P.model.currencyMatches(pair, m.hass) ? cash(v) : "—";
        return '<tr><th scope="row" style="text-align:left">'+meter[i+3]+'</th>'
          + values.map(v=>"<td>"+esc(show(v))+"</td>").join("")+"</tr>";
      });
      const {applied_at, restored_at, baseline_start, window_end} = pair;
      if (rows.includes("") || ![applied_at,restored_at,baseline_start,window_end].every(Number.isFinite)
          || restored_at <= applied_at || window_end < restored_at) return "";
      // The service only pairs equal-duration meter windows. The signed
      // return can occur before the actual metering period ends.
      const baselineEnd = baseline_start + (window_end - applied_at);
      if (baselineEnd > applied_at) return "";
      const returned = (followUp[m.lang] || followUp.en)[10];
      return `<details data-pc-disclosure="${key}"${open(key)}><summary>${meter[0]}</summary>
        <small>${meter[1]} · ${when(baseline_start)} → ${when(baselineEnd)}<br>
        ${meter[2]} · ${when(applied_at)} → ${when(window_end)}<br>${returned} · ${when(restored_at)}</small>
        <table style="width:100%;table-layout:fixed;text-align:right;font-size:12px"><thead><tr><th style="width:37%"></th>
        <th scope="col">${meter[1]}</th><th scope="col">${meter[2]}</th></tr></thead><tbody>${rows.join("")}</tbody></table></details>`;
    };
    const unit = key => ({kelvin_delta:"K",celsius:"°C"})[key] || "";
    const rows = [], unused = [];
    for (const [key,title] of [["p1p2","P1/P2"],["espaltherma_v2","ESPAltherma v2"],["onecta","Onecta"]]) {
      const row = data?.backends?.[key];
      if (!row) continue;
      const labels = followUp[m.lang] || followUp.en;
      const comparisons = FUNCTIONS.filter(id => get(row.attribution, id)).map(id => {
        const value = row.attribution[id];
        const count = Array.isArray(value.comparisons) ? value.comparisons.length : 0;
        const valid = count > 0 && value.matched === count;
        const cost = attributionCost(value, m.hass);
        const unknown = ({en:"Currency not verified",
        pl:"Waluta niezweryfikowana",nl:"Valuta niet bevestigd",fr:"Devise non vérifiée",
          it:"Valuta non verificata",de:"Währung nicht bestätigt"})[m.lang] || "Currency not verified";
        const amount = cost === null ? "— ("+unknown+")"
          : cost.toLocaleString(m.lang, {maximumFractionDigits:5})+" "+value.currency;
        const note = valid ? labels[7]+" · "+count+" · "+labels[8]+" · "+amount : labels[9];
        const latest = valid ? value.comparisons.reduce((a,b) => b?.applied_at > a?.applied_at ? b : a) : null;
        return `<div data-pc-outcome="${id}" style="overflow-wrap:anywhere"><b>${esc(t.names[id])}</b><br>${esc(note)}`
          + comparison(latest, "meters-"+key+"-"+id) + "</div>";
      }).join("");
      const trials = FUNCTIONS.filter(id => get(row.trials, id)).map(id => {
        const trial = row.trials[id];
        const fresh = trial.expires > data.checked + age/1000 && Number.isInteger(trial.cycles);
        const lines = fresh ? [proof[1]+" · "+esc(t.mode[trial.mode])+" · "+trial.cycles] : [];
        if (fresh && !trial.equipment) lines.push(proof[2]);
        const gaps = !fresh && trial.expires ? [l[18]] : (trial.missing || []).map(label);
        if (gaps.length) lines.push(c[12]+" · "+gaps.join(", "));
        return `<div data-pc-trial="${id}" style="overflow-wrap:anywhere"><b>${esc(t.names[id])}</b><br>${lines.join("<br>")}</div>`;
      }).join("");
      const linked = trials || comparisons || Object.keys(row.originals || {}).length
        || [row.supervised, row.autonomous].some(g => Array.isArray(g?.missing) && !g.missing.includes("route"));
      if (!linked) {
        unused.push(`<li>${title} · ${c[11]}</li>`);
        continue;
      }
      const gates = ["supervised","autonomous","removal"].map((gate,i) => {
        const item = row?.[gate];
        const fresh = item?.expires > data?.checked + age/1000;
        const ok = fresh && item?.status === "GO" && item.missing?.length === 0;
        const missing = item?.missing?.map(label) || [];
        if (!ok && !missing.length) missing.push(item ? l[18] : l[23]);
        const notes = missing.length ? [`${c[12]}: ${missing.join(", ")}`] : [];
        const status = i === 2 ? c[ok ? 6 : 7] : c[ok ? 4 : 5];
        if (item?.equipment === false) notes.push(proof[2]);
        if (Number.isFinite(item?.reading)) notes.push(esc(item.reading)+" "+unit(item.unit));
        if (item?.measured) notes.push(when(item.measured), l[21]+" "+esc(item.reserve));
        if (item?.events) {
          notes.push(l[19]+" "+esc(item.cycles)+"/2");
          for (const e of item.events.slice(-2)) notes.push(when(e.measured)+" · "+esc([e.before,e.requested,e.restored].join(" → "))+" "+unit(e.unit));
          for (const [k,v] of Object.entries(item.drills)) notes.push(label(k)+" · "+when(v));
        }
        if (i===2) for (const [id,f] of Object.entries(row?.originals || {})) {
          notes.push(esc(get(t.names,id) || id)+" · "+(f.restored ? l[22]+" "+when(f.restored) : f.missing.map(label).join(", ")));
        }
        return `<div data-field-gate="${gate}" style="display:grid;grid-template-columns:minmax(0,1fr) minmax(0,auto);gap:4px;padding:8px 0;overflow-wrap:anywhere"><b>${c[i+1]}</b><strong style="color:var(--${ok?"success":"secondary-text"}-color)">${status}</strong><small style="grid-column:1/-1">${notes.join(" · ")}</small></div>`;
      }).join("");
      rows.push(`<section class="pc-hero" data-field-backend="${key}"><h3>${title}</h3>${gates}${trials}${comparisons}</section>`);
    }
    const empty = !data ? `<p>${c[8]}</p>` : !rows.length ? `<p>${c[9]}</p>` : "";
    const help = {
      en:["Pair independent feedback","Verify the pump and main zone, then match the actuator to a separate live sensor.","Pin the gateway’s public key and route locally. Keep the signing key on the gateway.","Check two fresh signed readings and enough budget for the adjustment and its return. A command echo cannot confirm a change.","Gateway setup"],
      pl:["Połącz niezależny odczyt","Sprawdź pompę i strefę główną, a potem przypisz do elementu sterującego osobny bieżący czujnik.","Zapisz lokalnie klucz publiczny i trasę bramki. Klucz podpisujący pozostaw w bramce.","Sprawdź dwa nowe podpisane odczyty oraz limit wystarczający na zmianę i powrót. Samo powtórzenie polecenia nie potwierdza zmiany.","Konfiguracja bramki"],
      nl:["Onafhankelijke terugmelding koppelen","Controleer warmtepomp en hoofdzone. Koppel het stuurpunt aan een aparte actuele sensor.","Leg de openbare sleutel en route lokaal vast. Bewaar de ondertekeningssleutel op de gateway.","Controleer twee recente ondertekende metingen en voldoende budget voor aanpassing en herstel. Een echo van de opdracht telt niet.","Gateway instellen"],
      fr:["Associer une mesure indépendante","Vérifiez la pompe et la zone principale. Associez la commande à une sonde distincte et active.","Enregistrez localement la clé publique et le canal. Gardez la clé de signature sur la passerelle.","Vérifiez deux mesures signées récentes et le budget pour la modification et le retour. Un écho ne suffit pas.","Configurer la passerelle"],
      it:["Associa una lettura indipendente","Verifica la pompa e la zona principale. Associa il comando a un sensore separato e attivo.","Registra localmente la chiave pubblica e il canale. Conserva la chiave di firma sul gateway.","Verifica due letture firmate recenti e il budget per la modifica e il ripristino. Una semplice eco del comando non basta.","Configura il gateway"]
    ,
      de:["Einen unabhängigen Messwert verknüpfen","Prüfe die Wärmepumpe und die Hauptzone. Verknüpfe den Befehl mit einem separaten, aktiven Sensor.","Registriere den öffentlichen Schlüssel und den Kanal lokal. Bewahre den Signaturschlüssel auf dem Gateway auf.","Prüfe zwei aktuelle signierte Messwerte und das Budget für Änderung und Wiederherstellung. Ein bloßes Echo des Befehls reicht nicht.","Gateway einrichten"]
    };
    const guide = help[m.lang] || help.en;
    const pairing = `<details data-pc-disclosure="pairing"${open("pairing")}><summary>${esc(guide[0])}</summary>`
      + `<ol>${guide.slice(1,4).map(step=>"<li>"+esc(step)+"</li>").join("")}</ol>`
      + `<a class="pc-action" target="_blank" rel="noopener noreferrer" href="https://github.com/elRadix/daikin_cycle_ml/blob/4cade8638aaab2fd05878340e5f84314f6a4b562/docs/roadmap/NC_DEVICE_REPORTS.md#connect-a-gateway">${esc(guide[4])}</a></details>`;
    const others = unused.length ? `<details class="pc-more" data-pc-disclosure="field-other"${open("field-other")}><summary>${c[10]}</summary><ul>${unused.join("")}</ul></details>` : "";
    return `<details class="pc-more" data-pc-disclosure="field"${open("field")}><summary><b>${c[0]}</b></summary><p>${l[20]}</p>${pairing}${empty}<div class="pc-hub">${rows.join("")}${others}</div></details>`;
  }

  function render(m) {
    const t = T[m.lang] || T.en, {esc, fill} = P.model, attrs = m.control?.attributes || {}, all = attrs.blueprints || {};
    const [manage, reviewAll, one, collapsed, disabled, history, reviewHeading, metadata, configured] = parity[m.lang] || parity.en;
    const review = m.pcReview, pc = m.pc || {}, catalog = attrs.blueprint_catalog || {};
    const installed = Object.entries(all).filter(([id, bp]) => bp && /^(automation|script)\.[a-z0-9_]+$/.test(id));
    const used = new Set(installed.map(([, bp]) => bp.blueprint));
    const candidates = IDS.filter((id) => !used.has(id) && (Object.hasOwn(catalog, id) || get(attrs.blueprint_trial?.candidates, id)));
    const pick = (m.priceKind === "fixed" ? ["cheap_hours_preheat"] : []).concat(IDS).find((id) => candidates.includes(id));
    const key = statusOf(m.control?.state);
    const status = t.owner[key] || window.DcmSetup?.I18N?.[m.lang]?.ctl?.[key] || t.owner.unknown;
    const byId = Object.fromEntries((review?.rows || []).map((r) => [r.id, r]));
    const name = (id) => get(t.names, id) || t.otherName;
    const open = (id) => m.controlOpen?.has(id) ? " open" : "";
    const button = (key, kind, value) => (pc.admin && pc.entry && pc.sensor) ? `<button class="pc-action" type="button" data-pc-${kind}="${esc(key)}">${esc(value)}</button>` : "";
    const trial = (id) => {
      const row = get(attrs.blueprint_trial?.candidates, id);
      if (!row) return "";
      const result = get(attrs.backtest?.blueprints, id);
      const n = row.historical_backtest === true && Number.isFinite(result?.kwh_saved)
        ? fill(t.potential, {n: new Intl.NumberFormat(m.lang, {maximumFractionDigits: 2}).format(result.kwh_saved)}) : t.noPotential;
      const days = Number.isInteger(row.eligible_days) && Number.isInteger(row.scored_days)
        ? fill(t.trialDays, {n: row.eligible_days, s: row.scored_days}) : "";
      return `<p class="pc-note">${esc(n)} ${esc(days)} ${esc(t.trialOnly)}</p>`;
    };
    const trimStatus = (data) => {
      const row = data.trim_preview;
      if (data.kind !== "existing" || data.blueprint !== "damped_lwt_comfort_trim" || row?.effective !== "off") return "";
      const valid = Number.isInteger(row.explicit) && row.explicit >= 0 && row.explicit <= row.total
        && ((row.version === "1.5.3" && row.total === 27) || (row.version === "1.9.3" && row.total === 28));
      const message = row.reason === "binding_pending" && !valid ? t.readFailed : get(t.trim, row.reason) || t.readFailed;
      const text = fill(typeof message === "string" ? message : t.readFailed, {version: row.version, saved: row.explicit, defaults: row.total - row.explicit});
      const snapshot = valid && row.reason === "binding_pending" && get(t.trim.snapshot, row.snapshot);
      return `<p class="pc-note" data-trim-preview role="status"><b>${esc(t.trim.off)}</b> ${esc(text)}`
        + (snapshot ? ` <span data-trim-copy>${esc(snapshot)}</span>` : "") + ` <span data-trim-unchanged>${esc(t.trim.unchanged)}</span></p>`;
    };
    const individual = (key) => {
      if (pc.request?.key !== key) return "";
      const data = pc.request.data;
      if (pc.request.loading) return `<p role="status">${esc(t.loading)}</p>`;
      if (!data) return `<p class="pc-note" role="status">${esc(t.readFailed)}</p>`;
      const inputs = data.kind === "existing" && data.inputs && Object.keys(data.inputs).length
          ? `<details><summary>${esc(t.inputs)}</summary><ul>${Object.values(data.inputs)
            .map((value) => `<li>${esc(m.hass?.states?.[value]?.attributes?.friendly_name || String(value))}</li>`).join("")}</ul></details>` : "";
      const modeLabel = get(t.mode, data.mode);
      const label = friendly(key) || t.otherName;
      return `<div class="pc-native" role="status"><div class="pc-native-head"><small>${esc(configured)}</small>
        <div><b>${esc(label)}</b>${modeLabel ? ` <span class="pc-chip" data-pc-mode="${esc(data.mode || "advise")}">${esc(modeLabel)}</span>` : ""}</div></div>
        <p>${esc(t.native)}</p>${trimStatus(data)}${inputs}`
        + "</div>";
    };
    const friendly = (id) => m.hass?.states?.[id]?.attributes?.friendly_name;
    const mode = (bp) => bp.enabled === false ? "off" : bp.act?.allowed === false ? "advise"
      : get(t.mode, bp.mode) ? bp.mode : "enabled";
    const candidate = (id) => `<details class="pc-row" data-pc-disclosure="candidate-${esc(id)}"${open("candidate-" + id)}><summary>`
      + `${glyph(id)}<span class="pc-grow"><b>${esc(name(id))}</b><small>${esc(id === "cheap_hours_preheat" && m.priceKind === "fixed" ? t.fixedHint : t.preview)}</small></span><span class="pc-chip" data-pc-mode="preview">${esc(t.preview)}</span></summary>`
      + `<div class="pc-detail">${trial(id)}</div></details>`;
    const linked = installed.map(([aid, bp]) => {
      const md = mode(bp), label = friendly(aid) || name(bp.blueprint), row = get(byId, bp.blueprint);
      const subtitle = [bp.enabled === false ? disabled : label !== name(bp.blueprint) ? name(bp.blueprint) : "",
        row?.status === "update_available" ? t.version.update_available : ""].filter(Boolean).join(" · ");
      return `<details class="pc-row" data-pc-disclosure="${esc(aid)}"${open(aid)}><summary>${glyph(bp.blueprint)}<span class="pc-grow"><b>${esc(label)}</b>`
        + (subtitle ? `<small>${esc(subtitle)}</small>` : "") + "</span>"
        + `<span class="pc-chip" data-pc-mode="${esc(md)}">${esc(t.mode[md])}</span></summary>`
        + `<div class="pc-detail">${trial(bp.blueprint)}${aid.startsWith("automation.") ? button(aid, "automation", t.view) : ""}${individual(aid)}</div></details>`;
    }).join("");
    const updates = review?.updates || 0;
    const versions = review?.rows?.length
      ? `<ul class="pc-versions">${review.rows.map((r) => `<li>${glyph(r.id)}<span class="pc-grow"><b>${esc(name(r.id))}</b>`
        + `<small>${esc([r.localVersion, r.availableVersion].filter(Boolean).join(" → "))}</small></span>`
        + `<span class="pc-chip" data-pc-mode="${r.status === "update_available" ? "preview" : "off"}">${esc(get(t.version, r.status) || t.version.unavailable)}</span></li>`).join("")}</ul>` : "";
    const inventory = !m.control ? t.sensorMissing : !pc.admin ? t.admin : pc.loading ? t.loading : t.readFailed;
    const retry = pc.admin && incomplete(pc)
      ? `<button type="button" class="pc-action" data-pc-retry${pc.loading ? " disabled" : ""}>${esc(pc.loading ? t.loading : t.retryInventory)}</button>` : "";
    const more = candidates.filter((id) => id !== pick);
    const legacy = (nativeText[m.lang] || nativeText.en).legacy;
    if (pc.profile && pc.held) return `<div class="pc-hub">${setupStyle}</div>`;
    if (pc.profile && nativeStatus(m) && pc.admin) {
      const u = setupText[m.lang] || setupText.en;
      const state = nativeStatus(m);
      const essential = state.recovery || state.check?.enrolled || state.check?.stopping
        ? healthPanel(m,state,overallMode(state)) + (state.check ? background(m,state.check) : "") : "";
      const h = routes[m.lang] || routes.en;
      const pending = FUNCTIONS.filter(id => id !== TRIM && id !== pc.profile &&
        (state.stopping.includes(id) || ["return_pending","readback_pending","recovery"].includes(get(state.migration,id))))
        .map(id => `<p role="status"><button type="button" class="pc-action" data-pc-profile="${id}">${esc(t.names[id])}</button> ${esc(get(state.migration,id) === "readback_pending" ? h.waiting : h.recovery)}</p>`).join("");
      return `<div class="pc-hub">${setupStyle}${essential}${pending}${customElements.get("dcm-native-preferences") ? ""
        : `<button class="pc-action pc-setup-back" type="button" data-pc-profile="">‹ ${esc(u[6])}</button>`}</div>`;
    }
    const field = fieldPanel(m,t,open), linkedOnly = nativeStatus(m) ? installed : [];
    if (!installed.length) return renderNative(m, t, linkedOnly, field);
    const own = `<section><h4>${esc(t.linked)}</h4>${linked}</section>`;
    /* Built-in functions have no version, update or preview: only the automations that are really linked stay. */
    if (nativeStatus(m)) return renderNative(m, t, linkedOnly, field + `<details class="pc-more" data-pc-disclosure="legacy"${open("legacy")}>`
      + `<summary><b>${esc(legacy)}</b><small>${esc(fill(t.summary, {n: installed.length}))} ›</small></summary><div class="pc-hub">${own}</div></details>`);
    return renderNative(m, t, linkedOnly, field + `<details class="pc-more" data-pc-disclosure="legacy"${open("legacy")}>`
      + `<summary><b>${esc(legacy)}</b><small>${esc(fill(t.summary, {n: installed.length}))} ›</small></summary>`
      + `<div class="pc-hub"><section class="pc-hero"><small>${esc(t.title)}</small><h3>${esc(fill(t.summary, {n: installed.length}))}`
      + (updates ? " · " + esc(fill(t.updates, {n: updates})) : "") + `</h3><p title="${esc(status)}">${esc(manage)} ${esc(t.ha)}</p>`
      + `<details class="pc-update" data-pc-disclosure="updates"${open("updates")}><summary class="pc-action pc-action-primary">${esc(updates ? fill(reviewAll, {n: updates}) : t.review)} <span aria-hidden="true">→</span></summary>`
      + `<div class="pc-update-panel"><div class="pc-update-head"><small>${esc(metadata)}</small><b>${esc(reviewHeading)}</b></div>${versions || esc(inventory)}${retry}<p>${esc(t.noApply)}</p></div></details></section>`
      + `<section><h4>${esc(t.linked)}</h4>${linked || `<p class="pc-note">${esc(m.control ? t.none : t.sensorMissing)}</p>`}</section>`
      + (pick ? `<section><h4>${esc(t.next)}<small>${esc(one)}</small></h4>${candidate(pick)}</section>` : "")
      + (more.length ? `<details class="pc-more" data-pc-disclosure="more"${open("more")}><summary><b>${esc(t.more)}</b><small>${esc(collapsed)} ›</small></summary>${more.map(candidate).join("")}</details>` : "")
      + `<p class="pc-note">${esc(t.previewFooter)}</p>`
      + `</div></details><footer class="pc-footer"><small>${esc(history)}</small></footer>`);
  }

  // Construct the preview from an allowlist. Neither the full diagnostic
  // export nor any free-form name, identifier, error or state is copied.
  const supportLabels = {
    en:["Support summary","Copy locally","Copied","Select and copy the text above","Nothing is uploaded."],
    pl:["Podsumowanie dla pomocy technicznej","Kopiuj lokalnie","Skopiowano","Zaznacz i skopiuj tekst powyżej","Nic nie jest wysyłane."],
    nl:["Samenvatting voor hulp","Lokaal kopiëren","Gekopieerd","Selecteer en kopieer de tekst hierboven","Er wordt niets verzonden."],
    fr:["Résumé pour l’assistance","Copier localement","Copié","Sélectionnez et copiez le texte ci-dessus","Aucun envoi automatique."],
    it:["Riepilogo per assistenza","Copia in locale","Copiato","Seleziona e copia il testo sopra","Nessun invio automatico."],
    de:["Supportübersicht","Lokal kopieren","Kopiert","Text oben auswählen und kopieren","Nichts wird hochgeladen."]
  };

  function supportText(m, state) {
    const hass = m.hass, raw = m.control.attributes.native_control;
    const h = routes[m.lang] || routes.en, check = state.check;
    const version = v => typeof v === "string" && /^v?\d{1,4}\.\d{1,2}\.\d{1,3}(?:-(?:beta|rc)\.\d{1,3})?$/.test(v) ? v : null;
    const count = v => Number.isInteger(v) && v >= 0 && v <= 99999 ? v : null;
    const validMode = v => ["off","advise","ask","act"].includes(v) ? v : null;
    const modes = {};
    for (const id of FUNCTIONS) {
      const current = validMode(get(state.functions,id)) ?? (id === TRIM ? state.mode : null);
      const requested = validMode(get(state.requests,id));
      if (current || requested) modes[id] = {requested, effective:current};
    }
    const controls = hass.states[m.ids.cycle_state].attributes.controls, detected = {};
    for (const adapter of ["p1p2","espaltherma_v2","onecta"]) {
      const roles = get(controls,adapter);
      if (roles) detected[adapter] = ["lwt_offset","lwt_target","lwt_absolute","room_climate","dhw","dhw_boost",
        "dhw_target","dhw_setpoint","quiet_mode","curve_1_00","curve_1_01","curve_1_02","curve_1_03"]
        .filter(key => typeof get(roles,key) === "string" && roles[key]);
    }
    const gate = state.trimGate, why = check?.reason;
    const reason = typeof why === "string" && (Object.hasOwn(problems,why)
      || ["unverified_source","unsupported_preferences","explicit_mode_and_target","uncertain_command","interrupted_handoff",
          "feedback_mismatch","manual_takeover","other_writer","competing_or_unknown_owner","owner_lost",
          "no_safe_step","heating_protection","readiness_or_override","waiting_for_independent_report"].includes(why)) ? why : null;
    const model = raw.catalog_model;
    const age = reportAge(m, m.pc?.detail);
    return JSON.stringify({
      dcm:version(raw.integration_version), planner:version(window.DaikinPlannerCard?.version), ha:version(hass.config?.version),
      model:typeof model === "string" && /^(?:E[A-Z]{3,5}|R[A-Z]{3})\d{2,3}(?:[A-Z]{1,3}\d{1,2})?$/.test(model) ? model : null,
      detected, modes, feedback_age_s:count(age),
      observations:Object.fromEntries(FUNCTIONS.filter(id => get(state.progress,id)?.progress).map(id => {
        const gate = state.progress[id];
        return [id,{days:count(gate.advise_days), required:count(gate.need_days), evaluated:gate.progress.scored === true}];
      })),
      pending:FUNCTIONS.filter(id => state.stopping.includes(id)
        || ["return_pending","readback_pending","recovery"].includes(get(state.migration,id))),
      heating_days:count(gate?.progress?.heating), observed_days:count(gate?.advise_days), required:count(gate?.need_days),
      return_pending:state.recovery, reason,
      next:state.recovery ? h.recovery : check?.state === "blocked" ? explain(m,reason) : h.open
    },null,2);
  }

  function support(m, state) {
    if (!state) return "";
    const s = supportLabels[m.lang] || supportLabels.en, esc = P.model.esc;
    return `<details data-pc-disclosure="support"${m.controlOpen?.has("support") ? " open" : ""}><summary>${esc(s[0])}</summary>
      <p>${esc(s[4])}</p><pre data-pc-preview style="white-space:pre-wrap;overflow-wrap:anywhere;user-select:text">${esc(supportText(m,state))}</pre>
      <button type="button" class="pc-action" data-pc-copy>${esc(s[1])}</button> <span role="status"></span></details>`;
  }

  function diagnostics(m) {
    if (!m.ids.control) return "";
    const label = (T[m.lang] || T.en).diagnostics;
    return support(m,nativeStatus(m)) + `<footer class="pc-footer"><button class="pc-link" type="button" data-pc-diagnostics>${P.model.esc(label)} <span aria-hidden="true">↗</span></button></footer>`;
  }
  function click(card, el) {
    if (el.hasAttribute("data-pc-advanced")) {
      const key = advancedKey(card._m);
      card._pc.advanced = el.checked;
      try { if (key) window.localStorage.setItem(key,el.checked ? "1" : "0"); }
      catch (_) { /* Private browsing can restrict storage. Keep the session choice. */ }
      for (const node of card.shadowRoot.querySelectorAll('[data-pc-disclosure="reason"],[data-pc-disclosure="learning"]'))
        node.open = el.checked;
      card._draw(true);   // shows or hides the internal codes
      return true;
    }
    if (el.hasAttribute("data-pc-copy")) {
      const wrap = el.closest("details"), preview = wrap?.querySelector("[data-pc-preview]");
      const labels = supportLabels[card._m.lang] || supportLabels.en;
      if (preview && wrap.open) {
        const status = wrap.querySelector('[role="status"]');
        const done = index => { status.textContent = labels[index]; };
        try { navigator.clipboard.writeText(preview.textContent).then(() => done(2), () => done(3)); }
        catch (_) { done(3); }
      }
      return true;
    }
    if (el.hasAttribute("data-pc-retry")) {
      const pc = card._pc;
      if (card._m.tab === "control" && pc?.admin && !pc.loading && incomplete(pc)) {
        pc.retry = true;
        card._draw(true);
      }
      return true;
    }
    if (el.hasAttribute("data-pc-resume")) {          /* #1613: end a pause that was asked in a message */
      const pc = card._pc, id = el.getAttribute("data-pc-resume"), until = nativeStatus(card._m)?.paused[id];
      if (!pc?.admin || !pc.entry || !until || pc.resume?.state === "sending") return true;
      const asked = pc.resume = { id, until, state: "sending" };
      card._draw(true);
      Promise.resolve().then(() => card._hass.callWS({ type: "daikin_cycle_ml/native_commission", entry_id: pc.entry,
        action: "resume_function", feature: id })).then(() => { asked.state = "done"; }, () => { asked.state = "failed"; })
        .finally(() => card._draw(true));
      return true;
    }
    if (el.hasAttribute("data-pc-wait")) {            /* #1828: undo one change, or give everything back for a while */
      const pc = card._pc, id = el.getAttribute("data-pc-wait"), state = nativeStatus(card._m);
      if (!pc?.admin || !pc.entry || !state || card._hass?.user?.is_admin !== true || pc.wait?.state === "sending") return true;
      const ids = WAITS.filter(x => id === "all" ? ["ask","act"].includes(get(state.functions,x)) && !get(state.paused,x) : x === id && state.undo.includes(x));
      if (!ids.length) return true;
      const wait = pc.wait = { id, all: id === "all", state: "sending" };
      card._draw(true);
      Promise.allSettled(ids.map(async feature => card._hass.callWS({ type: "daikin_cycle_ml/native_commission", entry_id: pc.entry, action: "pause_function", feature })))
        .then(done => { wait.state = done.some(r => r.status === "rejected") ? "failed" : "done"; card._draw(true); });
      return true;
    }
    if (el.hasAttribute("data-pc-profile")) {
      const pc = card._pc, id = el.getAttribute("data-pc-profile");
      if (!pc?.admin || card._m?.tab !== "control" || card._hass?.user?.is_admin !== true
          || !nativeStatus(card._m) || (id && !FUNCTIONS.includes(id))) return true;
      const previous = pc.profile, panel = card._nativePanel;
      if (!id && panel?.dirty && !window.confirm(panel.say.leave)) return true;
      pc.profile = id || null;
      pc.focusProfile = !!id;
      card._draw(true);
      if (!id && previous) {
        const from = card.shadowRoot?.querySelector(`[data-pc-profile="${previous}"]`);
        from?.focus({preventScroll:true});
        from?.closest("li")?.scrollIntoView?.({block:"center"});
      }
      return true;
    }
    if (el.hasAttribute("data-pc-native")) {
      const pc = card._pc, hass = card._hass, action = el.getAttribute("data-pc-native");
      const check = nativeStatus(card._m)?.check;
      if (!pc?.admin || !pc.entry || pc.pendingNative || hass.user?.is_admin !== true || !check
          || !["select_act", "select_ask", "ask_return", "stop_unattended", "decline", "reconcile_stopped"].includes(action)
          || el.getAttribute("data-revision") !== (check.ticket || "")) return true;
      const extra = {};
      if (action === "reconcile_stopped") {
        const words = detailText[card._m.lang] || detailText.en;
        const reading = window.prompt(words[4]);
        if (!check.stopping || !reading?.trim() || !Number.isFinite(Number(reading))) return true;
        Object.assign(extra, {verified_local_restore:true, measured:Number(reading), ticket:check.recovery});
      }
      clearTimeout(card._nativeTimer);
      card._nativeRead = card._nativeTimer = null;
      pc.pendingNative = true;
      pc.responseFor = check;
      pc.response = null;
      card._draw(true);
      Promise.resolve().then(() => hass.callWS({type:"daikin_cycle_ml/native_commission",
        entry_id:pc.entry, action, ...(check.ticket ? {ticket:check.ticket} : {}), ...extra}))
        .then(() => { pc.response = "sent"; }, () => { pc.response = "error"; })
        .finally(() => { pc.pendingNative = false; pc.detail = null; if (card._pc === pc) card._draw(true); });
      return true;
    }
    if (el.hasAttribute("data-pc-diagnostics") && card._m.ids.control) {
      card.dispatchEvent(new CustomEvent("hass-more-info", {bubbles: true, composed: true, detail: {entityId: card._m.ids.control}}));
      return true;
    }
    const automation = el.getAttribute("data-pc-automation");
    if (!automation) return false;
    const pc = card._pc, hass = card._hass, attrs = card._m.control?.attributes || {};
    if (!pc?.admin || hass?.user?.is_admin !== true || !pc.entry || !pc.sensor || !get(attrs.blueprints, automation)) return true;
    const request = {key: automation, loading: true};
    pc.request = request; card._draw(true);
    Promise.resolve().then(() => hass.callWS({type: "daikin_cycle_ml/planner_automation", entry_id: pc.entry, sensor: pc.sensor,
      automation})).then((result) => {
      if (result?.kind === "existing" && result.automation === request.key) request.data = result;
    }, () => {}).finally(() => {
      request.loading = false;
      if (card._pc === pc && pc.request === request) card._draw(true);
    });
    return true;
  }
  P.control = {routes, functionHelp, mount, resetPanel, detailText, sync, render, click, diagnostics, nativeStatus, overallMode, actingMode, roomPlanned, waits: WAITS, attributionCost, commissioningGuide: COMMISSIONING_GUIDE};
  window.__dcmPlannerBoot?.();
})();
