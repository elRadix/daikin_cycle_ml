"""Period-report services (#508): get_report, export_reports, rebuild_reports,
reset_savings_baseline (#639).

The Reports card reads through ``get_report`` (a response-only service), so
the reports never sit in large state attributes (R401).
"""
from __future__ import annotations

import datetime as dt
from functools import partial
from typing import Any

import voluptuous as vol

from homeassistant.core import HomeAssistant, ServiceCall, SupportsResponse
from homeassistant.exceptions import HomeAssistantError

from .access import admin_if_user
from .const import DOMAIN
from .engine import period_reports as pr
from .engine import solar_share
from .storage import report_query as rq
from .storage.reports import report_zone
from .storage.report_query import HISTORY_DEFAULT

SERVICE_GET_REPORT = "get_report"
SERVICE_EXPORT_REPORTS = "export_reports"
SERVICE_REBUILD_REPORTS = "rebuild_reports"
SERVICE_RESET_SAVINGS = "reset_savings_baseline"
REPORT_SERVICES = (SERVICE_GET_REPORT, SERVICE_EXPORT_REPORTS, SERVICE_REBUILD_REPORTS, SERVICE_RESET_SAVINGS)

_MODES = [pr.ALL, *pr.MODES]
def _real_day(value: str) -> str:
    """#605: a calendar date ("2026-02-30" passed the pattern and made the
    range report raise ValueError instead of a validation error)."""
    try:
        dt.date.fromisoformat(value)
    except ValueError as err:
        raise vol.Invalid(f"not a date: {value}") from err
    return value


_DAY = vol.All(vol.Match(r"^\d{4}-\d{2}-\d{2}\Z"), _real_day)

SCHEMA_GET_REPORT = vol.Schema({
    vol.Optional("entry_id"): str,
    vol.Optional("period_type", default="month"): vol.In([*pr.PERIOD_TYPES, rq.RANGE]),
    # year, ISO week, month, season, or a day (#542: the Day period's key)
    vol.Optional("period"): vol.Match(r"^\d{4}(-W\d{2}|-\d{2}(-\d{2})?|/\d{2})?\Z"),
    vol.Optional("mode", default=pr.ALL): vol.In(_MODES),
    vol.Optional("compare", default="previous"): vol.In(["previous", "last_year", "none"]),
    vol.Optional("history", default=HISTORY_DEFAULT): vol.All(vol.Coerce(int), vol.Range(min=1, max=120)),
    vol.Optional("include_days", default=False): bool,
    # period_type "range": any dates, from start to end (both included)
    vol.Optional("start"): _DAY,
    vol.Optional("end"): _DAY,
})

SCHEMA_EXPORT_REPORTS = vol.Schema({
    vol.Optional("entry_id"): str,
    vol.Optional("table", default="periods"): vol.In(["periods", "days"]),
    vol.Optional("period_type"): vol.In(list(pr.PERIOD_TYPES)),
    vol.Optional("mode"): vol.In(_MODES),
    vol.Optional("first_day"): _DAY,
    vol.Optional("last_day"): _DAY,
    vol.Optional("format", default="json"): vol.In(["json", "csv"]),
})

SCHEMA_REBUILD_REPORTS = vol.Schema({
    vol.Optional("entry_id"): str,
    vol.Optional("full", default=False): bool,
})

SCHEMA_RESET_SAVINGS = vol.Schema({vol.Optional("entry_id"): str})


def _conn(coord: Any) -> Any:
    db = getattr(coord, "db", None)
    if db is None:
        raise HomeAssistantError(translation_domain=DOMAIN, translation_key="database_unavailable")
    return db._require()


def _coordinator(hass: HomeAssistant, call: ServiceCall) -> Any:
    from .services import _resolve_optional_coordinator  # pylint: disable=import-outside-toplevel
    return _resolve_optional_coordinator(hass, call.data.get("entry_id"))


def _live_solar(report: dict[str, Any], coord: Any, tz: dt.tzinfo | None) -> None:
    """Fill an open all-mode report from the same entry's verified hourly totals."""
    live = getattr(coord, "solar", None)
    if not live or not tz or not report["found"] or report["finalised"] or report["mode"] != pr.ALL:
        return
    if solar_share.complete(report["data"].get("solar") or {}):
        return
    kind = report["period_type"]
    block = live.get("today" if kind == "day" else kind)
    stamp = live.get("ts")
    if not block or not solar_share.complete(block) or not stamp:
        return
    now = dt.datetime.now(tz)
    today = now.date()
    start_month = pr.season_start_month(getattr(coord, "options", None))
    if (not -1 <= now.timestamp() - stamp <= 7200 or dt.datetime.fromtimestamp(stamp, tz).date() != today
            or pr.period_key(kind, today.isoformat(), start_month) != report["key"]):
        return
    first = pr.period_bounds(kind, report["key"], start_month)[0]
    if kind != "day" and block.get("days") != (today - dt.date.fromisoformat(first)).days + 1:
        return
    report["data"]["solar"] = block
    recent = {row["day"]: row for row in live.get("days", [])}
    for day in report.get("days", []):
        row = recent.get(day["day"])
        if row and row.get("hp_kwh") is not None and row.get("green_kwh") is not None and (
                not day["finalised"] or not solar_share.complete(day.get("solar") or {})):
            day["solar"] = {**row, "v": solar_share.SOLAR_VERSION}


async def _handle_get_report(hass: HomeAssistant, call: ServiceCall) -> dict[str, Any]:
    coord = _coordinator(hass, call)
    if call.data.get("period_type") == rq.RANGE:
        start, end = call.data.get("start"), call.data.get("end")
        if not start or not end:
            raise HomeAssistantError(translation_domain=DOMAIN, translation_key="report_range_needs_dates")
        return await rq.get_range_report(
            _conn(coord), start=start, end=end, mode=call.data.get("mode", pr.ALL),
            against=call.data.get("compare", "previous"), include_days=call.data.get("include_days", False),
            scheme=coord.degree_day_scheme, tz=report_zone(hass),
        )
    await coord.async_refresh_reports_today()
    report = await rq.get_report(
        _conn(coord), today=dt.datetime.now(report_zone(hass)).date().isoformat(),
        period_type=call.data.get("period_type", "month"),
        key=call.data.get("period"),
        mode=call.data.get("mode", pr.ALL),
        against=call.data.get("compare", "previous"),
        history=call.data.get("history", HISTORY_DEFAULT),
        include_days=call.data.get("include_days", False),
        scheme=coord.degree_day_scheme,
        season_start_month=pr.season_start_month(getattr(coord, "options", None)),
        tz=report_zone(hass),
    )
    _live_solar(report, coord, report_zone(hass))
    return report


async def _handle_export_reports(hass: HomeAssistant, call: ServiceCall) -> dict[str, Any]:
    coord = _coordinator(hass, call)
    return await rq.export(
        _conn(coord), table=call.data.get("table", "periods"),
        period_type=call.data.get("period_type"), mode=call.data.get("mode"),
        first_day=call.data.get("first_day"), last_day=call.data.get("last_day"),
        fmt=call.data.get("format", "json"),
    )


async def _handle_rebuild_reports(hass: HomeAssistant, call: ServiceCall) -> dict[str, Any]:
    coord = _coordinator(hass, call)
    _conn(coord)
    full = bool(call.data.get("full", False))
    stats = await coord.async_build_reports(full=full)
    if stats is None:
        raise HomeAssistantError(translation_domain=DOMAIN, translation_key="reports_build_failed")
    return {"full": full, **stats}


async def _handle_reset_savings(hass: HomeAssistant, call: ServiceCall) -> dict[str, Any]:
    """#639: freeze the savings baseline again from the days before today."""
    from .savings_tracker import async_refresh, meta  # pylint: disable=import-outside-toplevel
    coord = _coordinator(hass, call)
    _conn(coord)
    res = await async_refresh(hass, coord, reset=True)
    return {"baseline": meta(res.get("baseline")), "status": res.get("status")}


def async_register_report_services(hass: HomeAssistant) -> None:
    for name, handler, schema in (
        (SERVICE_GET_REPORT, _handle_get_report, SCHEMA_GET_REPORT),
        (SERVICE_EXPORT_REPORTS, _handle_export_reports, SCHEMA_EXPORT_REPORTS),
        (SERVICE_REBUILD_REPORTS, _handle_rebuild_reports, SCHEMA_REBUILD_REPORTS),
        (SERVICE_RESET_SAVINGS, _handle_reset_savings, SCHEMA_RESET_SAVINGS),
    ):
        hass.services.async_register(
            DOMAIN, name,
            partial(handler, hass) if name in (SERVICE_GET_REPORT, SERVICE_EXPORT_REPORTS)
            else partial(admin_if_user, hass, handler), schema=schema,
            supports_response=(SupportsResponse.ONLY if name in (SERVICE_GET_REPORT, SERVICE_EXPORT_REPORTS)
                               else SupportsResponse.OPTIONAL),
        )
