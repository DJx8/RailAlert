# RailAlert

**Railway Special-Train Monitoring & Notification Platform**

A personal railway alert platform that monitors official Indian Railways announcements and notifies users about relevant changes to their saved routes.

## Quick Links

- [Architecture Overview](docs/ARCHITECTURE.md)
- [Development Log](docs/DEVELOPMENT_LOG.md)
- [Known Limitations](docs/KNOWN_LIMITATIONS.md)
- [Next Steps](docs/NEXT_STEPS.md)

## Current Status

**Phase 1-2 Complete**: Collector prototype working

- SWR collector successfully extracts train announcements
- 37+ announcements found on sample page
- Unit tests: 6 passed
- Database schema ready

## Technology Stack

| Layer | Technology |
|-------|------------|
| Backend | Python 3.12, FastAPI, httpx, BeautifulSoup |
| Database | SQLite (dev), PostgreSQL via Supabase (prod) |
| Frontend | Next.js, TypeScript, Tailwind CSS |
| Notifications | Firebase Cloud Messaging |
| Scheduling | GitHub Actions cron |

## Development Setup

```bash
# Clone and enter project
git clone <repo-url>
cd RailAlert

# Create virtual environment
python -m venv backend/.venv
source backend/.venv/Scripts/activate

# Install dependencies
pip install -r requirements.txt

# Initialize database
alembic upgrade head

# Run collector test
python backend/collectors/swr_collector.py
```

## Architecture

```
Railway Sources → Collector → Extractor → Classifier → Matcher → Database → Notifications
```

See [ARCHITECTURE.md](docs/ARCHITECTURE.md) for details.

## Disclaimer

This is a personal project for monitoring Indian Railway announcements. Data is scraped from official websites with rate limiting. Always verify information before making travel decisions.

## License

MIT - Free to use and modify