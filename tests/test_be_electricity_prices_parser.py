"""Belgian supplier tariff rows, generated to the pinned upstream sensor schema."""
from __future__ import annotations

from datetime import datetime, timedelta
from typing import Any
from zoneinfo import ZoneInfo

import pytest

from custom_components.daikin_cycle_ml.engine import be_electricity_prices as be
from custom_components.daikin_cycle_ml.engine import energy_detect as ed

TZ = ZoneInfo("Europe/Brussels")
DAY = datetime(2026, 12, 27, tzinfo=TZ)


def _rows(day: datetime = DAY, *, width: int = 3600, export: bool = False) -> list[dict[str, Any]]:
    begin, end = int(day.timestamp()), int((day + timedelta(days=1)).timestamp())
    return [{"start": datetime.fromtimestamp(t, TZ).isoformat(),
             **({"injection": -0.02} if export else {"all_in": -0.01, "energy": -0.12,
                                                     "network": 0.08, "taxes": 0.03})}
            for t in range(begin, end, width)]


def _attrs(rows: list[dict[str, Any]], tomorrow: list[dict[str, Any]] | None = None, **extra: Any) -> dict[str, Any]:
    return {"unit_of_measurement": "EUR/kWh", "snapshot_stale": False,
            "today": rows, "tomorrow": tomorrow if tomorrow is not None else [], **extra}


@pytest.mark.parametrize("day,n", [(DAY, 24), (datetime(2026, 3, 29, tzinfo=TZ), 23),
                                    (datetime(2026, 10, 25, tzinfo=TZ), 25)])
@pytest.mark.parametrize("width", [900, 3600])
def test_exact_grid_dst_and_unpublished_tomorrow(day: datetime, n: int, width: int) -> None:
    attrs = _attrs(_rows(day, width=width))
    quotes = ed.price_intervals(be.DOMAIN, attrs)
    assert len(quotes) == n * 3600 // width
    assert all(end - start == width and price == -0.01 for start, end, price in quotes)
    assert quotes[0][0] == day.timestamp()
    assert quotes[-1][1] == (day + timedelta(days=1)).timestamp()
    assert ed.hourly_prices(be.DOMAIN, attrs) == [(start, price) for start, _, price in quotes]
    assert be.current_matches(quotes, "-0.01", quotes[0][0])
    assert not be.current_matches(quotes, "-0.01", quotes[-1][1])


def test_gaps_preserved_without_inventing_hourly_grid() -> None:
    rows = _rows(width=900)
    quotes = be.import_quotes(_attrs([rows[0], rows[4], rows[6]]))
    assert [end - start for start, end, _ in quotes] == [900] * 3
    assert quotes[0][1] < quotes[1][0]
    assert not be.current_matches(quotes, "-0.01", quotes[0][1])
    # Full hourly day proves hourly grid, even with missing rows tomorrow.
    next_day = _rows(DAY + timedelta(days=1))
    quotes = be.import_quotes(_attrs(_rows(), [next_day[0], next_day[2]]))
    assert quotes[-2][1] + 3600 == quotes[-1][0]
    assert quotes[-1][1] == quotes[-1][0] + 3600


@pytest.mark.parametrize("bad", [None, "x", {}, 1, [{"start": "2026-12-27T00:00:00", "all_in": 0.1}],
                                  [{"start": "invalid", "all_in": 0.1}],
                                  [{"start": "2026-12-27T00:05:00+01:00", "all_in": 0.1}],
                                  ["not a row"]])
def test_malformed_buckets_fail_closed(bad: Any) -> None:
    assert not be.import_quotes({**_attrs(_rows()), "today": bad})


@pytest.mark.parametrize("bad", [True, float("nan"), float("inf"), "0.1", None, 10**400])
def test_bad_rates_fail_closed(bad: Any) -> None:
    rows = _rows()
    rows[0]["all_in"] = bad
    assert not ed.price_intervals(be.DOMAIN, _attrs(rows))


def test_wrong_currency_duplicates_and_mixed_cadence_rejected() -> None:
    rows = _rows()
    assert not be.import_quotes(_attrs(rows, unit_of_measurement="ct/kWh"))
    assert not be.import_quotes(_attrs(rows, currency="GBP"))
    assert not be.import_quotes(_attrs([*rows, rows[0]]))
    assert not be.import_quotes(_attrs(rows, _rows(DAY + timedelta(days=2))))
    assert not be.import_quotes(_attrs(rows, _rows(DAY + timedelta(days=1), width=900)))
    rows[0]["currency"] = "USD"
    assert not be.import_quotes(_attrs(rows))


def test_source_role_and_stale_state() -> None:
    attrs = _attrs(_rows())
    assert not be.import_quotes({**attrs, "snapshot_stale": True})
    del attrs["snapshot_stale"]
    assert not be.import_quotes(attrs)
    attrs = _attrs(_rows(export=True))
    del attrs["snapshot_stale"]  # upstream injection_price has no freshness field
    quotes = ed.price_intervals(be.DOMAIN, attrs, export=True)
    assert len(quotes) == 24 and quotes[0][2] == -0.02
    assert not ed.price_intervals(be.DOMAIN, attrs)
    assert not ed.price_intervals(be.DOMAIN, _attrs(_rows()), export=True)
    assert not be.export_quotes({**attrs, "snapshot_stale": True})
    now = DAY.timestamp()
    for wrong in ("unavailable", "0.02", float("nan"), True, None):
        assert not be.current_matches(quotes, wrong, now)
    assert be.current_matches(quotes, "-0.020001", now)


def test_invalid_timestamp_and_misgrouped_bucket() -> None:
    rows = _rows()
    rows[0]["start"] = DAY.timestamp()
    assert not be.import_quotes(_attrs(rows))
    assert not be.import_quotes(_attrs([*_rows(), *_rows(DAY + timedelta(days=1))]))
