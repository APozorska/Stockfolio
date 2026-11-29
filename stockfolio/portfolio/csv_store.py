from datetime import datetime
from pathlib import Path

from stockfolio.utils.csvfile import parse_date, parse_decimal, read_rows
from stockfolio.portfolio.records import BUY, DEPOSIT, SELL, WITHDRAWAL, CashFlow, Trade


class PortfolioCsvStore:
    """
    Validated access to the two ledger files of one USD account.

    Attributes:
        trades_path: Path of transactions.csv.
        cash_flows_path: Path of cash_flows.csv.
    """

    TRADE_COLUMNS = ("execution_id", "executed_at", "ticker", "side", "quantity", "price_usd", "fee_usd")
    CASH_FLOW_COLUMNS = ("event_id", "date", "type", "amount_usd")

    def __init__(self, trades_path: Path, cash_flows_path: Path):
        self.trades_path = trades_path
        self.cash_flows_path = cash_flows_path

    def load_trades(self) -> list[Trade]:
        """
        Read every trade in file order.

        Raises:
            ValueError: An invalid row; the message names the file, line and field.
        """
        trades = []
        for line, row in read_rows(self.trades_path, self.TRADE_COLUMNS):
            try:
                trades.append(self._parse_trade(row))
            except ValueError as exc:
                raise ValueError(f"{self.trades_path}:{line}: {exc}") from exc
        return trades

    def load_cash_flows(self) -> list[CashFlow]:
        """
        Read every deposit and withdrawal in file order.

        Raises:
            ValueError: An invalid row; the message names the file, line and field.
        """
        flows = []
        for line, row in read_rows(self.cash_flows_path, self.CASH_FLOW_COLUMNS):
            try:
                if row["type"] not in {DEPOSIT, WITHDRAWAL}:
                    raise ValueError(f"type must be {DEPOSIT} or {WITHDRAWAL}")
                flows.append(CashFlow(
                    row["event_id"], parse_date(row["date"]), row["type"], parse_decimal(row, "amount_usd"),
                ))
            except ValueError as exc:
                raise ValueError(f"{self.cash_flows_path}:{line}: {exc}") from exc
        return flows

    @staticmethod
    def _parse_trade(row: dict[str, str]) -> Trade:
        if row["side"] not in {BUY, SELL}:
            raise ValueError(f"side must be {BUY} or {SELL}")
        try:
            executed_at = datetime.fromisoformat(row["executed_at"])
        except ValueError as exc:
            raise ValueError("executed_at must be an ISO 8601 timestamp with a UTC offset") from exc
        if executed_at.utcoffset() is None:
            raise ValueError("executed_at must include a UTC offset")
        return Trade(
            execution_id=row["execution_id"],
            executed_at=executed_at,
            ticker=row["ticker"].upper(),
            side=row["side"],
            quantity=parse_decimal(row, "quantity"),
            price_usd=parse_decimal(row, "price_usd"),
            fee_usd=parse_decimal(row, "fee_usd", allow_zero=True),
        )
