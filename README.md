# RailAlert

**Railway Announcement Monitor & Impact Analyzer**

RailAlert monitors official Indian Railways press releases and alerts you if your specific journey is affected by cancellations, regulations, diversions, or special train operations.

## Key Features

- **Date-Aware Matching**: Mandatory journey date input ensures you only see announcements that actually impact your travel day.
- **Advanced Entity Extraction**: Automatically extracts train numbers, stations, and operational dates (including complex recurring patterns like "Dec. 18, 25, Jan. 1, and 8").
- **Impact Classification**: Categorizes events as `affected`, `potentially_affected`, or `info_new_option`.
- **Timetable Integration**: Built-in reference data for major trains to calculate regulation delays and revised timings.
- **Clean UI**: Simple, responsive interface built with Tailwind CSS.

## Current Status

**Phase 2 Complete**: Core extraction and matching engine fully functional.

- **Collectors**: SWR and SR collectors implemented.
- **Extraction**: Robust regex-based entity extraction with reference date filtering.
- **Testing**: 40+ regression tests covering date-aware matching, recurring dates, and station resolution.
- **Frontend**: Functional dashboard for route impact checking.

## Technology Stack

| Layer | Technology |
|-------|------------|
| Backend | Python 3.12, FastAPI, httpx, BeautifulSoup |
| Database | SQLite (local) |
| Frontend | HTML5, JavaScript (ES6+), Tailwind CSS |
| Testing | Pytest |

## Development Setup

```bash
# Clone and enter project
git clone <repo-url>
cd RailAlert

# Create virtual environment
python -m venv backend/.venv
# On Windows:
backend\.venv\Scripts\activate
# On Unix/macOS:
source backend/.venv/bin/activate

# Install dependencies
pip install -r requirements.txt

# Run servers (requires .claude/launch.json or manual uvicorn)
# API:
uvicorn backend.api.server:app --port 8002 --reload
# Frontend:
python -m http.server 3000 --directory frontend
```

## Architecture

```
Railway Sources → Collector → Extractor (Per-Train Sectioning) → Matcher (Route + Date) → Results UI
```

## Disclaimer

This is a personal project for monitoring Indian Railway announcements. Data is scraped from official websites. Always verify information via official channels (NTES/IRCTC) before making travel decisions.

## License

MIT - Free to use and modify
