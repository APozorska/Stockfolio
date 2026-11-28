import pytest

from stockfolio.workspace import Workspace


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
    """
    has_portfolio is False with transactions.csv alone, because cash cannot be calculated without
    cash_flows.csv; it becomes True once both files exist. prices.csv is not required.
    """
    workspace = Workspace(tmp_path)
    assert not workspace.has_portfolio()

    workspace.portfolio_dir.mkdir()
    workspace.transactions_file.write_text("", encoding="utf-8")
    assert not workspace.has_portfolio()

    workspace.cash_flows_file.write_text("", encoding="utf-8")
    assert workspace.has_portfolio()
