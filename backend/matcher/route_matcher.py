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
IMPACT_POTENTIAL = "potentially_affected"
IMPACT_INFO = "info_new_option"
IMPACT_UNCERTAIN = "needs_verification"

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
    impact: str = IMPACT_UNCERTAIN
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
        """Return (impact, reason, matched_station, matched_code) or entirely None."""
        ev_origin = getattr(ev, "origin_code", None)
        ev_dest = getattr(ev, "destination_code", None)
        etype = getattr(ev, "event_type", "other")

        route_codes = {c for c in [ev_origin, ev_dest] if c}
        route_near_origin = bool(route_codes & origin_expanded)
        route_near_dest = bool(route_codes & dest_expanded)
        stops_near_origin = bool(stops & origin_expanded)
        stops_near_dest = bool(stops & dest_expanded)

        # Date check: if the user gave a journey date and the announcement
        # lists specific dates that don't include it, downgrade confidence.
        date_mismatch = False
        journey_date = route.journey_date
        ev_dates = getattr(ev, "dates", []) or []
        if journey_date and ev_dates:
            jd = journey_date.date() if hasattr(journey_date, "date") else journey_date
            if jd not in {d.date() for d in ev_dates}:
                date_mismatch = True

        # 1) Direct route match: train runs between (expanded) origin and dest.
        if ev_origin and ev_dest:
            direct = (
                (ev_origin in origin_expanded and ev_dest in dest_expanded)
                or (ev_origin in dest_expanded and ev_dest in origin_expanded)
            )
            if direct:
                if etype in ("cancellation", "partial_cancellation"):
                    impact = IMPACT_AFFECTED
                    reason = "Journey affected — Cancellation" + (" (different date)" if date_mismatch else "")
                elif etype == "diversion":
                    impact = IMPACT_AFFECTED
                    reason = "Journey affected — Diversion, check if your stations are skipped"
                elif etype in ("rescheduling", "regulation", "timings"):
                    impact = IMPACT_AFFECTED
                    reason = "Journey affected — Timing change"
                elif etype in ("special", "new_train"):
                    impact = IMPACT_INFO
                    reason = "Potentially useful additional service on your route"
                elif etype == "stoppage":
                    impact = IMPACT_POTENTIAL
                    reason = "Additional stoppage may help your journey"
                else:
                    impact = IMPACT_UNCERTAIN
                    reason = "Train on your route has an announcement — verify details"
                return impact, reason, dest_st.name, dest_st.code

        # 2) Endpoint-only touch: train touches one end but not the other.
        if stops_near_origin or stops_near_dest:
            if etype in ("cancellation", "partial_cancellation") and route_codes:
                # A cancelled train touching your endpoint could be your train
                # only if the other endpoint is also on its route (handled
                # above). Endpoint-only cancellations are uncertain.
                impact = IMPACT_UNCERTAIN
                reason = "Impact unclear — Manual verification required (cancellation touches one endpoint)"
            elif etype in ("special", "new_train"):
                # A new special train to/from your endpoint, elsewhere unknown:
                # potentially useful, but not proven to serve your journey.
                impact = IMPACT_POTENTIAL
                reason = "Potentially useful — new service touching your route endpoint"
            elif etype == "stoppage":
                impact = IMPACT_POTENTIAL
                reason = "Potentially useful — new stoppage at your station"
            elif etype in ("diversion", "rescheduling", "timings", "regulation", "extension", "change_of_terminal"):
                impact = IMPACT_UNCERTAIN
                reason = "Impact unclear — Manual verification required"
            else:
                impact = IMPACT_UNCERTAIN
                reason = "Impact unclear — Manual verification required"

            if stops_near_origin:
                return impact, reason, origin_st.name, origin_st.code
            return impact, reason, dest_st.name, dest_st.code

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

        _order = {IMPACT_AFFECTED: 0, IMPACT_UNCERTAIN: 1, IMPACT_POTENTIAL: 2, IMPACT_INFO: 3}
        results.sort(key=lambda m: _order.get(m.impact, 9))
        return results