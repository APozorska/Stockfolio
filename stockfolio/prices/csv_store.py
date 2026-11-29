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
