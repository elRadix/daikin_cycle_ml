"""Publish independent, verified SQLite copies without losing WAL history."""
from __future__ import annotations

import os
import shutil
import sqlite3
import tempfile
from contextlib import closing
from pathlib import Path


def database_destination_exists(path: Path) -> bool:
    """Refuse a destination with a main file or leftover SQLite sidecars."""
    return any(path.with_name(path.name + suffix).exists() for suffix in ("", "-wal", "-shm", "-journal"))


def _fsync_directory(path: Path) -> None:
    dir_fd = os.open(path, os.O_RDONLY)
    try:
        os.fsync(dir_fd)
    finally:
        os.close(dir_fd)


def _publish_safety_backup(snapshot: Path, destination: Path) -> None:
    """Copy the verified standalone snapshot, even across filesystems."""
    destination.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(dir=destination.parent, prefix=".dcm-backup-") as tmp:
        with snapshot.open("rb") as source:
            shutil.copyfileobj(source, tmp)
        tmp.flush()
        os.fsync(tmp.fileno())
        destination.hardlink_to(tmp.name)
        try:
            _fsync_directory(destination.parent)
        except OSError:
            destination.unlink(missing_ok=True)
            raise


def move_sqlite_db(
    live_db: Path, destination: Path, backup_path: Path | None = None,
) -> None:
    """Publish a verified standalone snapshot before retiring an inactive source.

    An optional safety backup is a separate file, not a second link to the
    writable destination. Failure before handoff leaves the original intact.
    """
    with closing(sqlite3.connect(f"{live_db.as_uri()}?mode=rw", uri=True, timeout=1)) as source:
        # The entry is unloaded. Hold SQLite's exclusive lock across the
        # snapshot and retirement as well, so another SQLite writer can't
        # commit between the backup and removal of the old database.
        source.execute("PRAGMA locking_mode=EXCLUSIVE")
        source.execute("BEGIN EXCLUSIVE")
        source.commit()
        # Checkpoint any recovered WAL and retire its sidecars before the
        # pathname is reused. SQLite refuses the switch if it cannot do so.
        if source.execute("PRAGMA journal_mode=DELETE").fetchone() != ("delete",):
            raise sqlite3.OperationalError("Could not close the live database journal")
        # An SHM file left behind by a crashed process is just an index for
        # the now-removed WAL. Exclusive locking doesn't use or clean it up.
        live_db.with_name(f"{live_db.name}-shm").unlink(missing_ok=True)

        # Prepare the backup in a private file and publish it only when
        # complete. Hard-link creation fails rather than overwriting a file
        # that appeared after the destination check.
        with tempfile.NamedTemporaryFile(dir=live_db.parent, prefix=".dcm-archive-") as tmp:
            snapshot = Path(tmp.name)
            with closing(sqlite3.connect(snapshot)) as backup:
                source.backup(backup)
                if backup.execute("PRAGMA quick_check(1)").fetchone() != ("ok",):
                    raise sqlite3.DatabaseError("SQLite snapshot integrity check failed")
            if database_destination_exists(destination):
                raise FileExistsError(destination)
            if backup_path is not None:
                _publish_safety_backup(snapshot, backup_path)

            destination.hardlink_to(snapshot)
            try:
                _fsync_directory(live_db.parent)
                live_db.unlink()
            except OSError:
                destination.unlink(missing_ok=True)
                raise
