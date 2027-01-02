"""Pure, localized, plain-text presentation for Native Control and planning notices."""
from __future__ import annotations

import math
import re
from collections.abc import Mapping
from datetime import datetime, tzinfo
from typing import Any

from .native_action_facts import lines as fact_lines
from .native_action_words import lines as action_lines
from .native_advice_words import WORDS as ADVICE_WORDS
from .native_advice_words import sentence

TITLE_PREFIX = "Daikin Cycle ML — "
_DIVIDER = "━━━━━━━━━━━━━━━━━━━━━━"
_CATEGORIES = ("advice", "ask", "act", "off", "plan", "recovery")
_STATUSES = (
    "new", "changed", "ignored", "expired", "proposed", "planned", "moved",
    "deferred", "cancelled", "not_planned", "pending", "approved", "declined",
    "superseded", "already_handled", "unauthorized", "blocked", "queued", "sent",
    "awaiting_confirmation", "confirmed", "uncertain", "manual_takeover", "stopped",
    "return_due", "return_pending", "return_confirmed", "return_failed",
    "delivery_failed", "channel_unavailable", "unknown", "paused", "resumed", "repeated", "revised",
    "started", "not_started",
)
_FEATURES = (
    "damped_lwt_comfort_trim", "smart_hot_water", "solar_boost", "cheap_hours_preheat",
    "room_temp_climate_start_stop", "mild_weather_turnover_guard", "learning_phase_guard",
    "p1p2_curve_sync", "dhw_reheat", "preheat", "coast", "scheduled", "quiet_hours",
)
_REASONS = (
    "hot_water_priority", "solar_priority", "manual_takeover", "missing_prices",
    "stale_inputs", "comfort", "conflict", "missing_weather", "forecast_changed",
    "unsupported", "heating_schedule", "missing_feedback",
)
_SOURCES = ("recommendation", "equipment_schedule", "approved_action")
_LABELS = (
    "installation", "category", "status", "function", "reason", "before", "proposal",
    "after", "window", "previous", "deadline", "source", "on", "off",
    "no_write", "verify_first", "sent_only", "approved_only", "open", "not_available",
)

_CATALOG = {
    "en": (
        "Advice|Approval request|Automatic control|Control stopped|Planner|Recovery",
        "New advice|Updated|Dismissed|Expired|Proposed|Planned|Rescheduled|Deferred|Cancelled|Not planned|"
        "Waiting for your answer|Approved|Declined|Replaced by a newer proposal|Already handled|Not authorized|"
        "Not executed|Queued|Command sent|Waiting for confirmation|Confirmed|Outcome uncertain|Manual takeover|"
        "Stopped|Return scheduled|Waiting for return confirmation|Original value confirmed|Return not confirmed|"
        "Delivery failed|Channel unavailable|Status unavailable|Paused at your request|Continues at your request|Same advice|Other advice|Started|Not started",
        "Comfort correction|Smart hot water|Solar boost|Efficient heating timing|Room control|Mild-weather guard|"
        "Learning guard|Heating curve sync|Hot water reheat|Preheat|Coast|Daikin schedule|Quiet hours",
        "Hot water takes priority|Solar surplus takes priority|Someone else took control|Future prices are missing|"
        "Measurements are no longer current|Comfort limits would be exceeded|Another controller is using the same target|"
        "Weather forecast is missing|Planning conditions changed|This device or adapter does not support the change|"
        "The existing heating schedule takes priority|No independent confirmation from the heat pump",
        "DCM recommendation|Existing Daikin schedule|Approved DCM action",
        "Heat pump|Mode|Status|Function|Reason|Current value|Proposed value|Confirmed value|Time window|"
        "Previous start|Reply by|Source|On|Off|No command was sent.|Check your heat pump before trying again.|"
        "The command has not yet been confirmed by the heat pump.|Approval does not confirm execution.|"
        "Open Planner & Control in Home Assistant.|Not available",
    ),
    "pl": (
        "Zalecenie|Prośba o zgodę|Sterowanie automatyczne|Sterowanie zatrzymane|Planner|Przywracanie",
        "Nowe zalecenie|Zaktualizowano|Odrzucono|Wygasło|Zaproponowano|Zaplanowano|Zmieniono termin|Odłożono|Anulowano|Niezaplanowane|"
        "Czeka na Twoją odpowiedź|Zatwierdzono|Odmówiono|Zastąpiono nowszą propozycją|Już obsłużono|Brak zgody|"
        "Nie wykonano|W kolejce|Wysłano polecenie|Oczekuje na potwierdzenie|Potwierdzono|Wynik niepewny|Przejęcie ręczne|"
        "Zatrzymano|Zaplanowano powrót|Oczekuje na potwierdzenie powrotu|Potwierdzono pierwotną wartość|Powrót niepotwierdzony|"
        "Nie dostarczono|Kanał niedostępny|Stan niedostępny|Wstrzymano na Twoją prośbę|Wznowiono na Twoją prośbę|To samo zalecenie|Inne zalecenie|Rozpoczęto|Nie rozpoczęto",
        "Korekta komfortu|Inteligentna CWU|Doładowanie słoneczne|Ogrzewanie w najlepszym czasie|Sterowanie pokojowe|Ochrona przy łagodnej pogodzie|"
        "Ochrona etapu uczenia|Synchronizacja krzywej grzewczej|Dogrzewanie CWU|Grzanie na zapas|Korzystanie z zapasu ciepła|Harmonogram Daikin|Godziny ciszy",
        "Pierwszeństwo ma CWU|Pierwszeństwo ma nadwyżka słoneczna|Ktoś inny przejął sterowanie|Brakuje przyszłych cen|"
        "Pomiary nie są już aktualne|Przekroczono by granice komfortu|Tę samą wartość zmienia inny kontroler|"
        "Brakuje prognozy pogody|Zmieniły się warunki planowania|To urządzenie lub połączenie nie obsługuje tej zmiany|"
        "Pierwszeństwo ma istniejący harmonogram ogrzewania|Brak niezależnego potwierdzenia z pompy ciepła",
        "Zalecenie DCM|Istniejący harmonogram Daikin|Zatwierdzone działanie DCM",
        "Pompa ciepła|Tryb|Stan|Funkcja|Powód|Obecna wartość|Proponowana wartość|Potwierdzona wartość|Przedział czasu|"
        "Poprzedni start|Odpowiedz do|Źródło|Włączone|Wyłączone|Nie wysłano polecenia.|Sprawdź pompę ciepła, zanim spróbujesz ponownie.|"
        "Pompa ciepła jeszcze nie potwierdziła polecenia.|Zgoda nie potwierdza wykonania.|"
        "Otwórz Planner i sterowanie w Home Assistant.|Niedostępne",
    ),
    "nl": (
        "Advies|Goedkeuringsvraag|Automatische regeling|Regeling gestopt|Planning|Herstel",
        "Nieuw advies|Bijgewerkt|Genegeerd|Verlopen|Voorgesteld|Ingepland|Verplaatst|Uitgesteld|Geannuleerd|"
        "Niet ingepland|Wacht op je antwoord|Goedgekeurd|Geweigerd|Vervangen door een nieuw voorstel|"
        "Al afgehandeld|Geen toestemming|Niet uitgevoerd|In de wachtrij|Opdracht verstuurd|"
        "Wacht op bevestiging|Bevestigd|Uitkomst onzeker|Handmatig overgenomen|Gestopt|Terugzetten gepland|"
        "Wacht op bevestiging van terugzetten|Oorspronkelijke waarde bevestigd|Terugzetten niet bevestigd|"
        "Melding niet bezorgd|Kanaal niet beschikbaar|Status niet beschikbaar|Gepauzeerd op jouw verzoek|Gaat verder op jouw verzoek|Zelfde advies|Ander advies|Gestart|Niet gestart",
        "Comfortcorrectie|Slim warm water|Zonneboost|Slim verwarmen op het juiste uur|Kamerregeling|"
        "Bewaking bij zacht weer|Bewaking leerfase|Stooklijn synchroniseren|Warm water opwarmen|"
        "Voorverwarmen|Uitrollen|Daikin-schema|Stille uren",
        "Warm water heeft voorrang|Zonoverschot heeft voorrang|Iemand anders heeft de regeling overgenomen|"
        "Toekomstige stroomprijzen ontbreken|De metingen zijn niet meer actueel|De comfortgrenzen zouden worden overschreden|"
        "Een andere regeling gebruikt dezelfde instelling|De weersverwachting ontbreekt|De planning is veranderd|De warmtepomp of adapter ondersteunt dit niet|"
        "Het bestaande verwarmingsschema heeft voorrang|Geen onafhankelijke bevestiging van de warmtepomp",
        "DCM-voorstel|Bestaand Daikin-schema|Goedgekeurde DCM-actie",
        "Warmtepomp|Modus|Status|Functie|Reden|Huidige waarde|Voorgestelde waarde|Bevestigde waarde|Tijdvak|"
        "Vorige start|Reageer vóór|Bron|Aan|Uit|Er is geen opdracht verstuurd.|Controleer je Daikin voordat je het opnieuw probeert.|"
        "De warmtepomp heeft de opdracht nog niet bevestigd.|Goedkeuring is geen bevestiging van uitvoering.|"
        "Open Planner & regeling in Home Assistant.|Niet beschikbaar",
    ),
    "fr": (
        "Conseil|Demande d’approbation|Pilotage automatique|Pilotage arrêté|Planning|Rétablissement",
        "Nouveau conseil|Mis à jour|Ignoré|Expiré|Proposé|Planifié|Replanifié|Reporté|Annulé|Non planifié|"
        "En attente de votre réponse|Approuvé|Refusé|Remplacé par une nouvelle proposition|Déjà traité|"
        "Non autorisé|Non exécuté|En file d’attente|Commande envoyée|En attente de confirmation|Confirmé|"
        "Résultat incertain|Reprise manuelle|Arrêté|Retour planifié|En attente de confirmation du retour|"
        "Valeur d’origine confirmée|Retour non confirmé|Échec de l’envoi|Canal indisponible|État indisponible|En pause à votre demande|Reprise à votre demande|Même conseil|Autre conseil|Démarré|Non démarré",
        "Correction de confort|Eau chaude intelligente|Boost solaire|Chauffage au bon moment|"
        "Régulation ambiante|Protection par temps doux|Protection de l’apprentissage|"
        "Synchronisation de la courbe de chauffe|Réchauffage de l’eau chaude|Préchauffage|Pause de chauffe|Programme Daikin|Heures silencieuses",
        "L’eau chaude est prioritaire|Le surplus solaire est prioritaire|Un autre pilotage a repris la main|"
        "Les tarifs à venir manquent|Les mesures ne sont plus à jour|Les limites de confort seraient dépassées|"
        "Une autre régulation utilise le même réglage|La prévision météo manque|Les conditions de planification ont changé|L’appareil ou l’adaptateur ne prend pas en charge ce réglage|"
        "Le programme de chauffage existant est prioritaire|Pas de confirmation indépendante de la pompe à chaleur",
        "Recommandation DCM|Programme Daikin existant|Action DCM approuvée",
        "Pompe à chaleur|Mode|État|Fonction|Raison|Valeur actuelle|Valeur proposée|Valeur confirmée|"
        "Créneau|Début précédent|Répondre avant|Source|Activé|Désactivé|Aucune commande n’a été envoyée.|"
        "Vérifiez votre pompe à chaleur avant de réessayer.|La pompe à chaleur n’a pas encore confirmé la commande.|"
        "L’approbation ne confirme pas l’exécution.|Ouvrez Planificateur et pilotage dans Home Assistant.|Non disponible",
    ),
    "it": (
        "Consiglio|Richiesta di approvazione|Controllo automatico|Controllo disattivato|Pianificazione|Ripristino",
        "Nuovo consiglio|Aggiornato|Ignorato|Scaduto|Proposto|Pianificato|Riprogrammato|Rinviato|Annullato|"
        "Non pianificato|In attesa della tua risposta|Approvato|Rifiutato|Sostituito da una nuova proposta|"
        "Già gestito|Non autorizzato|Non eseguito|In coda|Comando inviato|In attesa di conferma|Confermato|"
        "Esito incerto|Controllo manuale|Interrotto|Ripristino pianificato|In attesa della conferma del ripristino|"
        "Valore originale confermato|Ripristino non confermato|Invio non riuscito|Canale non disponibile|Stato non disponibile|In pausa su tua richiesta|Riprende su tua richiesta|Stesso consiglio|Altro consiglio|Avviato|Non avviato",
        "Correzione comfort|Acqua calda intelligente|Boost solare|Riscaldamento al momento giusto|"
        "Controllo ambiente|Protezione con clima mite|Protezione fase di apprendimento|"
        "Sincronizzazione curva climatica|Riscaldamento acqua calda|Preriscaldamento|Pausa di riscaldamento|Programma Daikin|Ore silenziose",
        "L’acqua calda ha la priorità|Il surplus solare ha la priorità|Un altro controllo è intervenuto|"
        "Mancano le tariffe future|Le misurazioni non sono più aggiornate|I limiti di comfort verrebbero superati|"
        "Un altro controllo usa la stessa impostazione|Mancano le previsioni meteo|Le condizioni di pianificazione sono cambiate|Il dispositivo o l’adattatore non supporta la modifica|"
        "Il programma di riscaldamento esistente ha la priorità|Nessuna conferma indipendente dalla pompa di calore",
        "Consiglio DCM|Programma Daikin esistente|Azione DCM approvata",
        "Pompa di calore|Modalità|Stato|Funzione|Motivo|Valore attuale|Valore proposto|Valore confermato|"
        "Fascia oraria|Inizio precedente|Rispondi entro|Origine|Acceso|Spento|Non è stato inviato alcun comando.|"
        "Controlla la pompa di calore prima di riprovare.|La pompa di calore non ha ancora confermato il comando.|"
        "L’approvazione non conferma l’esecuzione.|Apri Pianificazione e controllo in Home Assistant.|Non disponibile",
    ),
    "de": (
        "Empfehlung|Freigabeanfrage|Automatische Regelung|Regelung gestoppt|Planung|Wiederherstellung",
        "Neue Empfehlung|Aktualisiert|Ignoriert|Abgelaufen|Vorgeschlagen|Geplant|Umgeplant|Verschoben|"
        "Abgebrochen|Nicht eingeplant|Wartet auf deine Antwort|Freigegeben|Abgelehnt|Durch neuen Vorschlag ersetzt|"
        "Bereits erledigt|Nicht berechtigt|Nicht ausgeführt|In der Warteschlange|Befehl gesendet|Wartet auf Bestätigung|"
        "Bestätigt|Ausgang unklar|Manuell übernommen|Gestoppt|Rückkehr geplant|Bestätigung der Rückkehr steht aus|"
        "Ausgangswert bestätigt|Rückkehr nicht bestätigt|Zustellung fehlgeschlagen|Kanal nicht verfügbar|Status nicht verfügbar|Auf deinen Wunsch pausiert|Läuft auf deinen Wunsch weiter|Gleiche Empfehlung|Andere Empfehlung|Gestartet|Nicht gestartet",
        "Komfortkorrektur|Intelligentes Warmwasser|Solar-Boost|Zum richtigen Zeitpunkt heizen|"
        "Raumregelung|Schutz bei mildem Wetter|Schutz der Lernphase|Heizkurve abgleichen|"
        "Warmwasser nachheizen|Vorheizen|Heizpause|Daikin-Zeitplan|Ruhezeiten",
        "Warmwasser hat Vorrang|Solarüberschuss hat Vorrang|Eine andere Regelung hat übernommen|"
        "Künftige Strompreise fehlen|Die Messwerte sind nicht mehr aktuell|Komfortgrenzen würden überschritten|"
        "Eine andere Regelung nutzt denselben Sollwert|Die Wettervorhersage fehlt|Die Planungsbedingungen haben sich geändert|Das Gerät oder der Adapter unterstützt die Änderung nicht|"
        "Der bestehende Heizzeitplan hat Vorrang|Keine unabhängige Bestätigung der Wärmepumpe",
        "DCM-Empfehlung|Bestehender Daikin-Zeitplan|Freigegebene DCM-Aktion",
        "Wärmepumpe|Modus|Status|Funktion|Grund|Aktueller Wert|Vorgeschlagener Wert|Bestätigter Wert|"
        "Zeitfenster|Vorheriger Start|Antwort bis|Quelle|Ein|Aus|Es wurde kein Befehl gesendet.|"
        "Prüfe deine Wärmepumpe, bevor du es erneut versuchst.|Die Wärmepumpe hat den Befehl noch nicht bestätigt.|"
        "Eine Freigabe bestätigt nicht die Ausführung.|Öffne Planung und Steuerung in Home Assistant.|Nicht verfügbar",
    ),
}
_LABEL_KEYS = (_CATEGORIES, _STATUSES, _FEATURES, _REASONS, _SOURCES, _LABELS)
_COPY = {
    language: tuple(dict(zip(keys, row.split("|"), strict=True)) for keys, row in zip(_LABEL_KEYS, rows, strict=True))
    for language, rows in _CATALOG.items()
}

_STATUS_ALIASES = {
    "ask_pending": "pending", "approval_needed": "pending", "ask": "pending",
    "waiting": "pending", "no_current_proposal": "expired", "stale_proposal": "superseded",
    "handoff_pending": "awaiting_confirmation", "readback_pending": "awaiting_confirmation",
    "readback_timeout": "uncertain", "recovery_required": "return_failed", "restored": "return_confirmed",
    "returning": "return_pending", "return_timeout": "return_failed", "invalidated": "superseded",
    "not_executed": "blocked", "unavailable": "channel_unavailable",
}
_REASON_ALIASES = {
    "stale": "stale_inputs", "source_stale": "stale_inputs", "telemetry_stale": "stale_inputs",
    "forecast_conflict": "forecast_changed", "conflicting_owner": "conflict", "resource_in_use": "conflict",
    "native_dhw_overlap": "hot_water_priority", "hot_water_overlap": "hot_water_priority",
    "invalid_price": "missing_prices", "no_price": "missing_prices", "missing_price": "missing_prices",
    "no_weather": "missing_weather", "no_forecast": "missing_weather", "unsupported_operation": "unsupported",
    "unsupported_mapping": "unsupported", "p1p2_capability_unverified": "unsupported",
    "comfort_veto": "comfort", "feedback_unverified": "missing_feedback",
    "readiness_required": "learning", "incomplete_evidence": "learning", "unverified_prediction": "learning",
    "competing_owner": "conflict", "existing_owner": "conflict", "legacy_busy": "conflict",
    "plan_changed": "proposal_changed", "profile_changed": "proposal_changed",
    "curve_budget": "write_reserve", "return_reserve": "write_reserve",
    "schedule": "heating_schedule", "review_solar": "review_solar_window", "handoff_unconfirmed": "missing_feedback",
}
_EXTRA_REASON_CODES = ("proposal_changed", "route_changed", "protected", "write_reserve", "missing_inputs",
                       "room_cold", "room_warm", "review_boost", "review_price_window", "review_solar_window", "learning", "dhw_off")
_EXTRA_REASONS = {
    "en": "The proposed change is no longer the same|The authorized device or route changed|A safety check withheld the action|Not enough capacity for both the change and its return|Required planner data is missing|The room is below its comfort range|The room is above its comfort range|A hot-water opportunity is available|Check the expected price window|Check the expected solar window|DCM first checks this advice against your measurements|Hot water is off on the heat pump. DCM changes nothing for hot water until it is on again. Switch it on in the Onecta app or on the heat pump",
    "pl": "Proponowana zmiana nie jest już taka sama|Zmieniło się dozwolone urządzenie lub połączenie|Działanie wstrzymała kontrola bezpieczeństwa|Za mało dostępnych zapisów na zmianę i jej cofnięcie|Brakuje wymaganych danych planera|W pomieszczeniu jest chłodniej niż zakres komfortu|W pomieszczeniu jest cieplej niż zakres komfortu|Jest dobra okazja do podgrzania CWU|Sprawdź oczekiwane okno cenowe|Sprawdź oczekiwane okno słoneczne|DCM najpierw sprawdza to zalecenie na podstawie Twoich pomiarów|CWU jest wyłączona w pompie ciepła. DCM nie zmienia niczego w CWU, dopóki nie zostanie ponownie włączona. Włącz ją w aplikacji Onecta lub na pompie ciepła",
    "nl": "Het voorstel is gewijzigd|Het bevoegde apparaat of de regelroute is gewijzigd|Een veiligheidscontrole heeft de actie geblokkeerd|Onvoldoende schrijfreserve voor de wijziging én het terugzetten|Vereiste planningsgegevens ontbreken|De kamer zit onder het comfortbereik|De kamer zit boven het comfortbereik|Er is een geschikt moment voor warm water|Bekijk het verwachte tariefvenster|Bekijk het verwachte zonnevenster|DCM toetst dit advies eerst aan je metingen|Warm water staat uit op de warmtepomp. DCM verandert niets aan warm water tot het weer aanstaat. Zet het aan in de Onecta-app of op de warmtepomp",
    "fr": "La proposition a changé|L’appareil ou la route autorisée a changé|Un contrôle de sécurité a bloqué l’action|Réserve insuffisante pour la modification et le retour|Données de planification nécessaires manquantes|La pièce est sous la plage de confort|La pièce est au-dessus de la plage de confort|Un créneau est disponible pour l’eau chaude|Vérifiez la période tarifaire prévue|Vérifiez le créneau solaire prévu|DCM vérifie d’abord ce conseil avec vos mesures|L’eau chaude est arrêtée sur la pompe à chaleur. DCM ne change rien à l’eau chaude tant qu’elle n’est pas remise en marche. Activez-la dans l’app Onecta ou sur la pompe à chaleur",
    "it": "La proposta è cambiata|Il dispositivo o il percorso autorizzato è cambiato|Un controllo di sicurezza ha bloccato l’azione|Riserva insufficiente per modifica e ripristino|Mancano dati necessari alla pianificazione|La stanza è sotto la fascia di comfort|La stanza è sopra la fascia di comfort|Fascia disponibile per l’acqua calda|Controlla la fascia tariffaria prevista|Controlla la fascia solare prevista|DCM verifica prima questo consiglio con le tue misure|L’acqua calda è spenta sulla pompa di calore. DCM non cambia nulla per l’acqua calda finché non viene riaccesa. Accendila nell’app Onecta o sulla pompa di calore",
    "de": "Der Vorschlag hat sich geändert|Das freigegebene Gerät oder der Steuerweg hat sich geändert|Eine Sicherheitsprüfung hat die Aktion blockiert|Die Reserve für Änderung und Rückstellung reicht nicht|Benötigte Planungsdaten fehlen|Die Raumtemperatur liegt unter dem Komfortbereich|Die Raumtemperatur liegt über dem Komfortbereich|Ein passendes Zeitfenster für Warmwasser ist verfügbar|Prüfe das erwartete Tarifzeitfenster|Prüfe das erwartete Solarzeitfenster|DCM prüft diese Empfehlung zuerst an deinen Messwerten|Warmwasser ist an der Wärmepumpe ausgeschaltet. DCM ändert nichts am Warmwasser, bis es wieder eingeschaltet ist. Schalte es in der Onecta-App oder an der Wärmepumpe ein",
}
_EXTRA = {lang: dict(zip(_EXTRA_REASON_CODES, copy.split("|"), strict=True)) for lang, copy in _EXTRA_REASONS.items()}
_ICONS = {"advice": "💡", "ask": "❓", "act": "⚙️", "off": "⏸️", "plan": "📅", "recovery": "⚠️"}
_UNITS = frozenset({"°C", "°F", "K", "%", "kW", "W", "kWh", "EUR", "ct/kWh", "min", "l/min"})
_MODEL_LABEL = re.compile(r"[A-Za-z0-9][A-Za-z0-9 ./+()\-]{0,63}")


def _clock(value: float | None, tz: tzinfo) -> str | None:
    if value is None or isinstance(value, bool) or not math.isfinite(value):
        return None
    try:
        # Keep the UTC offset explicit so repeated wall times remain distinguishable.
        local = datetime.fromtimestamp(value, tz)
    except (ValueError, OverflowError, OSError):
        return None
    return local.isoformat(sep=" ", timespec="minutes")


def _reading(value: float | bool | None, unit: str | None, language: str, labels: dict[str, str]) -> str | None:
    if isinstance(value, bool):
        return labels["on" if value else "off"]
    if value is None or not math.isfinite(value):
        return None
    number = f"{value:.2f}".rstrip("0").rstrip(".")
    if language != "en":
        number = number.replace(".", ",")
    return f"{number} {unit}" if unit in _UNITS else number


def feature_name(language: str, feature: str | None) -> str:
    """The name of a function as every notification writes it."""
    return str(_COPY.get(language, _COPY["en"])[2].get(feature or "") or "DCM")


_BY_ITSELF = {     # #1847
    "en": "DCM checks again and sends the command by itself, at the earliest 5 minutes before the start.",
    "pl": "DCM sprawdzi ponownie i samo wyśle polecenie, najwcześniej 5 minut przed początkiem.",
    "nl": "DCM controleert opnieuw en stuurt de opdracht vanzelf, ten vroegste 5 minuten voor de start.",
    "fr": "DCM vérifie à nouveau et envoie la commande seul, au plus tôt 5 minutes avant le début.",
    "it": "DCM ricontrolla e invia il comando da solo, al più presto 5 minuti prima dell'inizio.",
    "de": "DCM prüft erneut und sendet den Befehl von selbst, frühestens 5 Minuten vor Beginn.",
}
_BOUNDED_RETURN = {
    "en": "For a bounded native hot-water boost, approval includes the safe return to your own setting, without another reply.",
    "nl": "Bij een begrensde native warmwaterboost omvat je goedkeuring ook de veilige terugkeer naar je eigen instelling, zonder nieuw antwoord.",
    "fr": "Pour une relance native d'eau chaude limitée, votre accord comprend le retour sécurisé à votre réglage, sans autre réponse.",
    "it": "Per un aumento nativo limitato dell'acqua calda, l'approvazione comprende il ripristino sicuro della tua impostazione, senza un'altra risposta.",
    "de": "Bei einer zeitlich begrenzten nativen Warmwasseranhebung umfasst die Genehmigung auch die sichere Rückkehr zur eigenen Einstellung, ohne weitere Antwort.",
    "pl": "Przy ograniczonym czasowo natywnym dogrzaniu wody zgoda obejmuje również bezpieczny powrót do własnego ustawienia, bez kolejnej odpowiedzi.",
}


def render_notification(
    *,
    language: str,
    category: str,
    status: str,
    model: str,
    observed_at: float,
    tz: tzinfo,
    feature: str | None = None,
    reason: str | None = None,
    start: float | None = None,
    end: float | None = None,
    current: float | bool | None = None,
    proposed: float | bool | None = None,
    confirmed: float | bool | None = None,
    unit: str | None = None,
    deadline: float | None = None,
    prior_start: float | None = None,
    source: str | None = None,
    emoji: bool = True,
    command_sent: bool | None = None,
    action: str | None = None,
    via: str | None = None,
    by: str | None = None,
    seconds: float | None = None,
    facts: Mapping[str, Any] | None = None,
    proposal: str | None = None,
    prior_proposal: str | None = None,
    prior_at: float | None = None,
    prior_value: str | None = None,
) -> tuple[str, str]:
    """Return a literal title and body; transports must escape their own parse modes.

    Feature, status, reason, and source are codes, never free-form payloads.
    `command_sent` is explicit evidence for a refused proposal, not inferred
    from a transport callback or from an ambiguous runtime result.
    """
    language = language.strip().replace("_", "-").split("-")[0].lower()
    language = language if language in _COPY else "en"
    categories, statuses, features, reasons, sources, labels = _COPY[language]
    category = category if category in categories else "plan"
    status = _STATUS_ALIASES.get(status, status)
    status = status if status in statuses else "unknown"
    heading = statuses[status]
    feature_label = features.get(feature or "")
    mode = categories[category]
    title = TITLE_PREFIX + (f"{_ICONS[category]} " if emoji else "") + mode.upper() + " · " + heading.upper()
    model = " ".join(model.split()) if _MODEL_LABEL.fullmatch(model) else labels["not_available"]
    stamp = _clock(observed_at, tz) or labels["not_available"]
    line = [f"🏠 {model} · 🕐 {stamp}" if emoji else f"{labels['installation']}: {model} · {stamp}", _DIVIDER]
    line += [f"{labels['category']}: {mode}", f"{labels['status']}: {heading}"]

    def add(key: str, text: str | None) -> None:
        if text is not None:
            line.append(f"{labels[key]}: {text}")

    add("function", feature_label)
    advice = ADVICE_WORDS[language]
    said = sentence(language, proposal)
    if said:                                    # #1617: what would change comes first
        line.append(f"{advice['advice' if category == 'advice' else 'proposal']}: {said}")
    before, given = sentence(language, prior_proposal), _clock(prior_at, tz)
    if status == "repeated" and given:
        line.append(f"{advice['first']}: {given}")
    elif before and given:
        line.append(f"{advice['previous']} ({given}): {before}" + (f" ({prior_value})" if prior_value else ""))
    line += action_lines(language, action, via, by, seconds)
    add("source", sources.get(source or ""))
    if not said:
        add("reason", (reasons | _EXTRA[language]).get(_REASON_ALIASES.get(reason or "", reason or "")))
    details = len(line)
    line += fact_lines(language, facts or {})
    add("before", _reading(current, unit, language, labels))
    add("proposal", _reading(proposed, unit, language, labels))
    if status in {"confirmed", "return_confirmed"}:
        add("after", _reading(confirmed, unit, language, labels))
    first, last = _clock(start, tz), _clock(end, tz)
    add("window", f"{first} → {last}" if first and last and start is not None and end is not None and end > start else first)
    add("previous", _clock(prior_start, tz))
    if category == "ask" and status in {"proposed", "pending", "return_due"}:
        add("deadline", _clock(deadline, tz))
    if len(line) > details:
        line.insert(details, _DIVIDER)
    line.append(_DIVIDER)
    if status in {"uncertain", "return_failed", "manual_takeover"}:
        line.append(labels["verify_first"])
    elif status in {"sent", "awaiting_confirmation", "return_pending"}:
        line.append(labels["sent_only"])
    elif status in {"approved", "queued"}:
        line.append(labels["approved_only"])
        if first and status == "approved" and feature in {"cheap_hours_preheat", "solar_boost"}:
            line.append(_BY_ITSELF[language])
    elif category == "advice" and command_sent is False:
        line.append(advice["unchanged"])
    elif command_sent is False and status in {"declined", "blocked", "expired", "unauthorized", "superseded"}:
        line.append(labels["no_write"])
    if category == "ask" and status in {"proposed", "pending"} and feature == "smart_hot_water":
        line.append(_BOUNDED_RETURN[language])
    line.append(labels["open"])
    return title, "\n".join(line)
