# Database

Stockfolio stores portfolio operations and broker metadata in `portfolio/portfolio.sqlite3` in the workspace.
See [Personal data](personal-data.md#broker-excel-import) for import instructions.

## Schema

![Portfolio database schema](images/portfolio-database-light.svg#only-light)
![Portfolio database schema](images/portfolio-database-dark.svg#only-dark)

## Tables

- `ledger_operations` — provides a common registry of operation IDs, unique across trades and cash movements,
  for recognizing previously imported operations, and records when each operation was imported.
- `trades` — provides the purchase and sale history used to reconstruct holdings, cost basis and realized P&L.
- `cash_movements` — records non-trade movements used to reconstruct the cash balance, such as transfers, dividends
  and taxes.
- `import_account` — identifies the source account so imports from different accounts cannot be mixed.

Financial values are stored as lossless Decimal text. Cash movement amounts are signed: withdrawals, taxes and
fees are negative; deposits, dividends and interest are positive.

## Example rows

These synthetic rows show one deposit and one purchase. An operation ID is the `ID` value from the broker's
`Cash Operations` sheet; it links the operation registry to its detail row. `imported_at` is the UTC time of the
import that added the operation; an existing operation keeps its original time on later imports. The account hash
is SHA-256 of the synthetic string `synthetic-example-account`, not a real account number. SQLite assigns
`sequence` when it is omitted from an insert.

### `ledger_operations`

| id | imported_at |
|---|---|
| `1001` | `2026-01-05T12:00:00+00:00` |
| `1002` | `2026-01-05T12:00:00+00:00` |

### `trades`

| sequence | id | executed_at | trade_date | executed_at_utc | ticker | side | quantity | price | fee |
|---:|---|---|---|---:|---|---|---:|---:|---:|
| 1 | `1002` | `2026-01-02T09:30:00+00:00` | `2026-01-02` | 63903029400000000 | `ABC` | `BUY` | `2` | `10` | `0` |

### `cash_movements`

| sequence | id | date | type | amount |
|---:|---|---|---|---:|
| 1 | `1001` | `2026-01-01` | `DEPOSIT` | `100` |

### `import_account`

| id | account_hash |
|---:|---|
| 1 | `85836f193195e4d48467c082318132f0dd34fd7b654fea1f1916a485c7a50841` |

## Relationships

Arrows point from primary keys (PK) to foreign keys (FK):

- `ledger_operations.id` → `trades.id` and `cash_movements.id`.

`import_account` has no foreign keys.

## Constraints

- **Primary keys:** `ledger_operations.id` identifies an operation.
  Trade and cash movement `sequence` keys preserve insertion order when timestamps or dates tie.
- **Required values:** every column except the `INTEGER PRIMARY KEY` columns is `NOT NULL`. SQLite assigns
  `sequence` and `import_account.id` when they are omitted, so they are never null.
- **Nonblank text:** `CHECK (length(trim(...)) > 0)` rejects empty or whitespace-only operation IDs, trade and cash
  movement IDs, `trades.ticker` and `import_account.account_hash`.
- **Allowed values:** `CHECK` restricts `trades.side` to `BUY` or `SELL` and `cash_movements.type` to the listed
  cash movement types. Financial signs, positive trade quantities and prices, and nonnegative fees are validated by
  Python, not SQL.
- **Unique IDs:** `trades.id` and `cash_movements.id` are each unique so the same operation cannot appear twice
  in the same table. Each references an operation ID; the importer writes one trade or cash movement per operation.
- **Single account:** `CHECK (id = 1)` allows one `import_account` row; its account hash is unique.
  The hash is an unsalted SHA-256 fingerprint used to detect imports from a different account, not anonymization:
  short account numbers can be recovered by trying candidates, so treat the database as private.
- **Foreign keys:** `trades.id` and `cash_movements.id` must exist in `ledger_operations`, preventing orphaned
  records. The application enables them on its SQLite connections; other clients must enable
  `PRAGMA foreign_keys = ON`.
- **Import rules:** Python checks account consistency, compares overlapping operations and validates ledger
  history, including overselling. These are not database constraints; an invalid import is rolled back.
  Imports do not perform a global integrity scan for changes made by other SQLite clients.

## Indexes

Indexes can reduce the searching and sorting needed to read records. The schema defines:

- **`trades_date`** indexes `trades.trade_date`. It helps find trades through a selected calendar date when
  loading a portfolio for a report.
- **`trades_timestamp`** indexes `trades.executed_at_utc` and `trades.sequence`. It helps read trades in execution
  order, preserving insertion order for equal timestamps, and find trades at a given instant during import.
- **`cash_movements_date`** indexes `cash_movements.date` and `cash_movements.sequence`. It helps find cash
  movements through a selected date and preserve insertion order within each day.

In addition to the indexes above:

- **Automatic indexes:** SQLite creates indexes for text primary keys and unique IDs. They enforce uniqueness
  and help find records by ID.
- **Integer primary keys:** `sequence INTEGER PRIMARY KEY` uses SQLite's internal rowid as the record number,
  so it does not need a separate index for that key.

SQLite chooses which index to use for each query.

## Versioning and imports

Schema version 1 is defined in `stockfolio/portfolio/schema.sql` and recorded in SQLite's `user_version`.
Development databases created before this schema also used version 1 and cannot be distinguished by version
number; back up and rebuild them from full broker history before use. Other version numbers are rejected without
modification. Automatic migration is unavailable.

Portfolio imports run in a write transaction. The shared importer checks account provenance, overlapping operation
IDs and trade ordering, then replays stored and incoming history before inserting import rows. If the source
provides a position snapshot, its open quantities are also reconciled against the ledger; snapshots are not stored.
Only after these checks pass are the account hash and new operations written; errors roll back the transaction.
The CLI dry run validates a temporary database or copy without changing the portfolio database.

## Reads and ordering

- **Date filter:** `load(until=as_of)` selects records in SQL through the given date, inclusive.
  `load()` reads the entire ledger.
- **Trades:** the recorded offset determines the calendar date. Trades are ordered by their exact UTC execution
  time; equal timestamps retain insertion order.
- **Cash movements:** records are ordered by date; movements on the same day retain insertion order.
- **Existing operations:** the importer looks up each ID and compares its stored data.
- **Import validation:** the complete history is replayed, including trades after the incoming snapshot.
  Open quantities are compared at the snapshot's inclusive UTC timestamp; invalid history rolls back the import.
