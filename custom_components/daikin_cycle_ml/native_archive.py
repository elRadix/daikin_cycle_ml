"""Immutable policy archives for rollback and isolated Home Assistant replay.

No deployment or service API. Compilation does not enroll a writer.
"""
from __future__ import annotations

import json
import sqlite3
import time
from hashlib import sha256
from typing import Any

from homeassistant.components.blueprint import models, schemas
from homeassistant.util.yaml import parse_yaml

from .engine.native_feature_inventory import inventory
from .native_journal import digest, encode

PREFIX = "native.runtime.policy.1."


def preserve(db: sqlite3.Connection, entry: str, scope: str, instance: str, original: dict[str, Any],
             artifact: bytes, enabled: bool) -> None:
    """Write the full validated source once, in the same transaction as the settings."""
    use = original["use_blueprint"]
    copy = inventory(entry, instance, use["path"], artifact, enabled, use.get("input", {}))
    if not scope or not copy or original.keys() - {"id", "alias", "description", "use_blueprint"}:
        raise ValueError("Unverified original")
    body = encode({"entry": entry, "scope": scope, "instance": instance, "original": original,
                   "enabled": enabled, "artifact": artifact.decode(), "digest": copy.digest})
    key = PREFIX + scope
    row = db.execute("SELECT value_json FROM model_state WHERE key=?", (key,)).fetchone()
    if row:
        # A later disable must never overwrite the initial enabled state.
        first = recover(db, entry, scope)
        if encode({**first, "enabled": enabled}) != body:
            raise ValueError("Conflicting policy archive")
    else:
        db.execute("INSERT INTO model_state(key,value_json,updated_ts) VALUES(?,?,?)",
                   (key, encode([digest(body), body]), time.time()))


def recover(db: sqlite3.Connection, entry: str, scope: str) -> dict[str, Any]:
    row = db.execute("SELECT value_json FROM model_state WHERE key=?", (PREFIX + scope,)).fetchone()
    if not row:
        raise ValueError("Missing policy archive")
    checksum, body = json.loads(row[0])
    data: dict[str, Any] = json.loads(body)
    use = data["original"]["use_blueprint"]
    raw = data["artifact"].encode()
    if (digest(body) != checksum or data["entry"] != entry or data["scope"] != scope
            or sha256(raw).hexdigest() != data["digest"]
            or not inventory(entry, data["instance"], use["path"], raw, data["enabled"], use.get("input", {}))):
        raise ValueError("Invalid policy archive")
    return data


def offline_config(db: sqlite3.Connection, entry: str, scope: str) -> dict[str, Any]:
    """Expand only a pinned original. The result belongs in isolated HA with simulated services."""
    data = recover(db, entry, scope)
    original = data["original"]
    domain = data["instance"].split(".")[0]
    use = original["use_blueprint"]
    parsed = parse_yaml(data["artifact"])
    assert isinstance(parsed, dict)
    policy = models.Blueprint(parsed, expected_domain=domain,
                              path=use["path"], schema=schemas.BLUEPRINT_SCHEMA)
    inputs = models.BlueprintInputs(policy, original)
    inputs.validate()
    result: dict[str, Any] = inputs.async_substitute()
    if domain == "automation":
        result["initial_state"] = data["enabled"]
    return result
