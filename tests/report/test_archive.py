from datetime import datetime

from stockfolio.report.archive import ReportArchive


def test_numbers_repeated_minute(tmp_path):
    """Two copies in the same minute get "_2" instead of overwriting the first one."""
    report = tmp_path / "report.html"
    report.write_text("v1", encoding="utf-8")
    archive = ReportArchive(tmp_path / "history")
    stamp = datetime(2026, 11, 20, 15, 5)

    first = archive.save(report, stamp=stamp)
    second = archive.save(report, stamp=stamp)

    assert (first.name, second.name) == ("report_2026-11-20_1505.html", "report_2026-11-20_1505_2.html")
    assert second.read_text(encoding="utf-8") == "v1"
