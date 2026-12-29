import csv
import os
import tempfile
from collections.abc import Iterable
from decimal import Decimal
from pathlib import Path

from stockfolio.prices.price_book import ClosingPrice
from stockfolio.utils.csvfile import parse_date, parse_decimal, read_rows


class PriceCsvStore:
    """
    Validated access to prices.csv; at most one price per date and ticker.

    Attributes:
        path: Path of prices.csv.
    """

    COLUMNS = ("date", "ticker", "close_usd")

    def __init__(self, path: Path):
        self.path = path

    def load(self) -> list[ClosingPrice]:
        """
        Read every closing price in file order.

        Returns:
            The prices; an empty list when the file does not exist, because prices.csv is optional.

        Raises:
            ValueError: An invalid row; the message names the file and line.
        """
        if not self.path.exists():
            return []
        prices = []
        seen = set()
        for line, row in read_rows(self.path, self.COLUMNS, key_columns=()):
            try:
                price = ClosingPrice(
                    parse_date(row["date"]), row["ticker"].upper(), parse_decimal(row, "close_usd"),
                )
                key = (price.date, price.ticker)
                if key in seen:
                    raise ValueError("duplicate date + ticker")
                seen.add(key)
                prices.append(price)
            except ValueError as exc:
                raise ValueError(f"{self.path}:{line}: {exc}") from exc
        return prices

    def add(self, prices: Iterable[ClosingPrice]) -> int:
        """Add missing prices without replacing existing values.

        Returns:
            The number of rows added. Repeating an identical price is a no-op.

        Raises:
            ValueError: A price is invalid or conflicts with an existing date and ticker.
        """
        all_prices = {
            (price.date, price.ticker): price.close_usd
            for price in self.load()
        }
        added = 0
        for price in prices:
            ticker = price.ticker.strip().upper()
            close = price.close_usd
            if not ticker or not isinstance(close, Decimal) or not close.is_finite() or close <= Decimal("0"):
                raise ValueError(f"Invalid closing price for {ticker or '<empty ticker>'} on {price.date}")
            key = (price.date, ticker)
            existing = all_prices.get(key)
            if existing is not None:
                if existing != close:
                    raise ValueError(
                        f"Conflicting closing price for {ticker} on {price.date}: "
                        f"existing {existing}, imported {close}; resolve the CSV row before retrying"
                    )
                continue
            all_prices[key] = close
            added += 1

        if not added:
            return 0

        self.path.parent.mkdir(parents=True, exist_ok=True)
        temporary_path = None
        try:
            with tempfile.NamedTemporaryFile(
                mode="w", encoding="utf-8", newline="", dir=self.path.parent,
                prefix=f".{self.path.name}.", suffix=".tmp", delete=False,
            ) as file:
                temporary_path = Path(file.name)
                writer = csv.writer(file)
                writer.writerow(self.COLUMNS)
                for (price_date, ticker), close in sorted(all_prices.items()):
                    writer.writerow((price_date.isoformat(), ticker, format(close, "f")))
            os.replace(temporary_path, self.path)
            temporary_path = None
        finally:
            if temporary_path is not None:
                temporary_path.unlink(missing_ok=True)
        return added
