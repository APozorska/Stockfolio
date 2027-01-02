import io
import json
from datetime import date, datetime, timedelta
from decimal import Decimal
from urllib.error import HTTPError
from urllib.parse import parse_qs, urlparse

import pytest

from stockfolio.prices.provider import (
    NoPriceDataError,
    PriceProvider,
    ProviderDataAccessError,
    UnsupportedSymbolError,
)


def test_get_daily_closes_parses_daily_time_series_as_decimal(monkeypatch):
    start, end = date(2026, 11, 20), date(2026, 11, 23)
    calls = []

    def fake_urlopen(url, timeout):
        calls.append((url, timeout))
        payload = {
            "meta": {"symbol": "AAPL", "interval": "1day", "currency": "USD"},
            "values": [
                {"datetime": "2026-11-24", "close": "117"},
                {"datetime": "2026-11-23", "close": "116"},
                {"datetime": "2026-11-20", "close": "115.125"},
            ],
        }
        return io.BytesIO(json.dumps(payload).encode("utf-8"))

    class FrozenDateTime:
        @staticmethod
        def now():
            return datetime(2026, 11, 24, 12, 34, 56)

    monkeypatch.setattr("stockfolio.prices.provider.datetime", FrozenDateTime)
    monkeypatch.setattr("stockfolio.prices.provider.urlopen", fake_urlopen)
    prices = PriceProvider("secret-token").get_daily_closes("aapl", start, end)

    query = parse_qs(urlparse(calls[0][0]).query)
    assert calls[0][1] == PriceProvider.TIMEOUT_SECONDS
    assert query == {
        "symbol": ["AAPL"], "interval": ["1day"], "start_date": [start.isoformat()],
        "end_date": [f"{end + timedelta(days=1)}T12:34:56"],
        "outputsize": ["5000"], "apikey": ["secret-token"],
    }
    assert [(price.ticker, price.date, price.close_usd) for price in prices] == [
        ("AAPL", date(2026, 11, 20), Decimal("115.125")),
        ("AAPL", date(2026, 11, 23), Decimal("116")),
    ]


def test_get_daily_closes_rejects_no_data(monkeypatch):
    monkeypatch.setattr(
        "stockfolio.prices.provider.urlopen",
        lambda *_args, **_kwargs: io.BytesIO(
            b'{"status":"error","code":400,"message":"No data is available for this symbol and date range."}'
        ),
    )

    with pytest.raises(NoPriceDataError, match="no daily prices for AAPL"):
        PriceProvider("secret-token").get_daily_closes("AAPL", date(2026, 11, 20), date(2026, 11, 23))


def test_get_daily_closes_rejects_invalid_candle_values(monkeypatch):
    monkeypatch.setattr(
        "stockfolio.prices.provider.urlopen",
        lambda *_args, **_kwargs: io.BytesIO(
            b'{"meta":{"currency":"USD"},"values":[{"datetime":"2026-11-20","close":"NaN"}]}'
        ),
    )

    with pytest.raises(ValueError, match="invalid closing price for AAPL"):
        PriceProvider("secret-token").get_daily_closes("AAPL", date(2026, 11, 20), date(2026, 11, 23))


def test_get_daily_closes_rejects_empty_success_response(monkeypatch):
    monkeypatch.setattr(
        "stockfolio.prices.provider.urlopen",
        lambda *_args, **_kwargs: io.BytesIO(
            b'{"meta":{"currency":"USD"},"values":[]}'
        ),
    )

    with pytest.raises(NoPriceDataError, match="no daily prices for AAPL"):
        PriceProvider("secret-token").get_daily_closes("AAPL", date(2026, 11, 20), date(2026, 11, 23))


def test_get_daily_closes_rejects_non_usd_response(monkeypatch):
    monkeypatch.setattr(
        "stockfolio.prices.provider.urlopen",
        lambda *_args, **_kwargs: io.BytesIO(
            b'{"meta":{"currency":"EUR"},"values":[{"datetime":"2026-11-20","close":"10"}]}'
        ),
    )

    with pytest.raises(ValueError, match="unsupported currency for AAPL: EUR"):
        PriceProvider("secret-token").get_daily_closes("AAPL", date(2026, 11, 20), date(2026, 11, 23))


def test_get_daily_closes_rejects_mismatched_symbol(monkeypatch):
    monkeypatch.setattr(
        "stockfolio.prices.provider.urlopen",
        lambda *_args, **_kwargs: io.BytesIO(
            b'{"meta":{"symbol":"MSFT","currency":"USD"},"values":[{"datetime":"2026-11-20","close":"10"}]}'
        ),
    )

    with pytest.raises(ValueError, match="mismatched symbol for AAPL"):
        PriceProvider("secret-token").get_daily_closes("AAPL", date(2026, 11, 20), date(2026, 11, 23))


def test_get_daily_closes_sanitizes_http_errors(monkeypatch):
    def fail_with_http_error(url, **_kwargs):
        raise HTTPError(
            url, 403, "forbidden", None,
            io.BytesIO(b'{"message":"Access denied for secret-token"}'),
        )

    monkeypatch.setattr("stockfolio.prices.provider.urlopen", fail_with_http_error)

    with pytest.raises(ValueError, match="HTTP 403") as exc:
        PriceProvider("secret-token").get_daily_closes("AAPL", date(2026, 11, 20), date(2026, 11, 23))

    assert "secret-token" not in str(exc.value)
    assert "[redacted]" in str(exc.value)


def test_get_daily_closes_identifies_unknown_symbol(monkeypatch):
    def fail_with_http_error(url, **_kwargs):
        raise HTTPError(
            url, 404, "not found", None,
            io.BytesIO(
                b'{"message":"**symbol** or **figi** parameter is missing or invalid."}'
            ),
        )

    monkeypatch.setattr("stockfolio.prices.provider.urlopen", fail_with_http_error)

    with pytest.raises(UnsupportedSymbolError, match="does not recognize symbol BACQ"):
        PriceProvider("secret-token").get_daily_closes(
            "BACQ", date(2026, 11, 20), date(2026, 11, 23)
        )


def test_get_daily_closes_does_not_classify_other_http_404_as_unknown_symbol(monkeypatch):
    def fail_with_http_error(url, **_kwargs):
        raise HTTPError(
            url, 404, "not found", None,
            io.BytesIO(b'{"message":"Endpoint not found."}'),
        )

    monkeypatch.setattr("stockfolio.prices.provider.urlopen", fail_with_http_error)

    with pytest.raises(ValueError, match="HTTP 404 for BACQ"):
        PriceProvider("secret-token").get_daily_closes(
            "BACQ", date(2026, 11, 20), date(2026, 11, 23)
        )


@pytest.mark.parametrize(
    "message",
    [
        "You are not authorized to access OCEA data. Request access at /account/add-ons.",
        "This symbol is available starting with the Grow or Venture plan. Consider upgrading.",
    ],
)
def test_get_daily_closes_identifies_restricted_data_feed(monkeypatch, message):
    def fail_with_http_error(url, **_kwargs):
        raise HTTPError(
            url, 404, "not found", None,
            io.BytesIO(json.dumps({"message": message}).encode("utf-8")),
        )

    monkeypatch.setattr("stockfolio.prices.provider.urlopen", fail_with_http_error)

    with pytest.raises(ProviderDataAccessError, match="denied access to the data feed for FSLR"):
        PriceProvider("secret-token").get_daily_closes(
            "FSLR", date(2026, 11, 20), date(2026, 11, 23)
        )


def test_get_daily_closes_splits_ranges_below_response_limit(monkeypatch):
    calls = []

    def fake_urlopen(url, timeout):
        query = parse_qs(urlparse(url).query)
        calls.append(query)
        payload = {
            "meta": {"currency": "USD"},
            "values": [{"datetime": query["start_date"][0], "close": "10.5"}],
        }
        return io.BytesIO(json.dumps(payload).encode("utf-8"))

    monkeypatch.setattr("stockfolio.prices.provider.urlopen", fake_urlopen)
    monkeypatch.setattr("stockfolio.prices.provider.time.sleep", lambda _seconds: None)
    start, end = date(2000, 1, 1), date(2026, 12, 28)

    prices = PriceProvider("secret-token").get_daily_closes("AAPL", start, end)

    assert len(calls) == 3
    assert len(prices) == 3
    assert all(
        (
            date.fromisoformat(call["end_date"][0][:10])
            - timedelta(days=1)
            - date.fromisoformat(call["start_date"][0])
        ).days < 3650
        for call in calls
    )


def test_get_daily_closes_skips_empty_earlier_chunks(monkeypatch):
    calls = []

    def fake_urlopen(url, timeout):
        query = parse_qs(urlparse(url).query)
        calls.append(query)
        if len(calls) == 1:
            raise HTTPError(
                url, 400, "no data", None,
                io.BytesIO(b'{"message":"No data is available for this date range."}'),
            )
        payload = {
            "meta": {"currency": "USD"},
            "values": [{"datetime": "2010-01-01", "close": "10.5"}],
        }
        return io.BytesIO(json.dumps(payload).encode("utf-8"))

    monkeypatch.setattr("stockfolio.prices.provider.urlopen", fake_urlopen)
    monkeypatch.setattr("stockfolio.prices.provider.time.sleep", lambda _seconds: None)

    prices = PriceProvider("secret-token").get_daily_closes("AAPL", date(2000, 1, 1), date(2010, 1, 1))

    assert len(calls) == 2
    assert [(price.date, price.close_usd) for price in prices] == [
        (date(2010, 1, 1), Decimal("10.5")),
    ]
