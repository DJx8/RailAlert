"""Southern Railway (SR) announcement collector.

Collects announcements from SR's press-release listing page.
Target: https://sr.indianrailways.gov.in/documents/press-release

Enhanced with full content extraction, PDF processing, and train data enrichment.
"""
from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import datetime
from typing import Optional

import httpx
from bs4 import BeautifulSoup

HEADERS = {
    "User-Agent": "Opera/9.80 (Windows NT 10.0; Win64; x64) Presto/2.12.388",
    "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
    "Accept-Language": "en-US,en;q=0.9",
}

BASE_URL = "https://sr.indianrailways.gov.in"

GOOD_KEYWORDS = {
    "special", "train", "express", "cancellation", "cancel", "diversion",
    "extension", "continuation", "rescheduling", "stoppage", "schedule", "timings",
    "temporary", "shift", "runs", "regulation", "coach", "overnight", "vande bharat",
    "memu", "demu", "passenger", "superfast", "changes", "pattern"
}

SKIP_PATTERNS = [
    r"government of india", r"ministry of railways", r"accessibility controls",
    r"this indian railways portal", r"developed with the objective",
    r"site under construction", r"copyright", r"disclaimer",
]


@dataclass
class SRAnnouncementContent:
    """Legacy compatibility class - use DetailedAnnouncement for full data."""
    external_id: str
    title: str
    content_text: str
    published_date: Optional[datetime]
    raw_html: str
    source_url: str


class SRCollector:
    def __init__(self, timeout: float = 25.0):
        self.client = httpx.Client(
            headers=HEADERS,
            timeout=timeout,
            follow_redirects=True,
        )

    def close(self):
        self.client.close()

    def get_latest_ids(self) -> list[str]:
        """Fetch press-release listing page and extract document IDs."""
        resp = self.client.get(f"{BASE_URL}/documents/press-release")
        resp.raise_for_status()

        view_ids = set(re.findall(r'/documents/press-release/view/(\d+)', resp.text))
        all_ids = sorted(view_ids, key=int, reverse=True)
        return all_ids

    def fetch_html(self, url: str) -> str:
        """Fetch HTML from a URL."""
        try:
            resp = self.client.get(url, timeout=25.0)
            resp.raise_for_status()
            return resp.text
        except Exception:
            return ""

    def fetch_detail_page(self, doc_id: str) -> BeautifulSoup:
        """Fetch a single announcement detail page by ID (for backward compatibility with tests)."""
        url = f"{BASE_URL}/documents/press-release/view/{doc_id}"
        resp = self.client.get(url)
        resp.raise_for_status()
        return BeautifulSoup(resp.text, "lxml")

    def extract_announcements(self, soup: BeautifulSoup, doc_id: str) -> list[SRAnnouncementContent]:
        """Extract numbered announcement items from a detail page (returns for backward compatibility)."""
        return self.extract_announcement_items(str(soup), doc_id)

    def extract_announcement_items(self, html: str, doc_id: str) -> list[SRAnnouncementContent]:
        """Extract announcement items using heading tags and .org_head divs."""
        soup = BeautifulSoup(html, "lxml")
        announcements = []
        seen_titles = set()

        org_heads = soup.select(".org_head")
        if org_heads:
            for idx, div in enumerate(org_heads[:60], start=1):
                raw = div.get_text(" ", strip=True)
                if len(raw) < 15:
                    continue

                title = re.sub(r"^\d{1,3}\.\s*", "", raw).strip()[:140]

                if title in seen_titles or len(title) < 15:
                    continue
                seen_titles.add(title)

                if any(re.search(pat, title, re.I) for pat in SKIP_PATTERNS):
                    continue

                if not any(kw in title.lower() for kw in GOOD_KEYWORDS):
                    continue

                date_match = re.search(r"(\d{1,2}[-/]\d{1,2}[-/]\d{2,4})", raw)
                pub_date = None
                if date_match:
                    try:
                        d = date_match.group(1).replace("/", "-")
                        pub_date = datetime.strptime(d, "%d-%m-%Y")
                    except ValueError:
                        pass

                preview_href = None
                for a_tag in div.find_all("a", href=True):
                    href = a_tag["href"]
                    if "/preview/" in href:
                        preview_href = href
                        break

                if preview_href:
                    item_id_match = re.search(r"/preview/(\d+)", preview_href)
                    item_id = item_id_match.group(1) if item_id_match else str(idx)
                    external_id = f"sr_preview_{item_id}"
                    if not preview_href.startswith(("http://", "https://")):
                        preview_href = f"{BASE_URL}{preview_href if preview_href.startswith('/') else '/' + preview_href}"
                    source_url = preview_href
                else:
                    external_id = f"sr_{doc_id}_item{idx}"
                    source_url = f"{BASE_URL}/documents/press-release/view/{doc_id}"

                announcements.append(SRAnnouncementContent(
                    external_id=external_id,
                    title=title,
                    content_text=raw[:500],
                    published_date=pub_date,
                    raw_html=raw,
                    source_url=source_url,
                ))

        for idx, h_tag in enumerate(soup.find_all(["h2", "h3", "h4", "h5"]), start=1):
            title = h_tag.get_text(" ", strip=True)[:140]
            if len(title) < 15 or title in seen_titles:
                continue
            seen_titles.add(title)

            if any(re.search(pat, title, re.I) for pat in SKIP_PATTERNS):
                continue

            if not any(kw in title.lower() for kw in GOOD_KEYWORDS):
                continue

            sibling_text = ""
            nxt = h_tag.find_next_sibling()
            if nxt:
                sibling_text = nxt.get_text(" ", strip=True)[:400]

            announcements.append(SRAnnouncementContent(
                external_id=f"sr_{doc_id}_h{idx}",
                title=title,
                content_text=sibling_text,
                published_date=None,
                raw_html=f"<{h_tag.name}>{title}</{h_tag.name}>",
                source_url=f"{BASE_URL}/documents/press-release/view/{doc_id}",
            ))

        return announcements

    def fetch_and_process(self, doc_id: str) -> list:
        """Fetch a document page, extract items, and process each with full announcement extraction."""
        from backend.extractors.announcement_extractor import process_announcement

        page_html = self.fetch_html(f"{BASE_URL}/documents/press-release/view/{doc_id}")
        if not page_html:
            return []

        items = self.extract_announcement_items(page_html, doc_id)

        results = []
        for item in items:
            source_html = self.fetch_html(item.source_url)
            ann = process_announcement(source_html, item.source_url, item.title)

            ann.external_id = item.external_id
            ann.title = item.title
            ann.content_text = item.content_text
            ann.published_date = item.published_date
            ann.raw_html = item.raw_html[:5000]
            ann.source_url = item.source_url

            results.append(ann)

        return results


def collect_all(limit: int = 5) -> list:
    """Synchronous collector for Southern Railway."""
    collector = SRCollector()
    try:
        ids = collector.get_latest_ids()
        results = []
        for doc_id in ids[:limit]:
            items = collector.fetch_and_process(doc_id)
            results.extend(items)
        return results
    finally:
        collector.close()