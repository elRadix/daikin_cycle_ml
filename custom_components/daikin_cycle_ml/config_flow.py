"""Config flow for Daikin Cycle ML."""
from __future__ import annotations

from . import emhass_setup
from .engine.emhass_plan_packet import PlanMappingError
from .model_metadata import effective_supply_phases

import json
import logging
import math
import sqlite3
import time
from collections.abc import Mapping
from typing import TYPE_CHECKING, Any

import voluptuous as vol

from homeassistant.config_entries import (
    ConfigEntry,
    ConfigEntryState,
    ConfigFlow,
    ConfigFlowResult,
    OptionsFlow,
)

from .conditional_fields import conditional_field
from .const import DEFAULT_DAILY_SUMMARY_LIVE_ENABLED
from .engine.espaltherma_v2.resolver import resolve_attrs

# #311: HA 2026.11.1+ raises ValueError in async_finish_flow when
# OptionsFlowWithReload is combined with an entry-level update_listener.
# OptionsFlowWithReload already triggers async_reload on save, so the
# manual listener is redundant on that code path. Keep it only for the
# older OptionsFlow fallback (required to preserve #286 drift-fix).
#
# The flag is set inside the import guard so all module-level imports
# stay at the top of the file (ruff E402).
if TYPE_CHECKING:
    from homeassistant.config_entries import (
        OptionsFlowWithReload as _OPTIONS_FLOW_BASE,
    )
    NEEDS_MANUAL_RELOAD: bool = False
else:
    try:
        from homeassistant.config_entries import (
            OptionsFlowWithReload as _OPTIONS_FLOW_BASE,
        )
        NEEDS_MANUAL_RELOAD = False
    except ImportError:  # pragma: no cover
        from homeassistant.config_entries import (
            OptionsFlow as _OPTIONS_FLOW_BASE,
        )
        NEEDS_MANUAL_RELOAD = True

from homeassistant.core import HomeAssistant, callback
from homeassistant.data_entry_flow import section
from homeassistant.helpers import selector

from .const import (
    BUILD_PERIODS,
    CONF_BUILD_PERIOD,
    CONF_CALC_HEAT_LOSS_W,
    CONF_DESIGN_TEMP_C,
    CONF_FLOOR_AREA_M2,
    CONF_HEATING_SYSTEM,
    CONF_HOME_TYPE,
    CONF_OUTDOOR_SENSOR,
    CONF_WEATHER_ENTITY,
    CONF_LWT_TRIM_FORECAST,
    LWT_TRIM_FORECAST_MODES,
    CONF_ROOM_SOURCE,
    CONF_REF_INDOOR_C,
    CONF_ROOM_SETPOINT_C,
    CONF_SCREED_CM,
    CONF_FLOOR_HEATING_AREA_M2,
    HEATING_SYSTEMS,
    HOME_TYPES,
    ROOM_SOURCES,
    ALERT_DEDUP_DEFAULTS,
    ATTRIBUTE_MODE_AUTO,
    ATTRIBUTE_MODE_MANUAL,
    CONF_DHW_PRESENT,
    CONF_INDIVIDUAL_PREFIX,
    CONF_SOURCE_TYPE,
    DEFAULT_ACTION_ADVICE_ENABLED,
    DEFAULT_ADAPTIVE_MIN_SAMPLES,
    DEFAULT_ADAPTIVE_THRESHOLDS_ENABLED,
    DEFAULT_ALERT_AGGREGATION_MIN,
    DEFAULT_ALERT_RETENTION_DAYS,
    DEFAULT_COMFORT_MAX_C,
    DEFAULT_COMFORT_MIN_C,
    DEFAULT_COMPRESSOR_RPS_THRESHOLD,
    DEFAULT_CYCLE_RETENTION_DAYS,
    DEFAULT_DHW_PENDULUM_CPH,
    DEFAULT_FALLBACK_POWER_THRESHOLD_W,
    DEFAULT_GOOD_DT_K,
    DEFAULT_GOOD_OFF_MIN,
    DEFAULT_GOOD_RUN_MIN,
    DEFAULT_INDIVIDUAL_PREFIX,
    DEFAULT_NOTIFICATION_LANGUAGE,
    LANG_AUTO,
    DEFAULT_NOTIFY_EMOJI_ENABLED,
    DEFAULT_NOTIFY_SERVICE,
    DEFAULT_PENDULUM_CPD,
    DEFAULT_PENDULUM_CPH,
    DEFAULT_PERSISTENT_ENABLED,
    DEFAULT_QUIET_HOURS_ENABLED,
    DEFAULT_QUIET_HOURS_END,
    DEFAULT_QUIET_HOURS_START,
    DEFAULT_RETENTION_ENABLED,
    DEFAULT_SEASON_START_MONTH,
    DEFAULT_SETPOINT_OSC_MIN_DELTA,
    DEFAULT_SETPOINT_OSC_THRESHOLD,
    DEFAULT_SETPOINT_OSC_WINDOW_MIN,
    DEFAULT_SHORT_CYCLING_MIN_CYCLES,
    DEFAULT_SHORT_CYCLING_WINDOW_MIN,
    DEFAULT_SHORT_OFF_MIN,
    DEFAULT_SHORT_RUN_MIN,
    DEFAULT_STATUS_UPDATE_ENABLED,
    DEFAULT_STATUS_UPDATE_INTERVAL_HOURS,
    DEFAULT_TARGET_CYCLES_PER_DAY,
    DEFAULT_VACUUM_ENABLED,
    DHW_PRESENT_ALWAYS,
    DHW_PRESENT_AUTO,
    DHW_PRESENT_NEVER,
    DOMAIN,
    LANG_EN,
    LANG_FR,
    LANG_IT,
    LANG_DE,
    LANG_PL,
    LANG_NL,
    MODEL_BASISPROFIEL,
    MODEL_CUSTOM,
    MODEL_EPRA12EAV3,
    MODEL_FAMILIES,
    MODEL_LABELS,
    model_display,
    NAME,
    OPTIONAL_ATTRIBUTES,
    REQUIRED_ATTRIBUTES,
    SOURCE_SENSOR_ENTITY,
    SOURCE_TYPE_AUTO,
    SOURCE_TYPE_INDIVIDUAL,
    SOURCE_TYPE_MONOLITHIC,
    SOURCE_TYPE_P1P2,
    CONF_P1P2_MAP,
    CONF_P1P2_PREFIX,
    family_for_model,
)
from . import config_flow_p1p2 as _p1
from .engine.attribute_compat import build_compat_view
from .engine.p1p2 import NOT_PUBLISHED as P1P2_NOT_PUBLISHED
from .engine.p1p2 import resolve as p1p2_resolve
from .engine.attribute_reader import missing_required
from .engine.model_catalog import (
    INDOOR_HINT_BY_FAMILY,
    indoor_units_for,
    detected_unit_model,
    resolve_setup_text,
    setup_model_key,
    setup_models,
)
from .engine.model_datasheets import validate_spec
from .engine.model_profiles import expected_attributes
from .engine.smart_import import build_diagnostic, resolve_canonical
from .user_language import own_language

_LOGGER = logging.getLogger(__name__)



def _build_family_selector() -> selector.SelectSelector:
    options = [
        selector.SelectOptionDict(
            value=MODEL_BASISPROFIEL,
            label=MODEL_LABELS[MODEL_BASISPROFIEL],
        ),
        selector.SelectOptionDict(
            value=MODEL_CUSTOM,
            label=MODEL_LABELS[MODEL_CUSTOM],
        ),
    ]
    for fam_key in sorted(MODEL_FAMILIES):
        hint = INDOOR_HINT_BY_FAMILY.get(fam_key)
        label = f"{fam_key.upper()} — {MODEL_FAMILIES[fam_key]}"
        options.append(selector.SelectOptionDict(
            value=fam_key,
            label=f"{label} · indoor {hint}" if hint else label,
        ))
    # #435: custom_value lets the user type any model code they know
    # (indoor unit, outdoor unit or both); async_step_user resolves it.
    return selector.SelectSelector(selector.SelectSelectorConfig(
        options=options,
        mode=selector.SelectSelectorMode.DROPDOWN,
        custom_value=True,
    ))


_FAMILY_SELECTOR = _build_family_selector()


def _model_label(model: str) -> str:
    """Dropdown label; #435: names the indoor units sold with the model."""
    indoor = indoor_units_for(model)
    base = MODEL_LABELS[model]
    return f"{base} · indoor {' / '.join(indoor)}" if indoor else base


def _build_model_selector(
    family: str | None, only: list[str] | None = None, *, existing: str | None = None,
) -> selector.SelectSelector:
    choices = setup_models(family, existing=existing)
    codes = [model for model in choices if model in only] if only else choices
    codes = codes or [MODEL_BASISPROFIEL]
    return selector.SelectSelector(selector.SelectSelectorConfig(
        options=[
            selector.SelectOptionDict(value=m, label=_model_label(m))
            for m in codes
        ],
        mode=selector.SelectSelectorMode.DROPDOWN,
    ))

_ENTITY_SELECTOR = selector.EntitySelector(
    selector.EntitySelectorConfig(domain="sensor")
)
_WEATHER_SELECTOR = selector.EntitySelector(selector.EntitySelectorConfig(domain="weather"))  # #547

# #508: degree-day scheme of the period reports ("auto" = the HA country)
_DEGREE_DAY_SELECTOR = selector.SelectSelector(
    selector.SelectSelectorConfig(
        options=["auto", "nl18", "nl18w", "be1515", "be165", "fr18", "fr17", "fr15"],
        mode=selector.SelectSelectorMode.DROPDOWN,
        translation_key="degree_day_scheme",
    )
)


def _area_check(entry: ConfigEntry) -> str:
    """Mirror the Building card for the saved area, without blocking small homes."""
    area = entry.options.get(CONF_FLOOR_AREA_M2)
    if not isinstance(area, (int, float)) or isinstance(area, bool) or not math.isfinite(area) or area <= 0:
        return ""
    heat_loss = getattr(getattr(entry, "runtime_data", None), "heat_loss", None) or {}
    specific = heat_loss.get("specific") or {}
    load = specific.get("w_m2")
    # Ignore a cached result from a different profile after a settings change.
    if (specific.get("floor_area_m2") == area and isinstance(load, (int, float)) and not isinstance(load, bool)
            and math.isfinite(load) and load > 250):
        return f"**⚠ {area:g} m² · {load:g} W/m²**\n\n"
    return f"**⚠ {area:g} m²**\n\n" if area < 30 else ""


def _profile_select(options: tuple[str, ...], key: str) -> selector.SelectSelector:
    """#495 PR 5: a translated home-profile dropdown."""
    return selector.SelectSelector(selector.SelectSelectorConfig(
        options=list(options), mode=selector.SelectSelectorMode.DROPDOWN, translation_key=key))


# #512: where the data comes from (translated labels)
_SOURCE_TYPE_SELECTOR = selector.SelectSelector(
    selector.SelectSelectorConfig(
        options=[SOURCE_TYPE_MONOLITHIC, SOURCE_TYPE_INDIVIDUAL, SOURCE_TYPE_AUTO, SOURCE_TYPE_P1P2],
        mode=selector.SelectSelectorMode.DROPDOWN,
        translation_key="source_type",
    )
)

_ATTRIBUTE_MODE_SELECTOR = selector.SelectSelector(
    selector.SelectSelectorConfig(
        options=[ATTRIBUTE_MODE_AUTO, ATTRIBUTE_MODE_MANUAL],
        mode=selector.SelectSelectorMode.DROPDOWN,
        translation_key="attribute_mode",
    )
)


def _num(
    min_v: float, max_v: float, step: float, unit: str | None = None
) -> selector.NumberSelector:
    config: selector.NumberSelectorConfig = {
        "min": min_v,
        "max": max_v,
        "step": step,
        "mode": selector.NumberSelectorMode.BOX,
    }
    if unit is not None:
        config["unit_of_measurement"] = unit
    return selector.NumberSelector(config)


def _build_language_selector() -> selector.SelectSelector:
    """Dropdown: Home Assistant language (default), English, Dutch, French, Italian, German, Polish."""
    return selector.SelectSelector(
        selector.SelectSelectorConfig(
            options=[
                selector.SelectOptionDict(value=LANG_AUTO, label="Home Assistant"),
                selector.SelectOptionDict(value=LANG_EN, label="English"),
                selector.SelectOptionDict(value=LANG_NL, label="Nederlands"),
                selector.SelectOptionDict(value=LANG_FR, label="Français"),
                selector.SelectOptionDict(value=LANG_IT, label="Italiano"),
                selector.SelectOptionDict(value=LANG_DE, label="Deutsch"),
                selector.SelectOptionDict(value=LANG_PL, label="Polski"),
            ],
            mode=selector.SelectSelectorMode.DROPDOWN,
        )
    )


def _legacy_notify_options(hass: HomeAssistant) -> list[str]:
    """List legacy notify services (excludes generic send_message)."""
    try:
        svcs = hass.services.async_services().get("notify", {})
    except Exception:
        svcs = {}
    return sorted(
        f"notify.{svc}" for svc in svcs if svc != "send_message"
    )


def _notify_entity_options(hass: HomeAssistant) -> list[selector.SelectOptionDict]:
    """Notify entities (HA 2025.11+ Telegram chats, mobile apps, ...).

    Sent to with notify.send_message; the coordinator picks the right call.
    """
    try:
        ids = sorted(hass.states.async_entity_ids("notify"))
    except Exception:
        return []
    out: list[selector.SelectOptionDict] = []
    for eid in ids:
        st = hass.states.get(eid)
        name = st.attributes.get("friendly_name") if st is not None else None
        label = f"{name} ({eid})" if isinstance(name, str) and name else eid
        out.append(selector.SelectOptionDict(value=eid, label=label))
    return out


def _build_notify_selector(hass: HomeAssistant) -> selector.SelectSelector:
    """Dropdown of notify targets (entities + legacy services), free text too."""
    entities = _notify_entity_options(hass)
    seen = {o["value"] for o in entities}
    legacy = [
        selector.SelectOptionDict(value=s, label=s)
        for s in _legacy_notify_options(hass) if s not in seen
    ]
    return selector.SelectSelector(
        selector.SelectSelectorConfig(
            options=entities + legacy,
            mode=selector.SelectSelectorMode.DROPDOWN,
            custom_value=True,
        )
    )


def _default_notify_choice(hass: HomeAssistant, current: Any) -> str | None:
    """Return current notify target as a plain string, or None."""
    if not current:
        return None
    return str(current)


def _flatten_notify_choice(value: Any) -> str:
    r = _flatten_notify_choice_impl(value)
    if r and not r.startswith("notify."):
        return ""
    return r


def _flatten_notify_choice_impl(value: Any) -> str:
    if value is None:
        return ""
    if isinstance(value, str):
        return value
    if isinstance(value, dict):
        active = value.get("active_choice")
        if active in ("entity", "service"):
            inner = value.get(active)
            return inner if isinstance(inner, str) else ""
        for k in ("entity", "service"):
            inner = value.get(k)
            if isinstance(inner, str):
                return inner
    return ""

_SPEC_EXAMPLE_MIN = '{"family": "Altherma 3 R", "kw": 8.0, "lwt_min": 25.0, "lwt_max": 55.0, "nom_cop": 4.6}'
_SPEC_EXAMPLE_FULL = '{\n  "family": "Altherma 3 R",\n  "kw": 8.0,\n  "lwt_min": 25.0,\n  "lwt_max": 55.0,\n  "nom_cop": 4.6,\n  "refrigerant": "R32",\n  "buh_kw": 3.0,\n  "max_flow_lmin": 22.0,\n  "noise_db": 58.0,\n  "points": [\n    {"label": "A7/W35", "t_out": 7.0, "t_lwc": 35.0, "cop": 4.60},\n    {"label": "A2/W35", "t_out": 2.0, "t_lwc": 35.0, "cop": 3.85},\n    {"label": "A-7/W35", "t_out": -7.0, "t_lwc": 35.0, "cop": 2.60},\n    {"label": "A7/W45", "t_out": 7.0, "t_lwc": 45.0, "cop": 3.40}\n  ]\n}'

_MAPPING_MODE_SELECTOR = selector.SelectSelector(
    selector.SelectSelectorConfig(
        options=[
            selector.SelectOptionDict(value="json", label="JSON"),
            selector.SelectOptionDict(value="manual", label="Manual"),
        ],
        mode=selector.SelectSelectorMode.LIST,
    )
)

def _is_hybrid_model(model: str) -> bool:
    """True if the model belongs to the hybrid EVLQ family."""
    return family_for_model(model) == "evlq"


def _hybrid_attrs_present(compat_attrs: dict[str, Any]) -> bool:
    """True if at least one boiler demand attribute has a non-None value.

    H4 (v1.15.0): pre-H4 the check was `key in compat_attrs`, which
    returned True for None-valued keys -- e.g. during ESPAltherma startup
    when the source briefly reports Boiler Operation Demand = None. That
    suppressed the hybrid_hint warning, so the user believed hybrid was
    configured when it was not, and boiler-cycle suppression stayed
    inactive. Now requires a non-None value.
    """
    from .const import ATTR_BOILER_DHW_DEMAND, ATTR_BOILER_OPERATION_DEMAND
    return (
        compat_attrs.get(ATTR_BOILER_OPERATION_DEMAND) is not None
        or compat_attrs.get(ATTR_BOILER_DHW_DEMAND) is not None
    )



def entry_title(data: Mapping[str, Any], *, raw_model: bool = False) -> str:
    """The entry title: model and source (v1.20.0 #281 GAP-5). ``raw_model``
    gives the title of entries made before #504 (model key, not its name)."""
    st = data.get(CONF_SOURCE_TYPE, SOURCE_TYPE_MONOLITHIC)
    if st == SOURCE_TYPE_INDIVIDUAL:
        source = f"v2 {data.get(CONF_INDIVIDUAL_PREFIX, DEFAULT_INDIVIDUAL_PREFIX)}"
    elif st == SOURCE_TYPE_AUTO:
        source = "auto"
    elif st == SOURCE_TYPE_P1P2:
        source = f"P1/P2 {data.get(CONF_P1P2_PREFIX) or ''}".strip()
    else:
        source = str(data.get("source_sensor", ""))
    model = str(data.get("model", ""))
    return f"{NAME} - {model if raw_model else model_display(model)} ({source})"


def _title_update(entry: ConfigEntry, new_data: Mapping[str, Any]) -> str | None:
    """#522: a reconfigure that changes the model or source renames the entry,
    unless the user gave it a name of their own (None: keep the title).
    HA 2026.12 deprecates the UNDEFINED sentinel and its replacement does not
    exist before 2026.12: the flow passes ``title`` only when renaming."""
    old = dict(entry.data or {})
    if entry.title not in (entry_title(old), entry_title(old, raw_model=True)):
        return None
    return entry_title({**old, **new_data})


def _source_identity(data: Mapping[str, Any]) -> str | None:
    """Identify a telemetry installation, not its selected model or display name."""
    kind = data.get(CONF_SOURCE_TYPE, SOURCE_TYPE_MONOLITHIC)
    if kind == SOURCE_TYPE_INDIVIDUAL:
        value = data.get(CONF_INDIVIDUAL_PREFIX) or DEFAULT_INDIVIDUAL_PREFIX
        namespace = "individual"
    elif kind == SOURCE_TYPE_P1P2:
        value = data.get(CONF_P1P2_PREFIX)
        if value is None:
            mapping = data.get(CONF_P1P2_MAP, {})
            if isinstance(mapping, Mapping) and mapping:
                # A manually mapped bridge may have no discoverable prefix.
                entities = sorted(str(entity) for entity in mapping.values() if entity)
                if entities:
                    return "p1p2-map:" + ",".join(entities)
        if isinstance(value, str):
            # Empty is a valid unprefixed bridge; normalize the domain as detect().
            return "p1p2:" + value.split(".", 1)[-1].lower()
        namespace = "p1p2"
    else:
        value = data.get("source_sensor")
        namespace = "telemetry"
    if not isinstance(value, str) or not value.strip():
        return None
    return f"{namespace}:{value.strip().lower()}"


class DaikinCycleMLConfigFlow(ConfigFlow, domain=DOMAIN):
    """8-step config wizard. Supports fresh setup + full reconfigure."""

    VERSION = 1

    async def _update_and_abort(self, entry: ConfigEntry, *, title: str | None,
                          data_updates: dict[str, Any], **kwargs: Any) -> ConfigFlowResult:
        """Apply changes through HA's lifecycle; never abandon an owned return.

        Pass title only when renamed (HA 2026.12 deprecates UNDEFINED).
        """
        old_model = entry.data.get("model")
        new_model = data_updates.get("model", old_model)
        code = data_updates.get("model_code", entry.data.get("model_code"))
        if new_model != old_model and isinstance(code, str) and code:
            matched = resolve_setup_text(code, existing=old_model)
            if new_model != matched.key and new_model not in matched.candidates:
                # An indoor model code can supply the tank volume and other
                # evidence. Do not retain it after choosing an incompatible unit.
                data_updates = {**data_updates, "model_code": None}
        identity = _source_identity({**entry.data, **data_updates})
        if self._source_in_use(identity, excluding=entry.entry_id):
            return self.async_abort(reason="already_configured")
        from .control import tracker_of
        from .native_fleet import holding
        tracker = tracker_of(getattr(entry, "runtime_data", None))
        native = getattr(tracker, "native", None)

        async def apply() -> ConfigFlowResult:
            # Reserve the installation identity again after any awaited check.
            if self._source_in_use(identity, excluding=entry.entry_id):
                return self.async_abort(reason="already_configured")
            if identity is not None:
                await self.async_set_unique_id(identity)
                kwargs["unique_id"] = identity
            previous_data, previous_options = dict(entry.data), dict(entry.options)
            previous_title, previous_id = entry.title, entry.unique_id
            if title is not None:
                kwargs["title"] = title
            if entry.state is not ConfigEntryState.LOADED:
                # Entry is not running: use HA's normal setup/retry lifecycle.
                return self.async_update_reload_and_abort(entry, data_updates=data_updates, **kwargs)
            if NEEDS_MANUAL_RELOAD:
                # Compatibility fallback already registered an update listener.
                return self.async_update_and_abort(entry, data_updates=data_updates, **kwargs)
            result = self.async_update_and_abort(entry, data_updates=data_updates, **kwargs)
            reloaded = False
            try:
                reloaded = await self.hass.config_entries.async_reload(entry.entry_id)
            except Exception:
                _LOGGER.exception("Reconfiguration reload failed")
            finally:
                if not reloaded:
                    # Do not advertise a new binding when HA could not apply it.
                    self.hass.config_entries.async_update_entry(
                        entry, data=previous_data, options=previous_options,
                        title=previous_title, unique_id=previous_id,
                    )
            if not reloaded:
                return self.async_abort(reason="reconfigure_reload_failed")
            return result

        if native is None or tracker is None:
            return await apply()
        async with native.lock:
            try:
                row = await native.journal.read()
                fleet = await self.hass.async_add_executor_job(holding, native.journal)
            except (OSError, sqlite3.Error, ValueError):
                return self.async_abort(reason="reconfigure_control_pending")
            if (any(fleet.values()) or tracker.state.get("held") or native.reserved or native.enrolled
                    or native.live.held or native.status.get("recovery_pending")
                    or (row and (row.command or row.autonomy or row.phase not in ("shadow", "restored")))):
                return self.async_abort(reason="reconfigure_control_pending")
            return await apply()

    def _source_in_use(self, identity: str | None, *, excluding: str | None = None) -> bool:
        return identity is not None and any(
            entry.entry_id != excluding and _source_identity(entry.data) == identity
            for entry in self.hass.config_entries.async_entries(DOMAIN)
        )

    def __init__(self) -> None:
        self._data: dict[str, Any] = {}
        self._options: dict[str, Any] = {}
        self._reconfigure_entry: ConfigEntry | None = None
        self._selected_family: str = ""
        self._selected_model: str = ""
        # #435: outdoor units an ambiguous typed indoor code pairs with
        self._model_candidates: list[str] = []
        self._model_hint: dict[str, str] = {}

    def _existing_model(self) -> str | None:
        if self._reconfigure_entry is not None:
            model = self._reconfigure_entry.data.get("model")
            return model if isinstance(model, str) else None
        return None

    # ---------- initial setup ----------

    async def async_step_user(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        """Select model family, then dispatch to model selection."""
        # _legacy_compat_shim: derive family from old payload
        if user_input is not None and "source_sensor" in user_input:
            legacy_model = setup_model_key(
                user_input.get("model", MODEL_BASISPROFIEL), existing=self._existing_model(),
            )
            if legacy_model is None:
                return self._show_user_form({"family": "model_unavailable"})
            user_input = {**user_input, "model": legacy_model}
            self._selected_family = family_for_model(legacy_model)
            self._selected_model = legacy_model
            return await self.async_step_model(user_input)
        if user_input is not None:
            source_type = user_input.get(
                CONF_SOURCE_TYPE, SOURCE_TYPE_MONOLITHIC
            )
            self._data[CONF_SOURCE_TYPE] = source_type
            fam = user_input.get("family") or MODEL_BASISPROFIEL
            self._model_candidates = []
            if isinstance(fam, str) and fam.strip().lower() in MODEL_FAMILIES:
                fam = fam.strip().lower()  # typed family prefix ("ERGA")
            if fam not in MODEL_FAMILIES and fam not in (
                MODEL_BASISPROFIEL, MODEL_CUSTOM,
            ):
                # #435: a typed model code (indoor and/or outdoor unit)
                match = resolve_setup_text(str(fam), existing=self._existing_model())
                self._model_hint = {
                    "code": match.code or str(fam),
                    "series": match.series,
                }
                if match.key is None and not match.candidates:
                    user_errors = {
                        "family": "model_no_datasheet"
                        if match.kind == "no_datasheet" else "model_unavailable"
                        if match.kind == "legacy_only" else "model_unknown"
                    }
                    return self._show_user_form(user_errors)
                self._model_candidates = list(match.candidates)
                first = match.key or match.candidates[0]
                fam = family_for_model(first)
                self._data["model"] = first
                # #198: keep the code the user typed (diagnostics, support)
                self._data["model_code"] = str(user_input.get("family", "")).strip()[:64]
            self._selected_family = fam
            if fam in (MODEL_BASISPROFIEL, MODEL_CUSTOM):
                self._selected_model = fam
            else:
                cur = self._data.get("model", "")
                if cur and family_for_model(cur) == fam and setup_model_key(cur, existing=self._existing_model()) is not None:
                    self._selected_model = cur
                else:
                    fam_models = setup_models(fam, existing=self._existing_model())
                    self._selected_model = fam_models[0] if fam_models else MODEL_BASISPROFIEL
            if source_type == SOURCE_TYPE_INDIVIDUAL:
                return await self.async_step_individual_prefix()
            if source_type == SOURCE_TYPE_P1P2:
                return await self.async_step_p1p2_map()
            return await self.async_step_model()
        return self._show_user_form({})

    def _suggested_source(self) -> str:
        """#512: a bridge and no ESPAltherma -> suggest the bridge."""
        if self.hass.states.get(SOURCE_SENSOR_ENTITY) is not None:
            return SOURCE_TYPE_MONOLITHIC
        if len(_p1.detect(self.hass).mapping) >= len(_p1.CRITICAL_ROLES):
            return SOURCE_TYPE_P1P2
        return SOURCE_TYPE_MONOLITHIC

    async def async_step_p1p2_map(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """#512: which bridge entity holds which value (detected, editable)."""
        errors: dict[str, str] = {}
        det = _p1.detect(self.hass, self._data.get(CONF_P1P2_PREFIX))
        current = dict(self._data.get(CONF_P1P2_MAP) or det.mapping)
        if user_input is not None:
            mapping, errors = _p1.validate(self.hass, user_input)
            if not errors:
                # The submitted roles identify the user's selected bridge;
                # the initial discovery may have suggested another installation.
                selected = _p1.selected_bridge(self.hass, mapping)
                extra = {k: v for k, v in selected.mapping.items() if k not in _p1.FORM_ROLES}
                self._data[CONF_P1P2_MAP] = {**extra, **mapping}
                self._data[CONF_P1P2_PREFIX] = selected.prefix
                return await self.async_step_model()
            current = {k: str(v) for k, v in user_input.items() if v}
        return self.async_show_form(
            step_id="p1p2_map",
            data_schema=_p1.schema(current),
            errors=errors,
            description_placeholders={
                "prefix": det.prefix or "—",
                "found": str(len(det.mapping)),
                "preview": _p1.preview(self.hass, current),
            },
        )

    def _show_user_form(self, errors: dict[str, str]) -> ConfigFlowResult:
        current_model = self._data.get("model", "")
        unit_code = detected_unit_model(self.hass)
        if unit_code and resolve_setup_text(unit_code, existing=self._existing_model()).kind == "legacy_only":
            unit_code = ""
        # An empty field means the basic profile; a raw default ("basisprofiel")
        # showed as the key itself because the field accepts typed codes.
        # #522: the code ESPAltherma reports fills the field (resolved on submit).
        if current_model:
            family_key = vol.Optional("family", default=family_for_model(current_model))
        elif unit_code:
            family_key = vol.Optional("family", default=unit_code)
        else:
            family_key = vol.Optional("family")
        schema = vol.Schema({
            family_key: _FAMILY_SELECTOR,
            vol.Optional(
                "source_type",
                default=self._data.get(CONF_SOURCE_TYPE) or self._suggested_source(),
            ): _SOURCE_TYPE_SELECTOR,
        }, extra=vol.ALLOW_EXTRA)
        # v1.20.0 #281 GAP-7: show what ESPAltherma sources are detected.
        _mono = self.hass.states.get(SOURCE_SENSOR_ENTITY)
        _mono_found = "yes" if _mono is not None else "no"
        _v2_count = 0
        try:
            from .engine.espaltherma_v2.discovery import (
                build_slug_index as _v2_idx,
            )
            _v2_count = len(_v2_idx(self.hass))
        except Exception as _disc_exc:  # R580: log loud, never silent
            # Discovery must never brick the config flow. But per R580 we
            # must NOT hide the failure: a broken discovery means the user
            # sees v2_count=0 and could wrongly pick "monolithic". Log at
            # WARNING so HA logs reveal the cause.
            _LOGGER.warning(
                "ESPAltherma v2 discovery failed (%s: %s); user form "
                "will show v2_count=0",
                type(_disc_exc).__name__, _disc_exc,
            )
            _v2_count = 0
        _p1p2_count = len(_p1.detect(self.hass).mapping)
        _suggest = "monolithic" if _mono_found == "yes" else (
            "individual" if _v2_count > 0 else (
                SOURCE_TYPE_P1P2 if _p1p2_count >= len(_p1.CRITICAL_ROLES) else "auto"
            )
        )
        return self.async_show_form(
            step_id="user",
            data_schema=schema,
            errors=errors,
            description_placeholders={
                "code": self._model_hint.get("code", ""),
                "series": self._model_hint.get("series", ""),
                "mono_found": _mono_found,
                "v2_count": str(_v2_count),
                "p1p2_count": str(_p1p2_count),
                "suggestion": _suggest,
                "unit_model": unit_code or "—",
            },
        )

    async def async_step_individual_prefix(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """#281: prompt for ESPAltherma v2 entity prefix."""
        if user_input is not None:
            prefix = (
                user_input.get(CONF_INDIVIDUAL_PREFIX)
                or DEFAULT_INDIVIDUAL_PREFIX
            )
            self._data[CONF_INDIVIDUAL_PREFIX] = prefix
            return await self.async_step_individual_review()
        current = self._data.get(
            CONF_INDIVIDUAL_PREFIX, DEFAULT_INDIVIDUAL_PREFIX
        )
        schema = vol.Schema({
            vol.Optional("individual_prefix", default=current): str,
        }, extra=vol.ALLOW_EXTRA)
        return self.async_show_form(
            step_id="individual_prefix", data_schema=schema
        )

    async def async_step_individual_review(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """#281: review matched/missing entities, then continue to model."""
        if user_input is not None:
            return await self.async_step_model()
        prefix = self._data.get(
            CONF_INDIVIDUAL_PREFIX, DEFAULT_INDIVIDUAL_PREFIX
        )
        result = resolve_attrs(self.hass, prefix=prefix)
        total = len(REQUIRED_ATTRIBUTES)
        matched = total - len(result.missing_required)
        missing_block = ""
        if result.missing_required:
            missing_block = "\n\n**Missing:** " + ", ".join(
                f"`{m}`" for m in result.missing_required
            )
        collision_block = ""
        if result.collisions:
            collision_block = "\n\n**Collisions:** " + ", ".join(
                f"`{s}`" for s in result.collisions
            )
        return self.async_show_form(
            step_id="individual_review",
            data_schema=vol.Schema({}, extra=vol.ALLOW_EXTRA),
            description_placeholders={
                "matched": str(matched),
                "total": str(total),
                "discovered": str(result.discovered_count),
                "missing_block": missing_block,
                "collision_block": collision_block,
            },
        )

    async def async_step_model(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        errors: dict[str, str] = {}
        existing = self._existing_model()
        if user_input is not None:
            model = setup_model_key(user_input.get("model", self._selected_model or MODEL_BASISPROFIEL), existing=existing)
            if model is None:
                if self._selected_family in (MODEL_BASISPROFIEL, MODEL_CUSTOM):
                    return self._show_user_form({"family": "model_unavailable"})
                user_input = None
                errors["model"] = "model_unavailable"
            else:
                user_input = {**user_input, "model": model}
        missing_list: list[str] = []
        # v1.20.0 (#281): skip monolithic probe for individual mode AND
        # auto mode when no monolithic entity exists (GAP-1).
        _st = self._data.get(CONF_SOURCE_TYPE, SOURCE_TYPE_MONOLITHIC)
        _is_individual = _st in (SOURCE_TYPE_INDIVIDUAL, SOURCE_TYPE_P1P2)
        if not _is_individual and _st == SOURCE_TYPE_AUTO and user_input is not None:
            # Resolve auto only after the user chose a source. The default may
            # be absent while a renamed monolithic sensor is selected on this form.
            _mono_eid = (
                (user_input or {}).get("source_sensor")
                or SOURCE_SENSOR_ENTITY
            )
            if self.hass.states.get(_mono_eid) is None:
                _is_individual = True
                self._data[CONF_SOURCE_TYPE] = SOURCE_TYPE_INDIVIDUAL
        if user_input is not None and _is_individual:
            self._data.update(user_input)
            self._data["attribute_mode"] = ATTRIBUTE_MODE_AUTO
            if user_input["model"] == MODEL_CUSTOM:
                return await self.async_step_model_custom_info()
            return await self.async_step_attributes()
        if user_input is not None:
            entity_id = user_input["source_sensor"]
            state = self.hass.states.get(entity_id)
            mode = user_input.get("attribute_mode", ATTRIBUTE_MODE_AUTO)
            if state is None:
                errors["source_sensor"] = "entity_not_found"
            elif mode == ATTRIBUTE_MODE_MANUAL:
                self._data.update(user_input)
                self._data["attribute_mode"] = ATTRIBUTE_MODE_MANUAL
                if user_input["model"] == MODEL_CUSTOM:
                    return await self.async_step_model_custom_info()
                return await self.async_step_map_attributes()
            else:
                available = set(state.attributes.keys())
                missing_exact = missing_required(state.attributes)
                if not missing_exact:
                    self._data.update(user_input)
                    self._data["attribute_mode"] = ATTRIBUTE_MODE_AUTO
                    if user_input["model"] == MODEL_CUSTOM:
                        return await self.async_step_model_custom_info()
                    return await self.async_step_attributes()
                # Smart fallback (issue #51, Laag 1-3)
                smart_map: dict[str, str] = {}
                for canonical in REQUIRED_ATTRIBUTES:
                    m = resolve_canonical(canonical, available)
                    if m.actual_key is not None:
                        smart_map[canonical] = m.actual_key
                if len(smart_map) >= 3:
                    self._data.update(user_input)
                    self._data["attribute_mode"] = ATTRIBUTE_MODE_AUTO
                    self._data["attribute_map"] = smart_map
                    self._data["_smart_available"] = sorted(available)
                    return await self.async_step_diagnose()
                _LOGGER.warning("Missing required attrs: %s", missing_exact)
                errors["source_sensor"] = "missing_attributes"
                missing_list = missing_exact
        schema_dict: dict[Any, Any] = {} if _st == SOURCE_TYPE_P1P2 else {
            vol.Required(
                "source_sensor",
                default=self._data.get("source_sensor", SOURCE_SENSOR_ENTITY),
            ): _ENTITY_SELECTOR,
        }
        if self._selected_family not in (MODEL_BASISPROFIEL, MODEL_CUSTOM):
            fam_models = setup_models(self._selected_family, existing=existing)
            default_model = self._selected_model
            if not default_model or default_model not in fam_models:
                default_model = fam_models[0] if fam_models else MODEL_BASISPROFIEL
            # #435: an ambiguous indoor code offers only its outdoor units
            only = [
                m for m in self._model_candidates
                if m in fam_models
            ]
            if only:  # the typed code's outdoor unit (or the first candidate)
                default_model = only[0]
            schema_dict[vol.Required("model", default=default_model)] = _build_model_selector(
                self._selected_family, only=only or None, existing=existing,
            )
        if _st != SOURCE_TYPE_P1P2:  # the bridge map replaces attribute mapping
            schema_dict[vol.Required(
                "attribute_mode",
                default=self._data.get("attribute_mode", ATTRIBUTE_MODE_AUTO),
            )] = _ATTRIBUTE_MODE_SELECTOR
        schema = vol.Schema(schema_dict, extra=vol.ALLOW_EXTRA)
        return self.async_show_form(
            # #533: the P1/P2 bridge has its own texts (no ESPAltherma sensor)
            step_id="model_p1p2" if _st == SOURCE_TYPE_P1P2 else "model",
            data_schema=schema,
            errors=errors,
            description_placeholders={
                "missing_list": (
                    "\n".join("\u2022 " + m for m in missing_list)
                    if missing_list else "—"
                ),
            },
        )

    async def async_step_model_p1p2(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        """#533: the model step as shown for the P1/P2 bridge (same handling)."""
        return await self.async_step_model(user_input)

    async def async_step_diagnose(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        """Show smart-import diagnostic report (issue #51, Laag 4+5)."""
        _is_individual = (
            self._data.get(CONF_SOURCE_TYPE) == SOURCE_TYPE_INDIVIDUAL
        )
        if _is_individual:
            # v1.20.0 (#281): resolve via v2 individual entities.
            _prefix = self._data.get(
                CONF_INDIVIDUAL_PREFIX, DEFAULT_INDIVIDUAL_PREFIX
            )
            _res = resolve_attrs(self.hass, prefix=_prefix)
            attrs: dict[str, Any] = dict(_res.attrs)
            available = set(attrs.keys())
        else:
            source_id = self._data.get(
                "source_sensor", SOURCE_SENSOR_ENTITY
            )
            state = self.hass.states.get(source_id) if source_id else None
            available = set(self._data.get("_smart_available") or [])
            attrs = dict(state.attributes) if state is not None else {}
        report = build_diagnostic(
            canonicals=tuple(REQUIRED_ATTRIBUTES),
            available=available,
            attrs=attrs,
        )
        if user_input is not None:
            # Drop internal key before finalize (defensive, mirrors _bad_attrs)
            self._data.pop("_smart_available", None)
            if self._data.get("model") == MODEL_CUSTOM:
                return await self.async_step_model_custom_info()
            return await self.async_step_attributes()
        lines: list[str] = []
        for m in report.matches:
            kind = m.kind.upper().ljust(7)
            target = m.actual_key or "-"
            lines.append(f"{m.canonical}  [{kind}]  {target}")
        report_text = "\n".join(lines) if lines else "—"
        warnings_text = "\n".join(report.warnings) if report.warnings else "—"
        return self.async_show_form(
            step_id="diagnose",
            data_schema=vol.Schema({}),
            description_placeholders={
                "report_lines": report_text,
                "warnings": warnings_text,
                "missing_count": str(len(report.missing)),
            },
        )

    async def async_step_model_custom_info(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Page A (issue #54): custom heat pump identity + optional spec JSON."""
        errors: dict[str, str] = {}
        last_raw = ""
        if user_input is not None:
            last_raw = (user_input.get("custom_datasheet_json") or "").strip()
            if not last_raw:
                self._data["custom_datasheet"] = None
                return await self.async_step_attribute_mapping()
            try:
                parsed = json.loads(last_raw)
            except (ValueError, RecursionError):
                errors["custom_datasheet_json"] = "invalid_json"
            else:
                spec, spec_errs = validate_spec(parsed)
                if spec_errs:
                    _LOGGER.warning(
                        "Invalid custom datasheet spec: %s", spec_errs
                    )
                    errors["custom_datasheet_json"] = "invalid_spec"
                else:
                    self._data["custom_datasheet"] = spec
                    return await self.async_step_attribute_mapping()
        schema = vol.Schema({
            vol.Optional(
                "custom_datasheet_json",
                default=last_raw,
            ): selector.TextSelector(
                selector.TextSelectorConfig(multiline=True)
            ),
        })
        return self.async_show_form(
            step_id="model_custom_info",
            data_schema=schema,
            errors=errors,
            description_placeholders={
                "spec_example_min": _SPEC_EXAMPLE_MIN,
                "spec_example_full": _SPEC_EXAMPLE_FULL,
            },
        )

    async def async_step_attribute_mapping(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Page B (issue #54): choose JSON (advanced) vs manual per-attribute."""
        if user_input is not None:
            mode = user_input.get("mapping_mode", "json")
            if mode == "manual":
                return await self.async_step_map_attributes()
            return await self.async_step_attribute_mapping_advanced()
        schema = vol.Schema({
            vol.Required(
                "mapping_mode",
                default="json",
            ): _MAPPING_MODE_SELECTOR,
        })
        return self.async_show_form(
            step_id="attribute_mapping",
            data_schema=schema,
        )

    async def async_step_model_custom(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Deprecated redirect to attribute_mapping_advanced (issue #54, commit 4)."""
        return await self.async_step_attribute_mapping_advanced(user_input)

    async def async_step_attribute_mapping_advanced(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Page C (issue #54): advanced JSON attribute map (renamed from model_custom)."""
        errors: dict[str, str] = {}
        if user_input is not None:
            raw = user_input.get("custom_attribute_map") or ""
            try:
                mapping = json.loads(raw) if raw else None
                if mapping is not None and not isinstance(mapping, dict):
                    raise ValueError("not a dict")
            except (ValueError, RecursionError):
                errors["custom_attribute_map"] = "invalid_json"
            else:
                self._data["custom_attribute_map"] = mapping
                return await self.async_step_attributes()
        schema = vol.Schema({
            vol.Optional(
                "custom_attribute_map",
                default=self._data.get("custom_attribute_map", "") or "",
            ): selector.TextSelector(
                selector.TextSelectorConfig(multiline=True)
            ),
        })
        return self.async_show_form(
            step_id="attribute_mapping_advanced", data_schema=schema, errors=errors
        )

    async def async_step_map_attributes(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        """Manual mapping of required + optional attributes to user's own names."""
        errors: dict[str, str] = {}
        source_id = self._data.get("source_sensor", SOURCE_SENSOR_ENTITY)
        state = self.hass.states.get(source_id) if source_id else None
        available = set(build_compat_view(state.attributes).keys()) if state else set()

        if user_input is not None:
            mapping: dict[str, str] = {}
            bad: list[str] = []
            unmapped: list[str] = []
            for canonical in REQUIRED_ATTRIBUTES:
                user_key = (user_input.get(canonical) or "").strip()
                if not user_key:
                    if canonical in available:
                        mapping[canonical] = canonical
                    else:
                        unmapped.append(canonical)
                    continue
                if user_key not in available:
                    bad.append(user_key)
                    continue
                mapping[canonical] = user_key
            for canonical in OPTIONAL_ATTRIBUTES:
                user_key = (user_input.get(canonical) or "").strip()
                if not user_key:
                    continue
                if user_key not in available:
                    bad.append(user_key)
                    continue
                mapping[canonical] = user_key
            if bad:
                errors["base"] = "attribute_not_found"
                self._data["_bad_attrs"] = bad
            elif unmapped:
                errors["base"] = "required_attrs_unmapped"
                self._data["_bad_attrs"] = unmapped
            else:
                self._data["attribute_map"] = mapping
                self._data["attribute_mode"] = ATTRIBUTE_MODE_MANUAL
                return await self.async_step_attributes()

        existing = self._data.get("attribute_map") or {}
        reversed_existing = dict(existing)
        fields: dict[Any, Any] = {}
        for canonical in REQUIRED_ATTRIBUTES + OPTIONAL_ATTRIBUTES:
            default = reversed_existing.get(canonical, "") or ""
            fields[vol.Optional(canonical, default=default)] = selector.TextSelector(
                selector.TextSelectorConfig()
            )
        return self.async_show_form(
            step_id="map_attributes",
            data_schema=vol.Schema(fields),
            errors=errors,
            description_placeholders={
                "available_count": str(len(available)),
                "available_list": (
                    ", ".join(sorted(available)[:40])
                    if available else "—"
                ),
                "bad_list": (
                    ", ".join(self._data.pop("_bad_attrs", [])) or "—"
                ),
            },
        )

    async def async_step_attributes(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        """Show core attribute status. Warning-only, does not block."""
        if user_input is not None:
            return await self.async_step_cycle()

        _is_individual = (
            self._data.get(CONF_SOURCE_TYPE) == SOURCE_TYPE_INDIVIDUAL
        )
        model = self._data.get("model") or MODEL_BASISPROFIEL

        present: list[str] = []
        hint_attrs: dict[str, Any] = {}   # what the hybrid hint looks at
        missing: list[str] = []
        if self._data.get(CONF_SOURCE_TYPE) == SOURCE_TYPE_P1P2:
            # #512: the saved bridge map, translated like every tick
            _p = p1p2_resolve(
                self._data.get(CONF_P1P2_MAP) or {},
                lambda eid: getattr(self.hass.states.get(eid), "state", None),
            )
            expected = [a for a in REQUIRED_ATTRIBUTES if a not in P1P2_NOT_PUBLISHED]
            missing = list(_p.missing_required)
            present = [a for a in expected if a not in missing]
            hint_attrs = dict(_p.attrs)
        elif _is_individual:
            # v1.20.0 (#281): resolver guarantees the canonical REQUIRED set.
            _prefix = self._data.get(
                CONF_INDIVIDUAL_PREFIX, DEFAULT_INDIVIDUAL_PREFIX
            )
            _res = resolve_attrs(self.hass, prefix=_prefix)
            normalized = dict(_res.attrs)
            hint_attrs = normalized
            expected = list(REQUIRED_ATTRIBUTES)
            for key in expected:
                if normalized.get(key) is None:
                    missing.append(key)
                else:
                    present.append(key)
        else:
            source_id = (
                self._data.get("source_sensor")
                or self._options.get("source_sensor")
            )
            cmap = self._data.get("custom_attribute_map") or {}
            state = self.hass.states.get(source_id) if source_id else None
            expected = expected_attributes(model)
            if state is None:
                missing = list(expected)
            else:
                compat_attrs = build_compat_view(state.attributes)
                hint_attrs = dict(compat_attrs)
                normalized = {cmap.get(k, k): v for k, v in compat_attrs.items()}
                for key in expected:
                    if normalized.get(key) is None:
                        missing.append(key)
                    else:
                        present.append(key)

        # Hybrid (EVLQ) hint — issue #218 (Block 3B)
        hybrid_hint = ""
        if _is_hybrid_model(model):
            if not _hybrid_attrs_present(hint_attrs):
                hybrid_hint = (
                    "\u26a0\ufe0f Hybrid model detected, but neither "
                    "'Boiler Operation Demand' nor 'Boiler DHW Demand' was found "
                    "on the source sensor. Boiler-cycle detection will be inactive "
                    "until those attributes are exposed (see ESPAltherma "
                    "ALTHERMA(HYBRID).h). Setup can continue."
                )

        return self.async_show_form(
            step_id="attributes",
            data_schema=vol.Schema({}, extra=vol.ALLOW_EXTRA),
            description_placeholders={
                "present": str(len(present)),
                "total": str(len(expected)),
                "missing_list": (
                    "\n".join(f"\u2022 {m}" for m in missing)
                    if missing else "—"
                ),
                "present_list": (
                    "\n".join(f"\u2022 {m}" for m in present)
                    if present else "—"
                ),
                "hybrid_hint": hybrid_hint,
            },
        )

    async def async_step_cycle(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        if user_input is not None:
            self._options.update(user_input)
            return await self.async_step_pendulum()
        pse_key = vol.Optional("power_sensor_entity")
        pse_val = self._options.get("power_sensor_entity")
        if pse_val:
            pse_key = vol.Optional(
                "power_sensor_entity",
                description={"suggested_value": pse_val},
            )
        schema = vol.Schema({
            vol.Required(
                "compressor_rps_threshold",
                default=self._options.get(
                    "compressor_rps_threshold",
                    DEFAULT_COMPRESSOR_RPS_THRESHOLD,
                ),
            ): _num(0, 100, 1, "rps"),
            pse_key: selector.EntitySelector(
                # #435: a power sensor (W / kW), not an energy meter (kWh)
                selector.EntitySelectorConfig(domain="sensor", device_class="power")
            ),
            vol.Optional(
                "indoor_temp_sensor",
                description={
                    # P1/P2: the bridge's room temperature is offered (#533)
                    "suggested_value": self._options.get(
                        "indoor_temp_sensor"
                    ) or _p1.room_entity(self._data)
                },
            ): selector.EntitySelector(
                selector.EntitySelectorConfig(domain="sensor")
            ),
            vol.Optional(
                "room_setpoint_entity",
                description={"suggested_value": self._options.get("room_setpoint_entity")},
            ): selector.EntitySelector(
                selector.EntitySelectorConfig(domain=["climate", "input_number", "number", "sensor"])
            ),
            vol.Optional(
                CONF_ROOM_SETPOINT_C,
                description={"suggested_value": self._options.get(CONF_ROOM_SETPOINT_C)},
            ): _num(5, 35, 0.5, "°C"),
            vol.Required(
                "fallback_power_threshold_w",
                default=self._options.get(
                    "fallback_power_threshold_w",
                    DEFAULT_FALLBACK_POWER_THRESHOLD_W,
                ),
            ): _num(0, 10000, 10, "W"),
        })
        return self.async_show_form(step_id="cycle", data_schema=schema)

    async def async_step_pendulum(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        if user_input is not None:
            self._options.update(user_input)
            return await self.async_step_quality()
        schema = vol.Schema({
            vol.Required(
                "short_run_threshold_min",
                default=self._options.get(
                    "short_run_threshold_min", DEFAULT_SHORT_RUN_MIN
                ),
            ): _num(1, 240, 1, "min"),
            vol.Required(
                "short_off_threshold_min",
                default=self._options.get(
                    "short_off_threshold_min", DEFAULT_SHORT_OFF_MIN
                ),
            ): _num(1, 120, 1, "min"),
            vol.Required(
                "short_cycling_window_min",
                default=self._options.get(
                    "short_cycling_window_min", DEFAULT_SHORT_CYCLING_WINDOW_MIN
                ),
            ): _num(5, 360, 5, "min"),
            vol.Required(
                "short_cycling_min_cycles",
                default=self._options.get(
                    "short_cycling_min_cycles", DEFAULT_SHORT_CYCLING_MIN_CYCLES
                ),
            ): _num(1, 20, 1),
            vol.Required(
                "pendulum_cycles_per_day",
                default=self._options.get(
                    "pendulum_cycles_per_day", DEFAULT_PENDULUM_CPD
                ),
            ): _num(1, 200, 1),
            vol.Required(
                "dhw_pendulum_cycles_per_hour",
                default=self._options.get(
                    "dhw_pendulum_cycles_per_hour", DEFAULT_DHW_PENDULUM_CPH
                ),
            ): _num(1, 20, 1),
        })
        return self.async_show_form(step_id="pendulum", data_schema=schema)

    async def async_step_quality(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        if user_input is not None:
            self._options.update(user_input)
            return await self.async_step_notifications()
        schema = vol.Schema({
            vol.Required(
                "good_run_threshold_min",
                default=self._options.get(
                    "good_run_threshold_min", DEFAULT_GOOD_RUN_MIN
                ),
            ): _num(1, 240, 1, "min"),
            vol.Required(
                "good_dt_threshold_k",
                default=self._options.get(
                    "good_dt_threshold_k", DEFAULT_GOOD_DT_K
                ),
            ): _num(0.0, 20.0, 0.5, "K"),
            vol.Required(
                "good_off_threshold_min",
                default=self._options.get(
                    "good_off_threshold_min", DEFAULT_GOOD_OFF_MIN
                ),
            ): _num(1, 240, 1, "min"),
            vol.Required(
                "target_cycles_per_day",
                default=self._options.get(
                    "target_cycles_per_day", DEFAULT_TARGET_CYCLES_PER_DAY
                ),
            ): _num(1, 100, 1),
            # v1.20.1 #289: legionella BUH exemption toggle. Optional
            # so pre-v1.20.1 installs (no key in options) keep the new
            # default (waived=True). Users who want strict tracking
            # (still penalize legionella BUH) can disable.
            vol.Optional(
                "buh_penalty_legionella_waived",
                default=self._options.get(
                    "buh_penalty_legionella_waived", True
                ),
            ): bool,
        })
        return self.async_show_form(step_id="quality", data_schema=schema)

    async def async_step_notifications(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        if user_input is not None:
            if "notify_service" in user_input:
                user_input["notify_service"] = _flatten_notify_choice(
                    user_input["notify_service"]
                )
            self._options.update(user_input)
            return await self.async_step_finalize()
        _current_ns = (
            self._options.get("notify_service") or DEFAULT_NOTIFY_SERVICE
        )
        _default_ns = _default_notify_choice(self.hass, _current_ns)
        if _default_ns is not None:
            _ns_key = vol.Optional(
                "notify_service", default=_default_ns
            )
        else:
            _ns_key = vol.Optional("notify_service")
        schema = vol.Schema({
            vol.Required(
                "persistent_enabled",
                default=self._options.get(
                    "persistent_enabled", DEFAULT_PERSISTENT_ENABLED
                ),
            ): bool,
            _ns_key: _build_notify_selector(self.hass),
            vol.Required(
                "quiet_hours_enabled",
                default=self._options.get(
                    "quiet_hours_enabled", DEFAULT_QUIET_HOURS_ENABLED
                ),
            ): bool,
            conditional_field(
                "quiet_hours_start", visible={"field": "quiet_hours_enabled", "value": True},
                default=self._options.get(
                    "quiet_hours_start", DEFAULT_QUIET_HOURS_START
                ),
            ): str,
            conditional_field(
                "quiet_hours_end", visible={"field": "quiet_hours_enabled", "value": True},
                default=self._options.get(
                    "quiet_hours_end", DEFAULT_QUIET_HOURS_END
                ),
            ): str,
        })
        return self.async_show_form(
            step_id="notifications", data_schema=schema
        )

    async def async_step_finalize(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        if user_input is not None:
            if self._reconfigure_entry is not None:
                return await self._update_and_abort(
                    self._reconfigure_entry,
                    data_updates=self._data,
                    title=_title_update(self._reconfigure_entry, self._data),
                    options=self._options,
                    reason="reconfigure_successful",
                )
            identity = _source_identity(self._data)
            if self._source_in_use(identity):
                return self.async_abort(reason="already_configured")
            if identity is not None:
                await self.async_set_unique_id(identity)
                self._abort_if_unique_id_configured()
            return self.async_create_entry(
                title=entry_title(self._data),
                data=self._data,
                options=self._options,
            )
        return self.async_show_form(
            step_id="finalize",
            data_schema=vol.Schema({}, extra=vol.ALLOW_EXTRA),
            description_placeholders={
                "model": model_display(str(self._data.get("model", "?"))),
                "source": _p1.source_label(self._data),
            },
        )

    # ---------- reconfigure menu ----------

    async def async_step_reconfigure(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        return self.async_show_menu(
            step_id="reconfigure",
            menu_options=["reconfigure_basic", "reconfigure_full"],
        )

    async def async_step_reconfigure_basic(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        entry = self._get_reconfigure_entry()
        errors: dict[str, str] = {}
        stored = entry.data.get("model", MODEL_EPRA12EAV3)
        if user_input is not None and "model" in user_input:
            model = setup_model_key(user_input["model"], existing=stored)
            if model is None:
                user_input = None
                errors["model"] = "model_unavailable"
            else:
                user_input = {**user_input, "model": model}
        # v1.20.0 #281 GAP-6: skip source_sensor probe when not monolithic.
        _cur_st = dict(entry.data or {}).get(
            CONF_SOURCE_TYPE, SOURCE_TYPE_MONOLITHIC
        )
        _new_st = (
            (user_input or {}).get(CONF_SOURCE_TYPE, _cur_st)
            if user_input is not None
            else _cur_st
        )
        _skip_source_probe = _new_st in (
            SOURCE_TYPE_INDIVIDUAL, SOURCE_TYPE_AUTO, SOURCE_TYPE_P1P2,
        )
        if user_input is not None and _skip_source_probe:
            # individual / auto: no source_sensor validation required.
            merged: dict[str, Any] = dict(entry.data or {})
            merged.update({
                k: v for k, v in dict(user_input).items()
                if k != "source_sensor"
            })
            merged[CONF_SOURCE_TYPE] = _new_st
            # Preserve individual_prefix default when switching to individual.
            if _new_st == SOURCE_TYPE_INDIVIDUAL:
                merged.setdefault(
                    CONF_INDIVIDUAL_PREFIX, DEFAULT_INDIVIDUAL_PREFIX
                )
            return await self._update_and_abort(
                entry,
                data_updates=merged,
                title=_title_update(entry, merged),
                reason="reconfigure_successful",
            )
        if user_input is not None:
            entity_id = user_input["source_sensor"]
            state = self.hass.states.get(entity_id)
            if state is None:
                errors["source_sensor"] = "entity_not_found"
            elif state.state in ("unavailable", "unknown"):
                _LOGGER.warning(
                    "Reconfigure: source %s is %s (last_changed=%s) - retry when back online",
                    entity_id, state.state, state.last_changed,
                )
                errors["source_sensor"] = "source_offline"
            elif not state.attributes:
                _LOGGER.warning(
                    "Reconfigure: source %s has empty attributes (state=%s, last_updated=%s)",
                    entity_id, state.state, state.last_updated,
                )
                errors["source_sensor"] = "source_empty"
            else:
                missing = missing_required(state.attributes)
                if missing:
                    _LOGGER.warning(
                        "Reconfigure missing attrs: %s (state has %d attrs, last_updated=%s)",
                        missing, len(state.attributes), state.last_updated,
                    )
                    errors["source_sensor"] = "missing_attributes"
                else:
                    # Issue #218 (Block 3B.2): detect HP↔Hybrid transitions.
                    # Both paths succeed; only the info message differs.
                    _entry_data: dict[str, Any] = dict(entry.data or {})
                    _old_model = _entry_data.get("model", "")
                    _new_model = user_input.get("model", "")
                    _was_hybrid = _is_hybrid_model(_old_model)
                    _is_hybrid = _is_hybrid_model(_new_model)
                    if _was_hybrid != _is_hybrid:
                        _reason = "reconfigure_hybrid_change"
                    else:
                        _reason = "reconfigure_successful"
                    return await self._update_and_abort(
                        entry,
                        data_updates=dict(user_input),
                        title=_title_update(entry, {**_entry_data, **user_input}),
                        reason=_reason,
                    )
        current: dict[str, Any] = dict(entry.data or {})
        schema = vol.Schema({
            vol.Required(
                "source_sensor",
                default=current.get(
                    "source_sensor", SOURCE_SENSOR_ENTITY
                ),
            ): _ENTITY_SELECTOR,
            vol.Required(
                "model",
                default=current.get("model", MODEL_EPRA12EAV3),
            ): _build_model_selector(None, existing=stored),
        })
        return self.async_show_form(
            step_id="reconfigure_basic", data_schema=schema, errors=errors
        )

    async def async_step_reconfigure_full(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        entry = self._get_reconfigure_entry()
        self._reconfigure_entry = entry
        self._data = dict(entry.data)
        self._options = dict(entry.options or {})
        self._selected_family = family_for_model(self._data.get("model", ""))
        self._selected_model = self._data.get("model", "")
        return await self.async_step_user()

    @staticmethod
    @callback
    def async_get_options_flow(config_entry: ConfigEntry) -> OptionsFlow:
        return DaikinCycleMLOptionsFlow()


# Blocked is a ValueError. The preferences live in SQLite.
_CONTROL_ERRORS = (ValueError, KeyError, TypeError, OSError, OverflowError, sqlite3.Error)


class DaikinCycleMLOptionsFlow(_OPTIONS_FLOW_BASE):
    """Menu-driven options editor (batch 18)."""

    async def async_step_init(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        return self.async_show_menu(
            step_id="init",
            menu_options=[
                "device",
                "pendulum",
                "quality_ml",
                "notifications",
                "advanced",
                "cop_calc",
                "model_profile",
                *(["trim_settings"] if self.config_entry.data.get(CONF_SOURCE_TYPE) == SOURCE_TYPE_P1P2 else []),
                "home_profile",
                "energy",
                "emhass",
                "controllers",
                "offset_shadow",
                "test_notification",
                "test_all_notifications",
            ],
        )

    async def async_step_offset_shadow(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        """Explicit opt-in to a passive comparison, never a controller connection."""
        from . import native_offset_shadow as shadow

        entry = self.config_entry
        current = entry.options.get(shadow.KEY, {})
        if not isinstance(current, dict):
            current = {}
        errors = {}
        if user_input is not None:
            options = dict(entry.options)
            if not user_input.get("enabled"):
                options.pop(shadow.KEY, None)
                return self.async_create_entry(title="", data=options)
            try:
                if user_input.get("same_pump") is not True:
                    raise ValueError("explicit association required")
                shadow.curve_from(user_input)
                route = shadow.bind(self.hass, entry, user_input.get("target", ""))
                if route is None:
                    raise ValueError("missing exact source")
                options[shadow.KEY] = {"enabled": True, "target": route.target, "signature": route.signature,
                                       **{key: float(user_input[key]) for key in shadow.FIELDS}}
                return self.async_create_entry(title="", data=options)
            except (ValueError, KeyError, TypeError, OverflowError):
                errors["base"] = "offset_shadow_inputs"
        current = {**current, **(user_input or {})}
        fields: dict[Any, Any] = {
            vol.Required("enabled", default=bool(current.get("enabled"))): bool,
            vol.Required("same_pump", default=False): bool,
        }
        def optional(key: str) -> Any:
            return vol.Optional(key, default=current[key]) if key in current else vol.Optional(key)
        fields[optional("target")] = selector.EntitySelector(selector.EntitySelectorConfig(domain="number", integration="daikin_onecta"))
        for key in shadow.FIELDS:
            fields[optional(key)] = vol.Coerce(float)
        state, correlated, unconfirmed = shadow.status(self.hass, entry)
        labels = await self._pairing_labels("offset_shadow_")
        return self.async_show_form(step_id="offset_shadow", data_schema=vol.Schema(fields), errors=errors,
                                    description_placeholders={"correlated": str(correlated), "unconfirmed": str(unconfirmed),
                                                              "status": labels.get(state, state)})

    async def _controller_lines(self, *groups: str) -> dict[str, str]:
        """Main, backup and last adapter of each group with their connection (#1527)."""
        from . import native_controllers as nc

        text = await self._pairing_labels("")
        saved = await nc.connections(self.hass, self.config_entry)
        try:
            orders = await nc.orders(self.config_entry)
            note = ""
        except _CONTROL_ERRORS:
            orders = dict.fromkeys(nc.FUNCTIONS, (list(nc.NAMES), False, True))
            note = text["controller_offline"]
        out = {"note": note}
        for group in groups:
            order, mixed, auto = orders[group]
            # Only the adapters of this home: the first of those is the main controller (#1653).
            here = nc.present(self.hass, self.config_entry, saved, group)
            found = [backend for backend in order if backend in here]
            if auto:        # what is connected is what DCM uses
                found.sort(key=lambda name: {"controller_connected": 0, "route_review": 1}.get(
                    nc.adapter_status(self.hass, self.config_entry, saved, group, name), 2))
            lines = [f'- **{text["controller_" + place]}: {nc.NAMES[backend]}** · '
                     + text[nc.adapter_status(self.hass, self.config_entry, saved, group, backend)]
                     for place, backend in zip(("main", "backup", "last"), found)]
            if not lines:
                fixed = group == "heating" and nc.fixed_water(self.hass)
                lines = [f'- {text["controller_fixed" if fixed else "controller_none"]}']
            mixed = mixed and len(found) > 1
            if auto and len(found) > 1:
                lines.append(f'- {text["controller_auto"]}')
            out[group] = "\n".join([*lines, *(["", text["controller_mixed"]] if mixed else [])])
            out[group + "_auto"] = "yes" if auto else ""
            out[group + "_found"] = ",".join(found)
            # What this home has comes first; the others keep their place behind it.
            out[group + "_order"] = ",".join([*found, *(name for name in order if name not in found)])
        return out

    async def async_step_controllers(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        """Show who controls what, then offer the changes."""
        from . import native_controllers as nc

        try:
            await nc.refresh(self.config_entry)
        except _CONTROL_ERRORS:
            pass        # still starting: show what is known
        lines = await self._controller_lines(*nc.FUNCTIONS)
        saved = await nc.connections(self.hass, self.config_entry)
        return self.async_show_menu(
            step_id="controllers",
            # With one adapter there is nothing to choose.
            menu_options=[*("controllers_" + group for group in nc.FUNCTIONS if "," in lines[group + "_found"]),
                          "native_pairing",
                          *(["controllers_remove"] if saved else [])],
            description_placeholders={key: lines[key] for key in (*nc.FUNCTIONS, "note")},
        )

    async def _choose_controllers(self, group: str, user_input: dict[str, Any] | None) -> ConfigFlowResult:
        from . import native_controllers as nc

        errors = {}
        if user_input is not None:
            try:
                await nc.choose(self.config_entry, group, user_input["main"], user_input.get("backup", ""))
                return await self.async_step_controllers()
            except _CONTROL_ERRORS as err:
                errors["base"] = {"same_controller": "controllers_same", "stop_unattended_first": "controllers_in_use",
                                  "imported_functions": "controllers_imported"}.get(str(err), "controllers_failed")
        lines = await self._controller_lines(group)
        order = lines[group + "_order"].split(",")
        found = [name for name in nc.NAMES if name in lines[group + "_found"].split(",")]
        choices = found if len(found) > 1 else list(nc.NAMES)
        chosen = {"main": nc.AUTO if lines[group + "_auto"] else order[0], "backup": order[1], **(user_input or {})}

        def select(options: list[str]) -> selector.SelectSelector:
            return selector.SelectSelector(selector.SelectSelectorConfig(
                translation_key="controller", mode=selector.SelectSelectorMode.DROPDOWN, options=options))

        fields: dict[Any, Any] = {vol.Required("main", default=chosen["main"]): select([nc.AUTO, *choices])}
        if len(choices) > 2:        # with two, the other one is the backup
            fields[vol.Required("backup", default=chosen["backup"])] = select(choices)
        return self.async_show_form(
            step_id="controllers_" + group, errors=errors, last_step=False,
            description_placeholders={"now": lines[group], "note": lines["note"]},
            data_schema=vol.Schema(fields),
        )

    async def async_step_controllers_heating(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        return await self._choose_controllers("heating", user_input)

    async def async_step_controllers_room(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        return await self._choose_controllers("room", user_input)

    async def async_step_controllers_water(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        return await self._choose_controllers("water", user_input)

    async def async_step_controllers_remove(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        """Disconnect one saved controller. Refused while native control uses it."""
        from . import native_controllers as nc
        from . import native_pairing

        errors = {}
        if user_input is not None:
            backend, operation = user_input["route"].split("-", 1)
            try:
                await native_pairing.administer(self.hass, self.config_entry, self.flow_id,
                                                {"action": "remove", "backend": backend, "operation": operation})
                return await self.async_step_controllers()
            except _CONTROL_ERRORS as err:
                errors["base"] = "controllers_in_use" if str(err) == "route_in_use" else "controllers_failed"
        saved = await nc.connections(self.hass, self.config_entry)
        return self.async_show_form(
            step_id="controllers_remove", errors=errors, last_step=False,
            data_schema=vol.Schema({vol.Required("route"): selector.SelectSelector(selector.SelectSelectorConfig(
                translation_key="native_pairing_route", mode=selector.SelectSelectorMode.LIST, options=list(saved)))}),
        )

    _pairing_request: dict[str, Any] | None = None
    _pairing_diagnostic: dict[str, Any] = {}

    _pairing_route: str

    async def async_step_native_pairing(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        """Choose the operation before exposing targets from the registry."""
        from . import native_pairing

        self._pairing_request = None
        if user_input is not None:
            self._pairing_route = user_input["route"]
            return await self.async_step_native_pairing_target(user_input)
        return self.async_show_form(
            step_id="native_pairing", last_step=False,
            data_schema=vol.Schema({
                vol.Required("route"): selector.SelectSelector(selector.SelectSelectorConfig(
                    translation_key="native_pairing_route", mode=selector.SelectSelectorMode.DROPDOWN,
                    # Only what this home has. Without any adapter, show them all.
                    options=[route for route in native_pairing.CHOICES
                             if native_pairing.review_candidates(self.hass, self.config_entry, route)]
                    or list(native_pairing.CHOICES),
                )),
            }),
        )

    async def _pairing_labels(self, kind: str = "route_") -> dict[str, str]:
        from homeassistant.helpers.translation import async_get_translations

        messages = await async_get_translations(self.hass, await own_language(self.hass), "common", [DOMAIN])
        prefix = f"component.{DOMAIN}.common.{kind}"
        return {key.removeprefix(prefix): text for key, text in messages.items() if key.startswith(prefix)}

    async def async_step_native_pairing_target(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        """Show only relevant targets. A blank submission refreshes the preview."""
        from . import native_pairing

        self._pairing_request = None
        backend, operation = self._pairing_route.split("-", 1)
        errors = {}
        labels = await self._pairing_labels()
        rows = native_pairing.review_candidates(self.hass, self.config_entry, self._pairing_route)
        choices = [r["target"] for r in rows if r["selectable"]]
        target = (user_input or {}).get("target")
        if target and user_input:
            match = next((r for r in rows if r["target"] == target), None)
            if not match or target not in choices:
                errors["base"] = "pair_" + (match["reason"] if match else "changed")
            else:
                try:
                    feedback = native_pairing.feedback_for(self.hass, backend, operation, target, entry_id=self.config_entry.entry_id)
                    if user_input.get("feedback", feedback) != feedback:
                        raise ValueError("feedback changed")
                    pick = {"backend": backend, "operation": operation, "target": target, "feedback": feedback}
                    view = await native_pairing.administer(
                        self.hass, self.config_entry, self.flow_id, {"action": "review", **pick},
                    )
                except (ValueError, KeyError, TypeError, OSError, OverflowError) as err:
                    errors["base"] = ("pair_owner" if str(err) == "another_installation_uses_route"
                                      else "native_pairing_unverified")
                else:
                    self._pairing_request = {**pick, "review_token": view["review_token"]}
                    self._pairing_diagnostic = view.get("diagnostic", {})
                    return await self.async_step_native_pairing_confirm()
        lines = []
        for row in rows:
            age = "" if row["age"] is None else f' · {row["age"]:.1f} s'
            reason = row["reason"] + ("_space" if (operation, row["reason"]) == ("space_heating", "missing") else "")
            lines.append(f'- `{row["target"]}` → `{row["feedback"] or "—"}`{age} · {labels[reason]}')
        fields = {}
        if choices:
            fields[vol.Optional("target")] = selector.EntitySelector(
                selector.EntitySelectorConfig(include_entities=choices))
        return self.async_show_form(
            step_id="native_pairing_target", errors=errors, last_step=False, data_schema=vol.Schema(fields),
            description_placeholders={"operation": labels[self._pairing_route.replace("-", "_")],
                                      "preview": "\n".join(lines) or labels["no_control"]},
        )

    async def async_step_native_pairing_confirm(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        """Confirm the physical connection separately from live readback."""
        from . import native_pairing  # noqa: PLC0415

        request = self._pairing_request
        if request is None:
            return self.async_abort(reason="native_pairing_expired")
        errors = {}
        if user_input is not None:
            if user_input["same_physical_pump"] is not True:
                errors["same_physical_pump"] = "native_pairing_confirm_required"
            else:
                try:
                    await native_pairing.administer(self.hass, self.config_entry, self.flow_id,
                        {"action": "confirm", **request, "same_physical_pump": True})
                except (ValueError, KeyError, TypeError, OSError, OverflowError) as err:
                    # #1464: a review that native control still depends on is not replaced.
                    in_use = str(err) == "route_in_use"
                    return self.async_abort(reason="native_pairing_in_use" if in_use else "native_pairing_expired")
                self._pairing_request = None
                self._pairing_diagnostic = {}
                # Pairing lives in its private store; completing this options
                # flow gives HA the unchanged options (no update or reload).
                return self.async_create_entry(title="", data=dict(self.config_entry.options))
        labels = await self._pairing_labels()
        diag = self._pairing_diagnostic
        note = labels[self._pairing_route.replace("-", "_")]
        if diag:
            note += "\n\n" + labels["bridge"].format(
                age="—" if diag["feedback_age_s"] is None else diag["feedback_age_s"],
                budget="—" if diag["budget_age_s"] is None else diag["budget_age_s"], limit=diag["max_age_s"],
                status=labels["waiting" if diag["blockers"] else "review"])
        return self.async_show_form(
            step_id="native_pairing_confirm", errors=errors, last_step=True,
            description_placeholders={"target": request["target"], "feedback": request["feedback"], "note": note},
            data_schema=vol.Schema({vol.Required("same_physical_pump", default=False): selector.BooleanSelector()}),
        )

    _pending_emhass: dict[str, Any] | None = None

    async def async_step_emhass(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        return self.async_show_menu(step_id="emhass", menu_options=["emhass_existing", "emhass_test", "emhass_disconnect"])

    async def _emhass_notice(self, cfg: dict[str, Any]) -> str:
        """Say that plain HTTP is not encrypted. Nothing to say with HTTPS (#1896)."""
        from homeassistant.helpers.translation import async_get_translations
        if cfg["origin"].startswith("https:"):
            return ""
        messages = await async_get_translations(self.hass, await own_language(self.hass), "common", [DOMAIN])
        return messages[f"component.{DOMAIN}.common.emhass_plain_http"]

    async def async_step_emhass_existing(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        entry = self.config_entry
        errors = {}
        if user_input is not None:
            self._pending_emhass = None
            try:
                cfg, diff = await emhass_setup.review(self.hass,entry,user_input)
            except emhass_setup.ERRORS:
                errors["base"]="emhass_shared_failed"
            else:
                self._pending_emhass=cfg
                info=cfg["shared"]
                return self.async_show_form(step_id="emhass_review", data_schema=vol.Schema({}),last_step=True,
                    description_placeholders={"origin":cfg["origin"],"meter":cfg["meter"],"mode":info["mode"],
                        "mapping":json.dumps(info["mapping"]),"changes":diff,"nco":str(info["nco"]), "power":info.get("power", "—"),
                        "notice":await self._emhass_notice(cfg)})
        current=user_input or await emhass_setup.settings(self.hass,entry) or {}
        return self.async_show_form(step_id="emhass_existing", errors=errors,
            data_schema=emhass_setup.shared_form(self.hass,entry,current),last_step=False)

    async def async_step_emhass_review(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        return await self.async_step_emhass_confirm(user_input)

    async def async_step_emhass_test(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        errors = {}
        entry = self.config_entry
        if user_input is not None:
            try:
                self._pending_emhass = await emhass_setup.test_connection(self.hass, entry, user_input)
            except PlanMappingError as err:
                errors[err.field] = "emhass_mapping"
            except emhass_setup.ERRORS:
                errors["base"] = "emhass_failed"
            else:
                return await self.async_step_emhass_confirm()
        current = user_input or await emhass_setup.settings(self.hass, entry) or {}
        return self.async_show_form(step_id="emhass_test", errors=errors,
            data_schema=emhass_setup.form(self.hass, entry, current), last_step=False)

    async def async_step_emhass_confirm(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        cfg = self._pending_emhass
        if not cfg:
            return self.async_abort(reason="emhass_changed")
        if user_input is not None:
            try:
                options = await emhass_setup.save(self.hass, self.config_entry, cfg)
            except emhass_setup.ERRORS:
                return self.async_abort(reason="emhass_changed")
            return self.async_create_entry(title="", data=options)
        return self.async_show_form(step_id="emhass_confirm", data_schema=vol.Schema({}), last_step=True,
            description_placeholders={"origin": cfg["origin"], "meter": cfg["meter"],
                                      "load": str(cfg["load_index"]), "sync": str(cfg["sync"]),
                                      "notice": await self._emhass_notice(cfg)})

    async def async_step_emhass_disconnect(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        if user_input is None:
            return self.async_show_form(step_id="emhass_disconnect", data_schema=vol.Schema({}), last_step=True)
        return self.async_create_entry(title="", data=await emhass_setup.save(self.hass, self.config_entry, None))

    async def async_step_trim_settings(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        """Edit an inert, source-bound copy only. Do not reload or change the entry."""
        from homeassistant.helpers.translation import async_get_translations

        from .native_trim_settings import async_save_settings, async_settings, changes, preview  # noqa: PLC0415

        entry = self.config_entry
        errors = {}
        if user_input is None:
            self._trim = await async_settings(self.hass, entry)
        current = self._trim
        if current is None:
            return self.async_abort(reason="trim_unavailable")
        if user_input is not None:
            if not current.valid(user_input):
                errors["base"] = "trim_limits"
            elif await async_save_settings(self.hass, entry, current, user_input):
                return self.async_create_entry(data=dict(entry.options))
            else:
                return self.async_abort(reason="trim_changed")
        schema = {
            vol.Required(spec.name, default=current.values[spec.name]):
                _num(*spec.grid, unit=spec.unit) if spec.grid else selector.BooleanSelector()
            for spec in current.specs
        }
        lang = await own_language(self.hass)
        messages = await async_get_translations(self.hass, lang, "common", [DOMAIN])
        legacy_mode = messages[f"component.{DOMAIN}.common.trim_legacy_mode_{current.legacy_mode_key}"]
        return self.async_show_form(
            step_id="trim_settings", data_schema=vol.Schema(schema), errors=errors,
            description_placeholders={
                "version": current.version, "revision": str(current.revision), "legacy_mode": legacy_mode,
                "changes": changes(current, messages, await async_get_translations(
                    self.hass, lang, "options", [DOMAIN])),
                **preview(self.hass, entry, current),
            },
        )

    async def async_step_model_profile(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        """#467: the user's own values for the model chosen in setup. They win
        over the datasheet and are used by the whole integration."""
        from .engine import model_profile as mp  # noqa: PLC0415

        entry = self.config_entry
        model = str(entry.data.get("model") or "")
        current = await mp.load(self.hass, entry.entry_id)
        if current["model"] != model:
            current = mp.empty_profile()
        coord = getattr(entry, "runtime_data", None)
        errors: dict[str, str] = {}
        problem = ""
        if user_input is not None:
            fields: dict[str, Any] = {k: user_input[k] for k in ("kw", "rps_min", "rps_max") if k in user_input}
            points = user_input.get("points") or []
            found = mp.validate_edit(
                fields, points, current_fields=current["fields"],
                speed_defaults=getattr(coord, "model_profile_speed_defaults", None),
            )
            if found:
                errors["base"] = "invalid_profile"
                problem = "; ".join(found)
            else:
                new = mp.edit(current, model, fields=fields, points=points)
                await mp.save(self.hass, entry.entry_id, new)
                if coord is not None and hasattr(coord, "async_reload_model_profile"):
                    await coord.async_reload_model_profile()
                return self.async_create_entry(data=dict(entry.options or {}))
        learned = dict(getattr(coord, "rps_learned", None) or {}) if coord is not None else {}
        learned_txt = (f"{learned['rps_min']}–{learned['rps_max']} rps ({learned.get('runs', 0)})"
                       if "rps_min" in learned else f"— ({learned.get('runs', 0)})")
        def num(lo: float, hi: float, step: float, unit: str) -> selector.NumberSelector:
            return selector.NumberSelector(selector.NumberSelectorConfig(
                min=lo, max=hi, step=step, mode=selector.NumberSelectorMode.BOX,
                unit_of_measurement=unit))
        f = current["fields"]
        schema = vol.Schema({
            vol.Optional("kw", description={"suggested_value": f.get("kw")}): num(1, 40, 0.1, "kW"),
            vol.Optional("rps_min", description={"suggested_value": f.get("rps_min")}): num(1, 150, 1, "rps"),
            vol.Optional("rps_max", description={"suggested_value": f.get("rps_max")}): num(5, 200, 1, "rps"),
            vol.Optional("points", description={"suggested_value": current["points"] or None}): selector.ObjectSelector(),
        })
        return self.async_show_form(
            step_id="model_profile", data_schema=schema, errors=errors,
            description_placeholders={"model": model or "—", "learned": learned_txt, "problem": problem},
        )

    def _save(
        self,
        user_input: dict[str, Any],
        *,
        sensor_step: bool = False,
    ) -> ConfigFlowResult:
        # Flatten section() input one level: {section: {k: v}} -> {k: v}
        flat: dict[str, Any] = {}
        for k, v in user_input.items():
            if isinstance(v, dict) and k != "confirmed_fixed_tariff_v1":
                flat.update(v)
            else:
                flat[k] = v
        # v1.20.0 #281 GAP-6: source_type + individual_prefix belong to
        # entry.data (not options) so the coordinator dispatch picks them up.
        _data_keys = {CONF_SOURCE_TYPE, CONF_INDIVIDUAL_PREFIX}
        _source_updates = {k: v for k, v in flat.items() if k in _data_keys}
        for _k in _data_keys:
            flat.pop(_k, None)
        source_changed = False
        if _source_updates:
            try:
                _cur = dict(self.config_entry.data or {})
                _changed = {
                    k: v for k, v in _source_updates.items()
                    if _cur.get(k) != v
                }
                if _changed:
                    source_changed = self.hass.config_entries.async_update_entry(
                        self.config_entry, data={**_cur, **_changed}
                    )
            except (ValueError, AttributeError) as _save_exc:  # R580
                # If the config entry cannot be read, the change was NOT
                # persisted and the coordinator will keep using previous
                # source_type / individual_prefix. R580: log at WARNING,
                # not debug, so the user sees the silent failure in HA logs.
                _LOGGER.warning(
                    "source_type update failed (%s: %s) -- change NOT "
                    "persisted to entry.data; coordinator will keep "
                    "using previous values",
                    type(_save_exc).__name__, _save_exc,
                )
        # #244: only the device step can explicitly clear sensor mappings.
        # Other steps must preserve existing values; the user cannot edit
        # sensors from notifications/pendulum/advanced.
        if sensor_step:
            for key in ("power_sensor_entity", "buh_power_sensor_entity", "cop_sensor_entity", "indoor_temp_sensor",
                        "room_setpoint_entity"):
                flat.setdefault(key, None)
            if CONF_ROOM_SETPOINT_C in (self.config_entry.options or {}):
                flat.setdefault(CONF_ROOM_SETPOINT_C, None)
        current_options = dict(self.config_entry.options or {})
        merged = {**current_options, **flat}
        # HA auto-reloads for changed options, but source-only edits above
        # modify entry.data. The legacy update listener already sees them.
        if source_changed and not NEEDS_MANUAL_RELOAD and merged == current_options:
            self.hass.config_entries.async_schedule_reload(self.config_entry.entry_id)
        return self.async_create_entry(data=merged)

    async def async_step_device(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        if user_input is not None:
            return self._save(user_input, sensor_step=True)
        c: dict[str, Any] = dict(self.config_entry.options or {})
        d: dict[str, Any] = dict(self.config_entry.data or {})
        # a P1/P2 entry has no ESPAltherma source type to choose (#533): its
        # bridge map is changed with Reconfigure
        source_section: dict[Any, Any] = {} if _p1.is_p1p2(d) else {
            vol.Optional("source_type"): section(vol.Schema({
                vol.Required(
                    "source_type",
                    default=d.get(
                        CONF_SOURCE_TYPE, SOURCE_TYPE_MONOLITHIC
                    ),
                ): vol.In(
                    [
                        SOURCE_TYPE_MONOLITHIC,
                        SOURCE_TYPE_INDIVIDUAL,
                        SOURCE_TYPE_AUTO,
                    ]
                ),
                conditional_field(
                    "individual_prefix", visible={"field": "source_type", "operator": "in",
                        "value": [SOURCE_TYPE_INDIVIDUAL, SOURCE_TYPE_AUTO]},
                    default=d.get(
                        CONF_INDIVIDUAL_PREFIX, DEFAULT_INDIVIDUAL_PREFIX
                    ),
                ): str,
            })),
        }
        schema = vol.Schema({
            **source_section,
            vol.Required("sensors"): section(vol.Schema({
                vol.Optional(
                    "power_sensor_entity",
                    description={"suggested_value": c.get("power_sensor_entity")},
                ): selector.EntitySelector(
                    selector.EntitySelectorConfig(
                        domain="sensor",
                        device_class="power",  # #435: W / kW, not kWh
                        # #311: prevent feedback loops when user picks
                        # the integration's own derived sensor.
                        exclude_entities=["sensor.daikin_cycle_ml_*"],
                    )
                ),
                vol.Optional(
                    "buh_power_sensor_entity",
                    description={"suggested_value": c.get("buh_power_sensor_entity")},
                ): selector.EntitySelector(
                    selector.EntitySelectorConfig(
                        domain="sensor",
                        device_class="power",
                        exclude_entities=["sensor.daikin_cycle_ml_*"],
                    )
                ),
                vol.Optional(
                    "cop_sensor_entity",
                    description={"suggested_value": c.get("cop_sensor_entity")},
                ): selector.EntitySelector(
                    selector.EntitySelectorConfig(
                        domain="sensor",
                        # #311: prevent feedback loops when user picks
                        # the integration's own derived sensor.
                        exclude_entities=["sensor.daikin_cycle_ml_*"],
                    )
                ),
                vol.Optional(
                    "indoor_temp_sensor",
                    description={"suggested_value": c.get("indoor_temp_sensor") or _p1.room_entity(d)},
                ): selector.EntitySelector(
                    selector.EntitySelectorConfig(domain="sensor")
                ),
                vol.Optional(
                    "room_setpoint_entity",
                    description={"suggested_value": c.get("room_setpoint_entity")},
                ): selector.EntitySelector(
                    selector.EntitySelectorConfig(domain=["climate", "input_number", "number", "sensor"])
                ),
                vol.Optional(
                    CONF_ROOM_SETPOINT_C,
                    description={"suggested_value": c.get(CONF_ROOM_SETPOINT_C)},
                ): _num(5, 35, 0.5, "°C"),
            })),
            vol.Required("detection"): section(vol.Schema({
                vol.Required(
                    "compressor_rps_threshold",
                    default=c.get("compressor_rps_threshold",
                        DEFAULT_COMPRESSOR_RPS_THRESHOLD),
                ): _num(0, 100, 1, "rps"),
                vol.Required(
                    "fallback_power_threshold_w",
                    default=c.get("fallback_power_threshold_w",
                        DEFAULT_FALLBACK_POWER_THRESHOLD_W),
                ): _num(0, 10000, 10, "W"),
            })),
            vol.Required("comfort"): section(vol.Schema({
                vol.Required(
                    "comfort_min_c",
                    default=c.get("comfort_min_c", DEFAULT_COMFORT_MIN_C),
                ): _num(15.0, 22.0, 0.5, "°C"),
                vol.Required(
                    "comfort_max_c",
                    default=c.get("comfort_max_c", DEFAULT_COMFORT_MAX_C),
                ): _num(22.0, 28.0, 0.5, "°C"),
            })),
        })
        return self.async_show_form(
            step_id="device",
            data_schema=schema,
            description_placeholders={
                "source_sensor": _p1.source_label(d),
                "model": str(d.get("model", "?")),
                "room_note": self._room_note(),     # #659
            },
        )

    async def async_step_cop_calc(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        """COP/electrical cascade tuning (raomin-aligned)."""
        if user_input is not None:
            return self._save(user_input)
        c: dict[str, Any] = dict(self.config_entry.options or {})
        schema = vol.Schema({
            vol.Required("electrical"): section(vol.Schema({
                vol.Required(
                    "supply_phases",
                    default=str(effective_supply_phases(c, self.config_entry.data.get("model"))),
                ): selector.SelectSelector(
                    selector.SelectSelectorConfig(
                        options=["1", "3"],
                        mode=selector.SelectSelectorMode.DROPDOWN,
                    ),
                ),
                vol.Required(
                    "buh_step1_kw",
                    default=float(c.get("buh_step1_kw", 3.0)),
                ): _num(0.0, 20.0, 0.5, "kW"),
                vol.Required(
                    "buh_step2_kw",
                    default=float(c.get("buh_step2_kw", 3.0)),
                ): _num(0.0, 20.0, 0.5, "kW"),
            })),
        })
        return self.async_show_form(
            step_id="cop_calc",
            data_schema=schema,
        )

    async def async_step_pendulum(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        if user_input is not None:
            return self._save(user_input)
        c: dict[str, Any] = dict(self.config_entry.options or {})
        schema = vol.Schema({
            vol.Required("run_off"): section(vol.Schema({
                vol.Required("short_run_threshold_min",
                    default=c.get("short_run_threshold_min", DEFAULT_SHORT_RUN_MIN)
                ): _num(1, 240, 1, "min"),
                vol.Required("short_off_threshold_min",
                    default=c.get("short_off_threshold_min", DEFAULT_SHORT_OFF_MIN)
                ): _num(1, 120, 1, "min"),
                vol.Required("short_cycling_window_min",
                    default=c.get("short_cycling_window_min", DEFAULT_SHORT_CYCLING_WINDOW_MIN)
                ): _num(5, 360, 5, "min"),
                vol.Required("short_cycling_min_cycles",
                    default=c.get("short_cycling_min_cycles", DEFAULT_SHORT_CYCLING_MIN_CYCLES)
                ): _num(1, 20, 1),
            })),
            vol.Required("pendulum"): section(vol.Schema({
                vol.Required("pendulum_cycles_per_hour",
                    default=c.get("pendulum_cycles_per_hour", DEFAULT_PENDULUM_CPH)
                ): _num(1, 100, 1),
                vol.Required("pendulum_cycles_per_day",
                    default=c.get("pendulum_cycles_per_day", DEFAULT_PENDULUM_CPD)
                ): _num(1, 200, 1),
                vol.Required("dhw_pendulum_cycles_per_hour",
                    default=c.get("dhw_pendulum_cycles_per_hour",
                        DEFAULT_DHW_PENDULUM_CPH),
                ): _num(1, 20, 1, "cyc/h"),
            })),
            vol.Required("setpoint"): section(vol.Schema({
                vol.Required("setpoint_oscillation_threshold",
                    default=c.get("setpoint_oscillation_threshold",
                        DEFAULT_SETPOINT_OSC_THRESHOLD),
                ): _num(1, 100, 1, "changes"),
                vol.Required("setpoint_osc_window_min",
                    default=c.get("setpoint_osc_window_min",
                        DEFAULT_SETPOINT_OSC_WINDOW_MIN),
                ): _num(5, 180, 1, "min"),
                vol.Required("setpoint_osc_min_delta",
                    default=c.get("setpoint_osc_min_delta",
                        DEFAULT_SETPOINT_OSC_MIN_DELTA),
                ): _num(0.1, 2.0, 0.1, "°C"),
            })),
        })
        return self.async_show_form(step_id="pendulum", data_schema=schema)

    async def async_step_quality_ml(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        if user_input is not None:
            return self._save(user_input)
        c: dict[str, Any] = dict(self.config_entry.options or {})
        schema = vol.Schema({
            vol.Required("quality"): section(vol.Schema({
                vol.Required("good_run_threshold_min",
                    default=c.get("good_run_threshold_min", DEFAULT_GOOD_RUN_MIN)
                ): _num(1, 240, 1, "min"),
                vol.Required("good_dt_threshold_k",
                    default=c.get("good_dt_threshold_k", DEFAULT_GOOD_DT_K)
                ): _num(0.0, 20.0, 0.5, "K"),
                vol.Required("good_off_threshold_min",
                    default=c.get("good_off_threshold_min", DEFAULT_GOOD_OFF_MIN)
                ): _num(1, 240, 1, "min"),
                vol.Required("target_cycles_per_day",
                    default=c.get("target_cycles_per_day", DEFAULT_TARGET_CYCLES_PER_DAY)
                ): _num(1, 100, 1),
                # v1.20.1 #289: legionella BUH waiver (UI wiring)
                vol.Optional("buh_penalty_legionella_waived",
                    default=c.get("buh_penalty_legionella_waived", True)
                ): bool,
            })),
            vol.Required("adaptive"): section(vol.Schema({
                vol.Required("adaptive_thresholds_enabled",
                    default=c.get("adaptive_thresholds_enabled",
                        DEFAULT_ADAPTIVE_THRESHOLDS_ENABLED),
                ): bool,
                conditional_field("adaptive_min_samples", required=True,
                    visible={"field": "adaptive_thresholds_enabled", "value": True},
                    default=c.get("adaptive_min_samples", DEFAULT_ADAPTIVE_MIN_SAMPLES)
                ): _num(5, 500, 1),
            })),
        })
        return self.async_show_form(step_id="quality_ml", data_schema=schema)

    async def async_step_notifications(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        """Notifications submenu."""
        return self.async_show_menu(
            step_id="notifications",
            menu_options=[
                "notifications_delivery",
                "notifications_native",
                "notifications_quiet_hours",
                "notifications_content",
                "notifications_enabled",
                "notifications_dedup",
                "notifications_test_menu",
            ],
        )

    async def async_step_notifications_delivery(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        if user_input is not None:
            if "notify_service" in user_input:
                user_input["notify_service"] = _flatten_notify_choice(
                    user_input["notify_service"]
                )
            return self._save(user_input)
        c: dict[str, Any] = dict(self.config_entry.options or {})
        _cur_ns = c.get("notify_service") or DEFAULT_NOTIFY_SERVICE
        _def_ns = _default_notify_choice(self.hass, _cur_ns)
        if _def_ns is not None:  # pragma: no cover
            _ns_key = vol.Optional("notify_service", default=_def_ns)
        else:
            _ns_key = vol.Optional("notify_service")
        schema = vol.Schema({
            vol.Required("persistent_enabled",
                default=c.get("persistent_enabled", DEFAULT_PERSISTENT_ENABLED)
            ): bool,
            _ns_key: _build_notify_selector(self.hass),
            vol.Required("notify_emoji_enabled",
                default=c.get("notify_emoji_enabled", DEFAULT_NOTIFY_EMOJI_ENABLED)
            ): bool,
            vol.Required("action_advice_enabled",
                default=c.get("action_advice_enabled", DEFAULT_ACTION_ADVICE_ENABLED)
            ): bool,
        })
        return self.async_show_form(step_id="notifications_delivery", data_schema=schema)

    async def async_step_notifications_native(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        """Configure opt-in NCO and Planner delivery; never enroll equipment."""
        from .native_notification_setup import async_schema, async_validate

        errors: dict[str, str] = {}
        values = {**self.config_entry.options, **(user_input or {})}
        if user_input is not None:
            clean, error = await async_validate(self.hass, user_input)
            if error is None:
                if not clean["native_notifications_enabled"]:
                    # Disabled notification fields are hidden by HA 2026.11+.
                    # Omitted fields are not an instruction to erase destinations.
                    clean = {key: value for key, value in clean.items()
                             if key in user_input or key == "native_notifications_enabled"}
                return self._save(clean)
            errors["base"] = error
        return self.async_show_form(step_id="notifications_native",
                                    data_schema=await async_schema(self.hass, values), errors=errors)

    async def async_step_notifications_quiet_hours(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        if user_input is not None:
            return self._save(user_input)
        c: dict[str, Any] = dict(self.config_entry.options or {})
        schema = vol.Schema({
            vol.Required("quiet_hours_enabled",
                default=c.get("quiet_hours_enabled", DEFAULT_QUIET_HOURS_ENABLED)
            ): bool,
            conditional_field("quiet_hours_start", visible={"field": "quiet_hours_enabled", "value": True},
                default=c.get("quiet_hours_start", DEFAULT_QUIET_HOURS_START)
            ): str,
            conditional_field("quiet_hours_end", visible={"field": "quiet_hours_enabled", "value": True},
                default=c.get("quiet_hours_end", DEFAULT_QUIET_HOURS_END)
            ): str,
            vol.Required("alert_aggregation_minutes",
                default=c.get("alert_aggregation_minutes", DEFAULT_ALERT_AGGREGATION_MIN)
            ): _num(1, 1440, 1, "min"),
            vol.Required("status_update_enabled",
                default=c.get("status_update_enabled", DEFAULT_STATUS_UPDATE_ENABLED)
            ): bool,
            conditional_field("status_update_interval_hours", required=True,
                visible={"field": "status_update_enabled", "value": True},
                default=c.get("status_update_interval_hours",
                    DEFAULT_STATUS_UPDATE_INTERVAL_HOURS),
            ): _num(1, 168, 1, "h"),
            # #645 PR4: the open advice of the blueprints once a day (opt-in)
            vol.Required("advice_digest_enabled",
                default=c.get("advice_digest_enabled", False)
            ): bool,
        })
        return self.async_show_form(step_id="notifications_quiet_hours", data_schema=schema)

    async def async_step_notifications_content(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        if user_input is not None:
            return self._save(user_input)
        c: dict[str, Any] = dict(self.config_entry.options or {})
        schema = vol.Schema({
            vol.Required("notification_language",
                default=c.get("notification_language", DEFAULT_NOTIFICATION_LANGUAGE)
            ): _build_language_selector(),
            vol.Required("standing_loss_alerts_enabled",
                default=c.get("standing_loss_alerts_enabled", False)
            ): bool,
            vol.Required("alert_group_pendulum",
                default=c.get("alert_group_pendulum", True)
            ): bool,
            vol.Required("alert_group_short_cycle",
                default=c.get("alert_group_short_cycle", True)
            ): bool,
            vol.Required("alert_group_ml",
                default=c.get("alert_group_ml", True)
            ): bool,
            vol.Required("alert_group_setpoint",
                default=c.get("alert_group_setpoint", True)
            ): bool,
            vol.Required("alert_group_cop_stooklijn",
                default=c.get("alert_group_cop_stooklijn", True)
            ): bool,
            vol.Required("alert_group_component_health",
                default=c.get("alert_group_component_health", True)
            ): bool,
            vol.Required("alert_group_data_quality",
                default=c.get("alert_group_data_quality", True)
            ): bool,
        })
        return self.async_show_form(step_id="notifications_content", data_schema=schema)

    async def async_step_notifications_enabled(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Per-alert enable/disable (PR E, ALERTS_V2.md §10)."""
        if user_input is not None:
            return self._save(user_input)
        c: dict[str, Any] = dict(self.config_entry.options or {})
        schema = vol.Schema({
            vol.Required("alert_enabled_cop_degradation",
                default=c.get("alert_enabled_cop_degradation", True)): bool,
            vol.Required("alert_enabled_defrost_excessive",
                default=c.get("alert_enabled_defrost_excessive", True)): bool,
            vol.Required("alert_enabled_buh_excessive",
                default=c.get("alert_enabled_buh_excessive", True)): bool,
            vol.Required("alert_enabled_source_stale",
                default=c.get("alert_enabled_source_stale", True)): bool,
            vol.Required("alert_enabled_missing_attributes",
                default=c.get("alert_enabled_missing_attributes", True)): bool,
            vol.Required("alert_enabled_dhw_pendulum",
                default=c.get("alert_enabled_dhw_pendulum", True)): bool,
            vol.Required("alert_enabled_high_cycle_rate",
                default=c.get("alert_enabled_high_cycle_rate", True)): bool,
            vol.Required("alert_enabled_cop_vs_datasheet_low",
                default=c.get("alert_enabled_cop_vs_datasheet_low", True)): bool,
            vol.Required("alert_enabled_db_retention_warning",
                default=c.get("alert_enabled_db_retention_warning", True)): bool,
            vol.Required("alert_enabled_kmeans_retrain_stale",
                default=c.get("alert_enabled_kmeans_retrain_stale", True)): bool,
            vol.Required("alert_enabled_energy_daily_anomaly",
                default=c.get("alert_enabled_energy_daily_anomaly", True)): bool,
        })
        return self.async_show_form(
            step_id="notifications_enabled", data_schema=schema,
        )

    async def async_step_notifications_dedup(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Per-alert dedup windows (PR D, ALERTS_V2.md 4.7)."""
        if user_input is not None:
            return self._save(user_input)
        c: dict[str, Any] = dict(self.config_entry.options or {})
        schema: dict[Any, Any] = {}
        for _alert_type, _default in ALERT_DEDUP_DEFAULTS.items():
            _key = f"alert_agg_{_alert_type}_min"
            schema[vol.Required(
                _key,
                default=c.get(_key, _default),
            )] = _num(1, 10080, 1, "min")
        return self.async_show_form(
            step_id="notifications_dedup",
            data_schema=vol.Schema(schema),
        )

    async def async_step_notifications_test_menu(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        """Submenu for test notifications."""
        return self.async_show_menu(
            step_id="notifications_test_menu",
            menu_options=["test_notification", "test_all_notifications"],
        )

    def _room_note(self) -> str:
        """#659: averaged room temperature against one room's setpoint."""
        from .control import tracker_of
        tracker = tracker_of(getattr(self.config_entry, "runtime_data", None))
        return tracker.room_note(self.hass.config.language) if tracker is not None else ""

    def _get_coordinator_handle(self) -> Any:
        """Resolve coordinator across runtime_data and hass.data patterns."""
        from .const import DOMAIN
        entry = self.config_entry
        coord = getattr(entry, "runtime_data", None)
        if coord is not None and hasattr(coord, "async_emit_status_update"):
            return coord
        data = self.hass.data.get(DOMAIN)
        if isinstance(data, dict):
            coord = data.get(entry.entry_id)
            if coord is not None and hasattr(coord, "async_emit_status_update"):
                return coord
            for v in data.values():
                if hasattr(v, "async_emit_status_update"):
                    return v
        if data is not None and hasattr(data, "async_emit_status_update"):
            return data
        return None

    async def async_step_test_notification(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        """Pick an alert kind and dispatch one sample."""
        if user_input is not None:
            kind = str(user_input.get("alert_kind") or "status_summary")
            ignore = bool(user_input.get("ignore_group_filters", False))
            status = "unknown"
            preview = ""
            try:
                coord = self._get_coordinator_handle()
                if coord is None:
                    status = "no_coordinator"
                    preview = "Integration not loaded. Reload the config entry first."
                else:
                    msg = await coord.async_emit_test_alert(kind, ignore_filters=ignore)
                    status = "sent"
                    preview = (msg or "")[:600]
            except Exception as exc:
                status = "failed"
                preview = str(exc)[:600]
            self._test_result = {"status": status, "kind": kind, "preview": preview}
            return await self.async_step_test_notification_result()
        schema = vol.Schema({
            vol.Required("alert_kind", default="status_summary"): selector.SelectSelector(
                selector.SelectSelectorConfig(
                    options=[
                        "status_summary",
                        "all_alerts",
                        "pendulum_hourly",
                        "pendulum_daily",
                        "short_run",
                        "short_off",
                        "ml_anomaly",
                        "setpoint_osc",
                        "cop_low",
                        "stooklijn_advies",
                    ],
                    mode=selector.SelectSelectorMode.DROPDOWN,
                    translation_key="alert_kind",
                ),
            ),
            vol.Optional("ignore_group_filters", default=False): bool,
        })
        return self.async_show_form(
            step_id="test_notification",
            data_schema=schema,
        )

    async def async_step_test_notification_result(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        """Show test result; Submit returns to menu."""
        if user_input is not None:
            return await self.async_step_init()
        res = getattr(self, "_test_result", None) or {}
        return self.async_show_form(
            step_id="test_notification_result",
            data_schema=vol.Schema({}, extra=vol.ALLOW_EXTRA),
            description_placeholders={
                "status": str(res.get("status", "unknown")),
                "kind": str(res.get("kind", "?")),
                "preview": str(res.get("preview", "")),
            },
        )

    async def async_step_test_all_notifications(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        """One click -- send one of every alert type (filters bypassed)."""
        if user_input is not None:
            status = "unknown"
            count = 0
            preview = ""
            try:
                coord = self._get_coordinator_handle()
                if coord is None:
                    status = "no_coordinator"
                    preview = "Integration not loaded. Reload the config entry first."
                else:
                    msg = await coord.async_emit_test_alert(
                        "all_alerts", ignore_filters=True
                    )
                    status = "sent"
                    count = (msg or "").count("=== ")
                    preview = (msg or "")[:600]
            except Exception as exc:
                status = "failed"
                preview = str(exc)[:600]
            self._test_all_result = {
                "status": status, "count": count, "preview": preview,
            }
            return await self.async_step_test_all_notifications_result()
        return self.async_show_form(
            step_id="test_all_notifications",
            data_schema=vol.Schema({}, extra=vol.ALLOW_EXTRA),
        )

    async def async_step_test_all_notifications_result(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        """Show test-all result; Submit returns to options menu."""
        if user_input is not None:
            return await self.async_step_init()
        res = getattr(self, "_test_all_result", None) or {}
        return self.async_show_form(
            step_id="test_all_notifications_result",
            data_schema=vol.Schema({}, extra=vol.ALLOW_EXTRA),
            description_placeholders={
                "status": str(res.get("status", "unknown")),
                "count": str(res.get("count", 0)),
                "preview": str(res.get("preview", "")),
            },
        )


    async def async_step_home_profile(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        """#495 PR 5: the house, for peak load, W/m² and the installer comparison.

        Every field is optional: 0 / unknown means not set. The heat-loss
        coefficient itself is always measured, never taken from here.
        """
        if user_input is not None:
            return self._save(user_input)
        c: dict[str, Any] = dict(self.config_entry.options or {})
        schema = vol.Schema({
            vol.Required(CONF_FLOOR_AREA_M2, default=c.get(CONF_FLOOR_AREA_M2, 0)): _num(0, 2000, 1, "m²"),
            vol.Required(CONF_HOME_TYPE, default=c.get(CONF_HOME_TYPE, "unknown")):
                _profile_select(HOME_TYPES, "home_type"),
            vol.Required(CONF_BUILD_PERIOD, default=c.get(CONF_BUILD_PERIOD, "unknown")):
                _profile_select(BUILD_PERIODS, "build_period"),
            vol.Required(CONF_HEATING_SYSTEM, default=c.get(CONF_HEATING_SYSTEM, "unknown")):
                _profile_select(HEATING_SYSTEMS, "heating_system"),
            vol.Required(CONF_SCREED_CM, default=c.get(CONF_SCREED_CM, 0)): _num(0, 20, 0.5, "cm"),
            vol.Required(CONF_FLOOR_HEATING_AREA_M2, default=c.get(CONF_FLOOR_HEATING_AREA_M2, 0)):
                _num(0, 2000, 1, "m²"),                                    # #655
            vol.Required(CONF_DESIGN_TEMP_C, default=c.get(CONF_DESIGN_TEMP_C, -7)): _num(-25, 5, 0.5, "°C"),
            vol.Required(CONF_REF_INDOOR_C, default=c.get(CONF_REF_INDOOR_C, 20)): _num(15, 24, 0.5, "°C"),
            vol.Required(CONF_CALC_HEAT_LOSS_W, default=c.get(CONF_CALC_HEAT_LOSS_W, 0)): _num(0, 40000, 100, "W"),
            vol.Optional(CONF_OUTDOOR_SENSOR, description={"suggested_value": c.get(CONF_OUTDOOR_SENSOR)
                         or _p1.outside_entity(self.hass, self.config_entry.data or {})}):
                _ENTITY_SELECTOR,
            vol.Required(CONF_ROOM_SOURCE, default=c.get(CONF_ROOM_SOURCE, "auto")):
                _profile_select(ROOM_SOURCES, "room_source"),
            vol.Optional(CONF_WEATHER_ENTITY, description={"suggested_value": c.get(CONF_WEATHER_ENTITY)}):
                _WEATHER_SELECTOR,
            vol.Required(CONF_LWT_TRIM_FORECAST, default=c.get(CONF_LWT_TRIM_FORECAST, "off")):
                _profile_select(LWT_TRIM_FORECAST_MODES, "lwt_trim_forecast"),
        })
        return self.async_show_form(step_id="home_profile", data_schema=schema,
                                    description_placeholders={"area_check": _area_check(self.config_entry)})

    async def async_step_energy(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        """#658: what was found for solar, prices, battery, gas and the P1
        peak; the user only changes what is wrong (empty = automatic)."""
        from .engine import energy_detect as _ed  # noqa: PLC0415
        from . import energy_setup, fixed_tariff  # noqa: PLC0415
        keys = [f"energy_{k}" for k in _ed.OVERRIDABLE]
        errors: dict[str, str] = {}
        if user_input is not None:
            data: dict[str, Any] = {k: user_input.get(k) for k in keys}
            data[_ed.CONF_NOT_USED] = list(user_input.get(_ed.CONF_NOT_USED) or [])
            data["gas_calorific_kwh_m3"] = user_input.get("gas_calorific_kwh_m3")
            data["gas_price_kwh"] = user_input.get("gas_price_kwh")   # #644 PR 2: hybrids
            data["solar_share"] = user_input.get("solar_share", "proportional")   # #641
            data["battery_target_soc"] = user_input.get("battery_target_soc", 100)   # #641: solar plan
            data["battery_target_hour"] = user_input.get("battery_target_hour")
            data["battery_reserve_soc"] = user_input.get("battery_reserve_soc")
            data["battery_charge_efficiency_pct"] = user_input.get("battery_charge_efficiency_pct")
            data["capacity_limit_kw"] = user_input.get("capacity_limit_kw")   # #643: capacity tariff
            data["price_factor"] = user_input.get("price_factor", 1.0)   # #643: tariff formula
            data["price_adder"] = user_input.get("price_adder", 0.0)
            data["plan_preheat_k"] = user_input.get("plan_preheat_k", 1.0)   # #672: house plan band
            data["plan_coast_k"] = user_input.get("plan_coast_k", 0.5)
            chosen = {direction: user_input.get(f"fixed_{direction}_currency")
                      for direction in fixed_tariff.DIRECTIONS
                      if user_input.get(f"fixed_{direction}_currency")}
            if chosen:
                prefs = await energy_setup.async_preferences(self.hass)
                current = {**dict(self.config_entry.data), **dict(self.config_entry.options), **data}
                rows = _ed.detect(prefs, [], overrides=current)["lines"]
                records = fixed_tariff.confirmed_records(current.get(fixed_tariff.OPTION))
                for direction, code in chosen.items():
                    key = f"fixed_{direction}_currency"
                    selected = fixed_tariff.source(prefs, direction, rows[f"{direction}_price"])
                    if not isinstance(code, str) or not fixed_tariff.valid_currency(code):
                        errors[key] = "invalid_fixed_currency"
                    elif selected is None or selected != getattr(self, "_fixed_tariff_sources", {}).get(direction):
                        errors[key] = "fixed_source_changed"
                    else:
                        records[direction] = fixed_tariff.confirmation(selected, code, time.time())
                data[fixed_tariff.OPTION] = records
            if not errors:
                return self._save(data)
        c: dict[str, Any] = dict(self.config_entry.options or {})
        found = getattr(getattr(self.config_entry, "runtime_data", None), "energy_setup", None) or {}
        self._fixed_tariff_sources = {
            direction: ((found.get("lines") or {}).get(f"{direction}_price") or {}).get("fixed_source")
            for direction in fixed_tariff.DIRECTIONS
        }
        schema: dict[Any, Any] = {}
        for key in keys:
            sel = (_num(0, 1000, 10, "L") if key == "energy_tank" else _WEATHER_SELECTOR
                   if key == "energy_weather" else _ENTITY_SELECTOR)
            schema[vol.Optional(key, description={"suggested_value": c.get(key)})] = sel
        for direction, selected in self._fixed_tariff_sources.items():
            if selected:
                schema[vol.Optional(f"fixed_{direction}_currency")] = str
        schema[vol.Optional("gas_calorific_kwh_m3", description={"suggested_value": c.get("gas_calorific_kwh_m3")})] = \
            _num(8, 13, 0.1, "kWh/m³")  # #644
        schema[vol.Optional("gas_price_kwh", description={"suggested_value": c.get("gas_price_kwh")})] = \
            _num(0.01, 1, 0.001, "/kWh")  # #644 PR 2
        schema[vol.Required("price_factor", default=c.get("price_factor", 1.0))] = _num(0.5, 3, 0.001)   # #643
        schema[vol.Required("price_adder", default=c.get("price_adder", 0.0))] = _num(-0.5, 1, 0.001, "/kWh")
        schema[vol.Required("plan_preheat_k", default=c.get("plan_preheat_k", 1.0))] = _num(0, 3, 0.5, "K")   # #672
        schema[vol.Required("plan_coast_k", default=c.get("plan_coast_k", 0.5))] = _num(0, 2, 0.5, "K")
        schema[vol.Required("solar_share", default=c.get("solar_share", "proportional"))] = \
            selector.SelectSelector(selector.SelectSelectorConfig(
                options=["proportional", "hp_first"], translation_key="solar_share"))   # #641
        schema[vol.Required("battery_target_soc", default=c.get("battery_target_soc", 100))] = _num(10, 100, 5, "%")
        schema[vol.Optional("battery_target_hour", description={"suggested_value": c.get("battery_target_hour")})] = \
            _num(0, 23, 1, "h")
        schema[vol.Optional("battery_reserve_soc", description={"suggested_value": c.get("battery_reserve_soc")})] = _num(0, 100, 1, "%")
        schema[vol.Optional("battery_charge_efficiency_pct", description={"suggested_value": c.get("battery_charge_efficiency_pct")})] = _num(1, 100, 1, "%")
        schema[vol.Optional("capacity_limit_kw", description={"suggested_value": c.get("capacity_limit_kw")})] = \
            _num(1, 25, 0.1, "kW")   # #643
        schema[vol.Optional(_ed.CONF_NOT_USED, default=list(c.get(_ed.CONF_NOT_USED) or []))] = \
            selector.SelectSelector(selector.SelectSelectorConfig(
                options=list(_ed.OVERRIDABLE), multiple=True, translation_key="energy_line"))
        details = [f"{d}: {s['statistic_id']} = {s['number']}/kWh"
                   for d, s in self._fixed_tariff_sources.items() if s]
        return self.async_show_form(step_id="energy", data_schema=vol.Schema(schema), errors=errors,
                                    description_placeholders={"found": "\n".join([_ed.summary(found), *details])})

    async def async_step_advanced(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        if user_input is not None:
            return self._save(user_input)
        c: dict[str, Any] = dict(self.config_entry.options or {})
        schema = vol.Schema({
            vol.Required(CONF_DHW_PRESENT,
                default=c.get(CONF_DHW_PRESENT, DHW_PRESENT_AUTO)
            ): vol.In([DHW_PRESENT_AUTO, DHW_PRESENT_ALWAYS, DHW_PRESENT_NEVER]),
            vol.Required("retention"): section(vol.Schema({
                vol.Required("retention_enabled",
                    default=c.get("retention_enabled", DEFAULT_RETENTION_ENABLED)
                ): bool,
                vol.Required("cycle_retention_days",
                    default=c.get("cycle_retention_days", DEFAULT_CYCLE_RETENTION_DAYS)
                ): _num(1, 3650, 1, "d"),
                vol.Required("alert_retention_days",
                    default=c.get("alert_retention_days", DEFAULT_ALERT_RETENTION_DAYS)
                ): _num(1, 365, 1, "d"),
                vol.Required("vacuum_enabled",
                    default=c.get("vacuum_enabled", DEFAULT_VACUUM_ENABLED)
                ): bool,
                vol.Required("daily_summary_live_enabled",
                    default=c.get("daily_summary_live_enabled",
                                DEFAULT_DAILY_SUMMARY_LIVE_ENABLED)
                ): bool,
            })),
            vol.Required("season"): section(vol.Schema({
                vol.Required("season_start_month",
                    default=c.get("season_start_month", DEFAULT_SEASON_START_MONTH)
                ): vol.All(
                    vol.Coerce(int),
                    vol.In({1: "January", 2: "February", 3: "March",
                            4: "April", 5: "May", 6: "June",
                            7: "July", 8: "August", 9: "September",
                            10: "October", 11: "November", 12: "December"}),
                ),
                vol.Required("degree_day_scheme",
                    default=c.get("degree_day_scheme", "auto")
                ): _DEGREE_DAY_SELECTOR,
            })),
        })
        return self.async_show_form(step_id="advanced", data_schema=schema)
