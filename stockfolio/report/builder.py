from bisect import bisect_right
from dataclasses import dataclass
from datetime import date, datetime
from decimal import Decimal
import sqlite3

from stockfolio.analysis.allocation import STALE_DAYS, AllocationComparison, AllocationStatus
from stockfolio.analysis.rebalance import RebalancePlan
from stockfolio.import_status import ImportStatusStore
from stockfolio.portfolio.ledger import PortfolioLedger
from stockfolio.portfolio.records import PortfolioPosition, PortfolioState
from stockfolio.portfolio.sqlite_store import PortfolioSqliteStore
from stockfolio.portfolio.valuation import MissingPriceError, Valuator, ValuedPortfolioPosition, ValuedPortfolioState
from stockfolio.updates.records import TrackedSnapshot
from stockfolio.updates.parser import UpdateParser
from stockfolio.updates.store import RawUpdateStore
from stockfolio.prices.csv_store import PriceCsvStore
from stockfolio.prices.price_book import PriceBook
from stockfolio.workspace import Workspace


@dataclass(frozen=True)
class ReportData:
    """
    Everything needed to write the report and its exports.

    Attributes:
        payload: JSON-ready data embedded in the HTML file.
        snapshots: All parsed updates, also those after `as_of`, for the Excel export.
        warnings: Unrecognized update lines, as "date: line".
    """

    payload: dict
    snapshots: tuple[TrackedSnapshot, ...]
    warnings: tuple[str, ...]


class _PersonalHistory:
    """
    Personal portfolio figures for every date shown in the report.

    Attributes:
        ledger: Trades and cash flows.
        prices: Closing prices.
    """

    def __init__(self, ledger: PortfolioLedger, prices: PriceBook):
        self.ledger = ledger
        self.prices = prices
        self._valuator = Valuator(prices)
        self._sec_fee_dates: list[date] = []
        self._sec_fee_totals: list[Decimal] = []
        total = Decimal("0")
        for event in ledger.get_cash_events_through(date.max):
            if event.type == "SEC_FEE":
                total += event.amount_usd
                self._sec_fee_dates.append(event.date)
                self._sec_fee_totals.append(total)

    def get_figures(self, state: PortfolioState) -> tuple[dict, ValuedPortfolioState | None]:
        """
        Return the figures of one day.

        Returns:
            The JSON-ready figures and the valuation. Without a closing price for an open position, the
            valuation is None, value fields are None and the figures contain a warning.
        """
        day = state.as_of
        fee_index = bisect_right(self._sec_fee_dates, day)
        figures = {
            "available": False,
            "warning": "",
            "position_count": len(state.positions),
            "cash_usd": self._to_number(state.cash_usd),
            "realized_pnl": self._to_number(state.realized_pnl_usd),
            "sec_fees": self._to_number(-self._sec_fee_totals[fee_index - 1] if fee_index else Decimal("0")),
            "total_value": None, "stocks_usd": None, "unrealized_pnl": None,
            "stocks_pct": None, "cash_pct": None, "weights": {},
        }
        try:
            valuation = self._valuator.value(state)
        except MissingPriceError as exc:
            figures.update(
                warning=f"Valuation unavailable: {exc}.", positions=self._build_position_rows(state.positions),
            )
            return figures, None

        figures.update(
            total_value=self._to_number(valuation.total_value_usd),
            stocks_usd=self._to_number(valuation.stocks_usd),
            unrealized_pnl=self._to_number(valuation.unrealized_pnl_usd),
            positions=self._build_position_rows(valuation.positions),
            warning=self._get_warnings(state, valuation, day),
        )
        if valuation.has_positive_value:
            figures.update(
                available=True,
                cash_pct=self._to_number(valuation.cash_pct),
                stocks_pct=self._to_number(valuation.stocks_pct),
                weights={ticker: float(weight) for ticker, weight in valuation.calculate_weights().items()},
            )
        return figures, valuation

    def get_series(self, until: date, dates: list[date]) -> dict:
        """Return the ledger, value history and purchased prices up to `until`."""
        return {
            "ledger": self.get_ledger(until),
            "value_history": self.get_value_history(until, dates),
            "prices": self.get_purchased_prices(until),
        }

    def compare_with(self, snapshot: TrackedSnapshot, valuation: ValuedPortfolioState) -> dict:
        """Return the allocation comparison and the share plan of one point."""
        comparison = AllocationComparison.compare(snapshot, valuation)
        plan = RebalancePlan.build(comparison, valuation, self.prices)
        return {
            "update_date": snapshot.date.isoformat(),
            "update_age_days": comparison.snapshot_age_days,
            "stale": comparison.is_stale,
            "rows": {
                row.ticker: {"mine": self._to_number(row.personal_pct), "tracked": self._to_number(row.tracked_pct),
                             "difference": self._to_number(row.difference_pp), "status": row.status}
                for row in comparison.rows
            },
            "only_mine": [row.ticker for row in comparison.rows if row.status == AllocationStatus.ONLY_MINE],
            "share_plan": [
                {"ticker": item.ticker, "action": item.action,
                 "current_shares": self._to_text(item.current_shares),
                 "target_shares": self._to_text(item.target_shares),
                 "change_shares": self._to_text(item.change_shares),
                 "resulting_shares": self._to_text(item.current_shares + item.change_shares)
                 if item.change_shares is not None else None,
                 "current_value": self._to_number(item.current_value_usd),
                 "target_value": self._to_number(item.target_value_usd),
                 "price": self._to_text(item.price.close_usd) if item.price else None,
                 "price_date": item.price.date.isoformat() if item.price else None}
                for item in plan
            ],
        }

    def get_ledger(self, until: date) -> dict:
        """
        Return all trades and cash flows up to and including `until`; the report filters them by date.

        A sale also has FIFO realized P&L; a purchase has None.
        """
        realized = self.ledger.get_realized_pnl_by_sale(until)
        return {
            "trades": [
                {"id": trade.execution_id, "date": trade.trade_date.isoformat(),
                 "time": trade.executed_at.replace(tzinfo=None).isoformat(sep=" ", timespec="minutes"),
                 "ticker": trade.ticker, "side": trade.side, "quantity": self._to_text(trade.quantity),
                 "price": self._to_text(trade.price_usd), "fee": self._to_number(trade.fee_usd),
                 "amount": self._to_number(trade.amount_usd),
                 "realized_pnl": self._to_number(realized.get(trade.execution_id))}
                for trade in self.ledger.get_trades_through(until)
            ],
            "cash_flows": [
                {"id": flow.event_id, "date": flow.date.isoformat(), "type": flow.type,
                 "amount": self._to_number(flow.amount_usd.copy_abs())}
                for flow in self.ledger.get_cash_flows_through(until)
            ],
            "cash_events": [
                {"id": event.event_id, "date": event.date.isoformat(), "type": event.type,
                 "amount": self._to_number(event.amount_usd)}
                for event in self.ledger.get_cash_events_through(until)
            ],
        }

    def get_value_history(self, until: date, dates: list[date]) -> list[dict]:
        """Return value chart points up to `until`, including every date in `dates`; gaps are marked missing."""
        return [
            {"date": point.date.isoformat(), "missing": True} if point.valuation is None else {
                "date": point.date.isoformat(),
                "total": self._to_number(point.valuation.total_value_usd),
                "stocks": self._to_number(point.valuation.stocks_usd),
                "cash": self._to_number(point.valuation.cash_usd),
            }
            for point in self._valuator.iter_history(self.ledger, until, extra_dates=dates)
        ]

    def get_purchased_prices(self, until: date) -> list[dict]:
        """Return closing prices up to `until` of every ticker bought so far, for the price chart."""
        tickers = sorted({trade.ticker for trade in self.ledger.get_trades_through(until) if trade.is_buy})
        return [
            {"ticker": price.ticker, "date": price.date.isoformat(), "price": self._to_text(price.close_usd)}
            for ticker in tickers for price in self.prices.get_history(ticker, until=until)
        ]

    @staticmethod
    def _get_warnings(state: PortfolioState, valuation: ValuedPortfolioState, day: date) -> str:
        warnings = []
        if not valuation.has_positive_value and (state.positions or state.cash_usd):
            warnings.append("Weights unavailable: portfolio value is zero or negative.")
        if stale := valuation.find_stale_positions(STALE_DAYS):
            listed = ", ".join(
                f"{position.ticker} ({position.price.date}, {position.calculate_price_age_days(day)} days old)"
                for position in stale
            )
            warnings.append(f"Closing prices older than {STALE_DAYS} days: {listed}. Weights may be out of date.")
        return " ".join(warnings)

    def _build_position_rows(self, positions: dict[str, PortfolioPosition]) -> list[dict]:
        """Return one row per position, sorted by ticker; price fields are None for positions without a valuation."""
        rows = []
        for ticker, position in sorted(positions.items()):
            valued = position if isinstance(position, ValuedPortfolioPosition) else None
            rows.append({
                "ticker": ticker, "shares": self._to_text(position.quantity),
                "cost_basis": self._to_number(position.cost_basis_usd),
                "average_cost": self._to_number(position.average_cost_usd),
                "close": self._to_text(valued.price.close_usd) if valued else None,
                "price_date": valued.price.date.isoformat() if valued else None,
                "value": self._to_number(valued.market_value_usd) if valued else None,
                "weight": self._to_number(valued.weight_pct) if valued else None,
                "pnl": self._to_number(valued.unrealized_pnl_usd) if valued else None,
            })
        return rows

    @staticmethod
    def _to_number(value: Decimal | None) -> float | None:
        """Convert an amount for JSON; the report only displays it."""
        return None if value is None else float(value)

    @staticmethod
    def _to_text(value: Decimal | None) -> str | None:
        """Keep a quantity or price exactly as text, e.g. "0.5" shares."""
        return None if value is None else f"{value:f}"


class ReportBuilder:
    """
    Builds the report payload from whatever the workspace contains.

    Every tracked update up to `as_of` is a point on the timeline. With a personal portfolio, `as_of` is added
    as a "today" point compared with the latest update, unless an update was published that day.

    Attributes:
        workspace: Folder with updates and portfolio files.
        as_of: Last day shown.
        generated_at: Time printed in the report header.
    """

    def __init__(self, workspace: Workspace, as_of: date, *, generated_at: datetime | None = None):
        self.workspace = workspace
        self.as_of = as_of
        self.generated_at = generated_at or datetime.now()

    def build(self) -> ReportData:
        """
        Collect the data of every point on the timeline.

        Raises:
            ValueError: The workspace has neither updates nor a portfolio, invalid input files,
                or no update up to `as_of` without a portfolio.
        """
        snapshots, warnings = self._load_updates()
        personal = self._load_personal()
        timeline = self._build_timeline(snapshots, personal is not None)

        end = timeline[-1][0]
        personal_states = (
            {state.as_of: state for state in personal.ledger.iter_states_at(day for day, _, _ in timeline)}
            if personal is not None else {}
        )
        payload = {
            "title": self.workspace.name,
            "generated_at": self.generated_at.strftime("%Y-%m-%d %H:%M"),
            "as_of": self.as_of.isoformat(),
            "stale_days": STALE_DAYS,
            "has_updates": any(not is_today for _, _, is_today in timeline),
            "has_portfolio": personal is not None,
            "source_freshness": self._source_freshness(snapshots, personal),
            "points": [self._build_point(day, snapshot, is_today, personal, personal_states.get(day))
                       for day, snapshot, is_today in timeline],
            "ledger": None, "value_history": None, "prices": None,
            "warnings": list(warnings),
        }
        if personal is not None:
            payload.update(personal.get_series(end, [day for day, _, _ in timeline]))
        return ReportData(payload, tuple(snapshots), tuple(warnings))

    def _source_freshness(
        self, snapshots: list[TrackedSnapshot], personal: _PersonalHistory | None,
    ) -> dict:
        """Return the latest available data dates and completed import times for each source."""
        imports = ImportStatusStore(self.workspace.import_status_file).load()
        broker_date = (
            PortfolioSqliteStore(self.workspace.portfolio_database).get_latest_event_date()
            if self.workspace.has_portfolio() else None
        )
        price_dates = personal.prices.get_dates() if personal is not None else set()
        update_date = max((snapshot.date for snapshot in snapshots), default=None)
        return {
            "broker": {
                "data_through": broker_date.isoformat() if broker_date else None,
                "last_import_at": imports["broker"].isoformat() if "broker" in imports else None,
            },
            "prices": {
                "data_through": max(price_dates).isoformat() if price_dates else None,
                "last_import_at": imports["prices"].isoformat() if "prices" in imports else None,
            },
            "updates": {
                "data_through": update_date.isoformat() if update_date else None,
                "last_import_at": imports["updates"].isoformat() if "updates" in imports else None,
            },
        }

    def _build_timeline(
        self, snapshots: list[TrackedSnapshot], has_personal: bool,
    ) -> list[tuple[date, TrackedSnapshot | None, bool]]:
        """Return the report points as (day, latest update, is_today), in date order.

        Every update up to `as_of` is a point. With a portfolio, `as_of` is appended as the
        "today" point, paired with the latest visible update, unless an update is dated `as_of`.

        Raises:
            ValueError: There are neither updates nor a portfolio, or no point up to `as_of`.
        """
        if not snapshots and not has_personal:
            raise ValueError(
                f"Nothing to report in {self.workspace.root}: import-updates or import-broker"
            )
        visible = [snapshot for snapshot in snapshots if snapshot.date <= self.as_of]
        timeline: list[tuple[date, TrackedSnapshot | None, bool]] = [(s.date, s, False) for s in visible]
        if has_personal and (not visible or self.as_of > visible[-1].date):
            timeline.append((self.as_of, visible[-1] if visible else None, True))
        if not timeline:
            raise ValueError(f"No tracked update on or before {self.as_of}")
        return timeline

    def _load_updates(self) -> tuple[list[TrackedSnapshot], list[str]]:
        if not self.workspace.has_updates():
            return [], []
        snapshots, warnings = [], []
        for snapshot, unparsed in UpdateParser().build_snapshots(RawUpdateStore(self.workspace.updates_file).load()):
            snapshots.append(snapshot)
            warnings.extend(f"{snapshot.date}: {line}" for line in unparsed)
        return snapshots, warnings

    def _load_personal(self) -> _PersonalHistory | None:
        workspace = self.workspace
        if not workspace.has_portfolio():
            return None
        try:
            ledger = PortfolioSqliteStore(workspace.portfolio_database).load(until=self.as_of)
        except sqlite3.Error as exc:
            raise ValueError(f"Cannot read portfolio database {workspace.portfolio_database}: {exc}") from exc
        return _PersonalHistory(ledger, PriceBook.from_store(PriceCsvStore(workspace.prices_file)))

    def _build_point(
        self, day: date, snapshot: TrackedSnapshot | None, is_today: bool, personal: _PersonalHistory | None,
        state: PortfolioState | None,
    ) -> dict:
        point = {
            "date": day.isoformat(), "is_today": is_today,
            "tracked": snapshot.to_dict() if snapshot else None, "personal": None, "comparison": None,
        }
        if personal is None:
            return point
        if state is None:
            raise ValueError(f"Missing personal portfolio state for {day}")
        point["personal"], valuation = personal.get_figures(state)
        if snapshot is not None and valuation is not None and valuation.has_positive_value:
            point["comparison"] = personal.compare_with(snapshot, valuation)
        return point
