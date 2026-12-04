"""Synthetic Seattle-inspired fixtures, NOT current attraction facts."""
from math import asin, cos, radians, sin, sqrt, ceil
from .models import validate_request, trip_dates


def haversine(lat1, lon1, lat2, lon2):
    a, b = radians(lat1), radians(lat2)
    dlat, dlon = b - a, radians(lon2 - lon1)
    x = sin(dlat / 2) ** 2 + cos(a) * cos(b) * sin(dlon / 2) ** 2
    return 6371 * 2 * asin(sqrt(min(1, max(0, x))))


def fixture_world(request):
    request = validate_request(request)
    rows = [
        ("art", "Demo City Art Gallery", 47.6074, -122.3380, ["museum", "art"], True, 75, 18, "10:00", "17:00"),
        ("history", "Demo History Collection", 47.6052, -122.3305, ["museum", "history"], True, 60, 12, "10:00", "16:00"),
        ("waterfront", "Demo Harbor Promenade", 47.6077, -122.3430, ["waterfront", "nature"], False, 60, 0, "08:00", "19:00"),
        ("market", "Demo Covered Market", 47.6090, -122.3401, ["food", "culture"], True, 60, 0, "09:00", "17:00"),
        ("garden", "Demo Pocket Garden", 47.6117, -122.3346, ["nature", "art"], False, 45, 0, "08:00", "18:00"),
        ("design", "Demo Design Studio", 47.6124, -122.3302, ["museum", "art"], True, 60, 8, "11:00", "17:00"),
        ("library", "Demo Reading Hall", 47.6065, -122.3325, ["culture", "architecture"], True, 45, 0, "10:00", "18:00"),
        ("pier", "Demo Pier Viewpoint", 47.6100, -122.3455, ["waterfront", "nature"], False, 45, 0, "08:00", "18:00"),
        ("craft", "Demo Craft Exhibition", 47.6134, -122.3376, ["museum", "culture"], True, 60, 10, "10:00", "17:00"),
        ("science", "Demo Discovery Room", 47.6152, -122.3410, ["museum", "science"], True, 75, 15, "09:30", "16:30"),
        ("plaza", "Demo Public Art Plaza", 47.6080, -122.3280, ["art", "architecture"], False, 40, 0, "08:00", "18:00"),
        ("music", "Demo Music Archive", 47.6038, -122.3342, ["museum", "music"], True, 60, 9, "10:00", "17:00"),
    ]
    fields = ["id", "name", "lat", "lon", "tags", "indoor", "duration_min", "price_per_person", "open", "close"]
    venues = []
    for row in rows:
        venue = dict(zip(fields, row))
        venue.update(source_url="https://example.invalid/fixtures/" + venue["id"],
                     source_excerpt="Synthetic fixture for automated testing; hours, fees, and venue are invented.",
                     evidence_status="synthetic", applicable_dates=trip_dates(request))
        venues.append(venue)
    points = [(v["id"], v["lat"], v["lon"]) for v in venues]
    points.append(("start", request["start_lat"], request["start_lon"]))
    routes = {}
    for aid, alat, alon in points:
        for bid, blat, blon in points:
            km = round(haversine(alat, alon, blat, blon) * 1.25, 3)
            routes[f"{aid}|{bid}"] = {"km": km, "minutes": ceil(km / 4.5 * 60), "provider": "synthetic_distance_multiplier"}
    return {"venues": venues, "routes": routes, "weather": {d: {"rain_probability": 15} for d in trip_dates(request)},
            "mode": "demo", "provenance": "Synthetic fixtures only. No live facts or measured pedestrian routes.",
            "warnings": ["Demo data is invented; do not use this itinerary as travel advice."]}
