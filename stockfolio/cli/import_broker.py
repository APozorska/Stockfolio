import argparse
import os
import sqlite3
from contextlib import closing
from pathlib import Path
from tempfile import TemporaryDirectory

from stockfolio.portfolio.broker_pipeline import read_broker_export
from stockfolio.portfolio.sqlite_store import PortfolioSqliteStore
from stockfolio.workspace import Workspace


def configure(parser: argparse.ArgumentParser) -> None:
    """Define the broker import arguments and handler."""
    parser.add_argument(
        "file", nargs="?", type=Path, help="broker XLSX export (default: the only XLSX in workspace imports/broker)"
    )
    parser.add_argument("--dry-run", action="store_true", help="validate without changing the workspace")
    parser.set_defaults(handler=run)


def run(args: argparse.Namespace) -> None:
    """Validate and atomically import a supported broker export."""
    workspace = Workspace.from_config(args.config_file)
    broker_file = args.file
    if broker_file is None:
        exports = workspace.broker_exports()
        if not exports:
            raise ValueError(f"No XLSX export found in {workspace.broker_import_dir}; add one or pass a file path")
        if len(exports) > 1:
            raise ValueError(f"Multiple XLSX exports found in {workspace.broker_import_dir}; pass a file path")
        broker_file = exports[0]
    target = workspace.portfolio_database
    batch = read_broker_export(broker_file)

    exists = target.is_file()
    if exists and not args.dry_run:
        added, duplicates = PortfolioSqliteStore(target).merge_broker(batch)
    else:
        if args.dry_run:
            if not workspace.root.is_dir():
                raise ValueError(f"Workspace folder not found: {workspace.root}; create it before preview")
            temporary_parent = workspace.root
        else:
            target.parent.mkdir(parents=True, exist_ok=True)
            temporary_parent = target.parent
        with TemporaryDirectory(prefix="stockfolio-import-", dir=temporary_parent) as temp:
            temporary = PortfolioSqliteStore(Path(temp) / "portfolio.sqlite3")
            if exists:
                source = PortfolioSqliteStore(target)
                with closing(source._connect(read_only=True)) as src, closing(sqlite3.connect(temporary.path)) as dst:
                    src.backup(dst)
            else:
                temporary.initialize()
            added, duplicates = temporary.merge_broker(batch)
            if not args.dry_run:
                os.link(temporary.path, target)
    action = "Preview" if args.dry_run else "Imported"
    print(f"{action}: {added} new operations, {duplicates} already present; "
          "open quantities by ticker match the snapshot.")
