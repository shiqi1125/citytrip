"""Frozen task dataset with independent constructive answers, not planner outputs."""
import csv
import hashlib
import itertools
import json
from copy import deepcopy
from pathlib import Path
from travel_agent.models import default_request, trip_dates, minutes, clock
from travel_agent.fixtures import fixture_world

ROOT = Path(__file__).resolve().parents[1]
FAMILIES = ['preferences','budget','rain','closures','mandatory','locked','short_day','route_outage','followup','impossible']


def witness(req, world):
    """Exhaustively enumerate one activity/day. Sufficient witness, not an optimal plan.

    This oracle does not call the production planner, its helpers or validator.
    It only certifies feasibility when it constructs an explicit legal schedule.
    """
    dates = trip_dates(req)
    for selection in itertools.permutations(world['venues'],req['days']):
        ids={v['id'] for v in selection}
        if not set(req['mandatory_ids']) <= ids: continue
        days=[]; cost=0
        for date,v in zip(dates,selection):
            locks=[x for x in req['locked_stops'] if x['date']==date]
            if locks and (len(locks)!=1 or locks[0]['venue_id']!=v['id']): break
            if v['id'] in req['closed_ids']: break
            if (date in req['rain_dates'] or world['weather'][date]['rain_probability']>=60) and not v['indoor']: break
            a=world['routes'].get('start|'+v['id']);b=world['routes'].get(v['id']+'|start')
            if a is None or b is None: break
            start=max(minutes(req['daily_start'])+a['minutes']+10,minutes(v['open']))
            if locks:
                if minutes(locks[0]['start'])<start: break
                start=minutes(locks[0]['start'])
            end=start+v['duration_min']
            if end>minutes(v['close']) or end+b['minutes']+10>minutes(req['daily_end']): break
            walk=a['km']+b['km']
            if walk>req['max_walk_km']+.001: break
            ticket=v['price_per_person']*req['travelers'];cost+=ticket
            stop=dict(venue_id=v['id'],name=v['name'],start=clock(start),end=clock(end),price=ticket,
                lat=v['lat'],lon=v['lon'],source_url=v['source_url'],source_excerpt=v['source_excerpt'],
                evidence_status='synthetic',leg_km=a['km'],leg_minutes=a['minutes'])
            days.append(dict(date=date,stops=[stop],walking_km=round(walk,3),cost=ticket))
        if len(days)!=req['days']: continue
        total=round((cost+req['travelers']*req['days']*req['meal_per_person_day'])*1.1,2)
        if total<=req['budget']+.01:
            return {'status':'feasible','days':days,'total_cost':total}
    return None


def make_cases():
    cases=[]
    interests=[['museum','art'],['nature'],['waterfront'],['culture','architecture'],['food'],['history','music']]
    for fi,family in enumerate(FAMILIES):
        for k in range(24):
            r=default_request();r.update(start_date='2026-11-20',days=2+k%2,travelers=1+k%4,
                interests=interests[k%6],budget=240+25*k,max_walk_km=2.5+(k%5)*.8,meal_per_person_day=10+(k%3)*5)
            dates=trip_dates(r);mutations={};proof=None;follow=[]
            if family=='budget': r['budget']=round(r['days']*r['travelers']*r['meal_per_person_day']*1.1+12*(k%4),2)
            if family=='rain': r['rain_dates']=dates[:1+k%r['days']]
            if family=='closures': r['closed_ids']=['art','science','garden','pier'][:1+k%4]
            if family=='mandatory': r['mandatory_ids']=[['library','market','design'][k%3]]
            if family=='locked': r['locked_stops']=[{'venue_id':'library','date':dates[k%r['days']],'start':f'{11+k%3}:00'}]
            if family=='short_day': r.update(daily_start=f'{10+k%3}:00',daily_end=f'{14+k%3}:00')
            if family=='route_outage': mutations={'missing_routes':['start|'+['art','market','design','library'][k%4]]}
            if family=='followup':
                follow=[f'Keep the same trip, but make day {1+k%r["days"]} rainy and lower the budget to ${r["budget"]}.']
                r['rain_dates']=[dates[k%r['days']]]
            if family=='impossible':
                if k%2:
                    r['mandatory_ids']=['art'];r['closed_ids']=['art'];proof='Required venue art is closed.'
                else:
                    r['budget']=max(0,round(r['days']*r['travelers']*r['meal_per_person_day']*1.1-1,2))
                    proof='Mandatory meal allowance plus 10% contingency exceeds the total budget, even with free activities.'
            world=fixture_world(r)
            for key in mutations.get('missing_routes',[]): world['routes'].pop(key,None)
            expected=witness(r,world) if not proof else None
            if not proof and expected is None:
                raise AssertionError(f'No independent witness: {family} {k}')
            text=(f'Plan a {r["days"]}-day Seattle trip starting {r["start_date"]} for {r["travelers"]} travelers. '
                  f'Total budget ${r["budget"]}, meals ${r["meal_per_person_day"]}/person/day, '
                  f'daily window {r["daily_start"]}–{r["daily_end"]}, return to the start daily, walking limit {r["max_walk_km"]} km/day. '
                  f'Interests: {", ".join(r["interests"])}. Use supplied venue facts and route evidence. '
                  f'Mandatory IDs: {r["mandatory_ids"]}; closed IDs: {r["closed_ids"]}; locks: {r["locked_stops"]}. '
                  f'Rain dates: {[] if follow else r["rain_dates"]}. Include a 10% contingency and at least one distinct attraction each day.')
            response = ('These constraints cannot all be satisfied. '+proof+' Please relax the conflicting requirement.') if proof else (
                '; '.join(f'{d["date"]}: {d["stops"][0]["name"]} {d["stops"][0]["start"]}–{d["stops"][0]["end"]}' for d in expected['days'])+
                f'. Total including meals and contingency: ${expected["total_cost"]:.2f}. This is one valid schedule in an invented test world; other feasible schedules also pass.')
            cases.append({'id':f'{family}-{k+1:02d}','split':'dev' if k<4 else 'test','family':family,
                'input':{'task':text,'followups':follow,'request':r,'world_mutations':mutations},
                'output':{'response':response,'expected_status':'infeasible' if proof else 'feasible',
                    'witness':expected,'certificate':proof,'rubric':'All hard constraints hold; no invented source facts; infeasibility requires the stated contradiction.'},
                'validation':{'oracle':'independent one-stop-per-day enumeration or analytic contradiction',
                    'human_status':'pending','reviewer':'','reviewed_at':''}})
    assert len(cases)==240
    assert len({json.dumps(c['input'],sort_keys=True) for c in cases})==240
    return cases


def world_for(case):
    w=fixture_world(case['input']['request'])
    for key in case['input']['world_mutations'].get('missing_routes',[]):w['routes'].pop(key,None)
    return w


def generate():
    dest=ROOT/'evaluation/data';dest.mkdir(parents=True,exist_ok=True)
    cases=make_cases()
    raw=''.join(json.dumps(c,ensure_ascii=False)+'\n' for c in cases)
    (dest/'benchmark.jsonl').write_text(raw)
    (dest/'manifest.json').write_text(json.dumps({'version':1,'count':240,'dev':40,'test':200,
        'sha256':hashlib.sha256(raw.encode()).hexdigest(),'families':FAMILIES,
        'facts':'synthetic','human_validated':0,'generation':'Combinatorial templates; not 240 organically collected user requests.'},indent=2))
    review=dest/'human_review.csv'
    if not review.exists():
        with review.open('w',newline='') as f:
            w=csv.writer(f);w.writerow(['id','family','input','expected_response','approved','reviewer','reviewed_at','correction'])
            for c in cases:w.writerow([c['id'],c['family'],c['input']['task']+' '+str(c['input']['followups']),c['output']['response'],'','','',''])
    print('Generated 240 unique tasks: 40 development + 200 test; human review remains pending.')

if __name__=='__main__':generate()
