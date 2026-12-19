"""Route matcher: find which announcements affect a user’s saved route.

Implements RailOne-style matching:
- If user wants KJM → TCR, expand each boarding station to nearby ones
- Announcement affects route if *any* train mentioned stops at any expanded station
- Works for any pair, not just Bengaluru ↔ Thrissur.
"""
from __future__ import annotations

import re
import sys
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Optional

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from backend.collectors.swr_collector import AnnouncementContent
from backend.reference.stations import Station, StationDirectory


@dataclass
class SavedRoute:
    """A route the user wants to monitor."""
    origin: str  # user input (station name or code)
    dest: str
    journey_date: Optional[datetime] = None
    include_nearby: bool = True
    nearby_radius_km: float = 25.0


IMPACT_AFFECTED = "affected"
IMPACT_POTENTIALLY_AFFECTED = "potentially_affected"
IMPACT_NOT_RELEVANT = "not_relevant"
IMPACT_NEEDS_VERIFICATION = "needs_verification"
IMPACT_INFO = "info_new_option"

EVENT_BADGE = {
    "cancellation": "CANCELLATION",
    "partial_cancellation": "PARTIAL CANCELLATION",
    "diversion": "DIVERSION",
    "rescheduling": "RESCHEDULING",
    "regulation": "REGULATION",
    "extension": "EXTENDED",
    "change_of_terminal": "TERMINAL CHANGE",
    "stoppage": "ADDITIONAL STOPPAGE",
    "special": "SPECIAL TRAIN",
    "new_train": "NEW TRAIN",
    "timings": "TIMETABLE REVISION",
    "coach": "ADDITIONAL COACH",
}


@dataclass
class MatchResult:
    announcement: AnnouncementContent
    reason: str
    matched_station: str
    matched_code: str
    impact: str = IMPACT_NEEDS_VERIFICATION
    event_type: str = "other"
    title: str = ""
    train_numbers: list = None
    train_category: Optional[str] = None
    train_name: Optional[str] = None
    origin_code: Optional[str] = None
    destination_code: Optional[str] = None
    stations: list = None
    station_names: list = None
    dates: list = None
    times: list = None
    is_one_way: bool = False
    confidence: float = 0.0
    provenance: dict = None
    route_text: str = ""
    # Regulation-specific fields
    regulation_duration_minutes: Optional[int] = None
    regulation_details: Optional[str] = None
    regulation_reason: Optional[str] = None
    # Timetable fields
    scheduled_departure: Optional[str] = None
    scheduled_arrival: Optional[str] = None
    revised_departure: Optional[str] = None
    revised_arrival: Optional[str] = None
    delay_minutes: Optional[int] = None
    timetable_source: Optional[str] = None
    timetable_retrieved_at: Optional[str] = None
    journey_date: Optional[str] = None

    def __post_init__(self):
        if self.train_numbers is None:
            self.train_numbers = []
        if self.stations is None:
            self.stations = []
        if self.station_names is None:
            self.station_names = []
        if self.dates is None:
            self.dates = []
        if self.times is None:
            self.times = []
        if self.provenance is None:
            self.provenance = {}


class RouteMatcher:
    def __init__(self, stations: StationDirectory | None = None):
        self.stations = stations or StationDirectory()

    def _expand(self, code: str) -> set[str]:
        """Return the station itself plus geographical neighbours."""
        expanded = {code}
        if self.stations.is_known(code):
            expanded |= self.stations.nearby_codes(code, 25.0)
        return expanded

    def _extract_stops(self, announcement: AnnouncementContent) -> set[str]:
        """Find station codes in announcement via word-codes and name patterns."""
        # Check both title and content_text for comprehensive extraction
        text = announcement.title
        if hasattr(announcement, 'content_text') and announcement.content_text:
            text = f"{announcement.title} {announcement.content_text}"
        codes = set()

        # Strategy 1: uppercase station codes as standalone words (min 2 letters to avoid false positives)
        word_pattern = re.compile(r'\b([A-Z]{2,5}[0-9]{0,2})\b')
        for m in word_pattern.finditer(text):
            code = m.group(1)
            st = self.stations.get(code)
            if st:
                codes.add(code)

        # Strategy 2: resolve common station aliases/names found in text
        cand = re.findall(r'\b([A-Z][a-z]+(?:\s+[A-Z][a-z]+){0,3})\b', text)
        for name in cand:
            st = self.stations.resolve(name)
            if st and st.code not in codes:
                codes.add(st.code)

        # Strategy 3: "between X and Y" / "from X to Y" patterns
        for m in re.finditer(r'\bbetween\s+(.+?)\s+(?:and|&)\s+(.+?)(?:\s|$|\.)', text, re.I):
            for part in m.groups():
                st = self.stations.resolve(part.strip())
                if st:
                    codes.add(st.code)

        return codes

    def _classify_impact(
        self,
        route: SavedRoute,
        origin_st,
        dest_st,
        ev,
        stops: set,
        origin_expanded: set,
        dest_expanded: set,
    ) -> tuple[Optional[str], str, str, str]:
        """Return (impact, reason, matched_station, matched_code) or entirely None.

        Matching logic:
        - ONLY match if the train's operational route (origin→dest) actually covers the user's journey
        - Train must run from (expanded) user origin to (expanded) user destination
        - Don't match just because train touches one endpoint or passes through intermediate stations

        Date-aware classification:
        - affected: Confirmed operational impact on the selected journey date
        - potentially_affected: Strong indication of impact, but some information is missing
        - not_relevant: The event does not apply to the selected journey date
        - needs_verification: The available source information is insufficient or conflicting
        """
        ev_origin = getattr(ev, "origin_code", None)
        ev_dest = getattr(ev, "destination_code", None)
        etype = getattr(ev, "event_type", "other")

        # Check if train's route covers the user's journey
        # User journey: origin_expanded → dest_expanded
        # Train route: ev_origin → ev_dest
        # Match if train runs from user origin area to user dest area (either direction)
        train_covers_journey = False
        if ev_origin and ev_dest:
            train_covers_journey = (
                (ev_origin in origin_expanded and ev_dest in dest_expanded)
                or (ev_origin in dest_expanded and ev_dest in origin_expanded)
            )

        # Date check: if the user gave a journey date and the announcement
        # lists specific dates, check if they include it
        journey_date = route.journey_date
        ev_dates = getattr(ev, "dates", []) or []
        date_matches = True
        date_info = ""
        if journey_date and ev_dates:
            jd = journey_date.date() if hasattr(journey_date, "date") else journey_date
            ev_date_set = {d.date() for d in ev_dates}
            if jd in ev_date_set:
                date_matches = True
                date_info = " (journey date matches)"
            else:
                date_matches = False
                date_info = " (journey date does not match operational dates)"
        elif journey_date and not ev_dates:
            # Journey date provided but no operational dates in announcement
            date_matches = False
            date_info = " (no operational dates in announcement)"

        if train_covers_journey:
            # Train runs the exact route the user cares about
            if etype in ("cancellation", "partial_cancellation"):
                if date_matches:
                    impact = IMPACT_AFFECTED
                    reason = "Journey affected — Cancellation" + date_info
                else:
                    impact = IMPACT_NOT_RELEVANT
                    reason = "Cancellation applies to different date(s)" + date_info
            elif etype == "diversion":
                if date_matches:
                    impact = IMPACT_AFFECTED
                    reason = "Journey affected — Diversion, check if your stations are skipped" + date_info
                else:
                    impact = IMPACT_NOT_RELEVANT
                    reason = "Diversion applies to different date(s)" + date_info
            elif etype in ("rescheduling", "regulation", "timings"):
                if date_matches:
                    impact = IMPACT_AFFECTED
                    reason = "Journey affected — Timing change" + date_info
                else:
                    impact = IMPACT_NOT_RELEVANT
                    reason = "Timing change applies to different date(s)" + date_info
            elif etype in ("special", "new_train"):
                if date_matches:
                    impact = IMPACT_INFO
                    reason = "Additional service operating on your journey date" + date_info
                else:
                    impact = IMPACT_INFO
                    reason = "Additional service on your route (check dates)" + date_info
            elif etype == "stoppage":
                if date_matches:
                    impact = IMPACT_POTENTIALLY_AFFECTED
                    reason = "Additional stoppage may help your journey" + date_info
                else:
                    impact = IMPACT_NOT_RELEVANT
                    reason = "Stoppage change applies to different date(s)" + date_info
            else:
                # Unknown/other event type
                if date_matches:
                    impact = IMPACT_NEEDS_VERIFICATION
                    reason = "Announcement on your route and date — verify details" + date_info
                else:
                    impact = IMPACT_NEEDS_VERIFICATION
                    reason = "Announcement on your route but date unclear" + date_info
            return impact, reason, dest_st.name, dest_st.code

        # NO MATCH: Train doesn't run the user's journey
        # Don't match on:
        # - Train touches one endpoint but goes elsewhere (e.g., MYS→SLT for MYS→RU journey)
        # - Train passes through intermediate stations
        # - Train shares a station name with user's endpoint but different route
        return None

    def matches(self, route: SavedRoute, announcement: AnnouncementContent, extracted=None) -> Optional[MatchResult]:
        """Return MatchResult if announcement may affect the route, else None."""
        origin_st = self.stations.resolve(route.origin)
        dest_st = self.stations.resolve(route.dest)
        if not origin_st or not dest_st:
            return None

        origin_expanded = {origin_st.code}
        dest_expanded = {dest_st.code}
        if route.include_nearby:
            origin_expanded |= self.stations.nearby_codes(origin_st.code, route.nearby_radius_km)
            dest_expanded |= self.stations.nearby_codes(dest_st.code, route.nearby_radius_km)

        if extracted is not None:
            stops = set(extracted.stations or [])
        else:
            stops = self._extract_stops(announcement)
        if not stops and extracted is None:
            return None

        verdict = self._classify_impact(route, origin_st, dest_st, extracted, stops, origin_expanded, dest_expanded)
        if verdict is None:
            return None
        impact, reason, matched_station, matched_code = verdict

        ev = extracted
        return MatchResult(
            announcement=announcement,
            reason=reason,
            matched_station=matched_station,
            matched_code=matched_code,
            impact=impact,
            event_type=getattr(ev, "event_type", "other") if ev else "other",
            title=getattr(ev, "title", "") if ev else "",
            train_numbers=list(getattr(ev, "train_numbers", []) or []) if ev else [],
            train_category=getattr(ev, "train_category", None) if ev else None,
            train_name=getattr(ev, "train_name", None) if ev else None,
            origin_code=getattr(ev, "origin_code", None) if ev else None,
            destination_code=getattr(ev, "destination_code", None) if ev else None,
            stations=list(getattr(ev, "stations", []) or []) if ev else list(stops),
            station_names=list(getattr(ev, "station_names", []) or []) if ev else [],
            dates=[d.isoformat() for d in (getattr(ev, "dates", []) or [])] if ev else [],
            times=list(getattr(ev, "times", []) or []) if ev else [],
            is_one_way=bool(getattr(ev, "is_one_way", False)) if ev else False,
            confidence=float(getattr(ev, "confidence", 0.0)) if ev else 0.0,
            provenance=dict(getattr(ev, "provenance", {}) or {}) if ev else {},
            route_text=getattr(ev, "route_text", "") if ev else "",
            regulation_duration_minutes=getattr(ev, "regulation_duration_minutes", None) if ev else None,
            regulation_details=getattr(ev, "regulation_details", None) if ev else None,
            regulation_reason=getattr(ev, "regulation_reason", None) if ev else None,
        )

    def scan(
        self,
        announcements: list[AnnouncementContent],
        origin: str,
        dest: str,
        journey_date: Optional[datetime] = None,
        extracted_by_id: Optional[dict] = None,
    ) -> list[MatchResult]:
        """Scan announcements for matches to the given route.

        Each announcement may have multiple extracted events (one per train).
        We process each event independently and create separate matches.
        """
        route = SavedRoute(origin=origin, dest=dest, journey_date=journey_date)
        results = []
        for ann in announcements:
            # Get all extracted events for this announcement (now a list)
            extracted_list = None
            if extracted_by_id is not None:
                extracted_list = extracted_by_id.get(ann.external_id)

            # Handle single event (backward compatibility) or list of events
            events_to_process = []
            if extracted_list is None:
                events_to_process = [None]
            elif isinstance(extracted_list, list):
                events_to_process = extracted_list if extracted_list else [None]
            else:
                # Single event object (old format)
                events_to_process = [extracted_list]

            for extracted in events_to_process:
                match = self.matches(route, ann, extracted=extracted)
                if match:
                    results.append(match)

        _order = {IMPACT_AFFECTED: 0, IMPACT_POTENTIALLY_AFFECTED: 1, IMPACT_INFO: 2, IMPACT_NEEDS_VERIFICATION: 3, IMPACT_NOT_RELEVANT: 4}
        results.sort(key=lambda m: _order.get(m.impact, 9))
        return results