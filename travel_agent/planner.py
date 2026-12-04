"""Deterministic trip planner and independent constraint validator."""
from copy import deepcopy
import math
from .models import validate_request, trip_dates, minutes, clock

BUFFER_MIN = 10
CONTINGENCY = 0.10
RAIN_THRESHOLD = 60
MAX_STOPS = 4


def _finite(value):
    return isinstance(value, (int, float)) and not isinstance(value, bool) and math.isfinite(value)


def _route(world, source, target):
    value = world.get("routes", {}).get(f"{source}|{target}")
    if not isinstance(value, dict) or not _finite(value.get("km")) or not _finite(value.get("minutes")):
        return None
    if value["km"] < 0 or value["minutes"] < 0:
        return None
    return value


def _hours(venue, day):
    try:
        if "hours" in venue:
            value = venue["hours"].get(day)
            if not isinstance(value, dict):
                return None
            opening, closing = minutes(value["open"]), minutes(value["close"])
        else:
            opening, closing = minutes(venue["open"]), minutes(venue["close"])
        return (opening, closing) if closing > opening else None
    except (ValueError, TypeError, KeyError):
        return None


def _rain(request, world, day):
    value = world.get("weather", {}).get(day, {}).get("rain_probability")
    return day in request["rain_dates"] or (_finite(value) and value >= RAIN_THRESHOLD)


def _venue_ok(request, world, venue, day):
    if venue["id"] in request["closed_ids"] or venue.get("closed"):
        return False
    if _rain(request, world, day) and not venue.get("indoor", False):
        return False
    if not _hours(venue, day):
        return False
    return (_finite(venue.get("price_per_person")) and venue["price_per_person"] >= 0
            and _finite(venue.get("duration_min")) and 10 <= venue["duration_min"] <= 600)


def _price(request, venue):
    return round(venue["price_per_person"] * request["travelers"], 2)


def _meals(request):
    return round(request["travelers"] * request["days"] * request["meal_per_person_day"], 2)


def _total(request, activity):
    return round((activity + _meals(request)) * (1 + CONTINGENCY), 2)


def _stop(venue, start, leg, request):
    return {"venue_id": venue["id"], "name": venue["name"], "start": clock(start),
            "end": clock(start + venue["duration_min"]), "price": _price(request, venue),
            "lat": venue.get("lat"), "lon": venue.get("lon"),
            "source_url": venue.get("source_url", ""), "source_excerpt": venue.get("source_excerpt", ""),
            "evidence_status": venue.get("evidence_status", "unverified"),
            "leg_km": leg["km"], "leg_minutes": leg["minutes"], "buffer_minutes": BUFFER_MIN}


def _day(day, stops, world):
    back = _route(world, stops[-1]["venue_id"], "start") if stops else {"km": 0, "minutes": 0}
    return {"date": day, "stops": stops,
            "walking_km": round(sum(s["leg_km"] for s in stops) + (back or {}).get("km", 0), 3),
            "cost": round(sum(s["price"] for s in stops), 2),
            "return_leg": back, "return_time": clock(minutes(stops[-1]["end"]) + back["minutes"] + BUFFER_MIN) if stops and back else None}


def validate_plan(request, world, plan):
    """Recompute constraints from world; never trust planner cost/route claims."""
    request = validate_request(request)
    issues = []
    if not isinstance(plan, dict) or not isinstance(plan.get("days"), list):
        return ["Plan must contain a days list"]
    venues = {v["id"]: v for v in world.get("venues", [])}
    expected = trip_dates(request)
    days = plan["days"]
    if [d.get("date") for d in days] != expected:
        issues.append("Trip dates must appear exactly once in chronological order")
    seen = set()
    activity_total = 0.0
    lock_matches = set()
    for day in days:
        date_str = day.get("date", "")
        stops = day.get("stops", [])
        if not isinstance(stops, list) or not stops:
            issues.append(f"{date_str}: at least one activity is required")
            continue
        previous_id, previous_end = "start", minutes(request["daily_start"])
        km, day_cost = 0.0, 0.0
        for stop in stops:
            vid = stop.get("venue_id")
            venue = venues.get(vid)
            if not venue:
                issues.append(f"{date_str}: unknown venue {vid}")
                continue
            if vid in seen:
                issues.append(f"{vid}: duplicate venue")
            seen.add(vid)
            if vid in request["closed_ids"] or venue.get("closed"):
                issues.append(f"{vid}: venue is closed")
            if _rain(request, world, date_str) and not venue.get("indoor", False):
                issues.append(f"{vid}: outdoor activity conflicts with rain policy")
            try:
                start, end = minutes(stop.get("start")), minutes(stop.get("end"))
            except ValueError:
                issues.append(f"{vid}: invalid activity time")
                continue
            hours = _hours(venue, date_str)
            if not hours or start < hours[0] or end > hours[1]:
                issues.append(f"{vid}: activity outside verified opening window")
            duration = venue.get("duration_min")
            if not _finite(duration) or end - start < duration:
                issues.append(f"{vid}: insufficient visit duration")
            if start < minutes(request["daily_start"]) or end > minutes(request["daily_end"]) or end <= start:
                issues.append(f"{vid}: activity outside daily time window")
            if start < previous_end:
                issues.append(f"{vid}: overlapping activities")
            leg = _route(world, previous_id, vid)
            if leg is None:
                issues.append(f"{previous_id} to {vid}: route unavailable")
            else:
                km += leg["km"]
                if start < previous_end + leg["minutes"] + BUFFER_MIN:
                    issues.append(f"{vid}: insufficient travel time and buffer")
                if not _finite(stop.get("leg_km")) or abs(stop["leg_km"] - leg["km"]) > .01:
                    issues.append(f"{vid}: reported route distance differs from evidence")
            price = venue.get("price_per_person")
            if not _finite(price) or price < 0:
                issues.append(f"{vid}: admission price is unknown")
            else:
                expected_price = _price(request, venue)
                day_cost += expected_price
                if not _finite(stop.get("price")) or abs(stop["price"] - expected_price) > .01:
                    issues.append(f"{vid}: incorrect party admission cost")
            if not venue.get("source_url") or not venue.get("source_excerpt"):
                issues.append(f"{vid}: decisive source evidence missing")
            for index, lock in enumerate(request["locked_stops"]):
                if vid == lock["venue_id"] and date_str == lock["date"] and stop["start"] == lock["start"]:
                    lock_matches.add(index)
            previous_id, previous_end = vid, end
        back = _route(world, previous_id, "start")
        if back is None:
            issues.append(f"{date_str}: return-to-start route unavailable")
        else:
            km += back["km"]
            if previous_end + back["minutes"] + BUFFER_MIN > minutes(request["daily_end"]):
                issues.append(f"{date_str}: return journey exceeds daily end")
        if km > request["max_walk_km"] + .001:
            issues.append(f"{date_str}: daily walking limit exceeded")
        if not _finite(day.get("walking_km")) or abs(day["walking_km"] - km) > .01:
            issues.append(f"{date_str}: walking total excludes or misstates a route")
        if not _finite(day.get("cost")) or abs(day["cost"] - day_cost) > .01:
            issues.append(f"{date_str}: activity cost subtotal is incorrect")
        activity_total += day_cost
    for vid in request["mandatory_ids"]:
        if vid not in seen:
            issues.append(f"{vid}: mandatory stop missing")
    for index, lock in enumerate(request["locked_stops"]):
        if index not in lock_matches:
            issues.append(f"{lock['venue_id']}: locked date or start time was not preserved")
    expected_total = _total(request, activity_total)
    if expected_total > request["budget"] + .01:
        issues.append("Total including meals and 10% contingency exceeds budget")
    if not _finite(plan.get("total_cost")) or abs(plan["total_cost"] - expected_total) > .01:
        issues.append("Reported total must include meals and 10% contingency")
    return list(dict.fromkeys(issues))


def _interest(request, venue):
    return 10 + 8 * len(set(request["interests"]) & set(venue.get("tags", [])))


def _draft(request, world, strategy):
    venues = world.get("venues", [])
    remaining = sorted(venues, key=lambda v: (-_interest(request, v), v["id"]))
    days, total = [], 0.0
    for day in trip_dates(request):
        stops, current, prior, distance = [], minutes(request["daily_start"]), "start", 0.0
        pool = list(remaining)
        if strategy == "no_feedback":
            pool.sort(key=lambda v: ((_route(world, "start", v["id"]) or {}).get("minutes", 10000), -_interest(request, v)))
        for venue in pool:
            if len(stops) == 3:
                break
            leg = _route(world, prior, venue["id"])
            back = _route(world, venue["id"], "start")
            if not leg or not _finite(venue.get("price_per_person")) or not _finite(venue.get("duration_min")):
                continue
            opening = _hours(venue, day)
            start = max(current + leg["minutes"] + BUFFER_MIN, opening[0] if opening else current)
            end = start + venue["duration_min"]
            if strategy == "react":
                if not _venue_ok(request, world, venue, day) or not back:
                    continue
                if end > opening[1] or end + back["minutes"] + BUFFER_MIN > minutes(request["daily_end"]):
                    continue
                if distance + leg["km"] + back["km"] > request["max_walk_km"]:
                    continue
                if _total(request, total + _price(request, venue)) > request["budget"]:
                    continue
            stops.append(_stop(venue, start, leg, request))
            total += _price(request, venue)
            distance += leg["km"]
            current, prior = end, venue["id"]
            remaining.remove(venue)
        days.append(_day(day, stops, world))
    return days


def _day_options(request, world, date_str, used, available_money, previous):
    locks = sorted([l for l in request["locked_stops"] if l["date"] == date_str], key=lambda l: l["start"])
    lock_ids = {l["venue_id"] for l in request["locked_stops"]}
    by_id = {v["id"]: v for v in world.get("venues", [])}
    candidates = [v for v in by_id.values() if v["id"] not in used and _venue_ok(request, world, v, date_str)]
    old = {(s["venue_id"], d["date"], s["start"]) for d in (previous or {}).get("days", []) for s in d["stops"]}
    # states: score, stops, last time, walk without return, cost, completed locks
    states = [(0.0, [], minutes(request["daily_start"]), 0.0, 0.0, 0)]
    finished = []
    for depth in range(MAX_STOPS):
        expanded = []
        for score, stops, end, distance, cost, lock_index in states:
            prior = stops[-1]["venue_id"] if stops else "start"
            taken = {s["venue_id"] for s in stops}
            for venue in candidates:
                vid = venue["id"]
                if vid in taken:
                    continue
                lock = locks[lock_index] if lock_index < len(locks) else None
                if vid in lock_ids and (lock is None or vid != lock["venue_id"]):
                    continue
                leg, back = _route(world, prior, vid), _route(world, vid, "start")
                if leg is None or back is None:
                    continue
                hours = _hours(venue, date_str)
                start = max(end + leg["minutes"] + BUFFER_MIN, hours[0])
                matched = lock is not None and lock["venue_id"] == vid
                if matched:
                    target = minutes(lock["start"])
                    if start > target:
                        continue
                    start = target
                finish = start + venue["duration_min"]
                if lock and not matched:
                    to_lock = _route(world, vid, lock["venue_id"])
                    if to_lock is None or finish + to_lock["minutes"] + BUFFER_MIN > minutes(lock["start"]):
                        continue
                if finish > hours[1] or finish + back["minutes"] + BUFFER_MIN > minutes(request["daily_end"]):
                    continue
                if distance + leg["km"] + back["km"] > request["max_walk_km"] + .001:
                    continue
                new_cost = cost + _price(request, venue)
                if new_cost > available_money + .001:
                    continue
                new_stops = stops + [_stop(venue, start, leg, request)]
                mandatory = 1000 if vid in request["mandatory_ids"] else 0
                keep = 8 if (vid, date_str, clock(start)) in old else 0
                new_score = score + _interest(request, venue) + mandatory + keep - leg["km"] * 1.5
                new_state = (new_score, new_stops, finish, distance + leg["km"], new_cost, lock_index + int(matched))
                expanded.append(new_state)
                if new_state[-1] == len(locks):
                    finished.append(new_state)
        expanded.sort(key=lambda state: (-state[0], state[4], state[2]))
        states = expanded[:70]
    # Retain different venue subsets so day-one greed does not consume the only
    # feasible mandatory stop for another day.
    finished.sort(key=lambda state: (-state[0], state[4], state[2]))
    unique = {}
    for state in finished:
        key = tuple(sorted(s["venue_id"] for s in state[1]))
        if key not in unique:
            unique[key] = state
    return list(unique.values())[:32]


def _search(request, world, previous):
    # Each state retains actual used venues, itinerary, exact subtotal and score.
    frontier = [(0.0, set(), [], 0.0)]
    max_activity = request["budget"] / 1.1 - _meals(request)
    for day in trip_dates(request):
        expanded = []
        for score, used, days, cost in frontier:
            options = _day_options(request, world, day, used, max_activity - cost, previous)
            for day_score, stops, _, _, day_cost, _ in options:
                new_used = used | {s["venue_id"] for s in stops}
                expanded.append((score + day_score, new_used, days + [_day(day, stops, world)], cost + day_cost))
        expanded.sort(key=lambda state: (-state[0], state[3]))
        # Preserve distinct used sets; route permutations no longer matter after return.
        dedup = {}
        for state in expanded:
            key = tuple(sorted(state[1]))
            if key not in dedup:
                dedup[key] = state
        frontier = list(dedup.values())[:24]
        if not frontier:
            return None
    for _, used, days, cost in frontier:
        if set(request["mandatory_ids"]) <= used:
            candidate = {"days": days, "total_cost": _total(request, cost)}
            if not validate_plan(request, world, candidate):
                return days
    return None


def plan_trip(request, world, strategy="plan_repair", previous=None):
    request = validate_request(request)
    if strategy not in ("fixed", "react", "plan_repair", "no_feedback"):
        raise ValueError("Unknown strategy")
    if not isinstance(world, dict) or not isinstance(world.get("venues"), list) or len(world["venues"]) > 30:
        raise ValueError("World must contain at most 30 venues")
    trace = [{"stage": "intake", "message": "Normalized constraints; controller is deterministic, not an LLM benchmark."},
             {"stage": "research", "message": f"Received {len(world['venues'])} candidates and {len(world.get('routes', {}))} route records."}]
    proven = []
    missing = []
    contradictions = []
    venues = {v["id"]: v for v in world["venues"]}
    required = set(request["mandatory_ids"]) | {l["venue_id"] for l in request["locked_stops"]}
    if _total(request, 0) > request["budget"]:
        proven.append("Meal allowance plus 10% contingency already exceeds the budget")
        contradictions.append({'code': 'meal_budget', 'minimum_cost': _total(request, 0), 'budget': request['budget']})
    for vid in required:
        if vid not in venues:
            missing.append(f"Required venue {vid} is absent from the available evidence; research or clarification is needed")
        elif vid in request["closed_ids"] or venues[vid].get("closed"):
            proven.append(f"Required venue {vid} is closed")
            contradictions.append({'code': 'required_closed', 'venue_id': vid})
    days = _draft(request, world, strategy) if strategy != "plan_repair" else None
    if strategy == "plan_repair" and not proven and not missing:
        trace.append({"stage": "plan", "message": "Searching feasible visit orders with return travel, costs, weather and locked stops."})
        days = _search(request, world, previous)
    if days is None:
        days = [_day(d, [], world) for d in trip_dates(request)]
    total_activity = sum(d["cost"] for d in days)
    plan = {"status": "pending", "days": days, "total_cost": _total(request, total_activity),
            "activity_cost": round(total_activity, 2), "meal_cost": _meals(request),
            "contingency_cost": round((total_activity + _meals(request)) * CONTINGENCY, 2),
            "issues": [], "trace": trace, "mode": world.get("mode", "unknown"),
            "provenance": world.get("provenance", "Unspecified source provenance"),
            "warnings": list(world.get("warnings", [])), "request": request,
            "strategy": strategy, "controller_type": "deterministic", "locked_stops": deepcopy(request["locked_stops"])}
    plan['contradictions'] = contradictions
    plan["issues"] = list(dict.fromkeys(proven + missing + validate_plan(request, world, plan)))
    if plan["issues"]:
        plan["status"] = "infeasible" if proven else "needs_evidence" if missing else "no_feasible_plan_found" if strategy == "plan_repair" else "constraint_violations"
    else:
        conditional = world.get("mode") != "demo" or any(s["evidence_status"] not in ("synthetic", "verified", "source_backed") for d in days for s in d["stops"])
        plan["status"] = "conditional" if conditional else "feasible"
    trace.append({"stage": "validate", "message": f"Independent validator found {len(plan['issues'])} issue(s)."})
    if previous:
        old = {(d["date"], s["venue_id"], s["start"]) for d in previous.get("days", []) for s in d["stops"]}
        new = {(d["date"], s["venue_id"], s["start"]) for d in days for s in d["stops"]}
        plan["changes"] = {"removed_or_moved": [list(x) for x in sorted(old - new)],
                           "added_or_moved": [list(x) for x in sorted(new - old)], "preserved": len(old & new)}
        trace.append({"stage": "repair", "message": f"Preserved {len(old & new)} exact stop slots; user locks remain hard constraints."})
    if plan["status"] == "no_feasible_plan_found":
        plan["warnings"].append("Bounded search found no feasible plan; this is not proof that no plan exists.")
    return plan
