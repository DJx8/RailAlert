"""Station directory: code/name lookup, aliases, and geographic neighbour expansion.

Neighbour expansion is computed purely from station coordinates, so it works for
any station the user picks - nothing about a particular city or route is baked in.
"""
from __future__ import annotations

import json
import math
import re
from dataclasses import dataclass, field
from functools import lru_cache
from pathlib import Path

DEFAULT_STATIONS_PATH = Path(__file__).resolve().parents[2] / "data" / "stations.json"

# Renamed cities. Station names in official data still use the old spellings,
# so both directions must resolve to the same station.
OLD_NAMES = {
    "BANGALORE": "BENGALURU",
    "TRIVANDRUM": "THIRUVANANTHAPURAM",
    "COCHIN": "KOCHI",
    "CALICUT": "KOZHIKODE",
    "BELLARY": "BALAPUR",
    "GULBARGA": "KALABURAGI",
    "HUBLI": "HUBBALLI",
    "CHENNAE": "CHENNAI",
    "DELHI": "DELHI",
    "PUNE": "PUNE",
}

# User-friendly aliases for well-known stations or renamed places.
# The value is the code to return.
# Also handles renamed city names (Mysuru->MYS, Mangaluru->MAQ etc.)
STATION_ALIASES = {
    "hazrat nizamuddin": "NZM",
    "nizamuddin": "NZM",
    "smvt bengaluru": "SBC",
    "smvt": "SBC",
    "mangalore central": "MAQ",
    "mangaluru central": "MAQ",
    "mangalore": "MAQ",
    "mangaluru": "MAQ",
    "mysuru": "MYS",
    "mysore": "MYS",
    "shivajinagar": "CSB",
    "shalimar": "SLT",
    "palayam": "PAM",
    "kota": "KOTA",
    "ksr bengaluru": "SBC",
    "ksr": "SBC",
    "k.s.r. bengaluru": "SBC",
    "sir m visvesvaraya terminal": "SBC",
}


@dataclass(frozen=True)
class Station:
    code: str
    name: str
    lat: float | None = None
    lon: float | None = None
    state: str = ""
    zone: str = ""


def _norm(name: str) -> str:
    """Canonical form used for matching user input against official names.

    Official data is inconsistent about doubled letters ("THRISUR" vs the
    commonly typed "Thrissur") and still uses pre-rename city names, so both
    are folded away here rather than special-cased at every call site.
    """
    n = re.sub(r"[^a-z0-9 ]", " ", (name or "").lower())
    n = re.sub(r"\b(junction|jn|city|hat|terminus|town|road|north|south|east|west|c)\b", "", n)
    n = re.sub(r"\s+", " ", n).strip()
    for old, new in OLD_NAMES.items():
        n = n.replace(old.lower(), new.lower())
    # Normalize renamed station name variants (city name changes)
    n = re.sub(r"\b(mysuru)\b", "mysore bengaluru", n)  # Mysuru -> MYS (MYSORE JN)
    n = re.sub(r"\b(mangaluru)\b", "mangalore", n)  # Mangaluru -> MANGALORE CNTL
    return re.sub(r"([a-z])\1+", r"\1", n)


# Minor stops share a base name with the station travellers actually mean
# ("Thrissur Ollur Halt" vs "Thrissur"), so they sort last.
_MINOR = re.compile(r"\b(halt|ph|p.h|cabin|ap|ac|depot|shed|cabine)\b")
_CODE_RE = re.compile(r"^[A-Z]{1,5}(?:[0-9]{1,2})?$")


def _rank(st: Station) -> tuple:
    n = _norm(st.name)
    return (
        1 if _MINOR.search(st.name.lower()) else 0,
        len(n.split()),
        n,
    )


@lru_cache(maxsize=1)
def _load(path: str = "") -> dict[str, Station]:
    p = Path(path) if path else DEFAULT_STATIONS_PATH
    if not p.exists():
        raise FileNotFoundError(
            f"Station dataset missing at {p}. Populate it before using the matcher."
        )
    raw = json.loads(p.read_text(encoding="utf-8"))
    out: dict[str, Station] = {}
    for s in raw:
        code = (s.get("code") or "").strip().upper()
        if not code or code.startswith("XX"):
            continue
        coords = s.get("coordinates") or {}
        out[code] = Station(
            code=code,
            name=(s.get("name") or code).strip(),
            lat=coords.get("latitude"),
            lon=coords.get("longitude"),
            state=(s.get("state") or "").strip(),
            zone=(s.get("zone") or "").strip(),
        )
    return out


class StationDirectory:
    """Look up stations by code, name, or partial name."""

    def __init__(self, path: Path | str = ""):
        self._stations = _load(str(path) if path else "")
        self._by_norm: dict[str, list[Station]] = {}
        for st in self._stations.values():
            self._by_norm.setdefault(_norm(st.name), []).append(st)

    def __len__(self) -> int:
        return len(self._stations)

    def get(self, code: str) -> Station | None:
        return self._stations.get((code or "").strip().upper())

    def resolve(self, query: str) -> Station | None:
        """Resolve a station code or a (best-match) station name.

        A well-formed code that is absent from the dataset is returned as an
        unverified entry with the code as its name: station lists drift as new
        stations open, and refusing to match SMVB would silently drop trains.
        """
        q = (query or "").strip()
        if not q:
            return None
        up = q.upper()
        low = q.lower()

        # Check aliases FIRST (e.g., "ksr" -> SBC, "ksr bengaluru" -> SBC)
        # This handles renamed/re-aliased stations before direct code matches
        if low in STATION_ALIASES:
            code = STATION_ALIASES[low]
            if code in self._stations:
                return self._stations[code]
            return Station(code=code, name=code)

        # Then check direct code match
        if up in self._stations:
            return self._stations[up]

        # Then try name-based resolution
        n = _norm(q)
        exact = self._by_norm.get(n, [])
        if exact:
            return sorted(exact, key=_rank)[0]
        starts = [s for key, vals in self._by_norm.items() if key.startswith(n) for s in vals]
        if starts:
            return sorted(starts, key=_rank)[0]
        if _CODE_RE.fullmatch(up) and up not in self._by_norm:
            return Station(code=up, name=up)
        return None

    def is_known(self, code: str) -> bool:
        return (code or "").strip().upper() in self._stations

    def nearby_codes(self, code: str, radius_km: float) -> set[str]:
        return {st.code for st, _ in self.nearby(code, radius_km)}

    def search(self, query: str, limit: int = 10) -> list[Station]:
        n = _norm(query)
        if not n:
            return []
        out = [s for key, vals in self._by_norm.items() if n in key for s in vals]
        seen, uniq = set(), []
        for s in sorted(out, key=_rank):
            if s.code not in seen:
                seen.add(s.code)
                uniq.append(s)
        return uniq[:limit]

    def nearby(self, code: str, radius_km: float = 25.0) -> list[tuple[Station, float]]:
        """Stations within radius_km of `code`, nearest first (self excluded)."""
        centre = self.get(code)
        if centre is None or centre.lat is None or centre.lon is None:
            return []
        results = []
        for st in self._stations.values():
            if st.code == centre.code or st.lat is None or st.lon is None:
                continue
            d = _haversine_km(centre.lat, centre.lon, st.lat, st.lon)
            if d <= radius_km:
                results.append((st, round(d, 1)))
        return sorted(results, key=lambda x: x[1])


def _haversine_km(lat1: float, lon1: float, lat2: float, lon2: float) -> float:
    r = 6371.0
    p1, p2 = math.radians(lat1), math.radians(lat2)
    dp = p2 - p1
    dl = math.radians(lon2 - lon1)
    a = math.sin(dp / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dl / 2) ** 2
    return 2 * r * math.asin(math.sqrt(a))
