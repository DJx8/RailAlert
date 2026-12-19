"""End-to-end pipeline: collect announcements, extract entities, match routes.

Usage:
    python -m backend.pipeline "KJM" "TCR"  # Check KJM→TCR route
    python -m backend.pipeline "SBC" "CNJ"  # SBC→CNJ route
"""
from __future__ import annotations

import json
import sqlite3
import sys
from datetime import datetime
from pathlib import Path
from typing import Optional

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from backend.collectors.swr_collector import collect_all as swr_collect, AnnouncementContent as SWRAnn
from backend.collectors.sr_collector import collect_all as sr_collect, SRAnnouncementContent
from backend.extractors.entity_extractor import EntityExtractor
from backend.matcher.route_matcher import RouteMatcher, MatchResult, SavedRoute
from backend.models import Announcement, RailwayEvent, Station
from backend.reference.stations import StationDirectory
from backend.services.timetable import get_timetable_service, TimetableService

DB_PATH = Path(__file__).resolve().parent.parent / "data" / "railalert.db"


def get_db_connection() -> sqlite3.Connection:
    conn = sqlite3.connect(str(DB_PATH))
    conn.row_factory = sqlite3.Row
    return conn


def save_announcement(conn, source_id: int, ann: AnnouncementContent | SRAnnouncementContent) -> int:
    cur = conn.cursor()
    cur.execute(
        "INSERT OR IGNORE INTO announcements (source_id, external_id, title, url, published_at, raw_html) VALUES (?,?,?,?,?,?)",
        (source_id, ann.external_id, ann.title, ann.source_url, ann.published_date, ann.raw_html),
    )
    return cur.lastrowid or cur.execute("SELECT id FROM announcements WHERE external_id=?", (ann.external_id,)).fetchone()[0]


def save_event(conn, announcement_id: int, event) -> None:
    """Persist an ExtractedEvent (or legacy RailwayEvent) as a railway_events row."""
    try:
        train_number = event.train_numbers[0] if getattr(event, "train_numbers", None) else None
    except Exception:
        train_number = getattr(event, "train_number", None)
    journey_date = event.dates[0] if getattr(event, "dates", None) else getattr(event, "journey_date", None)
    conn.execute(
        "INSERT INTO railway_events (announcement_id, train_number, event_type, journey_date, affected_stations, details, confidence) VALUES (?,?,?,?,?,?,?)",
        (announcement_id, train_number,
         getattr(event, "event_type", "other"), journey_date,
         json.dumps(getattr(event, "stations", []) or []),
         getattr(event, "route_text", "") or getattr(event, "details", ""),
         getattr(event, "confidence", 0.0)),
    )
    conn.commit()


def ensure_tables():
    """Run migrations if railway_events table doesn't exist."""
    conn = get_db_connection()
    try:
        conn.execute("CREATE TABLE IF NOT EXISTS railway_events (")
    except:
        pass
    conn.close()


def enrich_with_timetable(matches: list[MatchResult], journey_date: Optional[datetime], timetable_service: TimetableService) -> list[MatchResult]:
    """Enrich match results with timetable information.

    For each match with a train number, retrieves scheduled times and
    applies any announcement changes (regulation delays, rescheduling, etc.).
    """
    for m in matches:
        # Use first train number for timetable lookup
        train_numbers = getattr(m, "train_numbers", []) or []
        if not train_numbers:
            continue

        train_number = train_numbers[0]
        origin_code = getattr(m, "origin_code", None)
        destination_code = getattr(m, "destination_code", None)

        if not origin_code or not destination_code:
            continue

        # Prepare announcement changes dict
        announcement_changes = {
            "regulation_duration_minutes": getattr(m, "regulation_duration_minutes", None),
            "regulation_details": getattr(m, "regulation_details", None),
            "regulation_reason": getattr(m, "regulation_reason", None),
        }

        # Apply timetable data
        timetable_result = timetable_service.apply_announcement_changes(
            train_number=train_number,
            journey_date=journey_date or datetime.now(),
            announcement_changes=announcement_changes,
        )

        # Attach timetable fields to match result
        m.scheduled_departure = timetable_result.get("scheduled_departure")
        m.scheduled_arrival = timetable_result.get("scheduled_arrival")
        m.revised_departure = timetable_result.get("revised_departure")
        m.revised_arrival = timetable_result.get("revised_arrival")
        m.delay_minutes = timetable_result.get("delay_minutes")
        m.timetable_source = timetable_result.get("timetable_source")
        m.timetable_retrieved_at = timetable_result.get("timetable_retrieved_at")

    return matches


def collect_all(
    origin: str,
    dest: str,
    journey_date: Optional[datetime] = None,
    include_nearby: bool = True,
    radius_km: float = 25.0,
) -> list[MatchResult]:
    """Full pipeline: collect from both sources, extract, match, return results."""
    ensure_tables()

    # 1. Collect
    all_ads: list[AnnouncementContent | SRAnnouncementContent] = []
    all_ads.extend(swr_collect(limit=3))
    all_ads.extend(sr_collect(limit=3))

    if not all_ads:
        return []

    # 2. Extract structured entities (per-train)
    stations_dir = StationDirectory()
    extractor = EntityExtractor(stations_dir)
    extracted_by_id: dict[str, list] = {}
    for ann in all_ads:
        try:
            extracted_by_id[ann.external_id] = extractor.extract_all(ann)
        except Exception:
            extracted_by_id[ann.external_id] = None

    # 3. Match against the saved route using extracted events
    matcher = RouteMatcher(stations_dir)
    matches = matcher.scan(all_ads, origin, dest, journey_date, extracted_by_id=extracted_by_id)

    # 4. Enrich with timetable data
    timetable_service = get_timetable_service(stations_dir)
    matches = enrich_with_timetable(matches, journey_date, timetable_service)

    return matches


def main():
    if len(sys.argv) < 3:
        print("Usage: python -m backend.pipeline <origin> <dest> [radius_km]")
        print("Example: python -m backend.pipeline 'KJM' 'TCR'")
        sys.exit(1)

    origin = sys.argv[1]
    dest = sys.argv[2]
    radius = float(sys.argv[3]) if len(sys.argv) > 3 else 25.0

    print(f"Scanning for announcements affecting route {origin} -> {dest} (+/-{radius}km)...\n")

    matches = collect_all(origin, dest, radius_km=radius)

    if not matches:
        print("No matching announcements found in recent SWR/SR releases.")
        return

    for m in matches:
        ann = m.announcement
        print(f"[{ann.external_id}] {ann.title[:80]}")
        print(f"  Matched: {m.matched_station} ({m.matched_code})")
        print(f"  Reason: {m.reason}")
        print(f"  URL: {ann.source_url}")
        print()


if __name__ == "__main__":
    main()