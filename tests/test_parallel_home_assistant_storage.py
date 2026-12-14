"""HA's writable configuration is isolated from other pytest workers."""
from pathlib import Path


def test_home_assistant_storage_is_inside_current_pytest_worker(hass, tmp_path_factory):
    config = Path(hass.config.config_dir).resolve()
    assert config.is_relative_to(tmp_path_factory.getbasetemp().resolve())
    assert config.is_dir()
