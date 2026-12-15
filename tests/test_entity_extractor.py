"""Unit tests for Entity Extractor."""
from datetime import datetime
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from backend.collectors.swr_collector import AnnouncementContent
from backend.extractors.entity_extractor import (
    EntityExtractor,
    parse_dates,
    parse_train_numbers,
    detect_event_type,
)
from backend.reference.stations import StationDirectory


def test_parse_train_numbers_pair():
    text = "Train No. 20657/20658 Mangaluru Central - Kollam Special"
    nums = parse_train_numbers(text)
    assert nums == ["20657", "20658"]


def test_parse_train_numbers_single():
    text = "Train No. 12678 Intercity Express delayed by 30 mins"
    nums = parse_train_numbers(text)
    assert nums == ["12678"]


def test_parse_dates_numeric():
    text = "Runs on 27.12.2026 and 28-12-2026"
    dates = parse_dates(text)
    assert len(dates) == 2
    assert dates[0] == datetime(2026, 12, 27)
    assert dates[1] == datetime(2026, 12, 28)


def test_parse_dates_month_name():
    text = "Effective from 15 Jan 2027 to 20 Feb 2027"
    dates = parse_dates(text)
    assert len(dates) == 2
    assert dates[0] == datetime(2027, 1, 15)
    assert dates[1] == datetime(2027, 2, 20)


def test_detect_event_type():
    etype, conf = detect_event_type("Cancellation of Train Services due to maintenance")
    assert etype == "cancellation"
    assert conf >= 0.7

    etype, conf = detect_event_type("Special Trains between Hubballi and Kollam")
    assert etype == "special"
    assert conf >= 0.7


def test_entity_extractor_full():
    directory = StationDirectory()
    extractor = EntityExtractor(directory)

    ann = AnnouncementContent(
        external_id="test_1",
        title="Special Trains between SMVT Bengaluru and Kollam",
        content_text="Train No. 20657/20658 Mangaluru Central - Kollam Special will run via SMVT Bengaluru on 27.12.2026.",
        published_date=datetime(2026, 12, 25),
        raw_html="",
        source_url="http://example.com",
    )

    ev = extractor.extract(ann)
    assert "20657" in ev.train_numbers
    assert "20658" in ev.train_numbers
    assert ev.event_type == "special"
    assert len(ev.dates) == 1
    assert ev.dates[0] == datetime(2026, 12, 27)
    # SBC or SMVB station code resolved
    assert len(ev.stations) > 0
