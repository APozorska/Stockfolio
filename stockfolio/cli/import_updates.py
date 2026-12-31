import argparse
from pathlib import Path

from stockfolio.import_status import ImportStatusStore
from stockfolio.updates.importer import UpdateTextImporter
from stockfolio.updates.parser import UpdateParser
from stockfolio.updates.store import RawUpdateStore
from stockfolio.workspace import Workspace


def configure(parser: argparse.ArgumentParser) -> None:
    """Define the import-updates arguments and handler."""
    parser.add_argument(
        "file", nargs="?", type=Path,
        help="tracked-update text file (default: the only TXT in workspace imports/updates)",
    )
    parser.set_defaults(handler=run)


def run(args: argparse.Namespace) -> None:
    """Import new updates and print unrecognized lines and the destination."""
    workspace = Workspace.from_config(args.config_file)
    update_file = _select_update_file(workspace, args.file)
    updates = UpdateTextImporter().read(update_file)

    for snapshot, unrecognized_lines in UpdateParser().build_snapshots(updates):
        for line in unrecognized_lines:
            print(f"  ? {snapshot.date}: unrecognized line: {line}")

    RawUpdateStore(workspace.updates_file).add(updates)
    ImportStatusStore(workspace.import_status_file).record_completed("updates")
    print(f"Updates imported -> {workspace.updates_file}")


def _select_update_file(workspace: Workspace, file: Path | None) -> Path:
    """Return the given text file, or the only TXT file in the workspace update import folder."""
    if file is not None:
        return file
    update_exports = workspace.update_exports()
    if not update_exports:
        raise ValueError(
            f"No TXT update file found in {workspace.update_import_dir}; add one or pass a file path"
        )
    if len(update_exports) > 1:
        raise ValueError(
            f"Multiple TXT update files found in {workspace.update_import_dir}; pass a file path"
        )
    return update_exports[0]
