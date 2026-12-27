"""#1851: Home Assistant 2027.10 drops DeviceEntry.config_entries; one helper reads the owner."""
from pathlib import Path
from types import SimpleNamespace

from custom_components.daikin_cycle_ml import native_trim_discovery as discovery

ROOT = Path(discovery.__file__).parent


def test_the_owner_comes_from_the_new_field() -> None:
    device = SimpleNamespace(config_entry_id="a")
    assert discovery.device_belongs_to(device, "a")
    assert not discovery.device_belongs_to(device, "b")
    assert not discovery.device_belongs_to(SimpleNamespace(config_entry_id=None), None)


def test_only_the_helper_reads_the_old_field() -> None:
    users = [p.name for p in ROOT.rglob("*.py")
             if any(f"{name}.config_entries" in p.read_text("utf-8") for name in ("dev", "device"))]
    assert users == ["native_trim_discovery.py"]
