from datetime import datetime, timedelta, timezone

import pytest

from stockfolio.import_status import ImportStatusStore


def test_records_completed_import_times_in_utc_and_preserves_other_sources(tmp_path):
    store = ImportStatusStore(tmp_path / "import_status.json")
    store.record_completed("broker", datetime(2026, 11, 28, 12, 30, tzinfo=timezone(timedelta(hours=2))))
    store.record_completed("prices", datetime(2026, 11, 29, 9, 15, tzinfo=timezone.utc))

    assert store.load() == {
        "broker": datetime(2026, 11, 28, 10, 30, tzinfo=timezone.utc),
        "prices": datetime(2026, 11, 29, 9, 15, tzinfo=timezone.utc),
    }


@pytest.mark.parametrize("content, error", [
    ("[]", "must be a JSON object"),
    ('{"broker":"2026-11-28T12:30:00"}', "must include a UTC offset"),
    ('{"unknown":"2026-11-28T12:30:00+00:00"}', "invalid import status entry"),
])
def test_rejects_invalid_import_status(tmp_path, content, error):
    path = tmp_path / "import_status.json"
    path.write_text(content, encoding="utf-8")

    with pytest.raises(ValueError, match=error):
        ImportStatusStore(path).load()


def test_rejects_unknown_source(tmp_path):
    with pytest.raises(ValueError, match="Unknown import source"):
        ImportStatusStore(tmp_path / "import_status.json").record_completed("other")
