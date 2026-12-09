from datetime import date

from src.strategies.defensive_carry.config import load_config
from src.strategies.defensive_carry.published_dividends import PUBLISHED_FILE, load_published, merge_ex_dates
from src.strategies.defensive_carry.risk import ex_dividend_blocked


def test_the_committed_schedule_covers_every_sleeve_fund_on_the_issuers_december_date():
    published = load_published()
    sleeve = load_config().sleeve_symbols
    assert set(published) == set(sleeve)
    assert all(days == [date(2026, 12, 21)] for days in published.values())
    assert "ssga.com" in PUBLISHED_FILE.read_text()


def test_on_friday_the_18th_the_sleeve_steps_aside_for_monday_with_an_empty_feed():
    sleeve = list(load_config().sleeve_symbols)
    today = date(2026, 12, 18)
    merged, added = merge_ex_dates({}, load_published(), sleeve, date(2026, 12, 13), date(2027, 1, 7))
    assert set(added) == set(sleeve)
    assert ex_dividend_blocked(merged, next_session=date(2026, 12, 21)) == set(sleeve)
    assert ex_dividend_blocked(merged, next_session=today) == set()


def test_feed_dates_are_kept_and_a_nearby_feed_date_replaces_the_published_one():
    merged, added = merge_ex_dates(
        {"XLK": [date(2026, 12, 22)], "XLF": [date(2026, 11, 1)]},
        {"XLK": [date(2026, 12, 21)], "XLF": [date(2026, 12, 21)]},
        ["XLK", "XLF", "XLP"], date(2026, 12, 1), date(2026, 12, 31),
    )
    assert merged["XLK"] == [date(2026, 12, 22)] and "XLK" not in added
    assert merged["XLF"] == [date(2026, 11, 1), date(2026, 12, 21)] and added["XLF"] == [date(2026, 12, 21)]
    assert merged["XLP"] == []


def test_published_dates_outside_the_window_are_ignored(tmp_path):
    missing = load_published(tmp_path / "none.json")
    assert missing == {}
    merged, added = merge_ex_dates({}, {"XLK": [date(2027, 3, 22)]}, ["XLK"], date(2026, 12, 1), date(2026, 12, 31))
    assert merged == {"XLK": []} and added == {}
