"""Extract structured entities (train numbers, stations, dates, event type) from announcements.

Turns raw announcement text into a normalised structure the matcher can use. The
extractor is deliberately lenient: Indian Railways press releases use many
phrasings, so it tries several strategies and keeps every hit.
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field
from datetime import datetime
from typing import Optional

from backend.reference.stations import StationDirectory

# 5-digit train numbers, sometimes with a / for the return trip (20657/20658).
TRAIN_RE = re.compile(r"\b(\d{4,5})\s*[/–-]\s*(\d{4,5})\b|\b(\d{5})\b")

# "between X and Y" / "from X to Y" / "X - Y" route hints.
BETWEEN_RE = re.compile(
    r"\bbetween\s+(.{3,60}?)\s+(?:and|&\s*)\s*(.{3,60})",
    re.I,
)
FROM_TO_RE = re.compile(r"\bfrom\s+(.{3,40}?)\s+to\s+(.{3,40})", re.I)

# Dates like 27.12.2026, 27-12-2026, 27/12/2026, 27 Dec 2026.
DATE_RE = re.compile(
    r"\b(\d{1,2})[./-](\d{1,2})[./-](\d{2,4})\b"
)
DATE_MONTH_RE = re.compile(
    r"\b(\d{1,2})\s+(Jan|Feb|Mar|Apr|May|Jun|Jul|Aug|Sep|Oct|Nov|Dec)\w*\.?\s+(\d{2,4})\b",
    re.I,
)
MONTHS = {
    "jan": 1, "feb": 2, "mar": 3, "apr": 4, "may": 5, "jun": 6,
    "jul": 7, "aug": 8, "sep": 9, "oct": 10, "nov": 11, "dec": 12,
}

EVENT_LABELS = {
    "cancellation": "CANCELLATION",
    "partial_cancellation": "PARTIAL CANCELLATION",
    "diversion": "DIVERSION",
    "rescheduling": "RESCHEDULING",
    "regulation": "REGULATION",
    "extension": "EXTENDED",
    "change_of_terminal": "TERMINAL CHANGE",
    "stoppage": "ADDITIONAL STOPPAGE",
    "special": "SPECIAL TRAIN",
    "timings": "TIMETABLE REVISION",
    "coach": "ADDITIONAL COACH",
    "new_train": "NEW TRAIN",
    "other": "OTHER ANNOUNCEMENT",
    "unknown": "OTHER ANNOUNCEMENT",
}

CATEGORY_RULES: list[tuple[str, str]] = [
    ("vande_bharat", r"vande bharat"),
    ("superfast", r"superfast|super fast"),
    ("rajdhani", r"rajdhani"),
    ("shatabdi", r"shatabdi"),
    ("memu", r"\bmemu\b"),
    ("demu", r"\bdemu\b"),
    ("express", r"\bexpress\b"),
    ("special", r"\bspecial\b"),
    ("passenger", r"\bpassenger\b"),
]

# Time like 05:30 hrs, 1730 hrs, 12:30 pm, 8.45 am.
TIME_RE = re.compile(
    r"\b(\d{1,2})[:.](\d{2})\s*(hrs?|am|pm)?\b", re.I
)
TIME_HRS_RE = re.compile(r"\b(\d{3,4})\s*(hrs?)\b", re.I)

# Named-train phrases: "... Express", "Vande Bharat Express", etc.
NAME_RE = re.compile(
    r"\b([A-Z][A-Za-z'’\-]+(?:\s+[A-Z][A-Za-z'’\-]+){0,4}?\s+(?:Express|Superfast|Special|Mem[uU]|Demu))\b"
)


@dataclass
class ExtractedEvent:
    train_numbers: list[str] = field(default_factory=list)
    stations: list[str] = field(default_factory=list)   # station codes
    station_names: list[str] = field(default_factory=list)
    dates: list[datetime] = field(default_factory=list)
    event_type: str = "other"
    route_text: str = ""
    confidence: float = 0.0

    train_category: Optional[str] = None
    train_name: Optional[str] = None
    origin_code: Optional[str] = None
    destination_code: Optional[str] = None
    times: list[str] = field(default_factory=list)
    is_one_way: bool = False
    provenance: dict = field(default_factory=dict)
    source_hint: str = "extracted_from_official_announcement"


def parse_dates(text: str) -> list[datetime]:
    """Extract all dates, accepting dd.mm.yyyy and dd Mon yyyy forms."""
    dates: list[datetime] = []
    seen: set[str] = set()
    for m in DATE_RE.finditer(text):
        d, mo, y = int(m.group(1)), int(m.group(2)), int(m.group(3))
        if y < 100:
            y += 2000
        if not (1 <= mo <= 12 and 1 <= d <= 31):
            continue
        if mo == 2 and d > 29:
            continue
        key = f"{d}-{mo}-{y}"
        if key in seen:
            continue
        seen.add(key)
        try:
            dates.append(datetime(y, mo, d))
        except ValueError:
            pass
    for m in DATE_MONTH_RE.finditer(text):
        d = int(m.group(1))
        mo = MONTHS.get(m.group(2).lower()[:3])
        y = int(m.group(3))
        if y < 100:
            y += 2000
        if mo is None or not (1 <= d <= 31):
            continue
        key = f"{d}-{mo}-{y}"
        if key in seen:
            continue
        seen.add(key)
        try:
            dates.append(datetime(y, mo, d))
        except ValueError:
            pass
    return sorted(set(dates))


def parse_train_numbers(text: str) -> list[str]:
    """Extract train numbers; a '20657/20658' pair yields both parts."""
    out: list[str] = []
    for m in TRAIN_RE.finditer(text):
        if m.group(1) and m.group(2):
            out.append(m.group(1))
            out.append(m.group(2))
        elif m.group(3):
            out.append(m.group(3))
    # de-duplicate, keep order
    return list(dict.fromkeys(out))


# Ordered rules: (event_key, pattern). Checked in priority order.
EVENT_RULES_ORDERED: list[tuple[str, str]] = [
    ("partial_cancellation", r"partial(?:ly)?\s+cancell?\w*|cancelled between|short[\s-]?terminat\w+"),
    ("cancellation", r"cancell?\w*"),
    ("change_of_terminal", r"change of (?:terminal|originating station)|shift\w*\s+(?:to|of).{0,20}terminal|terminat\w+\s+(?:at|from)"),
    ("diversion", r"divert\w+|deviat\w+\s+via"),
    ("rescheduling", r"reschedul\w+|revised (?:timing|schedule|departure|arrival)|timings?\s+(?:revised|changed|modified)"),
    ("regulation", r"regulat\w+"),
    ("stoppage", r"additional stoppage|extra stoppage|temporary stoppage|new stoppage|stoppage at"),
    ("timings", r"timing|time table|timetable|revision in timings|revised timings"),
    ("extension", r"exten\w+|continu\w+|periodicity"),
    ("new_train", r"new train|inaugural|flagged off|introduced"),
    ("special", r"special train|special\b"),
    ("coach", r"additional coach|extra coach"),
]

EVENT_RULES = EVENT_RULES_ORDERED


def detect_event_type(text: str) -> tuple[str, float]:
    low = text.lower()
    for etype, pattern in EVENT_RULES_ORDERED:
        if re.search(pattern, low):
            if re.search(pattern, low[:120]):
                return etype, 0.9
            return etype, 0.7
    return "other", 0.3


def detect_train_category(text: str) -> Optional[str]:
    low = text.lower()
    for cat, pattern in CATEGORY_RULES:
        if re.search(pattern, low):
            return cat
    return None


def detect_train_name(text: str) -> Optional[str]:
    m = NAME_RE.search(text)
    if m:
        cand = re.sub(r"\s+", " ", m.group(1)).strip(" -–")
        # Trim leading words that are not part of the name.
        cand = re.sub(r"^(?:the|a|of|to)\s+", "", cand, flags=re.I)
        if len(cand) >= 6:
            return cand
    return None


def parse_times(text: str) -> list[str]:
    times: list[str] = []
    for m in TIME_RE.finditer(text):
        hh, mm = int(m.group(1)), int(m.group(2))
        if 0 <= hh <= 23 and 0 <= mm <= 59:
            suffix = (m.group(3) or "").lower()
            if suffix == "pm" and hh < 12:
                hh += 12
            elif suffix == "am" and hh == 12:
                hh = 0
            times.append(f"{hh:02d}:{mm:02d}")
    for m in TIME_HRS_RE.finditer(text):
        raw = m.group(1)
        if len(raw) == 4:
            hh, mm = int(raw[:2]), int(raw[2:])
        else:
            hh, mm = int(raw), 0
        if 0 <= hh <= 23 and 0 <= mm <= 59:
            times.append(f"{hh:02d}:{mm:02d}")
    # de-duplicate, keep order
    return list(dict.fromkeys(times))


def _station_name_span(text: str) -> list[str]:
    """Heuristic: pull candidate station names from 'between X and Y' route text."""
    spans: list[str] = []
    for m in BETWEEN_RE.finditer(text):
        spans.append(m.group(1).strip())
        spans.append(m.group(2).strip())
    for m in FROM_TO_RE.finditer(text):
        spans.append(m.group(1).strip())
        spans.append(m.group(2).strip())
    # Remove trailing punctuation that belongs to the sentence, not the name.
    cleaned = []
    for s in spans:
        s = re.sub(r"^(via|the|of)\s+", "", s, flags=re.I)
        s = re.sub(r"\s*(?:will|shall|to|with|from|on|for|w\.e\.f|and|during|is|has|would)[.,].*$", "", s, flags=re.I)
        s = re.sub(r"[\s.,;:()\[\]'\"]+$", "", s)
        s = re.sub(r"\s{2,}", " ", s).strip()
        if len(s) >= 3 and s.lower() not in {"and", "the", "from", "to", "via"}:
            cleaned.append(s)
    return cleaned


class EntityExtractor:
    def __init__(self, stations: StationDirectory | None = None):
        self.stations = stations or StationDirectory()

    def extract(self, announcement) -> ExtractedEvent:
        """Extract entities from an announcement (has .title and .content_text)."""
        text = f"{announcement.title} {announcement.content_text}"
        ev = ExtractedEvent()
        ev.train_numbers = parse_train_numbers(text)
        ev.dates = parse_dates(text)
        ev.event_type, ev.confidence = detect_event_type(text)
        ev.train_category = detect_train_category(text)
        ev.train_name = detect_train_name(announcement.title or text)
        ev.times = parse_times(text)
        ev.is_one_way = bool(re.search(r"one[\s-]?way", text, re.I))

        route_bits = _station_name_span(text)
        ev.route_text = " | ".join(route_bits)

        candidates: list[str] = []
        candidates.extend(route_bits)
        for m in re.finditer(r"\b([A-Z]{1,5})\b", text):
            candidates.append(m.group(1))

        for cand in candidates:
            st = self.stations.resolve(cand)
            if st and st.code not in ev.stations:
                ev.stations.append(st.code)
                if st.name not in ev.station_names:
                    ev.station_names.append(st.name)

        # Origin/destination = first two resolved spans from the route hint.
        resolved_route: list[str] = []
        for bit in route_bits:
            st = self.stations.resolve(bit)
            if st and st.code not in resolved_route:
                resolved_route.append(st.code)
        if len(resolved_route) >= 2:
            ev.origin_code, ev.destination_code = resolved_route[0], resolved_route[1]
        elif resolved_route:
            ev.origin_code = resolved_route[0]

        ev.provenance = {
            "train_numbers": "extracted_from_official_announcement" if ev.train_numbers else "not_specified",
            "dates": "extracted_from_official_announcement" if ev.dates else "not_specified",
            "stations": "extracted_from_official_announcement" if ev.stations else "not_specified",
            "train_category": "extracted_from_official_announcement" if ev.train_category else "not_specified",
            "train_name": "extracted_from_official_announcement" if ev.train_name else "not_specified",
            "times": "extracted_from_official_announcement" if ev.times else "not_specified",
        }

        if ev.train_numbers and ev.dates:
            ev.confidence = max(ev.confidence, 0.85)
        elif ev.train_numbers or ev.dates:
            ev.confidence = max(ev.confidence, 0.6)
        return ev

    def extract_from_detailed(self, announcement) -> ExtractedEvent:
        """Extract entities from a DetailedAnnouncement with pre-extracted data."""
        ev = ExtractedEvent()

        ev.train_numbers = getattr(announcement, "train_numbers", []) or []
        ev.train_names = getattr(announcement, "train_names", []) or []
        ev.train_categories = getattr(announcement, "train_categories", []) or []
        ev.dates = getattr(announcement, "dates", []) or []
        ev.times = getattr(announcement, "times", []) or []
        ev.stations = getattr(announcement, "stations", []) or []
        ev.station_names = getattr(announcement, "station_names", []) or []
        ev.event_type = getattr(announcement, "event_type", "other")
        ev.confidence = getattr(announcement, "confidence", 0.5)
        ev.is_one_way = getattr(announcement, "is_one_way", False)
        ev.route_text = getattr(announcement, "route_text", "")
        ev.provenance = getattr(announcement, "provenance", {})
        ev.source_hint = "from_full_extraction"

        if ev.train_numbers and ev.dates:
            ev.confidence = max(ev.confidence, 0.9)
        elif ev.train_numbers or ev.dates or ev.stations:
            ev.confidence = max(ev.confidence, 0.7)

        origin_codes = []
        dest_codes = []

        routes = announcement.train_names if hasattr(announcement, 'train_names') else []
        for name in routes:
            st = self.stations.resolve(name)
            if st:
                origin_codes.append(st.code)

        route_texts = []
        if hasattr(announcement, 'summary'):
            route_texts = _station_name_span(announcement.summary)

        for bit in route_texts:
            st = self.stations.resolve(bit)
            if st and st.code not in origin_codes and st.code not in dest_codes:
                if not origin_codes:
                    origin_codes.append(st.code)
                else:
                    dest_codes.append(st.code)

        if origin_codes:
            ev.origin_code = origin_codes[0]
        if dest_codes:
            ev.destination_code = dest_codes[0]

        all_stations_from_text = []
        text = f"{announcement.title} {announcement.content_text}"
        candidates: list[str] = []
        for bit in route_texts:
            candidates.extend(bit.split())
        for m in re.finditer(r"\b([A-Z]{1,5})\b", text):
            candidates.append(m.group(1))

        for cand in candidates:
            st = self.stations.resolve(cand)
            if st and st.code not in ev.stations and st.code not in all_stations_from_text:
                ev.stations.append(st.code)
                if st.name not in ev.station_names:
                    ev.station_names.append(st.name)
                all_stations_from_text.append(st.code)

        return ev
