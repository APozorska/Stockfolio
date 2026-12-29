import io
import json
import os
import shutil
import subprocess
import sys
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path

import pytest

from stockfolio.cli import report
from stockfolio.run import main


def run(*args: str, config: Path | None = None) -> tuple[int, str, str]:
    """Run a command with `config` as stockfolio.toml and return the exit code, output and error output."""
    out, err = io.StringIO(), io.StringIO()
    with redirect_stdout(out), redirect_stderr(err):
        code = main(list(args), config_file=config)
    return code, out.getvalue(), err.getvalue()


def config_for(tmp_path: Path, workspace_root: Path) -> Path:
    """Write a stockfolio.toml in a separate `repo` folder that points to `workspace_root` and return its path."""
    config = tmp_path / "repo" / "stockfolio.toml"
    config.parent.mkdir(exist_ok=True)
    config.write_text(f'workspace = "{workspace_root.as_posix()}"\n', encoding="utf-8")
    return config


def report_data(path) -> dict:
    """Return the data embedded in a generated report."""
    html = path.read_text(encoding="utf-8")
    return json.JSONDecoder().raw_decode(html.split("const DATA = ", 1)[1])[0]


@pytest.mark.parametrize(
    ("args", "expected"),
    [
        (["--help"], ["import-updates", "import-broker", "report"]),
        (["import-updates", "--help"], ["import-updates", "file"]),
        (["import-broker", "--help"], ["--dry-run", "imports/broker"]),
        (["report", "--help"], ["--demo", "--as-of", "--output-path", "--excel", "--archive"]),
    ],
)
def test_dispatches_help_without_loading_workspace(args, expected, tmp_path):
    out, err = io.StringIO(), io.StringIO()
    with redirect_stdout(out), redirect_stderr(err), pytest.raises(SystemExit) as exc:
        main(args, config_file=tmp_path / "missing.toml")

    assert exc.value.code == 0
    assert all(text in out.getvalue() for text in expected)
    assert err.getvalue() == ""


@pytest.mark.parametrize(
    ("args", "expected"),
    [
        (["report", "--as-of", "not-a-date"], "--as-of"),
        (["demo", "--excel"], "invalid choice: 'demo'"),
    ],
)
def test_rejects_invalid_command_arguments(args, expected, tmp_path):
    err = io.StringIO()
    with redirect_stderr(err), pytest.raises(SystemExit) as exc:
        main(args, config_file=tmp_path / "missing.toml")

    assert exc.value.code == 2
    assert expected in err.getvalue()


def test_import_updates_and_report(tmp_path, testdata_workspace):
    """
    Importing lists unrecognized lines and skips the same file the second time; the report writes the HTML,
    the Excel file and one archived copy.
    """
    updates = tmp_path / "updates.txt"
    updates.write_text("DATE: 2026-11-20\n99:1 EQUITY:OPTIONS RATIO\n50% - $ABC\nodd line\nCASH: 50%\n", encoding="utf-8")
    config = config_for(tmp_path, testdata_workspace.root)

    assert run("import-updates", str(updates), config=config)[:2] == (
        0, f"  ? 2026-11-20: unrecognized line: odd line\nUpdates imported -> {testdata_workspace.updates_file}\n",
    )
    stored_updates = testdata_workspace.updates_file.read_bytes()
    assert run("import-updates", str(updates), config=config)[0] == 0
    assert testdata_workspace.updates_file.read_bytes() == stored_updates

    code, out, _ = run("report", "--as-of", "2026-11-28", "--excel", "--archive", config=config)
    output = testdata_workspace.reports_dir / "report.html"

    assert code == 0
    assert f"Report -> {output}" in out
    assert (testdata_workspace.reports_dir / "snapshots.xlsx").exists()
    assert len(list((testdata_workspace.reports_dir / "history").glob("report_*.html"))) == 1
    data = report_data(output)
    assert [p["date"] for p in data["points"]] == ["2026-11-20", "2026-11-28"]


def test_import_updates_defaults_to_the_only_workspace_txt(tmp_path, testdata_workspace):
    update_file = testdata_workspace.root / "imports" / "updates" / "weeks.txt"
    update_file.parent.mkdir(parents=True)
    update_file.write_text("DATE: 2026-11-20\n95:5 EQUITY:OPTIONS RATIO\n", encoding="utf-8")
    config = config_for(tmp_path, testdata_workspace.root)

    code, output, _ = run("import-updates", config=config)

    assert code == 0
    assert f"Updates imported -> {testdata_workspace.updates_file}" in output


def test_reports_errors_without_traceback(tmp_path):
    """A missing config, an empty workspace or a missing import file gives one error line and exit code 1."""
    code, out, err = run("report", config=tmp_path / "stockfolio.toml")
    assert (code, out) == (1, "")
    assert "not found: copy stockfolio.example.toml" in err

    config = config_for(tmp_path, tmp_path / "empty")
    code, out, err = run("report", config=config)
    assert (code, out) == (1, "")
    assert err.startswith("error: Nothing to report in")

    code, _, err = run("import-updates", str(tmp_path / "missing.txt"), config=config)
    assert code == 1
    assert "missing.txt" in err


def test_report_does_not_overwrite_broker_export(tmp_path, testdata_workspace):
    directory = testdata_workspace.broker_import_dir
    directory.mkdir(parents=True)
    export = directory / "statement.xlsx"
    export.write_bytes(b"synthetic workbook")
    config = config_for(tmp_path, testdata_workspace.root)

    code, _, err = run("report", "--output-path", str(export), config=config)

    assert code == 1
    assert "Refusing to overwrite input file" in err
    assert export.read_bytes() == b"synthetic workbook"


def test_reports_invalid_update_fields_without_traceback(tmp_path):
    workspace = tmp_path / "workspace"
    updates = workspace / "updates" / "raw.jsonl"
    updates.parent.mkdir(parents=True)
    updates.write_text(
        json.dumps({"id": "bad", "timestamp": "2026-11-20T12:00:00Z", "content": 123}) + "\n",
        encoding="utf-8",
    )

    code, out, err = run("report", config=config_for(tmp_path, workspace))

    assert (code, out) == (1, "")
    assert err == f"error: {updates}:1: content must be text\n"


def test_demo_builds_report(tmp_path):
    """
    The demo data from examples/demo produce six updates and a today point with no unrecognized lines, a stale
    KITE price and the expected rebalancing actions; running the demo again overwrites the report.
    """
    output = tmp_path / "demo" / "report.html"

    config = tmp_path / "stockfolio.toml"
    config.write_text("invalid TOML that demo must not read", encoding="utf-8")
    code, out, _ = run("report", "--demo", "--output-path", str(output), config=config)
    assert code == 0
    assert out == f"Report -> {output}\n"
    data = report_data(output)
    assert data["title"] == "demo"
    assert (data["has_updates"], data["has_portfolio"], data["warnings"]) == (True, True, [])
    assert [p["date"] for p in data["points"]] == [
        "2026-09-04", "2026-09-11", "2026-09-18", "2026-09-25", "2026-10-02", "2026-10-09", "2026-10-14",
    ]
    today = data["points"][-1]
    assert today["is_today"] and today["comparison"] is not None
    assert "KITE (2026-09-25, 19 days old)" in today["personal"]["warning"]
    actions = {item["ticker"]: item["action"] for item in data["points"][5]["comparison"]["share_plan"]}
    assert (actions["JOLT"], actions["FLUX"], actions["KITE"]) == ("not_calculated", "not_calculated", "review")

    assert run("report", "--demo", "--output-path", str(output), config=config)[0] == 0


def test_missing_required_dependencies_stop_cli_startup():
    env = {**os.environ, "PYTHONPATH": ""}
    result = subprocess.run(
        [sys.executable, "-S", "-m", "stockfolio.run", "--help"],
        cwd=Path(__file__).resolve().parent.parent, env=env, capture_output=True, text=True,
    )
    assert result.returncode != 0
    assert "ModuleNotFoundError: No module named" in result.stderr


@pytest.fixture
def demo_source(tmp_path, monkeypatch):
    demo_dir = tmp_path / "examples" / "demo"
    (demo_dir / "portfolio").mkdir(parents=True)
    repo_demo = Path(__file__).resolve().parent.parent / "examples" / "demo"
    shutil.copyfile(repo_demo / "portfolio" / "demo_export.xlsx", demo_dir / "portfolio" / "demo_export.xlsx")
    (demo_dir / "updates.txt").write_text(
        "DATE: 2026-10-09\n99:1 EQUITY:OPTIONS RATIO\nCASH: 100%\n", encoding="utf-8",
    )
    monkeypatch.setattr(report, "get_repo_root", lambda: tmp_path)
    return demo_dir


@pytest.mark.parametrize("report_fails", [False, True])
def test_demo_isolates_and_cleans_working_files(demo_source, monkeypatch, report_fails):
    demo_dir = demo_source
    existing_work_dir = demo_dir / ".work"
    existing_work_dir.mkdir()
    existing_file = existing_work_dir / "keep.txt"
    existing_file.write_text("existing work", encoding="utf-8")
    temporary_folders = []

    original_build = report.ReportBuilder.build

    def build_report(builder):
        temporary_folders.append(builder.workspace.root.parent)
        assert builder.workspace.updates_file.is_file()
        if report_fails:
            raise OSError("report could not be written")
        return original_build(builder)

    monkeypatch.setattr(report.ReportBuilder, "build", build_report)

    code, _, err = run("report", "--demo")

    assert code == (1 if report_fails else 0)
    assert err == ("error: report could not be written\n" if report_fails else "")
    assert len(temporary_folders) == 1
    assert not temporary_folders[0].exists()
    assert existing_file.read_text(encoding="utf-8") == "existing work"


def test_demo_supports_date_and_persistent_exports(demo_source):
    code, _, err = run("report", "--demo", "--as-of", "2026-10-10", "--excel", "--archive")

    assert (code, err) == (0, "")
    reports_dir = demo_source / "reports"
    output = reports_dir / "report.html"
    assert report_data(output)["as_of"] == "2026-10-10"
    assert (reports_dir / "snapshots.xlsx").is_file()
    archived = list((reports_dir / "history").glob("report_*.html"))
    assert len(archived) == 1
    assert archived[0].read_bytes() == output.read_bytes()
    assert not list(demo_source.glob(".work-*"))


def test_demo_refuses_to_overwrite_source_data(demo_source):
    updates_file = demo_source / "updates.txt"
    original_content = updates_file.read_bytes()

    code, out, err = run("report", "--demo", "--output-path", str(updates_file))

    assert (code, out) == (1, "")
    assert "Refusing to overwrite input file" in err
    assert updates_file.read_bytes() == original_content
