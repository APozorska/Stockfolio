import pytest

from stockfolio.workspace import Workspace
from stockfolio.portfolio.sqlite_store import PortfolioSqliteStore


def test_reads_config(tmp_path):
    """A relative path is resolved from the config folder; an absolute path is used as is."""
    config = tmp_path / "repo" / "stockfolio.toml"
    config.parent.mkdir()
    config.write_text('workspace = "../data"\n', encoding="utf-8")
    assert Workspace.from_config(config).root == (tmp_path / "data").resolve()

    config.write_text(f'workspace = "{(tmp_path / "abs").as_posix()}"\n', encoding="utf-8")
    assert Workspace.from_config(config).root == (tmp_path / "abs").resolve()


@pytest.mark.parametrize("content, error", [
    (None, "not found: copy stockfolio.example.toml"),
    ("workspace = ", "invalid TOML"),
    ("other = 1", "set workspace"),
    ('workspace = "."', "is inside"),
    ('workspace = "data"', "is inside"),
])
def test_rejects_invalid_config(tmp_path, content, error):
    """
    A missing file, broken TOML or a missing workspace entry stops with a message that says how to fix it.
    So does a workspace in the repository itself or in one of its folders, where private files could be
    committed.
    """
    config = tmp_path / "stockfolio.toml"
    if content is not None:
        config.write_text(content, encoding="utf-8")
    with pytest.raises(ValueError, match=error):
        Workspace.from_config(config)


def test_has_updates(tmp_path):
    """has_updates is True only after updates/raw.jsonl is created."""
    workspace = Workspace(tmp_path)
    assert not workspace.has_updates()

    workspace.updates_file.parent.mkdir()
    workspace.updates_file.write_text("", encoding="utf-8")
    assert workspace.has_updates()


def test_has_portfolio(tmp_path):
    """Only a SQLite database provides a portfolio; old CSV files are not used."""
    workspace = Workspace(tmp_path)
    assert not workspace.has_portfolio()

    workspace.portfolio_dir.mkdir()
    workspace.transactions_file.write_text("", encoding="utf-8")
    assert not workspace.has_portfolio()

    workspace.cash_flows_file.write_text("", encoding="utf-8")
    assert not workspace.has_portfolio()
    PortfolioSqliteStore(workspace.portfolio_database).initialize()
    assert workspace.has_portfolio()


def test_broker_exports_are_protected_workspace_inputs(tmp_path):
    workspace = Workspace(tmp_path)
    workspace.broker_import_dir.mkdir(parents=True)
    exports = [workspace.broker_import_dir / "first.xlsx", workspace.broker_import_dir / "second.XLSX"]
    for path in exports:
        path.write_bytes(b"synthetic")
    assert all(path in workspace.get_input_files() for path in exports)
