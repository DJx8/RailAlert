# RailAlert Architecture

## Overview

RailAlert is a railway announcement monitoring platform that collects official Indian Railways announcements, extracts structured data, matches against user-saved routes, and sends notifications.

## Data Flow

```
Official Railway Sources (SWR, SR)
    ↓
Source Collectors (swr_collector.py, sr_collector.py)
    ↓
Announcement Extraction (entity_extractor.py)
    ↓
Event Classification (event_classifier.py)
    ↓
Route Matching (route_matcher.py)
    ↓
Database Storage (PostgreSQL/SQLite)
    ↓
Notification Generation
    ↓
Push Notifications (Firebase Cloud Messaging)
    ↓
User Dashboard (Next.js frontend)
```

## Key Design Decisions

### 1. HTML Scraping over API

**Decision**: Scrape the official railway websites directly.

**Rationale**: 
- No public API exists for Indian Railways announcements
- NTES endpoints return 000/302/503 errors
- Official API (railways.gov.in/mascs) is under construction
- SWR/SR sites have consistent HTML patterns for announcement listings

### 2. Hybrid Storage Strategy

**Decision**: Use SQLite in development, PostgreSQL (Supabase) for production.

**Rationale**:
- Supabase Free tier auto-pauses after 7 days of inactivity (bad for monitoring)
- SQLite ensures no pause issues during development
- Migration path via Alembic migrations

### 3. Search-Based Discovery

**Decision**: Use `/documents/search?keyword=...` endpoint for announcement discovery.

**Rationale**:
- Lists announcements across categories (special trains, cancellations, etc.)
- Contains announcement titles with train numbers and dates
- Works better than crawling individual pages

### 4. Event Classification via Regex Rules

**Decision**: Deterministic rule-based classification first, AI/LMM as fallback.

**Rationale**:
- Indian railway announcements have consistent naming patterns
- "Special trains", "Cancellation", "Diversion", "Extension" are keyword-based
- AI can be added later for complex PDF extraction

## Module Structure

```
backend/
├── collectors/
│   ├── swr_collector.py    # South Western Railway
│   ├── sr_collector.py     # Southern Railway  
│   └── ntes_collector.py   # Future: NTES timetable
├── extractors/
│   ├── announcement_extractor.py
│   └── pdf_extractor.py
├── classifiers/
│   └── event_classifier.py
├── matcher/
│   └── route_matcher.py
├── database/
│   └── session.py
├── services/
│   └── notification_service.py
└── main.py                 # FastAPI entry point
```

## Database Schema

See docs/DATABASE.md for full schema. Key tables:

- `announcements` - Raw announcements with source URL
- `railway_events` - Structured events (train number, date, type)
- `stations` - Station codes and aliases
- `saved_routes` - User-defined routes to monitor
- `event_types` - Enum for NEW_SPECIAL_TRAIN, CANCELLATION, etc.

## Limitations

1. **JavaScript-heavy pages**: Some announcement content requires rendered HTML
2. **PDF extraction**: Scanned PDFs need OCR (Tesseract not pre-installed on target systems)
3. **Rate limiting**: Must respect 1-2 req/second to railway sites
4. **Content changes**: Railway site structure may change without notice