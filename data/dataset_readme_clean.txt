#  Indian Railway Data (Open Dataset)

[![License: MIT](https://img.shields.io/badge/License-MIT-yellow.svg)](https://opensource.org/licenses/MIT)
[![Dataset](https://img.shields.io/badge/Data%20Format-JSON-blue.svg)](https://www.json.org/)
[![Stations](https://img.shields.io/badge/Stations-8%2C990%2B-orange.svg)](#-stationsjson)
[![Trains](https://img.shields.io/badge/Trains-5%2C208%2B-green.svg)](#-trainsjson)

A structured, comprehensive, and developer-friendly open dataset of the **Indian Railways network**. This repository contains clean JSON datasets covering **8,990+ railway stations** (with geocoded coordinates, state, zone, and address) and **5,208+ trains** (with full route schedules, halt timings, journey days, and running days).

---

##  Dataset Summary

| File | Description | Records | File Size | Key Features |
| :--- | :--- | :--- | :--- | :--- |
| [`stations.json`](./stations.json) | Railway station directory | **8,990** | ~1.9 MB | Station codes, names, states, railway zones, addresses, latitude & longitude |
| [`trains.json`](./trains.json) | Train master directory & schedules | **5,208** | ~96.6 MB | Train number, name, type, source, destination, weekly running days, distance, ordered route with arrival/departure times |

---

##  Data Schemas & Structure

### 1. `stations.json`

An array of JSON objects representing Indian Railway stations.

```json
[
  {
    "code": "BDHL",
    "name": "Badhal",
    "state": "Rajasthan",
    "zone": "NWR",
    "address": "Kishangarh Renwal, Rajasthan",
    "coordinates": {
      "longitude": 75.4516454,
      "latitude": 27.2520587
    }
  }
]
```

#### Field Specifications:

| Field | Type | Description | Example |
| :--- | :--- | :--- | :--- |
| `code` | `string` | Unique IRCTC / Indian Railways station code | `"NDLS"`, `"BDHL"` |
| `name` | `string` | Official name of the station | `"New Delhi"`, `"Badhal"` |
| `state` | `string` | State / Union Territory where the station is located | `"Rajasthan"`, `"Delhi"` |
| `zone` | `string` | Railway Zone code (e.g., NR, NWR, SR, CR, WR, ER, ECR) | `"NWR"` |
| `address` | `string` | Locality / city and state address | `"Kishangarh Renwal, Rajasthan"` |
| `coordinates.latitude` | `number` | Latitude coordinate (WGS84 decimal degrees) | `27.2520587` |
| `coordinates.longitude` | `number` | Longitude coordinate (WGS84 decimal degrees) | `75.4516454` |

---

### 2. `trains.json`

An array of JSON objects representing trains operating across India with complete route details and intermediate stops.

```json
[
  {
    "trainNumber": "12951",
    "trainName": "MUMBAI TEJAS RAJDHANI",
    "type": "Raj",
    "source": {
      "code": "MMCT",
      "name": "MUMBAI CENTRAL"
    },
    "destination": {
      "code": "NDLS",
      "name": "NEW DELHI"
    },
    "runningDays": {
      "SUN": true,
      "MON": true,
      "TUE": true,
      "WED": true,
      "THU": true,
      "FRI": true,
      "SAT": true
    },
    "overallDistanceKm": 1386,
    "completeOrderedRoute": [
      {
        "sequence": 1,
        "stationCode": "MMCT",
        "stationName": "MUMBAI CENTRAL",
        "arrivalTime": null,
        "departureTime": "17:00:00",
        "journeyDay": 1,
        "distance": 0
      },
      {
        "sequence": 2,
        "stationCode": "BVI",
        "stationName": "BORIVALI",
        "arrivalTime": "17:22:00",
        "departureTime": "17:24:00",
        "journeyDay": 1,
        "distance": 30
      },
      {
        "sequence": 8,
        "stationCode": "NDLS",
        "stationName": "NEW DELHI",
        "arrivalTime": "08:32:00",
        "departureTime": null,
        "journeyDay": 2,
        "distance": 1386
      }
    ]
  }
]
```

#### Field Specifications:

| Field | Type | Description |
| :--- | :--- | :--- |
| `trainNumber` | `string` | 5-digit Indian Railways train number (e.g. `"12951"`, `"04601"`) |
| `trainName` | `string` | Official name of the train |
| `type` | `string` | Category (e.g., `Raj` (Rajdhani), `SF` (Superfast), `Exp` (Express), `Pass` (Passenger), `MEMU`, `DEMU`, `Drnt` (Duronto), `GR` (Garib Rath)) |
| `source` | `object` | Origin station containing `code` and `name` |
| `destination` | `object` | Terminating station containing `code` and `name` |
| `runningDays` | `object` | Days of the week (`SUN`-`SAT`) with boolean flags indicating active schedule |
| `overallDistanceKm` | `number` | Total journey distance in kilometers |
| `completeOrderedRoute` | `array` | Sequential list of all stopping stations and halts |
|  `sequence` | `number` | Stop order index (starts at 1) |
|  `stationCode` | `string` | Station code for this stop |
|  `stationName` | `string` | Station name for this stop |
|  `arrivalTime` | `string` \| `null` | Arrival time in `HH:MM:SS` (or `null` at origin) |
|  `departureTime` | `string` \| `null` | Departure time in `HH:MM:SS` (or `null` at destination) |
|  `journeyDay` | `number` | Day count of the journey (1 for day 1, 2 for day 2, etc.) |
|  `di