import bisect
from collections.abc import Iterable
from dataclasses import dataclass
from datetime import date
from decimal import Decimal
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    # csv_store imports ClosingPrice from this module
    from stockfolio.prices.csv_store import PriceCsvStore


@dataclass(frozen=True)
class ClosingPrice:
    """
    One row of prices.csv.

    Attributes:
        date: Trading day of the close.
        ticker: Stock symbol in upper case.
        close_usd: Closing price per share, positive.
    """

    date: date
    ticker: str
    close_usd: Decimal


class PriceBook:
    """All known closing prices by ticker."""

    def __init__(self, prices: Iterable[ClosingPrice] = ()):
        """Group the prices by ticker and sort them by date."""
        self._by_ticker: dict[str, list[ClosingPrice]] = {}
        for price in prices:
            self._by_ticker.setdefault(price.ticker, []).append(price)
        for history in self._by_ticker.values():
            history.sort(key=lambda price: price.date)

    @classmethod
    def from_store(cls, store: "PriceCsvStore") -> "PriceBook":
        """Load the prices of `store`."""
        return cls(store.load())

    def find_latest(self, ticker: str, as_of: date) -> ClosingPrice | None:
        """Return the last price on or before `as_of`, or None when there is none."""
        history = self._by_ticker.get(ticker, [])
        index = bisect.bisect_right(history, as_of, key=lambda price: price.date)
        return history[index - 1] if index else None

    def get_history(self, ticker: str, *, until: date | None = None) -> list[ClosingPrice]:
        """Return the prices of `ticker`, oldest first, optionally only up to and including `until`."""
        return [price for price in self._by_ticker.get(ticker, []) if until is None or price.date <= until]

    def get_dates(self) -> set[date]:
        """Return every day with at least one price."""
        return {price.date for history in self._by_ticker.values() for price in history}
