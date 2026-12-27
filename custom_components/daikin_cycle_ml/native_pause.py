"""#1613: undo an automatic change from its notification, and let the function wait a while after that.

An answer never names an equipment value. It only marks the function as paused:
the function itself then puts back the original it stored, and sends nothing new
until the pause ends. A learning guard and Comfort Trim have their own controls.
"""
from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from math import isfinite
from typing import TYPE_CHECKING, Any

from .engine.native_action_words import CONNECTION
from .native_profiles import HOT, MILD, PRICE, ROOM, SCHEDULE, SUN

if TYPE_CHECKING:
    from .native_notification_center import Entry

HOUR_S = 3600.0
# One decision a day for hot water, so a shorter pause would move the same run again.
HOURS = {HOT: 12, ROOM: 4, MILD: 4, SCHEDULE: 4, SUN: 4, PRICE: 4}
PAUSED = "paused_by_you"
KEY = "change:"
_WORDS = {
    "en": ("Turn heating back on", "Keep my own time", "Undo", "Let DCM continue",
           "Your answer is saved. DCM puts the original setting back and waits until {time}.",
           "Your answer is saved. DCM may act again.", "This change is no longer in force. No command was sent."),
    "pl": ("Włącz ogrzewanie z powrotem", "Zostaw moją porę", "Cofnij", "Pozwól DCM działać dalej",
           "Odpowiedź zapisana. DCM przywraca pierwotne ustawienie i czeka do {time}.",
           "Odpowiedź zapisana. DCM może znów działać.", "Ta zmiana już nie obowiązuje. Nie wysłano polecenia."),
    "nl": ("Zet verwarming weer aan", "Houd mijn eigen tijd", "Maak ongedaan", "Laat DCM weer regelen",
           "Je antwoord is bewaard. DCM zet de oorspronkelijke instelling terug en wacht tot {time}.",
           "Je antwoord is bewaard. DCM mag weer regelen.", "Deze wijziging geldt niet meer. Geen opdracht verstuurd."),
    "fr": ("Remettre le chauffage", "Garder mon horaire", "Annuler", "Laisser DCM continuer",
           "Réponse enregistrée. DCM rétablit le réglage d’origine et attend jusqu’à {time}.",
           "Réponse enregistrée. DCM peut de nouveau agir.", "Ce changement n’est plus en vigueur. Aucune commande envoyée."),
    "it": ("Riaccendi il riscaldamento", "Mantieni il mio orario", "Annulla", "Lascia continuare DCM",
           "Risposta salvata. DCM ripristina l’impostazione originale e aspetta fino alle {time}.",
           "Risposta salvata. DCM può agire di nuovo.", "Questa modifica non è più attiva. Nessun comando inviato."),
    "de": ("Heizung wieder einschalten", "Meine Zeit behalten", "Rückgängig machen", "DCM weiter regeln lassen",
           "Antwort gespeichert. DCM stellt die ursprüngliche Einstellung wieder her und wartet bis {time}.",
           "Antwort gespeichert. DCM darf wieder regeln.", "Diese Änderung gilt nicht mehr. Kein Befehl gesendet."),
}


@dataclass(frozen=True)
class Button:
    resume: bool
    expires: float
    audit: str


class Pauses:
    def __init__(self) -> None:
        self.until: dict[str, float] = {}
        self.buttons: dict[str, Button] = {}

    def load(self, saved: Any, now: float) -> None:
        if isinstance(saved, Mapping):
            # A backward wall-clock adjustment can make a genuine saved pause
            # appear longer than its original duration. Never silently resume;
            # cap it at the configured maximum instead.
            self.until = {name: min(float(end), now + HOURS[name] * HOUR_S)
                          for name, end in saved.items() if name in HOURS and type(end) in (int, float)
                          and isfinite(end) and now < end}

    def active(self, now: float) -> dict[str, float]:
        self.until = {name: end for name, end in self.until.items() if end > now}
        return dict(self.until)

    def offer(self, entry: Entry, now: float) -> None:
        """The one button under a message about an automatic change. A later message replaces it."""
        name = entry.feature or ""
        if entry.action in CONNECTION:
            return
        self.buttons.pop(name, None)
        if name not in HOURS or not entry.action or entry.mode not in ("act", "ask"):
            return
        paused = self.active(now).get(name)
        if entry.status == "confirmed" and paused is None:
            self.buttons[name] = Button(False, now + 24 * HOUR_S, entry.audit)
        elif entry.status == "return_confirmed" and paused is not None:
            self.buttons[name] = Button(True, paused, entry.audit)

    def ended(self, name: str) -> None:
        """The change went back in another way: its button may not pause anything any more."""
        if name in self.buttons and not self.buttons[name].resume:
            del self.buttons[name]

    def clear(self, name: str) -> None:
        self.until.pop(name, None)
        self.buttons.pop(name, None)

    def start(self, name: str, now: float) -> bool:
        """Pause without a message. False when this function has no pause or already waits."""
        if name not in HOURS or name in self.active(now):
            return False
        self.buttons.pop(name, None)
        self.until[name] = now + HOURS[name] * HOUR_S
        return True

    def press(self, name: str, now: float) -> bool | None:
        """True: undo and wait. False: continue. None: nothing to answer."""
        button = self.buttons.pop(name, None)
        if button is None or now >= button.expires:
            return None
        if button.resume:
            self.until.pop(name, None)
            return False
        self.until[name] = now + HOURS[name] * HOUR_S
        return True


def paused(runtime: Any, name: str, now: float) -> bool:
    center = getattr(runtime, "notifications", None)
    return center is not None and name in center.pauses.active(now)


def chosen(runtime: Any, name: str) -> None:
    """A new choice in Planner that was accepted ends the pause."""
    center = getattr(runtime, "notifications", None)
    if center is not None:
        center.pauses.clear(name)


def label(language: str, entry: Entry, button: Button) -> str:
    words = _WORDS.get(language, _WORDS["en"])
    if button.resume:
        return words[3]
    return words[0 if entry.action == "heating_off" else 1 if entry.action == "schedule_moved" else 2]


def reply(language: str, answer: bool | None, clock: str = "") -> str:
    words = _WORDS.get(language, _WORDS["en"])
    return words[6] if answer is None else words[4].format(time=clock) if answer else words[5]
