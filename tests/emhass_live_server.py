"""Loopback-only EMHASS test server. No dispatch or external forecasts."""

import asyncio
import json
import os
from pathlib import Path
import tempfile
from unittest.mock import AsyncMock

base = Path(os.environ["PAIR_DIR"])
folder = Path(tempfile.mkdtemp())
os.environ.update(
    EMHASS_URL="http://127.0.0.1:18192/",
    EMHASS_KEY="demo-only",
    DATA_PATH=str(folder),
    CONFIG_PATH=str(folder / "config.json"),
    EMHASS_API_TOKEN=(base / "token").read_text().strip(),
)
from emhass import web_server as w, utils
from emhass.forecast import Forecast
from hypercorn.asyncio import serve
from hypercorn.config import Config


async def run():
    Forecast._get_weather_open_meteo = AsyncMock(return_value=None)
    await w._setup_paths()
    w._settle_layout_now()
    w.continual_publish_thread = []
    w.injection_dict = {}
    w.entity_path = folder
    paths = w.emhass_conf
    saved = json.loads(Path(paths["defaults_path"]).read_text())
    saved.update(
        set_use_pv=True,
        set_use_battery=True,
        battery_nominal_energy_capacity=10000,
        nominal_power_of_deferrable_loads=[3600.0, 750.0],
        operating_hours_of_each_deferrable_load=[2, 1],
    )
    saved["heat_topology"] = {
        "extend_deferrable_loads": True,
        "sources": [
            {
                "id": "hp",
                "type": "heatpump",
                "nominal_power": 1800,
                "treat_as_semi_cont": False,
                "supply_temperature": 35,
                "carnot_efficiency": 0.38,
            }
        ],
        "storage": [
            {
                "id": "home",
                "thermal_mass": 5.5,
                "loss_coefficient": 0.15,
                "start_temperature": 20.0,
                "min_temperatures": [19.0] * 48,
                "max_temperatures": [22.0] * 48,
                "desired_temperatures": 20.5,
                "thermal_loss": 0,
            },
            {
                "id": "dhw",
                "volume": 0.19,
                "start_temperature": 47,
                "thermal_loss": 0.05,
                "min_temperatures": [42.0] * 5 + [52.0] * 43,
                "max_temperatures": [55.0] * 48,
                "desired_temperatures": 54.0,
            },
        ],
        "flows": [
            {"from": "hp", "to": "home"},
            {"from": "hp", "to": "dhw", "supply_temperature": 55},
        ],
    }
    graph = saved["heat_topology"]
    del graph["storage"][0]["loss_coefficient"]
    graph["consumers"] = [
        dict(
            id="demand",
            target="home",
            type="building_demand",
            u_value=0.4,
            envelope_area=200,
            ventilation_rate=0.5,
            heated_volume=500,
            indoor_target_temperature=20,
        )
    ]
    if os.getenv("EMHASS_PLAIN"):
        saved.pop("heat_topology")
    (folder / "config.json").write_text(json.dumps(saved))
    local = dict(
        time_zone="Europe/Brussels",
        latitude=51.0,
        longitude=4.5,
        altitude=10.0,
        hass_url="http://127.0.0.1:18192/",
        long_lived_token="demo-only",
    )
    params = await utils.build_params(paths, local, saved, w.app.logger)
    await w.state_files.write_params(paths, paths["config_path"], params)
    setup = Config()
    setup.bind = ["127.0.0.1:18443"]
    setup.insecure_bind = ["127.0.0.1:18444"]     # plain HTTP, as EMHASS runs at most homes (#1896)
    setup.certfile = str(base / "server.crt")
    setup.keyfile = str(base / "server.key")
    await serve(w.app, setup)


asyncio.run(run())
