import pytest

from stockfolio.updates.records import RawUpdate
from stockfolio.updates.parser import UpdateParser

UPDATE = """**99:1 EQUITY:OPTIONS RATIO** <@&123>
5 POSITIONS
LISTING FORMAT: weight - ticker @ cost basis
CHIPS - 30%
20% - $ABC* @ $10 (NEW)
10% - $XYZ @ $5.50 + Aug '26 $4C @$0.90 and $5C @$0.60
SOFTWARE
8% - $OPT (options only) Jan '27 $40C @$3.10
Negligible - $TINY @ $1
HEDGES: $IDX Dec '26 $500P @$9.80 - 2%
something unknown here
CASH: -3%
footer after cash is ignored"""


def tracked_update(content: str, day: str = "2026-11-20", update_id: str = "m1") -> RawUpdate:
    """Return a tracked update with `content` published at noon UTC on `day`."""
    return RawUpdate(update_id, f"{day}T12:00:00+00:00", content)


def test_parses_full_update():
    """
    An update with bold text, a mention, every position style and a footer: categories with and without a weight,
    core and new markers, options kept as text, "Negligible" as 0, a hedge, negative cash and one unknown line.
    """
    snapshot, unparsed = UpdateParser().parse(tracked_update(UPDATE))
    positions = {position.ticker: position for _, position in snapshot.get_positions()}

    assert (snapshot.equity_pct, snapshot.options_pct, snapshot.positions_count) == (99, 1, 5)
    assert snapshot.cash_pct == -3.0
    assert [(c.name, c.weight_pct) for c in snapshot.categories] == [
        ("CHIPS", 30.0), ("SOFTWARE", None), ("HEDGES", None),
    ]
    assert unparsed == ("something unknown here",)

    abc = positions["ABC"]
    assert (abc.weight_pct, abc.is_core, abc.is_new, abc.share_cost_basis, abc.options) == (20.0, True, True, 10.0, ())
    assert positions["XYZ"].share_cost_basis == 5.5
    assert positions["XYZ"].options == ("Aug '26 $4C @$0.90", "$5C @$0.60")
    assert positions["OPT"].options_only
    assert positions["OPT"].options == ("Jan '27 $40C @$3.10",)
    assert positions["TINY"].weight_pct == 0.0
    assert positions["IDX"].weight_pct == 2.0
    assert positions["IDX"].options == ("Dec '26 $500P @$9.80",)
    assert snapshot.invested_pct == 40.0


def test_parses_ranges_and_legacy_format():
    """A range counts as its midpoint; older updates put the cost after " - " and mark core with "- Core"."""
    content = (
        "91:9 - EQUITY:OPTIONS RATIO\n"
        "CORE HOLDINGS (details)\n"
        "12-13%: $ABC* - $10.00\n"
        "1-2%: $XYZ - Core (+ $5C Dec '26) - $20.00\n"
        "Cash: 5%"
    )
    snapshot, unparsed = UpdateParser().parse(tracked_update(content))
    abc, xyz = [position for _, position in snapshot.get_positions()]

    assert unparsed == ()
    assert (abc.weight_pct, abc.share_cost_basis, abc.is_core) == (12.5, 10.0, True)
    assert (xyz.weight_pct, xyz.share_cost_basis, xyz.is_core) == (1.5, 20.0, True)
    assert xyz.options == ("$5C Dec '26",)


def test_ignores_non_portfolio_text():
    """Text whose first line is not the EQUITY:OPTIONS header is not a portfolio update, also when bold."""
    assert UpdateParser().parse(tracked_update("Just a comment")) is None
    assert UpdateParser().parse(tracked_update("")) is None
    assert UpdateParser.has_header("**95:5 EQUITY:OPTIONS RATIO**")
    assert not UpdateParser.has_header("95% equity")


def test_parse_all_sorts_by_date():
    """Updates come back oldest first and texts without the header are left out."""
    updates = [tracked_update(UPDATE, "2026-11-20", "b"), tracked_update("hello", "2026-11-19"), tracked_update(UPDATE, "2026-11-13", "a")]
    results = UpdateParser().build_snapshots(updates)
    assert [snapshot.update_id for snapshot, _ in results] == ["a", "b"]


def test_cost_with_thousands_separator():
    """A share cost like "$1,250.00" is 1250, in both the "@" and the older " - " format."""
    content = "99:1 EQUITY:OPTIONS RATIO\n10% - $BIG @ $1,250.00\n5% - $OLD - $2,100\nCASH: 85%"
    snapshot, _ = UpdateParser().parse(tracked_update(content))
    big, old = [position for _, position in snapshot.get_positions()]
    assert (big.share_cost_basis, old.share_cost_basis) == (1250.0, 2100.0)


def test_cash_with_dash():
    """"CASH - 5%" is the cash line, not a category named CASH."""
    snapshot, _ = UpdateParser().parse(tracked_update("99:1 EQUITY:OPTIONS RATIO\n5% - $ABC\nCASH - 5%"))
    assert snapshot.cash_pct == 5.0
    assert [category.name for category in snapshot.categories] == [None]


@pytest.mark.parametrize("line", [
    "10% - $BRK-B @ $400",
    "10% - $ABCDEFG @ $10",
    "10% - $ABC1 @ $10",
    "HEDGES: $123 Dec '26 $500P @$9.80 - 2%",
])
def test_warns_instead_of_truncating_or_dropping_positions(line):
    snapshot, warnings = UpdateParser().parse(tracked_update(f"99:1 EQUITY:OPTIONS RATIO\n{line}\nCASH: 90%"))

    assert list(snapshot.get_positions()) == []
    assert warnings == (line,)


def test_keeps_supported_tickers_without_spaces_before_costs_or_markers():
    snapshot, warnings = UpdateParser().parse(tracked_update(
        "99:1 EQUITY:OPTIONS RATIO\n10% - $BRK.B@$10\n5% - $ABC*(NEW)\nCASH: 85%",
    ))
    positions = [position for _, position in snapshot.get_positions()]

    assert warnings == ()
    assert positions[0].ticker == "BRK.B" and positions[0].share_cost_basis == 10
    assert positions[1].ticker == "ABC" and positions[1].is_core and positions[1].is_new


@pytest.mark.parametrize("first_time, second_time", [
    ("2026-11-20T12:00:00Z", "2026-11-20T08:30:00-05:00"),
    ("2026-11-20T12:00:00Z", "2026-11-20T12:00:00Z"),
])
def test_same_day_updates_follow_time_then_input_order(first_time, second_time):
    updates = [RawUpdate("z-first", first_time, UPDATE), RawUpdate("a-second", second_time, UPDATE)]

    snapshots = UpdateParser().build_snapshots(updates)

    assert [snapshot.update_id for snapshot, _ in snapshots] == ["z-first", "a-second"]
