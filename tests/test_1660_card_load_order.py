"""#1660: a native card exists whatever file the browser finishes last, and a room setpoint can be a number."""
from __future__ import annotations

import json
import subprocess
from pathlib import Path

import pytest
from homeassistant.core import HomeAssistant
from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.daikin_cycle_ml.config_flow import DaikinCycleMLOptionsFlow
from custom_components.daikin_cycle_ml.const import DOMAIN
from custom_components.daikin_cycle_ml.coordinator import resolve_room_setpoint
from custom_components.daikin_cycle_ml.frontend import CARD_FILES

FOLDER = Path(__file__).parents[1] / "custom_components" / "daikin_cycle_ml" / "frontend"
HARNESS = """
const fs = require("fs"), vm = require("vm");
const { folder, tag, files } = JSON.parse(fs.readFileSync(0));
const code = Object.fromEntries(files.map((f) => [f, new vm.Script(fs.readFileSync(folder + "/" + f, "utf8"))]));
const missing = files.filter((last) => {
  const seen = new Map(), any = () => {};
  const w = { console: { info: any, warn: any, error: any }, setTimeout: any, addEventListener: any,
    HTMLElement: class {}, CustomEvent: class {}, Event: class {}, navigator: {}, location: { href: "" },
    document: { addEventListener: any, createElement: () => ({}), querySelector: any },
    customElements: { get: (n) => seen.get(n), define: (n, c) => seen.set(n, c), whenDefined: async () => {} } };
  w.window = w.globalThis = w;
  vm.createContext(w);
  for (const f of [...files.filter((x) => x !== last), last]) code[f].runInContext(w);
  return !seen.has(tag);
});
process.stdout.write(JSON.stringify(missing));
"""


@pytest.mark.parametrize("card", ["efficiency", "performance", "reports", "building", "planner"])
def test_any_file_can_be_the_last(card: str) -> None:
    files = [f for f in CARD_FILES if f.startswith(f"dcm-{card}-") or f == f"daikin-{card}-card.js"]
    done = subprocess.run(["node", "-e", HARNESS], capture_output=True, text=True, check=True, timeout=60,
                          input=json.dumps({"folder": str(FOLDER), "tag": f"daikin-{card}-card", "files": files}))
    assert len(files) > 2 and json.loads(done.stdout) == []


def test_a_fixed_room_setpoint(hass: HomeAssistant) -> None:
    fixed = {"room_setpoint_c": 21.0, "ref_indoor_c": 20.0}
    assert resolve_room_setpoint(hass, fixed, 19.0) == (21.0, "entity")          # the user's own choice
    assert resolve_room_setpoint(hass, {**fixed, "room_setpoint_c": None}, 19.0) == (19.0, "controller")
    # A chosen entity wins, and one that is away is not replaced by another target.
    both = {**fixed, "room_setpoint_entity": "input_number.room"}
    assert resolve_room_setpoint(hass, both, 19.0) == (19.0, "controller")
    hass.states.async_set("input_number.room", "22")
    assert resolve_room_setpoint(hass, both, 19.0) == (22.0, "entity")


async def test_the_fixed_value_can_be_cleared(hass: HomeAssistant) -> None:
    entry = MockConfigEntry(domain=DOMAIN, data={"source_type": "monolithic"}, options={"room_setpoint_c": 21.0})
    entry.add_to_hass(hass)
    flow = DaikinCycleMLOptionsFlow()
    flow.hass, flow.handler, flow.flow_id = hass, entry.entry_id, "fixture"
    result = await flow.async_step_device({"source_type": {"source_type": "monolithic"}, "sensors": {}})
    assert result["data"]["room_setpoint_c"] is None         # an empty field is left out of what the form sends
