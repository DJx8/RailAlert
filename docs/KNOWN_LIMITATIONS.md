# Known Limitations

## Phase 5 Upgrade Audit Findings (Dec 15, 2026)

- **Source Link Generation:** Previously, all announcements pointed to parent listing pages. Fixed in Phase 5 audit by extracting individual preview anchors (`/documents/press-release/preview/<id>`).
- **Ambiguous Source Text:** Some announcements lack explicit train numbers/timings in the page text; these fields will be marked as "Not specified in announcement" rather than fabricated.
- **No Official API:** Indian Railways does not provide unrestricted APIs for press releases. Scraping respects robots.txt, rate limiting, and user-agent headers.

## Data Source Limitations

### No Public API for Announcements
- NTES endpoints return 000/302/503 errors
- Official API (mascs.indianrailways.gov.in) is under construction
- **Workaround**: HTML scraping of SWR/SR announcement pages

### JavaScript-Rendered Content
- Announcement detail pages require JavaScript rendering for full content
- Some PDF attachments are scanned images (OCR required)
- **Workaround**: Extract text from searchable PDFs; Tesseract OCR as fallback

### Inconsistent HTML Structure
- Site templates may change without notice
- CSS inline styles pollute extracted text
- **Mitigation**: Filter known CSS patterns, use robust regex extraction

## Platform Limitations

### Supabase Free Tier
- Database auto-pauses after 7 days of inactivity
- **Workaround**: Use SQLite for monitoring; Vercel functions trigger keep-alive

### GitHub Actions Cron
- Public repos only; private repos get 2000 min/month
- Cron auto-disables after 60 days of inactivity
- **Workaround**: Make repo public; add status checks

### Web Push Notifications
- iOS Safari does not support web push in regular tabs
- Requires PWA installation (Add to Home Screen on iOS)
- **Mitigation**: Desktop browsers (Chrome/Firefox/Safari) supported

### Tesseract OCR
- Not pre-installed on many systems
- Required for scanned PDF announcements
- **Mitigation**: Try text extraction first; fall back to OCR only when needed

## Functional Limitations

### Route Matching
- Initial implementation matches Bengaluru ↔ Thrissur
- Station aliases require manual mapping
- Train numbers need verification from official sources

### Notification Deduplication
- Relies on (source_id, external_id, train_number, journey_date) fingerprint
- May miss updates to revised announcements

### Date Handling
- Multiple date formats: DD-MM-YYYY, DD/MM/YYYY, DD.MM.YYYY
- Some announcements use relative dates ("from December 2026")