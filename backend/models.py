from dataclasses import dataclass
from datetime import datetime
from typing import Optional

@dataclass
class Source:
    id: Optional[int]
    name: str
    base_url: str
    source_type: str
    last_checked: Optional[datetime] = None

@dataclass
class Announcement:
    id: Optional[int]
    source_id: int
    external_id: str
    title: str
    url: str
    published_at: Optional[datetime]
    raw_html: Optional[str]
    pdf_url: Optional[str]
    processed_at: Optional[datetime]
    is_relevant: bool = False

@dataclass
class RailwayEvent:
    id: Optional[int]
    announcement_id: int
    train_number: Optional[int]
    event_type: str
    journey_date: Optional[datetime]
    affected_stations: Optional[str]
    details: Optional[str]
    confidence: float
    processed_at: Optional[datetime] = None

@dataclass
class Station:
    code: str
    name: str
    state: Optional[str] = None
    aliases: Optional[str] = None
    lat: Optional[float] = None
    lon: Optional[float] = None