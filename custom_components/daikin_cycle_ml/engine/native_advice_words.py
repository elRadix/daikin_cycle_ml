"""What a DCM function proposes, in one sentence per proposal (#1617).

A notice about an advice, a question or a plan says what would change. The Planner
card has the same sentences: a test compares them. No Home Assistant import (engine rule).
"""
from __future__ import annotations

from collections.abc import Mapping
from typing import Any

PROPOSALS = (
    "room_warm", "room_cold", "trim_limit", "consider_stop", "consider_start", "turnover_risk", "quiet_window",
    "review_boost", "review_schedule_move", "review_solar", "price_preheat", "price_coast", "review_price_window",
    "different", "pause_dependents", "restore", "plan_preheat", "plan_coast", "plan_dhw_reheat", "plan_solar_boost",
)
LABELS = ("advice", "proposal", "first", "previous", "unchanged")
_WORDS = {
    "en": (
        "The room is warmer than you want: make the heating water 1 °C cooler.",
        "The room is colder than you want: make the heating water 1 °C warmer.",
        "Change nothing: the heating water is already at the limit you set.",
        "The room is warm enough: switch the heating off until it cools down.",
        "The room is getting too cold: switch the heating back on.",
        "It is mild outdoors and the room is warm: let the heating pause.",
        "Your quiet hours have started: let the heat pump run quietly or pause.",
        "This is a good moment for hot water: heat the tank up now.",
        "Move the hot-water run to a better time.",
        "There is spare solar power: use it to heat a little extra now.",
        "Electricity is cheap now: heat a little extra.",
        "Electricity is expensive now: let the heating run a little lower.",
        "Move part of the heating to the cheaper hours.",
        "The heating curve you set in DCM differs from the one in your heat pump: make them the same.",
        "DCM is still learning your heating curve: let the other functions pause until it is done.",
        "Put the original setting back.",
        "Heat a little extra in advance.",
        "Let the heating run a little lower.",
        "Heat the hot-water tank.",
        "Heat a little extra with spare solar power.",
        "Advice",
        "Proposal",
        "First given",
        "Previous advice",
        "Nothing was changed: this function only gives advice.",
    ),
    "pl": (
        "W pokoju jest cieplej, niż chcesz: obniż temperaturę wody grzewczej o 1 °C.",
        "W pokoju jest chłodniej, niż chcesz: podnieś temperaturę wody grzewczej o 1 °C.",
        "Niczego nie zmieniaj: woda grzewcza osiągnęła już ustawioną przez Ciebie granicę.",
        "W pokoju jest wystarczająco ciepło: wyłącz ogrzewanie, aż się ochłodzi.",
        "W pokoju robi się za zimno: włącz ponownie ogrzewanie.",
        "Na zewnątrz jest łagodnie, a w pokoju ciepło: wstrzymaj ogrzewanie.",
        "Zaczęły się godziny ciszy: niech pompa ciepła pracuje cicho lub zrobi przerwę.",
        "To dobry moment na ciepłą wodę: podgrzej teraz zasobnik.",
        "Przenieś podgrzewanie ciepłej wody na lepszą porę.",
        "Jest nadwyżka energii słonecznej: wykorzystaj ją teraz na dodatkowe ogrzewanie.",
        "Prąd jest teraz tani: ogrzej trochę więcej.",
        "Prąd jest teraz drogi: niech ogrzewanie pracuje trochę słabiej.",
        "Przenieś część ogrzewania na tańsze godziny.",
        "Krzywa grzewcza ustawiona w DCM różni się od krzywej w pompie ciepła: ujednolić je.",
        "DCM nadal uczy się krzywej grzewczej: wstrzymaj do tego czasu pozostałe funkcje.",
        "Przywróć pierwotne ustawienie.",
        "Ogrzej trochę na zapas.",
        "Niech ogrzewanie pracuje trochę słabiej.",
        "Podgrzej zasobnik ciepłej wody.",
        "Ogrzej trochę więcej, korzystając z nadwyżki słonecznej.",
        "Zalecenie",
        "Propozycja",
        "Podano po raz pierwszy",
        "Poprzednie zalecenie",
        "Niczego nie zmieniono: ta funkcja tylko doradza.",
    ),
    "nl": (
        "De kamer is warmer dan je wilt: maak het verwarmingswater 1 °C koeler.",
        "De kamer is kouder dan je wilt: maak het verwarmingswater 1 °C warmer.",
        "Niets aanpassen: het verwarmingswater zit al op de grens die je hebt ingesteld.",
        "De kamer is warm genoeg: zet de verwarming uit tot hij afkoelt.",
        "De kamer wordt te koud: zet de verwarming weer aan.",
        "Het is zacht buiten en de kamer is warm: laat de verwarming pauzeren.",
        "Je stille uren zijn begonnen: laat de warmtepomp stil draaien of pauzeren.",
        "Dit is een goed moment voor warm water: warm de boiler nu op.",
        "Verplaats de warmwaterbeurt naar een beter moment.",
        "Er is zonnestroom over: gebruik die nu om iets extra te verwarmen.",
        "Stroom is nu goedkoop: verwarm iets extra.",
        "Stroom is nu duur: laat de verwarming iets lager draaien.",
        "Verplaats een deel van het verwarmen naar de goedkopere uren.",
        "De stooklijn die je in DCM instelde verschilt van die in je warmtepomp: maak ze gelijk.",
        "DCM leert je stooklijn nog: laat de andere regelingen zolang pauzeren.",
        "Zet de oorspronkelijke instelling terug.",
        "Alvast iets extra verwarmen.",
        "De verwarming iets lager laten draaien.",
        "De boiler opwarmen.",
        "Iets extra verwarmen met zonnestroom die over is.",
        "Advies",
        "Voorstel",
        "Voor het eerst gegeven",
        "Vorig advies",
        "Er is niets gewijzigd: deze regeling geeft alleen advies.",
    ),
    "fr": (
        "La pièce est plus chaude que souhaité : baissez l’eau de chauffage de 1 °C.",
        "La pièce est plus froide que souhaité : augmentez l’eau de chauffage de 1 °C.",
        "Ne changez rien : l’eau de chauffage est déjà à la limite que vous avez fixée.",
        "La pièce est assez chaude : arrêtez le chauffage jusqu’à ce qu’elle refroidisse.",
        "La pièce devient trop froide : remettez le chauffage en marche.",
        "Il fait doux dehors et la pièce est chaude : mettez le chauffage en pause.",
        "Vos heures silencieuses ont commencé : laissez la pompe à chaleur tourner en silence ou faire une pause.",
        "C’est un bon moment pour l’eau chaude : chauffez le ballon maintenant.",
        "Déplacez la chauffe de l’eau chaude à un meilleur moment.",
        "Il y a un surplus solaire : utilisez-le maintenant pour chauffer un peu plus.",
        "L’électricité est bon marché maintenant : chauffez un peu plus.",
        "L’électricité est chère maintenant : baissez un peu le chauffage.",
        "Déplacez une partie du chauffage vers les heures moins chères.",
        "La courbe de chauffe réglée dans DCM diffère de celle de votre pompe à chaleur : rendez-les identiques.",
        "DCM apprend encore votre courbe de chauffe : mettez les autres fonctions en pause d’ici là.",
        "Rétablissez le réglage d’origine.",
        "Chauffer un peu plus à l’avance.",
        "Baisser un peu le chauffage.",
        "Chauffer le ballon d’eau chaude.",
        "Chauffer un peu plus avec le surplus solaire.",
        "Conseil",
        "Proposition",
        "Donné pour la première fois",
        "Conseil précédent",
        "Rien n’a été modifié : cette fonction donne seulement des conseils.",
    ),
    "it": (
        "La stanza è più calda di quanto vuoi: abbassa l’acqua di riscaldamento di 1 °C.",
        "La stanza è più fredda di quanto vuoi: alza l’acqua di riscaldamento di 1 °C.",
        "Non cambiare nulla: l’acqua di riscaldamento è già al limite che hai impostato.",
        "La stanza è abbastanza calda: spegni il riscaldamento finché non si raffredda.",
        "La stanza sta diventando troppo fredda: riaccendi il riscaldamento.",
        "Fuori è mite e la stanza è calda: metti in pausa il riscaldamento.",
        "Sono iniziate le ore silenziose: fai funzionare la pompa di calore in silenzio o mettila in pausa.",
        "È un buon momento per l’acqua calda: riscalda ora il serbatoio.",
        "Sposta il ciclo dell’acqua calda a un momento migliore.",
        "C’è energia solare in eccesso: usala ora per riscaldare un po’ di più.",
        "Ora l’elettricità costa poco: riscalda un po’ di più.",
        "Ora l’elettricità è cara: abbassa un po’ il riscaldamento.",
        "Sposta parte del riscaldamento nelle ore più economiche.",
        "La curva climatica impostata in DCM è diversa da quella della pompa di calore: rendile uguali.",
        "DCM sta ancora imparando la curva climatica: metti in pausa le altre funzioni fino ad allora.",
        "Ripristina l’impostazione originale.",
        "Riscaldare un po’ di più in anticipo.",
        "Abbassare un po’ il riscaldamento.",
        "Riscaldare il serbatoio dell’acqua calda.",
        "Riscaldare un po’ di più con l’energia solare in eccesso.",
        "Consiglio",
        "Proposta",
        "Dato per la prima volta",
        "Consiglio precedente",
        "Nulla è stato modificato: questa funzione dà solo consigli.",
    ),
    "de": (
        "Der Raum ist wärmer als gewünscht: Heizwasser 1 °C kühler stellen.",
        "Der Raum ist kälter als gewünscht: Heizwasser 1 °C wärmer stellen.",
        "Nichts ändern: Das Heizwasser ist schon an der von dir gesetzten Grenze.",
        "Der Raum ist warm genug: Heizung ausschalten, bis er abkühlt.",
        "Der Raum wird zu kalt: Heizung wieder einschalten.",
        "Draußen ist es mild und der Raum ist warm: Heizung pausieren lassen.",
        "Deine Ruhezeit hat begonnen: Wärmepumpe leise laufen oder pausieren lassen.",
        "Jetzt ist ein guter Moment für Warmwasser: Speicher jetzt aufheizen.",
        "Den Warmwasserlauf auf eine bessere Zeit verschieben.",
        "Es ist Solarstrom übrig: jetzt etwas mehr damit heizen.",
        "Strom ist jetzt günstig: etwas mehr heizen.",
        "Strom ist jetzt teuer: Heizung etwas niedriger laufen lassen.",
        "Einen Teil des Heizens in die günstigeren Stunden verschieben.",
        "Die in DCM eingestellte Heizkurve weicht von der deiner Wärmepumpe ab: gleiche sie an.",
        "DCM lernt deine Heizkurve noch: andere Funktionen so lange pausieren lassen.",
        "Die ursprüngliche Einstellung wiederherstellen.",
        "Im Voraus etwas mehr heizen.",
        "Heizung etwas niedriger laufen lassen.",
        "Den Warmwasserspeicher aufheizen.",
        "Etwas mehr heizen mit überschüssigem Solarstrom.",
        "Empfehlung",
        "Vorschlag",
        "Erstmals gegeben",
        "Vorherige Empfehlung",
        "Es wurde nichts geändert: Diese Funktion gibt nur Empfehlungen.",
    ),
}
WORDS = {lang: dict(zip((*PROPOSALS, *LABELS), copy, strict=True)) for lang, copy in _WORDS.items()}
# A question about a command says the same as the advice that leads to it.
_ASKED = {"heating_off": "consider_stop", "heating_on": "consider_start", "schedule_moved": "review_schedule_move"}
_FEATURE = {"smart_hot_water": "review_boost", "solar_boost": "review_solar", "p1p2_curve_sync": "different",
            "learning_phase_guard": "pause_dependents"}
_PRICE = "cheap_hours_preheat"


def _price(auto: Mapping[str, Any]) -> str:
    want = (auto.get("price_shift") or {}).get("want")
    return f"price_{want}" if want in ("preheat", "coast") else "review_price_window"


def advised(decision: str, trim: Mapping[str, Any], auto: Mapping[str, Any]) -> str:
    """The proposal of an advice. The trim cannot pass the water limits of its own settings."""
    if decision in ("room_warm", "room_cold"):
        water = auto.get("lw_setpoint_c")
        if type(water) in (int, float) and trim and not trim["min_lwt_c"] <= water + trim["step_k"] <= trim["max_lwt_c"]:
            return "trim_limit"
        return decision
    return _price(auto) if decision == "review_price_window" else decision


def asked(feature: str, action: str, auto: Mapping[str, Any], returning: bool) -> str:
    """The proposal of a question, from the command that waits for the answer."""
    if feature == "mild_weather_turnover_guard" and not returning:
        return "turnover_risk"
    if feature == "quiet_hours" and not returning:
        return "quiet_window"
    if action in _ASKED:
        return _ASKED[action]
    if returning:
        return "restore"
    return _price(auto) if feature == _PRICE else _FEATURE.get(feature, "")


def sentence(language: str, proposal: str | None) -> str | None:
    return WORDS.get(language, WORDS["en"]).get(proposal or "") if proposal in PROPOSALS else None
