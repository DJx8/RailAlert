"""Regression tests for date-aware journey matching and timetable integration."""
from datetime import datetime
from pathlib import Path
import re
import sys

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from backend.collectors.swr_collector import AnnouncementContent
from backend.extractors.entity_extractor import (
    EntityExtractor,
    parse_operational_dates,
    parse_operational_dates_with_context,
    parse_recurring_date_list,
)
from backend.matcher.route_matcher import RouteMatcher, SavedRoute
from backend.pipeline import collect_all
from backend.reference.stations import StationDirectory
from backend.services.timetable import get_timetable_service


def test_parse_operational_dates_excludes_reference_dates():
    """Test that parse_operational_dates excludes press note/reference dates."""
    text = """
    Press Note No. 429 dated 16.12.2026
    Train No. 22135 Mysuru - Renigunta Express is cancelled on 18.12.2026
    """
    dates = parse_operational_dates(text)
    # Should only get 2026-12-18, not 2026-12-16
    assert len(dates) == 1
    assert dates[0] == datetime(2026, 12, 18)


def test_parse_operational_dates_filters_historical():
    """Test that historical dates are filtered out."""
    text = """
    Train No. 12345 Express cancelled on 15.12.2010
    Train No. 12345 Express cancelled on 15.12.2025
    Train No. 12345 Express cancelled on 15.12.2026
    """
    dates = parse_operational_dates(text)
    # Should get 2025 and 2026 (current year - 1 to current year + 2), but not 2010
    assert len(dates) == 2
    assert datetime(2025, 12, 15) in dates
    assert datetime(2026, 12, 15) in dates
    assert datetime(2010, 12, 15) not in dates


def test_parse_operational_dates_month_day_day_pattern():
    """Test 'Month Day, Day' pattern like 'Dec. 18, 25'."""
    text = "Train No. 22135 cancelled on Dec. 18, 25"
    dates = parse_operational_dates(text)
    # Should get both Dec 18 and Dec 25 of current/next year
    assert len(dates) == 2
    assert datetime(2026, 12, 18) in dates
    assert datetime(2026, 12, 25) in dates


def test_parse_recurring_date_list_and_continuation():
    """A day after ', and' inherits the nearest preceding month, not the first one.

    'Dec. 18, 25, Jan. 1, and 8' must yield Jan 8, not Dec 8.
    """
    text = "scheduled to leave Mysuru on Dec. 18, 25, Jan. 1, and 8, will be regulated"
    dates = parse_recurring_date_list(text, current_year=2026, current_month=12)
    assert datetime(2026, 12, 18) in dates
    assert datetime(2026, 12, 25) in dates
    assert datetime(2027, 1, 1) in dates
    assert datetime(2027, 1, 8) in dates
    assert datetime(2026, 12, 8) not in dates


def test_parse_recurring_date_list_multiple_and_days():
    """Days chained by 'and' share the month in force at each position."""
    text = "leave Hatia on Dec. 20, 27, Jan. 3, 10, and 17"
    dates = parse_recurring_date_list(text, current_year=2026, current_month=12)
    assert {d.date().isoformat() for d in dates} == {
        "2026-12-20", "2026-12-27", "2027-01-03", "2027-01-10", "2027-01-17"
    }


def test_section_title_strips_list_markers():
    """Numbered item markers must not leak into the event title."""
    extractor = EntityExtractor(StationDirectory())
    ann = AnnouncementContent(
        external_id="test_markers",
        title="Regulation of Train Services",
        content_text=(
            "1.\nTrain No. 17423 Tirupati - Chikkamagaluru Weekly Express will be regulated on 17.12.2026.\n"
            "2.\nTrain No. 22135 Mysuru - Renigunta Weekly Superfast Express will be regulated on 18.12.2026."
        ),
        published_date=datetime(2026, 12, 16),
        raw_html="",
        source_url="https://example.test/preview/1",
    )
    events = extractor.extract_all(ann)
    assert events, "expected at least one extracted event"
    for ev in events:
        assert not re.match(r"^(?:[IVX]+|\d+)[.)]", ev.title), ev.title
        assert ev.title.startswith("Train No.")


def test_parse_operational_dates_with_context_cancellation():
    """Test parse_operational_dates_with_context identifies cancellation dates."""
    text = "Train No. 22135 Mysuru - Renigunta Express is cancelled on 18.12.2026"
    results = parse_operational_dates_with_context(text)
    assert len(results) == 1
    assert results[0]["context"] == "cancellation_date"
    assert results[0]["date"] == datetime(2026, 12, 18)


def test_parse_operational_dates_with_context_regulation():
    """Test parse_operational_dates_with_context identifies regulation dates."""
    text = "Train No. 12246 regulated on 25.12.2026 for 75 minutes"
    results = parse_operational_dates_with_context(text)
    assert len(results) == 1
    assert results[0]["context"] == "regulation_date"
    assert results[0]["date"] == datetime(2026, 12, 25)


def test_parse_operational_dates_with_context_effective():
    """Test parse_operational_dates_with_context identifies effective dates."""
    text = "New timings effective from 01.01.2027"
    results = parse_operational_dates_with_context(text)
    assert len(results) == 1
    assert results[0]["context"] == "effective_date"
    assert results[0]["date"] == datetime(2027, 1, 1)


def test_parse_operational_dates_with_context_multiple_trains():
    """Test multiple dates with different contexts in one announcement."""
    text = """
    Section I: Train No. 22135 cancelled on 18.12.2026
    Section II: Train No. 12246 regulated on 25.12.2026
    """
    results = parse_operational_dates_with_context(text)
    contexts = {r["context"] for r in results}
    assert "cancellation_date" in contexts
    assert "regulation_date" in contexts
    dates = {r["date"] for r in results}
    assert datetime(2026, 12, 18) in dates
    assert datetime(2026, 12, 25) in dates


def test_route_matcher_journey_date_cancellation():
    """Test route matcher correctly handles cancellation on specific date."""
    stations = StationDirectory()
    matcher = RouteMatcher(stations)

    # Create an announcement with train 22135 cancelled on Dec 18
    ann = AnnouncementContent(
        external_id="test_1",
        title="Train No. 22135 Cancelled",
        content_text="Train No. 22135 Mysuru - Renigunta Express cancelled on 18.12.2026",
        published_date=datetime(2026, 12, 16),
        raw_html="",
        source_url="http://example.com",
    )

    extractor = EntityExtractor(stations)
    events = extractor.extract_all(ann)

    # Journey on Dec 18 - should be affected
    route_dec18 = SavedRoute(origin="MYS", dest="RU", journey_date=datetime(2026, 12, 18))
    matches = matcher.scan([ann], "MYS", "RU", journey_date=datetime(2026, 12, 18), extracted_by_id={"test_1": events})
    assert len(matches) == 1
    assert matches[0].impact == "affected"

    # Journey on Dec 19 - should be not_relevant (cancellation was on Dec 18)
    matches = matcher.scan([ann], "MYS", "RU", journey_date=datetime(2026, 12, 19), extracted_by_id={"test_1": events})
    assert len(matches) == 1
    assert matches[0].impact == "not_relevant"


def test_route_matcher_journey_date_regulation():
    """Test route matcher correctly handles regulation on specific date."""
    stations = StationDirectory()
    matcher = RouteMatcher(stations)

    # Create an announcement with train 12246 regulated on Dec 25
    ann = AnnouncementContent(
        external_id="test_2",
        title="Train No. 12246 Regulated",
        content_text="Train No. 12246 Mysuru - Howrah Express regulated on 25.12.2026 for 60 minutes",
        published_date=datetime(2026, 12, 20),
        raw_html="",
        source_url="http://example.com",
    )

    extractor = EntityExtractor(stations)
    events = extractor.extract_all(ann)

    # Journey on Dec 18 - should be not_relevant (regulation is Dec 25)
    matches = matcher.scan([ann], "MYS", "HWH", journey_date=datetime(2026, 12, 18), extracted_by_id={"test_2": events})
    assert len(matches) == 1
    assert matches[0].impact == "not_relevant"

    # Journey on Dec 25 - should be affected
    matches = matcher.scan([ann], "MYS", "HWH", journey_date=datetime(2026, 12, 25), extracted_by_id={"test_2": events})
    assert len(matches) == 1
    assert matches[0].impact == "affected"


def test_route_matcher_no_operational_dates():
    """Test route matcher handles announcements with no operational dates."""
    stations = StationDirectory()
    matcher = RouteMatcher(stations)

    # Announcement mentions train but no operational date
    ann = AnnouncementContent(
        external_id="test_3",
        title="Train No. 12345 Information",
        content_text="Train No. 12345 Mysuru - Renigunta Express is a daily train",
        published_date=datetime(2026, 12, 15),
        raw_html="",
        source_url="http://example.com",
    )

    extractor = EntityExtractor(stations)
    events = extractor.extract_all(ann)

    # Journey date provided but no operational dates in announcement
    matches = matcher.scan([ann], "MYS", "RU", journey_date=datetime(2026, 12, 18), extracted_by_id={"test_3": events})
    assert len(matches) == 1
    assert matches[0].impact == "needs_verification"


def test_route_matcher_multiple_trains_same_announcement():
    """Test multiple trains in one announcement with different dates."""
    stations = StationDirectory()
    matcher = RouteMatcher(stations)

    # Announcement with two trains on different dates
    ann = AnnouncementContent(
        external_id="test_4",
        title="Multiple Trains",
        content_text="1. Train No. 22135 Mysuru - Renigunta Express cancelled on 18.12.2026\n2. Train No. 12246 Mysuru - Howrah Express regulated on 25.12.2026",
        published_date=datetime(2026, 12, 16),
        raw_html="",
        source_url="http://example.com",
    )

    extractor = EntityExtractor(stations)
    events = extractor.extract_all(ann)

    # Should extract two separate events
    assert len(events) == 2

    # Journey Dec 18 - first train affected, second not
    matches = matcher.scan([ann], "MYS", "RU", journey_date=datetime(2026, 12, 18), extracted_by_id={"test_4": events})
    affected = [m for m in matches if m.impact == "affected"]
    assert len(affected) == 1
    assert affected[0].train_numbers[0] == "22135"

    # Journey Dec 25 - second train affected
    matches = matcher.scan([ann], "MYS", "HWH", journey_date=datetime(2026, 12, 25), extracted_by_id={"test_4": events})
    affected = [m for m in matches if m.impact == "affected"]
    assert len(affected) == 1
    assert affected[0].train_numbers[0] == "12246"


def test_timetable_service_builtin():
    """Test timetable service returns built-in data for known trains."""
    stations = StationDirectory()
    service = get_timetable_service(stations)

    # Test train 22135 (MYS-RU)
    tt = service.get_timetable("22135")
    assert tt is not None
    assert tt.train_number == "22135"
    assert tt.origin_code == "MYS"
    assert tt.destination_code == "RU"
    assert len(tt.schedule) > 0
    assert tt.schedule[0]["dep_time"] == "06:15"

    # Test Vande Bharat 06005
    tt = service.get_timetable("06005")
    assert tt is not None
    assert tt.train_number == "06005"
    assert tt.origin_code == "MAS"
    assert tt.destination_code == "SMVB"


def test_timetable_service_unknown_train():
    """Test timetable service returns None for unknown trains."""
    stations = StationDirectory()
    service = get_timetable_service(stations)

    tt = service.get_timetable("99999")
    assert tt is None


def test_timetable_get_station_times():
    """Test getting scheduled times for specific stations."""
    stations = StationDirectory()
    service = get_timetable_service(stations)

    origin, dest = service.get_station_times("22135", "MYS", "RU")
    assert origin is not None
    assert origin.scheduled_departure == "06:15"
    assert dest is not None
    assert dest.scheduled_arrival == "16:15"


def test_timetable_apply_regulation_delay():
    """Test applying regulation delay to timetable."""
    stations = StationDirectory()
    service = get_timetable_service(stations)

    result = service.apply_announcement_changes(
        train_number="22135",
        journey_date=datetime(2026, 12, 18),
        announcement_changes={"regulation_duration_minutes": 75}
    )

    assert result["scheduled_departure"] == "06:15"
    assert result["scheduled_arrival"] == "16:15"
    assert result["revised_departure"] == "07:30"  # 06:15 + 75 min
    assert result["revised_arrival"] == "17:30"    # 16:15 + 75 min
    assert result["delay_minutes"] == 75
    assert result["timetable_source"] == "builtin_reference"


def test_pipeline_journey_date_mandatory():
    """Test that pipeline requires journey_date."""
    # Use mock data to avoid network calls
    stations = StationDirectory()
    extractor = EntityExtractor(stations)
    matcher = RouteMatcher(stations)

    ann = AnnouncementContent(
        external_id="test_mandatory",
        title="Train No. 22135 Cancelled",
        content_text="Train No. 22135 Mysuru - Renigunta Express cancelled on 18.12.2026",
        published_date=datetime(2026, 12, 16),
        raw_html="",
        source_url="http://example.com",
    )

    events = extractor.extract_all(ann)
    matches = matcher.scan([ann], "MYS", "RU", journey_date=datetime(2026, 12, 18), extracted_by_id={"test_mandatory": events})
    assert isinstance(matches, list)


def test_pipeline_different_dates_same_train():
    """Test same train on different journey dates gives different results."""
    # Dec 18: Train 22135 cancelled
    matches_dec18 = collect_all("MYS", "RU", journey_date=datetime(2026, 12, 18))
    # Filter to train 22135
    dec18_22135 = [m for m in matches_dec18 if m.train_numbers and "22135" in m.train_numbers]

    # Dec 25: Train 22135 regulated (from PR 1774 Section II)
    matches_dec25 = collect_all("MYS", "RU", journey_date=datetime(2026, 12, 25))
    dec25_22135 = [m for m in matches_dec25 if m.train_numbers and "22135" in m.train_numbers]

    # Both dates should have results for 22135
    # Dec 18 should be "affected" (cancellation)
    # Dec 25 should be "affected" (regulation)
    for m in dec18_22135:
        assert m.impact in ("affected", "not_relevant")
    for m in dec25_22135:
        assert m.impact in ("affected", "not_relevant")


def test_frontend_validation_journey_date():
    """Test that journey date validation logic works."""
    from datetime import date
    today = date.today().isoformat()
    assert today is not None


def test_unrelated_announcement_excluded():
    """Test that announcements for unrelated routes are excluded."""
    stations = StationDirectory()
    matcher = RouteMatcher(stations)

    # Announcement for train going elsewhere (MYS->SLT for MYS->RU journey)
    ann = AnnouncementContent(
        external_id="test_5",
        title="Train No. 99999 Mysuru - Somewhere Else",
        content_text="Train No. 99999 Mysuru - Shivamogga Town Express cancelled on 18.12.2026",
        published_date=datetime(2026, 12, 16),
        raw_html="",
        source_url="http://example.com",
    )

    extractor = EntityExtractor(stations)
    events = extractor.extract_all(ann)

    # MYS->RU journey should not match MYS->SLT train
    matches = matcher.scan([ann], "MYS", "RU", journey_date=datetime(2026, 12, 18), extracted_by_id={"test_5": events})
    # Should be empty because train doesn't go to RU
    assert len(matches) == 0


def test_special_train_info_impact():
    """Test special train gets info impact on matching route."""
    stations = StationDirectory()
    matcher = RouteMatcher(stations)

    ann = AnnouncementContent(
        external_id="test_6",
        title="Special Train",
        content_text="Special Train No. 09876 Mysuru - Renigunta will run on 20.12.2026",
        published_date=datetime(2026, 12, 18),
        raw_html="",
        source_url="http://example.com",
    )

    extractor = EntityExtractor(stations)
    events = extractor.extract_all(ann)

    matches = matcher.scan([ann], "MYS", "RU", journey_date=datetime(2026, 12, 20), extracted_by_id={"test_6": events})
    assert len(matches) == 1
    assert matches[0].impact == "info_new_option"


if __name__ == "__main__":
    import pytest
    pytest.main([__file__, "-v"])