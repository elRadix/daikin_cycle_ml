"""Frontend: serve and load the native Lovelace card(s) of Daikin Cycle ML.

The cards are served from the integration folder and added to every
dashboard with ``add_extra_js_url``: users add
``type: custom:daikin-daily-summary-card`` or
``type: custom:daikin-efficiency-card`` or
``type: custom:daikin-performance-card`` or
``type: custom:daikin-reports-card`` without installing anything
or adding a Lovelace resource. The URL carries the integration version and
a hash of the file, so browsers and the app fetch a card that changed
instead of a cached one, also when the version stayed the same (#1559).
"""
from __future__ import annotations

import asyncio
import hashlib
import logging
from pathlib import Path

from homeassistant.components.frontend import add_extra_js_url
from homeassistant.components.http import StaticPathConfig  # type: ignore[attr-defined]
from homeassistant.core import HomeAssistant

from ..const import DOMAIN, VERSION

_LOGGER = logging.getLogger(__name__)

URL_BASE = f"/{DOMAIN}_frontend"
CARD_FILES = (
    # #588: the Setup tab shared by every native card (first: the cards mount it)
    "dcm-setup.js",
    "dcm-defrost-learning.js",  # read-only learning projection shared across cards
    "daikin-daily-summary-card.js",
    # efficiency card: the parts register themselves, the element is
    # defined once all of them are loaded (any order)
    "dcm-efficiency-data.js",
    "dcm-efficiency-live-window.js",
    "dcm-efficiency-live-ui.js",
    "dcm-efficiency-assess.js",
    "dcm-efficiency-charts.js",
    "dcm-efficiency-verdicts.js",
    "dcm-efficiency-i18n.js",
    "dcm-efficiency-render.js",
    "dcm-efficiency-diagnose.js",
    "dcm-efficiency-control.js",
    "dcm-efficiency-ctltext.js",   # #617: the Control tab's texts
    "dcm-blueprint-manager.js",   # #1006: read-only blueprint update review
    "dcm-efficiency-bpsync.js",    # #625: blueprint settings sync + updates
    "dcm-efficiency-safety.js",    # #646: held values + Release all, budget, readiness
    "dcm-efficiency-recovery.js",  # #1570: the room around a hot-water run
    "dcm-efficiency-curve.js",     # #1572: the curve as on the Daikin controller
    "dcm-efficiency-ui.js",        # #617: rows that open, graph stats
    "dcm-efficiency-dyntext.js",   # #623: warm-up / held-back tracker texts
    "daikin-efficiency-card.js",
    # performance card (#467): same pattern, two parts + element
    "dcm-performance-model.js",
    "dcm-performance-render.js",
    "daikin-performance-card.js",
    # reports card (#508): three parts + element
    "dcm-reports-model.js",
    "dcm-reports-i18n.js",
    "dcm-reports-render.js",
    "dcm-reports-charts.js",
    "daikin-reports-card.js",
    # building card (#495): three parts + element
    "dcm-building-model.js",
    "dcm-building-i18n.js",
    "dcm-building-render.js",
    "dcm-building-live.js",
    "daikin-building-card.js",
    # planner card (#652, v2.0 #672): eight parts + element
    "dcm-planner-model.js",
    "dcm-planner-i18n.js",
    "dcm-planner-render.js",
    "dcm-planner-water.js",
    "dcm-planner-styles.js",
    "dcm-planner-today.js",
    "dcm-planner-views.js",
    "dcm-planner-settings.js",
    "dcm-planner-control.js",
    "dcm-planner-tour.js",
    "dcm-planner-plan.js",
    "dcm-planner-besttime.js",
    "dcm-planner-advice.js",
    "dcm-planner-target.js",
    "dcm-planner-week.js",
    "dcm-planner-asks.js",
    "dcm-planner-health.js",
    "dcm-planner-battery.js",
    "dcm-planner-words.js",
    "dcm-planner-look.js",
    "dcm-planner-day.js",
    "dcm-planner-pages.js",
    "daikin-planner-card.js",
    "dcm-native-words.js",
    "dcm-native-commission.js",
)
_REGISTERED = f"{DOMAIN}_frontend_registered"


def card_urls() -> list[str]:
    """Module URLs of the cards with version and content hash (reads the files)."""
    folder = Path(__file__).parent
    return [f"{URL_BASE}/{name}?v={VERSION}-{hashlib.sha256((folder / name).read_bytes()).hexdigest()[:10]}"
            for name in CARD_FILES]


async def async_register_frontend(hass: HomeAssistant) -> None:
    """Serve the card folder and load the cards on every dashboard (once)."""
    if hass.data.get(_REGISTERED):
        return
    if getattr(hass, "http", None) is None:  # no HTTP server (tests, safe mode)
        _LOGGER.debug("HTTP not available: Daikin Cycle ML card not served")
        return
    local_path = Path(__file__).parent
    try:
        await hass.http.async_register_static_paths([
            StaticPathConfig(URL_BASE, str(local_path), True)
        ])
        urls = await asyncio.to_thread(card_urls)
        for url in urls:
            add_extra_js_url(hass, url)
    except Exception:  # a card must never break the integration
        _LOGGER.exception("Failed to register the Daikin Cycle ML card")
        return
    hass.data[_REGISTERED] = True
    _LOGGER.debug("Daikin Cycle ML card registered: %s", urls)
