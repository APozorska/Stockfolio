from collections.abc import Iterable, Iterator
from dataclasses import dataclass
from datetime import date
from decimal import Decimal

from stockfolio.portfolio.records import ZERO, PortfolioPosition, PortfolioState
from stockfolio.portfolio.ledger import PortfolioLedger
from stockfolio.prices.price_book import ClosingPrice, PriceBook

HUNDRED = Decimal("100")


class MissingPriceError(ValueError):
    """An open position has no closing price on or before the valuation date."""


@dataclass(frozen=True)
class ValuedPortfolioPosition(PortfolioPosition):
    """
    An open position valued with a closing price: the shares and their cost, plus the price and what follows from it.

    Attributes:
        ticker: Stock symbol.
        price: Latest closing price on or before the valuation day; its date may be earlier.
        weight_pct: Market value as a percentage of the total portfolio value, or None when the total is
            zero or negative.
    """

    ticker: str
    price: ClosingPrice
    weight_pct: Decimal | None

    @property
    def market_value_usd(self) -> Decimal:
        """Quantity × closing price."""
        return self.quantity * self.price.close_usd

    @property
    def unrealized_pnl_usd(self) -> Decimal:
        """Market value minus cost basis."""
        return self.market_value_usd - self.cost_basis_usd

    def calculate_price_age_days(self, as_of: date) -> int:
        """Return how many days before `as_of` the closing price was published."""
        return (as_of - self.price.date).days


@dataclass(frozen=True)
class ValuedPortfolioState(PortfolioState):
    """
    The portfolio at the end of a day, valued with the latest closing prices: the state of that day with every
    position valued.

    Attributes:
        positions: Valued open positions by ticker; the other fields come from PortfolioState.
    """

    positions: dict[str, ValuedPortfolioPosition]

    @property
    def stocks_usd(self) -> Decimal:
        """Market value of all open positions."""
        return sum((position.market_value_usd for position in self.positions.values()), ZERO)

    @property
    def total_value_usd(self) -> Decimal:
        """Cash plus the market value of all open positions."""
        return self.cash_usd + self.stocks_usd

    @property
    def unrealized_pnl_usd(self) -> Decimal:
        """Sum of the unrealized P&L of all open positions."""
        return sum((position.unrealized_pnl_usd for position in self.positions.values()), ZERO)

    @property
    def has_positive_value(self) -> bool:
        """Weights are only meaningful when the total value is positive."""
        return self.total_value_usd > ZERO

    @property
    def cash_pct(self) -> Decimal | None:
        """Cash as a percentage of the total value, or None without a positive total."""
        return self.cash_usd * HUNDRED / self.total_value_usd if self.has_positive_value else None

    @property
    def stocks_pct(self) -> Decimal | None:
        """Open positions as a percentage of the total value, or None without a positive total."""
        return self.stocks_usd * HUNDRED / self.total_value_usd if self.has_positive_value else None

    def calculate_weights(self) -> dict[str, Decimal]:
        """Return the weight of every open position in percent; empty without a positive total."""
        return {
            ticker: position.weight_pct
            for ticker, position in self.positions.items() if position.weight_pct is not None
        }

    def find_stale_positions(self, max_age_days: int) -> list[ValuedPortfolioPosition]:
        """Return positions, sorted by ticker, whose closing price is older than `max_age_days`."""
        return [
            position for _, position in sorted(self.positions.items())
            if position.calculate_price_age_days(self.as_of) > max_age_days
        ]


@dataclass(frozen=True)
class ValuationPoint:
    """
    One point of the value history.

    Attributes:
        date: Day of the point.
        valuation: The valuation, or None when an open position had no closing price.
    """

    date: date
    valuation: ValuedPortfolioState | None


class Valuator:
    """
    Values portfolio states with the prices of one PriceBook.

    Attributes:
        prices: Closing prices used for every valuation.
    """

    def __init__(self, prices: PriceBook):
        self.prices = prices

    def value(self, state: PortfolioState) -> ValuedPortfolioState:
        """
        Value the state with the latest closing price on or before its day.

        Raises:
            MissingPriceError: An open position has no such price.
        """
        latest: dict[str, ClosingPrice] = {}
        missing = []
        for ticker in state.positions:
            price = self.prices.find_latest(ticker, state.as_of)
            if price is None:
                missing.append(ticker)
            else:
                latest[ticker] = price
        if missing:
            raise MissingPriceError(
                f"Missing closing prices on or before {state.as_of}: {', '.join(sorted(missing))}"
            )

        total = state.cash_usd + sum(
            (position.quantity * latest[ticker].close_usd for ticker, position in state.positions.items()), ZERO
        )
        positions = {
            ticker: ValuedPortfolioPosition(
                ticker=ticker,
                quantity=position.quantity,
                cost_basis_usd=position.cost_basis_usd,
                price=latest[ticker],
                weight_pct=position.quantity * latest[ticker].close_usd * HUNDRED / total if total > ZERO else None,
            )
            for ticker, position in state.positions.items()
        }
        return ValuedPortfolioState(
            as_of=state.as_of, cash_usd=state.cash_usd, positions=positions, realized_pnl_usd=state.realized_pnl_usd,
        )

    def _try_value(self, state: PortfolioState) -> ValuedPortfolioState | None:
        """Return the valuation, or None when an open position has no closing price."""
        try:
            return self.value(state)
        except MissingPriceError:
            return None

    def get_history(
        self, ledger: PortfolioLedger, as_of: date, *, extra_dates: Iterable[date] = ()
    ) -> list[ValuationPoint]:
        """
        Value the portfolio on every relevant day from the first ledger event through `as_of`.

        Args:
            ledger: The ledger to value.
            as_of: Last day included.
            extra_dates: Additional days to include, e.g. update dates.

        Returns:
            Points for every trade, cash flow, price and extra date, oldest first. A point has no valuation
            when an open position had no closing price. Empty when the ledger starts after `as_of`.
        """
        return list(self.iter_history(ledger, as_of, extra_dates=extra_dates))

    def iter_history(
        self, ledger: PortfolioLedger, as_of: date, *, extra_dates: Iterable[date] = ()
    ) -> Iterator[ValuationPoint]:
        """Yield valuation points in order without retaining every valued position."""
        ledger_dates = ledger.get_event_dates()
        if not ledger_dates or min(ledger_dates) > as_of:
            return
        start = min(ledger_dates)
        candidates = ledger_dates | self.prices.get_dates() | set(extra_dates) | {as_of}
        days = (day for day in candidates if start <= day <= as_of)
        for state in ledger.iter_states_at(days):
            yield ValuationPoint(state.as_of, self._try_value(state))
