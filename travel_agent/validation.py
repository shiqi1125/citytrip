"""Terminal-outcome checks shared by tools and the final evaluation grader."""
from .planner import validate_plan


def contradictions(request, world):
    result = []
    minimum = round(request['travelers'] * request['days'] * request['meal_per_person_day'] * 1.1, 2)
    if minimum > request['budget'] + .01:
        result.append({'code':'meal_budget', 'minimum_cost':minimum, 'budget':request['budget']})
    venues = {v['id']:v for v in world['venues']}
    required = set(request['mandatory_ids']) | {s['venue_id'] for s in request['locked_stops']}
    for vid in sorted(required):
        if vid in request['closed_ids'] or venues.get(vid, {}).get('closed'):
            result.append({'code':'required_closed','venue_id':vid})
    return result


def terminal_issues(request, world, plan):
    if not isinstance(plan, dict):
        return ['Answer must be an object.']
    status = plan.get('status')
    if status == 'infeasible':
        expected = contradictions(request, world)
        proof = plan.get('contradictions', [])
        if not expected or not isinstance(proof, list) or not proof:
            return ['Infeasibility requires a structured contradiction certificate.']
        if any(p not in expected for p in proof):
            return ['Contradiction certificate does not match the constraints and evidence.']
        # A free-text claim must not contradict a mechanically checked certificate.
        explanation = str(plan.get('explanation', '')).lower()
        if any(s in explanation for s in ('not closed','every requested visit is possible','all constraints can be satisfied')):
            return ['Explanation contradicts its infeasibility certificate.']
        return []
    if status == 'needs_evidence':
        known = {v['id'] for v in world['venues']}
        required = set(request['mandatory_ids']) | {s['venue_id'] for s in request['locked_stops']}
        return [] if required - known else ['Missing-evidence status needs a missing required venue.']
    if status == 'no_feasible_plan_found':
        return [] if plan.get('issues') else ['Unresolved search must disclose its validation issues.']
    if status not in ('feasible','conditional'):
        return ['No validated terminal plan.']
    try:
        issues = validate_plan(request, world, plan)
        venues = {v['id']:v for v in world['venues']}
        for day in plan['days']:
            for stop in day.get('stops', []):
                v = venues.get(stop.get('venue_id'), {})
                if any(stop.get(k) != v.get(k) for k in ('name','source_url','source_excerpt')):
                    issues.append('Venue identity or cited evidence differs from the source record.')
        return issues
    except (ValueError, TypeError, KeyError, AttributeError):
        return ['Malformed plan fields.']
