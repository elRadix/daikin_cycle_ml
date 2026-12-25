"""#435 / #198: resolve any Daikin model code a user knows to our model key.

Users often know only the code on their indoor unit or on the app
("EHBX08EF6V"), not the outdoor unit whose datasheet we hold
("ERGA06EAV3"). This module maps:

- outdoor codes and their variants (``ERGA06EAV3H7``, ``EPRA14DAV37``)
  to the model key, via the exact list, ``MODEL_ALIASES`` and a prefix
  match on the known keys;
- indoor / kit codes (wall-mounted, floor-standing, ECH2O, monobloc
  sub-variants) to the outdoor units they are sold with. One indoor size
  can pair with several outdoor sizes (an 08 indoor unit runs an ERGA06
  or an ERGA08): then the candidates are returned and the user picks.

Pairings follow the ESPAltherma definition names (data/as_numbers.json,
beta 3548ea2: "ERGA E EHV-EHB-EHVZ ... 04-08kW", "EPRA E ETV-ETB ...
8-12kW", ...) and Daikin's combination tables cited in datasheets.json.
Legacy-only outdoor codes remain identifiable for existing entries and
diagnostics, but are not eligible for new setup. No Home Assistant imports.
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Any

from ..model_inventory import MONITORING_MODELS
from ..const import (
    MODEL_ALIASES,
    MODEL_BASISPROFIEL,
    MODEL_CHOICES,
    MODEL_CUSTOM,
    MODEL_EBLA14D3W1,
    models_in_family,
    SOURCE_SENSOR_ENTITY,
    SOURCE_TYPE_AUTO,
    SOURCE_TYPE_INDIVIDUAL,
    SOURCE_TYPE_MONOLITHIC,
    SOURCE_TYPE_P1P2,
)

# (indoor-code pattern, {size: candidate model keys}, series label)
# The pattern captures the indoor size; the series letter after the size
# (or after the tank / ECH2O part: S18, SU23, P30, ...) selects the range.
# #558: the tank part can be one digit too (ETVX12S3EJ9W)
_TANK = r"(?:S\d{1,2}|SU\d{2}|P\d{2})?"
_INDOOR_RULES: list[tuple[re.Pattern[str], dict[str, list[str]], str]] = [
    # Altherma 3 R split, E series: EHBH/EHBX (wall), EHVH/EHVX/EHVZ
    # (floor-standing), EHSH/EHSX(B) (ECH2O) + ERGA04-08EAV3 / ERGA08EVH7
    # (#573: EHBH08EF6V + ERGA08EVH7)
    (
        re.compile(r"^[ER]H[BVS][HXZ]B?(04|08)" + _TANK + r"E"),
        {"04": ["erga04eav3"], "08": ["erga06eav3", "erga08eav3", "erga08evh7"]},
        "Altherma 3 R (ERGA E)",
    ),
    # Altherma 3 H MT, E series 8-12 kW: ETB/ETV/ETVZ/ETS + EPRA
    (
        re.compile(r"^ET[BVS][HXZ]B?(12)" + _TANK + r"E"),
        {"12": ["epra08eav3", "epra10eav3", "epra12eav3"]},
        "Altherma 3 H MT (EPRA E 8-12 kW)",
    ),
    # #522: Altherma 3 R MT, E series 8-12 kW: ELB/ELV/ELVZ/ELS + ERRA
    # (Daikin catalogue: every ELxx 12 E table is "+ ERRA08-12EV3/EW1")
    (
        re.compile(r"^EL[BVS][HXZ]B?(12)" + _TANK + r"E"),
        {"12": ["erra08eav3", "erra10eav3", "erra12eav3"]},
        "Altherma 3 R MT (ERRA E 8-12 kW)",
    ),
    # Altherma 3 H HT, 14-18 kW (D and E indoor series): ETB/ETV/ETVZ/ETS 16
    (
        re.compile(r"^ET[BVS][HXZ]B?(16)" + _TANK + r"[DE]"),
        {"16": ["epra14dav3", "epra16dav3", "epra18dav3"]},
        "Altherma 3 H HT (EPRA 14-18 kW)",
    ),
    # Altherma 3 R high capacity: EABH/EABX, EAVH/EAVX/EAVZ 16 + EPGA D
    (
        re.compile(r"^EA[BV][HXZ](16)" + _TANK + r"D"),
        {"16": ["epga11dav3", "epga14dav3", "epga16dav3"]},
        "Altherma 3 R (EPGA D 11-16 kW)",
    ),
    # Altherma 3 R, D series 11-16 kW: EBB/EBV/EBVZ/EBS + ERLA D
    (
        re.compile(r"^EB[BVS][HXZ]B?(11|16)" + _TANK + r"D"),
        {"11": ["erla11dav3"], "16": ["erla14dav3", "erla16dav3"]},
        "Altherma 3 R (ERLA D 11-16 kW)",
    ),
]

# Monobloc units: the outdoor unit IS the model; map its sub-variants.
_MONOBLOC_RULES: list[tuple[re.Pattern[str], str]] = [
    (re.compile(r"^EBLA0?(04|06|08)E2?3?V3"), "ebla{0}ev3"),
    # EBLA09 D: one datasheet (3-phase W1); the V3 variants share it
    (re.compile(r"^EBLA0?(09)DA3?(?:V3|W1)"), "ebla{0}da3w1"),
    (re.compile(r"^EDLA0?(09|11|14|16)DA?3?(?:V3|W1)"), "edla{0}d3v3"),
    (re.compile(r"^EBLQ0?(11|14|16)CA?W1$"), "eblq{0}cw1"),
    (re.compile(r"^[ER]BLQ0?(05|07|11|14|16)CA?V3$"), "eblq{0}cv3"),
    (re.compile(r"^[ER]DLQ0?(05|07|11|14|16)CA?V3$"), "edlq{0}cv3"),
]

# Indoor families ESPAltherma knows but we hold no datasheet for: the user
# gets the basic profile (cycle analytics work; datasheet COP does not).
_NO_DATASHEET_RULES: list[tuple[re.Pattern[str], str]] = [
    (re.compile(r"^[ER]H[BVS][HXZ]B?(04|08)" + _TANK + r"D"), "Altherma 3 R (ERGA D)"),
    (re.compile(r"^[ER]H[BVF][HXZ]B?\d{2}" + _TANK + r"C"), "Altherma LT (ERLQ / ERHQ)"),
    (re.compile(r"^EHFH|^EHFZ"), "Altherma 3 R (ERLA03 D)"),
    # #533: EDLA04-08E (E2V3 / E3V3) now has a datasheet (edla04ev3 ...)
    (re.compile(r"^EBLA(11|14|16)D"), "Altherma 3 H monobloc"),
    (re.compile(r"^[ER]GSQ|^THERMALIA"), "Altherma GEO2"),
    (re.compile(r"^EKHWET|^CKHWS"), "Altherma DHW heat pump"),
    (re.compile(r"^EGS|^EWS"), "Altherma 3 GEO"),
    (re.compile(r"^EW[AY][AQ]"), "Daikin mini chiller"),
    (re.compile(r"^EP[BSV][XZ]"), "Altherma 4 (indoor code; pick your EPSK outdoor unit)"),
]


@dataclass(frozen=True)
class ModelMatch:
    """Result of resolving free text to a model key."""

    kind: str  # "exact" | "alias" | "indoor" | "ambiguous" | "no_datasheet" | "unknown"
    key: str | None = None
    candidates: list[str] = field(default_factory=list)
    series: str = ""
    code: str = ""


# Datasheets flagged as non-catalogue (``verified: false`` in
# data/datasheets.json, #393): never suggested. Pinned against the JSON by
# tests/test_435_model_catalog.py (no file I/O in the config flow).
FLAGGED_NON_CATALOGUE: frozenset[str] = frozenset({
    "epga10dav3", "epra04eav3", "epra06eav3", "epra11eav3", "epra14eav3",
    "epra16eav3", "epra18eav3", "erla04dav3", "erla06dav3", "erla08dav3",
    "erla12dav3",
})


def setup_model_key(value: Any, *, existing: str | None = None) -> str | None:
    """Resolve eligible setup submissions, preserving only this entry's old model."""
    if not isinstance(value, str):
        return None
    code = value.strip().lower()
    if existing and code == existing.strip().lower():
        return existing
    # Prefer an exact selectable variant over aliases that share its datasheet.
    key = code if code in MODEL_CHOICES else MODEL_ALIASES.get(code, code)
    if key not in MODEL_CHOICES or key in FLAGGED_NON_CATALOGUE:
        return None
    return key


def setup_models(family: str | None = None, *, existing: str | None = None) -> list[str]:
    """Ordered choices for setup, not the persisted-data/diagnostics catalogue."""
    candidates = MODEL_CHOICES if family is None else models_in_family(family)
    return [model for model in candidates if setup_model_key(model, existing=existing) is not None]


def resolve_setup_text(text: str, *, existing: str | None = None) -> ModelMatch:
    """Don't remap an identified legacy code to a different supported model."""
    match = resolve_model_text(text)
    if match.key is not None and setup_model_key(match.key, existing=existing) is None:
        return ModelMatch(kind="legacy_only", code=match.code)
    candidates = [m for m in match.candidates if setup_model_key(m, existing=existing) is not None]
    return ModelMatch(kind=match.kind, key=match.key, candidates=candidates, series=match.series, code=match.code)


# These datasheets apply to the exact variant and explicit aliases only.
# Do not choose the EBLA14 W1 profile for a different phase/variant just
# because it shares a family and size prefix (#670).
_EXACT_VARIANTS = frozenset({MODEL_EBLA14D3W1})


def _tokens(text: str) -> list[str]:
    """Upper-case alphanumeric tokens, longest first within the input order."""
    return [t for t in re.split(r"[^A-Z0-9]+", text.upper()) if len(t) >= 4]


def _outdoor_key(token: str) -> tuple[str, str] | None:
    """(key, kind) for an outdoor / monobloc code, or None."""
    low = token.lower()
    choices = [m for m in MODEL_CHOICES if m not in (MODEL_BASISPROFIEL, MODEL_CUSTOM)]
    if low in choices:
        return low, "exact"
    if low in MODEL_ALIASES:
        return MODEL_ALIASES[low], "alias"
    loose_keys = [key for key in choices + list(MODEL_ALIASES)
                  if MODEL_ALIASES.get(key, key) not in _EXACT_VARIANTS
                  and MODEL_ALIASES.get(key, key) not in MONITORING_MODELS]
    # longest known key the code starts with (ERGA06EAV3H7 -> erga06eav3)
    for key in sorted(loose_keys, key=len, reverse=True):
        if low.startswith(key):
            return MODEL_ALIASES.get(key, key), "alias"
    # #615: a code without its suffix (EHYHBH08AA from the label, without
    # V3) resolves when every known code it starts matches one model
    if len(low) >= 8:
        hits = {MODEL_ALIASES.get(key, key) for key in loose_keys if key.startswith(low)}
        if len(hits) == 1:
            return hits.pop(), "alias"
    for pat, tmpl in _MONOBLOC_RULES:
        m = pat.match(token)
        if m:  # every template yields a model key (pinned by the tests)
            return tmpl.format(m.group(1)), "alias"
    return None


# #198: family + size, optionally the series letter ("ERGA06",
# "EPGA11DV", "ERLA11DV37", "EPRA14DAW1"). A given series letter must match
# the key's (EBLA08DAV3 is the D series, not our EBLA08EV3). Three-phase
# (W1) codes prefer a three-phase datasheet and otherwise use the
# single-phase one of the same unit and size.
_FAMILY_SIZE = re.compile(r"^([A-Z]{4})(\d{2})([A-Z])?")


def _family_size_keys(token: str) -> list[str]:
    m = _FAMILY_SIZE.match(token)
    if not m:
        return []
    stem, series = (m.group(1) + m.group(2)).lower(), (m.group(3) or "").lower()
    keys = [
        k for k in MODEL_CHOICES
        if k.startswith(stem) and setup_model_key(k) is not None and k not in _EXACT_VARIANTS
        and k not in MONITORING_MODELS
        and (not series or k[6:7] == series)
    ]
    if "W1" in token[6:]:
        keys = [k for k in keys if "w" in k[6:]] or keys
    return sorted(keys)


def resolve_model_text(text: str) -> ModelMatch:
    """Resolve what the user typed (indoor, outdoor or both) to a model."""
    tokens = _tokens(text or "")
    # An outdoor code anywhere in the text wins ("EHBX08EF6V + ERGA06EAV3").
    for tok in tokens:
        hit = _outdoor_key(tok)
        if hit is not None and MONITORING_MODELS.get(hit[0]) != "lt":
            return ModelMatch(kind=hit[1], key=hit[0], candidates=[hit[0]], code=tok)
    for tok in tokens:
        hit = _outdoor_key(tok)
        if hit is not None:
            return ModelMatch(kind=hit[1], key=hit[0], candidates=[hit[0]], code=tok)
    for tok in tokens:
        keys = _family_size_keys(tok)
        if len(keys) == 1:
            return ModelMatch(kind="alias", key=keys[0], candidates=keys, code=tok)
        if keys:
            return ModelMatch(kind="ambiguous", candidates=keys, code=tok)
    for tok in tokens:
        for pat, sizes, series in _INDOOR_RULES:
            m = pat.match(tok)
            if not m:
                continue
            cands = [
                k for k in sizes.get(m.group(1), [])
                if setup_model_key(k) is not None
            ]
            if len(cands) == 1:
                return ModelMatch(
                    kind="indoor", key=cands[0], candidates=cands,
                    series=series, code=tok,
                )
            if cands:
                return ModelMatch(
                    kind="ambiguous", candidates=cands, series=series, code=tok,
                )
        for pat, series in _NO_DATASHEET_RULES:
            if pat.match(tok):
                return ModelMatch(kind="no_datasheet", series=series, code=tok)
    return ModelMatch(kind="unknown", code=tokens[0] if tokens else "")


# Family dropdown hint: the indoor-unit prefixes sold with each outdoor
# family, so a user who only knows the indoor code finds the family.
INDOOR_HINT_BY_FAMILY: dict[str, str] = {
    "erga": "EHB/EHV/EHVZ/EHS (E series)",
    "epra": "ETB/ETV/ETVZ/ETS",
    "erra": "ELB/ELV/ELVZ/ELS (E series)",
    "epga": "EAB/EAV/EAVZ",
    "erla": "EBB/EBV/EBVZ/EBS",
    "evlq": "EHYHBH/EHYHBX",
    "ekhbrd": "EKHBRD (hydrobox)",
}


def indoor_units_for(model_key: str) -> list[str]:
    """Indoor-unit code stems sold with this outdoor model (for labels)."""
    out: list[str] = []
    stems = {
        "Altherma 3 R (ERGA E)": "EHBH/EHBX, EHVH/EHVX/EHVZ, EHSH/EHSX",
        "Altherma 3 H MT (EPRA E 8-12 kW)": "ETBH/ETBX, ETVH/ETVX/ETVZ, ETSH/ETSX",
        "Altherma 3 R MT (ERRA E 8-12 kW)": "ELBH/ELBX, ELVH/ELVX/ELVZ, ELSH/ELSX",
        "Altherma 3 H HT (EPRA 14-18 kW)": "ETBH/ETBX, ETVH/ETVX/ETVZ, ETSH/ETSX",
        "Altherma 3 R (EPGA D 11-16 kW)": "EABH/EABX, EAVH/EAVX/EAVZ",
        "Altherma 3 R (ERLA D 11-16 kW)": "EBBH/EBBX, EBVH/EBVX/EBVZ, EBSH/EBSX",
    }
    for _pat, sizes, series in _INDOOR_RULES:
        for size, keys in sizes.items():
            if model_key in keys:
                out.append(f"{stems[series]} {size}")
    return out


def detected_unit_model(
    hass: Any, *, source_entity: str | None = None, individual_prefix: str | None = None,
) -> str:
    """Read unit model only from the selected source, or discover an unambiguous code."""
    codes: list[Any] = []
    if source_entity is None and individual_prefix is None:
        source_entity = SOURCE_SENSOR_ENTITY
        for state in hass.states.async_all("sensor"):
            if state.entity_id.endswith("_unit_model"):
                codes.append(state.state)
            codes.append((getattr(state, "attributes", None) or {}).get("Unit model"))
    if source_entity:
        mono = hass.states.get(source_entity)
        codes.append((getattr(mono, "attributes", None) or {}).get("Unit model"))
    if individual_prefix:
        codes.append(getattr(hass.states.get(f"{individual_prefix}unit_model"), "state", None))
    found: dict[str, str] = {}
    for code in codes:
        if isinstance(code, str) and resolve_model_text(code).kind in (
            "exact", "alias", "indoor", "ambiguous",
        ):
            clean = code.strip()[:64]
            found.setdefault(clean.upper(), clean)
    reported = next(iter(found.values())) if len(found) == 1 else ""
    outdoor, indoor = onecta_unit_models(hass)
    # #1651: Onecta names the outdoor unit, which is the model itself. ESPAltherma reads
    # the indoor unit from the hydro board; when Onecta names another indoor unit, the two
    # do not describe one heat pump and nothing is detected.
    if outdoor and resolve_model_text(outdoor).kind in ("exact", "alias"):
        if reported and reported.upper() not in {outdoor.upper(), indoor.upper()}:
            return ""
        return outdoor
    return reported


def onecta_unit_models(hass: Any) -> tuple[str, str]:
    """The outdoor and indoor model of the only Daikin heat pump in Onecta, or ("", "").

    Daikin Onecta 6.2 registers them as child devices "<gateway>_outdoorUnit" and
    "<gateway>_indoorUnitHydro" of the unit. Two units under different gateways are two heat pumps."""
    from homeassistant.core import HomeAssistant
    from homeassistant.helpers import device_registry as dr

    if not isinstance(hass, HomeAssistant):
        return "", ""           # a states-only view (diagnostics replay) has no device registry
    parts: dict[str, list[tuple[str, Any]]] = {"_outdoorUnit": [], "_indoorUnitHydro": []}
    registry = dr.async_get(hass)
    devices = {device.id: device for entry in hass.config_entries.async_entries("daikin_onecta")
               for device in dr.async_entries_for_config_entry(registry, entry.entry_id)}
    for device in devices.values():
        for domain, name in device.identifiers:
            for suffix, models in parts.items():
                if domain == "daikin_onecta" and name.endswith(suffix) and device.model:
                    models.append((str(device.model).strip()[:64], (name.removesuffix(suffix), device.via_device_id)))
    outdoor, indoor = parts["_outdoorUnit"], parts["_indoorUnitHydro"]
    if len(outdoor) != 1 or len(indoor) > 1 or (indoor and indoor[0][1] != outdoor[0][1]):
        return "", ""
    return outdoor[0][0], indoor[0][0] if indoor else ""


def model_check(hass: Any, model: str | None, *, coord: Any = None) -> dict[str, Any]:
    """#522 diagnostics: does the configured model fit the entry's reported unit?"""
    mode = getattr(coord, "source_type", None)
    if mode == SOURCE_TYPE_AUTO:
        mode = (getattr(coord, "_source_resolution", None) or {}).get("chosen") or mode
    if mode in (SOURCE_TYPE_MONOLITHIC, SOURCE_TYPE_INDIVIDUAL, SOURCE_TYPE_AUTO, SOURCE_TYPE_P1P2):
        # Empty strings deliberately disable unscoped discovery. A bridge
        # without an ESPAltherma source cannot prove which unit reported a code.
        code = detected_unit_model(
            hass,
            source_entity=getattr(coord, "source_entity", "") if mode in (SOURCE_TYPE_MONOLITHIC, SOURCE_TYPE_AUTO) else "",
            individual_prefix=getattr(coord, "individual_prefix", "") if mode in (SOURCE_TYPE_INDIVIDUAL, SOURCE_TYPE_AUTO) else "",
        )
    else:
        code = detected_unit_model(hass)
    if not code:
        return {"unit_model": None}
    match = resolve_model_text(code)
    return {
        "unit_model": code,
        "configured": model,
        "candidates": list(match.candidates),
        "matches": model in match.candidates or model == match.key,
    }
