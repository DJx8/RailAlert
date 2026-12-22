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

# Pattern to split announcements by train sections: "Train No XXXX Station -> Station"
# This creates separate extraction contexts per train
TRAIN_SECTION_RE = re.compile(
    r"(Train\s+No\.?\s*\d+(?:[/-]\d+)?\s+(?:[^.]*?)\s*[->→-]\s*[^.]+?)(?=\s*(?:Train\s+No\.?|I\.|II\.|III\.|$))",
    re.I | re.DOTALL
)

# "between X and Y" / "from X to Y" / "X - Y" route hints.
# More precise patterns that stop at proper delimiters
BETWEEN_RE = re.compile(
    r"\bbetween\s+([A-Za-z][A-Za-z\s\-']+?)\s+(?:and|&\s*)\s*([A-Za-z][A-Za-z\s\-']+?)(?:\s|,|\.|$)",
    re.I,
)
FROM_TO_RE = re.compile(r"\bfrom\s+([A-Za-z][A-Za-z\s\-']+?)\s+to\s+([A-Za-z][A-Za-z\s\-']+?)(?:\s|,|\.|$)", re.I)

# Dates like 27.12.2026, 27-12-2026, 27/12/2026, 27 Dec 2026, December 18, 2026.
DATE_RE = re.compile(
    r"\b(\d{1,2})[./-](\d{1,2})[./-](\d{2,4})\b"
)
# Month first formats: December 18, 2026 / 18 December 2026
# Also handles ordinal suffixes: 15th December 2026, 15 th December 2026
DATE_MONTH_RE = re.compile(
    r"\b(Jan|Feb|Mar|Apr|May|Jun|Jul|Aug|Sep|Oct|Nov|Dec)\w*\.?\s+(\d{1,2})(?:\s*(?:st|nd|rd|th))?,?\s+(\d{2,4})\b|\b(\d{1,2})(?:\s*(?:st|nd|rd|th))?\s+(Jan|Feb|Mar|Apr|May|Jun|Jul|Aug|Sep|Oct|Nov|Dec)\w*\.?,?\s+(\d{2,4})\b",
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
# Must have hrs/am/pm suffix OR be a clear 4-digit HHMM format
# Prevents dates like "16.12.2026" from being parsed as "16:12"
TIME_RE = re.compile(
    r"\b(\d{1,2})[:.](\d{2})\s*(hrs?|am|pm)\b", re.I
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
    dates: list[datetime] = field(default_factory=list)  # Operational dates (for backward compat)
    dates_with_context: list[dict] = field(default_factory=list)  # [{date, context, evidence}]
    event_type: str = "other"
    route_text: str = ""
    title: str = ""  # Section-specific title for this event
    confidence: float = 0.0

    train_category: Optional[str] = None
    train_name: Optional[str] = None
    origin_code: Optional[str] = None
    destination_code: Optional[str] = None
    times: list[str] = field(default_factory=list)
    is_one_way: bool = False
    provenance: dict = field(default_factory=dict)
    source_hint: str = "extracted_from_official_announcement"
    # Regulation-specific fields
    regulation_duration_minutes: Optional[int] = None
    regulation_details: Optional[str] = None
    regulation_reason: Optional[str] = None


def parse_dates(text: str) -> list[datetime]:
    """Extract all dates, accepting dd.mm.yyyy, dd Mon yyyy, and Month d, yyyy forms."""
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
        # Could be either Month Day Year (groups 1,2,3) or Day Month Year (groups 4,5,6)
        if m.group(1):  # Month first: December 18, 2026
            mo = MONTHS.get(m.group(1).lower()[:3])
            d = int(m.group(2))
            y = int(m.group(3))
        else:  # Day first: 18 December 2026
            d = int(m.group(4))
            mo = MONTHS.get(m.group(5).lower()[:3])
            y = int(m.group(6))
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


def parse_operational_dates(text: str) -> list[datetime]:
    """Extract operational dates, excluding reference dates.

    Reference dates are those that appear in contexts like:
    - "Press Note No. X dated DD.MM.YYYY"
    - "notification issued vide ... dated DD.MM.YYYY"
    - "published on DD.MM.YYYY"

    Operational dates are those that describe when a train event occurs:
    - "Cancelled on DD Mon YYYY"
    - "scheduled to depart ... on DD Mon YYYY"
    - "effective from DD Mon YYYY"

    Also filters out historical dates (before current year - 1) and future dates
    beyond a reasonable horizon (current year + 2).

    Handles "Month Day, Day" patterns (e.g., "Dec. 18, 25" -> Dec 18 and Dec 25 of same year).
    """
    dates = []
    seen = set()

    # Determine reasonable date bounds
    from datetime import datetime as dt
    current_year = dt.now().year
    current_month = dt.now().month
    min_year = current_year - 1
    max_year = current_year + 2

    # Find all dates with context
    # First, mark reference date positions
    # Reference dates: "Press Release No. 429 dt:16.12.2026", "dated 16.12.2026", etc.
    reference_positions = set()
    ref_pattern = re.compile(r'(?:dated|published|issued|notification|press\s*note|vide|dt:)\s*.*?(\d{1,2}[./-]\d{1,2}[./-]\d{2,4}|\d{1,2}\s+(?:Jan|Feb|Mar|Apr|May|Jun|Jul|Aug|Sep|Oct|Nov|Dec)\w*\.?\s+\d{2,4})', re.I)
    # Also match "Press Release No. XXXX dt:DD.MM.YYYY" pattern specifically
    ref_pattern2 = re.compile(r'(?:Press\s*Release|pr\.?)\s*no\.?\s*\d+\s*(?:dt:)?\s*(\d{1,2}[./-]\d{1,2}[./-]\d{2,4})', re.I)

    for pat in [ref_pattern, ref_pattern2]:
        for m in pat.finditer(text):
            # Get the absolute position of the match in the original text
            match_start = m.start()
            # Mark the date portion as a reference date using absolute positions
            for date_m in DATE_RE.finditer(m.group()):
                reference_positions.add((match_start + date_m.start(), match_start + date_m.end()))
            for date_m in DATE_MONTH_RE.finditer(m.group()):
                reference_positions.add((match_start + date_m.start(), match_start + date_m.end()))

    # Handle "Month Day, Day" pattern (e.g., "Dec. 18, 25" -> Dec 18 and Dec 25)
    # This regex finds "Month Day, Day" where the second number is 1-31 (not a year)
    month_day_day_re = re.compile(
        r'\b(Jan|Feb|Mar|Apr|May|Jun|Jul|Aug|Sep|Oct|Nov|Dec)\w*\.?\s+(\d{1,2})\s*,\s*(\d{1,2})(?=\s*(?:,|and|$))',
        re.I
    )
    # Track positions of these expanded dates to avoid duplicates
    expanded_positions = set()
    for m in month_day_day_re.finditer(text):
        mo = MONTHS.get(m.group(1).lower()[:3])
        d1 = int(m.group(2))
        d2 = int(m.group(3))
        if mo is None:
            continue
        # Both days should be in current year or next year (use current year as default)
        # Use min_year logic
        for d in [d1, d2]:
            y = current_year
            # If month already passed, use next year
            if mo < dt.now().month:
                y = current_year + 1
            if y < min_year or y > max_year:
                continue
            key = f"{d}-{mo}-{y}"
            if key in seen:
                continue
            seen.add(key)
            try:
                dates.append(datetime(y, mo, d))
            except ValueError:
                pass
        # Mark the match position as "handled" to avoid re-matching
        expanded_positions.add((m.start(), m.end()))

    # Extract dates, skipping reference dates
    for m in DATE_RE.finditer(text):
        d, mo, y = int(m.group(1)), int(m.group(2)), int(m.group(3))
        if y < 100:
            y += 2000
        # Filter out historical/future dates beyond reasonable bounds
        if y < min_year or y > max_year:
            continue
        if not (1 <= mo <= 12 and 1 <= d <= 31):
            continue
        if mo == 2 and d > 29:
            continue
        key = f"{d}-{mo}-{y}"
        if key in seen:
            continue
        # Check if this date is in a reference context
        pos = (m.start(), m.end())
        if any(r[0] <= pos[0] and pos[1] <= r[1] for r in reference_positions):
            continue
        # Check if this is part of an expanded "Month Day, Day" pattern
        if any(r[0] <= pos[0] and pos[1] <= r[1] for r in expanded_positions):
            continue
        seen.add(key)
        try:
            dates.append(datetime(y, mo, d))
        except ValueError:
            pass

    for m in DATE_MONTH_RE.finditer(text):
        # Could be either Month Day Year (groups 1,2,3) or Day Month Year (groups 4,5,6)
        if m.group(1):  # Month first: December 18, 2026
            mo = MONTHS.get(m.group(1).lower()[:3])
            d = int(m.group(2))
            y = int(m.group(3))
        else:  # Day first: 18 December 2026
            d = int(m.group(4))
            mo = MONTHS.get(m.group(5).lower()[:3])
            y = int(m.group(6))
        if y < 100:
            y += 2000
        # Filter out historical/future dates beyond reasonable bounds
        if y < min_year or y > max_year:
            continue
        if mo is None or not (1 <= d <= 31):
            continue
        key = f"{d}-{mo}-{y}"
        if key in seen:
            continue
        pos = (m.start(), m.end())
        if any(r[0] <= pos[0] and pos[1] <= r[1] for r in reference_positions):
            continue
        # Check if this is part of an expanded "Month Day, Day" pattern
        if any(r[0] <= pos[0] and pos[1] <= r[1] for r in expanded_positions):
            continue
        seen.add(key)
        try:
            dates.append(datetime(y, mo, d))
        except ValueError:
            pass

    # Also parse recurring date lists (e.g., "Dec. 18, 25, Jan. 1, and 8")
    recurring_dates = parse_recurring_date_list(text, current_year, current_month)
    for rd in recurring_dates:
        key = rd.date().isoformat() if hasattr(rd, 'date') else rd.isoformat()
        if key not in seen:
            seen.add(key)
            dates.append(rd)

    return sorted(set(dates))


def parse_recurring_date_list(text: str, current_year: int | None = None, current_month: int | None = None) -> list[datetime]:
    """Parse recurring date patterns like 'Dec. 18, 25, Jan. 1, and 8'.

    Handles year rollover when the date list spans across months/years.
    Returns all dates explicitly mentioned in the recurring list.

    Pattern matches:
    - "Dec 18, 25" -> Dec 18 and Dec 25 of same year
    - "Dec 18, 25, Jan 1" -> Dec 18, Dec 25, Jan 1 (rollover to next year)
    - "Dec 18, 25, Jan 1, 8" -> Dec 18, Dec 25, Jan 1, Jan 8 (both in next year)
    """
    if current_year is None:
        current_year = datetime.now().year
    if current_month is None:
        current_month = datetime.now().month

    dates = []
    seen = set()

    # 1. Find all explicit "Month Day" patterns first
    # Group(1)=month, Group(2)=day
    month_day_re = re.compile(
        r'\b(Dec|Jan|Feb|Mar|Apr|May|Jun|Jul|Aug|Sep|Oct|Nov)\.?\s+(\d{1,2})',
        re.I
    )

    month_positions = []  # (position, month_num, day, source='explicit')
    for m in month_day_re.finditer(text):
        mo = MONTHS.get(m.group(1).lower()[:3])
        day = int(m.group(2))
        if mo and 1 <= day <= 31:
            month_positions.append((m.start(), mo, day, 'explicit'))

    # Also find standalone days after comma (same month continuation)
    # Pattern: ", DD" where DD is 1-31 and no month follows
    # This covers: "Dec 18, 25" -> day 25 inherits Dec
    comma_day_re = re.compile(r',\s*(\d{1,2})(?!\s*(?:st|nd|rd|th)?\s*(?:Jan|Feb|Mar|Apr|May|Jun|Jul|Aug|Sep|Oct|Nov)\b)', re.I)
    comma_days = []
    for m in comma_day_re.finditer(text):
        day = int(m.group(1))
        if 1 <= day <= 31:
            comma_days.append((m.start(), day, m.end()))

    # Also find days after "and" - they inherit the previous month
    # Pattern: ", and DD"
    and_day_re = re.compile(r',\s*and\s+(\d{1,2})\b', re.I)
    and_days = []
    for m in and_day_re.finditer(text):
        day = int(m.group(1))
        if 1 <= day <= 31:
            and_days.append((m.start(), day, m.end()))

    # Merge continuation days into month_positions. Each inherits the month of the
    # nearest preceding date, so candidates must be compared by position, not list order
    # (comma and "and" matches interleave with the explicit ones). Resolving in position
    # order lets a later continuation inherit a month that an earlier one assigned.
    month_positions.sort(key=lambda x: x[0])
    continuations = [(p, day) for p, day, _ in comma_days] + [(p, day) for p, day, _ in and_days]
    for cpos, day in sorted(continuations):
        preceding = [p for p in month_positions if p[0] < cpos]
        if preceding:
            month_positions.append((cpos, preceding[-1][1], day, 'continuation'))
            month_positions.sort(key=lambda x: x[0])

    if not month_positions:
        return dates

    # 2. Process each month with year assignment
    # Sort by position to process in order
    month_positions.sort(key=lambda x: x[0])

    # Track which year we're in for month rollover
    current_assignment_year = current_year

    for i, (pos, mo, day, source) in enumerate(month_positions):
        if i == 0:
            # First date - use current year logic (next year if month already passed)
            if mo < current_month and datetime.now().year == current_year:
                current_assignment_year = current_year + 1
            else:
                current_assignment_year = current_year
        else:
            prev_mo = month_positions[i-1][1]
            if mo < prev_mo:
                current_assignment_year += 1

        key = f"{day}-{mo}-{current_assignment_year}"
        if key not in seen:
            seen.add(key)
            try:
                dates.append(datetime(current_assignment_year, mo, day))
            except ValueError:
                pass

    return sorted(set(dates))


def parse_operational_dates_with_context(text: str) -> list[dict]:
    """Extract operational dates with their context type.

    Returns list of dicts: {date: datetime, context: str, evidence: str}
    Context types: cancellation_date, regulation_date, diversion_date,
    rescheduling_date, effective_date, special_operating_date, other_operational_date

    This helps distinguish between different types of operational dates
    when one announcement covers multiple trains/events on different dates.
    """
    results = []

    # Common date pattern that handles ordinal suffixes (15th, 15 th, etc.)
    COMMON_DATE_PATTERN = r"(\d{1,2}[./-]\d{1,2}[./-]\d{2,4}|\d{1,2}\s*(?:st|nd|rd|th)?\s+(?:Jan|Feb|Mar|Apr|May|Jun|Jul|Aug|Sep|Oct|Nov|Dec)\w*\.?,?\s+\d{2,4})"

    # Patterns to identify the context of dates
    CONTEXT_PATTERNS = [
        # Cancellation dates - more specific to avoid "cancellation" in other contexts (e.g., "flight cancellations")
        # Must have "train" before "cancel" or "cancel" before "train" within reasonable distance
        (rf"\btrain.{0,50}?cancel(?:led|lation).*?{COMMON_DATE_PATTERN}", "cancellation_date"),
        (rf"cancel(?:led|lation).{0,50}?\btrain.*?{COMMON_DATE_PATTERN}", "cancellation_date"),
        (rf"\bcancel(?:led|lation)\s+of\s+train.*?{COMMON_DATE_PATTERN}", "cancellation_date"),
        (rf"on\s+{COMMON_DATE_PATTERN}\s*(?:will be|is|stands?)?\s*cancel(?:led|lation)", "cancellation_date"),
        # Explicit "train cancelled on DATE" or "train stands cancelled on DATE"
        (rf"train.*?(?:cancelled|stands?\s+cancelled).*?{COMMON_DATE_PATTERN}", "cancellation_date"),

        # Regulation dates
        (rf"regulat(?:e|ed|ion).*?{COMMON_DATE_PATTERN}", "regulation_date"),
        (rf"{COMMON_DATE_PATTERN}.*?regulat", "regulation_date"),

        # Diversion dates
        (rf"divert(?:ed|ing).*?{COMMON_DATE_PATTERN}", "diversion_date"),
        (rf"{COMMON_DATE_PATTERN}.*?divert", "diversion_date"),

        # Rescheduling dates
        (rf"reschedul(?:e|ed|ing).*?{COMMON_DATE_PATTERN}", "rescheduling_date"),
        (rf"{COMMON_DATE_PATTERN}.*?reschedul", "rescheduling_date"),

        # Effective dates
        (rf"effective\s+(?:from|on)\s+{COMMON_DATE_PATTERN}", "effective_date"),
        (rf"w\.e\.f\.?\s*{COMMON_DATE_PATTERN}", "effective_date"),

        # Special train operating dates
        (rf"special\s+train.*?{COMMON_DATE_PATTERN}", "special_operating_date"),
        (rf"{COMMON_DATE_PATTERN}.*?special\s+train", "special_operating_date"),
        # More flexible: "Vande Bharat Special" or "Special" near train
        (rf"(?:vande\s+bharat|special).*?train.*?{COMMON_DATE_PATTERN}", "special_operating_date"),
        (rf"train.*?(?:vande\s+bharat|special).*?{COMMON_DATE_PATTERN}", "special_operating_date"),
        # More specific: "will leave/depart/run on DATE" for special trains
        (rf"will\s+(?:leave|depart|run)\s+{COMMON_DATE_PATTERN}", "special_operating_date"),
        (rf"(?:leave|depart|run)\s+{COMMON_DATE_PATTERN}.*?(?:special|vande bharat|on demand)", "special_operating_date"),

        # Scheduled departure/arrival dates
        (rf"scheduled\s+to\s+(?:depart|arrive).*?{COMMON_DATE_PATTERN}", "scheduled_date"),
        (rf"on\s+{COMMON_DATE_PATTERN}.*?depart", "scheduled_date"),

        # Extension/continuation dates
        (rf"extend(?:ed|ing).*?{COMMON_DATE_PATTERN}", "extension_date"),
    ]

    # Compile all patterns with DOTALL to match across newlines
    compiled_patterns = [(re.compile(pat, re.I | re.DOTALL), ctx) for pat, ctx in CONTEXT_PATTERNS]

    # Find all dates with their context
    seen_keys = set()
    for pattern, ctx in compiled_patterns:
        for m in pattern.finditer(text):
            # Extract the date from the match
            date_str = m.group(1) if m.lastindex >= 1 and m.group(1) else m.group(0)
            # Skip if no date string extracted
            if not date_str:
                continue
            # Parse the date
            parsed_dates = parse_operational_dates(date_str)
            for d in parsed_dates:
                key = d.isoformat()
                if key in seen_keys:
                    continue
                seen_keys.add(key)
                results.append({
                    "date": d,
                    "context": ctx,
                    "evidence": text[max(0, m.start()-50):m.end()+50].strip()
                })

    # Also include dates found by parse_operational_dates without specific context
    all_op_dates = parse_operational_dates(text)
    for d in all_op_dates:
        key = d.isoformat()
        if key not in seen_keys:
            seen_keys.add(key)
            results.append({
                "date": d,
                "context": "other_operational_date",
                "evidence": ""
            })

    return results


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
# IMPORTANT: More specific patterns come first to avoid false matches
EVENT_RULES_ORDERED: list[tuple[str, str]] = [
    # Special trains take priority - "special train" or "train on demand"
    ("special", r"special train|special\s*train|train on demand|special\s*vande\s*bharat"),
    # Cancellations - explicit cancellation mentions
    ("partial_cancellation", r"partial[cie]?l? cancellation|cancelled.*section|cancelled.*part|short[-\s]?terminat(?:e|ion)|cancelling.*station"),
    ("cancellation", r"\bcancellation\b|train.*cancel(?:led|ling|lation)|stands? cancelled|will (?:remain )?cancelled|is cancelled"),
    # Diversion must involve trains
    ("diversion", r"train.*divert(?:ed|ing)|divert(?:ed|ing).*train|alternative route.*train"),
    # Rescheduling/timings for trains
    ("rescheduling", r"train.*reschedul(?:e|ing)|timings?\s*(?:revised|changed|modified).*train|train.*revised\s*timings"),
    # Regulation of train services
    ("regulation", r"train.*regulat(?:e|ing)|regulat(?:e|ing).*train|train.*regulated"),
    # Stoppage changes
    ("stoppage", r"additional stoppage|extra stoppage|temporary stoppage|new stoppage|stoppage at.*station"),
    # Timetables
    ("timings", r"timetable|timings?\s*(?:revised|changed|modified)|schedule.*revision"),
    # Extensions
    ("extension", r"train.*extended|extension.*train|continu(?:ation|e).*train"),
    # Terminal changes
    ("change_of_terminal", r"change of terminal|terminal.*change|shift.*terminal|to.*terminal"),
    # Coach changes
    ("coach", r"additional coach|extra coach|coach.*added"),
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


def extract_regulation_details(text: str) -> tuple[Optional[int], Optional[str], Optional[str]]:
    """Extract regulation duration, details, and reason from announcement text.

    Returns (duration_minutes, details, reason)
    """
    duration = None
    details = None
    reason = None

    # Pattern: "regulated for 75 minutes en route (25 minutes each over ...)"
    reg_duration_pattern = re.compile(
        r'regulat(?:e|ed|ion).*?(\d+)\s*minutes?', re.I
    )
    m = reg_duration_pattern.search(text)
    if m:
        duration = int(m.group(1))

    # Pattern: "25 minutes each over South Western Railway, South Coast Railway, and East Coast Railway jurisdictions"
    reg_details_pattern = re.compile(
        r'(\d+)\s*minutes?\s*each\s*over\s+([^.]+?)(?:\s*\)|\s*$)', re.I
    )
    m = reg_details_pattern.search(text)
    if m:
        details = f"{m.group(1)} minutes each over {m.group(2).strip()}"

    # Pattern: "due to ... works at ..." or "due to railway-related works at ..."
    reg_reason_pattern = re.compile(
        r'due to\s+([^.]+?works?\s+at\s+[^.]+)', re.I
    )
    m = reg_reason_pattern.search(text)
    if not m:
        reg_reason_pattern = re.compile(
            r'due to\s+([^.]+)', re.I
        )
        m = reg_reason_pattern.search(text)
    if m:
        reason = m.group(1).strip()

    return duration, details, reason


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


# Route patterns: "Train No XXXX Station A -> Station B", "between X and Y", "from X to Y"
# Primary method: use BETWEEN_RE and FROM_TO_RE patterns which are more reliable
# Secondary: simplified ROUTE_ARROW_RE for "Train No XXXX StationA -> StationB" format
ROUTE_ARROW_RE = re.compile(
    r"Train\s+No\.?\s*\d+(?:[/-]\d+)?\s+([A-Za-z][A-Za-z\s\-']+?)\s*(?:–|-|→|->)\s*([A-Za-z][A-Za-z\s\-']+?)(?:\s+(?:Express|Special|Superfast|Passenger|Mail|Weekly|Daily|One|Journeys?|Cancelled|cancelled|Schedule|schedule|Will|will|Specials|special))?",
    re.I
)
ROUTE_WAY_RE = re.compile(
    r"(\d{4,5})\s+([A-Za-z][A-Za-z\s\-']+?)\s*(?:–|-|→|->)\s*([A-Za-z][A-Za-z\s\-']+?)(?:\s+(?:Express|Special|Superfast|Passenger|Mail|Weekly|Daily|One|Journeys?|Cancelled|cancelled|Schedule|schedule|Will|will|Specials|special))?",
    re.I
)


def _station_name_span(text: str) -> list[str]:
    """Heuristic: pull candidate station names from 'between X and Y' route text."""
    seen_spans: set[str] = set()
    spans: list[str] = []

    def add_span(s: str):
        s = s.strip()
        if s and s not in seen_spans:
            seen_spans.add(s)
            spans.append(s)

    # First, remove withdrawn/cancelled diversion text to avoid extracting those stations
    # "Consequently, the earlier diversion notification ... stands withdrawn"
    # "diversion ... stands withdrawn"
    text = re.sub(r'(?:consequently|earlier).*?diversion.*?stands\s+withdrawn', '', text, flags=re.I)
    text = re.sub(r'diversion.*?stands\s+withdrawn', '', text, flags=re.I)
    text = re.sub(r'notification.*?vide.*?dated.*?diverting.*?stands\s+withdrawn', '', text, flags=re.I)

    # Strategy 1: "between X and Y" / "from X to Y" patterns (existing)
    for m in BETWEEN_RE.finditer(text):
        add_span(m.group(1).strip())
        add_span(m.group(2).strip())
    for m in FROM_TO_RE.finditer(text):
        add_span(m.group(1).strip())
        add_span(m.group(2).strip())

    # Strategy 2: "Train No XXXX StationA -> StationB" patterns
    for m in ROUTE_ARROW_RE.finditer(text):
        add_span(m.group(1).strip())
        add_span(m.group(2).strip())

    # Strategy 3: "XXXX StationA -> StationB" patterns (Train No only digits)
    for m in ROUTE_WAY_RE.finditer(text):
        add_span(m.group(2).strip())
        add_span(m.group(3).strip())

    # Remove trailing punctuation and non-station words that belong to the sentence, not the name.
    cleaned = []
    for s in spans:
        # Remove leading non-alphabetic characters like '>' from HTML artifacts
        s = re.sub(r"^[^\w]+", "", s)
        s = re.sub(r"^(via|the|of)\s+", "", s, flags=re.I)
        s = re.sub(r"\s*(?:will|shall|to|with|from|on|for|w\.e\.f|and|during|is|has|would|One|Special|Express|Daily|Weekly|Overnight|Journeys?)[.,].*$", "", s, flags=re.I)
        s = re.sub(r"[\s.,;:()\[\]'\"]+$", "", s)
        s = re.sub(r"\s{2,}", " ", s).strip()
        # Skip common non-station words and empty strings
        if len(s) >= 3 and s.lower() not in {"and", "the", "from", "to", "via", "one", "special", "express"}:
            cleaned.append(s)

    return cleaned


class EntityExtractor:
    def __init__(self, stations: StationDirectory | None = None):
        self.stations = stations or StationDirectory()

    def extract(self, announcement) -> ExtractedEvent:
        """Extract entities from an announcement (has .title and .content_text).
        Returns a single combined event for backward compatibility."""
        text = f"{announcement.title} {announcement.content_text}"
        ev = ExtractedEvent()
        ev.train_numbers = parse_train_numbers(text)
        ev.dates = parse_dates(text)
        ev.event_type, ev.confidence = detect_event_type(text)
        ev.train_category = detect_train_category(text)
        ev.train_name = detect_train_name(text)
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

    def extract_all(self, announcement) -> list[ExtractedEvent]:
        """Extract entities for each train mentioned in an announcement.

        Splits the announcement text by train patterns so each train gets
        its own record with properly attributed dates, times, stations, and events.
        When a train pair (e.g., 06265/06266) is mentioned, creates one event for the pair.
        """
        text = f"{announcement.title} {announcement.content_text}"

        # Split by train section patterns
        sections = self._split_by_train_sections(text)

        if not sections:
            # Fallback: treat entire text as one section
            sections = [text]

        events = []
        seen_train_pairs: set[tuple[str, ...]] = set()

        for i, section in enumerate(sections):
            ev = self._extract_from_section(section, i == 0, text)
            if ev.train_numbers:
                trn_key = tuple(sorted(ev.train_numbers))

                # Skip if we've already seen this exact train list
                if trn_key in seen_train_pairs:
                    continue

                seen_train_pairs.add(trn_key)
                events.append(ev)

        if not events:
            # Final fallback: extract as one combined event
            ev = self.extract(announcement)
            if ev.train_numbers:
                events.append(ev)

        return events

    def _split_by_train_sections(self, text: str) -> list[str]:
        """Split announcement text into per-train sections.

        Splits by major sections (I., II., III.) that appear at start of lines.
        Also splits by numbered lists (1., 2., 3.) within sections.
        Each train gets one section.
        """
        sections = []

        # Use the text directly (no title stripping - that was causing issues)
        body_text = text.strip()

        # If body is empty, return empty
        if not body_text:
            return sections

        # Split by section markers that start at the beginning of a paragraph:
        # These are actual section markers (I., II., III.)
        section_marker_re = re.compile(r'^([IVX]+\.)\s*', re.MULTILINE | re.I)
        section_positions = []

        for m in section_marker_re.finditer(body_text):
            section_positions.append(m.start())

        # If no section markers, process the whole body
        if not section_positions:
            section_texts = [body_text]
        else:
            # Process each section starting from each marker
            section_texts = []
            all_positions = [0] + section_positions
            for i, pos in enumerate(all_positions):
                start = pos
                end = all_positions[i + 1] if i + 1 < len(all_positions) else len(body_text)
                section_text = body_text[start:end].strip()
                if len(section_text) >= 30:
                    section_texts.append(section_text)

        # Now further split each section by numbered lists (1., 2., 3.) if multiple trains
        for section_text in section_texts:
            # Find train patterns in this section
            train_pattern = r'Train\s+No\.?\s*(\d{4,5}(?:[/-]\d{4,5})?)'
            matches = list(re.finditer(train_pattern, section_text, re.I))

            if not matches:
                sections.append(section_text)
                continue

            # Get unique train numbers in this section
            train_nums = set()
            for m in matches:
                trn_nums = m.group(1)
                if '/' in trn_nums:
                    train_nums.update(trn_nums.split('/'))
                else:
                    train_nums.add(trn_nums)

            # If only one unique train, take the whole section
            if len(train_nums) == 1:
                sections.append(section_text)
            else:
                # Multiple trains in one section - split by train mentions
                # Also check for numbered list patterns (1., 2., 3., etc.)
                # Match at start of line OR after whitespace (handles "Title 1. Train...")
                numbered_re = re.compile(r'(?:^|\s)(\d+\.\s)', re.MULTILINE)
                numbered_positions = [m.start(1) for m in numbered_re.finditer(section_text)]

                if numbered_positions:
                    # Split by numbered items - avoid duplicate position 0
                    unique_positions = [numbered_positions[0]]
                    for p in numbered_positions[1:]:
                        if p != unique_positions[-1]:
                            unique_positions.append(p)
                    all_num_pos = unique_positions
                    for i, pos in enumerate(all_num_pos):
                        start = pos
                        end = all_num_pos[i + 1] if i + 1 < len(all_num_pos) else len(section_text)
                        subsection = section_text[start:end].strip()
                        # Check if this subsection has a train number
                        sub_matches = list(re.finditer(train_pattern, subsection, re.I))
                        if sub_matches:
                            sections.append(subsection)
                else:
                    # Fallback: split by train mentions
                    # First, collect all unique train numbers and their first positions
                    train_positions = {}
                    for m in matches:
                        trn_nums = m.group(1)
                        if '/' in trn_nums:
                            # Train pair - record position for each individual train
                            for n in trn_nums.split('/'):
                                if n not in train_positions:
                                    train_positions[n] = m.start()
                        else:
                            if trn_nums not in train_positions:
                                train_positions[trn_nums] = m.start()

                    # Sort trains by position
                    sorted_trains = sorted(train_positions.items(), key=lambda x: x[1])

                    # Create sections for each train
                    for i, (train_num, start_pos) in enumerate(sorted_trains):
                        if i + 1 < len(sorted_trains):
                            end_pos = sorted_trains[i + 1][1]
                        else:
                            end_pos = len(section_text)

                        subsection = section_text[start_pos:end_pos].strip()
                        if len(subsection) > 20:
                            sections.append(subsection)

        return sections

    def _extract_from_section(self, section: str, is_first: bool, full_text: str) -> ExtractedEvent:
        """Extract a single event from a train section."""
        ev = ExtractedEvent()

        # Extract a title for this section
        # Content often has: "II.\nRegulation of Train Service\nDetailed text..."
        lines = section.strip().split('\n')

        # Join first 1-2 lines for title
        title_lines = []
        for ln in lines[:2]:
            clean_ln = ln.strip()
            if clean_ln:
                title_lines.append(clean_ln)

        # Remove list markers from the beginning: roman section headers (I., II.) and
        # arabic item numbers (1., 2.) left behind by _split_by_train_sections. The marker
        # must be followed by whitespace so a leading date like "18.12.2026" survives.
        def strip_marker(s: str) -> str:
            return re.sub(r"^(?:[IVX]+|\d+)[.)](?:\s+|$)", "", s, flags=re.I).strip()

        combined = strip_marker(' '.join(title_lines))

        # If the title lines held nothing but a marker, take the next line that has content.
        if not combined:
            combined = next(
                (m for m in (strip_marker(ln) for ln in lines) if m),
                ' '.join(title_lines).strip(),
            )

        # Truncate for display, but never mid-word: a cut like "Jan. 1, and 8, wi" reads
        # as a parsing error rather than a shortened title.
        if len(combined) > 120:
            ev.title = combined[:120].rsplit(' ', 1)[0].strip() or combined[:120].strip()
        else:
            ev.title = combined

        # Extract train numbers from this section only
        ev.train_numbers = parse_train_numbers(section)

        # Extract route/stations context from this section
        route_bits = _station_name_span(section)
        ev.route_text = " | ".join(route_bits)

        # Extract station candidates from this section
        candidates: list[str] = []
        candidates.extend(route_bits)
        # Only match 2+ letter codes to avoid single-letter false positives like "S" from "South"
        for m in re.finditer(r"\b([A-Z]{2,5})\b", section):
            candidates.append(m.group(1))

        # Also extract station names from the section text for resolution
        # This handles names like "Mysuru", "Renigunta", etc. that get resolved to codes
        # Filter out common non-station words like "No", "Train", "Express", etc.
        # Also filter out month names (Dec, Jan, Feb, etc.) which resolve to real station codes
        # but should never be treated as travel stations in this context
        skip_words = {"no", "train", "express", "special", "superfast", "rajdhani", "shatabdi",
                      "memu", "demu", "passenger", "mail", "cargo", "goods", "engine",
                      "coach", "wagon", "rake", "lot", "lot/",
                      # Months that resolve to real station codes
                      "dec", "jan", "feb", "mar", "apr", "may", "jun", "jul", "aug", "sep", "oct", "nov"}
        name_candidates: list[str] = re.findall(r'\b([A-Z][a-z]+(?:\s+[A-Z][a-z]+){0,3})\b', section)
        for name in name_candidates:
            # Skip if the name starts with a common non-station word
            first_word = name.split()[0].lower() if name.split() else ""
            if first_word in skip_words:
                continue

            # Try resolving the full name first
            resolved = self.stations.resolve(name)
            if resolved and self.stations.is_known(resolved.code):
                candidates.append(resolved.code)
            else:
                # Try resolving just the first word (handles "Renigunta Express" -> "Renigunta" -> RU)
                first_word = name.split()[0] if name.split() else ""
                if first_word:
                    resolved_first = self.stations.resolve(first_word)
                    if resolved_first and self.stations.is_known(resolved_first.code):
                        candidates.append(resolved_first.code)

        # Validate stations - ONLY accept codes that exist in the station database
        # Prefer name-based resolution to handle aliases like "KSR Bengaluru" -> SBC
        for cand in candidates:
            # First try to resolve as a station name (handles aliases)
            st = self.stations.resolve(cand)
            if st and self.stations.is_known(st.code):
                # Check if the candidate is an exact code match to a different station
                # (e.g., "KSR" matches KASTURI in DB but alias says it's SBC)
                # Prefer the resolved alias when it differs from direct code match
                resolved_code = st.code
                direct_code = cand.upper() if self.stations.is_known(cand.upper()) else None

                # Use resolved code if it differs from direct match (handles aliases)
                final_code = resolved_code if direct_code != resolved_code else direct_code

                if final_code and final_code not in ev.stations:
                    ev.stations.append(final_code)
                    if st.name not in ev.station_names:
                        ev.station_names.append(st.name)

        # Extract dates/times from this section (not full text)
        ev.dates_with_context = parse_operational_dates_with_context(section)
        ev.dates = [d["date"] for d in ev.dates_with_context]
        ev.times = parse_times(section)

        # Detect event type from this section only
        ev.event_type, ev.confidence = detect_event_type(section)

        # Extract regulation details if applicable
        if ev.event_type == "regulation":
            ev.regulation_duration_minutes, ev.regulation_details, ev.regulation_reason = extract_regulation_details(section)

        # Detect train name from this section
        ev.train_name = detect_train_name(section)
        ev.train_category = detect_train_category(section)

        ev.is_one_way = bool(re.search(r"one[\s-]?way", section, re.I))

        # Origin/destination from resolved route and stations
        resolved_route: list[str] = []
        for bit in route_bits:
            st = self.stations.resolve(bit)
            if st and st.code not in resolved_route:
                resolved_route.append(st.code)

        # Also consider all resolved stations from the candidates
        all_resolved: list[str] = list(resolved_route)
        for st_code in ev.stations:
            if st_code not in all_resolved:
                all_resolved.append(st_code)

        if len(all_resolved) >= 2:
            ev.origin_code, ev.destination_code = all_resolved[0], all_resolved[1]
        elif len(all_resolved) == 1:
            ev.origin_code = all_resolved[0]

        # Provenance tracking
        ev.provenance = {
            "train_numbers": "extracted_from_section" if ev.train_numbers else "not_specified",
            "dates": "extracted_from_section" if ev.dates else "not_specified",
            "stations": "extracted_from_validation" if ev.stations else "not_specified",
            "train_category": "extracted_from_official_announcement" if ev.train_category else "not_specified",
            "train_name": "extracted_from_official_announcement" if ev.train_name else "not_specified",
            "times": "extracted_from_section" if ev.times else "not_specified",
        }

        # Confidence based on what we found
        if ev.train_numbers and ev.dates:
            ev.confidence = max(ev.confidence, 0.85)
        elif ev.train_numbers or ev.dates:
            ev.confidence = max(ev.confidence, 0.6)

        return ev
