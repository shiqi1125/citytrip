"""Request validation without optional framework dependencies."""
from copy import deepcopy
from datetime import date, timedelta
import math
import re


def default_request():
    return {"start_date": (date.today() + timedelta(days=1)).isoformat(), "days": 3,
            "travelers": 2, "budget": 300.0, "meal_per_person_day": 20.0,
            "daily_start": "09:00", "daily_end": "18:00", "max_walk_km": 6.0,
            "start_lat": 47.6097, "start_lon": -122.3331,
            "interests": ["museum", "waterfront"], "mandatory_ids": [],
            "locked_stops": [], "closed_ids": [], "rain_dates": []}


def minutes(value):
    if not isinstance(value, str) or not re.fullmatch(r"(?:[01]\d|2[0-3]):[0-5]\d", value):
        raise ValueError("Time must use HH:MM in the range 00:00–23:59")
    hour, minute = map(int, value.split(":"))
    return hour * 60 + minute


def clock(value):
    value = int(value)
    return f"{value // 60:02d}:{value % 60:02d}"


def trip_dates(request):
    start = date.fromisoformat(request["start_date"])
    return [(start + timedelta(days=i)).isoformat() for i in range(request["days"])]


def validate_request(request):
    if not isinstance(request, dict):
        raise ValueError("Request must be a JSON object")
    result = default_request()
    result.update(deepcopy(request))
    try:
        value = result["start_date"]
        if not isinstance(value, str) or not re.fullmatch(r"\d{4}-\d{2}-\d{2}", value):
            raise ValueError()
        date.fromisoformat(value)
    except (ValueError, TypeError):
        raise ValueError("start_date must be a valid YYYY-MM-DD date") from None
    for key, low, high in (("days", 2, 3), ("travelers", 1, 12)):
        value = result[key]
        if type(value) is not int or not low <= value <= high:
            raise ValueError(f"{key} must be an integer from {low} to {high}")
    for key, low, high in (("budget", 0, 100000), ("meal_per_person_day", 0, 1000),
                          ("max_walk_km", 0.1, 40), ("start_lat", -90, 90),
                          ("start_lon", -180, 180)):
        value = result[key]
        if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value) or not low <= value <= high:
            raise ValueError(f"{key} must be a finite number from {low} to {high}")
        result[key] = float(value)
    if minutes(result["daily_end"]) - minutes(result["daily_start"]) < 60:
        raise ValueError("daily_end must be at least one hour after daily_start")
    for key in ("interests", "mandatory_ids", "closed_ids", "rain_dates"):
        values = result[key]
        if not isinstance(values, list) or len(values) > 30 or any(not isinstance(v, str) or len(v) > 100 for v in values):
            raise ValueError(f"{key} must be a list of at most 30 short strings")
        result[key] = list(dict.fromkeys(values))
    dates = trip_dates(result)
    if any(value not in dates for value in result["rain_dates"]):
        raise ValueError("rain_dates must fall inside the trip")
    locks = result["locked_stops"]
    if not isinstance(locks, list) or len(locks) > 12:
        raise ValueError("locked_stops must be a list of at most 12 stops")
    seen = set()
    for lock in locks:
        if not isinstance(lock, dict) or not isinstance(lock.get("venue_id"), str) or not lock["venue_id"]:
            raise ValueError("Each locked stop needs a venue_id")
        if lock["venue_id"] in seen:
            raise ValueError("A venue cannot be locked more than once")
        seen.add(lock["venue_id"])
        if lock.get("date") not in dates:
            raise ValueError("Locked stop date must fall inside the trip")
        t = minutes(lock.get("start"))
        if not minutes(result["daily_start"]) <= t < minutes(result["daily_end"]):
            raise ValueError("Locked start must fall inside the daily time window")
    if len(set(result["mandatory_ids"]) | seen) > 12:
        raise ValueError("At most 12 mandatory or locked venues are supported")
    return result
