"""Language for official blueprint notices, independent from actuator decisions."""
from __future__ import annotations

import math
import re
from datetime import datetime, timezone, tzinfo
from collections.abc import Mapping
from typing import Any

from .engine.alert_texts import localize_number

# Dutch, French, Italian, German. English is the blueprint's fallback.
_TITLES = {
    "advice_ready_automations_resumed": ("Advies klaar, automatiseringen hervat", "Conseil prêt, automatisations reprises", "Consiglio pronto, automazioni riprese", "Empfehlung bereit, Automationen fortgesetzt", "Zalecenie gotowe, automatyzacje wznowione"),
    "cheap_hours_now": ("Voordelige uren begonnen", "Heures moins chères en cours", "Fascia economica in corso", "Günstige Stunden begonnen", "Zaczęły się tanie godziny"),
    "curve_sync_refused": ("Synchronisatie van stooklijn geweigerd", "Synchronisation de la courbe refusée", "Sincronizzazione della curva rifiutata", "Abgleich der Heizkurve abgelehnt", "Odrzucono synchronizację krzywej grzewczej"),
    "good_moment_for_hot_water": ("Goed moment voor warm water", "Bon moment pour chauffer l’eau", "Buon momento per scaldare l’acqua", "Guter Zeitpunkt für Warmwasser", "Dobra pora na ciepłą wodę"),
    "heating_curve_sent": ("Stooklijn verzonden", "Courbe de chauffe envoyée", "Curva di riscaldamento inviata", "Heizkurve gesendet", "Wysłano krzywą grzewczą"),
    "heating_curve_unchanged": ("Stooklijn ongewijzigd", "Courbe de chauffe inchangée", "Curva di riscaldamento invariata", "Heizkurve unverändert", "Krzywa grzewcza bez zmian"),
    "heating_paused": ("Verwarming gepauzeerd", "Chauffage en pause", "Riscaldamento in pausa", "Heizung pausiert", "Ogrzewanie wstrzymane"),
    "heating_resumed": ("Verwarming hervat", "Chauffage repris", "Riscaldamento ripreso", "Heizung fortgesetzt", "Ogrzewanie wznowione"),
    "mild_weather_hold": ("Verwarming bij zacht weer beperkt", "Chauffage limité par temps doux", "Riscaldamento limitato con clima mite", "Heizung bei mildem Wetter begrenzt", "Ogrzewanie ograniczone przy łagodnej pogodzie"),
    "mild_weather_release": ("Normale verwarming hersteld", "Chauffage normal rétabli", "Riscaldamento normale ripristinato", "Normale Heizung wiederhergestellt", "Przywrócono normalne ogrzewanie"),
    "hot_water_boost": ("Warmwaterboost", "Relance d’eau chaude", "Boost dell’acqua calda", "Warmwasser-Boost", "Doładowanie CWU"),
    "hot_water_boost_ended": ("Warmwaterboost beëindigd", "Relance d’eau chaude terminée", "Boost dell’acqua calda terminato", "Warmwasser-Boost beendet", "Doładowanie CWU zakończone"),
    "hot_water_reheat_moved": ("Opwarming warm water verplaatst", "Chauffe d’eau chaude décalée", "Riscaldamento dell’acqua calda spostato", "Warmwasser-Aufheizen verschoben", "Przesunięto dogrzewanie CWU"),
    "learning_automations_paused": ("Automatiseringen gepauzeerd tijdens het leren", "Automatisations en pause pendant l’apprentissage", "Automazioni in pausa durante l’apprendimento", "Automationen während der Lernphase pausiert", "Automatyzacje wstrzymane podczas uczenia"),
    "lwt_trim": ("Aanpassing van de watertemperatuur", "Ajustement de la température d’eau", "Regolazione della temperatura dell’acqua", "Anpassung der Wassertemperatur", "Korekta temperatury wody"),
    "lwt_trim_target": ("Aanpassing van de watertemperatuur", "Ajustement de la température d’eau", "Regolazione della temperatura dell’acqua", "Anpassung der Wassertemperatur", "Korekta temperatury wody"),
    "lwt_trim_paused": ("Aanpassing van de watertemperatuur gepauzeerd", "Ajustement de la température d’eau en pause", "Regolazione della temperatura dell’acqua in pausa", "Anpassung der Wassertemperatur pausiert", "Korekta temperatury wody wstrzymana"),
    "lwt_trim_refused": ("Aanpassing van de watertemperatuur geweigerd", "Ajustement de la température d’eau refusé", "Regolazione della temperatura dell’acqua rifiutata", "Anpassung der Wassertemperatur abgelehnt", "Korekta temperatury wody odrzucona"),
    "mild_weather_room_too_warm": ("Zacht weer en een te warme kamer", "Temps doux, pièce trop chaude", "Clima mite, stanza troppo calda", "Mildes Wetter, Raum zu warm", "Łagodna pogoda, za ciepło w pomieszczeniu"),
    "price_shift": ("Verwarming naar een gunstiger uur verschoven", "Chauffage décalé à une heure plus favorable", "Riscaldamento spostato a un’ora più favorevole", "Heizung auf eine günstigere Stunde verschoben", "Ogrzewanie przesunięte na tańszą godzinę"),
    "price_shift_ended": ("Verwarming terug naar de normale stand", "Retour au chauffage normal", "Ritorno al riscaldamento normale", "Zurück zur normalen Heizung", "Powrót do normalnego ogrzewania"),
    "proposed_heating_curve": ("Voorgestelde stooklijn", "Courbe de chauffe proposée", "Curva di riscaldamento proposta", "Vorgeschlagene Heizkurve", "Proponowana krzywa grzewcza"),
    "solar_boost": ("Zonneboost", "Boost solaire", "Boost solare", "Solar-Boost", "Doładowanie słoneczne"),
    "solar_boost_ended": ("Zonneboost beëindigd", "Boost solaire terminé", "Boost solare terminato", "Solar-Boost beendet", "Doładowanie słoneczne zakończone"),
    "spare_solar_now": ("Zonne-overschot beschikbaar", "Surplus solaire disponible", "Eccedenza solare disponibile", "Solarüberschuss verfügbar", "Dostępna nadwyżka słoneczna"),
}

_ROOM = {
    "template": ("Blauwdruk: Kamerverwarming starten/stoppen", "Blueprint : marche/arrêt du chauffage ambiant", "Blueprint: avvio/arresto del riscaldamento ambiente", "Blueprint: Start/Stopp der Raumheizung", "Schemat: Start/stop ogrzewania pomieszczenia"),
    "owner": ("Automatisering", "Automatisation", "Automazione", "Automation", "Automatyzacja"),
    "why": ("Waarom", "Pourquoi", "Perché", "Warum", "Dlaczego"),
    "room": ("Binnen", "Intérieur", "Interno", "Innen", "Wewnątrz"),
    "target": ("Doel", "Consigne", "Obiettivo", "Ziel", "Zadana"),
    "outdoor": ("Buiten", "Extérieur", "Esterno", "Außen", "Na zewnątrz"),
    "savings": ("Energie- en kostenbesparing: nog niet beschikbaar.", "Économies d’énergie et de coût : pas encore disponibles.", "Risparmio di energia e costi: non ancora disponibile.", "Energie- und Kosteneinsparung: noch nicht verfügbar.", "Oszczędność energii i kosztów: jeszcze niedostępna."),
    "warm_room": ("De kamer is warmer dan ingesteld.", "La pièce est plus chaude que la consigne.", "La stanza è più calda della temperatura impostata.", "Der Raum ist wärmer als eingestellt.", "W pomieszczeniu jest cieplej niż ustawiono."),
    "cold_room": ("De kamer is kouder dan ingesteld.", "La pièce est plus froide que la consigne.", "La stanza è più fredda della temperatura impostata.", "Der Raum ist kälter als eingestellt.", "W pomieszczeniu jest chłodniej niż ustawiono."),
    "frost": ("Vorstbeveiliging heeft de verwarming gestart.", "La protection antigel a démarré le chauffage.", "La protezione antigelo ha avviato il riscaldamento.", "Der Frostschutz hat die Heizung gestartet.", "Ochrona przed mrozem uruchomiła ogrzewanie."),
    "turnover": ("Buiten werd het kouder dan de verwarmingsgrens.", "La température extérieure est passée sous le seuil de chauffage.", "La temperatura esterna è scesa sotto la soglia del riscaldamento.", "Draußen wurde es kälter als die Heizgrenze.", "Na zewnątrz temperatura spadła poniżej granicy ogrzewania."),
}
_CAUSES = {
    "heating_paused": {"warm_room"},
    "heating_resumed": {"cold_room", "frost", "turnover"},
}
_LOCALES = ("nl", "fr", "it", "de", "pl")

# Structured event descriptions; never translate arbitrary caller text.
_DETAIL = {
    "price_shift_ended": ("Normale instelling hersteld.", "Réglage normal rétabli.", "Impostazione normale ripristinata.", "Normale Einstellung wiederhergestellt.", "Przywrócono normalne ustawienie."),
    "solar_boost_ended": ("Normale instelling hersteld.", "Réglage normal rétabli.", "Impostazione normale ripristinata.", "Normale Einstellung wiederhergestellt.", "Przywrócono normalne ustawienie."),
    "hot_water_boost_ended": ("Normale instelling hersteld.", "Réglage normal rétabli.", "Impostazione normale ripristinata.", "Normale Einstellung wiederhergestellt.", "Przywrócono normalne ustawienie."),
    "price_shift": ("De regeling volgt het geplande tijdvak.", "La régulation suit le créneau prévu.", "La regolazione segue la fascia pianificata.", "Die Regelung folgt dem geplanten Zeitfenster.", "Sterowanie działa według zaplanowanego okna."),
    "cheap_hours_now": ("Voorverwarmen kan nu gunstig zijn. Er is niets aangepast.", "Il peut être avantageux de préchauffer maintenant. Aucun réglage modifié.", "Preriscaldare ora può essere conveniente. Nessuna impostazione modificata.", "Vorheizen kann jetzt günstig sein. Es wurde nichts geändert.", "Grzanie na zapas może się teraz opłacać. Niczego nie zmieniono."),
    "solar_boost": ("Er is zonne-overschot beschikbaar voor extra warmte.", "Le surplus solaire peut fournir un appoint de chaleur.", "Il surplus solare può fornire calore aggiuntivo.", "Solarüberschuss kann zusätzliche Wärme liefern.", "Nadwyżka słoneczna może dostarczyć dodatkowe ciepło."),
    "spare_solar_now": ("Zonne-overschot kan naar warm water of verwarming. Er is niets aangepast.", "Le surplus peut servir à l’eau chaude ou au chauffage. Aucun réglage modifié.", "Il surplus può servire per l’acqua calda o il riscaldamento. Nessuna impostazione modificata.", "Der Überschuss kann für Warmwasser oder Heizung genutzt werden. Es wurde nichts geändert.", "Nadwyżkę można wykorzystać na CWU lub ogrzewanie. Niczego nie zmieniono."),
    "hot_water_boost": ("De extra opwarming volgt het gekozen tijdvak.", "La relance suit le créneau choisi.", "Il boost segue la fascia scelta.", "Der Boost folgt dem gewählten Zeitfenster.", "Doładowanie odbywa się w wybranym oknie."),
    "good_moment_for_hot_water": ("Overweeg nu extra opwarming. Er is niets aangepast.", "Une relance peut être utile maintenant. Aucun réglage modifié.", "Può convenire un boost ora. Nessuna impostazione modificata.", "Ein Boost kann sich jetzt lohnen. Es wurde nichts geändert.", "Doładowanie może się teraz opłacać. Niczego nie zmieniono."),
    "hot_water_reheat_moved": ("De opwarming is verplaatst. De oorspronkelijke planning wordt na afloop teruggezet.", "La chauffe a été décalée. Le programme initial sera rétabli ensuite.", "Il riscaldamento è stato spostato. Il programma originale verrà ripristinato dopo.", "Das Aufheizen wurde verschoben. Der ursprüngliche Zeitplan wird danach wiederhergestellt.", "Dogrzewanie przesunięto. Potem wróci pierwotny harmonogram."),
    "lwt_trim_refused": ("De geselecteerde waarde is geen geldig temperatuurverschil (−10 tot +10 K). Niets aangepast.", "La valeur choisie n’est pas un écart valide (−10 à +10 K). Aucun réglage modifié.", "Il valore scelto non è uno scostamento valido (da −10 a +10 K). Nessuna impostazione modificata.", "Der gewählte Wert ist keine gültige Verschiebung (−10 bis +10 K). Es wurde nichts geändert.", "Wybrana wartość nie jest prawidłowym przesunięciem (od −10 do +10 K). Niczego nie zmieniono."),
    "lwt_trim_paused": ("Te weinig beschikbare opdrachten op de bridge. Niets aangepast.", "Trop peu de commandes disponibles sur le pont. Aucun réglage modifié.", "Troppi pochi comandi disponibili sul bridge. Nessuna impostazione modificata.", "Zu wenige verfügbare Befehle auf der Bridge. Es wurde nichts geändert.", "Za mało dostępnych poleceń mostka. Niczego nie zmieniono."),
    "lwt_trim": ("De regeling heeft het temperatuurverschil aangepast.", "La régulation a ajusté l’écart de température.", "La regolazione ha modificato lo scostamento di temperatura.", "Die Regelung hat die Temperaturverschiebung angepasst.", "Zmieniono przesunięcie temperatury."),
    "lwt_trim_target": ("De regeling heeft de watertemperatuur aangepast.", "La régulation a ajusté la température de l’eau.", "La regolazione ha modificato la temperatura dell’acqua.", "Die Regelung hat die Wassertemperatur angepasst.", "Zmieniono temperaturę wody."),
    "mild_weather_hold": ("Bij zacht weer beperkt de regeling de verwarming.", "Par temps doux, la régulation limite le chauffage.", "Con clima mite, la regolazione limita il riscaldamento.", "Bei mildem Wetter begrenzt die Regelung die Heizung.", "Przy łagodnej pogodzie ogrzewanie jest ograniczane."),
    "mild_weather_release": ("De regeling heeft de normale verwarming hersteld.", "La régulation a rétabli le chauffage normal.", "La regolazione ha ripristinato il riscaldamento normale.", "Die Regelung hat die normale Heizung wiederhergestellt.", "Przywrócono normalne ogrzewanie."),
    "mild_weather_room_too_warm": ("De kamer is warmer dan ingesteld. Er is niets aangepast.", "La pièce est plus chaude que la consigne. Aucun réglage modifié.", "La stanza è più calda della temperatura impostata. Nessuna impostazione modificata.", "Der Raum ist wärmer als eingestellt. Es wurde nichts geändert.", "W pomieszczeniu jest cieplej niż ustawiono. Niczego nie zmieniono."),
    "learning_automations_paused": ("De stooklijn leert nog. De gepauzeerde automatiseringen hervatten als het advies klaar is.", "La courbe est en cours d’apprentissage. Les automatisations reprendront quand le conseil sera prêt.", "La curva è in apprendimento. Le automazioni riprenderanno quando il consiglio sarà pronto.", "Die Heizkurve lernt noch. Die pausierten Automationen werden fortgesetzt, sobald die Empfehlung bereit ist.", "Krzywa grzewcza jest jeszcze wyuczana. Wstrzymane automatyzacje zostaną wznowione, gdy zalecenie będzie gotowe."),
    "advice_ready_automations_resumed": ("Het stooklijnadvies is klaar. De gekoppelde automatiseringen zijn hervat.", "Le conseil de courbe est prêt. Les automatisations associées ont repris.", "Il consiglio sulla curva è pronto. Le automazioni collegate sono riprese.", "Die Empfehlung zur Heizkurve ist bereit. Die verknüpften Automationen wurden fortgesetzt.", "Zalecenie krzywej grzewczej jest gotowe. Połączone automatyzacje wznowiono."),
    "curve_sync_refused": ("De stooklijn is niet gewijzigd. Controleer de instellingen van de synchronisatie.", "La courbe n’a pas changé. Vérifiez les réglages de synchronisation.", "La curva non è cambiata. Verificare le impostazioni di sincronizzazione.", "Die Heizkurve wurde nicht geändert. Prüfe die Einstellungen des Abgleichs.", "Krzywa grzewcza nie została zmieniona. Sprawdź ustawienia synchronizacji."),
    "proposed_heating_curve": ("Dit is een voorstel. Er is niets naar de bridge verzonden.", "C’est une proposition. Rien n’a été envoyé au pont.", "È una proposta. Nessun comando è stato inviato al bridge.", "Das ist ein Vorschlag. Es wurde nichts an die Bridge gesendet.", "To jest propozycja. Nic nie wysłano do mostka."),
    "heating_curve_unchanged": ("De stooklijn komt al overeen. De wachttijd verandert niet.", "La courbe correspond déjà. Le délai d’attente ne change pas.", "La curva coincide già. Il tempo di attesa non cambia.", "Die Heizkurve stimmt bereits. Die Wartezeit ändert sich nicht.", "Krzywa grzewcza jest już zgodna. Czas oczekiwania się nie zmienia."),
    "heating_curve_sent": ("Naar de bridge verzonden, niet door de warmtepomp bevestigd. Controleer de stooklijn op de unit.", "Envoyé au pont, non confirmé par la pompe à chaleur. Vérifiez la courbe sur l’unité.", "Inviato al bridge, non confermato dalla pompa di calore. Verificare la curva sull’unità.", "An die Bridge gesendet, von der Wärmepumpe nicht bestätigt. Prüfe die Heizkurve am Gerät.", "Wysłano do mostka, pompa ciepła nie potwierdziła. Sprawdź krzywą grzewczą w urządzeniu."),
}

_BLUEPRINTS = {
    key: name
    for name, keys in (
        ("Efficient Heating Timing", ("price_shift", "price_shift_ended", "cheap_hours_now")),
        ("Solar Boost", ("solar_boost", "spare_solar_now", "solar_boost_ended")),
        ("Smart Hot Water", ("hot_water_boost", "hot_water_boost_ended", "hot_water_reheat_moved", "good_moment_for_hot_water")),
        ("Water Temperature Comfort Trim", ("lwt_trim", "lwt_trim_target", "lwt_trim_paused", "lwt_trim_refused")),
        ("Mild-Weather Turnover Guard", ("mild_weather_hold", "mild_weather_release", "mild_weather_room_too_warm")),
        ("Learning Phase Guard", ("advice_ready_automations_resumed", "learning_automations_paused")),
        ("P1/P2 Curve Sync", ("curve_sync_refused", "proposed_heating_curve", "heating_curve_unchanged", "heating_curve_sent")),
    )
    for key in keys
}

_REASONS = {
    "comfort ceiling": ("Bovenste comfortgrens bereikt.", "Limite haute de confort atteinte.", "Raggiunto il limite superiore di comfort.", "Obere Komfortgrenze erreicht.", "Osiągnięto górną granicę komfortu."),
    "comfort floor": ("Onderste comfortgrens bereikt.", "Limite basse de confort atteinte.", "Raggiunto il limite inferiore di comfort.", "Untere Komfortgrenze erreicht.", "Osiągnięto dolną granicę komfortu."),
    "demand limit": ("Vermogenslimiet bereikt.", "Limite de puissance atteinte.", "Limite di potenza raggiunto.", "Leistungsgrenze erreicht.", "Osiągnięto limit mocy."),
    "the grid delivers": ("De woning neemt stroom af van het net.", "Le logement soutire du réseau.", "L’abitazione preleva energia dalla rete.", "Das Haus bezieht Strom aus dem Netz.", "Dom pobiera prąd z sieci."),
    "solar boost": ("De zonneboost kreeg voorrang.", "Le boost solaire a été prioritaire.", "Il boost solare ha avuto la priorità.", "Der Solar-Boost hatte Vorrang.", "Pierwszeństwo miało doładowanie słoneczne."),
    "defrost": ("De warmtepomp is gaan ontdooien.", "La pompe à chaleur est entrée en dégivrage.", "La pompa di calore ha avviato lo sbrinamento.", "Die Wärmepumpe hat mit dem Abtauen begonnen.", "Pompa ciepła zaczęła odszranianie."),
    "window over": ("Het geplande tijdvak is voorbij of niet meer beschikbaar.", "Le créneau prévu est terminé ou indisponible.", "La fascia pianificata è terminata o non è più disponibile.", "Das geplante Zeitfenster ist vorbei oder nicht mehr verfügbar.", "Zaplanowane okno minęło lub nie jest już dostępne."),
}

_PROBLEMS = {
    "binding": ("Wijs vier verschillende, schrijfbare instellingen toe.", "Associez quatre réglages distincts et modifiables.", "Associare quattro impostazioni distinte e scrivibili.", "Weise vier verschiedene, beschreibbare Einstellungen zu.", "Przypisz cztery różne ustawienia z możliwością zapisu."),
    "unsupported": ("Deze warmtepomp accepteert deze instellingen mogelijk niet.", "Cette pompe à chaleur peut ignorer ces réglages.", "La pompa di calore potrebbe ignorare queste impostazioni.", "Die Wärmepumpe ignoriert diese Einstellungen möglicherweise.", "Pompa ciepła może ignorować te ustawienia."),
    "unavailable": ("Een van de instellingen is niet beschikbaar.", "Un des réglages n’est pas disponible.", "Una delle impostazioni non è disponibile.", "Eine der Einstellungen ist nicht verfügbar.", "Jedno z ustawień jest niedostępne."),
    "unknown_budget": ("Het aantal beschikbare bridge-opdrachten is onbekend.", "Le nombre de commandes disponibles est inconnu.", "Il numero di comandi disponibili è sconosciuto.", "Die Zahl der verfügbaren Befehle ist unbekannt.", "Liczba dostępnych poleceń jest nieznana."),
    "budget": ("Er zijn meer dan 50 bridge-opdrachten nodig.", "Plus de 50 commandes sur le pont sont nécessaires.", "Servono più di 50 comandi disponibili sul bridge.", "Mehr als 50 verfügbare Befehle auf der Bridge sind nötig.", "Potrzeba ponad 50 dostępnych poleceń mostka."),
    "wait": ("Wacht minstens 7 dagen tussen synchronisaties.", "Attendez au moins 7 jours entre deux synchronisations.", "Attendere almeno 7 giorni tra le sincronizzazioni.", "Warte mindestens 7 Tage zwischen zwei Abgleichen.", "Odczekaj co najmniej 7 dni między synchronizacjami."),
    "points": ("Controleer de volgorde van de koude en zachte punten.", "Vérifiez l’ordre des points froid et doux.", "Controllare l’ordine dei punti freddo e mite.", "Prüfe die Reihenfolge des kalten und des milden Punkts.", "Sprawdź kolejność punktu zimnego i łagodnego."),
}

# Labels and fixed units are kept together so a measured value never gains the wrong dimension.
_FIELDS = {
    "room": (_ROOM["room"], "°C"), "target": (_ROOM["target"], "°C"), "outdoor": (_ROOM["outdoor"], "°C"),
    "turnover": (("Verwarmingsgrens", "Seuil de chauffage", "Soglia di riscaldamento", "Heizgrenze", "Granica ogrzewania"), "°C"),
    "old_offset": (("Vorig verschil", "Écart précédent", "Scostamento precedente", "Vorherige Verschiebung", "Poprzednie przesunięcie"), "K"),
    "offset": (("Temperatuurverschil", "Écart de température", "Scostamento di temperatura", "Temperaturverschiebung", "Przesunięcie temperatury"), "K"),
    "water": (("Watertemperatuurdoel", "Consigne d’eau", "Obiettivo acqua", "Wassertemperaturziel", "Docelowa temperatura wody"), "°C"),
    "spare": (("Voorspeld zonne-overschot", "Surplus solaire prévu", "Surplus solare previsto", "Erwarteter Solarüberschuss", "Oczekiwana nadwyżka słoneczna"), "kWh"),
    "cop": (("Verwachte COP", "COP attendu", "COP previsto", "Erwarteter COP", "Oczekiwany COP"), ""),
    "restored": (("Herstelde waarde", "Valeur rétablie", "Valore ripristinato", "Wiederhergestellter Wert", "Przywrócona wartość"), ""),
    "writes": (("Beschikbare opdrachten", "Commandes disponibles", "Comandi disponibili", "Verfügbare Befehle", "Dostępne polecenia"), ""),
    "min_writes": (("Minimum", "Minimum", "Minimo", "Minimum", "Minimum"), ""),
    "count": (("Automatiseringen", "Automatisations", "Automazioni", "Automationen", "Automatyzacje"), ""),
    "days": (("Dagen sinds de laatste synchronisatie", "Jours depuis la dernière synchronisation", "Giorni dall’ultima sincronizzazione", "Tage seit dem letzten Abgleich", "Dni od ostatniej synchronizacji"), ""),
    "cold_out": (("Koud punt buiten", "Point froid extérieur", "Punto freddo esterno", "Kalter Punkt außen", "Punkt zimny na zewnątrz"), "°C"),
    "cold_water": (("Koud punt water", "Eau au point froid", "Acqua al punto freddo", "Wasser am kalten Punkt", "Woda w punkcie zimnym"), "°C"),
    "mild_out": (("Zacht punt buiten", "Point doux extérieur", "Punto mite esterno", "Milder Punkt außen", "Punkt łagodny na zewnątrz"), "°C"),
    "mild_water": (("Zacht punt water", "Eau au point doux", "Acqua al punto mite", "Wasser am milden Punkt", "Woda w punkcie łagodnym"), "°C"),
}
_STATES = {
    "on": ("aan", "activé", "attivo", "ein", "włączone"), "off": ("uit", "désactivé", "disattivato", "aus", "wyłączone"),
    "eco": ("zuinig", "éco", "eco", "Eco", "Eco"), "performance": ("extra vermogen", "performance", "prestazioni", "Leistung", "wydajność"),
}
_TIME = {
    "start": ("Begin", "Début", "Inizio", "Beginn", "Początek"),
    "end": ("Einde", "Fin", "Fine", "Ende", "Koniec"),
}
_CLOCK = re.compile(r"(?:[01]?[0-9]|2[0-3]):[0-5][0-9]\Z")
_NOTES = {
    "quiet_warning": ("Controleer of de warmtepomp de stille modus volgt.", "Vérifiez que la pompe à chaleur applique le mode silencieux.", "Verificare che la pompa di calore applichi la modalità silenziosa.", "Prüfe, ob die Wärmepumpe den Flüstermodus anwendet.", "Sprawdź, czy pompa ciepła stosuje tryb cichy."),
    "matching": ("De huidige stooklijn komt al overeen.", "La courbe actuelle correspond déjà.", "La curva attuale coincide già.", "Die aktuelle Heizkurve stimmt bereits.", "Obecna krzywa grzewcza jest już zgodna."),
    "offset_reset": ("Het verschil is teruggezet op 0 K.", "L’écart a été remis à 0 K.", "Lo scostamento è stato riportato a 0 K.", "Die Verschiebung wurde auf 0 K zurückgesetzt.", "Przesunięcie zresetowano do 0 K."),
}


def _number(raw: Any) -> bool:
    return isinstance(raw, (int, float)) and not isinstance(raw, bool) and math.isfinite(raw)


def _clock(raw: Any, zone: tzinfo) -> str:
    if isinstance(raw, str) and _CLOCK.fullmatch(raw):
        return raw
    # Guard the datetime range even when the service receives arbitrary data.
    if _number(raw) and 0 <= raw <= 4_102_444_799:
        return datetime.fromtimestamp(raw, tz=zone).strftime("%H:%M")
    return ""


def _detail_lines(
    fields: Mapping[str, Any], category: str, language: str, index: int, zone: tzinfo,
) -> list[str]:
    lines = [_DETAIL[category][index]]
    reason = fields.get("reason")
    if isinstance(reason, str):
        lines.append(f"{_ROOM['why'][index]}: {_REASONS.get(reason, _REASONS['window over'])[index]}")
    problem = fields.get("problem")
    if isinstance(problem, str) and problem in _PROBLEMS:
        lines.append(_PROBLEMS[problem][index])
    for key, (labels, unit) in _FIELDS.items():
        raw = fields.get(key)
        if _number(raw):
            if key == "restored":
                native_unit = fields.get("unit")
                unit = str(native_unit) if native_unit in ("°C", "°F", "K") else ""
            value = localize_number(f"{raw:g}", language)
            lines.append(f"{labels[index]}: {value}" + (f" {unit}" if unit else ""))
        elif key == "restored" and isinstance(raw, str) and raw in _STATES:
            lines.append(f"{labels[index]}: {_STATES[raw][index]}")
    for key, labels in _TIME.items():
        if value := _clock(fields.get(key), zone):
            lines.append(f"{labels[index]}: {value}")
    for key, notes in _NOTES.items():
        if fields.get(key) is True:
            lines.append(notes[index])
    return lines


def localized_notice(
    data: Mapping[str, Any], language: str, title: str, message: str, *, zone: tzinfo = timezone.utc,
) -> tuple[str, str]:
    """Only opt-in official payloads get translated; arbitrary custom prose is untouched."""
    category = data.get("category", "")
    if not data.get("localize_blueprint") or language not in _LOCALES or category not in _TITLES:
        return title, message
    index = _LOCALES.index(language)
    title = f"Daikin Cycle ML · {_TITLES[category][index]}"
    fields = data.get("notice_readings") or {}
    cause = fields.get("cause")
    if not isinstance(cause, str) or cause not in _CAUSES.get(category, ()):
        if fields and category in _DETAIL:
            owner = fields.get("owner")
            prefix = [_BLUEPRINTS[category]]
            if isinstance(owner, str) and owner and owner != data.get("automation"):
                prefix.append(f"{_ROOM['owner'][index]}: {owner}")
            return title, "\n".join([*prefix, *_detail_lines(fields, category, language, index, zone)])
        return title, message
    lines = [_ROOM["template"][index]]
    owner = fields.get("owner")
    if owner and owner != data.get("automation"):
        lines.append(f"{_ROOM['owner'][index]}: {owner}")
    lines.append(f"{_ROOM['why'][index]}: {_ROOM[cause][index]}")
    for key in ("room", "target", "outdoor"):
        raw = fields.get(key)
        if isinstance(raw, (int, float)) and not isinstance(raw, bool) and math.isfinite(raw):
            value = localize_number(f"{raw:.1f}", language)
            lines.append(f"{_ROOM[key][index]}: {value} °C")
    if category == "heating_paused":
        lines.append(_ROOM["savings"][index])
    return title, "\n".join(lines)


_PERSISTENT_WARNINGS = {
    "nl": {
        "trim_thermostat": ("Ruimtethermostaat bepaalt wanneer de verwarming draait", "De regeling kan het temperatuurverschil aanpassen, maar de ruimtethermostaat bepaalt wanneer de warmtepomp verwarmt. Daardoor is het effect kleiner. Gebruik zo nodig de blauwdruk Kamerverwarming starten/stoppen."),
        "trim_fixed_water": ("Temperatuuraanpassing niet mogelijk", "De warmtepomp gebruikt een vaste watertemperatuur. Voor een temperatuurverschil is een weersafhankelijke stooklijn nodig. Er is niets aangepast."),
        "learning_unverified": ("Automatisch hervatten niet bevestigd", "Het advies is klaar, maar de bewaking kan niet vaststellen welke automatiseringen ze pauzeerde. Er is niets ingeschakeld. Controleer de selectie en schakel alleen de gewenste automatiseringen in."),
    },
    "fr": {
        "trim_thermostat": ("Le thermostat d’ambiance décide quand chauffer", "La régulation peut ajuster l’écart d’eau, mais le thermostat d’ambiance décide quand la pompe à chaleur chauffe. L’effet est donc moindre. Utilisez si nécessaire le blueprint de marche/arrêt du chauffage."),
        "trim_fixed_water": ("Ajustement de température impossible", "La pompe à chaleur fonctionne à température d’eau fixe. Un écart nécessite une courbe liée à la météo. Aucun réglage modifié."),
        "learning_unverified": ("Reprise automatique non vérifiée", "Le conseil est prêt, mais le garde ne peut pas vérifier quelles automatisations il a mises en pause. Aucune n’a été activée. Vérifiez la sélection et activez seulement celles que vous voulez utiliser."),
    },
    "it": {
        "trim_thermostat": ("Il termostato ambiente decide quando riscaldare", "La regolazione può modificare lo scostamento dell’acqua, ma il termostato ambiente decide quando la pompa di calore scalda. L’effetto è quindi minore. Se necessario, usare il blueprint di avvio/arresto del riscaldamento."),
        "trim_fixed_water": ("Impossibile regolare la temperatura", "La pompa di calore usa una temperatura dell’acqua fissa. Uno scostamento richiede una curva climatica. Nessuna impostazione modificata."),
        "learning_unverified": ("Ripresa automatica non verificata", "Il consiglio è pronto, ma la protezione non può verificare quali automazioni ha sospeso. Non ne è stata attivata nessuna. Controllare la selezione e attivare solo quelle desiderate."),
    },
    "de": {
        "trim_thermostat": ("Der Raumthermostat entscheidet, wann geheizt wird", "Die Regelung kann die Wasserverschiebung ändern, aber der Raumthermostat entscheidet, wann die Wärmepumpe heizt. Die Wirkung ist daher geringer. Nutze bei Bedarf den Blueprint für Start/Stopp der Heizung."),
        "trim_fixed_water": ("Temperatur kann nicht geregelt werden", "Die Wärmepumpe nutzt eine feste Wassertemperatur. Eine Verschiebung erfordert eine Heizkurve. Keine Einstellung geändert."),
        "learning_unverified": ("Automatische Fortsetzung nicht geprüft", "Die Empfehlung ist bereit, aber der Schutz kann nicht prüfen, welche Automationen er ausgesetzt hat. Keine wurde aktiviert. Prüfe die Auswahl und aktiviere nur die gewünschten."),
    },
    "pl": {
        "trim_thermostat": ("O ogrzewaniu decyduje termostat pokojowy", "Sterowanie może zmieniać przesunięcie temperatury wody, ale to termostat pokojowy decyduje, kiedy pompa ciepła grzeje. Efekt jest więc mniejszy. W razie potrzeby użyj schematu startu i stopu ogrzewania."),
        "trim_fixed_water": ("Nie można dostosować temperatury", "Pompa ciepła pracuje ze stałą temperaturą wody. Przesunięcie wymaga krzywej pogodowej. Niczego nie zmieniono."),
        "learning_unverified": ("Nie potwierdzono automatycznego wznowienia", "Zalecenie jest gotowe, ale ochrona nie może ustalić, które automatyzacje wstrzymała. Żadnej nie włączono. Sprawdź wybór i włącz tylko potrzebne."),
    },
}


def persistent_warnings(language: str) -> dict[str, tuple[str, str]]:
    """Only override native persistent cards where the sensor supplies a locale."""
    return dict(_PERSISTENT_WARNINGS.get(language, {}))
