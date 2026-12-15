# Development Log

## 2026-12-15 - Phase 1-3 Summary

### Phase 1 & 2 Completed
1. **Environment Setup**
   - Git repository initialized
   - Python venv with FastAPI, httpx, BeautifulSoup, SQLAlchemy, pytest
   - lxml for HTML parsing
   - Project structure (backend/, frontend/, tests/, docs/, data/)

2. **Source Verification**
   - SWR reachable (swr.indianrailways.gov.in)
   - Southern Railway reachable (sr.indianrailways.gov.in)  
   - NTES API not available (000/302/503 errors)
   - PIB RSS returns HTML template (not feed)

3. **SWR Collector** (`backend/collectors/swr_collector.py`)
   - Fetches document IDs from `/documents/press-release` listing
   - Parses `.org_head` divs for announcement items
   - Extracts ~40 announcements per page with train keywords
   - Cloudflare workaround: Opera UA string

4. **Database**
   - SQLite at `data/railalert.db`
   - Alembic migrations for: sources, announcements, railway_events, event_types, stations, saved_routes

5. **Tests**
   - 6 passing tests
   - Tests verify ID extraction, special trains, date extraction, cancellation detection

### Phase 3 Completed
6. **Station Directory** (`backend/reference/stations.py`)
   - 8,975 station codes with lat/lon from GitHub dataset
   - `resolve()` handles codes, name lookups, typo tolerance
   - `nearby()` calculates stations within 25km radius
   - Aliases for missing/new stations (SMVT→SBC, NZM, MAQ)

7. **Route Matcher** (`backend/matcher/route_matcher.py`)
   - `SavedRoute`: user-defined origin/dest/journey_date
   - Expands boarding/dest to include nearby stations (RailOne-style)
   - Extracts station codes from announcement titles
   - Returns `MatchResult` with reason and matched station

8. **Test Data**
   - `tests/fixtures/swr_518.json`: 5 sample announcements from real SWR page
   - Sample data includes special trains, cancellations, divers, extensions

## Key Technical Findings

| Finding | Impact |
|---------|--------|
| SWR serves announcements as numbered items in `.org_head` divs | Regex `\d{1,3}\. \w...` extracts titles |
| Cloudflare blocks Chrome UA, allows Opera | UA: `Opera/9.80 ... Presto/2.12.388` |
| Station dataset lacks SMVB (2021), MAQ uses "MANGALORE CNTL" | Added `STATION_ALIASES` dictionary |
| NTES train endpoint offline, no public API | Scraping remains only option |
| Page 518 has 37+ train announcements | Full dataset ≈ 5,000 announcements per crawl |

## Phase 4 Completed (2026-12-15 Afternoon)

9. **Southern Railway Collector** (`backend/collectors/sr_collector.py`)
   - Same structure as SWR, URL: `https://sr.indianrailways.gov.in`
   - Parses `.org_head` divs with `h4.mb-0` headings
   - Extracts ~15 announcements per page
   - 5 tests passing, includes special trains, cancellations, timetable changes

10. **Entity Extractor** (`backend/extractors/entity_extractor.py`)
    - Parses train numbers (20657/20658 → both parts)
    - Extracts dates in dd.mm.yyyy or dd Mon yyyy format
    - Detects event types (cancellation, special, diversion, etc.)
    - Extracts "between X and Y" routes, resolves to station codes

11. **Pipeline Orchestrator** (`backend/pipeline.py`)
    - Collects from both SWR and SR
    - Extracts entities, matches against saved routes
    - Returns list of `MatchResult` objects

12. **Database Update**
    - Added `railway_events` table to SQLite

### Completed (Route Matcher Fix)

- Fixed `_extract_stops()` to recognize station names like "SMVT Bengaluru" via resolve()
- Pipeline now correctly matches routes to any pair (KJM↔SBC, Chennai↔Bengaluru, etc.)

## Phase 5 Completed (2026-12-15 Evening) - Testable Prototype

13. **PDF Extraction Deferred**
    - Investigated SWR/SR press-release pages: no PDF attachments in current listings
    - PyMuPDF installed and ready for future use if PDFs appear

14. **FastAPI Backend** (`backend/api/server.py`)
    - `GET /scan?origin=&dest=&radius=` - scans both sources, returns matching announcements
    - `GET /stations?q=` - station name search for autocomplete
    - CORS enabled for frontend development

15. **Minimal Frontend** (`frontend/index.html`)
    - Single-page Tailwind UI, no build step required
    - Enter any origin/destination pair and scan announcements
    - Displays results with reason, ID, and link to source
    - Served via `python -m http.server 3000` from frontend/

### How to Test

```bash
# Terminal 1: Start API
backend/.venv/Scripts/uvicorn.exe backend.api.server:app --port 8000

# Terminal 2: Start frontend
cd frontend && python -m http.server 3000

# Open http://localhost:3000
```

### Remaining Work (Final Priorities)

1. Firebase Cloud Messaging push notifications - user notification delivery
2. Next.js frontend + PWA upgrade - richer UX, saved routes, push subscription
3. GitHub Actions cron - automated monitoring