import argparse
import os
from pathlib import Path
from tempfile import TemporaryDirectory

from stockfolio.import_status import ImportStatusStore
from stockfolio.portfolio.broker.pipeline import parse_broker_export
from stockfolio.portfolio.import_payload import PortfolioImportBatch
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
    broker_file = _select_broker_file(workspace, args.file)
    target = workspace.portfolio_database
    batch = parse_broker_export(broker_file)

    if args.dry_run:
        added, duplicates = _preview(workspace, target, batch)
    else:
        if target.is_file():
            added, duplicates = PortfolioSqliteStore(target).merge_import(batch)
        else:
            added, duplicates = _create_database(target, batch)
        ImportStatusStore(workspace.import_status_file).record_completed("broker")
    action = "Preview" if args.dry_run else "Imported"
    print(f"{action}: {added} new operations, {duplicates} already present; "
          "open quantities by ticker match the snapshot.")


def _select_broker_file(workspace: Workspace, file: Path | None) -> Path:
    """Return the given file, or the only XLSX export in the workspace broker import folder."""
    if file is not None:
        return file
    exports = workspace.broker_exports()
    if not exports:
        raise ValueError(f"No XLSX export found in {workspace.broker_import_dir}; add one or pass a file path")
    if len(exports) > 1:
        raise ValueError(f"Multiple XLSX exports found in {workspace.broker_import_dir}; pass a file path")
    return exports[0]


def _preview(workspace: Workspace, target: Path, batch: PortfolioImportBatch) -> tuple[int, int]:
    """Merge `batch` into a temporary copy of `target`, or a new database, without changing files.

    The copy is created in the workspace folder and always removed. No directories are created.

    Returns:
        The number of new operations and of operations already present.

    Raises:
        ValueError: The workspace folder does not exist.
    """
    if not workspace.root.is_dir():
        raise ValueError(f"Workspace folder not found: {workspace.root}; create it before preview")
    with TemporaryDirectory(prefix="stockfolio-import-", dir=workspace.root) as temp:
        temporary = PortfolioSqliteStore(Path(temp) / "portfolio.sqlite3")
        if target.is_file():
            PortfolioSqliteStore(target).backup_to(temporary.path)
        else:
            temporary.initialize()
        return temporary.merge_import(batch)


def _create_database(target: Path, batch: PortfolioImportBatch) -> tuple[int, int]:
    """Create `target` containing `batch`, publishing it only after a successful merge.

    The database is built in a temporary folder beside `target`, then hard-linked into place;
    `target` must not exist yet. Missing parent folders are created.

    Returns:
        The number of new operations and of operations already present.
    """
    target.parent.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory(prefix="stockfolio-import-", dir=target.parent) as temp:
        temporary = PortfolioSqliteStore(Path(temp) / "portfolio.sqlite3")
        temporary.initialize()
        added, duplicates = temporary.merge_import(batch)
        os.link(temporary.path, target)
    return added, duplicates
