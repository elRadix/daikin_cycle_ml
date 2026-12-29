"""Period-report services (#508): get_report, export_reports, rebuild_reports,
reset_savings_baseline (#639).

The Reports card reads through ``get_report`` (a response-only service), so
the reports never sit in large state attributes (R401).
"""
from __future__ import annotations

import datetime as dt
import json
import sqlite3
from asyncio import sleep as _report_retry_sleep
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from functools import partial
from pathlib import Path
from typing import Any

import aiosqlite
import voluptuous as vol

from homeassistant.const import MAJOR_VERSION, MINOR_VERSION
from homeassistant.core import HomeAssistant, ServiceCall, SupportsResponse
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers.service import async_set_service_schema
from homeassistant.util.yaml import load_yaml_dict

from .access import admin_if_user
from .const import DOMAIN
from .control_ledger import comparison_functions
from .engine import period_reports as pr
from .engine import solar_share
from .price_cost_tracker import STATE_KEY as COST_KEY
from .storage import control_savings_store
from .storage import report_query as rq
from .storage import reports as rp
from .storage.report_builder import REPORTS_STATE_KEY
from .storage.report_query import HISTORY_DEFAULT
from .storage.reports import report_zone
from .storage.safe_connection import is_busy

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


async def _stored_model(conn: Any, key: str) -> dict[str, Any]:
    """Use the report's own read snapshot, not a second connection."""
    async with conn.execute("SELECT value_json FROM model_state WHERE key=?", (key,)) as cur:
        row = await cur.fetchone()
    try:
        val = json.loads(row[0]) if row is not None else None
    except (TypeError, ValueError):
        return {}
    return val if isinstance(val, dict) else {}


@asynccontextmanager
async def _report_snapshot(coord: Any) -> AsyncIterator[Any]:
    """A file-backed report is a committed read-only SQLite snapshot.

    Never migrate, commit or roll back the coordinator's shared connection
    while displaying a report. A private read transaction also avoids mixing
    the baseline, daily rows and controller ledger across a concurrent write.
    In-memory fixtures share their one connection and issue SELECTs only.
    """
    conn = _conn(coord)
    path = getattr(coord.db, "path", None)
    if not isinstance(path, (str, Path)) or path == ":memory:":
        yield conn
        return
    uri = Path(path).absolute().as_uri() + "?mode=ro"
    async with aiosqlite.connect(uri, uri=True, timeout=1.0) as reader:
        reader.row_factory = aiosqlite.Row
        await reader.execute("BEGIN")
        yield reader


async def _add_functions(conn: Any, report: dict[str, Any], _coord: Any, currency: str) -> None:
    """A function split is available only for the same finalized comparison days."""
    saving = report["data"].get("savings") if report["found"] and report["mode"] == pr.ALL else None
    if not saving:
        return
    # Never carry a stored/legacy split into a different comparison scope.
    saving.pop("functions", None)
    saving.pop("functions_reason", None)
    if not saving.get("days"):
        return
    first, last = report["first_day"], report["last_day"]
    # The migration belongs to the writer, never to the Reports card.
    if not await control_savings_store.exists(conn):
        saving["functions_reason"] = "missing_ledger"
        return
    rows = await control_savings_store.fetch(conn, first, last)
    daily = await rp.fetch_days(conn, first, last, pr.ALL)
    blocks = {r["day"]: block for r in daily if r["finalised"]
              and isinstance(block := r["data"].get("savings"), dict) and block.get("reason") is None}
    from .savings_tracker import BASELINE_KEY  # pylint: disable=import-outside-toplevel
    base = await _stored_model(conn, BASELINE_KEY)
    freeze = base.get("freeze_day")
    if not isinstance(freeze, str) or not freeze:
        saving["functions_reason"] = "missing_baseline"
        return
    eligible = {d for d, b in blocks.items() if d >= freeze and b.get("freeze_day") == freeze}
    if len(eligible) != saving.get("days"):
        saving["functions_reason"] = "missing_daily_proof"
        return
    price_days = (await _stored_model(conn, COST_KEY)).get("days")
    price_days = {d: v for d, v in price_days.items() if isinstance(v, dict)} if isinstance(price_days, dict) else {}
    if (functions := comparison_functions(rows, eligible, price_days, currency)) is not None:
        saving["functions"] = functions
    else:
        saving["functions_reason"] = "no_function_records"


def _current_report(data: Any, today: str, season_start: int) -> bool:
    """Only a current explicit period, or the default latest view, refreshes."""
    if data.get("period_type") == rq.RANGE:
        start, end = rq.effective_range(data["start"], data["end"])
        return start <= today <= end
    key = data.get("period")
    return key is None or bool(key == pr.period_key(data.get("period_type", "month"), today, season_start))


async def _read_report(conn: Any, hass: HomeAssistant, coord: Any, data: Any,
                       tz: dt.tzinfo | None, today: str, season_start: int) -> dict[str, Any]:
    if data.get("period_type") == rq.RANGE:
        report = await rq.get_range_report(
            conn, start=data["start"], end=data["end"], mode=data.get("mode", pr.ALL),
            against=data.get("compare", "previous"), include_days=data.get("include_days", False),
            scheme=coord.degree_day_scheme, tz=tz, today=today,
        )
    else:
        report = await rq.get_report(
            conn, today=today, period_type=data.get("period_type", "month"), key=data.get("period"),
            mode=data.get("mode", pr.ALL), against=data.get("compare", "previous"),
            history=data.get("history", HISTORY_DEFAULT), include_days=data.get("include_days", False),
            scheme=coord.degree_day_scheme, season_start_month=season_start, tz=tz,
        )
    await _fill_solar(conn, report, coord, tz)
    await _add_functions(conn, report, coord, hass.config.currency)
    state = await _stored_model(conn, REPORTS_STATE_KEY)
    stamp = state.get("last_success_ts")
    report["last_success_ts"] = stamp if isinstance(stamp, (float, int)) and not isinstance(stamp, bool) and 0 < stamp <= dt.datetime.now(dt.UTC).timestamp() else None
    return report


async def _handle_get_report(hass: HomeAssistant, call: ServiceCall) -> dict[str, Any]:
    coord = _coordinator(hass, call)
    data = call.data
    if data.get("period_type") == rq.RANGE and (not data.get("start") or not data.get("end")):
        raise HomeAssistantError(translation_domain=DOMAIN, translation_key="report_range_needs_dates")
    _conn(coord)
    tz = report_zone(hass)
    today = dt.datetime.now(tz).date().isoformat()
    season_start = pr.season_start_month(getattr(coord, "options", None))
    if _current_report(data, today, season_start):
        await coord.async_refresh_reports_today()
    # Retrying a failed SELECT here is safe: each attempt opens its own
    # transaction, and no refresh or equipment operation is replayed.
    try:
        async with _report_snapshot(coord) as conn:
            return await _read_report(conn, hass, coord, data, tz, today, season_start)
    except sqlite3.OperationalError as err:
        if not is_busy(err):
            raise
        await _report_retry_sleep(0.1)
    async with _report_snapshot(coord) as conn:
        return await _read_report(conn, hass, coord, data, tz, today, season_start)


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
