"""Event loop clock for tests that freeze the time.

``from freezegun.api import real_monotonic`` does not give the real clock:
freezegun swaps that name for the frozen one in every module, except its own.
On a clock that stands still a due timer can stay a rounding error away from
firing. The event loop then spins (a million turns per test), starves the
worker threads and the test runs into its timeout on a busy machine.
"""
import time

from freezegun import api


def moving():
    """A loop clock that follows ``freezer.tick`` and also keeps running."""
    start = api.real_monotonic()
    return lambda: time.monotonic() + api.real_monotonic() - start
