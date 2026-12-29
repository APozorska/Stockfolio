from collections.abc import Iterable, Iterator
from dataclasses import dataclass
from decimal import ROUND_DOWN, ROUND_HALF_UP, Decimal
from enum import StrEnum

from stockfolio.analysis.allocation import AllocationComparison
from stockfolio.portfolio.records import ZERO
from stockfolio.portfolio.valuation import HUNDRED, ValuedPortfolioState
from stockfolio.prices.price_book import ClosingPrice, PriceBook

WHOLE_SHARE = Decimal("1")


class ShareAction(StrEnum):
    """Suggested action for one ticker; the value is the key used by the report."""

    BUY = "buy"
    SELL = "sell"
    HOLD = "hold"
    REVIEW = "review"
    NOT_CALCULATED = "not_calculated"


@dataclass(frozen=True)
class ShareAdjustment:
    """
    Estimated trade for one ticker.

    Attributes:
        ticker: Stock symbol.
        action: Buy, sell or hold; review without a target or holding; not calculated without a price.
        current_shares: Shares held now.
        current_value_usd: Market value of the shares held now.
        target_value_usd: Target weight × portfolio value; None for review.
        target_shares: Target value ÷ closing price, rounded to whole shares; None for review or without a price.
        change_shares: Whole-share adjustment; sales cannot exceed the whole shares held.
        price: Closing price used for the estimate.
    """

    ticker: str
    action: ShareAction
    current_shares: Decimal
    current_value_usd: Decimal
    target_value_usd: Decimal | None = None
    target_shares: Decimal | None = None
    change_shares: Decimal | None = None
    price: ClosingPrice | None = None


class RebalancePlan:
    """
    Whole-share trades that would move personal weights to the tracked weights.

    Target value = tracked weight × personal portfolio value, rounded to whole shares. Positions held only
    personally have a zero target; only whole shares can be estimated for sale. Weights of tickers listed with
    option legs are treated as share allocations. Fees and trading limits are ignored.
    """

    def __init__(self, adjustments: Iterable[ShareAdjustment]):
        self._adjustments = tuple(adjustments)

    @classmethod
    def build(
        cls, comparison: AllocationComparison, valuation: ValuedPortfolioState, prices: PriceBook
    ) -> "RebalancePlan":
        """
        Estimate a trade for every row of the comparison.

        Args:
            comparison: Personal weights against the update.
            valuation: Portfolio value and current shares.
            prices: Closing prices, also for tickers you do not hold yet.
        """
        total = valuation.total_value_usd
        adjustments = []
        for row in comparison.rows:
            held = valuation.positions.get(row.ticker)
            current_shares = held.quantity if held else ZERO
            current_value = held.market_value_usd if held else ZERO
            if row.tracked_pct is None and held is None:
                adjustments.append(ShareAdjustment(row.ticker, ShareAction.REVIEW, current_shares, current_value))
                continue

            target_weight = row.tracked_pct if row.tracked_pct is not None else ZERO
            target_value = total * target_weight / HUNDRED
            price = prices.find_latest(row.ticker, valuation.as_of)
            if price is None:
                adjustments.append(ShareAdjustment(
                    row.ticker, ShareAction.NOT_CALCULATED, current_shares, current_value, target_value,
                ))
                continue

            target_shares = (target_value / price.close_usd).quantize(WHOLE_SHARE, rounding=ROUND_HALF_UP)
            change = (target_shares - current_shares).quantize(WHOLE_SHARE, rounding=ROUND_HALF_UP)
            change = max(change, -current_shares.to_integral_value(rounding=ROUND_DOWN))
            action = ShareAction.BUY if change > 0 else ShareAction.SELL if change < 0 else ShareAction.HOLD
            adjustments.append(ShareAdjustment(
                row.ticker, action, current_shares, current_value, target_value, target_shares, change, price,
            ))
        return cls(adjustments)

    def __iter__(self) -> Iterator[ShareAdjustment]:
        return iter(self._adjustments)
