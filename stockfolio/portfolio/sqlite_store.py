import hashlib
import sqlite3
from contextlib import closing
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal
from pathlib import Path

from stockfolio.portfolio.broker_pipeline import BrokerExport
from stockfolio.portfolio.ledger import PortfolioLedger
from stockfolio.portfolio.records import CASH_EVENT_TYPES, CASH_FLOW_TYPES, CashMovement, PortfolioPosition, Trade

SCHEMA_VERSION = 1


class PortfolioSqliteStore:
    """Store a single USD portfolio in SQLite without converting decimals to floating point."""

    def __init__(self, path: Path):
        """Set the portfolio database path without creating the database."""
        self.path = Path(path)

    def initialize(self) -> None:
        """Create a new empty database, refusing to replace an existing file."""
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with self.path.open("xb"):
            pass
        try:
            with closing(sqlite3.connect(self.path)) as connection, connection:
                connection.execute("PRAGMA foreign_keys = ON")
                connection.executescript(Path(__file__).with_name("schema.sql").read_text(encoding="utf-8"))
        except (sqlite3.Error, OSError):
            self.path.unlink(missing_ok=True)
            raise

    def _connect(self, *, read_only: bool = False) -> sqlite3.Connection:
        """Open an existing compatible database with foreign keys enabled.

        The caller must close the returned connection. Missing databases and unsupported
        schema versions raise ValueError.
        """
        if not self.path.is_file():
            raise ValueError(f"Portfolio database not found: {self.path}")
        mode = "ro" if read_only else "rw"
        connection = sqlite3.connect(self.path.resolve().as_uri() + f"?mode={mode}", uri=True)
        try:
            connection.execute("PRAGMA foreign_keys = ON")
            version = connection.execute("PRAGMA user_version").fetchone()[0]
        except sqlite3.Error:
            connection.close()
            raise
        if version != SCHEMA_VERSION:
            connection.close()
            raise ValueError(f"Unsupported portfolio database version {version}: {self.path}; "
                             "schema migration is not available")
        return connection

    def load(self, until: date | None = None) -> PortfolioLedger:
        """Load events through the inclusive local day, or the entire ledger.

        Trades use their recorded offset's calendar day, but are ordered by actual
        UTC time. Equal timestamps and equal cash dates retain insertion order.
        """
        with closing(self._connect(read_only=True)) as connection:
            return self._load(connection, until)

    def backup_to(self, path: Path) -> None:
        """Copy the existing database into the SQLite file at `path` without modifying the source.

        Raises:
            ValueError: The database is missing or has an unsupported schema version.
        """
        with closing(self._connect(read_only=True)) as source, closing(sqlite3.connect(path)) as destination:
            source.backup(destination)

    @staticmethod
    def _load(connection: sqlite3.Connection, until: date | None = None) -> PortfolioLedger:
        """Load ordered ledger events through the inclusive date, or all events."""
        parameters = (until.isoformat(),) if until is not None else ()
        trade_filter = " WHERE trade_date <= ?" if until is not None else ""
        cash_filter = " WHERE date <= ?" if until is not None else ""
        trades = [
            PortfolioSqliteStore._trade_record(*row)
            for row in connection.execute(
                "SELECT id, executed_at, ticker, side, quantity, price, fee FROM trades"
                + trade_filter + " ORDER BY executed_at_utc, sequence", parameters,
            )
        ]
        movements = [
            PortfolioSqliteStore._cash_record(*row)
            for row in connection.execute(
                "SELECT id, date, type, amount FROM cash_movements"
                + cash_filter + " ORDER BY date, sequence", parameters,
            )
        ]
        return PortfolioLedger(trades, movements)

    @staticmethod
    def _trade_record(id_: str, at: str, ticker: str, side: str, quantity: str, price: str, fee: str) -> Trade:
        """Convert stored trade fields into a Decimal-based trade."""
        return Trade(id_, datetime.fromisoformat(at), ticker, side, Decimal(quantity), Decimal(price), Decimal(fee))

    @staticmethod
    def _cash_record(id_: str, day: str, type_: str, amount: str) -> CashMovement:
        """Convert stored cash fields into a Decimal-based movement."""
        return CashMovement(id_, date.fromisoformat(day), type_, Decimal(amount))

    @staticmethod
    def _utc_timestamp(at: datetime) -> int:
        """Return exact UTC microseconds from ordinal day zero, without float or date overflow."""
        local = timedelta(days=at.toordinal(), hours=at.hour, minutes=at.minute,
                          seconds=at.second, microseconds=at.microsecond)
        utc = local - at.utcoffset()
        return (utc.days * 86400 + utc.seconds) * 1000000 + utc.microseconds

    @staticmethod
    def _operation(connection: sqlite3.Connection, id_: str) -> Trade | CashMovement | None:
        """Return the stored operation for an ID, or None when no detail exists."""
        row = connection.execute(
            "SELECT id, executed_at, ticker, side, quantity, price, fee FROM trades WHERE id = ?", (id_,),
        ).fetchone()
        if row is not None:
            return PortfolioSqliteStore._trade_record(*row)
        row = connection.execute(
            "SELECT id, date, type, amount FROM cash_movements WHERE id = ?", (id_,),
        ).fetchone()
        return PortfolioSqliteStore._cash_record(*row) if row is not None else None

    def add(self, trades: list[Trade], cash_movements: list[CashMovement]) -> None:
        """Append validated events atomically; reject duplicate IDs and invalid history."""
        self._validate(trades, cash_movements)
        try:
            with closing(self._connect()) as connection, connection:
                self._insert(connection, trades, cash_movements)
                self._validate_replay(connection)
        except sqlite3.IntegrityError as exc:
            raise ValueError(f"Duplicate portfolio event ID in {self.path}: {exc}") from exc

    @staticmethod
    def _validate(trades: list[Trade], cash_movements: list[CashMovement]) -> None:
        """Reject invalid trade fields and cash movement types, amounts or signs."""
        for trade in trades:
            if (not trade.execution_id or not trade.ticker or trade.side not in {"BUY", "SELL"}
                    or trade.executed_at.utcoffset() is None
                    or any(not v.is_finite() for v in (trade.quantity, trade.price_usd, trade.fee_usd))
                    or trade.quantity <= 0 or trade.price_usd <= 0 or trade.fee_usd < 0):
                raise ValueError(f"Invalid trade: {trade.execution_id}")
        for movement in cash_movements:
            if (not movement.event_id or movement.type not in CASH_FLOW_TYPES | CASH_EVENT_TYPES
                    or not movement.amount_usd.is_finite() or movement.amount_usd == 0
                    or (movement.type in {"DEPOSIT", "DIVIDEND", "INTEREST"} and movement.amount_usd < 0)
                    or (movement.type in {"WITHDRAWAL", "TAX", "FEE", "SEC_FEE"} and movement.amount_usd > 0)):
                raise ValueError(f"Invalid cash movement: {movement.event_id}")

    @staticmethod
    def _insert(connection: sqlite3.Connection, trades: list[Trade], cash_movements: list[CashMovement]) -> None:
        """Insert validated events into the current transaction without committing it."""
        ids = [t.execution_id for t in trades] + [item.event_id for item in cash_movements]
        imported_at = datetime.now(timezone.utc).isoformat(timespec="seconds")
        connection.executemany(
            "INSERT INTO ledger_operations (id, imported_at) VALUES (?, ?)", [(id_, imported_at) for id_ in ids],
        )
        connection.executemany(
            "INSERT INTO trades "
            "(id, executed_at, trade_date, executed_at_utc, ticker, side, quantity, price, fee) "
            "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
            [(t.execution_id, t.executed_at.isoformat(), t.trade_date.isoformat(),
              PortfolioSqliteStore._utc_timestamp(t.executed_at), t.ticker, t.side, str(t.quantity),
              str(t.price_usd), str(t.fee_usd)) for t in trades],
        )
        connection.executemany(
            "INSERT INTO cash_movements (id, date, type, amount) VALUES (?, ?, ?, ?)",
            [(item.event_id, item.date.isoformat(), item.type, str(item.amount_usd))
             for item in cash_movements],
        )

    @staticmethod
    def _validate_replay(
        connection: sqlite3.Connection, snapshot_at: datetime | None = None,
    ) -> dict[str, PortfolioPosition] | None:
        """Validate all history and, optionally, the exact snapshot cutoff."""
        combined = PortfolioSqliteStore._load(connection)
        combined.get_state_at(date.max)
        if snapshot_at is None:
            return None
        trades = [t for t in combined.get_trades_through(snapshot_at.date()) if t.executed_at <= snapshot_at]
        return PortfolioLedger(trades, []).get_state_at(snapshot_at.date()).positions

    def merge_broker(self, batch: BrokerExport, *, dry_run: bool = False) -> tuple[int, int]:
        """Merge an export atomically and check its snapshot; dry runs always roll back."""
        trades, movements = list(batch.trades), list(batch.cash_movements)
        self._validate(trades, movements)
        account_hash = hashlib.sha256(batch.account.encode("utf-8")).hexdigest()
        with closing(self._connect()) as connection:
            try:
                connection.execute("BEGIN IMMEDIATE")
                merge = _BrokerMerge(connection, batch, trades, movements, account_hash)
                merge.check_account()
                merge.partition()
                merge.check_order()
                merge.insert()
                merge.reconcile()
                if dry_run:
                    connection.rollback()
                else:
                    connection.commit()
                return len(merge.new_trades) + len(merge.new_movements), merge.duplicates
            except (ValueError, sqlite3.Error):
                connection.rollback()
                raise


class _BrokerMerge:
    """Run the steps of one broker merge inside the caller's open transaction.

    The steps must run in order: check_account, partition, check_order, insert, reconcile.
    They raise ValueError or sqlite3.Error on failure and never commit, roll back or catch errors;
    the caller owns the transaction.

    Attributes:
        new_trades: Batch trades whose IDs are not stored yet, in batch order.
        new_movements: Batch cash movements whose IDs are not stored yet, in batch order.
        duplicates: Number of batch operations identical to stored ones.
    """

    def __init__(self, connection: sqlite3.Connection, batch: BrokerExport,
                 trades: list[Trade], movements: list[CashMovement], account_hash: str):
        """Bind the open connection to the export, its validated operations and account hash."""
        self._connection = connection
        self._batch = batch
        self._trades = trades
        self._movements = movements
        self._account_hash = account_hash
        self.new_trades: list[Trade] = []
        self.new_movements: list[CashMovement] = []
        self.duplicates = 0

    def check_account(self) -> None:
        """Reject a different or missing account provenance, or record it for an empty portfolio."""
        connection = self._connection
        accounts = connection.execute("SELECT account_hash FROM import_account").fetchall()
        if accounts:
            if len(accounts) != 1 or accounts[0][0] != self._account_hash:
                raise ValueError("Broker account differs from the account stored in this portfolio")
        elif connection.execute(
            "SELECT 1 FROM trades UNION ALL SELECT 1 FROM cash_movements LIMIT 1"
        ).fetchone():
            raise ValueError("Cannot merge broker export into a portfolio without broker provenance")
        else:
            connection.execute(
                "INSERT INTO import_account (id, account_hash) VALUES (1, ?)", (self._account_hash,),
            )

    def partition(self) -> None:
        """Split operations into new ones and identical duplicates; reject conflicting IDs.

        A stored ID without a detail row, different fields, or a trade recorded with a
        different UTC offset counts as a conflict.
        """
        for items, target in ((self._trades, self.new_trades), (self._movements, self.new_movements)):
            for item in items:
                key = item.execution_id if isinstance(item, Trade) else item.event_id
                if self._connection.execute("SELECT 1 FROM ledger_operations WHERE id = ?", (key,)).fetchone():
                    existing = PortfolioSqliteStore._operation(self._connection, key)
                    if (existing != item
                            or (isinstance(existing, Trade) and isinstance(item, Trade)
                                and existing.executed_at.isoformat() != item.executed_at.isoformat())):
                        raise ValueError(f"Conflicting broker operation ID: {key}")
                    self.duplicates += 1
                else:
                    target.append(item)

    def check_order(self) -> None:
        """Reject new trades sharing a UTC timestamp and ticker with a stored trade."""
        if any(self._connection.execute(
            "SELECT 1 FROM trades WHERE executed_at_utc = ? AND ticker = ? LIMIT 1",
            (PortfolioSqliteStore._utc_timestamp(trade.executed_at), trade.ticker),
        ).fetchone() for trade in self.new_trades):
            raise ValueError("Cannot determine the order of new and existing trades at the same timestamp")

    def insert(self) -> None:
        """Insert the new operations without committing."""
        PortfolioSqliteStore._insert(self._connection, self.new_trades, self.new_movements)

    def reconcile(self) -> None:
        """Replay all history and require the snapshot's open quantities by ticker."""
        positions = PortfolioSqliteStore._validate_replay(self._connection, self._batch.snapshot_at)
        actual = {ticker: position.quantity for ticker, position in positions.items()}
        if actual != self._batch.open_quantities_by_ticker:
            raise ValueError("Open positions do not match the ledger at the snapshot time")
