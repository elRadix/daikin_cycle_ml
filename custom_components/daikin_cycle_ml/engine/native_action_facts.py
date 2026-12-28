"""The measurements that belong to an action, per DCM function (#1584).

Room functions show the room, the weather and how long heating was off. Hot water
shows the tank, the new time and the expected use. Solar shows the spare energy.
Numbers and local times only. No Home Assistant import (engine rule).
"""
from __future__ import annotations

from collections.abc import Mapping
from math import isfinite
from typing import Any

HEAT_STOPS = ("room_temp_climate_start_stop", "mild_weather_turnover_guard", "quiet_hours")
HOT, SUN, PRICE = "smart_hot_water", "solar_boost", "cheap_hours_preheat"
TRIM = "damped_lwt_comfort_trim"
HOUSE = (*HEAT_STOPS, SUN, PRICE, TRIM)
SETTING = ("setting_changed", "setting_restored")

# key: (unit, decimals). "min" is written as hours and minutes, "" is text.
FACTS = {
    "room_c": ("°C", 1), "room_target_c": ("°C", 1), "comfort_low_c": ("°C", 1), "comfort_high_c": ("°C", 1),
    "outdoor_c": ("°C", 1), "flow_target_c": ("°C", 1), "flow_new_c": ("°C", 1),
    "off_min": ("min", 0), "ran_min": ("min", 0), "held_min": ("min", 0),
    "tank_c": ("°C", 1), "tank_target_c": ("°C", 0), "usual": ("", 0), "moved": ("", 0),
    "before_k": ("K", 1), "after_k": ("K", 1), "before_c": ("°C", 1), "after_c": ("°C", 1),
    "cop": ("", 1), "use_kwh": ("kWh", 1), "solar_kwh": ("kWh", 1), "saving_kwh": ("kWh", 1),
    "spare_kwh": ("kWh", 1), "battery_pct": ("%", 0), "window": ("", 0),
}
_WORDS = {
    "en": "Room|Wanted room temperature|Comfortable from|Comfortable up to|Outdoors|Flow temperature target|Proposed flow temperature|Heating was off for|Heating had run for|"
          "Change lasted|Hot water in the tank|Hot-water target|Your own time|New time|Offset before|Offset now|"
          "Value before|Value now|Expected COP|Expected electricity use|Of which own solar power|Electricity saved|"
          "Spare solar power expected|Home battery|Planned for",
    "pl": "Pokój|Zadana temperatura pokojowa|Komfort od|Komfort do|Na zewnątrz|Zadana temperatura zasilania|Proponowana temperatura zasilania|Ogrzewanie było wyłączone przez|Ogrzewanie działało przez|"
          "Czas trwania zmiany|Ciepła woda w zasobniku|Zadana temperatura CWU|Twoja pora|Nowa pora|Poprzednie przesunięcie|Obecne przesunięcie|"
          "Poprzednia wartość|Obecna wartość|Oczekiwany COP|Oczekiwane zużycie prądu|W tym własna energia słoneczna|Zaoszczędzony prąd|"
          "Oczekiwana nadwyżka słoneczna|Bateria domowa|Zaplanowano na",
    "nl": "Kamer|Gewenste kamertemperatuur|Comfortabel vanaf|Comfortabel tot|Buiten|Doel aanvoertemperatuur|Voorgestelde aanvoertemperatuur|Verwarming stond uit|Verwarming draaide al|"
          "Wijziging duurde|Water in de boiler|Doel warm water|Je eigen tijd|Nieuwe tijd|Correctie ervoor|Correctie nu|"
          "Waarde ervoor|Waarde nu|Verwachte COP|Verwacht stroomverbruik|Waarvan eigen zonnestroom|Bespaarde stroom|"
          "Verwacht zonne-overschot|Thuisbatterij|Gepland voor",
    "fr": "Pièce|Température ambiante souhaitée|Confort à partir de|Confort jusqu’à|Extérieur|Consigne de départ|Température de départ proposée|Chauffage arrêté pendant|Chauffage en marche depuis|"
          "Durée du changement|Eau dans le ballon|Consigne d’eau chaude|Votre horaire|Nouvel horaire|Correction avant|Correction actuelle|"
          "Valeur avant|Valeur actuelle|COP attendu|Consommation électrique attendue|Dont solaire propre|Électricité économisée|"
          "Surplus solaire attendu|Batterie domestique|Prévu pour",
    "it": "Stanza|Temperatura ambiente desiderata|Comfort da|Comfort fino a|Esterno|Obiettivo di mandata|Temperatura di mandata proposta|Riscaldamento spento per|Riscaldamento attivo da|"
          "Durata della modifica|Acqua nel serbatoio|Obiettivo acqua calda|Il tuo orario|Nuovo orario|Correzione prima|Correzione ora|"
          "Valore prima|Valore ora|COP previsto|Consumo elettrico previsto|Di cui solare proprio|Elettricità risparmiata|"
          "Surplus solare previsto|Batteria domestica|Previsto per",
    "de": "Raum|Gewünschte Raumtemperatur|Komfort ab|Komfort bis|Außen|Vorlauf-Sollwert|Vorgeschlagene Vorlauftemperatur|Heizung war aus|Heizung lief seit|"
          "Dauer der Änderung|Wasser im Speicher|Warmwasser-Sollwert|Deine eigene Zeit|Neue Zeit|Korrektur vorher|Korrektur jetzt|"
          "Wert vorher|Wert jetzt|Erwartete COP|Erwarteter Stromverbrauch|Davon eigener Solarstrom|Gesparter Strom|"
          "Erwarteter Solarüberschuss|Hausbatterie|Geplant für",
}
LABELS = {lang: dict(zip(FACTS, copy.split("|"), strict=True)) for lang, copy in _WORDS.items()}


def _num(value: Any) -> float | None:
    return float(value) if type(value) in (int, float) and isfinite(value) else None


def collect(feature: str, action: str, auto: Mapping[str, Any], *, before: Any = None, after: Any = None,
            tank_c: Any = None, move: Mapping[str, Any] | None = None, window: str | None = None,
            held_min: float | None = None, trim: Mapping[str, Any] | None = None) -> dict[str, float | str]:
    """What was measured or expected when the command was sent. Unknown values are left out."""
    found: dict[str, Any] = {}
    returning = action in ("heating_on", "schedule_restored", "curve_restored", "setting_restored", "switched_off")
    if feature in HOUSE:
        found.update(room_c=auto.get("room_c"), room_target_c=auto.get("room_setpoint_c"), outdoor_c=auto.get("outdoor_c"))
    if feature in HEAT_STOPS and not returning:
        found["ran_min"] = auto.get("run_min") if auto.get("heating") is True else None
    if feature == TRIM:
        found["flow_target_c"] = auto.get("lw_setpoint_c")
        if trim:                                                             # #1617: what the advice compares
            water, target, band = _num(auto.get("lw_setpoint_c")), trim["target_c"], trim["band_k"]
            found.update(room_target_c=target, comfort_low_c=target - band, comfort_high_c=target + band)
            if water is not None and trim["min_lwt_c"] <= water + trim["step_k"] <= trim["max_lwt_c"]:
                found["flow_new_c"] = water + trim["step_k"]
    if returning and held_min is not None:
        found["off_min" if action == "heating_on" else "held_min"] = held_min
    if feature == HOT:
        found.update(tank_c=tank_c, outdoor_c=auto.get("outdoor_c"))
        if action == "schedule_moved" and move:
            found.update(usual=move.get("reheat"), moved=move.get("start"), cop=move.get("cop"), use_kwh=move.get("kwh"),
                         solar_kwh=move.get("solar_kwh"), saving_kwh=move.get("saving_kwh") if (move.get("saving_kwh") or 0) > 0 else None)
        if action == "setting_changed":
            found["tank_target_c"] = after
    elif action in SETTING:
        old, new = _num(before), _num(after)
        if old is not None and new is not None:
            unit = "k" if max(abs(old), abs(new)) <= 10 else "c"         # an offset, or a temperature
            found.update({f"before_{unit}": old, f"after_{unit}": new})
    if feature == SUN and not returning:
        boost = auto.get("solar_boost")
        if isinstance(boost, Mapping):
            slot = boost.get("boost")
            if isinstance(slot, Mapping):
                found.update(spare_kwh=slot.get("window_spare_kwh"), use_kwh=slot.get("boost_kwh"))
            found["battery_pct"] = boost.get("soc")
    if feature in (SUN, PRICE) and not returning:
        found["window"] = window
    return {key: round(number, 2) if (number := _num(found[key])) is not None else found[key]
            for key in FACTS if _num(found.get(key)) is not None or (not FACTS[key][0] and isinstance(found.get(key), str))}


def reason(feature: str, action: str | None, facts: Mapping[str, Any]) -> str | None:
    """Why a room function switched heating. Only when the numbers show it."""
    room, target = _num(facts.get("room_c")), _num(facts.get("room_target_c"))
    if feature not in HEAT_STOPS:
        return None
    above = None if room is None or target is None else room - target
    if action == "heating_off":
        return "room_warm" if above is not None and above > 0 else None
    if action != "heating_on":
        return None
    if above is not None and above < 0:
        return "room_cold"
    # #1620: a reading stayed away, so heating came back to be safe
    return "missing_inputs" if room is None or _num(facts.get("outdoor_c")) is None else None


def span(minutes: float) -> str:
    whole = round(minutes)
    return f"{whole // 60} h {whole % 60:02d} min" if whole >= 60 else f"{whole} min"


def lines(language: str, facts: Mapping[str, Any]) -> list[str]:
    labels = LABELS.get(language, LABELS["en"])
    out = []
    for key, (unit, decimals) in FACTS.items():
        value = facts.get(key)
        if value is None:
            continue
        if isinstance(value, str):
            text = value
        elif unit == "min":
            text = span(value)
        else:
            text = f"{value:+.{decimals}f}" if unit == "K" else f"{value:.{decimals}f}"
            text = (text if language == "en" else text.replace(".", ",")) + (f" {unit}" if unit else "")
        out.append(f"{labels[key]}: {text}")
    return out
