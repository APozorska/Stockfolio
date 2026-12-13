import argparse
import os
from pathlib import Path
from tempfile import TemporaryDirectory

from stockfolio.portfolio.broker_pipeline import BrokerExport, read_broker_export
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
    batch = read_broker_export(broker_file)

    exists = target.is_file()
    if exists and not args.dry_run:
        added, duplicates = PortfolioSqliteStore(target).merge_broker(batch)
    else:
        temporary_parent = _temporary_parent(workspace, target, args.dry_run)
        added, duplicates = _merge_via_temporary(
            target, batch, temporary_parent, exists=exists, publish=not args.dry_run,
        )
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


def _temporary_parent(workspace: Workspace, target: Path, dry_run: bool) -> Path:
    """Return the folder for a temporary database copy.

    Previews require an existing workspace folder and never create directories; imports
    create the database folder so the result can be hard-linked into place.
    """
    if dry_run:
        if not workspace.root.is_dir():
            raise ValueError(f"Workspace folder not found: {workspace.root}; create it before preview")
        return workspace.root
    target.parent.mkdir(parents=True, exist_ok=True)
    return target.parent


def _merge_via_temporary(
    target: Path, batch: BrokerExport, parent: Path, *, exists: bool, publish: bool,
) -> tuple[int, int]:
    """Merge into a temporary copy of `target`, or a new database, and optionally publish it.

    The copy is created in `parent` and always removed. Publishing hard-links the merged file
    to `target`, which must not exist yet.

    Returns:
        The number of new operations and of operations already present.
    """
    with TemporaryDirectory(prefix="stockfolio-import-", dir=parent) as temp:
        temporary = PortfolioSqliteStore(Path(temp) / "portfolio.sqlite3")
        if exists:
            PortfolioSqliteStore(target).backup_to(temporary.path)
        else:
            temporary.initialize()
        added, duplicates = temporary.merge_broker(batch)
        if publish:
            os.link(temporary.path, target)
    return added, duplicates
