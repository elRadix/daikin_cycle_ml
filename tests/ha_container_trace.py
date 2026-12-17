"""Allowlisted synthetic events from the isolated container lab."""
import json
import os
import time
from pathlib import Path


def emit(case, event, **values):
    dest = os.environ.get("NCO_LAB_TRACE")
    if dest:
        row = dict(case=case, event=event, simulated_at=time.time(), simulation=True, **values)
        with Path(dest).open("a", encoding="utf-8") as file:
            file.write(json.dumps(row, allow_nan=False, sort_keys=True) + "\n")
