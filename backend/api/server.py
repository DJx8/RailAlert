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

def format_date(dt: Optional[datetime]) -> Optional[str]:
    return dt.strftime("%Y-%m-%d") if dt else None

def format_date_list(dates) -> list[str]:
    return [d.strftime("%Y-%m-%d") if hasattr(d, 'strftime') else str(d) for d in (dates or [])]

@app.get("/scan")
async def scan(origin: str, dest: str, radius: float = 25.0, journey_date: Optional[str] = None):
    jd = None
    if journey_date:
        try:
            jd = datetime.strptime(journey_date, "%Y-%m-%d")
        except ValueError:
            jd = None
    matches = collect_all(origin, dest, radius_km=radius, journey_date=jd)
    return [
        {
            "id": m.announcement.external_id,
            "title": m.announcement.title,
            "summary": getattr(m.announcement, "summary", ""),
            "content_text": getattr(m.announcement, "content_text", "") or "",
            "reason": m.reason,
            "url": m.announcement.source_url,
            "impact": m.impact,
            "impact_explanation": m.reason,
            "event_type": m.event_type,
            "event_type_label": {
                "cancellation": "CANCELLATION",
                "partial_cancellation": "PARTIAL CANCELLATION",
                "diversion": "DIVERSION",
                "rescheduling": "RESCHEDULING",
                "regulation": "REGULATION",
                "extension": "EXTENDED",
                "change_of_terminal": "TERMINAL CHANGE",
                "stoppage": "ADDITIONAL STOPPAGE",
                "special": "SPECIAL TRAIN",
                "new_train": "NEW TRAIN",
                "timings": "TIMETABLE REVISION",
                "coach": "ADDITIONAL COACH",
                "other": "OTHER ANNOUNCEMENT",
            }.get(m.event_type, "OTHER ANNOUNCEMENT"),
            "train_numbers": m.train_numbers or [],
            "train_names": getattr(m, "train_names", []) or [],
            "train_categories": getattr(m, "train_categories", []) or [],
            "train_category": m.train_category or "not_specified",
            "train_name": m.train_name or "not_specified",
            "origin_code": m.origin_code or "not_specified",
            "destination_code": m.destination_code or "not_specified",
            "origin_name": lambda: stations_dir.get(m.origin_code).name if m.origin_code and stations_dir.get(m.origin_code) else None,
            "destination_name": lambda: stations_dir.get(m.destination_code).name if m.destination_code and stations_dir.get(m.destination_code) else None,
            "stations": m.stations or [],
            "station_names": m.station_names or [],
            "dates": format_date_list(m.dates),
            "times": m.times or [],
            "is_one_way": bool(m.is_one_way),
            "confidence": m.confidence,
            "confidence_label": self._confidence_label(m.confidence) if hasattr(self, '_confidence_label') else self._default_confidence_label(m.confidence),
            "provenance": m.provenance or {},
            "route_text": m.route_text or "",
            "attachments_count": len(getattr(m.announcement, "attachments", []) or []),
            "pdf_extraction_done": len(getattr(m.announcement, "pdf_extractions", {}) or {}) > 0,
            "information_completeness": self._compute_completeness(m),
        }
        for m in matches
    ]

def _default_confidence_label(conf: float) -> str:
    if conf >= 0.9:
        return "Verified from official announcement"
    elif conf >= 0.7:
        return "Extracted from official announcement"
    elif conf >= 0.5:
        return "Inferred from announcement"
    else:
        return "Limited information extracted"

def _compute_completeness(m) -> dict:
    """Compute what information was actually found in the announcement."""
    has_train_num = bool(m.train_numbers)
    has_train_name = bool(m.train_name)
    has_dates = bool(m.dates)
    has_times = bool(m.times)
    has_route = bool(m.stations)
    has_stops = len(m.stations) > 2 if m.stations else False
    has_attachments = len(getattr(m.announcement, "attachments", []) or []) > 0
    pdf_processed = len(getattr(m.announcement, "pdf_extractions", {}) or {}) > 0

    return {
        "train_number": has_train_num,
        "train_name": has_train_name,
        "operating_dates": has_dates,
        "timings": has_times,
        "route_stops": has_route,
        "detailed_stops": has_stops,
        "pdf_attachments": has_attachments,
        "pdf_extracted": pdf_processed,
        "total_fields": sum([has_train_num, has_train_name, has_dates, has_times, has_route, has_attachments, pdf_processed]),
        "status": "complete" if all([has_train_num, has_dates, has_route]) else "partial" if has_train_num else "minimal",
    }

@app.get("/stations")
async def get_stations(q: str):
    return [{"code": s.code, "name": s.name} for s in stations_dir.search(q, limit=10)]

@app.post("/feedback")
async def feedback(feedback: dict):
    """Receive feedback on an announcement (positive/negative feedback)."""
    corrections_file = os.path.join(os.path.dirname(__file__), "..", "data", "corrections.json")
    try:
        if os.path.exists(corrections_file):
            with open(corrections_file, "r") as f:
                data = json.load(f)
    except Exception:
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

@app.get("/announcement/{ann_id}")
async def get_announcement_details(ann_id: str):
    """Get detailed information for a specific announcement."""
    from backend.collectors.swr_collector import SWRCollector
    from backend.collectors.sr_collector import SRCollector
    from backend.extractors.announcement_extractor import process_announcement

    swr = SWRCollector()
    sr = SRCollector()

    try:
        # Try to find in recent announcements
        for collector, base_url in [(swr, SWRCollector), (sr, SRCollector)]:
            ids = collector.get_latest_ids()
            for doc_id in ids[:5]:
                items = collector.fetch_and_process(doc_id)
                for item in items:
                    if item.external_id == ann_id:
                        return {
                            "id": item.external_id,
                            "title": item.title,
                            "summary": item.summary,
                            "content_text": item.content_text,
                            "event_type": item.event_type,
                            "train_numbers": item.train_numbers,
                            "train_names": item.train_names,
                            "train_categories": item.train_categories,
                            "origin_code": getattr(item, 'origin_code', None),
                            "destination_code": getattr(item, 'destination_code', None),
                            "stations": item.stations,
                            "station_names": item.station_names,
                            "dates": [d.strftime("%Y-%m-%d") if d else None for d in item.dates],
                            "times": item.times,
                            "confidence": item.confidence,
                            "provenance": item.provenance,
                            "attachments": [
                                {"filename": a.filename, "url": a.url, "size": a.size}
                                for a in getattr(item, 'attachments', [])
                            ],
                            "pdf_extraction_success": all(
                                r.success for r in getattr(item, 'pdf_extractions', {}).values()
                            ),
                            "source_url": item.source_url,
                        }
        raise HTTPException(status_code=404, detail="Announcement not found")
    finally:
        swr.close()
        sr.close()
