"""Period-report services (#508): get_report, export_reports, rebuild_reports,
reset_savings_baseline (#639).

The Reports card reads through ``get_report`` (a response-only service), so
the reports never sit in large state attributes (R401).
"""
from __future__ import annotations

import datetime as dt
from functools import partial
from pathlib import Path
from typing import Any

import voluptuous as vol

from homeassistant.const import MAJOR_VERSION, MINOR_VERSION
from homeassistant.core import HomeAssistant, ServiceCall, SupportsResponse
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers.service import async_set_service_schema
from homeassistant.util.yaml import load_yaml_dict

from .access import admin_if_user
from .const import DOMAIN
from .control_ledger import _currency_aggregate
from .engine import period_reports as pr
from .engine import solar_share
from .price_cost_tracker import STATE_KEY as COST_KEY
from .price_cost_tracker import _published_period
from .storage import control_savings_store
from .storage import report_query as rq
from .storage import reports as rp
from .storage.report_query import HISTORY_DEFAULT
from .storage.reports import report_zone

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

def _validate_report_fields(data: dict[str, Any]) -> dict[str, Any]:
    """A named period and explicit date range are mutually exclusive."""
    if data["period_type"] == rq.RANGE:
        if "period" in data:
            raise vol.Invalid("A date range cannot include a named period")
        if "start" not in data or "end" not in data:
            raise vol.Invalid("A date range requires both start and end")
    elif "start" in data or "end" in data:
        raise vol.Invalid("Start/end require period_type range")
    return data


SCHEMA_GET_REPORT = vol.All(vol.Schema({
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
}), _validate_report_fields)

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


async def _fill_solar(conn: Any, report: dict[str, Any], coord: Any, tz: dt.tzinfo | None) -> None:
    """Total an all-mode report's solar again from its days. The last days are
    stored without solar until they are final: those come from the tracker."""
    if not report["found"] or report["mode"] != pr.ALL or solar_share.complete(report["data"].get("solar") or {}):
        return
    live = getattr(coord, "solar_pending", None) or {}
    now = dt.datetime.now(tz)
    stamp = live.get("ts")
    fresh = (live["days"] if tz and stamp and -1 <= now.timestamp() - stamp <= 7200
             and dt.datetime.fromtimestamp(stamp, tz).date() == now.date() else {})
    if not fresh and not report["data"].get("solar"):
        return
    rows = await rp.fetch_days(conn, report["first_day"], report["last_day"], pr.ALL)
    blocks: dict[str, Any] = {}
    for row in rows:
        day, block = row["day"], row["data"].get("solar")
        if not solar_share.complete(block or {}):
            block = fresh.get(day) or block
        if block:
            blocks[day] = block if block.get("v") == solar_share.SOLAR_VERSION else solar_share.unknown()
    if not blocks:
        return
    if report["period_type"] == "day":
        report["data"]["solar"] = blocks[report["first_day"]]
    else:
        report["data"]["solar"] = solar_share.aggregate(
            ({**block, "day": day} for day, block in blocks.items()),
            expected_days=max(len(rows), report["data"].get("n_days_recorded") or 0))
    for item in report.get("days", []):
        if item["day"] in blocks:
            item["solar"] = blocks[item["day"]]


async def _add_functions(conn: Any, report: dict[str, Any], coord: Any, currency: str) -> None:
    """The part of the saving that comes from the DCM functions, as the Planner adds it up (#1887)."""
    saving = report["data"].get("savings") if report["found"] and report["mode"] == pr.ALL else None
    if not saving:
        return
    first, last = report["first_day"], report["last_day"]
    await control_savings_store.migrate_v37(conn)      # a database without the table has no rows
    rows = await control_savings_store.fetch(conn, first, last)
    parts = [_currency_aggregate([r for r in rows if r["controller"] == name], currency)
             for name in sorted({r["controller"] for r in rows})]
    known = [p["kwh_delta"] for p in parts if p["kwh_delta"] is not None]
    if not known:
        return
    days = (await coord.db.async_get_model_state(COST_KEY) or {}).get("days") or {}
    paid = _published_period([v for d, v in days.items() if first <= d <= last], currency)
    price = paid["price_paid"]
    functions = {"kwh": round(sum(known), 2), "price_paid": price, "currency": currency}
    # Match the Planner: complete, same-currency amounts win per controller.
    # Otherwise estimate the whole controller's kWh at the period price,
    # never mistake a partly priced ledger for its full cost.
    complete = [p for p in parts if p["kwh_delta"] is not None
                and p["cost_delta"] is not None and p["cost_days"] == p["days_judged"]]
    if complete:
        costs = [p["cost_delta"] if p in complete else p["kwh_delta"] * price if price is not None else None
                 for p in parts if p["kwh_delta"] is not None]
        functions["cost_delta"] = sum(costs) if all(v is not None for v in costs) else None
    saving["functions"] = functions


async def _handle_get_report(hass: HomeAssistant, call: ServiceCall) -> dict[str, Any]:
    coord = _coordinator(hass, call)
    if call.data.get("period_type") == rq.RANGE:
        start, end = call.data.get("start"), call.data.get("end")
        if not start or not end:
            raise HomeAssistantError(translation_domain=DOMAIN, translation_key="report_range_needs_dates")
        tz = report_zone(hass)
        today = dt.datetime.now(tz).date().isoformat()
        if min(start, end) <= today <= max(start, end):
            await coord.async_refresh_reports_today()
        report = await rq.get_range_report(
            _conn(coord), start=start, end=end, mode=call.data.get("mode", pr.ALL),
            against=call.data.get("compare", "previous"), include_days=call.data.get("include_days", False),
            scheme=coord.degree_day_scheme, tz=tz, today=today,
        )
        await _fill_solar(_conn(coord), report, coord, tz)
        await _add_functions(_conn(coord), report, coord, hass.config.currency)
        return report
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
    await _fill_solar(_conn(coord), report, coord, report_zone(hass))
    await _add_functions(_conn(coord), report, coord, hass.config.currency)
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


async def async_register_conditional_report_description(hass: HomeAssistant) -> None:
    """Expose range fields only for range calls on HA 2027.1 and later.

    Keep older services.yaml/Hassfest fully compatible. HA's public dynamic
    schema API accepts the same fields as its normal static descriptions.
    Other service metadata and existing translations are unchanged.
    """
    if (MAJOR_VERSION, MINOR_VERSION) < (2027, 1):
        return
    descriptions = await hass.async_add_executor_job(
        load_yaml_dict, str(Path(__file__).with_name("services.yaml")),
    )
    description = descriptions[SERVICE_GET_REPORT]
    fields = description["fields"]
    for key in ("start", "end"):
        fields[key]["visible"] = {"field": "period_type", "value": rq.RANGE}
        fields[key]["required"] = True
    for key in ("period", "history"):
        fields[key]["visible"] = {"field": "period_type", "operator": "not_eq", "value": rq.RANGE}
    async_set_service_schema(hass, DOMAIN, SERVICE_GET_REPORT, description)
