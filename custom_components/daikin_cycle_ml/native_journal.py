"""One durable native control slot in the existing per-installation database."""
from __future__ import annotations

import json
import sqlite3
import time
from contextlib import closing
from dataclasses import asdict, dataclass, field, replace
from hashlib import sha256
from pathlib import Path
from typing import Any

from homeassistant.core import HomeAssistant

CONSENT_S = 1800.0      # a request for permission is valid this long; one from a plan: ask_until

KEY = "native.runtime.1"


def encode(value: Any) -> str:
    return json.dumps(value, sort_keys=True, separators=(",", ":"), allow_nan=False)


def digest(value: str) -> str:
    return sha256(value.encode()).hexdigest()


@dataclass(frozen=True, slots=True)
class Record:
    entry: str
    original: str = field(repr=False)
    revision: int = 0
    phase: str = "shadow"
    route: str = ""
    mode: str = "off"
    command: str = field(default="", repr=False)
    sequence: int = 0
    removed: bool = False
    autonomy: str = field(default="", repr=False)

    @property
    def native(self) -> bool:
        return self.original.startswith("{") and json.loads(self.original).get("anchor") == "native_trim_v1"

    def bytestring(self) -> str:
        fields = asdict(self)
        if not self.autonomy:
            # Keep existing supervised journal bytes and CAS comparisons valid.
            del fields["autonomy"]
        data = encode(fields)
        return encode([digest(data), data])


def load(path: Path, entry: str) -> Record | None:
    with closing(sqlite3.connect(path.as_uri()+"?mode=ro", uri=True, timeout=5)) as db:
        row = db.execute("SELECT value_json FROM model_state WHERE key=?", (KEY,)).fetchone()
    if row is None:
        return None
    _, body = json.loads(row[0])
    result = Record(**json.loads(body))
    if (result.bytestring() != row[0] or result.entry != entry or type(result.revision) is not int
            or result.revision < 1 or not result.original):
        raise ValueError("Invalid native journal")
    return result


def _commit(path: Path, prior: Record, current: Record, claim: tuple[str, ...]) -> None:
    with closing(sqlite3.connect(path.as_uri()+"?mode=rw", uri=True, timeout=5)) as db, db:
        db.execute("BEGIN IMMEDIATE")
        if current.phase in ("disabling", "active", "sending", "deleting") and not prior.command:
            if db.execute("SELECT 1 FROM model_state WHERE key GLOB 'nc1.comfort_trim.preferences*'").fetchone():
                raise ValueError("Saved preferences require a new migration review")
        for identifier in claim:
            db.execute("INSERT INTO model_state(key,value_json,updated_ts) VALUES(?,?,?)",
                       (KEY+".used."+digest(identifier), encode(current.revision), time.time()))
        if prior.revision == 0:
            db.execute("INSERT INTO model_state(key,value_json,updated_ts) VALUES(?,?,?)",
                       (KEY, current.bytestring(), time.time()))
        else:
            changed = db.execute("UPDATE model_state SET value_json=?,updated_ts=? WHERE key=? AND value_json=?",
                                 (current.bytestring(), time.time(), KEY, prior.bytestring()))
            if changed.rowcount != 1:
                raise ValueError("Stale native owner")
    if load(path, current.entry) != current:
        raise ValueError("Unconfirmed native transition")


@dataclass(frozen=True)
class Journal:
    hass: HomeAssistant
    path: Path
    entry: str

    async def read(self) -> Record | None:
        return await self.hass.async_add_executor_job(load, self.path, self.entry)

    async def advance(self, prior: Record, phase: str, *, claim: tuple[str, ...] = (), **changes: Any) -> Record:
        if prior.entry != self.entry:
            raise ValueError("Foreign native owner")
        current = replace(prior, phase=phase, revision=prior.revision+1, **changes)
        await self.hass.async_add_executor_job(_commit, self.path, prior, current, claim)
        return current
