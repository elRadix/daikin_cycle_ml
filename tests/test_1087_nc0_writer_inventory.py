"""Keep the shipped blueprint filename census complete when routes change."""

import re
from pathlib import Path

_ROOT = Path(__file__).resolve().parents[1]
_AUDIT = _ROOT / "docs" / "roadmap" / "NATIVE_CONTROL_NC0_LEGACY_WRITERS.md"


def test_every_bundled_blueprint_route_is_listed_once() -> None:
    directories = [_ROOT / "blueprints" / domain for domain in ("automation", "script")]
    assert all(directory.is_dir() for directory in directories)
    bundled = [
        path.stem
        for directory in directories
        for path in directory.rglob("*")
        if path.is_file() and path.suffix in {".yaml", ".yml"}
    ]
    doc = _AUDIT.read_text(encoding="utf-8")
    _, heading, remaining = doc.partition("## Bundled writer inventory\n")
    assert heading
    census = re.split(r"^#{2,3} ", remaining, maxsplit=1, flags=re.MULTILINE)[0]
    table = [line for line in census.splitlines() if line.startswith("|")]
    assert table[:2] == [
        "| Blueprint or script | Trigger / configured default | Selection, action and ownership boundary |",
        "| --- | --- | --- |",
    ]
    listed: list[str] = []
    for row in table[2:]:
        assert (match := re.match(r"^\| `([a-z0-9_]+)` [0-9]+\.[0-9]+\.[0-9]+ \|", row)), row
        listed.append(match.group(1))

    # Scope is the bundled route list, not the behavior of imported copies.
    # A new or removed bundled path must be reviewed in the static census.
    assert bundled and sorted(listed) == sorted(bundled)
    assert len(set(listed)) == len(listed)
