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


@dataclass
class MatchResult:
    announcement: AnnouncementContent
    reason: str
    matched_station: str
    matched_code: str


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
        """Find station codes/names in title string via multiple strategies."""
        text = announcement.title
        codes = set()

        word_pattern = re.compile(r'\b([A-Z]{1,5}[0-9]{0,2})\b')
        for m in word_pattern.finditer(text):
            code = m.group(1)
            if code in self.stations._stations or self.stations.get(code):
                codes.add(code)

        for st in self.stations._stations.values():
            st_name = st.name or ""
            if re.search(rf'\b{re.escape(st_name)}\b', text, re.I):
                codes.add(st.code)
        return codes

    def matches(self, route: SavedRoute, announcement: AnnouncementContent) -> Optional[MatchResult]:
        """Return MatchResult if announcement affects the route, else None."""
        origin_st = self.stations.resolve(route.origin)
        dest_st = self.stations.resolve(route.dest)
        if not origin_st or not dest_st:
            return None

        origin_expanded = {origin_st.code}
        dest_expanded = {dest_st.code}
        if route.include_nearby:
            origin_expanded |= self.stations.nearby_codes(origin_st.code, route.nearby_radius_km)
            dest_expanded |= self.stations.nearby_codes(dest_st.code, route.nearby_radius_km)

        stops_in_ann = self._extract_stops(announcement)
        if origin_expanded & stops_in_ann:
            return MatchResult(
                announcement=announcement,
                reason="Boarding station impacted",
                matched_station=origin_st.name,
                matched_code=origin_st.code,
            )
        if dest_expanded & stops_in_ann:
            return MatchResult(
                announcement=announcement,
                reason="Destination station impacted",
                matched_station=dest_st.name,
                matched_code=dest_st.code,
            )
        return None

    def scan(
        self,
        announcements: list[AnnouncementContent],
        origin: str,
        dest: str,
        journey_date: Optional[datetime] = None,
    ) -> list[MatchResult]:
        """Scan announcements for matches to the given route."""
        route = SavedRoute(origin=origin, dest=dest, journey_date=journey_date)
        results = []
        for ann in announcements:
            match = self.matches(route, ann)
            if match:
                results.append(match)
        return results