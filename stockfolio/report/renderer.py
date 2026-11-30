import json
from collections.abc import Iterable
from pathlib import Path


class HtmlReportRenderer:
    """
    Inlines the stylesheet, the script and the data into assets/template.html.

    The result works offline and can be opened directly in a browser.
    """

    ASSETS = Path(__file__).with_name("assets")

    def render(self, payload: dict) -> str:
        """Return the complete HTML page with `payload` embedded as JSON."""
        template = self._read_asset("template.html")
        # Update text ends up inside <script>, so "<" must not be able to close the tag.
        data = json.dumps(payload, ensure_ascii=False).replace("<", "\\u003c")
        return (
            template.replace("/*STYLE*/", self._read_asset("report.css"), 1)
            .replace("/*SCRIPT*/", self._read_asset("report.js"), 1)
            .replace("/*DATA*/null", data, 1)
        )

    def write(self, payload: dict, path: Path, *, protected: Iterable[Path] = ()) -> Path:
        """
        Write the report, creating missing folders.

        Args:
            payload: Data from ReportBuilder.
            path: HTML destination.
            protected: Input files that must never be overwritten.

        Returns:
            `path`.

        Raises:
            ValueError: `path` is one of the protected files.
        """
        if path.resolve() in {item.resolve() for item in protected}:
            raise ValueError(f"Refusing to overwrite input file {path}")
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(self.render(payload), encoding="utf-8")
        return path

    def _read_asset(self, name: str) -> str:
        return (self.ASSETS / name).read_text(encoding="utf-8")
