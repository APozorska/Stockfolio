import io
import json
from datetime import date, datetime, timedelta
from decimal import Decimal
from urllib.error import HTTPError
from urllib.parse import parse_qs, urlparse

import pytest

from stockfolio.prices.price_book import ClosingPrice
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


def test_batches_use_one_request_per_group_and_limit_credits(monkeypatch):
    clock = [0.0]
    waits = []
    calls = []

    def sleep(seconds):
        waits.append(seconds)
        clock[0] += seconds

    def fake_urlopen(request, timeout):
        assert request.full_url == PriceProvider.BATCH_URL
        assert request.get_method() == "POST"
        assert request.get_header("Authorization") == "apikey secret-token"
        assert timeout == PriceProvider.TIMEOUT_SECONDS
        items = json.loads(request.data)
        calls.append((clock[0], items))
        data = {}
        for key, item in items.items():
            query = parse_qs(urlparse(item["url"]).query)
            assert query["apikey"] == ["secret-token"]
            symbol = query["symbol"][0]
            data[key] = {"status": "success", "response": {
                "meta": {"currency": "USD", "symbol": symbol},
                "values": [{"datetime": query["start_date"][0], "close": "10.5"}],
            }}
        return io.BytesIO(json.dumps({"status": "success", "data": data}).encode("utf-8"))

    monkeypatch.setattr("stockfolio.prices.provider.urlopen", fake_urlopen)
    monkeypatch.setattr("stockfolio.prices.provider.time.monotonic", lambda: clock[0])
    monkeypatch.setattr("stockfolio.prices.provider.time.sleep", sleep)
    provider = PriceProvider("secret-token")
    start, end = date(2026, 11, 20), date(2026, 11, 21)
    requests = [(f"ABC{index}", start, end) for index in range(9)]

    first = list(provider.get_daily_closes_batch(requests[:8]))
    second = list(provider.get_daily_closes_batch(requests[8:]))

    assert [len(call[1]) for call in calls] == [8, 1]
    assert waits == [PriceProvider.CREDIT_WINDOW_SECONDS]
    assert calls[1][0] == PriceProvider.CREDIT_WINDOW_SECONDS
    assert [symbol for symbol, _ in first + second] == [request[0] for request in requests]
    assert all(prices == [ClosingPrice(start, symbol, Decimal("10.5"))] for symbol, prices in first + second)


def test_batch_preserves_successes_when_another_result_fails(monkeypatch):
    payload = {
        "status": "success",
        "data": {
            "0": {"status": "error", "response": {"code": 429, "message": "Credit limit reached"}},
            "1": {"status": "success", "response": {
                "meta": {"currency": "USD", "symbol": "DEF"},
                "values": [{"datetime": "2026-11-20", "close": "10"}],
            }},
            "2": {"status": "error", "response": {
                "code": 404, "message": "symbol is invalid",
            }},
        },
    }
    monkeypatch.setattr(
        "stockfolio.prices.provider.urlopen",
        lambda *_args, **_kwargs: io.BytesIO(json.dumps(payload).encode("utf-8")),
    )
    day = date(2026, 11, 20)

    results = dict(PriceProvider("secret-token").get_daily_closes_batch([
        ("ABC", day, day), ("DEF", day, day), ("XYZ", day, day),
    ]))

    assert isinstance(results["ABC"], ValueError)
    assert "429" in str(results["ABC"])
    assert results["DEF"] == [ClosingPrice(day, "DEF", Decimal("10"))]
    assert isinstance(results["XYZ"], UnsupportedSymbolError)


def test_batch_reports_individual_provider_warnings(monkeypatch):
    payload = {"status": "success", "data": {
        "0": {"status": "error", "response": {"code": 400, "message": "No data for this date range"}},
        "1": {"status": "error", "response": {"code": 404, "message": "You are not authorized to access OCEA data"}},
        "2": {"status": "error", "response": {"code": 404, "message": "symbol is invalid"}},
    }}
    monkeypatch.setattr(
        "stockfolio.prices.provider.urlopen",
        lambda *_args, **_kwargs: io.BytesIO(json.dumps(payload).encode("utf-8")),
    )
    day = date(2026, 11, 20)
    results = dict(PriceProvider("secret-token").get_daily_closes_batch([
        ("ABC", day, day), ("DEF", day, day), ("XYZ", day, day),
    ]))

    assert isinstance(results["ABC"], NoPriceDataError)
    assert isinstance(results["DEF"], ProviderDataAccessError)
    assert isinstance(results["XYZ"], UnsupportedSymbolError)


def test_batch_sends_each_symbols_requested_dates(monkeypatch):
    seen = {}

    def fake_urlopen(request, timeout):
        data = {}
        for key, item in json.loads(request.data).items():
            query = parse_qs(urlparse(item["url"]).query)
            symbol = query["symbol"][0]
            seen[symbol] = query
            data[key] = {"status": "success", "response": {
                "meta": {"currency": "USD", "symbol": symbol},
                "values": [{"datetime": query["start_date"][0], "close": "10"}],
            }}
        return io.BytesIO(json.dumps({"status": "success", "data": data}).encode("utf-8"))

    monkeypatch.setattr("stockfolio.prices.provider.urlopen", fake_urlopen)
    results = list(PriceProvider("secret-token").get_daily_closes_batch([
        ("ABC", date(2026, 11, 18), date(2026, 11, 20)),
        ("DEF", date(2026, 11, 20), date(2026, 11, 21)),
    ]))

    assert seen["ABC"]["start_date"] == ["2026-11-18"]
    assert seen["ABC"]["end_date"][0].startswith("2026-11-21T")
    assert seen["DEF"]["start_date"] == ["2026-11-20"]
    assert seen["DEF"]["end_date"][0].startswith("2026-11-22T")
    assert [symbol for symbol, _ in results] == ["ABC", "DEF"]


def test_batch_rejects_missing_result_without_discarding_other_results(monkeypatch):
    payload = {"status": "success", "data": {
        "1": {"status": "success", "response": {
            "meta": {"currency": "USD", "symbol": "DEF"},
            "values": [{"datetime": "2026-11-20", "close": "10"}],
        }},
    }}
    monkeypatch.setattr(
        "stockfolio.prices.provider.urlopen",
        lambda *_args, **_kwargs: io.BytesIO(json.dumps(payload).encode("utf-8")),
    )
    day = date(2026, 11, 20)

    results = dict(PriceProvider("secret-token").get_daily_closes_batch([
        ("ABC", day, day), ("DEF", day, day),
    ]))

    assert isinstance(results["ABC"], ValueError)
    assert "missing or invalid result for ABC" in str(results["ABC"])
    assert results["DEF"] == [ClosingPrice(day, "DEF", Decimal("10"))]


def test_batch_stops_before_requesting_more_chunks_after_fatal_error(monkeypatch):
    calls = []

    def fake_urlopen(request, timeout):
        calls.append(request)
        payload = {"status": "success", "data": {
            "0": {"status": "error", "response": {"code": 429, "message": "Credit limit reached"}},
            "1": {"status": "success", "response": {
                "meta": {"currency": "USD", "symbol": "DEF"},
                "values": [{"datetime": "2000-01-01", "close": "10"}],
            }},
        }}
        return io.BytesIO(json.dumps(payload).encode("utf-8"))

    monkeypatch.setattr("stockfolio.prices.provider.urlopen", fake_urlopen)
    results = list(PriceProvider("secret-token").get_daily_closes_batch([
        ("ABC", date(2000, 1, 1), date(2000, 1, 1)),
        ("DEF", date(2000, 1, 1), date(2010, 1, 1)),
    ]))

    assert len(calls) == 1
    assert [symbol for symbol, _ in results] == ["ABC", "DEF"]
    assert all(isinstance(result, ValueError) for _, result in results)
    assert "not completed" in str(results[1][1])


def test_batch_retrieves_long_history_in_multiple_chunks(monkeypatch):
    calls = []

    def fake_urlopen(request, timeout):
        items = json.loads(request.data)
        calls.append(items)
        query = parse_qs(urlparse(items["0"]["url"]).query)
        values = [] if len(calls) == 1 else [{"datetime": "2010-01-01", "close": "10.5"}]
        payload = {"status": "success", "data": {"0": {"status": "success", "response": {
            "meta": {"currency": "USD", "symbol": "ABC"}, "values": values,
        }}}}
        return io.BytesIO(json.dumps(payload).encode("utf-8"))

    monkeypatch.setattr("stockfolio.prices.provider.urlopen", fake_urlopen)

    result = list(PriceProvider("secret-token").get_daily_closes_batch([
        ("ABC", date(2000, 1, 1), date(2010, 1, 1)),
    ]))

    assert len(calls) == 2
    assert result == [("ABC", [ClosingPrice(date(2010, 1, 1), "ABC", Decimal("10.5"))])]


def test_batch_sanitizes_http_errors(monkeypatch):
    def fail_with_http_error(request, **_kwargs):
        raise HTTPError(
            request.full_url, 403, "forbidden", None, io.BytesIO(b'{"message":"Access denied for secret-token"}'),
        )

    monkeypatch.setattr("stockfolio.prices.provider.urlopen", fail_with_http_error)
    day = date(2026, 11, 20)
    with pytest.raises(ValueError, match="HTTP 403") as exc:
        list(PriceProvider("secret-token").get_daily_closes_batch([("ABC", day, day)]))
    assert "secret-token" not in str(exc.value)
    assert "[redacted]" in str(exc.value)
