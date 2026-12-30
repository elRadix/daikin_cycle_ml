"""Avoid repeating the same Node module-loader check during test collection."""
from functools import lru_cache
import os
import shutil
import subprocess


@lru_cache(maxsize=8)
def _import_playwright(node: str, cwd: str, node_path: str | None, node_options: str | None) -> bool:
    # Resolution depends on the executable, cwd and Node's loader environment.
    # The cache is process-local; the CI browser installer runs before pytest.
    # It does NOT cache Chromium launch or test execution.
    return subprocess.run([node, "-e", "require('playwright')"], cwd=cwd,
                          capture_output=True, check=False).returncode == 0


def playwright_available() -> bool:
    """Check Playwright once per stable loader environment, not once per test."""
    node = shutil.which("node")
    return node is not None and _import_playwright(
        node, os.getcwd(), os.environ.get("NODE_PATH"), os.environ.get("NODE_OPTIONS"))
