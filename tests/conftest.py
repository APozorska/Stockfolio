import shutil
from pathlib import Path

import pytest

from stockfolio.workspace import Workspace

TESTDATA_DIR = Path(__file__).parent / "testdata"


@pytest.fixture
def testdata_portfolio_dir(tmp_path: Path) -> Path:
    """
    A copy of tests/testdata/portfolio in <tmp_path>/workspace/portfolio.

    The ledger buys 10 + 5 ABC, sells 6, deposits 2000 and withdraws 200. On 2026-11-20 it holds 9 ABC with a
    cost basis of 931.20, 967.00 cash, 98.20 realized P&L and is worth 2002.00 (ABC 51.70%).
    """
    return Path(shutil.copytree(TESTDATA_DIR / "portfolio", tmp_path / "workspace" / "portfolio"))


@pytest.fixture
def testdata_workspace(testdata_portfolio_dir: Path) -> Workspace:
    """A workspace that contains the `testdata_portfolio_dir` copy and no updates."""
    return Workspace(testdata_portfolio_dir.parent)
