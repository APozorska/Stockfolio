from collections import deque
from collections.abc import Iterable, Iterator
from datetime import date
from decimal import Decimal

from stockfolio.portfolio.records import CASH_FLOW_TYPES, ZERO, CashMovement, PortfolioPosition, PortfolioState, Trade


class PortfolioLedger:
    """
    The full history of trades and cash flows of one USD account.

    The ledger has to start from an empty account, so every deposit, withdrawal, cash event and trade is needed.
    A trade belongs to the day in its recorded UTC offset. Sales consume the oldest remaining purchase lots per
    ticker (FIFO).
    """

    def __init__(self, trades: Iterable[Trade], cash_movements: Iterable[CashMovement]):
        self._trades = tuple(sorted(trades, key=lambda trade: trade.executed_at))
        movements = sorted(cash_movements, key=lambda movement: movement.date)
        self._cash_flows = tuple(item for item in movements if item.type in CASH_FLOW_TYPES)
        self._cash_events = tuple(item for item in movements if item.type not in CASH_FLOW_TYPES)

    def get_event_dates(self) -> set[date]:
        """Return every day with a trade, deposit, withdrawal or other cash event."""
        return ({trade.trade_date for trade in self._trades} | {flow.date for flow in self._cash_flows}
                | {event.date for event in self._cash_events})

    def get_trades_through(self, as_of: date) -> list[Trade]:
        """Return trades up to and including `as_of`, oldest first."""
        return [trade for trade in self._trades if trade.trade_date <= as_of]

    def get_cash_flows_through(self, as_of: date) -> list[CashMovement]:
        """Return deposits and withdrawals up to and including `as_of`, oldest first."""
        return [flow for flow in self._cash_flows if flow.date <= as_of]

    def get_cash_events_through(self, as_of: date) -> list[CashMovement]:
        """Return non-trade cash events through the selected date, oldest first."""
        return [event for event in self._cash_events if event.date <= as_of]

    def get_state_at(self, as_of: date) -> PortfolioState:
        """
        Reconstruct the holdings at the end of `as_of`.

        Raises:
            ValueError: A sale of more shares than held at that moment.
        """
        return next(self._replay([as_of]))[0]

    def get_realized_pnl_by_sale(self, as_of: date) -> dict[str, Decimal]:
        """
        Return the realized P&L of every sale up to and including `as_of`, by execution ID.

        A sale realizes its proceeds after fees minus the cost of the oldest remaining purchase lots sold; the values
        add up to the realized P&L of the state on that day.

        Raises:
            ValueError: A sale of more shares than held at that moment.
        """
        return dict(next(self._replay([as_of]))[1])

    def iter_states_at(self, dates: Iterable[date]) -> Iterator[PortfolioState]:
        """
        Yield states for distinct dates in order, replaying the history once where possible.

        Raises:
            ValueError: A sale of more shares than held at that moment.
        """
        for state, _ in self._replay(dates):
            yield state

    def _replay(self, dates: Iterable[date]) -> Iterator[tuple[PortfolioState, dict[str, Decimal]]]:
        """
        Yield the state and the realized P&L of every sale at the end of each distinct date, oldest first.

        Each date includes the trades of its recorded local day and earlier, applied in execution order. Events are
        applied incrementally; when a later date adds a trade executed before one already applied, which different
        UTC offsets allow, its trades are replayed from the start. The yielded P&L dictionary changes on later dates.
        """
        flows, events, trades = self._cash_flows, self._cash_events, self._trades
        by_trade_date = sorted(range(len(trades)), key=lambda index: trades[index].trade_date)
        flow_cash = event_cash = ZERO
        next_flow = next_event = next_trade = 0
        replay = _TradeReplay()
        for day in sorted(set(dates)):
            while next_flow < len(flows) and flows[next_flow].date <= day:
                flow_cash += flows[next_flow].amount_usd
                next_flow += 1
            while next_event < len(events) and events[next_event].date <= day:
                event_cash += events[next_event].amount_usd
                next_event += 1
            added = []
            while next_trade < len(by_trade_date) and trades[by_trade_date[next_trade]].trade_date <= day:
                added.append(by_trade_date[next_trade])
                next_trade += 1
            added.sort()
            if added and added[0] < replay.last_index:
                replay = _TradeReplay()
                added = sorted(by_trade_date[:next_trade])
            for index in added:
                replay.apply(index, trades[index])
            cash = flow_cash + event_cash + replay.cash
            yield PortfolioState(day, cash, dict(replay.positions), replay.realized_total), replay.realized


class _TradeReplay:
    """Apply trades in execution order, tracking trade cash, FIFO lots, positions and realized P&L."""

    def __init__(self) -> None:
        self.cash = ZERO
        self.positions: dict[str, PortfolioPosition] = {}
        self.realized: dict[str, Decimal] = {}
        self.realized_total = ZERO
        self.last_index = -1
        self._lots: dict[str, deque[tuple[Decimal, Decimal]]] = {}

    def apply(self, index: int, trade: Trade) -> None:
        """Apply the trade at `index` of the execution-ordered trades, which must exceed every applied index."""
        self.cash = self.cash - trade.amount_usd if trade.is_buy else self.cash + trade.amount_usd
        self.last_index = index
        position = self.positions.get(trade.ticker, PortfolioPosition(ZERO, ZERO))
        if trade.is_buy:
            self._lots.setdefault(trade.ticker, deque()).append((trade.quantity, trade.amount_usd))
            self.positions[trade.ticker] = PortfolioPosition(
                position.quantity + trade.quantity, position.cost_basis_usd + trade.amount_usd
            )
            return
        if trade.quantity > position.quantity:
            raise ValueError(
                f"Trade {trade.execution_id}: cannot sell {trade.quantity} {trade.ticker}; "
                f"only {position.quantity} held"
            )
        remaining_to_sell = trade.quantity
        sold_cost = ZERO
        ticker_lots = self._lots[trade.ticker]
        while remaining_to_sell:
            lot_quantity, lot_cost = ticker_lots.popleft()
            if remaining_to_sell >= lot_quantity:
                sold_cost += lot_cost
                remaining_to_sell -= lot_quantity
            else:
                lot_cost_sold = lot_cost * remaining_to_sell / lot_quantity
                sold_cost += lot_cost_sold
                ticker_lots.appendleft((lot_quantity - remaining_to_sell, lot_cost - lot_cost_sold))
                remaining_to_sell = ZERO
        remaining = position.quantity - trade.quantity
        if remaining:
            remaining_cost = sum((cost for _, cost in ticker_lots), ZERO)
            self.positions[trade.ticker] = PortfolioPosition(remaining, remaining_cost)
        else:
            del self.positions[trade.ticker]
            del self._lots[trade.ticker]
        sale_pnl = trade.amount_usd - sold_cost
        self.realized[trade.execution_id] = sale_pnl
        self.realized_total += sale_pnl
