import pytest

from stockfolio.updates.importer import UpdateTextImporter

UPDATE = """99:1 EQUITY:OPTIONS RATIO

1 POSITIONS

EXAMPLE CATEGORY - 2%
2% - $ABC @ $10

CASH: 98%"""


def test_splits_updates_by_date():
    """Each DATE: line starts an update; the same text always gives the same ids."""
    text = f"DATE: 2026-11-13\n\n{UPDATE}\n\nDATE: 2026-11-20\n\n{UPDATE.replace('$ABC', '$XYZ')}"

    updates = UpdateTextImporter().parse(text)

    assert [update.update_date.isoformat() for update in updates] == ["2026-11-13", "2026-11-20"]
    assert [update.content.splitlines()[0] for update in updates] == ["99:1 EQUITY:OPTIONS RATIO"] * 2
    assert {update.source for update in updates} == {"text"}
    assert updates[0].id != updates[1].id
    assert updates[0].id == UpdateTextImporter().parse(text)[0].id


def test_drops_text_before_header():
    """A title or mention above the header is removed, so the update gets the same id as without it."""
    update = UpdateTextImporter().parse(f"DATE: 2026-11-20\nWeekly update\n@everyone\n\n{UPDATE}")[0]
    plain = UpdateTextImporter().parse(f"date: 2026-11-20\n{UPDATE}")[0]

    assert update.content == UPDATE
    assert update.id == plain.id


@pytest.mark.parametrize("text, error", [
    (UPDATE, "DATE: YYYY-MM-DD"),
    (f"DATE: 2026-13-40\n{UPDATE}", "invalid date on line 1"),
    (f"DATE: 20.11.2026\n{UPDATE}", "invalid date on line 1"),
    ("DATE: 2026-11-20\nNot a portfolio update", "no recognized portfolio header"),
    (f"DATE: 2026-11-20\n\nDATE: 2026-11-27\n{UPDATE}", "missing update content for date 2026-11-20"),
    ("", "no updates found"),
])
def test_rejects_invalid_input(text, error):
    """Text without DATE:, a bad date, an update without the header, an empty update or an empty file stops the import."""
    with pytest.raises(ValueError, match=error):
        UpdateTextImporter().parse(text)


def test_reads_file_with_bom(tmp_path):
    """A file saved by Notepad with a byte order mark is read like any other."""
    path = tmp_path / "updates.txt"
    path.write_text(f"DATE: 2026-11-20\n{UPDATE}", encoding="utf-8-sig")
    assert len(UpdateTextImporter().read(path)) == 1
