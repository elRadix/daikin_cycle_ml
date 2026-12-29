"""Datasheet loader for Daikin heat pump specs.

Two sources:
  * bundled JSON in custom_components/daikin_cycle_ml/data/datasheets.json
  * user override via .storage (managed by services.py import_datasheet)

Per-model replace semantics: a user entry fully replaces the bundled entry
for the same model key. Empty `points` = "not usable" -> consumers see None.
"""
from __future__ import annotations

import json
import logging
import re
import sys
from pathlib import Path
from typing import Any

from homeassistant.core import HomeAssistant
from homeassistant.helpers.storage import Store

from ..const import MODEL_ALIASES

_LOGGER = logging.getLogger(__name__)

KNOWN_SCHEMA_VERSION = 1
USER_STORE_VERSION = 1
_STORE_KEY_FMT = "daikin_cycle_ml.user_datasheets.{entry_id}"

_BUNDLED_PATH = (
    Path(__file__).resolve().parent.parent / "data" / "datasheets.json"
)

_T_OUT_MIN, _T_OUT_MAX = -30.0, 40.0
_T_LWC_MIN, _T_LWC_MAX = 10.0, 80.0
_COP_MIN, _COP_MAX = 0.5, 10.0

_REQUIRED_MODEL_KEYS = {"family", "kw", "lwt_min", "lwt_max", "nom_cop"}
_REQUIRED_POINT_KEYS = {"label", "t_out", "t_lwc", "cop"}

_OPTIONAL_MODEL_KEYS = {
    "bivalent",
    "buh_kw",
    "refrigerant",
    "min_modulation_kw",
    "max_flow_lmin",
    "noise_db",
}
_REFRIGERANT_ENUM = {"R32", "R290", "R410A"}
_BUH_KW_MIN, _BUH_KW_MAX = 0.0, 20.0
_MIN_MOD_KW_MIN, _MIN_MOD_KW_MAX = 0.0, 20.0
_MAX_FLOW_LMIN_MIN, _MAX_FLOW_LMIN_MAX = 0.0, 100.0
_NOISE_DB_MIN, _NOISE_DB_MAX = 20.0, 90.0


_MAX_POINTS = 200
_MODEL_KEY = re.compile(r"[\w .+/()-]{1,64}\Z")


def _validate_text(entry: dict[str, Any]) -> list[str]:
    """#1637: names and notes of an imported file are plain, short text; the dashboards show them."""
    errs = []
    family = entry.get("family", "-")
    if not isinstance(family, str) or not 0 < len(family) <= 80:
        errs.append("family must be text of 1 to 80 characters")
    errs.extend(f"{key} must be plain text without < or >, at most 1000 characters" for key, value in entry.items()
                if isinstance(value, str) and (len(value) > 1000 or "<" in value or ">" in value))
    return errs


def _validate_optional(entry: dict[str, Any]) -> list[str]:
    """Validate optional spec fields (no key prefix). Empty list = valid."""
    errs: list[str] = []
    if "bivalent" in entry and not isinstance(entry["bivalent"], bool):
        errs.append(
            f"bivalent must be bool, got {type(entry['bivalent']).__name__}"
        )
    if "refrigerant" in entry:
        r = entry["refrigerant"]
        if not isinstance(r, str) or r not in _REFRIGERANT_ENUM:
            errs.append(f"refrigerant {r!r} not in {sorted(_REFRIGERANT_ENUM)}")
    for fname, lo, hi in (
        ("buh_kw", _BUH_KW_MIN, _BUH_KW_MAX),
        ("min_modulation_kw", _MIN_MOD_KW_MIN, _MIN_MOD_KW_MAX),
        ("max_flow_lmin", _MAX_FLOW_LMIN_MIN, _MAX_FLOW_LMIN_MAX),
        ("noise_db", _NOISE_DB_MIN, _NOISE_DB_MAX),
    ):
        if fname not in entry:
            continue
        v = entry[fname]
        if (
            isinstance(v, bool)
            or not isinstance(v, (int, float))
            or not (lo <= v <= hi)
        ):
            errs.append(f"{fname}={v!r} out of range [{lo},{hi}]")
    return errs


def _validate_required_ranges(entry: dict[str, Any]) -> list[str]:
    """Reject unusable top-level values rather than surfacing them at runtime."""
    errs: list[str] = []
    if "kw" in entry:
        kw = entry["kw"]
        if isinstance(kw, bool) or not isinstance(kw, (int, float)) or not (0 < kw <= sys.float_info.max):
            errs.append(f"kw={kw!r} must be a finite positive number")
    water_valid = True
    for field, lo, hi in (
        ("nom_cop", _COP_MIN, _COP_MAX),
        ("lwt_min", _T_LWC_MIN, _T_LWC_MAX),
        ("lwt_max", _T_LWC_MIN, _T_LWC_MAX),
    ):
        value = entry.get(field)
        valid = not isinstance(value, bool) and isinstance(value, (int, float)) and lo <= value <= hi
        if not valid and field in entry:
            errs.append(f"{field}={value!r} must be a number in [{lo},{hi}]")
        if field != "nom_cop" and not valid:
            water_valid = False
    if water_valid and entry["lwt_min"] >= entry["lwt_max"]:
        errs.append(f"lwt_min={entry['lwt_min']!r} >= lwt_max={entry['lwt_max']!r}")
    return errs


def _validate_spec_only(
    entry: dict[str, Any], *, allow_points_without_nominal: bool = False,
) -> list[str]:
    """Validate a single model entry (no key prefix). Empty = valid."""
    errs: list[str] = []
    missing = _REQUIRED_MODEL_KEYS - set(entry)
    pts = entry.get("points", [])
    # A bundled model may have rated operating points but no common nominal
    # A7/W35 rating (e.g. ERRQ with different indoor-unit pairings).
    if allow_points_without_nominal and isinstance(pts, list) and pts:
        missing.discard("nom_cop")
    if missing:
        errs.append(f"missing {sorted(missing)}")
    errs.extend(_validate_text(entry))
    errs.extend(_validate_optional(entry))
    errs.extend(_validate_required_ranges(entry))
    if not isinstance(pts, list):
        errs.append("points not a list")
        return errs
    if len(pts) > _MAX_POINTS:
        errs.append(f"{len(pts)} points, at most {_MAX_POINTS}")
        return errs
    for i, p in enumerate(pts):
        if not isinstance(p, dict):
            errs.append(f"points[{i}]: not a dict")
            continue
        miss = _REQUIRED_POINT_KEYS - set(p)
        if miss:
            errs.append(f"points[{i}]: missing {sorted(miss)}")
            continue
        label = p["label"]
        if not isinstance(label, str) or len(label) > 80 or "<" in label or ">" in label:
            errs.append(f"points[{i}].label must be plain text of at most 80 characters")
        for fname, lo, hi in (
            ("t_out", _T_OUT_MIN, _T_OUT_MAX),
            ("t_lwc", _T_LWC_MIN, _T_LWC_MAX),
            ("cop", _COP_MIN, _COP_MAX),
        ):
            v = p.get(fname)
            if (
                isinstance(v, bool)
                or not isinstance(v, (int, float))
                or not (lo <= v <= hi)
            ):
                errs.append(
                    f"points[{i}].{fname}={v!r} out of range [{lo},{hi}]"
                )
    return errs


def _validate_model(
    key: str, entry: Any, *, allow_points_without_nominal: bool = False,
) -> list[str]:
    """Return list of validation errors (empty = valid)."""
    if not isinstance(entry, dict):
        return [f"{key}: not a dict"]
    return [
        f"{key}: {e}"
        for e in _validate_spec_only(entry, allow_points_without_nominal=allow_points_without_nominal)
    ]


def _parse_payload(raw: Any, origin: str) -> dict[str, Any]:
    """Validate the bundled payload and drop invalid models. Never raises."""
    if not isinstance(raw, dict):
        _LOGGER.error("%s datasheet: root not dict", origin)
        return {}
    if raw.get("schema_version") != KNOWN_SCHEMA_VERSION:
        _LOGGER.error(
            "%s datasheet: schema %r != %d",
            origin, raw.get("schema_version"), KNOWN_SCHEMA_VERSION,
        )
        return {}
    models = raw.get("models", {})
    if not isinstance(models, dict):
        _LOGGER.error("%s datasheet: models not dict", origin)
        return {}
    clean: dict[str, Any] = {}
    for k, v in models.items():
        errs = _validate_model(k, v, allow_points_without_nominal=True)
        if errs:
            _LOGGER.warning("%s datasheet %s invalid: %s", origin, k, errs)
            continue
        clean[k] = v
    return clean


def load_defaults(path: Path | None = None) -> dict[str, Any]:
    """Load JSON-level defaults (defrost <, off >, outdoor range, buh offset).

    Returns {} on any failure; callers must apply their own fallbacks.
    """
    p = path or _BUNDLED_PATH
    try:
        raw = json.loads(p.read_text(encoding="utf-8"))
    except (FileNotFoundError, json.JSONDecodeError, OSError):
        return {}
    if not isinstance(raw, dict):
        return {}
    d = raw.get("defaults", {})
    return d if isinstance(d, dict) else {}


def load_bundled(path: Path | None = None) -> dict[str, Any]:
    """Load + validate bundled JSON. Returns {} on any failure."""
    p = path or _BUNDLED_PATH
    try:
        raw = json.loads(p.read_text(encoding="utf-8"))
    except FileNotFoundError:
        _LOGGER.error("Bundled datasheet missing: %s", p)
        return {}
    except (json.JSONDecodeError, OSError) as exc:
        _LOGGER.error("Bundled datasheet unreadable: %s", exc)
        return {}
    return _parse_payload(raw, "Bundled")


def validate_user_payload(raw: Any) -> tuple[dict[str, Any], list[str]]:
    """Return (clean_models, errors). Never raises."""
    errors: list[str] = []
    if not isinstance(raw, dict):
        return {}, ["root: not a dict"]
    if raw.get("schema_version") != KNOWN_SCHEMA_VERSION:
        errors.append(
            f"schema_version: {raw.get('schema_version')!r} != {KNOWN_SCHEMA_VERSION}"
        )
        return {}, errors
    models = raw.get("models", {})
    if not isinstance(models, dict):
        return {}, ["models: not a dict"]
    # Do not silently choose between two definitions of the same model.
    groups: dict[str, list[str]] = {}
    for key in models:
        if not isinstance(key, str):
            errors.append(f"{key!r}: model key must be text")
            continue
        if not _MODEL_KEY.match(key):
            errors.append(f"{key[:64]!r}: a model key has letters, digits, spaces and . + / ( ) - _ only, at most 64")
            continue
        groups.setdefault(MODEL_ALIASES.get(key, key), []).append(key)
    clean: dict[str, Any] = {}
    for canonical, keys in groups.items():
        if len(keys) > 1:
            errors.append(f"{canonical}: duplicate model keys {', '.join(sorted(keys))}")
            continue
        key = keys[0]
        errs = _validate_model(key, models[key])
        if errs:
            errors.extend(errs)
            continue
        clean[canonical] = models[key]
    return clean, errors


def validate_spec(raw: Any) -> tuple[dict[str, Any], list[str]]:
    """Validate a single model spec (issue #54, Page A).

    Returns (clean_spec, errors). On any error, clean_spec == {}.
    Distinct from validate_user_payload which expects the full
    payload wrapper dict (schema_version + models map).
    """
    if not isinstance(raw, dict):
        return {}, ["root: not a dict"]
    errs = _validate_spec_only(raw)
    if errs:
        return {}, errs
    return dict(raw), []


def parse_user_payload(raw: Any) -> dict[str, Any]:
    """Validate a user-supplied JSON object (already parsed). Returns clean models.

    Public API (backward compat): kept for external callers since C3b.
    Production code uses validate_user_payload directly, which returns
    (clean, errors) instead of dropping the error tuple. Do not wire.
    """
    clean, _ = validate_user_payload(raw)
    return clean


class UserDatasheetError(Exception):
    """Raised when the user datasheet Store cannot be read or has wrong version."""


def _store(
    hass: HomeAssistant, entry_id: str
) -> Store[dict[str, Any]]:
    return Store[dict[str, Any]](
        hass, USER_STORE_VERSION, _STORE_KEY_FMT.format(entry_id=entry_id)
    )


async def load_user(hass: HomeAssistant, entry_id: str) -> dict[str, Any]:
    """Read user datasheets Store. {} on missing. Raises UserDatasheetError on corruption."""
    store = _store(hass, entry_id)
    try:
        data = await store.async_load()
    except Exception as exc:
        raise UserDatasheetError(f"store load failed: {exc}") from exc
    if data is None:
        return {}
    if not isinstance(data, dict):
        raise UserDatasheetError(f"store payload not dict: {type(data).__name__}")
    if data.get("version") != USER_STORE_VERSION:
        raise UserDatasheetError(
            f"store version {data.get('version')!r} != {USER_STORE_VERSION}"
        )
    models: dict[str, Any] = data.get("models", {})
    if not isinstance(models, dict):
        raise UserDatasheetError("store models not dict")
    good = {key: model for key, model in models.items() if isinstance(model, dict)}
    if len(good) != len(models):
        if not good:
            raise UserDatasheetError("store model entry not dict")
        _LOGGER.warning("Ignoring malformed user datasheet entries; keeping valid model objects")
        models = good
    # Earlier releases persisted alias keys. Prefer an existing canonical
    # entry if both were saved, otherwise activate the old alias override.
    normalized = {MODEL_ALIASES.get(k, k): v for k, v in models.items()}
    normalized.update({k: v for k, v in models.items() if k not in MODEL_ALIASES})
    # A file imported before #1637 can hold markup in its family name.
    return {k: {**v, "family": re.sub("[<>]", "", str(v["family"]))[:80]} if isinstance(v, dict) and "family" in v else v
            for k, v in normalized.items()}


async def save_user(
    hass: HomeAssistant, entry_id: str, models: dict[str, Any]
) -> None:
    """Atomically persist user models."""
    store = _store(hass, entry_id)
    await store.async_save({"version": USER_STORE_VERSION, "models": models})


async def remove_user_model(
    hass: HomeAssistant, entry_id: str, model_key: str
) -> bool:
    """Remove one user model. True if removed, False if no-op."""
    current = await load_user(hass, entry_id)
    model_key = MODEL_ALIASES.get(model_key, model_key)
    if model_key not in current:
        return False
    del current[model_key]
    await save_user(hass, entry_id, current)
    return True


def merge(
    bundled: dict[str, Any], user: dict[str, Any]
) -> dict[str, dict[str, Any]]:
    """Per-model replace: user wins on key collision. Adds 'source' field."""
    out: dict[str, dict[str, Any]] = {}
    for k, v in bundled.items():
        out[k] = {**v, "source": "bundled"}
    for k, v in user.items():
        out[k] = {**v, "source": "user"}
    return out


def get_datasheet(
    merged: dict[str, Any], model: str
) -> dict[str, Any] | None:
    """Return datasheet for model, or None when missing or points empty."""
    canonical = MODEL_ALIASES.get(model, model)
    fallback = merged.get(canonical)
    entry = merged.get(model, fallback)
    # Exact bundled model data must not be hidden by a hardware-profile alias.
    # Preserve the explicit canonical user override used by legacy alias imports.
    if (
        isinstance(fallback, dict)
        and fallback.get("source") == "user"
        and isinstance(entry, dict)
        and entry.get("source") != "user"
    ):
        entry = fallback
    if not isinstance(entry, dict):
        return None
    if not entry.get("nom_cop") and not entry.get("points"):
        return None
    return entry
