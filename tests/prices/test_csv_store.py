from datetime import date
from decimal import Decimal

import pytest

from stockfolio.prices.csv_store import PriceCsvStore
from stockfolio.prices.price_book import ClosingPrice


def test_add_prices_preserves_existing_rows_and_is_idempotent(tmp_path):
    path = tmp_path / "prices.csv"
    path.write_text("date,ticker,close_usd\n2026-11-20,ABC,115.00\n", encoding="utf-8")
    store = PriceCsvStore(path)

    added = store.add([
        ClosingPrice(date(2026, 11, 20), "ABC", Decimal("115.00")),
        ClosingPrice(date(2026, 11, 21), "abc", Decimal("116.25")),
    ])

    assert added == 1
    assert store.load() == [
        ClosingPrice(date(2026, 11, 20), "ABC", Decimal("115.00")),
        ClosingPrice(date(2026, 11, 21), "ABC", Decimal("116.25")),
    ]
    assert store.add([ClosingPrice(date(2026, 11, 21), "ABC", Decimal("116.25"))]) == 0


def test_add_prices_rejects_conflicts_without_changing_file(tmp_path):
    path = tmp_path / "prices.csv"
    original = "date,ticker,close_usd\n2026-11-20,ABC,115.00\n"
    path.write_text(original, encoding="utf-8")
    store = PriceCsvStore(path)

    with pytest.raises(ValueError, match="Conflicting closing price for ABC on 2026-11-20"):
        store.add([ClosingPrice(date(2026, 11, 20), "ABC", Decimal("116.00"))])

    assert path.read_text(encoding="utf-8") == original


def test_add_prices_rejects_non_positive_values(tmp_path):
    store = PriceCsvStore(tmp_path / "prices.csv")

    with pytest.raises(ValueError, match="Invalid closing price for ABC"):
        store.add([ClosingPrice(date(2026, 11, 20), "ABC", Decimal("0"))])

    assert not store.path.exists()
