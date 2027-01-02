"""Opt-in Native Control and Planner notifications, separate from authority."""
from __future__ import annotations

import logging
import time
from dataclasses import dataclass, field, replace
from math import isfinite
from typing import TYPE_CHECKING, Any
from uuid import uuid4

from homeassistant.components import persistent_notification
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers import device_registry as dr
from homeassistant.helpers.storage import Store
from homeassistant.util import dt as dt_util

from . import native_action_log as action_log
from . import native_advice_notice, native_notification_link, native_pause
from .blueprint_support import _quiet_now
from .const import MODE_DHW
from .control_ledger import price_source
from .engine import native_action_facts as action_facts
from .engine.alert_texts import resolve_language
from .engine.dhw_comfort import FRESH_S
from .engine.native_notification_format import render_notification
from .native_notification_channels import (
    ChannelAction,
    ChannelNotice,
    MobileBinding,
    NotificationChannels,
    TelegramBinding,
)
from .native_notification_setup import Settings
from .native_provider import Blocked

if TYPE_CHECKING:
    from .native_runtime import NativeRuntime

_LOGGER = logging.getLogger(__name__)
FEATURES = {
    "preheat": "cheap_hours_preheat", "coast": "cheap_hours_preheat",
    "dhw_reheat": "smart_hot_water", "solar_boost": "solar_boost",
}
_ADVICE = frozenset({
    "consider_start", "consider_stop", "room_cold", "room_warm", "review_boost",
    "review_schedule_move", "turnover_risk", "quiet_window", "review_price_window",
    "review_solar", "different", "pause_dependents",
})
_RESULTS = {
    "sending": ("sent", "sent"),
    "returning": ("return_pending", "sent"),
    "waiting_readback": ("waiting_readback", "sent"),
    "confirmed": ("confirmed", "confirmed"),
    "readback_timeout": ("uncertain", "uncertain"),
    "manual_takeover": ("manual_takeover", "uncertain"),
    "recovery_required": ("return_failed", "uncertain"),
    "recovery": ("return_failed", "uncertain"),
    "stopped": ("stopped", "not_sent"),
    "release_pending": ("return_due", "not_sent"),
}
_WITHHELD = frozenset({
    "competing_owner", "conflicting_owner", "curve_budget", "existing_owner", "forecast_conflict",
    "handoff_unconfirmed", "hot_water_priority", "incomplete_evidence", "legacy_busy", "plan_changed",
    "profile_changed", "protected", "readiness_required", "return_reserve", "schedule", "solar_priority",
    "telemetry_stale", "unverified_prediction", "unsupported_operation", "write_reserve",
})
_FORMAT_STATUS = {
    "updated": "changed", "dismissed": "ignored", "scheduled": "planned",
    "rescheduled": "moved", "not_scheduled": "not_planned",
    "waiting_readback": "awaiting_confirmation", "not_executed": "blocked",
}
_BUTTONS = {
    "en": ("Approve", "Decline", "Open Home Assistant"),
    "pl": ("Zatwierdź", "Odrzuć", "Otwórz Home Assistant"),
    "nl": ("Goedkeuren", "Weigeren", "Open Home Assistant"),
    "fr": ("Approuver", "Refuser", "Ouvrir Home Assistant"),
    "it": ("Approva", "Rifiuta", "Apri Home Assistant"),
    "de": ("Genehmigen", "Ablehnen", "Home Assistant öffnen"),
}
_REPLY_COPY = {
    "en": ("Request expired. No command was sent.", "Already handled. No new command was sent.",
           "Proposal superseded. No command was sent.", "Answer not confirmed. Check Home Assistant before trying again."),
    "pl": ("Prośba wygasła. Nie wysłano polecenia.", "Już obsłużono. Nie wysłano nowego polecenia.",
           "Propozycję zastąpiono nową. Nie wysłano polecenia.", "Nie potwierdzono odpowiedzi. Sprawdź Home Assistant, zanim spróbujesz ponownie."),
    "nl": ("Aanvraag verlopen. Geen opdracht verstuurd.", "Al afgehandeld. Geen nieuwe opdracht verstuurd.",
           "Voorstel vervangen. Geen opdracht verstuurd.", "Antwoord niet bevestigd. Controleer Home Assistant vóór je opnieuw probeert."),
    "fr": ("Demande expirée. Aucune commande envoyée.", "Déjà traité. Aucune nouvelle commande envoyée.",
           "Proposition remplacée. Aucune commande envoyée.", "Réponse non confirmée. Vérifiez Home Assistant avant de réessayer."),
    "it": ("Richiesta scaduta. Nessun comando inviato.", "Già gestita. Nessun nuovo comando inviato.",
           "Proposta sostituita. Nessun comando inviato.", "Risposta non confermata. Controlla Home Assistant prima di riprovare."),
    "de": ("Anfrage abgelaufen. Kein Befehl gesendet.", "Bereits erledigt. Kein neuer Befehl gesendet.",
           "Vorschlag ersetzt. Kein Befehl gesendet.", "Antwort nicht bestätigt. Prüfe Home Assistant vor einem weiteren Versuch."),
}
_MAX_LOG = 120
_MAX_VIEW = 40
_MAX_PLAN = 20          # a plan that keeps moving must not push the real actions out
_GONE_S = 300
_BLIND_S = 900          # this long without a reading, nobody knows whether a run started
_AGE = 30 * 86400


async def async_send_notification(hass: HomeAssistant, target: str, message: str) -> bool:
    """Delivery-only targets acknowledge the service call, not message receipt."""
    service = target.removeprefix("notify.")
    try:
        if hass.states.get(target) is not None:
            await hass.services.async_call("notify", "send_message", {"message": message},
                                           target={"entity_id": target}, blocking=True)
        elif hass.services.has_service("notify", service):
            await hass.services.async_call("notify", service, {"message": message}, blocking=True)
        else:
            return False
    except (HomeAssistantError, OSError, ValueError):
        return False
    return True


def _reading(value: Any) -> float | bool | None:
    if type(value) is bool:
        return bool(value)
    if type(value) in (float, int) and isfinite(value):
        return float(value)
    return True if value == "on" else False if value == "off" else None


def _ts(value: Any) -> float | None:
    return float(value) if type(value) in (float, int) and isfinite(value) and 0 < value < 32_503_680_000 else None


@dataclass
class Entry:
    mode: str
    status: str
    ts: float
    feature: str | None = None
    reason: str | None = None
    command: str | None = None
    source: str | None = None
    stage: str | None = None
    start: float | None = None
    end: float | None = None
    prior_start: float | None = None
    deadline: float | None = None
    current: float | bool | None = None
    proposed: float | bool | None = None
    confirmed: float | bool | None = None
    unit: str | None = None
    action: str | None = None
    via: str | None = None
    by: str | None = None
    seconds: float | None = None
    facts: dict[str, Any] = field(default_factory=dict)      # measurements of this function
    proposal: str | None = None         # what an advice, a question or a plan would change (#1617)
    prior_proposal: str | None = None
    prior_at: float | None = None
    prior_value: str | None = None      # the time or temperature of the advice before this one
    channels: dict[str, str] = field(default_factory=dict)
    audit: str = field(default_factory=lambda: uuid4().hex)
    # Private delivery-time policy for ordinary observed advice/plans.
    policy_features: tuple[str, ...] = ()

    def public(self) -> dict[str, Any]:
        return {key: value for key, value in {
            "mode": self.mode, "status": self.status, "ts": self.ts, "feature": self.feature,
            "reason": self.reason, "command": self.command, "source": self.source,
            "stage": self.stage, "start": self.start, "end": self.end, "prior_start": self.prior_start,
            "deadline": self.deadline, "action": self.action, "via": self.via, "by": self.by,
            "seconds": self.seconds, "facts": self.facts or None, "proposal": self.proposal,
            "prior_proposal": self.prior_proposal, "prior_at": self.prior_at, "prior_value": self.prior_value,
            "channels": dict(self.channels),
        }.items() if value is not None}


def _plan_slots(day: dict[str, Any], now: float) -> dict[str, tuple[float, float]]:
    """One next slot per action type; never treat modeled proposals as execution."""
    generated = _ts(day.get("ts"))
    if generated is None or not 0 <= now - generated <= 1800:
        return {}
    result: dict[str, tuple[float, float]] = {}
    for action in day.get("actions") or ():
        kind = action.get("kind")
        start, end = _ts(action.get("start")), _ts(action.get("end"))
        if kind in FEATURES and start is not None and end is not None and start < end and end > now:
            result[kind] = min((start, end), result.get(kind, (start, end)))
    return result


def _fixed_price(day: dict[str, Any], coordinator: Any) -> bool:
    """The selected tariff wins over a possibly stale plan snapshot."""
    source = price_source(coordinator)
    return (source["kind"] == "fixed" and isfinite(source["number"])
            if source is not None else day.get("price_kind") == "fixed")


def _plan_notification_allowed(status: dict[str, Any], feature: str, fixed: bool) -> bool:
    """A plan is still logged; send only when the function has opted in.

    No rule here applies to actual commands, approval or recovery notices.
    """
    requested = (status.get("requested_modes") or {}).get(feature)
    effective = (status.get("function_modes") or {}).get(feature)
    active = ("advise", "ask", "act")
    return (requested != "off" and effective != "off"
            and (requested in active or effective in active)
            and not (fixed and feature == FEATURES["preheat"]))


class NotificationCenter:
    """Receipts never grant authority: only the current native runtime decides."""
    def __init__(self, runtime: NativeRuntime) -> None:
        self.runtime = runtime
        self.hass = runtime.hass
        self.entry = runtime.entry
        self.settings = Settings.read(runtime.entry.options)
        self.store = Store[dict[str, Any]](self.hass, 1, f"daikin_cycle_ml.native_notices.{self.entry.entry_id}")
        self.channels = NotificationChannels(self.hass, self.answer)
        self.log: list[dict[str, Any]] = []
        self.pending: dict[str, Entry] = {}
        self.outcomes: dict[str, str] = {}
        self.returning: set[str] = set()
        self.plan: dict[str, tuple[float, float]] = {}
        self.advice: dict[str, str] = {}
        self.init_done = self.closed = False
        self.saved: dict[str, Any] = {}
        self.used: dict[str, str] = {}
        self.stale_plan = False
        self.water: tuple[float, float] | None = None   # #2049: the run whose start has passed, until the heat pump answers
        self.water_idea: float | None = None        # a better hour that was only proposed: the usual run still stands
        self.water_seen: float | None = None
        self.water_blind = False
        self.missing: dict[str, float] = {}          # the first plan (its time) that lacks a planned window
        self.phase: str | None = None
        self.trim_state: tuple[str, str] | None = None
        self.hot_water_schedule: tuple[float, ...] = ()
        self.actions: dict[str, Any] = {}           # what each function sent, from the last scan
        self.auto: dict[str, Any] = {}              # room, weather and plans of the last scan
        self.running: dict[str, Entry] = {}         # one line per change, from sent to confirmed
        self.withheld: dict[str, str] = {}
        self.pauses = native_pause.Pauses()
        self._policy_status: dict[str, Any] = {}
        self._policy_day: dict[str, Any] = {}

    async def load(self) -> None:
        if self.init_done:
            return
        raw = await self.store.async_load() or {}
        self.log = [row for row in (raw.get("history") or ()) if isinstance(row, dict)
                    and (ts := _ts(row.get("ts"))) is not None and time.time() - _AGE <= ts <= time.time() + 60][-_MAX_LOG:]
        # A restart or a changed setting must not announce the same things again.
        seen = raw.get("seen") or {}
        self.outcomes, self.withheld, self.advice = (dict(seen.get(key) or {}) for key in ("outcomes", "withheld", "advice"))
        self.plan = {kind: (float(slot[0]), float(slot[1])) for kind, slot in (seen.get("plan") or {}).items()}
        self.water = (float(seen["water"][0]), float(seen["water"][1])) if seen.get("water") else None
        self.water_idea = _ts(seen.get("water_idea"))
        self.hot_water_schedule = tuple(seen.get("schedule") or ())
        self.pauses.load(seen.get("paused"), time.time())
        self.saved = self._seen()
        # An unread store must not be mistaken for an empty one: the next
        # recovery/scan retries restoration before evaluating controls.
        self.init_done = True

    def _seen(self) -> dict[str, Any]:
        return {"outcomes": self.outcomes, "withheld": dict(self.withheld), "advice": self.advice,
                "plan": {kind: list(slot) for kind, slot in self.plan.items()}, "water": list(self.water) if self.water else None,
                "water_idea": self.water_idea, "schedule": list(self.hot_water_schedule),
                "paused": dict(self.pauses.until)}

    def _save(self) -> None:
        self.store.async_delay_save(lambda: {"history": self.log, "seen": self._seen()}, 1)

    def view(self) -> list[dict[str, Any]]:
        return [{k: v for k, v in row.items() if k != "_audit"} for row in sorted(reversed(self.log), key=lambda row: -row["ts"])[:_MAX_VIEW]]

    def close(self) -> None:
        self.closed = True
        self.channels.close()
        self.pending.clear()

    def record(self, notice: Entry) -> None:
        saved = dict(notice.public(), _audit=notice.audit)
        for index, row in enumerate(self.log):
            if row.get("_audit") == notice.audit:
                if row["ts"] > notice.ts:
                    return          # answered while the request was still being delivered
                self.log[index] = saved
                break
        else:
            self.log = [row for row in self.log if row["ts"] >= notice.ts - _AGE][1-_MAX_LOG:]
            self.log.append(saved)
            old = [row.get("_audit") for row in self.log if row.get("mode") == "plan"][:-_MAX_PLAN]
            self.log = [row for row in self.log if row.get("_audit") not in old]
        self._save()

    def emit(self, notice: Entry, key: str = "", *, replace_card: bool = False) -> None:
        self.record(notice)
        if notice.action and notice.status in {"confirmed", "return_confirmed", "updated"}:
            action_log.to_logbook(self.hass, self.entry.entry_id,
                                  resolve_language(self.entry.options, self.hass.config.language), notice)
        if notice.action or notice.status in {"stopped", "return_pending", "uncertain", "return_failed", "manual_takeover"}:
            self.pauses.offer(notice, notice.ts)
        if not self.settings.enabled:
            return
        if notice.mode not in self.settings.modes and notice.status not in {"return_failed", "uncertain"}:
            return
        self.entry.async_create_background_task(self.hass, self.send(notice, key, replace_card), "DCM native notification")

    def connection(self, feature: str, action: str, via: str, now: float) -> None:
        """Another connection carries this function from now on. The heat pump itself was not changed."""
        self.emit(Entry("act", "updated", now, feature=feature, action=action, via=via, command="not_sent"))

    def answered(self, feature: str, *, declined: bool, returning: bool) -> None:
        """An answer given in Planner to a request that is not one of the function requests."""
        self.record(Entry("ask", "declined" if declined else "approved", time.time(), feature=feature,
                          stage="return" if returning else None, command="not_sent" if declined else None))

    def render(self, notice: Entry) -> tuple[str, str]:
        opts = self.entry.options
        identifier = ("daikin_cycle_ml", self.entry.entry_id)
        device = next((device for device in dr.async_entries_for_config_entry(dr.async_get(self.hass), self.entry.entry_id)
                       if identifier in device.identifiers), None)
        model = (device.model if device else None) or self.entry.title
        return render_notification(
            language=resolve_language(opts, self.hass.config.language), tz=dt_util.get_time_zone(self.hass.config.time_zone) or dt_util.UTC,
            category="advice" if notice.mode == "advise" else notice.mode,
            status=_FORMAT_STATUS.get(notice.status, notice.status),
            model=str(model or ""), observed_at=notice.ts, feature=notice.feature,
            reason=notice.reason, start=notice.start, end=notice.end, current=notice.current,
            proposed=notice.proposed, confirmed=notice.confirmed, unit=notice.unit,
            deadline=notice.deadline, prior_start=notice.prior_start,
            source={"proposal": "recommendation", "daikin": "equipment_schedule", "approved": "approved_action"}.get(notice.source or ""),
            emoji=opts.get("notify_emoji_enabled", True) is not False,
            command_sent=False if notice.command == "not_sent" else None,
            action=notice.action, via=notice.via, by=notice.by, seconds=notice.seconds, facts=notice.facts,
            proposal=notice.proposal, prior_proposal=notice.prior_proposal, prior_at=notice.prior_at,
            prior_value=notice.prior_value,
        )

    def _suppress_quiet(self, notice: Entry) -> bool:
        """Ordinary notices must be allowed both when created and handed off."""
        if notice.mode not in {"advise", "plan"}:
            return False
        options = dict(self.entry.options)
        zone = dt_util.get_time_zone(self.hass.config.time_zone)
        if not (_quiet_now(options, notice.ts, zone=zone)
                or _quiet_now(options, time.time(), zone=zone)):
            return False
        notice.channels["quiet_hours"] = "suppressed"
        self.record(notice)
        return True

    def _handoff_allowed(self, notice: Entry) -> bool:
        """Recheck ordinary advice after every asynchronous delivery boundary."""
        if self.closed or not self.runtime.current() or not self.settings.enabled:
            return False
        if self._suppress_quiet(notice):
            return False
        if notice.policy_features:
            # Runtime.refresh publishes status before it awaits notification
            # review; the current energy source wins over the old plan.
            status = getattr(self.runtime, "status", None)
            if not isinstance(status, dict):
                status = self._policy_status
            coordinator = getattr(self.runtime.tracker, "coordinator", None)
            day = getattr(coordinator, "day_plan", None)
            fixed = _fixed_price(day if isinstance(day, dict) else self._policy_day, coordinator)
            if any(_plan_notification_allowed(status, name, fixed) and (
                    notice.mode != "advise" or (status.get("requested_modes") or {}).get(name) == "advise")
                   for name in notice.policy_features):
                return True
            notice.channels["policy"] = "suppressed"
            self.record(notice)
            return False
        return True

    async def send(self, notice: Entry, key: str, replace_card: bool) -> None:
        if not self._handoff_allowed(notice):
            return
        settings = self.settings
        title, text = self.render(notice)
        path = await native_notification_link.link(self.hass, self.entry.entry_id, settings.path,
                                                   native_notification_link.tab(notice.mode, notice.status, notice.feature), notice.ts)
        if not self._handoff_allowed(notice):
            return
        lang = resolve_language(self.entry.options, self.hass.config.language)
        expired, handled, superseded, failed = _REPLY_COPY.get(lang, _REPLY_COPY["en"])
        labels = _BUTTONS.get(lang, _BUTTONS["en"])
        button = self.pauses.buttons.get(notice.feature or "")
        if button is not None and button.audit != notice.audit:
            button = None
        message = ChannelNotice(
            key=key or (f"{native_pause.KEY}{notice.feature}" if notice.action else f"{notice.mode}:{notice.feature or 'plan'}"),
            title=title, message=text, path=path, expires=button.expires if button else notice.deadline,
            eligible=button is not None or (notice.status == "pending" and self.pending.get(key) is notice),
            labels=(native_pause.label(lang, notice, button), labels[2]) if button else labels,
            expired=expired, handled=handled, superseded=superseded, failed=failed,
            audit=button.audit if button else None,
            allowed=(lambda: self._handoff_allowed(notice)) if notice.policy_features else None,
        )
        sender = self.channels.async_replace if replace_card else self.channels.async_send
        if settings.mobile:
            mobile = MobileBinding(settings.admin, settings.mobile_entry, settings.mobile)
            ok = await sender(mobile, message)
            if self.closed or not self.runtime.current():
                return
            if "policy" in notice.channels or "quiet_hours" in notice.channels:
                return
            notice.channels["mobile"] = "sent" if ok else "failed"
            if not ok and self.hass.services.has_service("notify", settings.mobile.removeprefix("notify.")):
                if not self._handoff_allowed(notice):
                    return
                try:
                    # An unverified app registration gets a local URI, never a remote approval token.
                    await self.hass.services.async_call(
                        "notify", settings.mobile.removeprefix("notify."),
                        {"title": title, "message": text, "data": {"url": path, "clickAction": path}},
                        blocking=True,
                    )
                except (HomeAssistantError, ValueError):
                    pass
                else:
                    ok = True
                if self.closed or not self.runtime.current():
                    return
            notice.channels["mobile"] = "sent" if ok else "failed"
        if settings.telegram_event and settings.telegram_chat is not None:
            if not self._handoff_allowed(notice):
                return
            telegram = TelegramBinding(settings.admin, settings.telegram_entry, settings.telegram_event,
                                       settings.telegram_chat, settings.telegram_chat)
            ok = await sender(telegram, message)
            if self.closed or not self.runtime.current():
                return
            if "policy" in notice.channels or "quiet_hours" in notice.channels:
                return
            notice.channels["telegram"] = "sent" if ok else "failed"
        if settings.notify.startswith("notify.") and settings.notify != settings.mobile:
            if not self._handoff_allowed(notice):
                return
            ok = await async_send_notification(self.hass, settings.notify, f"{title}\n{text}")
            if self.closed or not self.runtime.current():
                return
            notice.channels["notify"] = "sent" if ok else "failed"
        if not any(value == "sent" for value in notice.channels.values()):
            if not self._handoff_allowed(notice):
                return
            persistent_notification.async_create(self.hass, text, title=title,
                notification_id=f"dcm_native_notice_{self.entry.entry_id}_{notice.mode}_{notice.feature or 'all'}")
            notice.channels["home_assistant"] = "sent"
        self.record(notice)

    async def answer(self, action: ChannelAction) -> str:
        """Called only by a channel that verified an authorized identity."""
        now = time.time()
        rt = self.runtime
        if action.key.startswith(native_pause.KEY):
            return await self._answer_change(action, action.key.removeprefix(native_pause.KEY))
        async with rt.lock:
            pending = self.pending.get(action.key)
            if self.closed or not rt.current() or not self.settings.enabled or action.user_id != self.settings.admin:
                status, reason = "unauthorized", None
            elif pending is None:
                status = "already_handled" if action.key in self.used else "superseded"
                reason = self.used.get(action.key)
            elif pending.deadline is None or now >= pending.deadline:
                status, reason = "expired", None
            else:
                feature = pending.feature
                try:
                    if feature is None:
                        raise Blocked("no_current_proposal")
                    result = rt.live.notification_answer(feature, action.key, action.approve)
                except Blocked as error:
                    status, reason = "not_executed", str(error)
                else:
                    status, reason = result["status"], result.get("reason") or None
                    if status in {"approved", "declined"}:
                        rt.schedule()
            notice = replace(pending or Entry("ask", status, now), ts=now, status=status,
                             deadline=None, reason=reason, command=None if status == "approved" else "not_sent", channels={},
                             audit=pending.audit if pending is not None and status != "unauthorized" else uuid4().hex)
            if pending is not None and status != "unauthorized":
                self.pending.pop(action.key, None)
                self.used[action.key] = status
                self.used = dict(list(self.used.items())[-_MAX_LOG:])
                self.emit(notice, action.key, replace_card=True)
            elif not self.closed:
                self.record(notice)
        title, text = self.render(notice)
        # Telegram callback toasts are short: start with result and reason.
        reason_line = next((line for line in text.splitlines()
                            if line.startswith(("Reason:", "Reden:", "Raison:", "Motivo:", "Grund:"))), "")
        return f"{title}\n{reason_line}" if reason_line else title

    async def _answer_change(self, action: ChannelAction, feature: str) -> str:
        """#1613: undo an automatic change, or let its function continue."""
        rt = self.runtime
        async with rt.lock:
            now = time.time()
            if self.closed or not rt.current() or not self.settings.enabled or action.user_id != self.settings.admin:
                denied = Entry("act", "unauthorized", now, feature=feature, command="not_sent")
                if not self.closed:
                    self.record(denied)
                return self.render(denied)[0]
            button = self.pauses.buttons.get(feature)
            # The replacement key identifies a function, not an occurrence.
            # A delayed/replayed receipt must not consume a later undo or
            # resume offer, even before its new notification has been sent.
            answer = (self.pauses.press(feature, now)
                      if action.approve and button is not None and action.audit == button.audit else None)
            if answer is not None:
                self._answered(feature, now)
        until = dt_util.as_local(dt_util.utc_from_timestamp(self.pauses.until.get(feature, now)))
        return native_pause.reply(resolve_language(self.entry.options, self.hass.config.language), answer, until.strftime("%H:%M"))

    def resume(self, feature: str) -> None:
        """The same answer, given in Planner."""
        now = time.time()
        if feature in self.pauses.active(now):
            self.pauses.clear(feature)
            self._answered(feature, now)

    def pause(self, feature: str) -> None:
        """Asked in Planner: the function puts back what it stored and waits, as after "undo" in a message (#1828)."""
        now = time.time()
        if self.pauses.start(feature, now):
            self._answered(feature, now)

    def _answered(self, feature: str, now: float) -> None:
        until = self.pauses.until.get(feature)
        self.record(Entry("act", "resumed" if until is None else "paused", now, feature=feature, command="not_sent", end=until))
        self.saved = self._seen()
        self._save()
        self.runtime.schedule()

    def _trim_facts(self, trim: dict[str, Any]) -> dict[str, Any]:
        return action_facts.collect(action_facts.TRIM, "setting_changed", self.auto,
                                    before=trim.get("baseline"), after=trim.get("requested"))

    def observe(self, status: dict[str, Any], day: dict[str, Any], now: float) -> None:
        self._policy_status, self._policy_day = status, day
        coordinator = getattr(self.runtime.tracker, "coordinator", None)
        intents = {intent.ticket: intent for intent in self.runtime.live.notification_intents()}
        outcomes = {intent.ticket: intent for intent in self.runtime.live.notification_outcomes()}
        for key in tuple(self.pending):
            if key not in intents:
                old = self.pending.pop(key)
                outcome = outcomes.get(key)
                state = outcome.status if outcome is not None else "expired" if (old.deadline or 0) <= now else "superseded"
                # The command itself has its own line: this one says what became of the request.
                state = {"sending": "approved", "returning": "approved"}.get(state, state)
                self.emit(replace(old, ts=now, status=state, reason=outcome.reason if outcome else None,
                                  command=None if state == "approved" else "not_sent", deadline=None, channels={}), key, replace_card=True)
        for key, outcome in outcomes.items():
            previous = self.used.get(key)
            if previous == "approved" and outcome.status == "blocked":
                self.used[key] = "blocked"
                self.emit(Entry("ask", "not_executed", now, feature=outcome.feature, reason=outcome.reason,
                                command="not_sent", stage="return" if outcome.returning else None),
                          key, replace_card=True)
        for key, intent in intents.items():
            if key not in self.pending and key not in self.used and intent.expires > now:
                change = intent.change
                slot = None if intent.returning else min(
                    (v for kind, v in _plan_slots(day, now).items() if FEATURES[kind] == intent.feature), default=None)
                entity = self.hass.states.get(change.entity)
                unit = entity.attributes.get("unit_of_measurement") if entity is not None else None
                notice = Entry(
                    "ask", "pending", now, feature=intent.feature, command="not_sent",
                    stage="return" if intent.returning else None, deadline=intent.expires,
                    start=slot[0] if slot else None, end=slot[1] if slot else None,
                    current=_reading(change.after if intent.returning else change.before),
                    proposed=_reading(change.before if intent.returning else change.after),
                    unit=unit if isinstance(unit, str) else None,
                    **native_advice_notice.question(intent, self.auto, coordinator),
                )
                self.pending[key] = notice
                self.emit(notice, key)
        # Comfort Trim commissioning is a separate supervised path. Send a
        # link only: a notification must not select or enroll a controller.
        trim = status.get("commissioning") or {}
        trim_mode = trim.get("configured")
        trim_state = trim.get("state")
        phase = status.get("phase")
        if trim_mode in {"ask", "act"} and isinstance(trim_state, str):
            current_trim = (trim_mode, trim_state)
            if self.trim_state != current_trim:
                if trim_mode == "ask" and trim_state == "ready" and trim.get("ticket"):
                    self.emit(Entry("ask", "proposed", now, feature="damped_lwt_comfort_trim",
                                    command="not_sent", proposed=_reading(trim.get("requested")),
                                    current=_reading(trim.get("baseline")), unit=trim.get("unit"), facts=self._trim_facts(trim),
                                    proposal=native_advice_notice.trim_question(trim)))
                elif trim_state == "verified":
                    self.emit(Entry(trim_mode, "confirmed", now, feature="damped_lwt_comfort_trim", command="confirmed",
                                    facts=self._trim_facts(trim)))
                elif phase == "recovery_required":
                    self.emit(Entry(trim_mode, "return_failed", now, feature="damped_lwt_comfort_trim",
                                    reason="recovery_required", command="uncertain"))
            self.trim_state = current_trim
        if phase == "restored" and self.phase in {"held", "returning", "recovery_required"}:
            self.emit(Entry("act" if trim_mode != "ask" else "ask", "return_confirmed", now,
                            feature="damped_lwt_comfort_trim", stage="return", command="confirmed"))
        elif phase == "restored" and self.phase in {"active", "sending"}:
            self.emit(Entry("off", "stopped", now, feature="damped_lwt_comfort_trim", command="not_sent"))
        self.phase = phase
        results = status.get("functions") or {}
        self._water_off(status, getattr(coordinator, "dhw_usage", None) or {}, now)
        for feature, raw in results.items():
            if raw == native_pause.PAUSED and feature in self.returning:
                raw = "confirmed"           # an interrupted scan missed the answer: it only waits once all is back
            if raw == "returning":
                self.returning.add(feature)
            elif raw == "sending":
                self.returning.discard(feature)
            action = self.actions.get(feature)
            if (at := action_log.missed(raw, action, feature, self.log)) is not None:
                open_line = self.running.pop(feature, None)
                details = action_log.details(action)
                if open_line is None:       # around a restart: too late for a message
                    self.record(Entry("act", "confirmed", at, feature=feature, command="confirmed", **details))
                else:                       # an interrupted scan missed the answer
                    facts = open_line.facts or details.get("facts") or {}
                    self.emit(replace(open_line, status="confirmed", ts=at, command="confirmed", **{**details, "facts": facts},
                                      reason=action_facts.reason(feature, open_line.action, facts)))
            if raw == self.outcomes.get(feature):
                continue
            effective = (status.get("function_modes") or {}).get(feature)
            mode = effective if effective in {"ask", "act"} else (status.get("requested_modes") or {}).get(feature)
            if raw in _WITHHELD and mode in {"ask", "act"}:
                if self.withheld.get(feature) == raw:
                    continue                    # said before, and nothing happened since
                self.withheld[feature] = raw
                self.emit(Entry(mode, "blocked", now, feature=feature, reason=raw))
                continue
            if raw not in _RESULTS:
                continue
            self.withheld.pop(feature, None)
            if mode not in {"ask", "act"} and raw not in {"stopped", "readback_timeout", "recovery", "recovery_required"}:
                continue
            result, command = _RESULTS[raw]
            if raw == "confirmed" and feature in self.returning:
                result = "return_confirmed"
                self.returning.discard(feature)
            sent = self.running.get(feature)
            entry = replace(
                self.running.pop(feature) if feature in self.running else Entry("", "", now, feature=feature),
                mode="off" if raw == "stopped" else (mode if mode in {"ask", "act"} else "act"), status=result,
                ts=now, command=command, **{**action_log.details(action), **({"facts": sent.facts} if sent and sent.facts else {})})
            if result in {"return_pending", "return_confirmed"}:
                entry = replace(entry, facts=action_log.with_duration(entry, self.log, now))
            entry = replace(entry, reason=raw if command == "uncertain" else action_facts.reason(feature, entry.action, entry.facts))
            if command == "confirmed" and entry.action and entry.seconds is None and sent is not None:
                entry = replace(entry, seconds=now - sent.ts)       # the answer to a return leaves no record behind
            if command == "sent":
                # One change is one line and one message: the message follows with the heat pump's answer.
                if result == "return_pending":
                    self.pauses.ended(feature)
                self.running[feature] = entry
                self.record(entry)
            else:
                self.emit(entry)
        self.outcomes = dict(results)
        fixed = _fixed_price(day, coordinator)
        choices = (status.get("native_advice") or {}).get("decisions") or {}
        modes = status.get("requested_modes") or {}
        advice = dict(choices)
        for feature, choice in choices.items():
            if choice in _ADVICE and modes.get(feature) == "advise":
                what = native_advice_notice.details(feature, choice, status["native_advice"], self.auto, coordinator)
                advice[feature] = native_advice_notice.seen(choice, what)
                if self.advice.get(feature) == advice[feature]:
                    continue
                state, prior = native_advice_notice.history(self.log, feature, what)
                notice = Entry("advise", state, now, feature=feature, reason=choice, command="not_sent", **what, **prior)
                if (not _plan_notification_allowed(status, feature, fixed)
                        or native_advice_notice.told_today(self.log, feature, what, now)):
                    self.record(notice)         # for example after a hot-water run: the log says so, the phone stays quiet
                else:
                    notice.policy_features = (feature,)
                    self.emit(notice)
        self.advice = advice
        self._water_run(status, now, fixed)
        generated = _ts(day.get("ts"))
        if generated is None or not 0 <= now - generated <= 1800:
            if self.plan and not self.stale_plan:
                notice = Entry("plan", "deferred", now, reason="missing_inputs", command="not_sent")
                notice.policy_features = tuple(sorted({FEATURES[kind] for kind in self.plan if kind in FEATURES
                                     and _plan_notification_allowed(status, FEATURES[kind], fixed)}))
                if notice.policy_features:
                    self.emit(notice)
                else:
                    self.record(notice)
            self.stale_plan = True
            return
        self.stale_plan = False
        # A started hot-water run is followed on its own: the plan only holds what is still to come.
        ahead = [row for row in day.get("actions") or () if row.get("kind") != "dhw_reheat" or (_ts(row.get("start")) or 0) > now]
        slots = _plan_slots({**day, "actions": ahead}, now)
        if (water := slots.get("dhw_reheat")) is not None:
            self.water_idea = water[0] if any(row["kind"] == "dhw_reheat" and row.get("moved") is True
                                              and row["start"] == water[0] for row in ahead) else None
        for kind, (start, end) in slots.items():
            previous_slot = self.plan.get(kind)
            # Refreshes can move the start of an ongoing window by a minute.
            # Do not notify about that if its end is effectively unchanged.
            if previous_slot and abs(previous_slot[1] - end) < 300 and (
                    max(previous_slot[0], start) <= now or abs(previous_slot[0] - start) < 300):
                slots[kind] = previous_slot
                continue
            if previous_slot and (previous_slot[1] <= now or any(
                    row.get("kind") == kind and abs((_ts(row.get("start")) or 0) - previous_slot[0]) < 300 for row in ahead)):
                previous_slot = None        # that window is over, or still planned: this one is another
            notice = Entry("plan", "rescheduled" if previous_slot else "proposed", now, feature=FEATURES[kind],
                           start=start, end=end, prior_start=previous_slot[0] if previous_slot else None, source="proposal",
                           command="not_sent", **native_advice_notice.planned(kind, FEATURES[kind], self.auto, coordinator))
            self._plan_notice(notice, status, fixed)
        for kind, (start, end) in self.plan.items():
            if kind in slots:
                self.missing.pop(kind, None)
                continue
            if end > now and generated - self.missing.setdefault(kind, generated) < _GONE_S:
                # One plan made before all data is loaded cancels nothing, however long it stands: a later plan has to agree.
                slots[kind] = (start, end)
                continue
            self.missing.pop(kind, None)
            if end > now:
                self._plan_notice(Entry("plan", "cancelled", now, feature=FEATURES[kind], start=start, end=end,
                                        source="proposal", command="not_sent", proposal=f"plan_{kind}"), status, fixed)
        self.plan = slots

    def _water_off(self, status: dict[str, Any], water: dict[str, Any], now: float) -> None:
        """#2030: one message per switch-off. Not through the function result: a moved run that DCM still holds hides that."""
        name = "smart_hot_water"
        mode = (status.get("function_modes") or {}).get(name) or (status.get("requested_modes") or {}).get(name)
        if water.get("water_off") is False:
            self.withheld.pop("hot_water", None)
        elif water.get("water_off") is True and mode in {"ask", "act"} and "hot_water" not in self.withheld:
            self.withheld["hot_water"] = "dhw_off"
            self.emit(Entry(mode, "blocked", now, feature=name, reason="dhw_off"))

    def _water_run(self, status: dict[str, Any], now: float, fixed: bool) -> None:
        """#2049: what became of a planned run, from what the heat pump reports and not from the plan."""
        coordinator = self.runtime.tracker.coordinator
        snap = getattr(coordinator, "data", None)
        live = _ts(getattr(snap, "last_success_ts", None))
        fresh = live is not None and 0 <= now - live <= FRESH_S
        if self.water is None:
            slot = self.plan.get("dhw_reheat")
            if slot is None or slot[0] > now or slot[0] == self.water_idea:
                return
            self.water, self.water_seen, self.water_blind = self.plan.pop("dhw_reheat"), None, False
        start, end = self.water
        self.water_blind = self.water_blind or now - max(self.water_seen or 0.0, start) > _BLIND_S
        if fresh:
            self.water_seen = now
        running = fresh and now < end and getattr(snap, "mode", None) == MODE_DHW and getattr(snap, "state", None) == "running"
        if not running and now < end:
            return
        self.water = None
        line = Entry("plan", "started" if running else "unknown" if self.water_blind or self.water_seen is None else "not_started", now,
                     feature=FEATURES["dhw_reheat"], start=start, end=end,
                     facts=native_advice_notice.planned("dhw_reheat", FEATURES["dhw_reheat"], self.auto, coordinator)["facts"])
        if line.status == "not_started":
            off = (getattr(coordinator, "dhw_usage", None) or {}).get("water_off") is True
            self._plan_notice(replace(line, reason="dhw_off" if off else None), status, fixed)
        else:
            self.record(line)       # for the log: the phone stays quiet about what went as planned

    def _plan_notice(self, notice: Entry, status: dict[str, Any], fixed: bool) -> None:
        if notice.feature and _plan_notification_allowed(status, notice.feature, fixed):
            notice.policy_features = (notice.feature,)
            self.emit(notice)
        else:
            self.record(notice)

    def observe_schedule(self, day: dict[str, Any], now: float, status: dict[str, Any] | None = None) -> None:
        from .plan_builder import dhw_inputs

        if "plan" not in self.settings.modes:
            return
        coordinator = self.runtime.tracker.coordinator
        schedule = (getattr(coordinator, "dhw_usage", None) or {}).get("schedule") or {}
        as_of = _ts(schedule.get("ts"))
        source = schedule.get("current") or {}
        if as_of is None or not 0 <= now - as_of < 21600 or schedule.get("error"):
            return  # an outage is not evidence that Daikin changed its schedule
        if schedule.get("source") != "schedule" or source.get("enabled") is False:
            return
        starts = [_ts(day.get("start")), _ts((day.get("outlook") or {}).get("start"))]
        real = tuple(sorted({start for boundary in starts if boundary is not None
                             for start in dhw_inputs(coordinator, boundary)["native_reheats"] if start >= now}))
        if real != self.hot_water_schedule:
            for start in real:
                if start not in self.hot_water_schedule:
                    self._plan_notice(Entry("plan", "scheduled", now, feature="smart_hot_water", start=start,
                                            source="daikin"), status or {}, False)
            self.hot_water_schedule = real

    async def refresh(self, status: dict[str, Any], day: dict[str, Any]) -> None:
        if self.closed:
            return
        try:
            await self.load()
            if self.runtime.current():
                now = time.time()
                self.observe(status, day, now)
                self.observe_schedule(day, now, status)
                if self.saved != self._seen():
                    self.saved = self._seen()
                    self._save()
        except (ValueError, KeyError, TypeError, OSError, HomeAssistantError) as error:
            _LOGGER.warning("Native notification review skipped (%s)", type(error).__name__)
