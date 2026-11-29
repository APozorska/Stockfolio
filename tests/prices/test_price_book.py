from datetime import date
from decimal import Decimal

import pytest

from stockfolio.prices.csv_store import PriceCsvStore
from stockfolio.prices.price_book import PriceBook


def test_latest_price(testdata_portfolio_dir):
    """Before the first price there is none; after the last one, the last one is used; other tickers have none."""
    book = PriceBook.from_store(PriceCsvStore(testdata_portfolio_dir / "prices.csv"))

    assert len(book.get_history("ABC")) == 5
    assert book.find_latest("ABC", date(2026, 11, 15)) is None
    assert book.find_latest("ABC", date(2026, 11, 18)).close_usd == Decimal("113.00")
    assert book.find_latest("ABC", date(2026, 11, 22)).date == date(2026, 11, 20)
    assert book.find_latest("XYZ", date(2026, 11, 22)) is None
    assert [price.date.day for price in book.get_history("ABC", until=date(2026, 11, 17))] == [16, 17]


def test_missing_file(tmp_path):
    """prices.csv is optional, so a missing file is not an error."""
    book = PriceBook.from_store(PriceCsvStore(tmp_path / "prices.csv"))
    assert book.get_dates() == set()


@pytest.mark.parametrize("first, repeated", [("ABC", "ABC"), ("ABC", "abc"), ("abc", "ABC")])
def test_rejects_duplicate_price_in_csv(tmp_path, first, repeated):
    """A date and ticker must be unique even when the ticker uses different case."""
    path = tmp_path / "prices.csv"
    path.write_text(
        f"date,ticker,close_usd\n2026-11-20,{first},1\n2026-11-20,XYZ,2\n2026-11-20,{repeated},3\n",
        encoding="utf-8",
    )
    with pytest.raises(ValueError, match=r"prices\.csv:4: duplicate date \+ ticker"):
        PriceBook.from_store(PriceCsvStore(path))
