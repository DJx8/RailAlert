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

# Event-type detection: order matters (most specific first).
EVENT_RULES: list[tuple[str, str]] = [
    ("cancellation", r"cancell?\w*"),
    ("diversion", r"diver\w+"),
    ("rescheduling", r"reschedul\w+|re-schedul\w+|revised timings|revised schedule"),
    ("extension", r"exten\w+|continu\w+"),
    ("stoppage", r"stoppage|halt|additional stoppage|extra stoppage"),
    ("special", r"special train|special\b"),
    ("regulation", r"regulat\w+"),
    ("coach", r"coach|additional coach|extra coach"),
    ("timings", r"timing|time table|timetable"),
]


@dataclass
class ExtractedEvent:
    train_numbers: list[str] = field(default_factory=list)
    stations: list[str] = field(default_factory=list)   # station codes
    station_names: list[str] = field(default_factory=list)
    dates: list[datetime] = field(default_factory=list)
    event_type: str = "unknown"
    route_text: str = ""
    confidence: float = 0.0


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


def detect_event_type(text: str) -> tuple[str, float]:
    low = text.lower()
    for etype, pattern in EVENT_RULES:
        if re.search(pattern, low):
            # A direct keyword is a strong signal.
            if re.search(pattern, low[:120]):
                return etype, 0.9
            return etype, 0.7
    return "unknown", 0.3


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
        ev.event_type, ev.confidence = detect_event_type(f"{announcement.title} {announcement.content_text}")

        # Route text from "between X and Y" or "from X to Y".
        route_bits = _station_name_span(text)
        ev.route_text = " | ".join(route_bits)

        # Resolve every candidate name/span to a station code.
        candidates: list[str] = []
        candidates.extend(route_bits)
        # Also scan the whole text for known station codes.
        for m in re.finditer(r"\b([A-Z]{1,5})\b", text):
            candidates.append(m.group(1))

        for cand in candidates:
            st = self.stations.resolve(cand)
            if st and st.code not in ev.stations:
                ev.stations.append(st.code)
                if st.name not in ev.station_names:
                    ev.station_names.append(st.name)

        # Boost confidence if we found train numbers plus dates.
        if ev.train_numbers and ev.dates:
            ev.confidence = max(ev.confidence, 0.85)
        return ev
