"""Tank-to-COP advice requires evidence from the end of each run."""
from __future__ import annotations

from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest

from custom_components.daikin_cycle_ml import dhw_usage
from custom_components.daikin_cycle_ml.engine import dhw_advice
from homeassistant.core import HomeAssistant


@pytest.mark.parametrize(
    ("run_duration", "sample_age", "basis"),
    [
        (900, 7200, "estimate"),  # an old value before a telemetry outage
        (900, 180, "estimate"),   # during the run, but not near its end
        (60, 120, "estimate"),   # recent, but from before this run started
        (900, 120, "measured"),  # a matching recent endpoint
        (900, 0, "measured"),    # an exact endpoint
        (900, -60, "estimate"),  # a later reading is not a run outcome
    ],
)
async def test_cop_fit_does_not_label_stale_tank_samples_as_measured(
    hass: HomeAssistant, monkeypatch: pytest.MonkeyPatch,
    run_duration: int, sample_age: int, basis: str,
) -> None:
    start = 1_798_000_000.0
    runs = [
        {"start_ts": start + i * 86400, "end_ts": start + i * 86400 + run_duration,
         "cop": 3.5 - i * 0.1, "kwh": 2.0}
        for i in range(8)
    ]
    samples = [(r["end_ts"] - sample_age, 45.0 + i, 0) for i, r in enumerate(runs)]
    monkeypatch.setattr(dhw_usage.ds, "dhw_cycles", AsyncMock(return_value=runs))
    coordinator = SimpleNamespace(
        db=SimpleNamespace(_require=lambda: None),
        data=SimpleNamespace(attrs={dhw_usage.ATTR_DHW_SETPOINT: 54.0}),
        dhw_usage={}, dhw_schedule={},
    )
    usage = dhw_usage.DhwUsage(hass, coordinator)
    result = await usage.async_advise(start + 8 * 86400, samples)
    assert result["cop"] == 3.15  # independent cycle-COP average stays available
    assert result["cop_basis"] == basis
    if basis == "estimate":
        assert result["cop_per_k"] == dhw_advice.COP_PER_K
    else:
        assert result["cop_per_k"] == pytest.approx(0.1 / 3.15, abs=1e-4)
