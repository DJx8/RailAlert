# Project Audit: RailAlert

**Audit Date:** 2026-12-15  
**Scope:** Complete inspection of backend collectors, entity extractors, route matchers, database schema, API, and frontend UI.

---

## 1. Executive Summary
RailAlert has successfully implemented a prototype pipeline that scrapes Indian Railways zone portals (South Western Railway & Southern Railway), extracts announcement metadata and text using BeautifulSoup and regex, resolves station names and codes via an 8,975-station directory with Haversine distance-based nearby station expansion (±25km), and evaluates route impacts for saved user journeys.

However, several critical limitations and bugs were identified during this audit:
1. **Source Link Bug:** All announcements currently linked back to the parent listing page (`/documents/press-release/view/<doc_id>`) instead of their unique individual item preview pages (`/documents/press-release/preview/<item_id>`).
2. **Shallow Entity Extraction:** Train numbers, names, operating dates, and operational category classifications were partially rule-based but lacked rigorous verification provenance, structured JSON storage for rich fields, and PDF text extraction.
3. **Simplified Impact Matching:** The journey impact analysis reported binary states ("Boarding station impacted" / "Destination station impacted") without detailing specific schedule changes, train categories, directionality, or precise operating dates.
4. **Basic UI:** The test dashboard was a minimal single-page HTML file (`frontend/index.html`) lacking comprehensive filtering, journey date selection, and rich event cards.

---

## 2. Component Inspection

| Component | File Path | Implementation Status | Key Issues / Findings |
|---|---|---|---|
| **SWR Collector** | `backend/collectors/swr_collector.py` | Working | Extracts `.org_head` divs. Uses Opera UA to bypass Cloudflare. **Bug:** Used parent listing URL for `source_url`. |
| **SR Collector** | `backend/collectors/sr_collector.py` | Working | Extracts `.org_head` / headings. **Bug:** Used parent listing URL for `source_url`. |
| **Entity Extractor** | `backend/extractors/entity_extractor.py` | Working | Extracts train numbers, dates, event types, and station name spans. Lacks structured train category and timing parsing. |
| **Route Matcher** | `backend/matcher/route_matcher.py` | Working | Expands origin/dest via Haversine distance (`±25km`). Resolves station aliases (SMVT → SBC, etc.). |
| **Database & Migrations** | `alembic/versions/001_initial.py`, `data/railalert.db` | Working | SQLite database with tables: `sources`, `announcements`, `railway_events`, `event_types`, `stations`, `saved_routes`. |
| **FastAPI API** | `backend/api/server.py` | Working | `/scan` and `/stations` endpoints returning JSON. |
| **Frontend UI** | `frontend/index.html` | Working | Single-page Tailwind CSS dashboard for testing route scans. |

---

## 3. Root Cause Analysis: Source Links
Inspection of the HTML DOM for SWR and SR detail pages revealed that each `.org_head` container includes an anchor tag containing an individual preview link:
`href="/documents/press-release/preview/<item_id>"`
By updating the collectors to extract this anchor href, we can guarantee that every announcement card opens the exact official document page.
