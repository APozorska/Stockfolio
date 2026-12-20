from collections import deque
from collections.abc import Iterable, Iterator
from datetime import date
from decimal import Decimal, getcontext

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
        """Return every day with a trade, deposit or withdrawal."""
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
        return self._replay(as_of)[0]

    def get_realized_pnl_by_sale(self, as_of: date) -> dict[str, Decimal]:
        """
        Return the realized P&L of every sale up to and including `as_of`, by execution ID.

        A sale realizes its proceeds after fees minus the cost of the oldest remaining purchase lots sold; the values
        add up to the realized P&L of the state on that day.

        Raises:
            ValueError: A sale of more shares than held at that moment.
        """
        return self._replay(as_of)[1]

    @staticmethod
    def _flow_amount(flow: CashMovement) -> Decimal:
        # Preserve the previous withdrawal negation under non-default Decimal contexts.
        return -flow.amount_usd.copy_abs() if flow.type == "WITHDRAWAL" else flow.amount_usd

    def iter_states_at(self, dates: Iterable[date]) -> Iterator[PortfolioState]:
        """Return states for distinct dates in order, reusing earlier calculations when safe."""
        days = sorted(set(dates))
        if not days:
            return
        if not self._can_replay_incrementally(days[-1]):
            for day in days:
                yield self.get_state_at(day)
            return

        trade_index = flow_index = event_index = 0
        positions: dict[str, PortfolioPosition] = {}
        lots: dict[str, deque[tuple[Decimal, Decimal]]] = {}
        cash = realized = ZERO
        for day in days:
            while flow_index < len(self._cash_flows) and self._cash_flows[flow_index].date <= day:
                cash += self._flow_amount(self._cash_flows[flow_index])
                flow_index += 1
            while event_index < len(self._cash_events) and self._cash_events[event_index].date <= day:
                cash += self._cash_events[event_index].amount_usd
                event_index += 1
            while trade_index < len(self._trades) and self._trades[trade_index].trade_date <= day:
                trade = self._trades[trade_index]
                cash = cash - trade.amount_usd if trade.is_buy else cash + trade.amount_usd
                sale_pnl = self._apply_trade(positions, lots, trade)
                if sale_pnl is not None:
                    realized += sale_pnl
                trade_index += 1
            yield PortfolioState(day, cash, positions.copy(), realized)

    def _can_replay_incrementally(self, until: date) -> bool:
        # Local trade days can be out of order when executions have different UTC offsets.
        if any(a.trade_date > b.trade_date for a, b in zip(self._trades, self._trades[1:])):
            return False
        sales = [trade.execution_id for trade in self._trades if trade.trade_date <= until and not trade.is_buy]
        if len(set(sales)) != len(sales):
            return False
        amounts = ([self._flow_amount(flow) for flow in self._cash_flows if flow.date <= until]
                   + [event.amount_usd for event in self._cash_events if event.date <= until]
                   + [trade.amount_usd for trade in self._trades if trade.trade_date <= until])
        nonzero = [amount for amount in amounts if amount]
        if not nonzero:
            return True
        context = getcontext()
        lowest = min(amount.as_tuple().exponent for amount in nonzero)
        highest = max(amount.adjusted() for amount in nonzero)
        growth = len(str(len(nonzero)))
        # Reordering cash additions is safe only when every possible intermediate sum is exact.
        return (highest - lowest + 1 + growth <= context.prec
                and lowest >= context.Emin and highest + growth <= context.Emax)

    def _replay(self, as_of: date) -> tuple[PortfolioState, dict[str, Decimal]]:
        """Replay the trades and cash flows up to `as_of`; return the state and the realized P&L of every sale."""
        cash = sum((self._flow_amount(flow) for flow in self.get_cash_flows_through(as_of)), ZERO)
        cash += sum((event.amount_usd for event in self.get_cash_events_through(as_of)), ZERO)
        realized: dict[str, Decimal] = {}
        positions: dict[str, PortfolioPosition] = {}
        lots: dict[str, deque[tuple[Decimal, Decimal]]] = {}
        for trade in self.get_trades_through(as_of):
            cash = cash - trade.amount_usd if trade.is_buy else cash + trade.amount_usd
            sale_pnl = self._apply_trade(positions, lots, trade)
            if sale_pnl is not None:
                realized[trade.execution_id] = sale_pnl

        return PortfolioState(as_of, cash, positions, sum(realized.values(), ZERO)), realized

    @staticmethod
    def _apply_trade(
        positions: dict[str, PortfolioPosition], lots: dict[str, deque[tuple[Decimal, Decimal]]], trade: Trade
    ) -> Decimal | None:
        position = positions.get(trade.ticker, PortfolioPosition(ZERO, ZERO))
        if trade.is_buy:
            lots.setdefault(trade.ticker, deque()).append((trade.quantity, trade.amount_usd))
            positions[trade.ticker] = PortfolioPosition(
                position.quantity + trade.quantity, position.cost_basis_usd + trade.amount_usd
            )
            return None
        if trade.quantity > position.quantity:
            raise ValueError(
                f"Trade {trade.execution_id}: cannot sell {trade.quantity} {trade.ticker}; "
                f"only {position.quantity} held"
            )
        remaining_to_sell = trade.quantity
        sold_cost = ZERO
        ticker_lots = lots[trade.ticker]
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
            positions[trade.ticker] = PortfolioPosition(remaining, remaining_cost)
        else:
            del positions[trade.ticker]
            del lots[trade.ticker]
        return trade.amount_usd - sold_cost
