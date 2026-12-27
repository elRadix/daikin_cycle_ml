"""What a DCM function did to the heat pump, in the words of the notification and of Home Assistant's logbook.

Codes only: no entity, no schedule and no account. No Home Assistant import (engine rule).
"""
from __future__ import annotations

ACTIONS = ("heating_off", "heating_on", "schedule_moved", "schedule_restored", "curve_restored",
           "setting_changed", "setting_restored", "switched_on", "switched_off", "reserve_on", "reserve_off")
CONNECTION = ("reserve_on", "reserve_off")      # another connection, not a change to the heat pump
CONTROLLERS = {"onecta": "Onecta", "p1p2": "P1/P2", "espaltherma": "ESPAltherma", "espaltherma_v2": "ESPAltherma"}
_WORDS = {
    "en": "Space heating switched off|Space heating switched back on|Hot-water schedule moved|"
          "Your own hot-water schedule restored|The unit's own hot-water curve restored|Setting changed|"
          "Original setting restored|Switched on|Switched off|"
          "P1/P2 took over: the first connection did not answer for 10 minutes|"
          "Back on the first connection: it answers again|"
          "Action|Through|Confirmed by|after {s} s",
    "pl": "Wyłączono ogrzewanie pomieszczeń|Ponownie włączono ogrzewanie pomieszczeń|Przesunięto harmonogram CWU|"
          "Przywrócono Twój harmonogram CWU|Przywrócono krzywą CWU urządzenia|Zmieniono ustawienie|"
          "Przywrócono pierwotne ustawienie|Włączono|Wyłączono|"
          "P1/P2 przejęło sterowanie: pierwsze połączenie nie odpowiadało przez 10 minut|"
          "Powrót do pierwszego połączenia: znów odpowiada|"
          "Działanie|Przez|Potwierdzone przez|po {s} s",
    "nl": "Verwarming uitgeschakeld|Verwarming weer ingeschakeld|Warmwaterschema verplaatst|"
          "Je eigen warmwaterschema teruggezet|De eigen warmwatercurve van het toestel teruggezet|Instelling gewijzigd|"
          "Oorspronkelijke instelling teruggezet|Ingeschakeld|Uitgeschakeld|"
          "P1/P2 nam het over: de eerste verbinding antwoordde 10 minuten niet|"
          "Terug op de eerste verbinding: die antwoordt weer|"
          "Actie|Via|Bevestigd door|na {s} s",
    "fr": "Chauffage arrêté|Chauffage remis en marche|Programme d’eau chaude déplacé|"
          "Votre programme d’eau chaude rétabli|Courbe d’eau chaude de l’appareil rétablie|Réglage modifié|"
          "Réglage d’origine rétabli|Mis en marche|Arrêté|"
          "P1/P2 a pris le relais : la première connexion n’a pas répondu pendant 10 minutes|"
          "Retour à la première connexion : elle répond de nouveau|"
          "Action|Via|Confirmé par|après {s} s",
    "it": "Riscaldamento spento|Riscaldamento riacceso|Programma acqua calda spostato|"
          "Il tuo programma acqua calda ripristinato|Curva acqua calda dell’unità ripristinata|Impostazione modificata|"
          "Impostazione originale ripristinata|Acceso|Spento|"
          "P1/P2 è subentrato: la prima connessione non ha risposto per 10 minuti|"
          "Ritorno alla prima connessione: risponde di nuovo|"
          "Azione|Tramite|Confermato da|dopo {s} s",
    "de": "Heizung ausgeschaltet|Heizung wieder eingeschaltet|Warmwasser-Zeitplan verschoben|"
          "Eigener Warmwasser-Zeitplan wiederhergestellt|Eigene Warmwasserkurve des Geräts wiederhergestellt|"
          "Einstellung geändert|Ursprüngliche Einstellung wiederhergestellt|Eingeschaltet|Ausgeschaltet|"
          "P1/P2 hat übernommen: Die erste Verbindung hat 10 Minuten nicht geantwortet|"
          "Zurück auf der ersten Verbindung: Sie antwortet wieder|"
          "Aktion|Über|Bestätigt von|nach {s} s",
}
WORDS = {lang: dict(zip((*ACTIONS, "action", "via", "by", "after"), copy.split("|"), strict=True))
         for lang, copy in _WORDS.items()}


def lines(language: str, action: str | None, via: str | None, by: str | None, seconds: float | None) -> list[str]:
    """The action, the controller that carried it and who confirmed it. Unknown codes are left out."""
    words = WORDS.get(language, WORDS["en"])
    if action not in ACTIONS:
        return []
    out = [f"{words['action']}: {words[action]}"]
    if via in CONTROLLERS:
        out.append(f"{words['via']}: {CONTROLLERS[via]}")
    if by in CONTROLLERS:
        after = f" ({words['after'].format(s=round(seconds))})" if seconds is not None else ""
        out.append(f"{words['by']}: {CONTROLLERS[by]}{after}")
    return out
