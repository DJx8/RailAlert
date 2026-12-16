"""Comprehensive announcement extraction engine.

Fetches and processes train announcements from Indian Railways portals:
- Extracts full HTML content from preview pages
- Downloads and processes PDF attachments
- Identifies train numbers, routes, timings, dates
- Classifies railway events (cancellation, diversion, special train, etc.)
- Generates human-readable summaries
"""
from __future__ import annotations

import hashlib
import json
import os
import re
import time
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Optional

import httpx
from bs4 import BeautifulSoup

HEADERS = {
    "User-Agent": "Opera/9.80 (Windows NT 10.0; Win64; x64) Presto/2.12.388",
    "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
    "Accept-Language": "en-US,en;q=0.9",
}

SWR_BASE = "https://swr.indianrailways.gov.in"
SR_BASE = "https://sr.indianrailways.gov.in"

DATA_DIR = Path(__file__).resolve().parent.parent.parent / "data"
ATTACHMENT_CACHE_DIR = DATA_DIR / "attachments"


@dataclass
class AttachmentInfo:
    url: str
    filename: str
    content_type: str
    size: int
    hash: str
    download_path: Optional[Path] = None


@dataclass
class PDFExtractResult:
    success: bool
    text: str
    pages: list[str] = field(default_factory=list)
    tables: list = field(default_factory=list)
    ocr_required: bool = False
    error: Optional[str] = None


@dataclass
class DetailedAnnouncement:
    external_id: str
    title: str
    content_text: str
    summary: str
    event_type: str
    event_type_confidence: float
    train_numbers: list[str] = field(default_factory=list)
    train_names: list[str] = field(default_factory=list)
    train_categories: list[str] = field(default_factory=list)
    origin_codes: list[str] = field(default_factory=list)
    destination_codes: list[str] = field(default_factory=list)
    stations: list[str] = field(default_factory=list)
    station_names: list[str] = field(default_factory=list)
    dates: list[datetime] = field(default_factory=list)
    times: list[str] = field(default_factory=list)
    route_text: str = ""
    is_one_way: bool = False
    attachments: list[AttachmentInfo] = field(default_factory=list)
    pdf_extractions: dict = field(default_factory=dict)
    published_date: Optional[datetime] = None
    raw_html: str = ""
    source_url: str = ""
    confidence: float = 0.0
    provenance: dict = field(default_factory=dict)
    processing_status: str = "pending"


class PDFProcessor:
    """Process PDF attachments from railway announcements."""

    def __init__(self, cache_dir: Path = ATTACHMENT_CACHE_DIR):
        self.cache_dir = cache_dir
        self.cache_dir.mkdir(parents=True, exist_ok=True)
        self._pymupdf_available = True
        try:
            import pymupdf
            self._pymupdf = pymupdf
        except ImportError:
            self._pymupdf_available = False

    def download_attachment(self, url: str) -> Optional[AttachmentInfo]:
        """Download a PDF attachment and return its info."""
        try:
            resp = httpx.get(url, headers=HEADERS, timeout=30.0, follow_redirects=True)
            if resp.status_code != 200:
                return None

            content_type = resp.headers.get("content-type", "application/octet-stream")
            if "pdf" not in content_type.lower() and ".pdf" not in url.lower():
                return None

            filename = url.split("/")[-1] or "attachment.pdf"
            size = len(resp.content)
            file_hash = hashlib.sha256(resp.content).hexdigest()

            cache_path = self.cache_dir / f"{file_hash}.pdf"
            cache_path.write_bytes(resp.content)

            return AttachmentInfo(
                url=url,
                filename=filename,
                content_type=content_type,
                size=size,
                hash=file_hash,
                download_path=cache_path,
            )
        except Exception:
            return None

    def extract_text(self, pdf_path: Path) -> PDFExtractResult:
        """Extract text from a PDF file."""
        if not self._pymupdf_available:
            return PDFExtractResult(success=False, text="", error="PyMuPDF not available")

        try:
            doc = self._pymupdf.open(str(pdf_path))
            texts = []
            tables = []

            for page_num in range(len(doc)):
                page = doc[page_num]

                text = page.get_text("text")
                texts.append(text)

                try:
                    table = page.get_text("dict")
                    if table.get("blocks"):
                        tables.append(table)
                except Exception:
                    pass

            doc.close()

            full_text = "\n".join(texts)
            return PDFExtractResult(
                success=True,
                text=full_text,
                pages=texts,
                tables=tables,
                ocr_required=False,
            )
        except Exception as e:
            return PDFExtractResult(success=False, text="", error=str(e))


class HTMLContentExtractor:
    """Extract announcement content from HTML pages."""

    def __init__(self, stations_dir):
        self.stations = stations_dir

    def extract_content(self, html: str, url: str) -> tuple[str, str]:
        """Extract the main announcement content from an HTML page.

        Returns (title, full_content_text).
        """
        soup = BeautifulSoup(html, "lxml")

        title = self._extract_title(soup)
        content = self._extract_body(soup)

        return title, content

    def _extract_title(self, soup: BeautifulSoup) -> str:
        """Extract announcement title from various page structures."""
        candidates = [
            lambda s: s.select_one("title"),
            lambda s: s.select_one("h1"),
            lambda s: s.select_one(".org_header") or s.select_one(".document-title"),
            lambda s: s.select_one("h2") if soup.select_one("h2") else None,
        ]

        for get_title in candidates:
            el = get_title(soup)
            if el:
                text = el.get_text(" ", strip=True)
                if len(text) > 10 and "preview" not in text.lower():
                    clean = self._clean_title(text)
                    if len(clean) > 15:
                        return clean

        return "Train Announcement"

    def _clean_title(self, title: str) -> str:
        """Clean up a title string."""
        title = re.sub(r"\s+", " ", title)
        title = re.sub(r"^[\s\-–—|]+|[\s\-–—|]+$", "", title)
        return title.strip()[:200]

    def _extract_body(self, soup: BeautifulSoup) -> str:
        """Extract the main body content, excluding navigation/footer."""
        exclude_classes = ["nav", "header", "footer", "sidebar", "menu", "breadcrumb"]

        for class_name in exclude_classes:
            for el in soup.select(f".{class_name}, #{class_name}"):
                el.decompose()

        content_selectors = [
            ".about_content",
            ".content",
            ".document-content",
            ".announcement-body",
            ".press-release-content",
            "#mainContent",
            "main",
            "article",
            "content"
        ]

        for selector in content_selectors:
            el = soup.select_one(selector)
            if el:
                text = el.get_text("\n", strip=True)
                if len(text) > 50:
                    return text

        all_text = soup.get_text("\n", strip=True)
        lines = [l.strip() for l in all_text.split("\n") if l.strip()]
        if len(lines) > 10:
            return "\n".join(lines[:100])

        return ""

    def find_pdf_links(self, html: str, base_url: str) -> list[str]:
        """Find PDF download links in the announcement page."""
        soup = BeautifulSoup(html, "lxml")
        pdfs = []

        for a in soup.find_all("a", href=True):
            href = a["href"]
            if ".pdf" in href.lower() or "download" in href.lower():
                if not href.startswith(("http://", "https://")):
                    if href.startswith("/"):
                        href = base_url.rstrip("/") + href
                    else:
                        href = base_url.rstrip("/") + "/" + href
                pdfs.append(href)

        return pdfs


class AnnouncementProcessor:
    """Process downloaded announcement content for train information."""

    def __init__(self, stations_dir):
        self.stations = stations_dir

    def process_for_trains(self, title: str, content: str) -> dict:
        """Extract train-related information from content."""
        text = f"{title} {content}"

        event_type_tuple = self._classify_event(text)
        event_type_str = event_type_tuple[0] if isinstance(event_type_tuple, tuple) else event_type_tuple

        result = {
            "train_numbers": self._extract_train_numbers(text),
            "train_names": self._extract_train_names(text),
            "train_categories": self._extract_train_categories(text),
            "routes": self._extract_routes(text),
            "dates": self._extract_dates(text),
            "times": self._extract_times(text),
            "event_type": event_type_str,
        }

        result["stations"] = self._extract_stations(text)
        return result

    def _extract_train_numbers(self, text: str) -> list[str]:
        """Extract all train numbers mentioned."""
        nums = []
        for m in re.finditer(r"\b(\d{4,5})\s*[/–-]\s*(\d{4,5})\b", text):
            nums.append(m.group(1))
            nums.append(m.group(2))
        for m in re.finditer(r"\bTrain\s*No\.?\s*(\d{4,5})\b", text, re.I):
            if m.group(1) not in nums:
                nums.append(m.group(1))

        return list(dict.fromkeys(nums))

    def _extract_train_names(self, text: str) -> list[str]:
        """Extract train names."""
        names = []
        for m in re.finditer(
            r"\b([A-Z][a-z]+(?:\s+[A-Z][a-z]+)*\s+(?:Express|Special|Superfast|Mail|Passenger))\b",
            text,
        ):
            name = m.group(1).strip()
            if name not in names:
                names.append(name)
        return names

    def _extract_train_categories(self, text: str) -> list[str]:
        """Extract train categories (express, special, superfast, etc.)."""
        cats = []
        patterns = {
            "special": r"\bspecial\s+train\b",
            "express": r"\bexpress\b(?!\s+train\b)",
            "superfast": r"\bsuperfast\b",
            "mail": r"\bmail\b",
            "passenger": r"\bpassenger\b",
            "demu": r"\bdemu\b",
            "memu": r"\bmemu\b",
            "intercity": r"\bintercity\b",
            "vande bharat": r"\bvande\s+bharat\b",
        }
        for cat, pat in patterns.items():
            if re.search(pat, text, re.I):
                if cat not in cats:
                    cats.append(cat)
        return cats

    def _extract_routes(self, text: str) -> list[dict]:
        """Extract route information from 'between X and Y' or 'from X to Y' patterns."""
        routes = []

        for m in re.finditer(r"\bbetween\s+(.+?)\s+(?:and|&)\s+(.+?)(?:\s|$|\.)", text, re.I):
            origin = m.group(1).strip()
            dest = m.group(2).strip()
            routes.append({"origin": origin, "destination": dest})

        for m in re.finditer(r"\bfrom\s+(.+?)\s+to\s+(.+?)(?:\s|$|\.)", text, re.I):
            origin = m.group(1).strip()
            dest = m.group(2).strip()
            routes.append({"origin": origin, "destination": dest})

        return routes

    def _extract_dates(self, text: str) -> list[datetime]:
        """Extract operating dates."""
        dates = []
        seen = set()

        for m in re.finditer(r"\b(\d{1,2})[./-](\d{1,2})[./-](\d{2,4})\b", text):
            d, mo, y = int(m.group(1)), int(m.group(2)), int(m.group(3))
            if y < 100:
                y += 2000
            key = f"{y}-{mo:02d}-{d:02d}"
            if key not in seen and 1 <= mo <= 12 and 1 <= d <= 31:
                seen.add(key)
                try:
                    dates.append(datetime(y, mo, d))
                except ValueError:
                    pass

        return sorted(dates)

    def _extract_times(self, text: str) -> list[str]:
        """Extract departure/arrival times."""
        times = []
        for m in re.finditer(r"\b(\d{1,2}):(\d{2})\s*(hrs?|am|pm)?\b", text, re.I):
            hh, mm = int(m.group(1)), int(m.group(2))
            suffix = (m.group(3) or "").lower()
            if suffix == "pm" and hh < 12:
                hh += 12
            elif suffix == "am" and hh == 12:
                hh = 0
            time_str = f"{hh:02d}:{mm:02d}"
            if time_str not in times:
                times.append(time_str)
        return times

    def _classify_event(self, text: str) -> tuple[str, float]:
        """Classify the event type."""
        low = text.lower()
        rules = [
            ("cancellation", r"cancell(?:ed|ing|a?)", 0.95),
            ("partial_cancellation", r"partial\s*cancell(?:ed|ing|a?)", 0.95),
            ("diversion", r"divert(?:ed|ing)|\bvia\b.*\balternative\b", 0.9),
            ("rescheduling", r"reschedul(?:ed|ing)|\brevis(?:ed|ion)\b.*\b(?:tion|schedule|timing)", 0.85),
            ("regulation", r"regulat(?:ed|ing)", 0.85),
            ("stoppage", r"(?:additional|extra|temporary)\s+stoppage", 0.85),
            ("extension", r"\bextend(?:ed|ing)|\bcontinu(?:ed|ation)\b", 0.8),
            ("change_of_terminal", r"(?:change|shift)\s+of\s+(?:terminal|origin)", 0.85),
            ("timings", r"\b(?:timings?|time\s*table|timetable)\b.*\b(?:revision|change|modif)", 0.85),
            ("special", r"special\s+train|new\s+train", 0.8),
            ("new_train", r"new\s+train|inaugural|flagged\s+off", 0.85),
            ("coach", r"additional\s+coach|extra\s+coach", 0.8),
        ]

        best_match = ("other", 0.5)
        for etype, pattern, conf in rules:
            if re.search(pattern, low):
                if re.search(pattern, low[:150]):
                    best_match = (etype, conf)
                    break
                best_match = (etype, conf * 0.9)

        return best_match

    def _extract_stations(self, text: str) -> list[str]:
        """Extract station codes and names."""
        stations = []

        # If no stations directory, return empty list
        if self.stations is None:
            return []

        for m in re.finditer(r"\b([A-Z]{1,5}(?:[0-9]{1,2})?)\b", text):
            code = m.group(1)
            if len(code) >= 2 and re.match(r"^[A-Z][A-Z0-9]{1,4}$", code):
                st = self.stations.get(code)
                if st and st.code not in stations:
                    stations.append(st.code)

        route_texts = []
        for m in re.finditer(r"\b(between|from)\s+(.+?)\s+(?:and|to)\s+(.+?)(?:\s|$|\.)", text, re.I):
            route_texts.append(m.group(2).strip())
            route_texts.append(m.group(3).strip())

        for text_part in route_texts:
            for word in re.split(r"[\s,]+", text_part):
                if len(word) >= 3:
                    st = self.stations.resolve(word)
                    if st and st.code not in stations:
                        stations.append(st.code)

        return stations

    def generate_summary(self, title: str, content: str, process_result: dict) -> str:
        """Generate a human-readable summary of the announcement."""
        event_type = process_result.get("event_type", "other")
        train_nums = process_result.get("train_numbers", [])
        dates = process_result.get("dates", [])
        times = process_result.get("times", [])
        routes = process_result.get("routes", [])
        station_names = process_result.get("station_names", [])

        parts = []

        if event_type == "cancellation":
            parts.append(f"Cancellation announced for train(s): {', '.join(train_nums) if train_nums else 'not specified'}.")
        elif event_type == "diversion":
            parts.append(f"Route change announced for train(s): {', '.join(train_nums) if train_nums else 'not specified'}.")
        elif event_type == "rescheduling":
            parts.append(f"Timetable revision announced for train(s): {', '.join(train_nums) if train_nums else 'not specified'}.")
        elif event_type in ("special", "new_train"):
            parts.append(f"New special train service announced: {', '.join(train_nums) if train_nums else 'not specified'}.")
        elif event_type == "partial_cancellation":
            parts.append(f"Partial cancellation announced.")
        elif event_type == "stoppage":
            parts.append(f"Additional stoppage announced.")
        else:
            parts.append("Railway announcement about train operations.")

        if dates:
            date_str = ", ".join(d.strftime("%d %b %Y") for d in dates[:5])
            parts.append(f"Operating dates: {date_str}.")

        if routes:
            route_desc = " | ".join(f"{r['origin']} → {r['destination']}" for r in routes[:3])
            parts.append(f"Route: {route_desc}.")

        if times:
            parts.append(f"Timing: {', '.join(times[:5])}.")

        return " ".join(parts)


def process_announcement(html: str, url: str, title_override: str = None) -> DetailedAnnouncement:
    """Process an announcement page and extract all train information."""
    from backend.reference.stations import StationDirectory

    base_url = url.rsplit("/", 1)[0] + "/"

    stations_dir = StationDirectory()
    html_extractor = HTMLContentExtractor(stations_dir)
    content_title, content_text = html_extractor.extract_content(html, url)

    if title_override:
        title = title_override
    elif content_title and content_title != "Train Announcement":
        title = content_title
    else:
        title = "Train Announcement"

    pdf_processor = PDFProcessor()
    pdf_links = html_extractor.find_pdf_links(html, base_url)

    attachments = []
    pdf_extractions = {}

    for pdf_url in pdf_links[:5]:
        info = pdf_processor.download_attachment(pdf_url)
        if info:
            attachments.append(info)
            result = pdf_processor.extract_text(info.download_path)
            pdf_extractions[pdf_url] = result

    processor = AnnouncementProcessor(stations_dir)
    combined_text = content_text
    for r in pdf_extractions.values():
        if r.success and r.text:
            combined_text += " " + r.text

    process_result = processor.process_for_trains(title, combined_text)

    summary = processor.generate_summary(title, content_text, process_result)

    confidence = 0.6
    if process_result.get("train_numbers"):
        confidence = 0.85
    if process_result.get("dates"):
        confidence = min(confidence + 0.1, 1.0)
    if process_result.get("event_type") not in ("other",):
        confidence = min(confidence + 0.1, 1.0)

    station_names = []
    for code in process_result.get("stations", []):
        st = stations_dir.get(code) if stations_dir else None
        if st:
            station_names.append(st.name)
        else:
            station_names.append(code)

    return DetailedAnnouncement(
        external_id=url.split("/")[-1] if "/" in url else "unknown",
        title=title,
        content_text=content_text,
        summary=summary,
        event_type=process_result.get("event_type", "other"),
        event_type_confidence=confidence,
        train_numbers=process_result.get("train_numbers", []),
        train_names=process_result.get("train_names", []),
        train_categories=process_result.get("train_categories", []),
        origin_codes=[],
        destination_codes=[],
        stations=process_result.get("stations", []),
        station_names=station_names,
        dates=process_result.get("dates", []),
        times=process_result.get("times", []),
        route_text="",
        is_one_way=False,
        attachments=attachments,
        pdf_extractions=pdf_extractions,
        published_date=None,
        raw_html=html[:5000],
        source_url=url,
        confidence=confidence,
        provenance={
            "train_numbers": "extracted_from_content" if process_result.get("train_numbers") else "not_found",
            "dates": "extracted_from_content" if process_result.get("dates") else "not_found",
            "event_type": "classified_from_content",
        },
        processing_status="completed",
    )