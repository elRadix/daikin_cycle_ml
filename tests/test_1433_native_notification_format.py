"""Regression tests for the five localized NCO/Planner notification catalogs."""
from __future__ import annotations

from datetime import UTC, datetime
from zoneinfo import ZoneInfo

import pytest

from custom_components.daikin_cycle_ml.engine.native_notification_format import (
    _CATEGORIES,
    _COPY,
    _FEATURES,
    _REASONS,
    _SOURCES,
    _STATUSES,
    TITLE_PREFIX,
    render_notification,
)

NOW = datetime(2026, 12, 20, 6, 7, tzinfo=UTC).timestamp()
BRUSSELS = ZoneInfo("Europe/Brussels")


def render(**overrides):
    args = dict(language="nl", category="ask", status="pending", model="EPRA12EAV3",
                observed_at=NOW, tz=BRUSSELS, feature="damped_lwt_comfort_trim")
    return render_notification(**(args | overrides))


@pytest.mark.parametrize(("language", "heading", "deadline", "reason", "proposed"), [
    ("en", "APPROVAL REQUEST", "Reply by", "Hot water takes priority", "1.25 K"),
    ("nl-BE", "GOEDKEURINGSVRAAG", "Reageer vóór", "Warm water heeft voorrang", "1,25 K"),
    ("fr-FR", "DEMANDE D’APPROBATION", "Répondre avant", "L’eau chaude est prioritaire", "1,25 K"),
    ("it", "RICHIESTA DI APPROVAZIONE", "Rispondi entro", "L’acqua calda ha la priorità", "1,25 K"),
    ("de_DE", "FREIGABEANFRAGE", "Antwort bis", "Warmwasser hat Vorrang", "1,25 K"),
])
def test_localized_request_format(language, heading, deadline, reason, proposed):
    title, body = render(language=language, current=0, proposed=1.25, deadline=NOW + 1800,
                         reason="native_dhw_overlap", unit="K")
    assert title.startswith(TITLE_PREFIX) and heading in title
    assert "EPRA12EAV3 · 🕐 2026-12-20 07:07+01:00" in body
    assert f"{deadline}: 2026-12-20 07:37+01:00" in body and reason in body
    assert "0 K" in body and proposed in body
    assert body.count("━━━━━━━━━━━━━━━━━━━━━━") == 3


@pytest.mark.parametrize("language", _COPY)
def test_all_modes_and_visible_statuses_are_translated(language):
    _, translated, _, _, _, labels = _COPY[language]
    for category in _CATEGORIES:
        for status in _STATUSES:
            title, body = render(language=language, category=category, status=status, emoji=False)
            assert title.startswith(TITLE_PREFIX)
            assert f"{labels['status']}: {translated[status]}" in body
            assert "❓" not in title and "🏠" not in body


@pytest.mark.parametrize("language", _COPY)
def test_all_features_reasons_and_plan_sources_are_localized(language):
    _, _, features, reasons, sources, labels = _COPY[language]
    for feature in _FEATURES:
        assert f"{labels['function']}: {features[feature]}" in render(language=language, feature=feature)[1]
    for reason in _REASONS:
        assert f"{labels['reason']}: {reasons[reason]}" in render(language=language, reason=reason)[1]
    for source in _SOURCES:
        assert f"{labels['source']}: {sources[source]}" in render(language=language, source=source)[1]


def test_refusal_readback_and_approval_do_not_claim_success():
    refusal = render(status="not_executed", command_sent=False, confirmed=5)[1]
    assert "Er is geen opdracht verstuurd." in refusal and "Bevestigde waarde" not in refusal
    assert "geen opdracht" not in render(status="blocked")[1]
    uncertain = render(category="act", status="readback_timeout", command_sent=True, confirmed=5)[1]
    assert "Controleer je Daikin" in uncertain
    assert "geen opdracht" not in uncertain and "Bevestigde waarde" not in uncertain
    assert "heeft de opdracht nog niet bevestigd" in render(category="act", status="sent")[1]
    assert "Goedkeuring is geen bevestiging" in render(status="approved")[1]
    assert "Bevestigde waarde: Uit" in render(category="recovery", status="restored", confirmed=False)[1]


def test_reschedule_spanning_midnight_or_a_repeated_hour():
    first = datetime(2026, 10, 25, 0, 15, tzinfo=UTC).timestamp()
    body = render(category="plan", status="moved", source="recommendation", observed_at=first,
                  prior_start=first - 4 * 3600, start=first, end=first + 3600,
                  deadline=first + 1800)[1]
    assert "DCM-voorstel" in body and "Verplaatst" in body
    assert "2026-10-25 02:15+02:00 → 2026-10-25 02:15+01:00" in body
    assert "Vorige start: 2026-10-24 22:15+02:00" in body
    assert "Reageer vóór" not in body
    assert "2026-10-25 02:15+02:00 →" not in render(start=first, end=first)[1]


def test_unknown_and_malformed_values_are_not_reflected():
    forbidden = "<unsafe> ticket=secret123"
    title, body = render(language="xx", category=forbidden, status=forbidden, model=forbidden,
                         feature=forbidden, reason=forbidden, source=forbidden, unit=forbidden,
                         observed_at=1e50, start=float("nan"), deadline=True,
                         current=float("inf"), proposed=0, confirmed=9)
    assert "STATUS UNAVAILABLE" in title and forbidden not in title + body
    assert "secret123" not in body and "Proposed value: 0" in body
    assert "Confirmed value" not in body and "Reply by" not in body
    assert "Time window" not in body


@pytest.mark.parametrize("language", _COPY)
def test_bounded_native_hot_water_ask_includes_return(language):
    from custom_components.daikin_cycle_ml.engine.native_notification_format import _BOUNDED_RETURN
    message = _BOUNDED_RETURN[language]
    assert message in render(language=language, feature="smart_hot_water")[1]
    assert message not in render(language=language, feature="smart_hot_water", category="act")[1]
    assert message not in render(language=language)[1]
