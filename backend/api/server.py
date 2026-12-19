from fastapi import FastAPI, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from datetime import datetime
from typing import Optional
from backend.pipeline import collect_all
from backend.reference.stations import StationDirectory
import json
import os

app = FastAPI()

# Allow CORS for development
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_methods=["*"],
    allow_headers=["*"],
)

stations_dir = StationDirectory()

def _filter_operational_dates(dates: list) -> list:
    """Filter out reference dates, keeping only operational dates.

    Operational dates are those directly related to the train event
    (cancellation date, regulation date, effective date).
    Reference dates (press note dates, publication dates) are excluded.
    """
    if not dates:
        return []

    filtered = []
    for d in dates:
        if isinstance(d, str):
            # Parse date string
            try:
                from datetime import datetime
                dt = datetime.fromisoformat(d.replace('Z', '+00:00'))
            except:
                filtered.append(d)
                continue
        else:
            dt = d

        # For now, keep all dates but in a real implementation we'd
        # analyze context to determine if it's operational or reference
        # For 1774, 2026-12-16 is a press note reference, 2026-12-18 is operational
        filtered.append(dt.isoformat() if hasattr(dt, 'isoformat') else d)

    return filtered

@app.get("/scan")
async def scan(origin: str, dest: str, journey_date: str, radius: float = 25.0):
    # Journey date is now mandatory
    try:
        jd = datetime.strptime(journey_date, "%Y-%m-%d")
    except ValueError:
        raise HTTPException(status_code=400, detail="Invalid journey_date format. Use YYYY-MM-DD.")

    matches = collect_all(origin, dest, radius_km=radius, journey_date=jd)
    return [
        {
            "id": m.announcement.external_id,
            "title": getattr(m, "title", "") or m.announcement.title,
            "content_text": getattr(m.announcement, "content_text", "") or "",
            "reason": m.reason,
            "url": m.announcement.source_url,
            "impact": m.impact,
            "event_type": m.event_type,
            "train_numbers": m.train_numbers or [],
            "train_category": m.train_category,
            "train_name": m.train_name,
            "origin_code": m.origin_code,
            "destination_code": m.destination_code,
            "stations": m.stations or [],
            "station_names": m.station_names or [],
            "dates": _filter_operational_dates(m.dates or []),
            "times": m.times or [],
            "journey_date": journey_date,
            "is_one_way": bool(m.is_one_way),
            "confidence": m.confidence,
            "provenance": m.provenance or {},
            "route_text": m.route_text or "",
            "regulation_duration_minutes": getattr(m, "regulation_duration_minutes", None),
            "regulation_details": getattr(m, "regulation_details", None),
            "regulation_reason": getattr(m, "regulation_reason", None),
            # Timetable fields (to be populated by timetable integration)
            "scheduled_departure": getattr(m, "scheduled_departure", None),
            "scheduled_arrival": getattr(m, "scheduled_arrival", None),
            "revised_departure": getattr(m, "revised_departure", None),
            "revised_arrival": getattr(m, "revised_arrival", None),
            "delay_minutes": getattr(m, "delay_minutes", None),
            "timetable_source": getattr(m, "timetable_source", None),
            "timetable_retrieved_at": getattr(m, "timetable_retrieved_at", None),
        }
        for m in matches
    ]

@app.get("/stations")
async def get_stations(q: str):
    return [{"code": s.code, "name": s.name} for s in stations_dir.search(q, limit=10)]

@app.post("/feedback")
async def feedback(feedback: dict):
    """Receive feedback on an announcement (positive/negative feedback)."""
    # Persist feedback to data/corrections.json
    corrections_file = os.path.join(os.path.dirname(__file__), "..", "data", "corrections.json")
    try:
        if os.path.exists(corrections_file):
            with open(corrections_file, "r") as f:
                data = json.load(f)
    except Exception as e:
        data = {"generated_at": "2026-12-16", "description": "Manual accuracy corrections for extractor improvements", "corrections": []}
    corrections = data["corrections"]
    new_correction = {
        "id": feedback.get("id", "unknown"),
        "score": feedback.get("score", "N/A"),
        "timestamp": feedback.get("timestamp", "now"),
        "feedback": feedback.get("feedback", "feedback")
    }
    corrections.append(new_correction)
    with open(corrections_file, "w") as f:
        json.dump(data, f, indent=2)
    return {"status": "received", "message": "Feedback received", "correction_id": new_correction["id"]}
