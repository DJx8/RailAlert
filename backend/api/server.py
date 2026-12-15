from fastapi import FastAPI, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from datetime import datetime
from typing import Optional
from backend.pipeline import collect_all
from backend.reference.stations import StationDirectory

app = FastAPI()

# Allow CORS for development
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_methods=["*"],
    allow_headers=["*"],
)

stations_dir = StationDirectory()

@app.get("/scan")
async def scan(origin: str, dest: str, radius: float = 25.0):
    matches = collect_all(origin, dest, radius_km=radius)
    return [
        {
            "id": m.announcement.external_id,
            "title": m.announcement.title,
            "reason": m.reason,
            "url": m.announcement.source_url,
        }
        for m in matches
    ]

@app.get("/stations")
async def get_stations(q: str):
    return [{"code": s.code, "name": s.name} for s in stations_dir.search(q, limit=10)]
