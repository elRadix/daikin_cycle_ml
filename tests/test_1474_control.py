"""Public Planner rendering for a migrated Comfort Trim installation."""
from __future__ import annotations

from tests import test_652_planner_card as card
from tests.test_1006_planner_control import CONTROL, SENSOR, _fixture


def blocked_case(reason, language="en"):
    case = _fixture()
    case["lang"] = language
    for entity in case["entities"].values():
        entity["config_entry_id"] = "dcm-entry"
    case["states"][SENSOR]["attributes"]["configured_entry_id"] = "dcm-entry"
    case["states"][CONTROL]["attributes"]["native_control"] = {
        "mode": "off", "phase": "shadow", "planner_api": 1,
        "commissioning": {"state": "blocked", "reason": reason, "configured": "advise"},
    }
    return case


def test_blocked_messages_are_localized_and_distinct(monkeypatch):
    monkeypatch.setattr(card, "TABS", ("control",))
    reasons = ("unverified_source", "unsupported_preferences", "explicit_mode_and_target", "unknown_code")
    starts = {"en": "Check the source", "nl": "Controleer de bron", "fr": "Vérifiez la source",
              "it": "Verifica la fonte", "de": "Prüfe die Quelle", "pl": "Sprawdź źródło"}
    cases = {lang + r: blocked_case(r, lang) for lang in card.LANGS for r in reasons}
    screens = card._node(cases)["cases"]
    for lang in card.LANGS:
        messages = []
        for reason in reasons:
            html = screens[lang + reason]["html"]["control"]
            message = html.split('data-pc-check="blocked"')[1].split("</p>")[0]
            assert "undefined" not in message and "unknown_code" not in message
            messages.append(message)
        assert starts[lang] in messages[0]
        assert len(set(messages)) == len(reasons)


def test_progress_tracks_valid_observations_without_granting_control(tmp_path):
    import sqlite3
    from types import SimpleNamespace

    from custom_components.daikin_cycle_ml.native_observation import observe
    from custom_components.daikin_cycle_ml.engine.readiness import act_allowed

    journal = SimpleNamespace(path=tmp_path / "test.sqlite")
    with sqlite3.connect(journal.path) as db:
        db.execute("CREATE TABLE model_state (key TEXT PRIMARY KEY, value_json TEXT, updated_ts REAL)")
    db.close()
    info = {}
    start = 1_700_000_000

    def read(day, valid=True, scope="a"):
        now = start + day * 86400
        return observe(journal, scope, now, now, 0, .5, valid, progress=info)

    assert read(0, False) == (0, False) and info["since"] is None
    for i in range(15):
        days, scored = read(i)
    assert days == 14 and not scored and info["since"] == start and info["collecting"]
    assert not act_allowed({"complete": True}, True, days, scored)["allowed"]
    assert read(14.5, False) == (14, False) and not info["collecting"]
    # A pause of more than a day adds nothing and takes nothing away (#1537).
    assert read(16) == (14, False) and info["reset"] is None and info["since"] == start
    assert read(17) == (15, False)
    assert read(17, scope="b") == (0, False) and info["reset"] == "scope"
    assert read(18, scope="b") == (1, False) and info["reset"] == "scope"


def test_learning_and_recovery_visible_in_control(monkeypatch):
    monkeypatch.setattr(card, "TABS", ("control",))
    case = blocked_case("missing_or_ambiguous_feedback")
    attrs = case["states"][CONTROL]["attributes"]["native_control"]
    attrs.update(trim_advice=True, recovery_pending=True)
    first = card._node({"one": case})["cases"]["one"]["html"]["control"]
    assert "Observation days begin" in first and "Return pending" in first
    attrs["native_trim"] = {"advise_days": 3, "need_days": 14, "progress": {
        "since": 1700000000, "last": 1700259200, "history": 21, "heating": 10, "history_need": 14,
        "heating_need": 14, "reset": "scope", "collecting": False, "model": False}}
    again = card._node({"one": case})["cases"]["one"]["html"]["control"]
    assert "3 / 14" in again and "main sensor changed" in again and "Paused" in again and "10 / 14" in again
    assert "Not started" not in again and "undefined" not in again


def test_adjustment_distinguishes_proposal_from_confirmation():
    import json
    from types import SimpleNamespace as NS
    from custom_components.daikin_cycle_ml.native_background import details
    from custom_components.daikin_cycle_ml.native_journal import Record

    original = {"anchor": "native_trim_v1", "entity": "native.main_trim",
                "inputs": {"backend": "onecta", "offset_entity": "number.offset"}}
    command = {"before": 0, "wanted": 1, "unit": "kelvin_delta", "applied_at": 1234}
    runtime = NS(status={"mode": "act"}, provider=None, entry=NS(entry_id="fixture"))
    for phase in ("sending", "held", "returning"):
        row = Record("fixture", json.dumps(original), phase=phase, command=json.dumps(dict(command, id="private")))
        evidence = details(runtime, row, "admin")
        assert evidence["pending"]
        assert evidence["adjustment"] == dict(command, confirmed=phase == "held")


def test_support_preview_discards_all_free_text(monkeypatch):
    from html import unescape
    import json
    from tests.test_1006_planner_control import PLAN

    monkeypatch.setattr(card, "TABS", ("settings",))
    case = blocked_case("private_reason")
    raw = case["states"][CONTROL]["attributes"]["native_control"]
    raw.update(catalog_model="EPRA12EAV3", integration_version="2.0.0-beta.11", trim_advice=True,
               requested_modes={"damped_lwt_comfort_trim": "act", "private_target": "ask"},
               native_trim={"advise_days": 4, "need_days": 14, "progress": {"heating": 7}},
               serial="SN-3456", token="password", url="https://private.invalid")
    case["states"][SENSOR]["attributes"]["controls"] = {"onecta": {"lwt_offset": "number.private_person"}}
    case["states"][PLAN]["attributes"]["name"] = "Example Person"
    case["config"] = {"version": "2026.12.2", "location_name": "Family residence"}

    def preview():
        html = card._node({"one": case})["cases"]["one"]["html"]["settings"]
        text = unescape(html.split("<pre data-pc-preview")[1].split(">", 1)[1].split("</pre>")[0])
        for private in ("dcm-entry", "private", "Example Person", "Family residence", "SN-3456",
                        "password", "https:", "number.", "sensor.", "automation.", "DUMMY"):
            assert private not in text
        return json.loads(text)

    result = preview()
    assert result["reason"] is None and result["model"] == "EPRA12EAV3"
    assert result["ha"] == "2026.12.2" and result["dcm"] == "2.0.0-beta.11" and result["planner"]
    assert result["modes"]["damped_lwt_comfort_trim"] == {"requested": "act", "effective": "advise"}
    assert result["observed_days"] == 4 and result["heating_days"] == 7
    assert result["detected"] == {"onecta": ["lwt_offset"]}
    raw.update(catalog_model="EPRA12EAV3-DUMMY", integration_version="private.invalid")
    raw["commissioning"]["reason"] = "write_budget"
    result = preview()
    assert result["model"] is result["dcm"] is None
    assert result["reason"] == "write_budget" and "budget" in result["next"]


def test_admin_feedback_age_follows_the_selected_route(monkeypatch):
    from types import SimpleNamespace as NS
    from custom_components.daikin_cycle_ml import native_background as bg, native_p1p2, native_pairing

    runtime = NS(status={"mode": "off"}, provider=None, entry=NS(entry_id="fixture"), hass=NS())
    row = bg.Record("fixture", '{"anchor":"native_trim_v1","entity":"native.main_trim",'
                    '"inputs":{"backend":"onecta","offset_entity":"number.offset"}}', phase="shadow")
    monkeypatch.setattr(bg, "report", lambda *_: {"state": "blocked", "reason": "feedback_disagrees_or_stale"})
    monkeypatch.setattr(bg, "feedback", lambda *_, **kw: "sensor.report")
    monkeypatch.setattr(bg, "time", NS(time=lambda: 1000))
    state = NS(state="1", last_reported=NS(timestamp=lambda: 868))
    runtime.hass.states = {"sensor.report": state}
    info = bg.details(runtime, row, "admin")
    assert info["feedback"] == "sensor.report" and info["feedback_age_s"] == 132
    assert info["reason"] == "feedback_disagrees_or_stale" and "ticket" not in info
    state.state = "unavailable"
    assert bg.details(runtime, row, "admin")["feedback_age_s"] is None
    runtime.hass.states.clear()
    assert bg.details(runtime, row, "admin")["feedback_age_s"] is None

    pair = NS(target="climate.main", feedback="sensor.report")
    monkeypatch.setattr(native_pairing, "reviewed_p1p2", lambda *_: pair)
    monkeypatch.setattr(native_p1p2, "diagnostic", lambda *_: {"feedback_age_s": 17})
    route = dict(backend="p1p2", target="climate.main", feedback="sensor.report")
    assert bg.report_age(runtime, route, native=True) == 17
    assert bg.report_age(runtime, dict(route, feedback="sensor.other"), native=True) is None
    assert bg.report_age(runtime, dict(route, target="climate.other"), native=True) is None
    assert bg.report_age(runtime, route, native=False) is None
    monkeypatch.setattr(native_pairing, "reviewed_p1p2", lambda *_: None)
    assert bg.report_age(runtime, route, native=True) is None

    def changed(*args, **kwargs):
        raise bg.Blocked("review_required")

    monkeypatch.setattr(bg, "feedback", changed)
    assert "feedback" not in bg.details(runtime, row, "admin")
    monkeypatch.setattr(native_pairing, "reviewed_p1p2", changed)
    assert bg.report_age(runtime, route, native=True) is None
