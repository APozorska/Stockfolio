import argparse
import shutil
from datetime import date
from pathlib import Path
from tempfile import TemporaryDirectory

from stockfolio.portfolio.broker.pipeline import parse_broker_export
from stockfolio.portfolio.sqlite_store import PortfolioSqliteStore
from stockfolio.report.archive import ReportArchive
from stockfolio.report.builder import ReportBuilder, ReportData
from stockfolio.report.excel import ExcelExporter
from stockfolio.report.renderer import HtmlReportRenderer
from stockfolio.updates.importer import UpdateTextImporter
from stockfolio.updates.store import RawUpdateStore
from stockfolio.utils.paths import get_repo_root
from stockfolio.workspace import Workspace

DEMO_AS_OF = date(2026, 10, 14)


def _seed_demo(workspace: Workspace, source: Path) -> None:
    store = PortfolioSqliteStore(workspace.portfolio_database)
    store.initialize()
    store.merge_import(parse_broker_export(source))


def configure(parser: argparse.ArgumentParser) -> None:
    """Define the report arguments and handler."""
    parser.add_argument(
        "--demo",
        action="store_true",
        help="use synthetic data from examples/demo instead of your workspace"
    )
    parser.add_argument(
        "--as-of",
        type=date.fromisoformat,
        metavar="YYYY-MM-DD",
        help=f"last date shown (default: today; {DEMO_AS_OF} with --demo)"
    )
    parser.add_argument(
        "--output-path",
        type=Path,
        help="HTML destination (default: reports/report.html in your workspace or examples/demo)"
    )
    parser.add_argument(
        "--excel",
        action="store_true",
        help="also write reports/snapshots.xlsx"
    )
    parser.add_argument(
        "--archive",
        action="store_true",
        help="also keep a dated copy in history/ beside the HTML output"
    )

    parser.set_defaults(handler=run)


def run(args: argparse.Namespace) -> None:
    """Generate the report and optional exports from private or synthetic inputs."""
    if args.demo:
        data, reports_dir, protected = _build_demo_report(args.as_of or DEMO_AS_OF)
    else:
        workspace = Workspace.from_config(args.config_file)
        reports_dir = workspace.reports_dir
        protected = workspace.get_input_files()
        data = ReportBuilder(workspace, args.as_of or date.today()).build()
    _write_outputs(args, data, reports_dir, protected)


def _build_demo_report(as_of: date) -> tuple[ReportData, Path, tuple[Path, ...]]:
    """Build the synthetic demo report from a temporary copy of examples/demo.

    The working copy is removed before returning, after the payload is fully built.

    Returns:
        The report data, the demo reports folder and the demo inputs outputs must not overwrite.

    Raises:
        ValueError: The demo data is unavailable outside a source checkout or missing.
    """
    try:
        demo_dir = get_repo_root() / "examples" / "demo"
    except RuntimeError as exc:
        raise ValueError(f"{exc}; run the demo from a source checkout") from exc
    if not demo_dir.is_dir():
        raise ValueError(f"Demo data not found in {demo_dir}")
    source_workspace = Workspace(demo_dir)
    reports_dir = source_workspace.reports_dir
    updates_file = demo_dir / "updates.txt"
    demo_export = source_workspace.portfolio_dir / "demo_export.xlsx"
    protected = (*source_workspace.get_input_files(), updates_file, demo_export)

    with TemporaryDirectory(prefix=".work-", dir=demo_dir) as work_dir:
        workspace = Workspace(Path(work_dir) / "demo")
        shutil.copytree(
            source_workspace.portfolio_dir, workspace.portfolio_dir,
            ignore=shutil.ignore_patterns("demo_export.xlsx"),
        )
        _seed_demo(workspace, demo_export)
        RawUpdateStore(workspace.updates_file).add(UpdateTextImporter().read(updates_file))
        data = ReportBuilder(workspace, as_of).build()
    return data, reports_dir, protected


def _write_outputs(
    args: argparse.Namespace, data: ReportData, reports_dir: Path, protected: tuple[Path, ...],
) -> None:
    """Print update warnings, then write the HTML report and the requested Excel and archive copies."""
    output_path = args.output_path or reports_dir / "report.html"
    for warning in data.warnings:
        print(f"  ? unrecognized line in update {warning}")
    HtmlReportRenderer().write(data.payload, output_path, protected=protected)
    print(f"Report -> {output_path}")
    if args.excel:
        path = ExcelExporter(data.snapshots).write(reports_dir / "snapshots.xlsx")
        print(f"Excel -> {path}")
    if args.archive:
        print(f"Archived copy -> {ReportArchive(output_path.parent / 'history').save(output_path)}")
