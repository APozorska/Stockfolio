from datetime import date, datetime, timezone
from decimal import Decimal
import sqlite3
from contextlib import closing

import pytest

from stockfolio.portfolio.import_payload import PortfolioImportBatch, PositionSnapshot
from stockfolio.portfolio.records import CashMovement, Trade
from stockfolio.portfolio.sqlite_store import PortfolioSqliteStore


def _merge(store, trades=(), movements=()):
    return store.merge_import(PortfolioImportBatch("synthetic-test-account", tuple(trades), tuple(movements)))


def test_roundtrip_preserves_precision_and_cash_event_dates(tmp_path):
    store = PortfolioSqliteStore(tmp_path / "portfolio.sqlite3")
    store.initialize()
    trade = Trade("t1", datetime(2026, 1, 2, tzinfo=timezone.utc), "ABC", "BUY",
                  Decimal("0.123456789"), Decimal("12.3456789"), Decimal("0.01"))
    flow = CashMovement("f1", date(2026, 1, 1), "DEPOSIT", Decimal("10"))
    event = CashMovement("e1", date(2026, 1, 3), "DIVIDEND", Decimal("0.123456789"))
    tax = CashMovement("e2", date(2026, 1, 4), "TAX", Decimal("-0.02"))
    _merge(store, [trade], [flow, event, tax])

    ledger = store.load()
    assert ledger.get_trades_through(date.max) == [trade]
    assert ledger.get_cash_events_through(date(2026, 1, 3)) == [event]
    assert ledger.get_state_at(date(2026, 1, 2)).cash_usd == Decimal("10") - trade.amount_usd
    assert ledger.get_state_at(date(2026, 1, 4)).cash_usd == (
        Decimal("10") - trade.amount_usd + event.amount_usd + tax.amount_usd
    )
    assert date(2026, 1, 3) in ledger.get_event_dates()


def test_snapshot_compares_instants_across_utc_offsets(tmp_path):
    """A trade before the snapshot instant counts even when its recorded local date is later."""
    store = PortfolioSqliteStore(tmp_path / "portfolio.sqlite3")
    store.initialize()
    snapshot_at = datetime.fromisoformat("2026-01-01T23:30:00-05:00")
    buy = Trade("buy", datetime.fromisoformat("2026-01-02T01:00:00+01:00"), "ABC", "BUY",
                Decimal("1"), Decimal("10"), Decimal("0"))
    deposit = CashMovement("deposit", date(2026, 1, 1), "DEPOSIT", Decimal("10"))
    batch = PortfolioImportBatch("synthetic-test-account", (buy,), (deposit,),
                                 PositionSnapshot(snapshot_at, {"ABC": Decimal("1")}))
    assert store.merge_import(batch) == (2, 0)


def test_backup_copies_database_and_leaves_source_unchanged(tmp_path):
    store = PortfolioSqliteStore(tmp_path / "portfolio.sqlite3")
    store.initialize()
    _merge(store, [], [CashMovement("f1", date(2026, 1, 1), "DEPOSIT", Decimal("10.01"))])
    before = store.path.read_bytes()
    copy = PortfolioSqliteStore(tmp_path / "copy.sqlite3")

    store.backup_to(copy.path)

    assert copy.load().get_state_at(date.max).cash_usd == Decimal("10.01")
    assert store.path.read_bytes() == before
    with pytest.raises(ValueError, match="Portfolio database not found"):
        PortfolioSqliteStore(tmp_path / "missing.sqlite3").backup_to(tmp_path / "other.sqlite3")
    assert not (tmp_path / "other.sqlite3").exists()


def test_failed_batch_rolls_back_all_events(tmp_path):
    store = PortfolioSqliteStore(tmp_path / "portfolio.sqlite3")
    store.initialize()
    flow = CashMovement("f1", date(2026, 1, 1), "DEPOSIT", Decimal("10"))
    _merge(store, [], [flow])
    sale = Trade("sell", datetime(2026, 1, 2, tzinfo=timezone.utc), "ABC", "SELL",
                 Decimal("1"), Decimal("2"), Decimal("0"))
    with pytest.raises(ValueError, match="cannot sell"):
        _merge(store, [sale], [CashMovement("e1", date(2026, 1, 1), "FEE", Decimal("-1"))])
    assert store.load().get_trades_through(date.max) == []
    assert store.load().get_cash_events_through(date.max) == []
    with pytest.raises(ValueError, match="Duplicate"):
        _merge(store, [], [flow, flow])
    assert store.load().get_cash_flows_through(date.max) == [flow]


def test_merge_replays_proposed_history_before_database_inserts(tmp_path, monkeypatch):
    store = PortfolioSqliteStore(tmp_path / "portfolio.sqlite3")
    store.initialize()
    _merge(store, [], [CashMovement("deposit", date(2026, 1, 1), "DEPOSIT", Decimal("10"))])
    statements = []
    connect = store._connect

    def traced_connect(*, read_only=False):
        connection = connect(read_only=read_only)
        connection.set_trace_callback(statements.append)
        return connection

    monkeypatch.setattr(store, "_connect", traced_connect)
    sale = Trade("sale", datetime(2026, 1, 2, tzinfo=timezone.utc), "ABC", "SELL",
                 Decimal("1"), Decimal("2"), Decimal("0"))
    with pytest.raises(ValueError, match="cannot sell"):
        _merge(store, [sale], [])

    assert not any(statement.lstrip().upper().startswith("INSERT") for statement in statements)
    assert store.load().get_cash_flows_through(date.max) == [
        CashMovement("deposit", date(2026, 1, 1), "DEPOSIT", Decimal("10")),
    ]


def test_invalid_cash_sign_and_existing_file_are_rejected(tmp_path):
    store = PortfolioSqliteStore(tmp_path / "portfolio.sqlite3")
    store.initialize()
    with pytest.raises(FileExistsError):
        store.initialize()
    with pytest.raises(ValueError, match="Invalid cash movement"):
        _merge(store, [], [CashMovement("e", date(2026, 1, 1), "TAX", Decimal("1"))])
    assert store.load().get_cash_events_through(date.max) == []


@pytest.mark.parametrize(("kind", "amount"), [
    ("DEPOSIT", "-1"), ("WITHDRAWAL", "1"), ("DIVIDEND", "-1"),
    ("INTEREST", "-1"), ("TAX", "1"), ("FEE", "1"), ("SEC_FEE", "1"),
    ("DEPOSIT", "0"), ("UNKNOWN", "1"),
])
def test_cash_movement_rejects_incorrect_sign_or_type(tmp_path, kind, amount):
    store = PortfolioSqliteStore(tmp_path / "portfolio.sqlite3")
    store.initialize()
    with pytest.raises(ValueError, match="Invalid cash movement"):
        _merge(store, [], [CashMovement("bad", date(2026, 1, 1), kind, Decimal(amount))])


def test_signed_withdrawal_roundtrips_and_reduces_cash(tmp_path):
    store = PortfolioSqliteStore(tmp_path / "portfolio.sqlite3")
    store.initialize()
    withdrawal = CashMovement("out", date(2026, 1, 2), "WITHDRAWAL", Decimal("-12.50"))
    _merge(store, [], [CashMovement("in", date(2026, 1, 1), "DEPOSIT", Decimal("20")), withdrawal])
    assert store.load().get_cash_flows_through(date.max)[1] == withdrawal
    assert store.load().get_state_at(date.max).cash_usd == Decimal("7.50")
    with closing(store._connect(read_only=True)) as connection:
        assert connection.execute("SELECT amount FROM cash_movements WHERE id = 'out'").fetchone() == ("-12.50",)


@pytest.mark.parametrize("version", [0, 2, 3, 4, 5, 6, 7])
def test_unsupported_schema_is_rejected_without_modification(tmp_path, version):
    path = tmp_path / "old.sqlite3"
    with closing(sqlite3.connect(path)) as connection, connection:
        connection.execute(f"PRAGMA user_version = {version}")
    before = path.read_bytes()
    with pytest.raises(ValueError, match=rf"version {version}.*migration is not available"):
        PortfolioSqliteStore(path).load()
    assert path.read_bytes() == before


@pytest.mark.parametrize("until", [None, date(2026, 1, 1), date(2026, 1, 2), date(2026, 1, 3)])
def test_bounded_load_uses_local_dates_and_exact_utc_order(tmp_path, until):
    store = PortfolioSqliteStore(tmp_path / "portfolio.sqlite3")
    store.initialize()
    # UTC chronology differs from ISO-text ordering and the recorded calendar days.
    times = [
        "2026-01-02T00:30:00.000001+02:00",
        "2026-01-01T22:30:00.000001+00:00",  # Same instant: retain input order.
        "2026-01-01T23:30:00.000002-02:00",
        "2026-01-02T02:00:00.000001+00:00",
        "2026-01-01T22:30:00.000000+00:00",  # One microsecond before first two.
    ]
    trades = [
        Trade(f"t{i}", datetime.fromisoformat(at), "ABC", "BUY",
              Decimal("0.123456789123456789"), Decimal("1"), Decimal("0"))
        for i, at in enumerate(times)
    ]
    flows = [
        CashMovement("f2", date(2026, 1, 2), "WITHDRAWAL", Decimal("-0.01")),
        CashMovement("f1", date(2026, 1, 1), "DEPOSIT", Decimal("10")),
        CashMovement("f3", date(2026, 1, 1), "DEPOSIT", Decimal("1")),
    ]
    events = [
        CashMovement("e2", date(2026, 1, 3), "TAX", Decimal("-0.000000000000000001")),
        CashMovement("e1", date(2026, 1, 2), "DIVIDEND", Decimal("0.123456789123456789")),
        CashMovement("e3", date(2026, 1, 2), "FEE", Decimal("-0.01")),
    ]
    _merge(store, trades, flows + events)
    bound = until if until is not None else date.max
    full = store.load()
    limited = store.load(until=until)
    assert limited.get_trades_through(date.max) == [
        t for t in (trades[4], trades[0], trades[1], trades[2], trades[3]) if t.trade_date <= bound
    ]
    assert limited.get_trades_through(date.max) == full.get_trades_through(bound)
    assert limited.get_cash_flows_through(date.max) == full.get_cash_flows_through(bound)
    assert limited.get_cash_events_through(date.max) == full.get_cash_events_through(bound)
    assert limited.get_state_at(bound) == full.get_state_at(bound)
    with closing(store._connect(read_only=True)) as connection:
        assert store._load(connection, until).get_trades_through(date.max) == limited.get_trades_through(date.max)
        assert connection.execute(
            "SELECT id FROM trades ORDER BY executed_at_utc, sequence"
        ).fetchall() == [(f"t{i}",) for i in (4, 0, 1, 2, 3)]
        assert connection.execute("SELECT COUNT(*) FROM cash_movements").fetchone() == (6,)
        assert connection.execute("PRAGMA foreign_key_check").fetchall() == []


def test_schema_indexes_read_predicates(tmp_path):
    store = PortfolioSqliteStore(tmp_path / "portfolio.sqlite3")
    store.initialize()
    with closing(store._connect(read_only=True)) as connection:
        assert connection.execute("PRAGMA user_version").fetchone() == (1,)
        tables = {row[0] for row in connection.execute("SELECT name FROM sqlite_master WHERE type = 'table'")}
        assert not tables & {"broker_operations", "broker_closed_positions", "broker_open_positions",
                             "broker_snapshots", "broker_snapshot_positions", "cash_flows", "cash_events",
                             "ledger_checkpoints"}
        for query, parameters, index in [
            ("SELECT id FROM trades WHERE trade_date <= ?", ("2026-01-01",), "trades_date"),
            ("SELECT id FROM trades ORDER BY executed_at_utc, sequence", (), "trades_timestamp"),
            ("SELECT id FROM cash_movements WHERE date <= ? ORDER BY date, sequence",
             ("2026-01-01",), "cash_movements_date"),
        ]:
            plan = connection.execute("EXPLAIN QUERY PLAN " + query, parameters).fetchall()
            assert any(index in row[3] for row in plan)


def test_schema_rejects_invalid_sides_empty_ids_and_multiple_accounts(tmp_path):
    store = PortfolioSqliteStore(tmp_path / "portfolio.sqlite3")
    store.initialize()
    with closing(store._connect()) as connection:
        with pytest.raises(sqlite3.IntegrityError, match="CHECK constraint failed"):
            connection.execute("INSERT INTO ledger_operations (id, imported_at) VALUES (' ', '2026-01-01')")
        connection.execute("INSERT INTO ledger_operations (id, imported_at) VALUES ('trade', '2026-01-01')")
        with pytest.raises(sqlite3.IntegrityError, match="CHECK constraint failed"):
            connection.execute(
                "INSERT INTO trades "
                "(id, executed_at, trade_date, executed_at_utc, ticker, side, quantity, price, fee) "
                "VALUES ('trade', '2026-01-01T00:00:00+00:00', '2026-01-01', 0, 'ABC', 'HOLD', '1', '1', '0')"
            )
        connection.rollback()

    with closing(store._connect()) as connection, connection:
        connection.execute(
            "INSERT INTO import_account (id, account_hash) VALUES (1, 'account-hash')"
        )
        with pytest.raises(sqlite3.IntegrityError, match="CHECK constraint failed"):
            connection.execute(
                "INSERT INTO import_account (id, account_hash) VALUES (2, 'another-account')"
            )


@pytest.mark.parametrize("at", ["0001-01-01T00:00:00+14:00", "9999-12-31T23:59:59.999999-12:00"])
def test_timestamp_index_handles_datetime_boundaries_without_float_or_overflow(tmp_path, at):
    store = PortfolioSqliteStore(tmp_path / "portfolio.sqlite3")
    store.initialize()
    trade = Trade("t", datetime.fromisoformat(at), "ABC", "BUY", Decimal("1"), Decimal("1"), Decimal("0"))
    _merge(store, [trade], [])
    assert store.load(until=trade.trade_date).get_trades_through(date.max) == [trade]


def test_equal_timestamps_and_cash_dates_preserve_batch_order(tmp_path):
    store = PortfolioSqliteStore(tmp_path / "portfolio.sqlite3")
    store.initialize()
    at = datetime(2026, 1, 1, tzinfo=timezone.utc)
    buy = Trade("buy", at, "ABC", "BUY", Decimal("1"), Decimal("10"), Decimal("0"))
    sell = Trade("sell", at, "ABC", "SELL", Decimal("1"), Decimal("12"), Decimal("0"))
    flows = [CashMovement(f"f{i}", at.date(), "DEPOSIT", Decimal("10")) for i in range(2)]
    events = [CashMovement(f"e{i}", at.date(), "DIVIDEND", Decimal("0.01")) for i in range(2)]
    _merge(store, [buy, sell], [flows[0], events[0], flows[1], events[1]])
    ledger = store.load(until=at.date())
    assert ledger.get_trades_through(date.max) == [buy, sell]
    assert ledger.get_cash_flows_through(date.max) == flows
    assert ledger.get_cash_events_through(date.max) == events
    assert ledger.get_state_at(at.date()).realized_pnl_usd == Decimal("2")


def test_cash_movement_types_keep_global_operation_id_uniqueness(tmp_path):
    store = PortfolioSqliteStore(tmp_path / "portfolio.sqlite3")
    store.initialize()
    flow = CashMovement("same", date(2026, 1, 1), "DEPOSIT", Decimal("10"))
    event = CashMovement("same", date(2026, 1, 1), "DIVIDEND", Decimal("1"))
    with pytest.raises(ValueError, match="Duplicate"):
        _merge(store, [], [flow, event])
    assert store.load().get_event_dates() == set()


@pytest.mark.parametrize("amount", [Decimal("0.000000001"), Decimal("10000000000001")])
def test_atypical_cash_preserves_full_replay(tmp_path, amount):
    store = PortfolioSqliteStore(tmp_path / "portfolio.sqlite3")
    store.initialize()
    trade = Trade("buy", datetime(2026, 1, 1, tzinfo=timezone.utc), "ABC", "BUY",
                  Decimal("1"), Decimal("10"), Decimal("0"))
    _merge(store, [trade], [])
    flow = CashMovement("flow", date(2026, 2, 1), "DEPOSIT", amount)
    _merge(store, [], [flow])
    assert store.load().get_state_at(date.max).cash_usd == amount - trade.amount_usd
