import argparse
from pathlib import Path

from stockfolio.updates.importer import UpdateTextImporter
from stockfolio.updates.parser import UpdateParser
from stockfolio.updates.store import RawUpdateStore
from stockfolio.workspace import Workspace


def configure(parser: argparse.ArgumentParser) -> None:
    """Define the import-updates arguments and handler."""
    parser.add_argument(
        "file",
        type=Path
    )
    parser.set_defaults(handler=run)


def run(args: argparse.Namespace) -> None:
    """Import new updates and print unrecognized lines and the destination."""
    workspace = Workspace.from_config(args.config_file)
    updates = UpdateTextImporter().read(args.file)

    for snapshot, unrecognized_lines in UpdateParser().build_snapshots(updates):
        for line in unrecognized_lines:
            print(f"  ? {snapshot.date}: unrecognized line: {line}")

    RawUpdateStore(workspace.updates_file).add(updates)
    print(f"Updates imported -> {workspace.updates_file}")
