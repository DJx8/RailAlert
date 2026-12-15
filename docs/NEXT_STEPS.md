# Next Steps

## Immediate (Phase 3)

1. **Entity Extractor** - Build `extractor.py` to parse train numbers, stations, dates
2. **Station Reference Data** - Download station list with codes and aliases
3. **Event Classifier** - Implement classification rules for event types

## Near Term (Phase 4-5)

4. **Southern Railway Collector** - Mirror SWR implementation
5. **Route Matcher** - Implement Bengaluru → Thrissur matching logic
6. **Database Integration** - Store extracted events
7. **Duplicate Detection** - Build fingerprints from event data

## Mid Term (Phase 6)

8. **PDF Extraction** - Add PyMuPDF/pdfplumber for document content
9. **Tesseract OCR** - Install and test OCR pipeline
10. **Notification Service** - Implement FCM web push

## Long Term (Phase 7-9)

11. **Next.js Frontend** - Build dashboard
12. **GitHub Actions Cron** - Schedule monitoring
13. **Testing with Historical Data** - Verify accuracy
14. **Deployment** - Configure Vercel/Supabase/Firebase

## Blocked by External Factors

- NTES API access: Not available; continue with scraping
- Official railway APIs: Under construction or require credentials
- PIB RSS: Redirects to generic template; use SWR/SR directly