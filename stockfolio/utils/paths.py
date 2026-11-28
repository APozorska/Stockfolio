from functools import lru_cache
from pathlib import Path

ROOT_MARKERS = (".git", ".gitignore")


@lru_cache(maxsize=1)
def get_repo_root() -> Path:
    """
    Return the absolute path of the repository root.
    Walks up from this file's directory to the first folder with .git or .gitignore.
    """
    start = Path(__file__).resolve().parent
    for directory in (start, *start.parents):
        if any((directory / marker).exists() for marker in ROOT_MARKERS):
            return directory
    raise RuntimeError(f"Could not locate the repository root (no .git or .gitignore found above {start})")
