"""South Western Railway announcement collector.

Collects announcements from SWR's press-release listing page.
Target: https://swr.indianrailways.gov.in/documents/press-release
"""
from __future__ import annotations
import re
from dataclasses import dataclass
from datetime import datetime
from typing import Optional
import httpx
from bs4 import BeautifulSoup

HEADERS = {
    "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36",
    "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
    "Accept-Language": "en-US,en;q=0.9",
}

BASE_URL = "https://swr.indianrailways.gov.in"


@dataclass
class AnnouncementSummary:
    external_id: str
    title: str
    url: str
    published_date: Optional[datetime]
    is_pdf: bool = False


@dataclass
class AnnouncementContent:
    external_id: str
    title: str
    content_text: str
    published_date: Optional[datetime]
    raw_html: str
    source_url: str


class SWRCollector:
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
        h = resp.text

        view_ids = set(re.findall(r'/documents/press-release/view/(\d+)', h))
        preview_ids = set(re.findall(r'/documents/press-release/preview/(\d+)', h))

        all_ids = sorted(view_ids | preview_ids, key=int, reverse=True)
        return all_ids

    def fetch_detail_page(self, doc_id: str) -> Optional[BeautifulSoup]:
        """Fetch a single announcement detail page by ID."""
        url = f"{BASE_URL}/documents/press-release/view/{doc_id}"
        resp = self.client.get(url)
        resp.raise_for_status()
        return BeautifulSoup(resp.text, "lxml")

    def extract_announcements(self, soup: BeautifulSoup, doc_id: str) -> list[AnnouncementContent]:
        """Extract numbered announcement items from a detail page."""
        h = str(soup)
        t = re.sub(r'<[^>]+>', ' ', h)
        t = re.sub(r'\s+', ' ', t).strip()

        announcements = []
        pattern = r'(\d{1,3})\.\s*([^.]{20,150})\s*(?=\d{1,3}\.|$|^)'
        for m in re.finditer(pattern, t, re.IGNORECASE):
            item_num = m.group(1)
            title = m.group(2).strip()[:120]
            if len(title) < 20:
                continue

            content_start = m.end()
            next_match = re.search(r'\s*\d{1,3}\.\s*(?:Special|I\.|II\.)', t[content_start:])
            if next_match:
                content_end = content_start + next_match.start()
            else:
                content_end = min(content_start + 800, len(t))

            content = t[content_start:content_end].strip()

            date_match = re.search(r'(\d{1,2}[-/]\d{1,2}[-/]\d{2,4})', content)
            pub_date = None
            if date_match:
                try:
                    d = date_match.group(1).replace("/", "-")
                    pub_date = datetime.strptime(d, "%d-%m-%Y")
                except ValueError:
                    pass

            if len(title) < 20:
                continue

            # Filter out CSS snippets and non-announcements
            bad_keywords = ['px', 'solid', 'border-radius', 'background', 'color:', 'font-size', '!important']
            if any(kw in title for kw in bad_keywords):
                continue

            # Only include train-related or railway announcements
            good_keywords = ['special', 'train', 'express', 'cancellation', 'cancel', 'diversion',
                           'extension', 'continuation', 'rescheduling', 'stoppage', 'change',
                           'temporary', 'shift', 'overtime', 'holiday', 'shift', 'runs']
            if not any(kw in title.lower() for kw in good_keywords):
                continue

            content_start = m.end()
            next_match = re.search(r'\s*\d{1,3}\.\s*(?:Special|I\.|II\.)', t[content_start:])
            if next_match:
                content_end = content_start + next_match.start()
            else:
                content_end = min(content_start + 800, len(t))

            content = t[content_start:content_end].strip()

            date_match = re.search(r'(\d{1,2}[-/]\d{1,2}[-/]\d{2,4})', content)
            pub_date = None
            if date_match:
                try:
                    d = date_match.group(1).replace("/", "-")
                    pub_date = datetime.strptime(d, "%d-%m-%Y")
                except ValueError:
                    pass

            announcements.append(AnnouncementContent(
                external_id=f"{doc_id}_item{item_num}",
                title=title,
                content_text=content[:500],
                published_date=pub_date,
                raw_html=content,
                source_url=f"{BASE_URL}/documents/press-release/view/{doc_id}",
            ))
        return announcements

    def fetch_and_extract(self, doc_id: str) -> list[AnnouncementContent]:
        soup = self.fetch_detail_page(doc_id)
        if soup:
            return self.extract_announcements(soup, doc_id)
        return []


def collect_all(limit: int = 10) -> list[AnnouncementContent]:
    """Synchronous collector for use in tests."""
    collector = SWRCollector()
    try:
        ids = collector.get_latest_ids()
        results = []
        for doc_id in ids[:limit]:
            items = collector.fetch_and_extract(doc_id)
            results.extend(items)
        return results
    finally:
        collector.close()


def main():
    announcements = collect_all(limit=5)
    for a in announcements:
        print(f"[{a.external_id}] {a.title[:80]}")
        print(f"  Date: {a.published_date}")
        print(f"  URL: {a.source_url}")
        print()


if __name__ == "__main__":
    main()