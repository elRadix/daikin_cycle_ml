"""Home Assistant wall-clock context for notification scheduling."""
from datetime import tzinfo

from homeassistant.core import HomeAssistant
from homeassistant.util import dt as dt_util


def ha_timezone(hass: HomeAssistant | None) -> tzinfo:
    """Resolve the configured HA timezone, falling back to HA's default."""
    name = getattr(getattr(hass, "config", None), "time_zone", None)
    zone = dt_util.get_time_zone(name) if isinstance(name, str) else None
    return zone or dt_util.DEFAULT_TIME_ZONE
