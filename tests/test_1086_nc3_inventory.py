"""NC3 independent inventory check against every packaged and archived artifact."""
from hashlib import sha256
from pathlib import Path
import re

import pytest
import yaml

from custom_components.daikin_cycle_ml.engine.native_feature_inventory import _ARTIFACTS, inventory

ARTIFACTS = sorted([*Path("blueprints").rglob("*.yaml"), *Path("tests/fixtures/legacy_blueprints").rglob("*.yaml")])


def test_all_pinned_sources():
    assert {sha256(p.read_bytes()).hexdigest() for p in ARTIFACTS} == _ARTIFACTS.keys()
    assert len(ARTIFACTS) == 13


@pytest.mark.parametrize("file", ARTIFACTS, ids=str)
def test_independent_source_and_default_check(file):
    raw = file.read_bytes()
    text = raw.decode()
    meta = yaml.safe_load(text.split("\nmode:")[0])["blueprint"]
    domain = meta["domain"]
    instance = f"{domain}.installed"
    fields = {}
    for key, section in meta["input"].items():
        fields.update(section.get("input", {key: section}))
    digest = sha256(raw).hexdigest()
    _, feature, version, specs = _ARTIFACTS[digest]
    assert feature == ("smart_hot_water" if file.stem == "smart_hot_water_1_1_4" else file.stem)
    assert version == re.search('bp_version: "(.*?)"', text)[1]
    path = f"daikin_cycle_ml/{feature}.yaml"

    def read(inputs, **overrides):
        return inventory(**(dict(entry="entry", instance=instance, path=path, artifact=raw,
                                 enabled=False, inputs=inputs) | overrides))

    expected = {key: (() if v["default"] == [] else v["default"]) for key, v in fields.items()}
    snapshot = read({})
    assert snapshot and snapshot.version == version and snapshot.digest == digest
    assert dict(snapshot.inputs) == expected and not snapshot.enabled and snapshot.effective == "off"
    assert not snapshot.explicit
    for spec in specs:
        selector = fields[spec.name]["selector"]
        if spec.grid:
            n = selector["number"]
            assert spec.grid == (n["min"], n["max"], n.get("step", 1))
            assert spec.unit == n.get("unit_of_measurement")
        if spec.choices:
            assert spec.choices == tuple(x if isinstance(x, str) else x["value"] for x in selector["select"]["options"])
        if spec.domains:
            filters = selector["entity"]["filter"]
            d = (filters[0] if isinstance(filters, list) else filters)["domain"]
            assert spec.domains == (tuple(d) if isinstance(d, list) else (d,))
    explicit = {k: v["default"] for k, v in fields.items()}
    assert read(explicit, enabled=True).explicit == frozenset(fields)
    assert read({}, artifact=raw+b" ") is None and read({}, instance="sensor.fake") is None
    assert read({}, path="foreign") is None and read({"other": 1}) is None
    assert read({}, enabled=1) is None and read({"dcm_sensor": "climate.wrong"}) is None
    explicit["dcm_sensor"] = "sensor.local"
    assert ("dcm_sensor", "sensor.local") in read(explicit).references
    if "automations" in fields:
        explicit["automations"] = ["automation.heat"]
        result = read(explicit)
        explicit["automations"].append("automation.heat")
        assert dict(result.inputs)["automations"] == ("automation.heat",)
        assert not read(explicit) and not read({"automations": [instance]})
    if "quiet_on_option" in fields:
        assert not read({"quiet_on_option": "{{ bad }}"})
    if "curve_low_amb" in fields:
        assert read({"curve_low_amb": 5, "curve_high_amb": 5}) is None
    if "min_lwt" in fields:
        assert not read({"min_lwt": 43, "max_lwt": 30})
