import json
import time
from collections import deque
from datetime import date, datetime, timedelta
from decimal import Decimal, InvalidOperation
from urllib.error import HTTPError, URLError
from urllib.parse import urlencode
from urllib.request import urlopen

from stockfolio.prices.price_book import ClosingPrice


class UnsupportedSymbolError(ValueError):
    """Twelve Data does not recognize the requested symbol."""


class NoPriceDataError(ValueError):
    """Twelve Data returned no daily prices for the requested symbol and range."""


class ProviderDataAccessError(ValueError):
    """The account cannot access the data feed required for the requested symbol."""


class PriceProvider:
    """Fetch daily stock candles from Twelve Data."""

    URL = "https://api.twelvedata.com/time_series"
    TIMEOUT_SECONDS = 20
    OUTPUT_SIZE = 5000
    MAX_REQUEST_DAYS = 3650
    MAX_CREDITS_PER_WINDOW = 8
    CREDIT_WINDOW_SECONDS = 60.1

    def __init__(self, api_key: str):
        """Set the Twelve Data API key without exposing it in output."""
        if not api_key.strip():
            raise ValueError("Twelve Data API key cannot be empty")
        self._api_key = api_key.strip()
        self._credit_times: deque[float] = deque()

    def get_daily_closes(self, ticker: str, start: date, end: date) -> list[ClosingPrice]:
        """Return daily closing prices for `ticker` between the inclusive dates.

        Returns:
            Prices in ascending session-date order.

        Raises:
            ValueError: Twelve Data rejects the request, returns no data or supplies invalid candles.
        """
        if start > end:
            raise ValueError(f"Invalid Twelve Data date range for {ticker}: {start} is after {end}")
        symbol = ticker.strip().upper()
        if not symbol:
            raise ValueError("Twelve Data ticker cannot be empty")

        prices = []
        chunk_start = start
        while chunk_start <= end:
            chunk_end = min(end, chunk_start + timedelta(days=self.MAX_REQUEST_DAYS - 1))
            prices.extend(self._get_chunk(symbol, chunk_start, chunk_end))
            chunk_start = chunk_end + timedelta(days=1)

        if not prices:
            raise NoPriceDataError(
                f"Twelve Data returned no daily prices for {symbol} from {start} through {end}"
            )

        prices.sort(key=lambda price: price.date)
        return prices

    def _get_chunk(self, symbol: str, start: date, end: date) -> list[ClosingPrice]:
        self._wait_for_rate_limit()
        params = urlencode(self._request_params(symbol, start, end) | {"apikey": self._api_key})
        try:
            with urlopen(f"{self.URL}?{params}", timeout=self.TIMEOUT_SECONDS) as response:
                body = response.read()
        except HTTPError as exc:
            detail = self._error_message(exc.read())
            if "no data" in detail.lower():
                return []
            if self._is_data_access_error(exc.code, detail):
                raise ProviderDataAccessError(
                    f"Twelve Data denied access to the data feed for {symbol}: {detail}"
                ) from None
            if self._is_invalid_symbol_error(exc.code, detail):
                raise UnsupportedSymbolError(
                    f"Twelve Data does not recognize symbol {symbol}: {detail}"
                ) from None
            suffix = f": {detail}" if detail else ""
            raise ValueError(f"Twelve Data returned HTTP {exc.code} for {symbol}{suffix}") from None
        except URLError as exc:
            reason = str(exc.reason).replace(self._api_key, "[redacted]")
            raise ValueError(f"Could not connect to Twelve Data for {symbol}: {reason}") from exc

        try:
            data = json.loads(body.decode("utf-8"), parse_float=Decimal)
        except (json.JSONDecodeError, UnicodeDecodeError) as exc:
            raise ValueError(f"Twelve Data returned invalid JSON for {symbol}") from exc
        return self._parse_response(data, symbol, start, end)

    def _request_params(self, symbol: str, start: date, end: date) -> dict[str, str | int]:
        return {
            "symbol": symbol,
            "interval": "1day",
            "start_date": start.isoformat(),
            "end_date": f"{end + timedelta(days=1)}T{datetime.now().strftime('%H:%M:%S')}",
            "outputsize": self.OUTPUT_SIZE,
        }

    def _parse_response(self, data: object, symbol: str, start: date, end: date) -> list[ClosingPrice]:
        """Validate a Twelve Data response and return normalized closing prices."""
        if not isinstance(data, dict):
            raise ValueError(f"Twelve Data returned an invalid response for {symbol}")
        if data.get("status") == "error":
            message = self._error_message(data)
            if "no data" in message.lower():
                return []
            code = data.get("code")
            if self._is_data_access_error(code, message):
                raise ProviderDataAccessError(
                    f"Twelve Data denied access to the data feed for {symbol}: {message}"
                )
            if self._is_invalid_symbol_error(code, message):
                raise UnsupportedSymbolError(
                    f"Twelve Data does not recognize symbol {symbol}: {message}"
                )
            detail = f" ({str(code).replace(self._api_key, '[redacted]')})" if code is not None else ""
            suffix = f": {message}" if message else ""
            raise ValueError(f"Twelve Data rejected the request for {symbol}{detail}{suffix}")

        metadata = data.get("meta")
        if isinstance(metadata, dict) and metadata.get("symbol") not in (None, symbol):
            raise ValueError(f"Twelve Data returned a mismatched symbol for {symbol}")
        if not isinstance(metadata, dict) or metadata.get("currency") != "USD":
            currency = metadata.get("currency") if isinstance(metadata, dict) else None
            raise ValueError(
                f"Twelve Data returned an unsupported currency for {symbol}: {currency or 'missing'}; expected USD"
            )

        values = data.get("values")
        if not isinstance(values, list):
            raise ValueError(f"Twelve Data returned invalid daily candle values for {symbol}")
        if not values:
            return []
        if len(values) >= self.OUTPUT_SIZE:
            raise ValueError(
                f"Twelve Data returned {self.OUTPUT_SIZE} or more candles for {symbol}; "
                "the requested range may be incomplete"
            )

        prices = []
        seen_dates = set()
        for value in values:
            if not isinstance(value, dict):
                raise ValueError(f"Twelve Data returned an invalid daily candle for {symbol}")
            try:
                price_date = date.fromisoformat(value["datetime"])
            except (KeyError, TypeError, ValueError) as exc:
                raise ValueError(f"Twelve Data returned an invalid candle date for {symbol}") from exc
            if price_date > end:
                continue
            if price_date < start or price_date in seen_dates:
                raise ValueError(f"Twelve Data returned an invalid or duplicate candle date for {symbol}")
            seen_dates.add(price_date)

            close = value.get("close")
            if isinstance(close, bool) or not isinstance(close, (Decimal, int, str)):
                raise ValueError(f"Twelve Data returned an invalid closing price for {symbol} on {price_date}")
            try:
                close_usd = close if isinstance(close, Decimal) else Decimal(str(close))
            except InvalidOperation as exc:
                raise ValueError(f"Twelve Data returned an invalid closing price for {symbol} on {price_date}") from exc
            if not close_usd.is_finite() or close_usd <= 0:
                raise ValueError(f"Twelve Data returned an invalid closing price for {symbol} on {price_date}")
            prices.append(ClosingPrice(price_date, symbol, close_usd))

        return prices

    def _error_message(self, body: bytes | dict) -> str:
        if isinstance(body, bytes):
            try:
                body = json.loads(body.decode("utf-8"))
            except (json.JSONDecodeError, UnicodeDecodeError):
                return ""
        if not isinstance(body, dict):
            return ""
        message = body.get("message") or body.get("error")
        if not isinstance(message, str):
            return ""
        return message.replace(self._api_key, "[redacted]")

    @staticmethod
    def _is_invalid_symbol_error(code: object, message: str) -> bool:
        normalized = message.lower()
        return (
            str(code) == "404"
            and "symbol" in normalized
            and ("invalid" in normalized or "missing" in normalized)
        )

    @staticmethod
    def _is_data_access_error(code: object, message: str) -> bool:
        normalized = message.lower()
        return (
            str(code) == "404"
            and (
                ("not authorized to access" in normalized and " data" in normalized)
                or ("symbol is available starting with" in normalized and "plan" in normalized)
            )
        )

    def _wait_for_rate_limit(self) -> None:
        while True:
            now = time.monotonic()
            while self._credit_times and now - self._credit_times[0] >= self.CREDIT_WINDOW_SECONDS:
                self._credit_times.popleft()
            if len(self._credit_times) < self.MAX_CREDITS_PER_WINDOW:
                self._credit_times.append(now)
                return
            time.sleep(self.CREDIT_WINDOW_SECONDS - (now - self._credit_times[0]))
