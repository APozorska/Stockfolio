-- Schema v1. Decimal values and recorded offsets remain lossless text.
CREATE TABLE ledger_operations (
    id TEXT PRIMARY KEY NOT NULL CHECK (length(trim(id)) > 0),
    imported_at TEXT NOT NULL
);
CREATE TABLE trades (
    sequence INTEGER PRIMARY KEY,
    id TEXT NOT NULL UNIQUE REFERENCES ledger_operations(id) CHECK (length(trim(id)) > 0),
    executed_at TEXT NOT NULL,
    trade_date TEXT NOT NULL,
    executed_at_utc INTEGER NOT NULL,
    ticker TEXT NOT NULL CHECK (length(trim(ticker)) > 0),
    side TEXT NOT NULL CHECK (side IN ('BUY', 'SELL')),
    quantity TEXT NOT NULL,
    price TEXT NOT NULL,
    fee TEXT NOT NULL
);
CREATE TABLE cash_movements (
    sequence INTEGER PRIMARY KEY,
    id TEXT NOT NULL UNIQUE REFERENCES ledger_operations(id) CHECK (length(trim(id)) > 0),
    date TEXT NOT NULL,
    type TEXT NOT NULL CHECK (type IN (
        'DEPOSIT', 'WITHDRAWAL', 'DIVIDEND', 'INTEREST', 'TAX', 'FEE', 'SEC_FEE'
    )),
    amount TEXT NOT NULL
);
CREATE TABLE import_account (
    id INTEGER PRIMARY KEY CHECK (id = 1),
    account_hash TEXT NOT NULL UNIQUE CHECK (length(trim(account_hash)) > 0)
);
CREATE INDEX trades_date ON trades(trade_date);
CREATE INDEX trades_timestamp ON trades(executed_at_utc, sequence);
CREATE INDEX cash_movements_date ON cash_movements(date, sequence);
PRAGMA user_version = 1;
