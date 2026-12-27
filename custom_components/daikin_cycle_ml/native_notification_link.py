"""#1617: a notification opens the Planner card itself, on the tab it is about."""
from __future__ import annotations

from collections.abc import Iterator
from typing import Any

from homeassistant.core import HomeAssistant
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers import device_registry as dr

from .const import DOMAIN
from .native_notification_setup import DEFAULT_PATH, LOCAL_PATH
from .native_profiles import HOT

CARD = "custom:daikin-planner-card"


def _cards(node: Any) -> Iterator[dict[str, Any]]:
    """Every Planner card in a view, also inside sections, stacks and conditional cards."""
    if isinstance(node, dict):
        if node.get("type") == CARD:
            yield node
        node = list(node.values())
    if isinstance(node, (list, tuple)):
        for item in node:
            yield from _cards(item)


async def find(hass: HomeAssistant, entry_id: str) -> str | None:
    """The first dashboard view with a Planner card of this heat pump."""
    boards = getattr(hass.data.get("lovelace"), "dashboards", None) or {}
    own: set[str | None] = {device.id for device in dr.async_entries_for_config_entry(dr.async_get(hass), entry_id)}
    if len(hass.config_entries.async_entries(DOMAIN)) == 1:
        own.update((None, ""))
    for key, board in sorted(boards.items(), key=lambda item: (item[0] not in (None, "lovelace"), str(item[0]))):
        try:
            config = await board.async_load(False)
        except HomeAssistantError:
            continue                    # not edited yet, or a file that cannot be read
        for index, view in enumerate(config.get("views") or ()):
            if any(card.get("device_id") in own for card in _cards(view)):
                name = str(view.get("path") or index)
                path = f"/{key or 'lovelace'}/{name}"
                return path if LOCAL_PATH.fullmatch(path) else f"/{key or 'lovelace'}/{index}"
    return None


def tab(mode: str, status: str, feature: str | None) -> str:
    """Where the card shows it: a question under Today, a plan under Plan, the rest in the log."""
    if mode == "ask" and status in ("pending", "proposed"):
        return "today"
    if mode == "plan":
        return "water" if feature == HOT else "plan"
    return "advice"


async def link(hass: HomeAssistant, entry_id: str, path: str, page: str, at: float) -> str:
    """The path of the settings, or the view DCM finds when that was left as it was."""
    if path == DEFAULT_PATH:
        path = await find(hass, entry_id) or path
    several = len(hass.config_entries.async_entries(DOMAIN)) > 1
    base, _, query = path.partition("?")
    # A saved link can itself come from an earlier notification. Keep unrelated
    # dashboard parameters, but never let old DCM parameters override this one.
    parts = [part for part in query.split("&") if part and
             part.partition("=")[0] not in ("dcm_tab", "dcm_at", "dcm_entry")]
    parts.extend((f"dcm_tab={page}", f"dcm_at={int(at)}"))
    if several:
        parts.append(f"dcm_entry={entry_id}")
    return base + "?" + "&".join(parts)
