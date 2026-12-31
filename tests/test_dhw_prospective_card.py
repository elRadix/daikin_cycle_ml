"""The Planner separates genuinely recorded forecast evidence from replay metrics."""

import json
import shutil
import subprocess

import pytest

from tests.test_hotwater_advice_ui import FILES, NODE_LOADER


@pytest.mark.skipif(not shutil.which("node"), reason="node not installed")
def test_prospective_aggregate_is_separate_and_localised_for_all_languages():
    check = r'''() => {
      const P = window.DaikinPlannerCardParts;
      const now = Math.floor(Date.now()/1000), result = {};
      for (const language of ["en","nl","fr","it","de","pl"]) {
        const history = {days:5,predictions:4,draws:12,hits:3,precision:.75,recall:.25,mae:4};
        const zero = {days:0,predictions:0,draws:0,hits:0,precision:null,recall:null,mae:null};
        const future = {basis:"prospective_inferred_draws",retention_days:56,maturation_days:3,pending:2,missing:1,unpersisted:2,source_changed:0,current_epoch:zero};
        const v = {days:14,adaptive:true,seven:history,thirty:history,baseline:history,candidate:history,prospective:future,ordered_shadow:{incumbent:history,candidate:history}};
        const attrs = {tank_c:45,profile:{ready:true,days:56,weekdays:{},learning_coverage:{window_days:56,span_days:56,covered_days:56,hourly_days:33,observed_event_days:13,observed_no_event_days:2,excluded:{midnight:3,retrospective_only:38}}},learning_v2:v,comfort_plan:{mode:"advice",estimated:true,status:"enough",as_of:now,tank_sample_ts:now,tank_c:45}};
        const hass = {language,config:{time_zone:"UTC"},states:{"sensor.plan":{state:"ok",attributes:{start:now-3600,end:now+23*3600}},"sensor.water":{state:"1",attributes:attrs}},entities:{"sensor.plan":{platform:"daikin_cycle_ml",translation_key:"plan",device_id:"hp"},"sensor.water":{platform:"daikin_cycle_ml",translation_key:"dhw_usage",device_id:"hp"}}};
        const render = () => Object.values(P.water.parts(P.model.buildModel(hass,{device_id:"hp"},{}))).filter((x) => typeof x === "string").join(""); // #1828: the tab is built from parts
        const pending = render();
        future.current_epoch={days:3,predictions:5,draws:5,hits:4,precision:.8,recall:.8,mae:1.32};
        future.paired={basis:"prospective_reconciled_inferred_draws",days:3,incumbent:{...future.current_epoch,mae:2.12},candidate:{...future.current_epoch,mae:0.72},pending:2,missing:1,unreconciled:4,unpaired:8,calibration:{days:3,incumbent:[{predictions:2,hits:1,expected:.35,observed:.5}],candidate:[{predictions:1,hits:1,expected:.4,observed:1}]}};
        const mature = render();
        delete v.prospective;
        const old = render();
        v.days = 3;
        result[language] = [pending,mature,old,render()];
      }
      return result;
    }'''
    p = subprocess.run(["node", "-e", NODE_LOADER], input=json.dumps({"files": FILES, "check": check}),
                       capture_output=True, text=True, timeout=60, check=False)
    assert p.returncode == 0, p.stderr
    result = json.loads(p.stdout)
    headings = {"en": "Recorded next-day forecasts", "nl": "Opgeslagen voorspellingen voor morgen",
                "fr": "Prévisions du lendemain enregistrées", "it": "Previsioni registrate per il giorno successivo",
                "de": "Gespeicherte Prognosen für den Folgetag", "pl": "Zapisane prognozy kolejnego dnia"}
    source_labels = {"en": "Unscored after source changes", "nl": "Niet beoordeeld na bronwijziging",
                     "fr": "Non évalués après changement de source", "it": "Non valutati dopo cambi di fonte",
                     "de": "Nach Quellenwechsel nicht bewertet", "pl": "Nieocenione po zmianie źródła"}
    unpersisted = {"en": "Not saved before target day", "nl": "Niet vóór de doeldag opgeslagen",
                   "fr": "Non enregistrées avant le jour visé", "it": "Non salvate prima del giorno previsto",
                   "de": "Nicht vor dem Zieltag gespeichert", "pl": "Niezapisane przed dniem docelowym"}
    for language, (pending, mature, old, early) in result.items():
        assert unpersisted[language] in pending
        assert source_labels[language] in pending
        assert headings[language] in pending and headings[language] in mature
        assert 'class="hw-prospective"' in pending and 'class="hw-prospective"' in mature
        assert "80%" not in pending and "80%" in mature
        assert 'class="hw-prospective-paired"' not in pending and 'class="hw-prospective-paired"' in mature
        assert "0.72" in mature or "0,72" in mature
        assert "2.12" in mature or "2,12" in mature
        assert 'class="muted hw-learning-policy"' in pending and 'class="muted hw-learning-models"' in mature
        assert 'class="hw-learning-coverage"' in pending and 'class="hw-learning-coverage"' in mature
        assert "56 / 56" in pending and "56 / 56" in early
        assert 'class="hw-learning-coverage"' in early and 'class="hw-prospective"' not in early
        assert "(n=2)" in mature and "(n=2)" not in pending
        assert "undefined" not in pending and "undefined" not in mature and 'class="hw-prospective"' not in old
