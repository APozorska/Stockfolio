from collections.abc import Iterable
from datetime import date
from decimal import Decimal

from stockfolio.portfolio.csv_store import PortfolioCsvStore
from stockfolio.portfolio.records import ZERO, CashFlow, PortfolioPosition, PortfolioState, Trade


class PortfolioLedger:
    """
    The full history of trades and cash flows of one USD account.

    The ledger has to start from an empty account, so every deposit, withdrawal and trade is needed.
    A trade belongs to the day in its recorded UTC offset. Sales use the average cost method.
    """

    def __init__(self, trades: Iterable[Trade], cash_flows: Iterable[CashFlow]):
        self._trades = tuple(sorted(trades, key=lambda trade: trade.executed_at))
        self._cash_flows = tuple(sorted(cash_flows, key=lambda flow: flow.date))

    @classmethod
    def from_store(cls, store: PortfolioCsvStore) -> "PortfolioLedger":
        """Load both ledger files of `store`."""
        return cls(store.load_trades(), store.load_cash_flows())

    def get_event_dates(self) -> set[date]:
        """Return every day with a trade, deposit or withdrawal."""
        return {trade.trade_date for trade in self._trades} | {flow.date for flow in self._cash_flows}

    def get_trades_through(self, as_of: date) -> list[Trade]:
        """Return trades up to and including `as_of`, oldest first."""
        return [trade for trade in self._trades if trade.trade_date <= as_of]

    def get_cash_flows_through(self, as_of: date) -> list[CashFlow]:
        """Return deposits and withdrawals up to and including `as_of`, oldest first."""
        return [flow for flow in self._cash_flows if flow.date <= as_of]

    def get_state_at(self, as_of: date) -> PortfolioState:
        """
        Reconstruct the holdings at the end of `as_of`.

        Raises:
            ValueError: A sale of more shares than held at that moment.
        """
        return self._replay(as_of)[0]

    def get_realized_pnl_by_sale(self, as_of: date) -> dict[str, Decimal]:
        """
        Return the realized P&L of every sale up to and including `as_of`, by execution ID.

        A sale realizes its proceeds after fees minus the average cost of the shares sold; the values add up to the
        realized P&L of the state on that day.

        Raises:
            ValueError: A sale of more shares than held at that moment.
        """
        return self._replay(as_of)[1]

    def _replay(self, as_of: date) -> tuple[PortfolioState, dict[str, Decimal]]:
        """Replay the trades and cash flows up to `as_of`; return the state and the realized P&L of every sale."""
        cash = sum((flow.signed_amount_usd for flow in self.get_cash_flows_through(as_of)), ZERO)
        realized: dict[str, Decimal] = {}
        positions: dict[str, PortfolioPosition] = {}
        for trade in self.get_trades_through(as_of):
            position = positions.get(trade.ticker, PortfolioPosition(ZERO, ZERO))
            if trade.is_buy:
                cash -= trade.amount_usd
                positions[trade.ticker] = PortfolioPosition(
                    position.quantity + trade.quantity, position.cost_basis_usd + trade.amount_usd
                )
                continue

            if trade.quantity > position.quantity:
                raise ValueError(
                    f"Trade {trade.execution_id}: cannot sell {trade.quantity} {trade.ticker}; "
                    f"only {position.quantity} held"
                )
            remaining = position.quantity - trade.quantity
            if remaining:
                sold_cost = position.cost_basis_usd * trade.quantity / position.quantity
                positions[trade.ticker] = PortfolioPosition(remaining, position.cost_basis_usd - sold_cost)
            else:
                sold_cost = position.cost_basis_usd
                del positions[trade.ticker]
            cash += trade.amount_usd
            realized[trade.execution_id] = trade.amount_usd - sold_cost

        return PortfolioState(as_of, cash, positions, sum(realized.values(), ZERO)), realized
