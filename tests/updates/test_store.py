import json

import pytest

from stockfolio.updates.importer import UpdateTextImporter
from stockfolio.updates.records import RawUpdate
from stockfolio.updates.store import RawUpdateStore

UPDATE = "99:1 EQUITY:OPTIONS RATIO\n2% - $ABC @ $10\nCASH: 98%"


def test_adds_updates_once(tmp_path):
    """Importing the same two updates again adds nothing, and the file stays sorted by date."""
    store = RawUpdateStore(tmp_path / "updates" / "raw.jsonl")
    updates = UpdateTextImporter().parse(f"DATE: 2026-11-20\n{UPDATE}\nDATE: 2026-11-13\n{UPDATE}")

    assert store.add(updates) == 2
    assert store.add(updates) == 0
    assert [update.update_date.isoformat() for update in store.load()] == ["2026-11-13", "2026-11-20"]


def test_skips_reformatted_duplicate(tmp_path):
    """A stored update with Windows line endings and a mention matches the same update in bold from a text file."""
    path = tmp_path / "raw.jsonl"
    stored = {
        "id": "chat-123", "timestamp": "2026-11-20T12:34:56+00:00", "channel": "portfolio",
        "content": UPDATE.replace("\n", "\r\n") + "\r\n<@&123>",
    }
    path.write_text(json.dumps(stored) + "\n", encoding="utf-8")

    added = RawUpdateStore(path).add(UpdateTextImporter().parse(f"DATE: 2026-11-20\n**{UPDATE}**"))

    assert added == 0
    assert [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines()] == [stored]


def test_keeps_extra_fields(tmp_path):
    """Fields written by another importer survive adding an update; a numeric id is read as text."""
    path = tmp_path / "raw.jsonl"
    path.write_text(json.dumps({"id": 7, "timestamp": "2026-11-13T00:00:00+00:00", "content": "x",
                                "author": "someone"}) + "\n", encoding="utf-8")
    store = RawUpdateStore(path)

    store.add([RawUpdate("new", "2026-11-20T00:00:00+00:00", UPDATE, "text")])

    records = [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines()]
    assert records[0]["author"] == "someone"
    assert store.load()[0] == RawUpdate("7", "2026-11-13T00:00:00+00:00", "x")


@pytest.mark.parametrize("line, error", [
    ("{not json", "invalid JSON"),
    ('{"content": "x"}', "expected an object with id, timestamp and content"),
    ('{"id": "x", "timestamp": "2026-11-20T12:00:00Z"}', "expected an object with id, timestamp and content"),
    ('{"id": "x", "timestamp": "2026-11-20T12:00:00Z", "content": 123}', "content must be text"),
    ('{"id": "x", "timestamp": null, "content": "x"}', "timestamp must be ISO 8601 text with a UTC offset"),
    ('{"id": "x", "timestamp": "2026-11-20T12:00:00", "content": "x"}', "timestamp must be ISO 8601 text with a UTC offset"),
    ('{"id": "x", "timestamp": "not-a-date", "content": "x"}', "timestamp must be ISO 8601 text with a UTC offset"),
])
def test_rejects_invalid_lines(tmp_path, line, error):
    """Malformed JSON and invalid required fields are reported with the real line number."""
    path = tmp_path / "raw.jsonl"
    path.write_text("\n" + line + "\n", encoding="utf-8")
    with pytest.raises(ValueError, match=rf"raw\.jsonl:2: {error}"):
        RawUpdateStore(path).load()


def test_sorts_publication_times_with_different_offsets(tmp_path):
    store = RawUpdateStore(tmp_path / "raw.jsonl")
    late = RawUpdate("a-late", "2026-11-20T08:30:00-05:00", UPDATE)
    early = RawUpdate("z-early", "2026-11-20T12:00:00Z", UPDATE.replace("ABC", "XYZ"))

    store.add([late, early])

    assert [update.id for update in store.load()] == ["z-early", "a-late"]
