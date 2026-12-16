# Implementation Plan: RailAlert Product Upgrade

**Last Updated:** 2026-12-15

---

## Phase 1: Infrastructure & Reliability (High Priority)
- **Fix Source Link Mapping:** Update `SWRCollector` and `SRCollector` to parse individual item anchor links (`/documents/press-release/preview/<item_id>`) for each announcement.
- **Improve Database Schema:** Enhance `announcements` and `railway_events` tables to support richer extracted fields (train details, provenance, confidence status, content fingerprint).

## Phase 2: Enhanced Intelligence (High Priority)
- **Structured Extraction Pipeline:** Extend `EntityExtractor` to parse specific train details:
    - Train Category (Express, Vande Bharat, MEMU, etc.)
    - Timings (Arrival/Departure, Original vs Revised)
    - Operating Dates (Frequency, End Dates)
- **Provenance System:** Store field-level status (e.g., `verified`, `extracted`, `inferred`, `not_available`).
- **PDF Processing:** Implement optional PDF extraction (PyMuPDF) and OCR (Tesseract) for announcements linked in official documents.

## Phase 3: Impact Analysis & Matching (Medium Priority)
- **Deep Impact Matching:** Upgrade `RouteMatcher` to handle:
    - Train-specific operational categories (diversions, reschedules, etc.)
    - Directionality checks
    - Journey date-based validation
- **Journey Filtering:** Allow users to specify journey dates in the `SavedRoute`.

## Phase 4: UI/UX Redesign (Medium Priority)
- **Dashboard Upgrade:** Redesign using modern components (Tailwind, React/Next.js).
- **Rich Cards:** Display structured event info (Type, Train #, Route, Dates, Impact Reason).
- **Search & Filters:** Implement robust filtering by zone, event type, date, and station.

## Phase 5: Notifications & Deployment (Low Priority)
- **FCM Integration:** Set up Firebase Cloud Messaging for relevant journey alerts.
- **Cron Jobs:** Configure GitHub Actions cron for continuous monitoring.
