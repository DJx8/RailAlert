"""Tests for Southern Railway collector module."""
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import pytest

from backend.collectors.sr_collector import SRCollector, collect_all, SRAnnouncementContent


@pytest.fixture
def collector():
    """SR collector with timeout."""
    c = SRCollector(timeout=25.0)
    yield c
    c.close()


class TestSRCollector:
    def test_get_latest_ids(self, collector):
        ids = collector.get_latest_ids()
        assert len(ids) >= 2, "Should find at least view pages"
        assert all(id_.isdigit() for id_ in ids)

    def test_fetch_detail_page(self, collector):
        soup = collector.fetch_detail_page("812")
        assert soup is not None
        tags = soup.find_all(['h1', 'h2', 'h3', 'h4', 'h5', 'h6'])
        assert len(tags) > 0, "Should have heading elements"

    def test_extract_first_page_announcements(self, collector):
        soup = collector.fetch_detail_page("812")
        results = collector.extract_announcements(soup, "812")
        assert len(results) >= 5, f"Expected 5+ announcements, got {len(results)}"

    def test_extract_content_has_trains(self, collector):
        soup = collector.fetch_detail_page("812")
        results = collector.extract_announcements(soup, "812")
        # At least some should mention trains/special etc
        train_related = [r for r in results if any(k in r.title.lower()
                           for k in ["train", "special", "express", "cancel", "diversion"])]
        assert len(train_related) >= 3, "Should find train-related announcements"

    def test_collect_all_returns_valid(self, collector):
        anns = collect_all(limit=2)
        assert len(anns) >= 1
        for a in anns:
            assert a.external_id.startswith("sr_")
            assert len(a.title) > 0
            assert a.source_url.startswith("https://sr.indianrailways.gov.in")


if __name__ == "__main__":
    pytest.main([__file__, "-v"])