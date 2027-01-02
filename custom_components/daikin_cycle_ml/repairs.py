"""Repairs support for Daikin Cycle ML (Batch 6b-3b). Never raises."""
from __future__ import annotations

import inspect
import logging
import time
from collections.abc import Mapping
from typing import Any

from homeassistant import data_entry_flow
from homeassistant.components.repairs import ConfirmRepairFlow, RepairsFlow
from homeassistant.core import HomeAssistant
from homeassistant.helpers import device_registry as dr
from homeassistant.helpers import entity_registry as er
from homeassistant.helpers import issue_registry as ir

from .const import DOMAIN, MODEL_CUSTOM, SOURCE_TYPE_P1P2, UPDATE_INTERVAL_SECONDS, model_display
from .engine.attribute_compat import build_compat_view
from .engine.model_catalog import model_check
from .engine.notification_engine import SEV_CRITICAL, passes_filters
from .engine.thermal import flow_from_attrs
from .engine.timer_health import latest_source_report

_LOGGER = logging.getLogger(__name__)

ISSUE_SOURCE_STALE = "source_stale"
ISSUE_MISSING_ATTRS = "missing_attrs"
STALE_FACTOR = 2.0
ISSUE_DB_CORRUPT = "db_corrupt"
ISSUE_NOTIFY_FAILED = "notify_failed"
ISSUE_MIGRATION_FAILED = "migration_failed"
NOTIFY_FAIL_THRESHOLD = 3
ISSUE_DATASHEET_IMPORT_INVALID = "datasheet_import_invalid"
ISSUE_DATASHEET_SCHEMA_UNKNOWN = "datasheet_schema_unknown"
ISSUE_DATASHEET_LOAD_FAILED = "datasheet_load_failed"
ISSUE_LEGACY_DB_MULTI_ENTRY = "legacy_db_multi_entry"
ISSUE_V2_MISSING_ATTRS = "espaltherma_v2_missing_attrs"
ISSUE_DHW_MISSING_SUSPECT = "dhw_missing_suspect"
ISSUE_MODEL_MISMATCH = "model_mismatch"
ISSUE_NO_FLOW_HEAT_LOSS = "no_flow_heat_loss"
ISSUE_P1P2_NO_RAW = "p1p2_no_raw_messages"
P1P2_RAW_GUIDE = "https://github.com/elRadix/daikin_cycle_ml/blob/beta/docs/CONTROL.md#comfort-trim-with-p1p2-alone"
MODEL_CHECK_INTERVAL_S = 3600.0


# HA 2026.11 adds config_entry_id. Feature detection also accommodates vendor
# backports, without swallowing TypeError from the registry or retrying a write.
_ENTRY_OWNED_REPAIRS = "config_entry_id" in inspect.signature(ir.async_create_issue).parameters
_ENTRY_ISSUES = (
    ISSUE_SOURCE_STALE, ISSUE_MISSING_ATTRS, ISSUE_DB_CORRUPT, ISSUE_NOTIFY_FAILED,
    ISSUE_MIGRATION_FAILED, ISSUE_DATASHEET_IMPORT_INVALID, ISSUE_DATASHEET_SCHEMA_UNKNOWN,
    ISSUE_DATASHEET_LOAD_FAILED, ISSUE_LEGACY_DB_MULTI_ENTRY, ISSUE_V2_MISSING_ATTRS,
    ISSUE_DHW_MISSING_SUSPECT, ISSUE_MODEL_MISMATCH, ISSUE_NO_FLOW_HEAT_LOSS,
    ISSUE_P1P2_NO_RAW,
)


def _create_entry_issue(hass: HomeAssistant, entry_id: str, issue_id: str, **kwargs: Any) -> None:
    """Keep the same unique ID and ignored state while attaching an HA owner."""
    if hass.config_entries.async_get_entry(entry_id) is None:
        # A late callback for a removed entry must not re-create an orphan.
        return
    if _ENTRY_OWNED_REPAIRS:
        kwargs["config_entry_id"] = entry_id
    ir.async_create_issue(hass, DOMAIN, issue_id, **kwargs)


def legacy_issue_owner(issue_id: str) -> str | None:
    """Resolve only the known legacy DCM issue ID format, else global."""
    for issue_type in _ENTRY_ISSUES:
        prefix = f"{issue_type}_"
        if issue_id.startswith(prefix):
            return issue_id[len(prefix):]
    return None


def clear_entry_repairs(hass: HomeAssistant, entry_id: str) -> None:
    """Clean exact legacy IDs on removal, never on reload or disable.

    HA handles owned issues automatically; this also handles older Core and
    pre-ownership rows which have not yet been recreated. Do not regex-match,
    sweep other entries, or use a refresh around partially observed snapshots.
    """
    for issue_type in _ENTRY_ISSUES:
        try:
            ir.async_delete_issue(hass, DOMAIN, f"{issue_type}_{entry_id}")
        except Exception:
            _LOGGER.exception("Failed to clear removed entry repair %s", issue_type)


async def _check_dhw_missing_suspect(
    hass: HomeAssistant, entry_id: str, coord: Any
) -> None:
    """#328: warn if user disabled valve but has DHW history."""
    issue_id = f"{ISSUE_DHW_MISSING_SUSPECT}_{entry_id}"
    if bool(getattr(coord, "dhw_present", True)):
        ir.async_delete_issue(hass, DOMAIN, issue_id)
        return
    count = await coord.db.async_get_dhw_cycle_count()
    if count > 0:
        _create_entry_issue(
            hass,
            entry_id,
            issue_id,
            is_fixable=False,
            severity=ir.IssueSeverity.WARNING,
            translation_key=ISSUE_DHW_MISSING_SUSPECT,
        )
    else:
        ir.async_delete_issue(hass, DOMAIN, issue_id)


async def async_check_repairs(
    hass: HomeAssistant,
    entry_id: str,
    snap: Any,
    coordinator: Any = None,
) -> None:
    """Create/delete repair issues based on snapshot health."""
    try:
        if coordinator is None:
            _check_stale(hass, entry_id, snap)
        _check_missing_attrs(hass, entry_id, snap, coordinator)
        if coordinator is not None:
            _check_v2_missing_attrs(hass, entry_id, snap, coordinator)
            _check_db_corrupt(hass, entry_id, coordinator)
            _check_notify_failed(hass, entry_id, coordinator)
            _check_migration_failed(hass, entry_id, coordinator)
            await _check_dhw_missing_suspect(hass, entry_id, coordinator)
            _check_model_mismatch(hass, entry_id, coordinator)
            _check_no_flow_heat_loss(hass, entry_id, coordinator)
    except Exception:
        _LOGGER.exception("Repairs check failed for %s", entry_id)


def _check_no_flow_heat_loss(hass: HomeAssistant, entry_id: str, coord: Any) -> None:
    """#495: the heat loss needs the water flow; say so once no day has any."""
    issue_id = f"{ISSUE_NO_FLOW_HEAT_LOSS}_{entry_id}"
    res = getattr(coord, "_heat_loss", None) or {}
    if res.get("reason") == "no_flow_measurement" and not _heat_measured_now(coord):
        _create_entry_issue(
            hass,
            entry_id,
            issue_id,
            is_fixable=False,
            severity=ir.IssueSeverity.WARNING,
            translation_key=ISSUE_NO_FLOW_HEAT_LOSS,
        )
    else:
        ir.async_delete_issue(hass, DOMAIN, issue_id)


def sync_p1p2_raw_repair(hass: HomeAssistant, entry_id: str, coord: Any) -> None:
    """#1072: requested offset control on P1/P2 alone needs raw bus messages. Suggest turning them on.

    This is also called on frozen ticks: the bridge can start to report while the compressor data is away.
    """
    try:
        issue_id = f"{ISSUE_P1P2_NO_RAW}_{entry_id}"
        topic: str | None = ""
        if getattr(coord, "source_type", None) == SOURCE_TYPE_P1P2 and not _other_heat_pump_source(hass):
            from .native_p1p2_receipts import RAW_WAIT_S, raw_command

            topic = raw_command(getattr(getattr(coord, "control", None), "native", None))
            if topic is None:
                # Deleting the issue while undecided would also forget that the user ignored it.
                return
        if not topic:
            ir.async_delete_issue(hass, DOMAIN, issue_id)
            return
        _create_entry_issue(
            hass,
            entry_id,
            issue_id,
            is_fixable=False,
            severity=ir.IssueSeverity.WARNING,
            translation_key=ISSUE_P1P2_NO_RAW,
            translation_placeholders={"minutes": str(int(RAW_WAIT_S // 60)), "topic": topic},
            learn_more_url=P1P2_RAW_GUIDE,
        )
    except Exception:
        _LOGGER.exception("P1/P2 raw message repair check failed for %s", entry_id)


def _other_heat_pump_source(hass: HomeAssistant) -> bool:
    """ESPAltherma (X10A) or Onecta is in Home Assistant too.

    ESPAltherma 2.0 with its own base topic has other unique IDs, but always names itself as the manufacturer."""
    from .native_autoconnect import is_espaltherma

    devices = dr.async_get(hass)
    return any(not row.disabled_by and (
        row.platform == "daikin_onecta" or is_espaltherma(row)
        or (row.platform == "mqtt" and getattr(devices.async_get(row.device_id or ""), "manufacturer", None) == "ESPAltherma"))
        for row in er.async_get(hass).entities.values())


def _heat_measured_now(coord: Any) -> bool:
    """The source gives a flow now, or today's live day already measured
    space heat: the heat loss gets its days, whatever the stored days say."""
    acc = getattr(coord, "_building_acc", None) or {}
    if (acc.get("heat_sh_s") or 0) > 0:
        return True
    attrs = getattr(getattr(coord, "data", None), "attrs", None) or {}
    flow = flow_from_attrs(build_compat_view(attrs)) if attrs else None
    return flow is not None and flow > 0


def _check_stale(hass: HomeAssistant, entry_id: str, snap: Any) -> None:
    last = float(getattr(snap, "last_success_ts", 0.0) or 0.0)
    source_ids = getattr(snap, "source_entity_ids", None)
    if source_ids:
        last = latest_source_report(hass.states, source_ids) or last
    now = time.time()
    if last <= 0:
        # No observation yet: do not infer that a previously stale source recovered.
        return
    stale = (now - last) > STALE_FACTOR * UPDATE_INTERVAL_SECONDS
    _set_source_stale_repair(hass, entry_id, stale)


def sync_source_stale_repair(
    hass: HomeAssistant, entry_id: str, *, outage: bool,
    has_observation: bool, options: Mapping[str, Any],
) -> None:
    """Use exactly the evaluated outage and explicit notification preferences.

    This is also called on frozen ticks. A silent but available MQTT source
    may still have stale measurements; it does not prove a source outage.
    """
    try:
        enabled = passes_filters(ISSUE_SOURCE_STALE, SEV_CRITICAL, options, time.time())
        if enabled and not has_observation and not outage:
            # Cold start is not proof of recovery from a known repair.
            return
        _set_source_stale_repair(hass, entry_id, enabled and outage)
    except Exception:
        _LOGGER.exception("Source stale repair check failed for %s", entry_id)


def _set_source_stale_repair(hass: HomeAssistant, entry_id: str, active: bool) -> None:
    issue_id = f"{ISSUE_SOURCE_STALE}_{entry_id}"
    if active:
        _create_entry_issue(
            hass,
            entry_id,
            issue_id,
            is_fixable=False,
            severity=ir.IssueSeverity.WARNING,
            translation_key=ISSUE_SOURCE_STALE,
        )
    else:
        ir.async_delete_issue(hass, DOMAIN, issue_id)


def _check_missing_attrs(
    hass: HomeAssistant, entry_id: str, snap: Any, coord: Any = None
) -> None:
    issue_id = f"{ISSUE_MISSING_ATTRS}_{entry_id}"
    # v1.20.0 #281 GAP-2: suppress duplicate in individual mode
    # (the v2-specific repair already covers it with more detail).
    _src_type = getattr(coord, "source_type", "monolithic") if coord else "monolithic"
    if _src_type == "individual":
        ir.async_delete_issue(hass, DOMAIN, issue_id)
        return
    missing = list(getattr(snap, "missing_attrs", []) or [])
    if missing:
        _create_entry_issue(
            hass,
            entry_id,
            issue_id,
            is_fixable=False,
            severity=ir.IssueSeverity.WARNING,
            translation_key=ISSUE_MISSING_ATTRS,
            translation_placeholders={"count": str(len(missing))},
        )
    else:
        ir.async_delete_issue(hass, DOMAIN, issue_id)


def _check_v2_missing_attrs(
    hass: HomeAssistant, entry_id: str, snap: Any, coord: Any
) -> None:
    """#281: ESPAltherma v2 partial-missing repair (individual mode only)."""
    issue_id = f"{ISSUE_V2_MISSING_ATTRS}_{entry_id}"
    if getattr(coord, "source_type", "monolithic") != "individual":
        ir.async_delete_issue(hass, DOMAIN, issue_id)
        return
    missing = list(getattr(snap, "missing_attrs", []) or [])
    if not missing:
        ir.async_delete_issue(hass, DOMAIN, issue_id)
        return
    labels = ", ".join(missing[:8])
    _create_entry_issue(
        hass,
        entry_id,
        issue_id,
        is_fixable=False,
        severity=ir.IssueSeverity.WARNING,
        translation_key=ISSUE_V2_MISSING_ATTRS,
        translation_placeholders={
            "count": str(len(missing)),
            "labels": labels,
        },
    )


def _check_db_corrupt(hass: HomeAssistant, entry_id: str, coord: Any) -> None:
    issue_id = f"{ISSUE_DB_CORRUPT}_{entry_id}"
    ok = bool(getattr(coord, "_db_integrity_ok", True))
    if ok:
        ir.async_delete_issue(hass, DOMAIN, issue_id)
        return
    _create_entry_issue(
        hass,
        entry_id,
        issue_id,
        is_fixable=False,
        severity=ir.IssueSeverity.ERROR,
        translation_key=ISSUE_DB_CORRUPT,
    )


def _check_notify_failed(hass: HomeAssistant, entry_id: str, coord: Any) -> None:
    issue_id = f"{ISSUE_NOTIFY_FAILED}_{entry_id}"
    streak = int(getattr(coord, "_notify_fail_streak", 0) or 0)
    if streak < NOTIFY_FAIL_THRESHOLD:
        ir.async_delete_issue(hass, DOMAIN, issue_id)
        return
    target = str(getattr(coord, "_notify_fail_target", "") or "")
    _create_entry_issue(
        hass,
        entry_id,
        issue_id,
        is_fixable=False,
        severity=ir.IssueSeverity.WARNING,
        translation_key=ISSUE_NOTIFY_FAILED,
        translation_placeholders={"count": str(streak), "target": target},
    )


def _check_migration_failed(hass: HomeAssistant, entry_id: str, coord: Any) -> None:
    issue_id = f"{ISSUE_MIGRATION_FAILED}_{entry_id}"
    err = getattr(coord, "_migration_error", None)
    if not err:
        ir.async_delete_issue(hass, DOMAIN, issue_id)
        return
    _create_entry_issue(
        hass,
        entry_id,
        issue_id,
        is_fixable=False,
        severity=ir.IssueSeverity.WARNING,
        translation_key=ISSUE_MIGRATION_FAILED,
        translation_placeholders={"error": str(err)[:120]},
    )


def raise_datasheet_import_invalid(
    hass: HomeAssistant, entry_id: str, errors: list[str]
) -> None:
    """Create import_invalid issue with error summary as placeholder."""
    issue_id = f"{ISSUE_DATASHEET_IMPORT_INVALID}_{entry_id}"
    _create_entry_issue(
        hass,
        entry_id,
        issue_id,
        is_fixable=False,
        severity=ir.IssueSeverity.WARNING,
        translation_key=ISSUE_DATASHEET_IMPORT_INVALID,
        translation_placeholders={"count": str(len(errors)), "first": errors[0][:120] if errors else ""},
    )


def clear_datasheet_import_invalid(hass: HomeAssistant, entry_id: str) -> None:
    ir.async_delete_issue(
        hass, DOMAIN, f"{ISSUE_DATASHEET_IMPORT_INVALID}_{entry_id}"
    )


def raise_datasheet_schema_unknown(
    hass: HomeAssistant, entry_id: str, found: object
) -> None:
    issue_id = f"{ISSUE_DATASHEET_SCHEMA_UNKNOWN}_{entry_id}"
    _create_entry_issue(
        hass,
        entry_id,
        issue_id,
        is_fixable=False,
        severity=ir.IssueSeverity.ERROR,
        translation_key=ISSUE_DATASHEET_SCHEMA_UNKNOWN,
        translation_placeholders={"found": str(found)},
    )


def clear_datasheet_schema_unknown(hass: HomeAssistant, entry_id: str) -> None:
    ir.async_delete_issue(
        hass, DOMAIN, f"{ISSUE_DATASHEET_SCHEMA_UNKNOWN}_{entry_id}"
    )


def raise_datasheet_load_failed(
    hass: HomeAssistant, entry_id: str, reason: str
) -> None:
    issue_id = f"{ISSUE_DATASHEET_LOAD_FAILED}_{entry_id}"
    _create_entry_issue(
        hass,
        entry_id,
        issue_id,
        is_fixable=False,
        severity=ir.IssueSeverity.ERROR,
        translation_key=ISSUE_DATASHEET_LOAD_FAILED,
        translation_placeholders={"reason": reason[:120]},
    )


def clear_datasheet_load_failed(hass: HomeAssistant, entry_id: str) -> None:
    ir.async_delete_issue(
        hass, DOMAIN, f"{ISSUE_DATASHEET_LOAD_FAILED}_{entry_id}"
    )



def raise_legacy_db_multi_entry(
    hass: HomeAssistant,
    entry_id: str,
    assigned_title: str,
    legacy_path: str,
    n_entries: int,
) -> None:
    """Create legacy_db_multi_entry issue (is_fixable=False in v1.10.0)."""
    issue_id = f"{ISSUE_LEGACY_DB_MULTI_ENTRY}_{entry_id}"
    _create_entry_issue(
        hass,
        entry_id,
        issue_id,
        is_fixable=False,
        severity=ir.IssueSeverity.WARNING,
        translation_key=ISSUE_LEGACY_DB_MULTI_ENTRY,
        translation_placeholders={
            "assigned_title": assigned_title,
            "legacy_path": legacy_path,
            "n_entries": str(n_entries),
        },
    )


def clear_legacy_db_multi_entry(
    hass: HomeAssistant, entry_id: str
) -> None:
    ir.async_delete_issue(
        hass, DOMAIN, f"{ISSUE_LEGACY_DB_MULTI_ENTRY}_{entry_id}"
    )


def _check_model_mismatch(hass: HomeAssistant, entry_id: str, coord: Any) -> None:
    """#522: the unit code ESPAltherma reports does not fit the configured
    model (an EL* indoor unit set up as EPRA, a basic profile on a unit with
    a datasheet). Checked once an hour; cleared when the model fits."""
    now = time.monotonic()
    last = float(getattr(coord, "_model_check_ts", 0.0) or 0.0)
    if last and now - last < MODEL_CHECK_INTERVAL_S:
        return
    coord._model_check_ts = now
    issue_id = f"{ISSUE_MODEL_MISMATCH}_{entry_id}"
    entry = getattr(coord, "entry", None)
    model = str((getattr(entry, "data", None) or {}).get("model") or "")
    check = model_check(hass, model, coord=coord)
    if model != MODEL_CUSTOM and not check["unit_model"]:
        # An absent source report cannot prove a previously detected mismatch resolved.
        return
    if model == MODEL_CUSTOM or check["matches"]:
        ir.async_delete_issue(hass, DOMAIN, issue_id)
        return
    # #1651: one model fits (Onecta names the outdoor unit): the user can take it over in one step.
    fix = fixable_model(model, check["candidates"])
    _create_entry_issue(
        hass,
        entry_id,
        issue_id,
        is_fixable=bool(fix),
        data={"entry_id": entry_id, "model": fix} if fix else None,
        severity=ir.IssueSeverity.WARNING,
        translation_key=f"{ISSUE_MODEL_MISMATCH}_fixable" if fix else ISSUE_MODEL_MISMATCH,
        translation_placeholders={
            "unit_model": check["unit_model"],
            "configured": model_display(model),
            "candidates": ", ".join(model_display(m) for m in check["candidates"]),
        },
    )


def fixable_model(configured: str, candidates: list[str]) -> str:
    """The one model that fits, when taking it over keeps the kind of heat pump (#1651).

    A change between an all-electric unit and a hybrid changes what DCM measures:
    that stays a reconfigure, where the setup explains it."""
    from .const import family_for_model

    if len(candidates) != 1:
        return ""
    hybrid = family_for_model(configured) == "evlq"
    return candidates[0] if (family_for_model(candidates[0]) == "evlq") == hybrid else ""


class ModelFixFlow(RepairsFlow):
    """Take over the model that the heat pump reports (#1651)."""

    def __init__(self, entry_id: str, model: str) -> None:
        self.entry_id, self.model = entry_id, model

    async def async_step_init(self, user_input: dict[str, str] | None = None) -> data_entry_flow.FlowResult:
        return await self.async_step_confirm()

    async def async_step_confirm(self, user_input: dict[str, str] | None = None) -> data_entry_flow.FlowResult:
        entry = self.hass.config_entries.async_get_entry(self.entry_id)
        if entry is None:
            return self.async_abort(reason="entry_gone")
        if user_input is not None:
            from .config_flow import _title_update

            data = {**entry.data, "model": self.model}
            title = _title_update(entry, data)
            if title is None:
                self.hass.config_entries.async_update_entry(entry, data=data)
            else:
                self.hass.config_entries.async_update_entry(entry, data=data, title=title)
            self.hass.config_entries.async_schedule_reload(entry.entry_id)
            return self.async_create_entry(data={})
        return self.async_show_form(step_id="confirm", description_placeholders={
            "configured": model_display(str(entry.data.get("model") or "")), "model": model_display(self.model)})


async def async_create_fix_flow(hass: HomeAssistant, issue_id: str,
                                data: dict[str, str | int | float | None] | None) -> RepairsFlow:
    """Home Assistant asks the integration how to fix a fixable issue."""
    if issue_id.startswith(f"{ISSUE_MODEL_MISMATCH}_") and data:
        return ModelFixFlow(str(data["entry_id"]), str(data["model"]))
    return ConfirmRepairFlow()
