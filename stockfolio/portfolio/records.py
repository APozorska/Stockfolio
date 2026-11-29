from dataclasses import dataclass
from datetime import date, datetime
from decimal import Decimal

ZERO = Decimal("0")
BUY, SELL = "BUY", "SELL"
DEPOSIT, WITHDRAWAL = "DEPOSIT", "WITHDRAWAL"


@dataclass(frozen=True)
class Trade:
    """
    One execution from transactions.csv: a purchase or a sale of shares.

    Attributes:
        execution_id: Unique ID of the execution in the CSV.
        executed_at: Execution time with the UTC offset recorded in the CSV.
        ticker: Stock symbol in upper case.
        side: "BUY" or "SELL".
        quantity: Number of shares, always positive.
        price_usd: Execution price per share, without the fee.
        fee_usd: Broker fee, zero or positive.
    """

    execution_id: str
    executed_at: datetime
    ticker: str
    side: str
    quantity: Decimal
    price_usd: Decimal
    fee_usd: Decimal

    @property
    def is_buy(self) -> bool:
        return self.side == BUY

    @property
    def trade_date(self) -> date:
        """The day in the UTC offset recorded in the CSV."""
        return self.executed_at.date()

    @property
    def gross_usd(self) -> Decimal:
        """Quantity × price, without the fee."""
        return self.quantity * self.price_usd

    @property
    def amount_usd(self) -> Decimal:
        """Cash paid for a purchase including the fee, or received from a sale after the fee."""
        return self.gross_usd + self.fee_usd if self.is_buy else self.gross_usd - self.fee_usd


@dataclass(frozen=True)
class CashFlow:
    """
    One deposit or withdrawal from cash_flows.csv.

    Attributes:
        event_id: Unique ID of the event in the CSV.
        date: Day of the deposit or withdrawal.
        type: "DEPOSIT" or "WITHDRAWAL".
        amount_usd: Amount, always positive; `type` gives the direction.
    """

    event_id: str
    date: date
    type: str
    amount_usd: Decimal

    @property
    def signed_amount_usd(self) -> Decimal:
        """Positive for a deposit, negative for a withdrawal."""
        return self.amount_usd if self.type == DEPOSIT else -self.amount_usd


@dataclass(frozen=True)
class PortfolioPosition:
    """
    Shares of one ticker held at a point in time.

    Attributes:
        quantity: Number of shares held, always positive.
        cost_basis_usd: Total cost of the shares still held: purchase prices plus purchase fees, reduced
            proportionally on every sale (average cost method).
    """

    quantity: Decimal
    cost_basis_usd: Decimal

    @property
    def average_cost_usd(self) -> Decimal:
        """Cost of one share, including purchase fees."""
        return self.cost_basis_usd / self.quantity


@dataclass(frozen=True)
class PortfolioState:
    """
    Holdings at the end of the `as_of` day, after every trade and cash flow up to and including that day.

    Market values are not known here; see valuation.ValuedPortfolioState.

    Attributes:
        as_of: Day the state was calculated for.
        cash_usd: Cash balance; negative when purchases exceeded deposits.
        positions: Open positions by ticker; closed positions are removed.
        realized_pnl_usd: Total profit or loss from all sales so far.
    """

    as_of: date
    cash_usd: Decimal
    positions: dict[str, PortfolioPosition]
    realized_pnl_usd: Decimal
