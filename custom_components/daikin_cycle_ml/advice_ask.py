"""#645 PR4: the "Apply?" question of Ask mode and the daily advice digest.

Ask: a blueprint in Ask mode reports its advice with ``ask: true``. One
actionable notification goes out per advice (mobile app actions *Apply*
and *Dismiss*; other targets get the text and a pointer to the card).
A tap on Apply, or the card's Apply button (``approve_advice``), marks the
advice approved and runs the automation at once: the blueprint then
applies exactly that step. Quiet hours hold the question back; the advice
stays in the Efficiency card.

Digest (opt-in option ``advice_digest_enabled``): once a day the open
advice and this week's score in one message, quiet hours respected.
"""
from __future__ import annotations

import logging
import re
import time
from collections.abc import Mapping
from typing import Any

from homeassistant.core import Event, HomeAssistant
from homeassistant.util import dt as dt_util

from .access import is_admin_or_system
from .const import DOMAIN
from .engine import advice as adv

_LOGGER = logging.getLogger(__name__)

EVENT_ACTION = "mobile_app_notification_action"
APPLY = "DCM_ADVICE_APPLY"
DISMISS = "DCM_ADVICE_DISMISS"
OPT_DIGEST = "advice_digest_enabled"
DIGEST_HOUR = 18          # local time; before the usual quiet hours

TEXTS: dict[str, dict[str, str]] = {
    "en": {"admin": "Not done: only a Home Assistant administrator can apply or dismiss this.",
           "automation": "Automation", "ask": "Daikin Cycle ML - apply this advice?", "apply": "Apply", "dismiss": "Dismiss",
           "why": "Why", "effect": "Effect", "when": "When",
           "card": "Apply or dismiss it in the Efficiency card (Control → Advice).",
           "digest": "Daikin Cycle ML - advice today", "none": "No open advice.",
           "score": "This week: {advice} advice, {followed} followed, {right} of {scored} right."},
    "pl": {"admin": "Nie wykonano: tylko administrator Home Assistant może to zastosować lub odrzucić.",
           "automation": "Automatyzacja", "ask": "Daikin Cycle ML - zastosować to zalecenie?", "apply": "Zastosuj", "dismiss": "Odrzuć",
           "why": "Dlaczego", "effect": "Efekt", "when": "Kiedy",
           "card": "Zastosuj lub odrzuć w karcie Sprawność (Sterowanie → Zalecenia).",
           "digest": "Daikin Cycle ML - dzisiejsze zalecenia", "none": "Brak otwartych zaleceń.",
           "score": "W tym tygodniu: zalecenia: {advice}, zastosowane: {followed}, trafne: {right} z {scored}."},
    "nl": {"admin": "Niet uitgevoerd: alleen een beheerder van Home Assistant kan dit toepassen of negeren.",
           "automation": "Automatisering", "ask": "Daikin Cycle ML - dit advies toepassen?", "apply": "Toepassen", "dismiss": "Negeren",
           "why": "Waarom", "effect": "Effect", "when": "Wanneer",
           "card": "Pas het toe of negeer het in de Efficiency-kaart (Control → Advice).",
           "digest": "Daikin Cycle ML - advies vandaag", "none": "Geen open advies.",
           "score": "Deze week: {advice} adviezen, {followed} gevolgd, {right} van {scored} juist."},
    "fr": {"admin": "Non effectué : seul un administrateur de Home Assistant peut l'appliquer ou l'ignorer.",
           "automation": "Automatisation", "ask": "Daikin Cycle ML - appliquer ce conseil ?", "apply": "Appliquer", "dismiss": "Ignorer",
           "why": "Pourquoi", "effect": "Effet", "when": "Quand",
           "card": "Appliquez-le ou ignorez-le dans la carte Efficiency (Control → Advice).",
           "digest": "Daikin Cycle ML - conseils du jour", "none": "Aucun conseil ouvert.",
           "score": "Cette semaine : {advice} conseils, {followed} suivis, {right} sur {scored} justes."},
    "it": {"admin": "Non eseguito: solo un amministratore di Home Assistant può applicarlo o ignorarlo.",
           "automation": "Automazione", "ask": "Daikin Cycle ML - applicare questo consiglio?", "apply": "Applica", "dismiss": "Ignora",
           "why": "Perché", "effect": "Effetto", "when": "Quando",
           "card": "Applicalo o ignoralo nella scheda Efficiency (Control → Advice).",
           "digest": "Daikin Cycle ML - consigli di oggi", "none": "Nessun consiglio aperto.",
           "score": "Questa settimana: {advice} consigli, {followed} seguiti, {right} su {scored} giusti."},
    "de": {"admin": "Nicht ausgeführt: Nur ein Administrator von Home Assistant kann das anwenden oder ignorieren.",
           "automation": "Automation", "ask": "Daikin Cycle ML - diese Empfehlung anwenden?", "apply": "Anwenden", "dismiss": "Ignorieren",
           "why": "Warum", "effect": "Wirkung", "when": "Wann",
           "card": "Wende sie in der Karte Efficiency an oder ignoriere sie (Control → Advice).",
           "digest": "Daikin Cycle ML - Empfehlungen von heute", "none": "Keine offene Empfehlung.",
           "score": "Diese Woche: {advice} Empfehlungen, {followed} befolgt, {right} von {scored} richtig."},
}


def texts(coord: Any) -> dict[str, str]:
    fn = getattr(coord, "_notify_language", None)
    lang = str(fn(getattr(coord, "options", None) or {})) if callable(fn) else "en"
    return TEXTS.get(lang[:2], TEXTS["en"])


def advice_lines(rec: Mapping[str, Any], t: Mapping[str, str], hass: HomeAssistant | None = None) -> list[str]:
    """One advice as message lines: what, when, why, effect."""
    entity = hass.states.get(str(rec.get("automation") or "")) if hass is not None else None
    who = (entity.attributes.get("friendly_name") or t["automation"]) if entity is not None else t["automation"]
    action = re.sub(r"\s*\((?:climate|number|switch)\.[a-z0-9_]+\)", "", str(rec.get("action") or ""))
    lines = [f"{who}: {action}"]
    for key, label in (("best_time", "when"), ("why", "why"), ("comfort", "effect")):
        if rec.get(key):
            lines.append(f"{t[label]}: {rec[key]}")
    return lines


def parse_action(action: Any) -> tuple[str, str] | None:
    """``DCM_ADVICE_APPLY|<advice id>`` -> ("apply", id)."""
    head, sep, advice_id = str(action or "").partition("|")
    kind = {APPLY: "apply", DISMISS: "dismiss"}.get(head)
    return (kind, advice_id) if kind and sep and advice_id else None


async def async_send(hass: HomeAssistant, coord: Any, title: str, lines: list[str],
                     actions: list[dict[str, str]] | None = None, tag: str = "") -> dict[str, Any]:
    """Send like ``daikin_cycle_ml.notify`` (quiet hours, persistent fallback),
    with mobile app actions when the target is a notify service."""
    from .blueprint_support import _quiet_now
    opts = dict(getattr(coord, "options", None) or {})
    if _quiet_now(opts, time.time()):
        return {"sent": False, "reason": "quiet_hours"}
    svc = str(opts.get("notify_service") or "")
    message = "\n".join(lines)
    sent = False
    if "." in svc:
        data = {"actions": actions, "tag": tag} if actions else None
        sent = bool(await coord._dispatch_notify(svc, message, context="advice", data=data, title=title))
    if not sent and bool(opts.get("persistent_enabled", True)) and hass.services.has_service(
            "persistent_notification", "create"):
        await hass.services.async_call("persistent_notification", "create", {
            "title": title, "message": message, "notification_id": f"{DOMAIN}_{tag or 'advice'}"},
            blocking=False)
        return {"sent": False, "persistent": True}
    return {"sent": sent, "reason": None if sent else "no_target"}


async def async_ask(hass: HomeAssistant, coord: Any, rec: Mapping[str, Any]) -> dict[str, Any]:
    """The "Apply?" question for one advice of a blueprint in Ask mode."""
    t = texts(coord)
    rid = str(rec["id"])
    actions = [{"action": f"{APPLY}|{rid}", "title": t["apply"]},
               {"action": f"{DISMISS}|{rid}", "title": t["dismiss"]}]
    return await async_send(hass, coord, t["ask"], [*advice_lines(rec, t, hass), t["card"]], actions,
                            tag="advice_" + rid.split(":", 1)[0].replace(".", "_"))


def digest_lines(state: Mapping[str, Any], now: float, t: Mapping[str, str], hass: HomeAssistant | None = None) -> list[str]:
    """The open advice and this week's score."""
    lines: list[str] = []
    for rec in adv.open_advice(state, now):
        if rec.get("action"):
            lines += ["", *advice_lines(rec, t, hass)]
    s = adv.score(state, now, 7)
    lines = [t["score"].format(**{k: s.get(k) or 0 for k in ("advice", "followed", "right", "scored")})] + (
        lines or ["", t["none"]])
    return lines


async def async_digest(hass: HomeAssistant, coord: Any, state: Mapping[str, Any]) -> dict[str, Any]:
    if not bool((getattr(coord, "options", None) or {}).get(OPT_DIGEST, False)):
        return {"sent": False, "reason": "off"}
    t = texts(coord)
    return await async_send(hass, coord, t["digest"], digest_lines(state, time.time(), t, hass), tag="advice_digest")


def digest_due(last_day: str | None) -> str | None:
    """The local day to send the digest for, once, in its hour; else None."""
    now = dt_util.now()
    day = now.date().isoformat()
    return day if now.hour == DIGEST_HOUR and day != last_day else None


async def on_action(tracker: Any, event: Event) -> None:
    """A tap on Apply / Dismiss in the mobile app: an administrator's, as in the card."""
    parsed = parse_action(event.data.get("action"))
    if parsed is None:
        return
    kind, advice_id = parsed
    rec = next((r for r in tracker.state.get("advice", ()) if r["id"] == advice_id and r["status"] in ("open", "approved")), None)
    if rec is not None and not await is_admin_or_system(tracker.hass, event.context):
        _LOGGER.warning("advice %s: %s needs an administrator", advice_id, kind)
        t = texts(tracker.coordinator)
        await async_send(tracker.hass, tracker.coordinator, t["ask"], [*advice_lines(rec, t, tracker.hass), t["admin"]],
                         tag="advice_admin")
        return
    rec = tracker.approve_advice(advice_id) if kind == "apply" else tracker.dismiss_advice(advice_id)
    if rec is None:
        _LOGGER.debug("advice %s is no longer open (%s)", advice_id, kind)
        return
    tracker.coordinator.async_update_listeners()
