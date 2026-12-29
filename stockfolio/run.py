import argparse
import sqlite3
import sys
from pathlib import Path

from stockfolio.cli import import_broker, import_prices, import_updates, report


def main(argv: list[str] | None = None, *, config_file: Path | None = None) -> int:
    """Dispatch to a command module; return 0 on success or 1 after an input or file error."""
    parser = argparse.ArgumentParser(
        prog="python -m stockfolio.run",
        description="Track your stock portfolio and compare it with a tracked model portfolio.",
    )
    parser.set_defaults(config_file=config_file)
    commands = parser.add_subparsers(dest="command", required=True)

    import_updates.configure(commands.add_parser(
        "import-updates",
        help="add tracked updates from a text file to the workspace set in stockfolio.toml"
    ))
    import_broker.configure(commands.add_parser(
        "import-broker",
        help="validate and import a broker XLSX export into the local portfolio database"
    ))
    import_prices.configure(commands.add_parser(
        "import-prices",
        help="download daily closing prices from Twelve Data into the local workspace"
    ))
    report.configure(commands.add_parser(
        "report",
        help="write an HTML report from your workspace or synthetic demo data"
    ))

    args = parser.parse_args(argv)
    try:
        args.handler(args)
    except (OSError, ValueError, sqlite3.Error) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
