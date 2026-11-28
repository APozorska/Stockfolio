from pathlib import Path

from stockfolio.utils.paths import get_repo_root


def test_finds_repo_root():
    """The root is two levels above this test file and contains .gitignore and the stockfolio package."""
    root = get_repo_root()

    assert root == Path(__file__).resolve().parents[2]
    assert (root / ".gitignore").is_file()
    assert (root / "stockfolio" / "utils" / "paths.py").is_file()
