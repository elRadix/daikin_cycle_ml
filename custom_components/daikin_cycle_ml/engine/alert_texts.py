"""Alert messages for end users (#463): level, texts, card pointers.

Every alert answers two questions for the user: do I need to do
something, and if not, where can I see what is going on. The texts live
per language in alert_texts_en / _nl / _fr / _it / _de / _pl (same keys, same
placeholders: tests/test_463_alert_messages.py); this module holds what
is shared: the level of each alert type, the native card it points to,
and the rendering helpers.

Pure module: no Home Assistant imports.
"""
from __future__ import annotations

import re
from collections.abc import Mapping
from typing import Any

from . import alert_texts_de, alert_texts_en, alert_texts_fr, alert_texts_it, alert_texts_nl, alert_texts_pl

LANGS = ("en", "nl", "fr", "it", "de", "pl")
TEXTS: dict[str, Any] = {"en": alert_texts_en, "nl": alert_texts_nl, "fr": alert_texts_fr, "it": alert_texts_it, "de": alert_texts_de, "pl": alert_texts_pl}

LEVEL_INFO = "info"     # no action needed
LEVEL_WATCH = "watch"   # keep an eye on it
LEVEL_ACT = "act"       # action needed
LEVEL_EMOJI = {LEVEL_INFO: "ℹ️", LEVEL_WATCH: "⚠️", LEVEL_ACT: "⛔"}

LEVEL: dict[str, str] = {
    "pendulum_hourly": LEVEL_WATCH,
    "pendulum_daily": LEVEL_WATCH,
    "short_run": LEVEL_INFO,
    "short_cycling_pattern": LEVEL_WATCH,
    "short_off": LEVEL_INFO,
    "ml_anomaly": LEVEL_INFO,
    "setpoint_osc": LEVEL_INFO,
    "cop_degradation": LEVEL_WATCH,
    "defrost_excessive": LEVEL_WATCH,
    "buh_excessive": LEVEL_WATCH,
    "source_stale": LEVEL_ACT,
    "cop_physically_impossible": LEVEL_WATCH,
    "missing_attributes": LEVEL_WATCH,
    "dhw_pendulum": LEVEL_WATCH,
    "high_cycle_rate": LEVEL_WATCH,
    "cop_vs_datasheet_low": LEVEL_INFO,
    "db_retention_warning": LEVEL_WATCH,
    "kmeans_retrain_stale": LEVEL_INFO,
    "energy_daily_anomaly": LEVEL_WATCH,
    "blueprint_manual_change": LEVEL_WATCH,
    "blueprint_hunting": LEVEL_WATCH,
}

# Where the user sees it: (card, tab, graph or None). Names per language
# in alert_texts_<lang>.CARDS / TABS / GRAPHS, equal to the card labels.
SEE: dict[str, tuple[tuple[str, str, str | None], ...]] = {
    "pendulum_hourly": (("eff", "live", "compressor"), ("daily", "cycles", None)),
    "pendulum_daily": (("daily", "cycles", None), ("eff", "live", "compressor")),
    "short_run": (("eff", "live", "compressor"),),
    "short_cycling_pattern": (("eff", "live", "compressor"), ("daily", "cycles", None)),
    "short_off": (("eff", "live", "compressor"),),
    "ml_anomaly": (("daily", "today", None), ("eff", "live", None)),
    "setpoint_osc": (("eff", "live", "water"),),
    "cop_degradation": (("eff", "eff", None),),
    "defrost_excessive": (("daily", "events", None), ("eff", "curve", "strip")),
    "buh_excessive": (("daily", "events", None), ("eff", "curve", "strip")),
    "source_stale": (),
    "cop_physically_impossible": (("eff", "curve", "balance"),),
    "missing_attributes": (),
    "dhw_pendulum": (("daily", "cycles", None),),
    "high_cycle_rate": (("eff", "live", "compressor"),),
    "cop_vs_datasheet_low": (("eff", "eff", None), ("eff", "curve", None)),
    "db_retention_warning": (),
    "kmeans_retrain_stale": (),
    "energy_daily_anomaly": (("eff", "today", None),),
    "blueprint_manual_change": (("eff", "control", None),),
    "blueprint_hunting": (("eff", "control", None),),
}

# Context values that are no help to a user as a fact line.
HIDDEN_FACTS = frozenset({
    "z_max", "top_dim", "severity_label", "z_score", "baseline_el_sigma",
    "multiplier", "consecutive_failures", "last_failure_reason", "last_ok_ts",
    "threshold", "threshold_min", "threshold_s", "threshold_pct",
    "threshold_ratio", "target_cph", "target_cpd", "samples", "source_sensor",
    "alert_retention_days", "cycle_retention_days",
})
MAX_FACTS = 4
# Facts shown first: what explains most alerts (weather, water, mode).
FACT_PRIORITY = ("outdoor", "lwt_actual", "lwt_setpoint", "lwt_target", "mode", "flow",
                 "indoor", "last_duration_min", "avg_duration_7d_min", "duration_7d_min")

_FIELD = re.compile(r"\{(\w+)\}")
_DECIMAL = re.compile(r"(?<=\d)\.(?=\d)")
_EMPTY = (None, "", "—", "None", "unknown", "unavailable")


def resolve_language(options: Mapping[str, Any] | None, ha_language: str | None) -> str:
    """Notification language: English unless the user chose one; "auto"
    follows the Home Assistant language (en / nl / fr / it, else English)."""
    chosen = str((options or {}).get("notification_language") or "en").lower()
    if chosen in LANGS:
        return chosen
    ha = str(ha_language or "").lower()[:2]
    return ha if ha in LANGS else "en"


def fact_rank(template: str) -> int:
    """Sort key of a fact row: FACT_PRIORITY order, the rest after it."""
    names = _FIELD.findall(template)
    ranks = [FACT_PRIORITY.index(n) for n in names if n in FACT_PRIORITY]
    return min(ranks) if ranks else len(FACT_PRIORITY)


def fields(template: str) -> set[str]:
    """Placeholder names of a template."""
    return set(_FIELD.findall(template))


def localize_number(text: str, language: str) -> str:
    """Decimal comma for Dutch, French, Italian, German and Polish (8.2 -> 8,2)."""
    return _DECIMAL.sub(",", text) if language in ("nl", "fr", "it", "de", "pl") else text


def fill(template: str, ctx: Mapping[str, Any], language: str) -> str | None:
    """Template with the context values, or None when a value is missing."""
    values: dict[str, str] = {}
    for name in fields(template):
        val = ctx.get(name)
        if val in _EMPTY:
            return None
        values[name] = localize_number(str(val), language)
    return template.format(**values)


def see_line(alert_type: str, language: str) -> str | None:
    """'See: Efficiency card -> Live -> Compressor' in the user's language."""
    mod = TEXTS[language]
    parts = []
    for card, tab, graph in SEE.get(alert_type, ()):
        names = [mod.CARDS[card], mod.TABS[card][tab]]
        if graph:
            names.append(mod.GRAPHS[graph])
        parts.append(" → ".join(names))
    if not parts:
        return None
    line: str = mod.WORDS["see"] + " " + mod.WORDS["or"].join(parts)
    return line


def message_parts(alert_type: str, ctx: Mapping[str, Any], language: str) -> dict[str, Any]:
    """Title, level, what happened, what to do, see-line and the fields used."""
    lang = language if language in TEXTS else "en"
    mod = TEXTS[lang]
    text = mod.ALERTS.get(alert_type)
    if alert_type == "source_stale":
        if ctx.get("source_type") == "p1p2":
            text = mod.P1P2_SOURCE_STALE
        elif ctx.get("source_type") == "espaltherma_unavailable":
            text = {key: value.replace("P1/P2", "ESPAltherma") for key, value in mod.P1P2_SOURCE_STALE.items()}
    if text is None:
        return {"title": alert_type, "level": LEVEL_INFO, "level_text": mod.LEVELS[LEVEL_INFO],
                "what": "", "todo": "", "see": None, "used": set()}
    what = fill(text["what"], ctx, lang) or text["what_plain"]
    todo = text["todo"]
    tv = ctx.get("tuned_values")
    if "todo_tuned" in text and isinstance(tv, Mapping) and tv:
        # #625: the wider settings the hunting blueprint gets now
        names = getattr(mod, "TUNED_NAMES", {})
        parts = [f"{names[k][0]} {v} {names[k][1]}" for k, v in tv.items() if k in names and v is not None]
        if parts:
            todo = text["todo_tuned"].format(tuned=localize_number(", ".join(parts), lang))
    used = fields(text["what"]) if what != text["what_plain"] else set()
    if alert_type == "setpoint_osc" and (detail := fill(text["what_threshold"], ctx, lang)):
        what += " " + detail
        used.update(fields(text["what_threshold"]))
    if alert_type == "defrost_excessive":
        # Old contexts don't record a trigger. Show the facts, not a guessed cause.
        reasons = []
        if ctx.get("count_limit_exceeded") is True:
            reasons.append(text["what_count"])
        if ctx.get("warm_days") is not None:
            reasons.append(text["what_warm"])
        for template in reasons:
            if detail := fill(template, ctx, lang):
                what += " " + detail
                used.update(fields(template))
    return {
        "title": text["title"],
        "level": LEVEL.get(alert_type, LEVEL_INFO),
        "level_text": mod.LEVELS[LEVEL.get(alert_type, LEVEL_INFO)],
        "what": what,
        "todo": todo,
        "see": see_line(alert_type, lang),
        "used": used,
    }
