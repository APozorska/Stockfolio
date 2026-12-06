import shutil
from datetime import date, datetime
from decimal import Decimal
from pathlib import Path

import pytest

from stockfolio.portfolio.import_payload import PortfolioImportBatch
from stockfolio.portfolio.records import CashMovement, Trade
from stockfolio.portfolio.sqlite_store import PortfolioSqliteStore
from stockfolio.workspace import Workspace

TESTDATA_DIR = Path(__file__).parent / "testdata"


@pytest.fixture
def testdata_portfolio_dir(tmp_path: Path) -> Path:
    """
    A synthetic SQLite portfolio and copied closing prices in <tmp_path>/workspace/portfolio.

    The ledger buys 10 + 5 ABC, sells 6, deposits 2000 and withdraws 200. On 2026-11-20 it holds 9 ABC with a
    FIFO cost basis of 951.40, 967.00 cash, 118.40 realized P&L and is worth 2002.00 (ABC 51.70%).
    """
    directory = Path(shutil.copytree(TESTDATA_DIR / "portfolio", tmp_path / "workspace" / "portfolio"))
    store = PortfolioSqliteStore(directory / "portfolio.sqlite3")
    store.initialize()
    store.merge_import(PortfolioImportBatch(
        "synthetic-test-account",
        (
            Trade("T001", datetime.fromisoformat("2026-11-16T15:40:00-05:00"), "ABC", "BUY",
                  Decimal("10"), Decimal("100.00"), Decimal("1.00")),
            Trade("T002", datetime.fromisoformat("2026-11-17T10:05:00-05:00"), "ABC", "BUY",
                  Decimal("5"), Decimal("110.00"), Decimal("1.00")),
            Trade("T003", datetime.fromisoformat("2026-11-19T11:30:00-05:00"), "ABC", "SELL",
                  Decimal("6"), Decimal("120.00"), Decimal("1.00")),
        ),
        (
            CashMovement("C001", date(2026, 11, 13), "DEPOSIT", Decimal("2000.00")),
            CashMovement("C002", date(2026, 11, 20), "WITHDRAWAL", Decimal("-200.00")),
        ),
    ))
    return directory


@pytest.fixture
def testdata_workspace(testdata_portfolio_dir: Path) -> Workspace:
    """A workspace that contains the `testdata_portfolio_dir` copy and no updates."""
    return Workspace(testdata_portfolio_dir.parent)
