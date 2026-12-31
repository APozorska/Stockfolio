import tomllib
from pathlib import Path

from stockfolio.utils.paths import get_repo_root

CONFIG_NAME = "stockfolio.toml"


def default_config_file() -> Path:
    """Return the path of stockfolio.toml in the repository root (ignored by Git)."""
    return get_repo_root() / CONFIG_NAME


class Workspace:
    """
    A directory with private inputs and generated reports, kept outside the repository.

    Layout:
        imports/    broker/ XLSX exports, updates/ text updates
        portfolio/  portfolio.sqlite3, prices.csv
        updates/    raw.jsonl
        reports/    report.html and optional exports

    Attributes:
        root: Absolute path of the workspace folder.
    """

    def __init__(self, root: Path):
        self.root = Path(root).expanduser().resolve()

    @classmethod
    def from_config(cls, config_file: Path | None = None) -> "Workspace":
        """
        Create the workspace set as `workspace = "..."` in stockfolio.toml.

        Args:
            config_file: Config to read; defaults to stockfolio.toml in the repository root.

        Returns:
            The workspace. A relative path is resolved from the folder of the config file.

        Raises:
            ValueError: The config file is missing, is not valid TOML or has no workspace entry, or the
                workspace is the folder of the config file (the repository) or lies inside it.
        """
        config_file = config_file or default_config_file()
        if not config_file.is_file():
            raise ValueError(
                f"{config_file} not found: copy stockfolio.example.toml to {CONFIG_NAME} "
                "and set workspace to the folder with your data"
            )
        try:
            config = tomllib.loads(config_file.read_text(encoding="utf-8"))
        except tomllib.TOMLDecodeError as exc:
            raise ValueError(f"{config_file}: invalid TOML: {exc}") from exc
        workspace = config.get("workspace")
        if not isinstance(workspace, str) or not workspace.strip():
            raise ValueError(f'{config_file}: set workspace = "path to the folder with your data"')
        root = (config_file.parent / Path(workspace).expanduser()).resolve()
        repository = config_file.parent.resolve()
        if root == repository or repository in root.parents:
            raise ValueError(
                f"{config_file}: workspace {root} is inside {repository}; "
                "choose a folder outside the repository for your private data"
            )
        return cls(root)

    @property
    def name(self) -> str:
        return self.root.name

    @property
    def portfolio_dir(self) -> Path:
        return self.root / "portfolio"

    @property
    def portfolio_database(self) -> Path:
        return self.portfolio_dir / "portfolio.sqlite3"

    @property
    def broker_import_dir(self) -> Path:
        return self.root / "imports" / "broker"

    @property
    def update_import_dir(self) -> Path:
        return self.root / "imports" / "updates"

    @property
    def prices_file(self) -> Path:
        return self.portfolio_dir / "prices.csv"

    @property
    def updates_file(self) -> Path:
        return self.root / "updates" / "raw.jsonl"

    @property
    def import_status_file(self) -> Path:
        return self.root / "import_status.json"

    @property
    def reports_dir(self) -> Path:
        return self.root / "reports"

    def has_updates(self) -> bool:
        """Return True when updates/raw.jsonl exists."""
        return self.updates_file.is_file()

    def has_portfolio(self) -> bool:
        """Return True when the portfolio database exists; prices.csv is optional."""
        return self.portfolio_database.is_file()

    def broker_exports(self) -> tuple[Path, ...]:
        """Return XLSX files directly in the broker import folder, or an empty tuple if it is absent."""
        try:
            entries = tuple(self.broker_import_dir.iterdir())
        except FileNotFoundError:
            return ()
        return tuple(sorted(
            path for path in entries
            if path.suffix.lower() == ".xlsx" and path.is_file() and not path.name.startswith("~$")
        ))

    def update_exports(self) -> tuple[Path, ...]:
        """Return TXT files directly in the tracked-update import folder, or an empty tuple if it is absent."""
        try:
            entries = tuple(self.update_import_dir.iterdir())
        except FileNotFoundError:
            return ()
        return tuple(sorted(
            path for path in entries
            if path.suffix.lower() == ".txt" and path.is_file() and not path.name.startswith("~$")
        ))

    def get_input_files(self) -> tuple[Path, ...]:
        """Return the input files that generated reports must never overwrite."""
        return (
            *self.broker_exports(), *self.update_exports(), self.portfolio_database,
            self.prices_file, self.updates_file, self.import_status_file,
        )

    def __repr__(self) -> str:
        return f"Workspace({str(self.root)!r})"
