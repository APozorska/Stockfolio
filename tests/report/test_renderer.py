import json
from html.parser import HTMLParser

import pytest

from stockfolio.report.renderer import HtmlReportRenderer


def test_embeds_data_and_protects_inputs(tmp_path, testdata_workspace):
    """
    "</script>" in update text cannot break the page, all placeholders are filled, the data reads back
    unchanged, and an input file cannot be the destination.
    """
    payload = {"title": "x", "warnings": ["</script><b>"]}
    renderer = HtmlReportRenderer()
    output = renderer.write(payload, tmp_path / "out" / "report.html", protected=testdata_workspace.get_input_files())
    html = output.read_text(encoding="utf-8")

    assert html == renderer.render(payload)
    assert "</script><b>" not in html
    assert "/*STYLE*/" not in html and "/*SCRIPT*/" not in html
    data = json.JSONDecoder().raw_decode(html.split("const DATA = ", 1)[1])[0]
    assert data == payload
    with pytest.raises(ValueError, match="Refusing to overwrite input file"):
        HtmlReportRenderer().write(payload, testdata_workspace.prices_file, protected=testdata_workspace.get_input_files())
    testdata_workspace.broker_import_dir.mkdir(parents=True)
    export = testdata_workspace.broker_import_dir / "statement.XLSX"
    export.write_bytes(b"synthetic")
    with pytest.raises(ValueError, match="Refusing to overwrite input file"):
        HtmlReportRenderer().write(payload, export, protected=testdata_workspace.get_input_files())
    assert export.read_bytes() == b"synthetic"


def test_invalid_payload_does_not_replace_existing_report(tmp_path):
    output = tmp_path / "report.html"
    output.write_text("existing report", encoding="utf-8")
    with pytest.raises(TypeError):
        HtmlReportRenderer().write({"invalid": object()}, output)
    assert output.read_text(encoding="utf-8") == "existing report"


def test_places_summary_above_the_existing_columns(tmp_path):
    class ReportLayout(HTMLParser):
        def __init__(self):
            super().__init__()
            self.layouts = []
            self.inside_layout = {}

        def handle_starttag(self, tag, attrs):
            attrs = dict(attrs)
            inside = self.layouts[-1] if self.layouts else False
            if tag == "div":
                inside = inside or "layout" in attrs.get("class", "").split()
                self.layouts.append(inside)
            if "id" in attrs:
                self.inside_layout[attrs["id"]] = inside

        def handle_endtag(self, tag):
            if tag == "div":
                self.layouts.pop()

    output = HtmlReportRenderer().write({"title": "test"}, tmp_path / "report.html")
    parsed = ReportLayout()
    parsed.feed(output.read_text(encoding="utf-8"))

    assert not parsed.inside_layout["summary"]
    order = list(parsed.inside_layout)
    assert order.index("summary") < order.index("changes") < order.index("source-freshness")
    assert not parsed.inside_layout["changes"]
    assert not parsed.inside_layout["source-freshness"]
    assert all(parsed.inside_layout[section] for section in (
        "categories", "share-plan", "trades", "cash-flows",
        "open-positions", "history", "value-history", "price-chart",
    ))
