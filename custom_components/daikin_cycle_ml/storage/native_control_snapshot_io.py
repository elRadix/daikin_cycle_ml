"""Private, synchronous atomic snapshot bytes; no codec, ownership, or runtime caller.

Callers must hold their own cooperative lease around the entire validated
read/compare/replace sequence. This module assumes a trusted local directory;
it does not certify filesystem durability, defend path aliases, or infer lineage.
"""

from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path
from tempfile import NamedTemporaryFile

from ..engine.native_control_journal_contract import CommitDisposition

MAX_SNAPSHOT_BYTES = 256 * 1024


@dataclass(frozen=True, slots=True)
class ByteReplaceResult:
    """Disk attempt receipt, not an authoritative journal or dispatch receipt."""

    disposition: CommitDisposition
    cleanup_ok: bool


def read_capped(path: Path, limit: int) -> bytes:
    """Read at most limit + 1 bytes; the extra byte lets callers detect overflow."""
    if type(limit) is not int or not 1 <= limit <= MAX_SNAPSHOT_BYTES:
        raise ValueError("invalid snapshot byte bound")
    with path.open("rb") as stream:
        return stream.read(limit + 1)


def sync_directory(directory: Path) -> None:
    """Request durability of directory metadata on the supported local filesystem."""
    fd = os.open(directory, os.O_RDONLY | os.O_DIRECTORY)
    try:
        os.fsync(fd)
    finally:
        os.close(fd)


def replace_bytes(path: Path, payload: bytes) -> ByteReplaceResult:
    """Replace bytes via a sibling file, synchronizing file then parent directory."""
    if type(payload) is not bytes or not 1 <= len(payload) <= MAX_SNAPSHOT_BYTES:
        return ByteReplaceResult(CommitDisposition.BEFORE_COMMIT_FAILURE, True)

    attempted = False
    cleanup_ok = True
    temporary: Path | None = None
    try:
        with NamedTemporaryFile(dir=path.parent, prefix=f".{path.stem}-", delete=False) as out:
            temporary = Path(out.name)
            out.write(payload)
            out.flush()
            os.fsync(out.fileno())
        attempted = True
        os.replace(temporary, path)
        sync_directory(path.parent)
        disposition = CommitDisposition.ACKED
    except OSError:
        disposition = CommitDisposition.UNKNOWN if attempted else CommitDisposition.BEFORE_COMMIT_FAILURE
    finally:
        if temporary is not None:
            try:
                temporary.unlink(missing_ok=True)
            except OSError:
                cleanup_ok = False

    return ByteReplaceResult(disposition, cleanup_ok)
