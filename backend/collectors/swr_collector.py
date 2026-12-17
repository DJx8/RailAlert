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
    "User-Agent": "Opera/9.80 (Windows NT 10.0; Win64; x64) Presto/2.12.388",
    "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
    "Accept-Language": "en-US,en;q=0.9",
}

BASE_URL = "https://swr.indianrailways.gov.in"

GOOD_KEYWORDS = {
    "special", "train", "express", "cancellation", "cancel", "diversion",
    "extension", "continuation", "rescheduling", "stoppage", "schedule", "timings",
    "temporary", "shift", "runs", "regulation", "coach", "overnight"
}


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

        all_ids = sorted(view_ids, key=int, reverse=True)
        return all_ids

    def fetch_detail_page(self, doc_id: str) -> BeautifulSoup:
        """Fetch a single announcement detail page by ID."""
        url = f"{BASE_URL}/documents/press-release/view/{doc_id}"
        resp = self.client.get(url)
        resp.raise_for_status()
        return BeautifulSoup(resp.text, "lxml")

    def extract_announcements(self, soup: BeautifulSoup, doc_id: str) -> list[AnnouncementContent]:
        """Extract numbered announcement items from a detail page using .org_head divs."""
        announcements = []
        seen_titles = set()

        for idx, div in enumerate(soup.select(".org_head")[:50], start=1):
            raw = div.get_text(" ", strip=True)
            if len(raw) < 25:
                continue

            m = re.search(r"(\d{1,3})\.\s*([A-Z][A-Z\s\d\-\/\.:]{15,120})", raw, re.I)
            if not m:
                continue

            item_num = m.group(1)
            title = m.group(2).strip()[:120]
            if title in seen_titles or len(title) < 20:
                continue
            seen_titles.add(title)

            bad = {"px", "solid", "border-radius", "background", "color:", "font-size", "!important"}
            if any(b in title.lower() for b in bad):
                continue

            if not any(kw in title.lower() for kw in GOOD_KEYWORDS):
                continue

            content_start = m.end()
            content = raw[content_start:].strip()[:500]

            date_match = re.search(r'(\d{1,2}[-/]\d{1,2}[-/]\d{2,4})', raw)
            pub_date = None
            if date_match:
                try:
                    d = date_match.group(1).replace("/", "-")
                    pub_date = datetime.strptime(d, "%d-%m-%Y")
                except ValueError:
                    pass

            # Extract individual preview anchor if present (e.g., /documents/press-release/preview/1234)
            preview_href = None
            for a_tag in div.find_all("a", href=True):
                href = a_tag["href"]
                if "/preview/" in href:
                    preview_href = href
                    break

            if preview_href:
                item_id_match = re.search(r"/preview/(\d+)", preview_href)
                item_id = item_id_match.group(1) if item_id_match else item_num
                external_id = f"swr_preview_{item_id}"
                # Normalize to absolute URL
                if not preview_href.startswith(("http://", "https://")):
                    preview_href = f"{BASE_URL}{preview_href if preview_href.startswith('/') else '/' + preview_href}"
                source_url = preview_href
            else:
                external_id = f"{doc_id}_item{item_num}"
                source_url = f"{BASE_URL}/documents/press-release/view/{doc_id}"

            announcements.append(AnnouncementContent(
                external_id=external_id,
                title=title,
                content_text=content,
                published_date=pub_date,
                raw_html=raw,
                source_url=source_url,
            ))
        return announcements

    def fetch_full_content(self, url: str) -> str:
        """Fetch full body content for an announcement preview/view page."""
        try:
            resp = self.client.get(url, timeout=25.0)
            resp.raise_for_status()
            soup = BeautifulSoup(resp.text, 'lxml')
            box = soup.select_one(".about_content") or soup.select_one(".content")
            return box.get_text("\n", strip=True) if box else ""
        except Exception:
            return ""

    def fetch_and_extract(self, doc_id: str) -> list[AnnouncementContent]:
        soup = self.fetch_detail_page(doc_id)
        announcements = self.extract_announcements(soup, doc_id)
        for ann in announcements:
            if "/preview/" in ann.source_url:
                full_content = self.fetch_full_content(ann.source_url)
                if full_content:
                    ann.content_text = full_content
        return announcements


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