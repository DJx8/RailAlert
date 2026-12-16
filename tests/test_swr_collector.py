"""Tests for SWR collector module."""
from pathlib import Path
import re
import sys

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import pytest
from bs4 import BeautifulSoup

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from backend.collectors.swr_collector import SWRCollector, AnnouncementContent, collect_all


@pytest.fixture
def collector():
    """SWS collector with timeout."""
    c = SWRCollector(timeout=25.0)
    yield c
    c.close()


class TestSWRCollector:
    def test_get_latest_ids(self, collector):
        ids = collector.get_latest_ids()
        assert len(ids) >= 2, "Should find at least view pages"
        assert all(id_.isdigit() for id_ in ids)

    def test_fetch_detail_page(self, collector):
        soup = collector.fetch_detail_page("518")
        assert soup is not None
        assert len(soup.select(".org_head")) > 0

    def test_extract_first_page_announcements(self, collector):
        soup = collector.fetch_detail_page("518")
        results = collector.extract_announcements(soup, "518")
        assert len(results) >= 5, f"Expected 5+ announcements, got {len(results)}"

    def test_special_train_in_title(self, collector):
        soup = collector.fetch_detail_page("518")
        results = collector.extract_announcements(soup, "518")
        special = [r for r in results if "special" in r.title.lower()]
        assert len(special) >= 3, "Should find special train announcements"

    def test_title_contains_train_keywords(self, collector):
        soup = collector.fetch_detail_page("518")
        results = collector.extract_announcements(soup, "518")
        keywords = ["special", "train", "express", "cancellation",
                    "diversion", "extension", "stoppage", "schedule", "runs", "continuation"]
        filtered = [r for r in results if any(kw in r.title.lower() for kw in keywords)]
        assert len(filtered) >= 3, f"Filtered {len(results)} -> {len(filtered)}, need 3+"
        for r in filtered:
            assert any(kw in r.title.lower() for kw in keywords), f"No keyword in {r.title}"

    def test_collect_all_returns_valid(self, collector):
        anns = collect_all(limit=2)
        assert len(anns) >= 1
        for a in anns:
            assert (
                a.external_id.startswith("518")
                or a.external_id.startswith("514")
                or a.external_id.startswith("swr_preview_")
            ), a.external_id
            assert len(a.title) > 0
            assert a.source_url.startswith("https://swr.indianrailways.gov.in")


if __name__ == "__main__":
    pytest.main([__file__, "-v"])