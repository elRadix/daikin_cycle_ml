"""Tomorrow should show DCM provider temperatures without a frontend subscription."""
import json
import subprocess
from datetime import UTC, date, datetime, time, timedelta
from zoneinfo import ZoneInfo

import pytest

from custom_components.daikin_cycle_ml import plan_builder as pb
from custom_components.daikin_cycle_ml.const import CONF_WEATHER_ENTITY, DOMAIN
from homeassistant.core import SupportsResponse
from homeassistant.helpers import entity_registry as er
from tests.test_native_cards_responsive import _playwright
from tests import test_652_planner_card as card
from tests.test_planner_civil_day import _BROWSER

@pytest.mark.skipif(not _playwright(), reason="Playwright unavailable")
@pytest.mark.parametrize(("day", "count", "gap", "cached"), [
    (date(2026, 3, 29), 23, False, False),
    (date(2026, 10, 25), 25, False, False),
    (date(2026, 10, 25), 25, True, False),
    (date(2026, 10, 25), 25, False, True),
    (date(2026, 10, 25), 25, True, True),
    (date(2026, 10, 25), 25, "all", True),
])
async def test_tomorrow_has_native_forecast_on_dst_without_browser_weather_feed(hass, monkeypatch, day, count, gap, cached):
    z = "Europe/Brussels"
    zone = ZoneInfo(z)
    during_start = datetime.combine(day, time(), zone).timestamp()
    current_day = day - timedelta(days=1)
    now = datetime.combine(current_day, time(18), zone).timestamp()
    results = []
    registry = er.async_get(hass)
    entity = registry.async_get_or_create("weather", "open_meteo", "test_outlook").entity_id
    hass.states.async_set(entity, "cloudy", {"temperature_unit": "°C", "supported_features": 2})
    calls = []

    async def weather(call):
        calls.append(call.data["type"])
        return {entity: {"forecast": [
            {"datetime": datetime.fromtimestamp(during_start+k*3600, UTC).isoformat(),
             "temperature": 5.0, "cloud_coverage": 60.0}
            for k in range(-24, 48)
            if (k < 0 if gap == "all" else not gap or k not in (7, 8, 9))
        ]}}

    hass.services.async_register("weather", "get_forecasts", weather, supports_response=SupportsResponse.ONLY)

    async def plans(c):
        c.options = {**c.options, CONF_WEATHER_ENTITY: entity}
        plan_id = next(e.entity_id for e in er.async_entries_for_config_entry(registry, c.config_entry.entry_id)
                       if e.platform == DOMAIN and e.translation_key == "plan")
        for t in (now, now + 24*3600):
            if cached and t != now:
                hass.states.async_set(entity, "cloudy", {"temperature_unit": "°C", "supported_features": 2})
            await c._maybe_refresh_weather(t)
            if cached and t == now:
                hass.states.async_set(entity, "unavailable", {"temperature_unit": "°C", "supported_features": 2})
                t += 60
                await c._maybe_refresh_weather(t)
            await pb.async_refresh(hass, c, now=t)
            c.async_update_listeners()
            await hass.async_block_till_done()
            results.append(dict(hass.states.get(plan_id).attributes))
    base = await card._states(hass, monkeypatch, savings=False, hook=plans)
    pid = next(eid for eid, value in base["entities"].items() if value["translation_key"] == "plan")
    before, during = results
    assert calls == ["hourly", "hourly"]
    assert before["weather_entity"] == entity
    base["states"][entity] = {"state": "cloudy", "attributes": {"temperature_unit": "°C", "supported_features": 2}}
    assert before["input_freshness"]["weather"]["status"] == ("cached" if cached else "fresh")
    if gap != "all":
        assert any(row["ts"] >= during_start and row["src"] == "forecast" and row["v"] is not None
                   for row in before["outlook" if cached else "rolling"]["t_out"])
    assert ("weather" in before["outlook"].get("input_freshness", {})) is (cached and gap != "all")
    # Inspect the wired payload after verifying the user-visible rendering.
    missing = count if gap == "all" else 3 if gap else 0
    script = _BROWSER.replace('el.hass={...base,language:"en"};', """
      window.deniedWeatherSubscriptions = 0;
      el.hass={...base,language:"en", connection:{subscribeMessage: async () => {
        window.deniedWeatherSubscriptions++;
        throw {code:"unauthorized"};
      }}};
    """).replace("const slots=plot.locator", '''assert.ok(await p.evaluate(() => window.deniedWeatherSubscriptions > 0));
    assert.equal(await plot.locator("circle.plan-temperature.forecast").count(), d.expected,
      "Tomorrow should show all local DST-day slots already covered by DCM forecast");
    const picker = el.locator("[data-plan-hour]"), detail = el.locator(".plan-hour");
    await picker.selectOption("0");
    const first = await detail.innerText();
    assert.equal(first.includes(" °C · Forecast"), d.expected > 0, first);
    assert.equal(first.includes("Using saved data"), d.cached && d.expected > 0, first);
    if (d.gap === true) {
      await picker.selectOption("8");
      const missing = await detail.innerText();
      assert.ok(!missing.includes(" °C") && !missing.includes("Using saved data"), missing);
    }
    const slots=plot.locator''')
    result = subprocess.run(["node", "-e", script],
        input=json.dumps({"files": [str(card.FRONT / f) for f in card.FILES], "base": base,
            "pid": pid, "before": before, "during": during, "elapsed": count, "count": count, "zone": z, "expected": count-missing,
            "cached": cached, "gap": gap}),
        capture_output=True, text=True, timeout=30, check=False)
    assert result.returncode == 0, result.stderr

    assert len(before["outlook"]["t_out"]) == count
    absent = [row for row in before["outlook"]["t_out"] if row["v"] is None]
    assert len(absent) == missing
    if gap is True:
        assert [row["ts"] for row in absent] == [during_start+k*3600 for k in (7, 8, 9)]
    assert all(row["src"] is None for row in absent)
    assert all(row["src"] != "measured" for row in before["outlook"]["t_out"])
