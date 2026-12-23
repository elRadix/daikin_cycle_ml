"""What a DCM function did to the heat pump, in the words of the notification and of Home Assistant's logbook.

Codes only: no entity, no schedule and no account. No Home Assistant import (engine rule).
"""
from __future__ import annotations

ACTIONS = ("heating_off", "heating_on", "schedule_moved", "schedule_restored", "curve_restored",
           "setting_changed", "setting_restored", "switched_on", "switched_off")
CONTROLLERS = {"onecta": "Onecta", "p1p2": "P1/P2", "espaltherma": "ESPAltherma", "espaltherma_v2": "ESPAltherma"}
_WORDS = {
    "en": "Space heating switched off|Space heating switched back on|Hot-water schedule moved|"
          "Your own hot-water schedule restored|The unit's own hot-water curve restored|Setting changed|"
          "Original setting restored|Switched on|Switched off|Action|Through|Confirmed by|after {s} s",
    "pl": "Wyłączono ogrzewanie pomieszczeń|Ponownie włączono ogrzewanie pomieszczeń|Przesunięto harmonogram CWU|"
          "Przywrócono Twój harmonogram CWU|Przywrócono krzywą CWU urządzenia|Zmieniono ustawienie|"
          "Przywrócono pierwotne ustawienie|Włączono|Wyłączono|Działanie|Przez|Potwierdzone przez|po {s} s",
    "nl": "Verwarming uitgeschakeld|Verwarming weer ingeschakeld|Warmwaterschema verplaatst|"
          "Je eigen warmwaterschema teruggezet|De eigen warmwatercurve van het toestel teruggezet|Instelling gewijzigd|"
          "Oorspronkelijke instelling teruggezet|Ingeschakeld|Uitgeschakeld|Actie|Via|Bevestigd door|na {s} s",
    "fr": "Chauffage arrêté|Chauffage remis en marche|Programme d’eau chaude déplacé|"
          "Votre programme d’eau chaude rétabli|Courbe d’eau chaude de l’appareil rétablie|Réglage modifié|"
          "Réglage d’origine rétabli|Mis en marche|Arrêté|Action|Via|Confirmé par|après {s} s",
    "it": "Riscaldamento spento|Riscaldamento riacceso|Programma acqua calda spostato|"
          "Il tuo programma acqua calda ripristinato|Curva acqua calda dell’unità ripristinata|Impostazione modificata|"
          "Impostazione originale ripristinata|Acceso|Spento|Azione|Tramite|Confermato da|dopo {s} s",
    "de": "Heizung ausgeschaltet|Heizung wieder eingeschaltet|Warmwasser-Zeitplan verschoben|"
          "Eigener Warmwasser-Zeitplan wiederhergestellt|Eigene Warmwasserkurve des Geräts wiederhergestellt|"
          "Einstellung geändert|Ursprüngliche Einstellung wiederhergestellt|Eingeschaltet|Ausgeschaltet|"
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
